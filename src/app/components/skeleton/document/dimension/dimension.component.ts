/* Core */
import {
  ChangeDetectorRef,
  Component,
  ElementRef,
  EventEmitter,
  Input,
  OnChanges,
  OnInit,
  Output,
  SimpleChanges,
  ChangeDetectionStrategy
} from '@angular/core';
import {
    UntypedFormBuilder,
    UntypedFormControl,
    UntypedFormGroup,
    Validators,
    AbstractControl
} from '@angular/forms';
/* Services */
import {SectionService} from '../../../../services/section.service';
import {UtilsService} from '../../../../services/utils.service';
/* Models */
import {Task} from '../../../../models/skeleton/task';
import {Dimension, ScaleCategorical, ScaleInterval, ScaleMagnitude} from '../../../../models/skeleton/dimension';
/* Components */
import {Worker} from '../../../../models/worker/worker';
import {DataRecord} from '../../../../models/skeleton/data-record';

@Component({
    selector: 'app-dimension',
    templateUrl: './dimension.component.html',
    styleUrls: ['./dimension.component.scss', '../document.component.scss'],
    changeDetection: ChangeDetectionStrategy.Eager,
    standalone: false
})
export class DimensionComponent implements OnInit, OnChanges {

    /* #################### SERVICES & CORE STUFF #################### */
    changeDetector: ChangeDetectorRef;
    sectionService: SectionService;
    utilsService: UtilsService;
    formBuilder: UntypedFormBuilder;

    @Input() worker: Worker;
    @Input() documentIndex: number;
    @Input() documentsForm: Array<UntypedFormGroup>;
    @Input() documentsFormsAdditional: Array<Array<UntypedFormGroup>>;
    @Input() resultsRetrievedForms: Array<Array<Object>>;
    @Input() postAssessment: boolean;
    @Input() postAssessmentIndex: number;
    @Input() followingAssessmentAllowed: boolean;

    /* #################### LOCAL ATTRIBUTES #################### */
    task: Task;
    mostRecentDataRecord: DataRecord;

    assessmentForm: UntypedFormGroup;
    assessmentFormAdditional: UntypedFormGroup;

    /** When true, reveal errors even if untouched. Set by parent on Next/Submit. */
    submitted = false;

    /* #################### EMITTERS #################### */
    @Output() formEmitter: EventEmitter<Object>;

    constructor(
        changeDetector: ChangeDetectorRef,
        sectionService: SectionService,
        utilsService: UtilsService,
        formBuilder: UntypedFormBuilder,
        private readonly elementRef: ElementRef<HTMLElement>
    ) {
        this.sectionService = sectionService;
        this.changeDetector = changeDetector;
        this.utilsService = utilsService;
        this.formBuilder = formBuilder;
        this.task = this.sectionService.task;
        this.formEmitter = new EventEmitter<Object>();
    }

    /* ---------------------- helpers: disabled state ---------------------- */
    private toggleCtrlEnabled(form: UntypedFormGroup, controlName: string, enabled: boolean) {
        const c = form.get(controlName);
        if (!c) return;
        if (enabled) c.enable({emitEvent: false});
        else c.disable({emitEvent: false});
    }

    /**
     * Video special-case: subscribe primary categorical and toggle secondary categorical
     * and interval controls accordingly (no template [disabled] bindings).
     */
    private setupDynamicDisableSubscriptions(form: UntypedFormGroup, suffix: string) {
        if (!this.task.getVideoAttributes(this.documentIndex).length) return;

        const primary = this.getPrimaryCategoricalDimension();
        if (!primary || !(primary.scale instanceof ScaleCategorical)) return;

        const primaryKey = `${primary.name}_value${suffix}`;
        const primaryCtrl = form.get(primaryKey);
        if (!primaryCtrl) return;

        const intervalDim = this.getIntervalDimension();
        const secondary = this.getSecondaryCategoricalDimension();

        const apply = (val: any) => {
            // Enable when the "second" option is selected (matches prior logic)
            const onValue = (primary.scale as ScaleCategorical).mapping?.[1]?.value;
            const enable = val === onValue;

            if (intervalDim) {
                this.toggleCtrlEnabled(form, `${intervalDim.name}_value${suffix}`, enable);
            }
            if (secondary && secondary.name !== primary.name) {
                this.toggleCtrlEnabled(form, `${secondary.name}_value${suffix}`, enable);
                // If secondary is multi-select, also toggle the group
                const secListKey = `${secondary.name}_list${suffix}`;
                if (form.get(secListKey)) this.toggleCtrlEnabled(form, secListKey, enable);
            }
        };

        // Initial state + subsequent changes
        apply(primaryCtrl.value);
        primaryCtrl.valueChanges.subscribe(apply);
    }

