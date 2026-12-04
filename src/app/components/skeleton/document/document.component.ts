/* #################### IMPORTS #################### */

/* Angular Core */
import {
  AfterViewInit,
  afterNextRender,
  ChangeDetectorRef,
  Component,
  ElementRef,
  EventEmitter,
  Input,
  Injector,
  OnDestroy,
  OnInit,
  Output,
  QueryList,
  ViewChild,
  ViewChildren,
  ChangeDetectionStrategy
} from '@angular/core';
import {UntypedFormGroup} from '@angular/forms';

/* Angular Material */
import {MatStepper} from '@angular/material/stepper';
import {MatSnackBar} from '@angular/material/snack-bar';
import {MatProgressBar} from '@angular/material/progress-bar';
import {MatDialog} from '@angular/material/dialog';

/* External Libs */
import {CountdownComponent, CountdownConfig} from 'ngx-countdown';

/* Services */
import {SectionService} from '../../../services/section.service';
import {UtilsService} from '../../../services/utils.service';
import {DynamoDBService} from '../../../services/aws/dynamodb.service';
import {WorkerParticipationService} from '../../../services/aws/worker-participation.service';
import {ConfigService} from '../../../services/config.service';

/* Models */
import {Task} from '../../../models/skeleton/task';
import {Document} from '../../../../../data/build/skeleton/document';
import {Worker} from '../../../models/worker/worker';
import {GoldChecker} from '../../../../../data/build/skeleton/goldChecker';

/* Components */
import {DimensionComponent} from './dimension/dimension.component';
import {AnnotatorOptionsComponent} from './elements/annotator-options/annotator-options.component';
import {ElementPointwiseComponent} from './elements/element-pointwise/element-pointwise.component';
import {CountdownDialogComponent} from './countdown-dialog/countdown-dialog.component';

/* Browser API */
import {Title} from '@angular/platform-browser';

/* #################### COMPONENT #################### */

@Component({
    selector: 'app-document',
    templateUrl: './document.component.html',
    styleUrls: ['./document.component.scss'],
    changeDetection: ChangeDetectionStrategy.Eager,
    standalone: false,
})
export class DocumentComponent implements OnInit, AfterViewInit, OnDestroy {

    /* #################### INPUTS #################### */

    @Input() worker!: Worker;
    @Input() documentIndex!: number;
    @Input() documentsForm!: UntypedFormGroup[];
    @Input() documentsFormsAdditional!: UntypedFormGroup[][];
    @Input() searchEngineForms!: UntypedFormGroup[][];
    @Input() resultsRetrievedForms!: Object[][];

    /* MatStepper is injected *after* content projection → use a setter */
    private _stepper?: MatStepper;
    @Input() set stepper(value: MatStepper | undefined) {
        this._stepper = value;
        if (value && this.document) {
            this.initStepperPosition();
            this.hookStepperSelection();
        }
    }

    get stepper(): MatStepper | undefined {
        return this._stepper;
    }

    /* #################### OUTPUTS #################### */

    @Output() formEmitter = new EventEmitter<object>();

    /* #################### VIEW CHILDREN #################### */

    @ViewChildren(AnnotatorOptionsComponent) annotatorOptions!: QueryList<AnnotatorOptionsComponent>;
    @ViewChildren(ElementPointwiseComponent) pointwiseComponents!: QueryList<ElementPointwiseComponent>;
    @ViewChildren(DimensionComponent) dimensionsPointwise!: QueryList<DimensionComponent>;
    @ViewChild('countdownElement') countdown!: CountdownComponent;
    @ViewChild('countdownProgressBar') countdownProgressBar!: MatProgressBar;

    /* #################### INTERNAL STATE #################### */

    task: Task;
    document!: Document;

    assessmentForm!: UntypedFormGroup;
    assessmentFormsAdditional!: UntypedFormGroup[];

    countdownInterval = 0;
    countdownConfig!: CountdownConfig;

    /* ------------------------------------------------------
     * NEW: Cache latest pairwise selection form per document
     * Used to gate Next/Finish only in pairwise modality.
     * ------------------------------------------------------ */
    private documentsPairwiseForm: (UntypedFormGroup | null)[] = [];

    /* #################### CONSTRUCTOR #################### */

    constructor(
        private cdr: ChangeDetectorRef,
        private injector: Injector,
        public sectionService: SectionService,
        public utilsService: UtilsService,
        private titleService: Title,
        private snackBar: MatSnackBar,
        private dialog: MatDialog,
        private dynamoDBService: DynamoDBService,
        private participation: WorkerParticipationService,
        private configService: ConfigService,
        private elementRef: ElementRef
    ) {
        this.task = this.sectionService.task;
    }

