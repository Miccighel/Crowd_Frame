/* #################### IMPORTS #################### */

/* Angular Core */
import {
  AfterViewInit,
  afterNextRender,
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
import {MatDialog, type MatDialogRef} from '@angular/material/dialog';

/* External Libs */
import {CountdownComponent, CountdownConfig, type CountdownEvent} from 'ngx-countdown';
import {Subscription} from 'rxjs';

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
import {ElementPointwiseComponent, type FollowingAssessmentState} from './elements/element-pointwise/element-pointwise.component';
import {CountdownDialogComponent} from './countdown-dialog/countdown-dialog.component';

/* Browser API */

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
    @Input() navigationPending = false;
    @Input() documentsForm!: UntypedFormGroup[];
    @Input() documentsFormsAdditional!: UntypedFormGroup[][];
    @Input() resultsRetrievedForms!: Object[][];

    /* MatStepper is injected *after* content projection → use a setter */
    private _stepper?: MatStepper;
    private stepperSelection?: Subscription;

    @Input() set stepper(value: MatStepper | undefined) {
        this._stepper = value;
        this.hookStepperSelection();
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
    private countdownDialog?: MatDialogRef<CountdownDialogComponent>;

    /* ------------------------------------------------------
     * NEW: Cache latest pairwise selection form per document
     * Used to gate Next/Finish only in pairwise modality.
     * ------------------------------------------------------ */
    private documentsPairwiseForm: (UntypedFormGroup | null)[] = [];

    /* #################### CONSTRUCTOR #################### */

    constructor(
        private injector: Injector,
        public sectionService: SectionService,
        public utilsService: UtilsService,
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

        const openPhases = this.task.followingAssessmentAllowed[this.documentIndex];
        for (let index = 0; index < openPhases.length; index++) {
            const saved = this.task.retrieveMostRecentAnswersForPostAssessment(this.documentIndex, index + 1);
            if (Object.keys(saved).length > 0) openPhases[index] = true;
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
        this.stepperSelection?.unsubscribe();
        this.countdownDialog?.close();
        this.countdown?.pause();
    }

    /* #################### STEPPER INITIALISATION #################### */

    private hookStepperSelection(): void {
        this.stepperSelection?.unsubscribe();
        this.stepperSelection = this.stepper?.selectionChange.subscribe(event => {
            this.startOrPromptCountdown(event.selectedIndex);
        });
    }

    /* #################### COUNTDOWN HANDLING #################### */

    private isSelectedDocument(position = this.stepper?.selectedIndex ?? this.worker.getPositionCurrent()): boolean {
        const current = this.task.getElementIndex(position);
        return current.elementType === 'S' && current.elementIndex === this.documentIndex;
    }

    public startOrPromptCountdown(position?: number): void {
        if (this.sectionService.taskCompleted || !this.isSelectedDocument(position)) return;
        if (this.task.countdownsExpired[this.documentIndex] || !(this.countdown?.i().value > 0)) return;

        if (this.task.countdownsStarted[this.documentIndex]) {
            this.countdown.resume();
        } else {
            this.openCountdownDialog();
        }
    }

    public handleCountdown(event: CountdownEvent): void {
        /* Keep the rendered countdown state when the document view is recreated. */
        if (typeof event.text === 'string') {
            this.task.countdownLastText[this.documentIndex] = event.text;
            this.task.documentsCountdownTime[this.documentIndex] = Math.max(0, event.left) / 1000;
        }

        if (!this.task.countdownsExpired[this.documentIndex] && event.action === 'done') {
            /* First time the countdown reaches zero for this document. */
            this.task.countdownsExpired[this.documentIndex] = true;

            /* Timestamp (epoch seconds) when the countdown hit 0 on this document. */
            this.task.countdownExpiredTimestamp[this.documentIndex] = Date.now() / 1000;

            /* Snapshot payload at expiry: 0 seconds left (text already stored above). */
            this.sendDocumentSnapshot('countdown_update', 0);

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
                this.sendDocumentSnapshot('countdown_update', event.left);
                this.countdownInterval = 0;
            }
        }
    }


    private async sendDocumentSnapshot(type: 'countdown_update' | 'video_completion', timeLeftMs: number | null): Promise<void> {
        const position = this.task.questionnaireAmountStart + this.documentIndex;
        if (this.navigationPending || this.sectionService.stepIndex !== position) return;
        const currentEl = this.task.getElementIndex(position);

        const additionalAnswers = this.task.collectAdditionalAssessmentAnswers(
            this.documentsFormsAdditional[currentEl.elementIndex]
        );

        /* Base answers for the current document at this moment in time. */
        const baseAnswers = this.documentsForm[currentEl.elementIndex].value;

        const payload = this.task.buildTaskDocumentPayload(
            currentEl, baseAnswers, additionalAnswers,
            timeLeftMs == null ? null : Math.round(timeLeftMs / 1000), 'Update'
        );
        payload['update_type'] = type;

        if (this.participation.enabled) {
            try {
                await this.participation.write('snapshot', {
                    records: [payload], attempt: this.task.tryCurrent, sequence: this.task.sequenceNumber,
                    position
                });
            } catch { /* The next confirmed answer can still be saved. */ }
            return;
        }

        try {
            await this.dynamoDBService.insertDataRecord(
                this.configService.environment, this.worker, this.task, payload, true
            );
        } catch (error) {
            /* The navigation record may already have taken this snapshot's place. */
            if (!error || typeof error !== 'object' || !('name' in error) ||
                error.name !== 'ConditionalCheckFailedException') throw error;
        }
    }


    private openCountdownDialog(): void {
        if (this.countdownDialog) return;
        this.countdownDialog = this.dialog.open(CountdownDialogComponent, {
            disableClose: true,
            backdropClass: 'countdown-dialog-backdrop',
            width: '450px',
            minHeight: '85%',
            data: {timeAllowed: this.task.documentsStartCountdownTime[this.documentIndex]},
        });

        this.countdownDialog.afterClosed().subscribe(res => {
            this.countdownDialog = undefined;
            if (res === 'confirmed' && !this.sectionService.taskCompleted && this.isSelectedDocument()) {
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

        /* Keep the pairwise choice separate from the form for dimension values. */
        if (type === 'initial' && this.isPairwiseForm(form)) {
            this.documentsPairwiseForm[documentIndex] = form;
            return;
        }

        if (type === 'initial') {
            if (!this.assessmentForm && this.documentIndex === documentIndex) {
                this.assessmentForm = this.documentsForm[this.documentIndex] || form;
                if (this.task.followingAssessmentAllowed[this.documentIndex][0] && this.canContinueAssessment(0)) {
                    this.assessmentForm.disable({emitEvent: false});
                }
                this.formEmitter.emit({form: this.assessmentForm, type});
            }
        } else {
            const postAssessmentIndex = Number(data?.postAssessmentIndex);
            if (
                Number.isInteger(postAssessmentIndex) && postAssessmentIndex > 0 &&
                !this.assessmentFormsAdditional[postAssessmentIndex - 1] &&
                this.documentIndex === documentIndex
            ) {
                this.assessmentFormsAdditional[postAssessmentIndex - 1] = form;
                if (this.task.followingAssessmentAllowed[this.documentIndex][postAssessmentIndex] &&
                    this.canContinueAssessment(postAssessmentIndex)) {
                    form.disable({emitEvent: false});
                }
                this.formEmitter.emit({
                    form: this.assessmentFormsAdditional[postAssessmentIndex - 1],
                    postAssessmentIndex,
                    type,
                });
            }
        }
    }

    private getAssessmentForm(index: number): UntypedFormGroup | undefined {
        return index === 0 ? this.assessmentForm : this.assessmentFormsAdditional?.[index - 1];
    }

    private hasRequiredSearchSources(index = this.task.settings.attributesPost.length): boolean {
        const postForms = this.assessmentFormsAdditional?.slice(0, index) ?? [];
        return this.task.hasRequiredSearchSources(this.documentIndex, [this.assessmentForm, ...postForms]);
    }

    public canContinueAssessment(index: number): boolean {
        const previousForm = this.getAssessmentForm(index);
        if (!previousForm || (!previousForm.valid && !previousForm.disabled)) return false;
        if (!this.hasRequiredSearchSources(index)) return false;
        if (index > 0 || previousForm.disabled) return true;
        return Object.entries(previousForm.value).every(([name, value]) =>
            name.endsWith('_url') || (value !== '' && value !== null)
        );
    }

    public unlockNextAssessmentRepetition(data: FollowingAssessmentState): void {
        const index = data.postAssessmentIndex;
        const openPhases = this.task.followingAssessmentAllowed[this.documentIndex];
        if (!Number.isInteger(index) || index < 0 || index >= openPhases.length || openPhases[index]) return;
        if (this.navigationPending || this.sectionService.taskCompleted || this.task.isAssessmentLocked(this.documentIndex)) return;
        if (!this.canContinueAssessment(index)) return;

        this.getAssessmentForm(index)?.disable({emitEvent: false});
        openPhases[index] = true;
    }

    public checkAssessmentFormValidity(): boolean {
        if (!this.assessmentForm) return false;
        if (this.task.settings.attributesPost.length > 0) {
            return this.assessmentForm.valid || this.assessmentForm.disabled;
        }

        const baseValid = this.assessmentForm.valid && this.assessmentForm.status !== 'DISABLED';

        /* NEW: in pairwise modality, also require a valid pairwise selection form */
        if (this.task.settings.modality === 'pairwise') {
            const pf = this.documentsPairwiseForm[this.documentIndex];
            return baseValid && !!pf && pf.valid;
        }

        return baseValid;
    }

    public checkAdditionalAssessmentFormsValidity(): boolean {
        return this.task.validatePostAssessmentForms(this.assessmentFormsAdditional);
    }

    /* #################### DOCUMENT COMPLETION #################### */

    public canGoBack(): boolean {
        return this.documentIndex > 0 && this.document.params['allow_back'] !== false;
    }

    public completeVideo(name: string): void {
        const index = this.documentIndex;
        const completed = this.task.completedVideos[index];
        if (!this.isSelectedDocument() || !this.task.requiredVideos[index].includes(name) || completed.has(name)) return;

        completed.add(name);
        void this.sendDocumentSnapshot('video_completion', this.countdown?.i().value ?? null);
    }

    public videosComplete(): boolean {
        return this.task.requiredVideos[this.documentIndex].every(name =>
            this.task.completedVideos[this.documentIndex].has(name)
        );
    }

    public canGoForward(): boolean {
        return this.videosComplete() && this.checkAssessmentFormValidity() &&
            this.hasRequiredSearchSources() &&
            this.task.checkAnnotationConsistency(this.documentIndex) &&
            this.checkAdditionalAssessmentFormsValidity();
    }

    public passesGoldCheck(): boolean {
        const gold = this.document.params['check_gold'];
        if (typeof gold?.message !== 'string' && typeof gold?.jump !== 'string') return true;

        const docsForm = this.documentsForm.slice(0, this.documentIndex + 1);
        docsForm[this.documentIndex] = this.assessmentForm;
        const configuration = this.task.generateGoldConfiguration(
            this.task.goldDocuments, this.task.goldDimensions, docsForm, this.task.notes
        );
        return GoldChecker.performGoldCheck(configuration, this.document.params['task_type']).every(Boolean);
    }

    public handleAssessmentCompletion(action: 'Back' | 'Next' | 'Finish', position?: number): void {
        if (this.navigationPending || this.sectionService.taskCompleted) return;
        if (action === 'Back' ? !this.canGoBack() : !this.canGoForward()) return;

        const current = this.sectionService.stepIndex;
        let destination = position ?? current + (action === 'Back' ? -1 : 1);
        let recordedAction: string = action;

        const gold = this.document.params['check_gold'];
        const checkGold = typeof gold?.message === 'string' || typeof gold?.jump === 'string';
        if (action !== 'Back' && checkGold && !this.passesGoldCheck()) {
            destination = current;
            if (typeof gold.jump === 'string') {
                const document = this.task.documents.find(item => item['id'] === gold.jump);
                destination = this.task.questionnaireAmountStart + (document?.index ?? 0);
                if (document && typeof gold.message === 'string') {
                    this.task.showMessageFailGoldCheck[document.index] = gold.message;
                }
            } else if (typeof gold.message === 'string') {
                this.snackBar.open(gold.message, 'Dismiss', {duration: 10000});
            }
            recordedAction = 'Jump';
        } else if (action !== 'Back' && checkGold) {
            for (let i = 0; i <= this.documentIndex; i++) {
                this.task.showMessageFailGoldCheck[i] = null;
            }
        }

        const videos = this.elementRef.nativeElement.querySelectorAll('video') as NodeListOf<HTMLVideoElement>;
        videos.forEach(video => video.pause());
        this.formEmitter.emit({form: this.assessmentForm, action: recordedAction, position: destination});
    }
}