    /*
     * Initializes form controls for evaluating the task's dimensions.
     * Used by the initialization method, where controlSuffix customizes post-assessment control names.
     * For the initial assessment, the suffix is ''. Otherwise '_post_{postAssessmentIndex}'.
     */
    public initializeControls(controlSuffix: string) {
        const controlsConfig: any = {};
        const previousAnswers = this.mostRecentDataRecord?.loadAnswers(controlSuffix !== '') ?? {};

        for (let index_dimension = 0; index_dimension < this.task.dimensions.length; index_dimension++) {
            const dimension: Dimension = this.task.dimensions[index_dimension];

            if (!this.task.checkCurrentTaskType(this.task.documents[this.documentIndex], dimension.task_type)) {
                continue;
            }

            const urlKey = `${dimension.name}_url`;
            const urlControlName = urlKey + controlSuffix;
            const savedUrl = previousAnswers[urlControlName];
            if (dimension.url && (typeof dimension.url === 'boolean' || dimension.url.enable || savedUrl)) {
                const previousUrl = controlSuffix ? this.getPreviousSearchEngineUrl(urlKey) : undefined;
                controlsConfig[urlControlName] = new UntypedFormControl(
                    savedUrl ?? previousUrl ?? previousAnswers[urlKey] ?? ''
                );
            }

            /* ───────────── NON-PAIRWISE ───────────── */
            if (!dimension.pairwise) {
                if (!this.checkIfDimensionIsEnabledForPostAssessment(dimension.name)) continue;

                if (dimension.scale) {
                    const answerValue = previousAnswers[`${dimension.name}_value${controlSuffix}`] ?? null;

                    if (dimension.scale.type === 'categorical') {
                        if ((dimension.scale as ScaleCategorical).multipleSelection) {
                            // Checkboxes group + value control
                            const listKey = `${dimension.name}_list${controlSuffix}`;
                            const savedChoices = previousAnswers[listKey] ?? answerValue;
                            const choices = typeof savedChoices === 'object' && savedChoices !== null
                                ? savedChoices as Record<number, unknown> : {};
                            const answers: Record<number, boolean> = {};
                            (dimension.scale as ScaleCategorical).mapping.forEach((_v, idx) => answers[idx] = choices[idx] === true);
                            controlsConfig[listKey] = this.formBuilder.group(answers);

                            controlsConfig[`${dimension.name}_value${controlSuffix}`] =
                                new UntypedFormControl(
                                    answerValue,
                                    [Validators.required]
                                );
                        } else {
                            controlsConfig[`${dimension.name}_value${controlSuffix}`] =
                                new UntypedFormControl(
                                    answerValue,
                                    [Validators.required]
                                );
                        }
                    }

                    if (dimension.scale.type === 'interval') {
                        controlsConfig[`${dimension.name}_value${controlSuffix}`] =
                            new UntypedFormControl(
                                answerValue,
                                [Validators.required]
                            );
                    }

                    if (dimension.scale.type === 'magnitude_estimation') {
                        controlsConfig[`${dimension.name}_value${controlSuffix}`] =
                            new UntypedFormControl(
                                answerValue,
                                [this.utilsService.numberGreaterThanValidator(((dimension.scale as ScaleMagnitude).min))]
                            );
                    }
                }

                if (dimension.justification) {
                    const answerJustification = previousAnswers[`${dimension.name}_justification${controlSuffix}`] || '';
                    controlsConfig[`${dimension.name}_justification${controlSuffix}`] =
                        new UntypedFormControl(
                            answerJustification,
                            control => this.validateJustification(control, dimension)
                        );
                }

                /* ───────────── PAIRWISE ───────────── */
            } else {
                const subdocs = (this.task.documents[this.documentIndex] as any)?.subdocuments || [];
                for (let j = 0; j < subdocs.length; j++) {
                    if (dimension.scale) {
                        const answerValue = previousAnswers[`${dimension.name}_value_element_${j}`] ?? null;

                        if (dimension.scale.type === 'categorical') {
                            controlsConfig[`${dimension.name}_value_element_${j}`] =
                                new UntypedFormControl(
                                    answerValue,
                                    [Validators.required]
                                );
                        }

                        if (dimension.scale.type === 'interval') {
                            controlsConfig[`${dimension.name}_value_element_${j}`] =
                                new UntypedFormControl(
                                    answerValue,
                                    [Validators.required]
                                );
                        }

                        if (dimension.scale.type === 'magnitude_estimation') {
                            controlsConfig[`${dimension.name}_value_element_${j}`] =
                                new UntypedFormControl(
                                    answerValue,
                                    [this.utilsService.numberGreaterThanValidator(((dimension.scale as ScaleMagnitude).min))]
                                );
                        }
                    }

                    if (dimension.justification) {
                        const answerJustification = previousAnswers[`${dimension.name}_justification_element_${j}`] || '';
                        controlsConfig[`${dimension.name}_justification_element_${j}`] =
                            new UntypedFormControl(
                                answerJustification,
                                control => this.validateJustification(control, dimension)
                            );
                    }
                }
            }
        }
        return controlsConfig;
    }