    /* #################### LIFE-CYCLE #################### */

    ngOnInit(): void {
        this.document = this.task.documents[this.documentIndex];
        this.countdownConfig = {
            demand: true,
            leftTime: this.task.documentsCountdownTime[this.documentIndex],
            format: 'mm:ss',
            notify: 0
        };
        this.assessmentFormsAdditional = this.documentsFormsAdditional[this.documentIndex];

        /* restore flags for post-assessment */
        for (const attr of this.task.settings.attributesPost) {
            const prev = this.task.retrieveMostRecentAnswersForPostAssessment(
                this.documentIndex,
                attr.index + 1
            );
            if (Object.keys(prev).length) {
                if (attr.index === 0) {
                    this.task.initialAssessmentFormInteraction[this.documentIndex][0] = true;
                    this.task.followingAssessmentAllowed[this.documentIndex][0] = true;
                }
                this.task.initialAssessmentFormInteraction[this.documentIndex][attr.index + 1] = true;
                this.task.followingAssessmentAllowed[this.documentIndex][attr.index + 1] = true;
            }
        }

        /* now that everything is ready, finish stepper hookup if it arrived first */
        if (this.stepper && this.document) {
            this.initStepperPosition();
            this.hookStepperSelection();
        }
    }

    ngAfterViewInit(): void {
        afterNextRender(() => this.startOrPromptCountdown(), {injector: this.injector});
        if (this.task.settings.countdown_modality && this.countdownProgressBar) {
            this.countdownProgressBar.value =
                (this.task.documentsCountdownTime[this.documentIndex] /
                    this.task.documentsStartCountdownTime[this.documentIndex]) *
                100;
        }
    }

    ngOnDestroy(): void {
        if (this.countdown) {
            this.countdown.pause();
        }
    }

    /* #################### STEPPER INITIALISATION #################### */

    private initStepperPosition(): void {
        if (!this.stepper) return;
        this.stepper.selectedIndex = this.worker.getPositionCurrent();
        this.sectionService.stepIndex = this.worker.getPositionCurrent();
        this.cdr.detectChanges();
    }

    private hookStepperSelection(): void {
        if (!this.stepper) return;
        this.stepper.selectionChange.subscribe(ev => {
            const el = this.task.getElementIndex(ev.selectedIndex);
            if (
                el.elementType === 'S' &&
                el.elementIndex === this.documentIndex &&
                this.countdown &&
                !this.task.countdownsExpired[this.documentIndex] &&
                !this.task.countdownsStarted[this.documentIndex]
            ) {
                this.openCountdownDialog();
            }
        });
    }

    /* #################### COUNTDOWN HANDLING #################### */

    private startOrPromptCountdown(): void {
        const current = this.task.getElementIndex(this.worker.getPositionCurrent());
        if (
            current.elementType === 'S' &&
            current.elementIndex === this.documentIndex &&
            !this.task.countdownsExpired[this.documentIndex] &&
            this.countdown
        ) {
            if (this.task.countdownsStarted[this.documentIndex]) {
                this.countdown.begin();
            } else {
                this.openCountdownDialog();
            }
        }
    }

    public handleCountdown(event: any): void {
        /* Persist last seen text for this document (if provided). */
        if (typeof event?.text === "string") {
            this.task.countdownLastText[this.documentIndex] = event.text;
        }

        if (!this.task.countdownsExpired[this.documentIndex] && event.action === 'done') {
            /* First time the countdown reaches zero for this document. */
            this.task.countdownsExpired[this.documentIndex] = true;

            /* Timestamp (epoch seconds) when the countdown hit 0 on this document. */
            this.task.countdownExpiredTimestamp[this.documentIndex] = Date.now() / 1000;

            /* Snapshot payload at expiry: 0 seconds left (text already stored above). */
            this.sendCountdownPayload(0);

            /* Pointwise flows: trigger change detection so UI can react to "timer over". */
            if (this.task.settings.modality === 'pointwise') {
                if (this.task.settings.annotator) {
                    this.annotatorOptions?.forEach(a => a.changeDetector.detectChanges());
                } else {
                    this.dimensionsPointwise?.forEach(d => d.changeDetector.detectChanges());
                }
            }
        }

        if (event.action === 'notify') {
            /* Update progress bar with remaining time as a percentage. */
            if (this.countdownProgressBar) {
                this.countdownProgressBar.value =
                    (event.left /
                        (this.task.documentsStartCountdownTime[this.documentIndex] * 1000)) *
                    100;
            }

            /* Throttle countdown_update writes: every 3 "notify" ticks. */
            this.countdownInterval++;
            if (this.countdownInterval === 3) {
                /* Snapshot: ms left; text already stored in Task above. */
                this.sendCountdownPayload(event.left);
                this.countdownInterval = 0;
            }
        }
    }