    ngOnInit() {
        this.task = this.sectionService.task;
        this.mostRecentDataRecord = this.task.mostRecentDataRecordsForDocuments[this.documentIndex];
        let assessForm: UntypedFormGroup | null = null;

        if (this.documentsForm[this.documentIndex]) {
            assessForm = this.documentsForm[this.documentIndex];
        } else {
            assessForm = this.formBuilder.group(this.initializeControls(''));
        }

        this.assessmentForm = assessForm!;
        this.setupDynamicDisableSubscriptions(this.assessmentForm, '');
        /* After wiring dynamic disables, clear any hidden 'No answer' preselection (video-categorical) */
        this.clearHiddenNoAnswerSelections(this.assessmentForm, '');

        this.formEmitter.emit({
            index: this.documentIndex,
            type: 'initial',
            form: this.assessmentForm
        });

        if (!this.postAssessment) return;

        const controlSuffix = `_post_${this.postAssessmentIndex}`;
        const cachedForm = this.documentsFormsAdditional?.[this.documentIndex]?.[this.postAssessmentIndex - 1];
        const savedAnswers = this.task.retrieveMostRecentAnswersForPostAssessment(this.documentIndex, this.postAssessmentIndex);

        if (cachedForm) {
            this.assessmentFormAdditional = cachedForm;
        } else if (Object.keys(savedAnswers).length > 0) {
            this.assessmentFormAdditional = this.formBuilder.group(this.initializeControls(controlSuffix));
        }

        if (this.assessmentFormAdditional) {
            this.setupDynamicDisableSubscriptions(this.assessmentFormAdditional, controlSuffix);
            this.clearHiddenNoAnswerSelections(this.assessmentFormAdditional, controlSuffix);
            this.formEmitter.emit({
                index: this.documentIndex,
                type: 'post',
                postAssessmentIndex: this.postAssessmentIndex,
                form: this.assessmentFormAdditional
            });
        } else if (this.followingAssessmentAllowed) {
            this.createPostAssessmentForm();
        }
    }

    ngOnChanges(changes: SimpleChanges) {
        if (changes['followingAssessmentAllowed']?.currentValue) {
            this.createPostAssessmentForm();
        }
    }

    private createPostAssessmentForm(): void {
        if (!this.postAssessment || !this.assessmentForm || this.assessmentFormAdditional) return;

        const controlSuffix = `_post_${this.postAssessmentIndex}`;
        const controlsConfig: Record<string, AbstractControl> = this.initializeControls(controlSuffix);
        const previousStep = this.postAssessmentIndex - 1;
        const previousSuffix = previousStep > 0 ? `_post_${previousStep}` : '';
        const previousForm = previousStep > 0
            ? this.documentsFormsAdditional?.[this.documentIndex]?.[previousStep - 1]
            : this.assessmentForm;
        const savedAnswers = this.mostRecentDataRecord?.loadAnswers(true) ?? {};

        for (const [controlName, control] of Object.entries(controlsConfig)) {
            if (!controlName.endsWith(controlSuffix) || Object.hasOwn(savedAnswers, controlName)) continue;
            const previousName = controlName.slice(0, -controlSuffix.length) + previousSuffix;
            const previousControl = previousForm?.get(previousName);
            if (previousControl) control.patchValue(previousControl.value);
        }

        this.assessmentFormAdditional = this.formBuilder.group(controlsConfig);
        this.setupDynamicDisableSubscriptions(this.assessmentFormAdditional, controlSuffix);
        /* Clear hidden 'No answer' in rebuilt post form */
        this.clearHiddenNoAnswerSelections(this.assessmentFormAdditional, controlSuffix);

        this.formEmitter.emit({
            index: this.documentIndex,
            type: 'post',
            postAssessmentIndex: this.postAssessmentIndex,
            form: this.assessmentFormAdditional
        });
    }

    public shouldShowValidation(form: UntypedFormGroup, controlPath: string): boolean {
        const c: AbstractControl | null = form?.get(controlPath) ?? null;
        if (!c) return false;
        return c.invalid && (c.touched || c.dirty || this.submitted);
    }

    public markGroupAsSubmitted(form: UntypedFormGroup): void {
        this.submitted = true;
        form?.markAllAsTouched();
        form?.updateValueAndValidity({onlySelf: false, emitEvent: false});
    }

    /* #################### CATEGORICAL DIMENSION CONTROLS FOR VIDEO TASKS #################### */
    public detectCategoricalDimensionOnChange(eventData: { value?: any; target?: any; }) {
        if (!this.task.getVideoAttributes(this.documentIndex).length) return;

        const primary = this.getPrimaryCategoricalDimension();
        const secondary = this.getSecondaryCategoricalDimension();
        const interval = this.getIntervalDimension();
        if (!(primary?.scale instanceof ScaleCategorical) || !(secondary?.scale instanceof ScaleCategorical) ||
            !(interval?.scale instanceof ScaleInterval)) return;

        const firstPrimary = primary.scale.mapping[0];
        if (!firstPrimary) return;
        const previousValue = this.assessmentForm.get(primary.name + '_value')?.value;
        const currentValue = String(Object.prototype.hasOwnProperty.call(eventData, 'value') ? eventData.value : eventData.target?.value);
        const timestamp = this.assessmentForm.get(interval.name + '_value');
        const label = this.assessmentForm.get(secondary.name + '_value');

        if (currentValue == firstPrimary.value) {
            timestamp?.setValue(interval.scale.min);
            const firstSecondary = secondary.scale.mapping[0];
            /* Avoid auto-selecting a hidden 'No answer'. */
            if (firstSecondary) label?.setValue(this.isNoAnswerMapping(firstSecondary) ? '' : firstSecondary.value);
        } else if (previousValue == firstPrimary.value) {
            timestamp?.setValue(null);
            label?.setValue('');
        }
    }

    /* Returns the subdocuments array for the given document index. */
    /* Defensive: the auto-generated Document may not declare 'subdocuments'. */
    public getSubdocumentsHelper(idx: number): any[] {
        const doc: any = this.task?.documents?.[idx];
        return Array.isArray(doc?.subdocuments) ? doc.subdocuments : [];
    }

    /* #################### INTERVAL DIMENSION CONTROLS FOR VIDEO TASKS #################### */

    public isVideoTimestampInterval(): boolean {
        return this.task.getVideoAttributes(this.documentIndex).length > 0 &&
            !!this.getPrimaryCategoricalDimension();
    }

    public isVideoTypeLabelCategorical(currentCategoricalDimension: Dimension): boolean {
        return currentCategoricalDimension.scale instanceof ScaleCategorical &&
            this.isVideoTimestampInterval() &&
            currentCategoricalDimension !== this.getPrimaryCategoricalDimension();
    }

    public videoTimestampVisualization(timestamp: number): string {
        const totalMilliseconds = Math.round(Number(timestamp) * 1000);
        if (!Number.isFinite(totalMilliseconds) || totalMilliseconds < 0) return '00:00.000';

        const minutes = Math.floor(totalMilliseconds / 60000);
        const seconds = Math.floor(totalMilliseconds / 1000) % 60;
        const milliseconds = totalMilliseconds % 1000;
        return `${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}.${String(milliseconds).padStart(3, '0')}`;
    }