    private async sendCountdownPayload(timeLeftMs: number): Promise<void> {
        const currentEl = this.task.getElementIndex(this.worker.getPositionCurrent());

        /* Collect additional answers (keep as-is, just flatten to a POJO). */
        const additionalAnswers: Record<string, any> = {};
        for (const frm of this.documentsFormsAdditional[currentEl.elementIndex] || []) {
            Object.keys(frm.controls).forEach(ctrl => {
                additionalAnswers[ctrl] = frm.get(ctrl)?.value;
            });
        }

        /* Base answers for the current document at this moment in time. */
        const baseAnswers = this.documentsForm[currentEl.elementIndex].value;

        /* Build a "countdown_update" payload with:
         *  - timeLeftSeconds: numeric seconds left
         *  - countdown_time_text: taken from Task.countdownLastText
         */
        const payload = this.task.buildCountdownUpdatePayload(
            currentEl,
            baseAnswers,
            additionalAnswers,
            Math.round(timeLeftMs / 1000)
        );

        if (this.participation.enabled) {
            try {
                await this.participation.write('snapshot', {
                    records: [payload], attempt: this.task.tryCurrent, sequence: this.task.sequenceNumber,
                    position: this.worker.getPositionCurrent()
                });
            } catch { /* The next confirmed answer can still be saved. */ }
            return;
        }

        await this.dynamoDBService.insertDataRecord(
            this.configService.environment,
            this.worker,
            this.task,
            payload,
            true
        );
    }


    private openCountdownDialog(): void {
        const ref = this.dialog.open(CountdownDialogComponent, {
            disableClose: true,
            backdropClass: 'countdown-dialog-backdrop',
            width: '450px',
            minHeight: '85%',
            data: {timeAllowed: this.task.documentsStartCountdownTime[this.documentIndex]},
        });

        ref.afterClosed().subscribe(res => {
            if (res === 'confirmed') {
                /* User explicitly starts the countdown for this document. */
                this.countdown.begin();

                /* Boolean flag: this document's timer has been started at least once. */
                this.task.countdownsStarted[this.documentIndex] = true;

                /* Timestamp (epoch seconds) when the user started the timer on this document. */
                this.task.countdownStartedTimestamp[this.documentIndex] = Date.now() / 1000;
            }
        });
    }


    /* #################### FORMS & ASSESSMENTS #################### */

    /* ------------------------------------------------------
     * Helper: detect pairwise selection form shape.
     * Heuristic: controls named 'element_<idx>_selected'.
     * ------------------------------------------------------ */
    private isPairwiseForm(form: UntypedFormGroup): boolean {
        const keys = Object.keys(form?.controls ?? {});
        return keys.some(k => /^element_\d+_selected$/.test(k));
    }

    /* ------------------------------------------------------
     * Step 5: Defensive guards in storeAssessmentForm (parent)
     *  - Validates payload shape.
     *  - Caches pairwise form to gate Next/Finish in pairwise.
     * ------------------------------------------------------ */
    public storeAssessmentForm(data: any): void {

        const documentIndex = Number(data?.index);
        const form = data?.form as UntypedFormGroup | undefined;
        const type = data?.type as 'initial' | 'post' | undefined;

        /* Guards */
        if (!form || !Number.isFinite(documentIndex) || documentIndex < 0 || !type) {
            console.warn('storeAssessmentForm: bad payload', data);
            return;
        }

        /* NEW: cache pairwise form (no effect outside pairwise modality) */
        if (this.isPairwiseForm(form)) {
            this.documentsPairwiseForm[documentIndex] = form;
        }

        if (type === 'initial') {
            if (!this.assessmentForm && this.documentIndex === documentIndex) {
                this.assessmentForm = this.documentsForm[this.documentIndex] || form;
                this.formEmitter.emit({form: this.assessmentForm, type});
            }
        } else {
            const postAssessmentIndex = Number(data?.postAssessmentIndex);
            if (
                Number.isFinite(postAssessmentIndex) &&
                !this.assessmentFormsAdditional[postAssessmentIndex - 1] &&
                this.documentIndex === documentIndex
            ) {
                this.assessmentFormsAdditional[postAssessmentIndex - 1] = form;
                this.formEmitter.emit({
                    form: this.assessmentFormsAdditional[postAssessmentIndex - 1],
                    postAssessmentIndex,
                    type,
                });
            }
        }
    }