    public seekVideoTimestamp(event: Event): void {
        const input = event.target as HTMLInputElement;
        const seconds = input.valueAsNumber;
        if (!Number.isFinite(seconds) || this.task.getVideoAttributes(this.documentIndex).length !== 1) return;

        const video = this.elementRef.nativeElement.closest('app-document')?.querySelector('video');
        if (!video || !Number.isFinite(video.duration)) return;
        video.currentTime = Math.min(Math.max(0, seconds), video.duration);
    }

    private getPrimaryCategoricalDimension(): Dimension | undefined {
        return this.filterDimensionsAccordingToTaskType(this.task.dimensions).find(dimension => dimension.scale?.type === 'categorical');
    }

    private getSecondaryCategoricalDimension(): Dimension | undefined {
        return this.filterDimensionsAccordingToTaskType(this.task.dimensions).filter(dimension => dimension.scale?.type === 'categorical')[1];
    }

    private getIntervalDimension(): Dimension | undefined {
        return this.filterDimensionsAccordingToTaskType(this.task.dimensions).find(dimension => dimension.scale?.type === 'interval');
    }

    /* =========================
     * "No answer" helpers
     * ========================= */
    private isNoAnswerMapping(mapping: any): boolean {
        const label = String(mapping?.label ?? '').trim().toLowerCase();
        const value = String(mapping?.value ?? '').trim().toLowerCase();

        if ((mapping as any)?.noAnswer === true) return true; /* explicit flag supported */

        /* label-based detection (robust to spaces/hyphens) */
        const normalized = label.replace(/[\s-]+/g, '');
        const looksNoLabel = normalized === 'noanswer' || label === 'n/a' || label === 'na' || label === 'none';

        /* value-based detection:
           allow "0" as no-answer only when label also says "No Answer" */
        const looksNoValue =
            value === '' || value === 'n/a' || value === 'na' || value === 'no_answer' || (value === '0' && looksNoLabel);

        return looksNoLabel || looksNoValue;
    }

    public shouldHideNoAnswer(dimension: Dimension, mapping: any): boolean {
        return this.isVideoTypeLabelCategorical(dimension) && this.isNoAnswerMapping(mapping);
    }

    /* Support both camelCase/snake_case config */
    public isMulti(scale: any): boolean {
        return !!(scale?.multipleSelection ?? scale?.multiple_selection);
    }

    /* If a hidden "No answer" is preselected, clear it to keep validation sane */
    private clearHiddenNoAnswerSelections(form: UntypedFormGroup, suffix: string): void {
        if (!form) return;
        for (const d of (this.task?.dimensions ?? [])) {
            if (!(d?.scale instanceof ScaleCategorical)) continue;
            if (!this.isVideoTypeLabelCategorical(d)) continue;

            const ctrlName = `${d.name}_value${suffix}`;
            const ctrl = form.get(ctrlName);
            if (!ctrl) continue;

            const current = String(ctrl.value ?? '');
            const noAnsValues = (d.scale as ScaleCategorical).mapping
                .filter(m => this.isNoAnswerMapping(m))
                .map(m => String(m.value ?? ''));

            if (noAnsValues.includes(current)) {
                ctrl.reset(null, { emitEvent: false });
            }
        }
    }

    /* #################### POST ASSESSMENT #################### */
    public checkIfDimensionIsEnabledForPostAssessment(name: string) {
        let enabled = true;
        if (!this.postAssessmentIndex && this.task.getFirstPostAssessmentStepInWhichDimensionAppears(name) > 0) {
            enabled = false;
        }
        if (this.postAssessmentIndex && !this.task.getAllPostAssessmentStepsInWhichDimensionAppears(name).includes(this.postAssessmentIndex - 1)) {
            enabled = false;
        }
        return enabled;
    }

    /**
     * Returns only the dimensions valid for the CURRENT document's task type.
     * Internally relies on:
     *   task.checkCurrentTaskType(task.documents[documentIndex], dimension.task_type)
     *
     * Behavior:
     *  - For MAIN documents:     keeps dimensions whose task_type is main or both.
     *  - For TRAINING documents: keeps dimensions whose task_type is training or both.
     *
     * This is the step that ensures TRAINING dimensions render when the current
     * document is a training doc (and likewise for main docs).
     */
    public filterDimensionsAccordingToTaskType(dimensions: Array<Dimension>): Array<Dimension> {
        const filtered: Array<Dimension> = [];
        for (const dimension of dimensions) {
            if (this.task.checkCurrentTaskType(this.task.documents[this.documentIndex], dimension.task_type)) {
                filtered.push(dimension);
            }
        }
        return filtered;
    }