    public handleInitialAssessmentFormInteracted(data: any): void {
        const idx = data['postAssessmentIndex'] as number;
        const allFilled = data['allValuesNotEmpty'] as boolean;
        if (allFilled) {
            this.task.initialAssessmentFormInteraction[this.documentIndex][idx] = true;
        }
    }

    public unlockNextAssessmentRepetition(data: any): void {
        const idx = data['postAssessmentIndex'] as number;
        this.task.followingAssessmentAllowed[this.documentIndex][idx] =
            data['followingAssessmentAllowed'] as boolean;
        if (idx > 0) {
            this.assessmentFormsAdditional[idx - 1].disable();
        }
    }

    public checkAssessmentFormValidity(): boolean {
        if (!this.assessmentForm) return false;
        if (this.task.settings.post_assessment) return true;

        const baseValid = this.assessmentForm.valid && this.assessmentForm.status !== 'DISABLED';

        /* NEW: in pairwise modality, also require a valid pairwise selection form */
        if (this.task.settings.modality === 'pairwise') {
            const pf = this.documentsPairwiseForm[this.documentIndex];
            return baseValid && !!pf && pf.valid;
        }

        return baseValid;
    }

    public checkAdditionalAssessmentFormsValidity(): boolean {
        if (!this.assessmentFormsAdditional) return true;
        if (!this.task.settings.post_assessment) return true;
        if (this.assessmentFormsAdditional.length === 0) return false;

        return this.assessmentFormsAdditional.every((f, i, arr) =>
            i === arr.length - 1
                ? f && f.valid && f.status === 'VALID'
                : f && (f.valid || f.status === 'DISABLED')
        );
    }

    public checkFollowingAssessmentAllowed(): boolean {
        return this.task.followingAssessmentAllowed[this.documentIndex].every(Boolean);
    }

    /* #################### DOCUMENT COMPLETION #################### */

    public handleAssessmentCompletion(action: string): void {
        /* full original logic preserved ↓ */
        const goldCfg = this.document.params['check_gold'];
        const okMsg = goldCfg && typeof goldCfg['message'] === 'string';
        const okJump = goldCfg && typeof goldCfg['jump'] === 'string';

        const vids = this.elementRef.nativeElement.querySelectorAll(
            'video'
        ) as NodeListOf<HTMLVideoElement>;
        vids.forEach(v => v.pause());

        if ((action === 'Next' || action === 'Finish') && (okMsg || okJump)) {
            const docsForm = this.documentsForm.slice();
            docsForm.push(this.assessmentForm);

            const goldConfiguration = this.task.generateGoldConfiguration(
                this.task.goldDocuments,
                this.task.goldDimensions,
                docsForm,
                this.task.notes
            );
            const goldChecks = GoldChecker.performGoldCheck(
                goldConfiguration,
                this.document.params['task_type']
            );

            if (goldChecks.every(Boolean)) {
                for (let i = 0; i <= this.documentIndex; i++) {
                    this.task.showMessageFailGoldCheck[i] = null;
                }
                this.stepper!.next();
                this.sectionService.stepIndex = this.stepper!.selectedIndex;
            } else {
                if (okJump) {
                    let jumpIdx = this.task.questionnaireAmountStart;
                    for (const doc of this.task.documents) {
                        if (doc['id'] === goldCfg['jump']) {
                            jumpIdx += doc['index'];
                            if (okMsg) {
                                this.task.showMessageFailGoldCheck[doc['index']] = goldCfg['message'];
                            }
                            break;
                        }
                    }
                    this.stepper!.selectedIndex = jumpIdx;
                    this.sectionService.stepIndex = jumpIdx;
                } else if (okMsg) {
                    this.snackBar.open(goldCfg['message'], 'Dismiss', {duration: 10000});
                }
                action = 'Jump';
            }
        } else {
            if (action === 'Back') {
                this.stepper!.previous();
            } else {
                this.stepper!.next();
            }
            this.sectionService.stepIndex = this.stepper!.selectedIndex;
        }

        const newIdx = this.sectionService.stepIndex;
        const titleBase =
            this.configService.environment.taskTitle !== 'none'
                ? this.configService.environment.taskTitle
                : this.configService.environment.taskName;
        const elType = this.task.getElementIndex(newIdx)['elementType'];
        this.titleService.setTitle(`${titleBase}: ${elType}${newIdx}`);

        this.formEmitter.emit({form: this.assessmentForm, action});
    }
}