    public getFirstMatrixDimensionWithScale(dims: Array<Dimension>): (Dimension & {scale: ScaleCategorical}) | null {
        if (!Array.isArray(dims)) return null;
        return dims.find((dimension): dimension is Dimension & {scale: ScaleCategorical} => {
            const scale = dimension?.scale;
            return scale !== null && typeof scale === 'object' && 'mapping' in scale &&
                Array.isArray(scale.mapping) && scale.mapping.length > 0;
        }) ?? null;
    }


    /* #################### JUSTIFICATION #################### */
    public validateJustification(control: AbstractControl, dimension: Dimension) {
        const words = String(control.value ?? '').split(/\s+/).filter(Boolean);
        if (!words.length) return {required: true};

        const selectedResponses = this.task.searchEngineSelectedResponses?.[this.documentIndex];
        if (selectedResponses?.['amount'] > 0) {
            const selectedUrl = Object.values(selectedResponses['data']).at(-1)?.['response']?.['url'];
            if (words.includes(selectedUrl)) {
                return {invalid: 'You cannot use the selected search engine url as part of the justification.'};
            }
        }

        const minWords = dimension.justification?.min_words ?? 0;
        return words.length < minWords ? {longer: 'This is not valid.'} : null;
    }

    /* #################### SEARCH ENGINE INTERACTION #################### */
    public verifyUrlSelection(position: string, assessmentForm: UntypedFormGroup, controlSuffix: string) {
        if (!controlSuffix) return this.task.hasRequiredSearchSources(this.documentIndex, [assessmentForm], position);

        const previousForms = this.documentsFormsAdditional?.[this.documentIndex]?.slice(0, this.postAssessmentIndex - 1) ?? [];
        const forms = [this.assessmentForm, ...previousForms];
        forms[this.postAssessmentIndex] = assessmentForm;
        return this.task.hasRequiredSearchSources(this.documentIndex, forms, position);
    }

    private getPreviousSearchEngineUrl(urlKey: string): string | undefined {
        const previousForms = this.documentsFormsAdditional?.[this.documentIndex];
        for (let index = this.postAssessmentIndex - 1; index > 0; index--) {
            const url = previousForms?.[index - 1]?.get(`${urlKey}_post_${index}`)?.value;
            if (url) return url;
        }
        return this.documentsForm[this.documentIndex]?.get(urlKey)?.value;
    }

    /* #################### CHECKBOX-BASED CONTROL #################### */
    public handleCheckbox(checked: boolean, dimension: Dimension, index: number, assessmentForm: UntypedFormGroup, controlSuffix: string) {
        const formGroup = assessmentForm.get(`${dimension.name}_list${controlSuffix}`);
        const formControl = assessmentForm.get(`${dimension.name}_value${controlSuffix}`);
        if (!formGroup || !formControl) return;

        formGroup.get(index.toString())?.setValue(checked);
        const choices = formGroup.value;
        formControl.setValue(Object.values(choices).some(Boolean) ? choices : '');
        formControl.markAsTouched();
        this.task.storeDimensionValue({value: formControl.value}, this.documentIndex, dimension.index, this.postAssessmentIndex, false);
    }

    /* #################### PAIRWISE ASSESSMENT #################### */
    public unlockNextDimension(documentIndex: number, dimensionIndex: number) {
        if (dimensionIndex == 0) {
            return this.task.documentsPairwiseSelection[documentIndex][0] == true ||
                this.task.documentsPairwiseSelection[documentIndex][1] == true;
        } else {
            return this.task.dimensionsPairwiseSelection[documentIndex][dimensionIndex - 1][0] == true &&
                this.task.dimensionsPairwiseSelection[documentIndex][dimensionIndex - 1][1] == true;
        }
    }

    public updateDimensionValueSelection(documentIndex: number, dimensionIndex: number, elementIndex: number) {
        if (dimensionIndex < this.task.dimensionsAmount) {
            this.task.dimensionsPairwiseSelection[documentIndex][dimensionIndex][elementIndex] = true;
        }
    }

}
