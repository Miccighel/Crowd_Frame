/* Core */
import {ChangeDetectorRef, Component, DestroyRef, EventEmitter, inject, OnInit, Output, ChangeDetectionStrategy} from "@angular/core";
import {HttpErrorResponse} from "@angular/common/http";
import {takeUntilDestroyed} from "@angular/core/rxjs-interop";
import {catchError, exhaustMap, finalize, map, of, Subscription, tap, timeout, TimeoutError, timer} from "rxjs";
import {UntypedFormArray, UntypedFormBuilder, UntypedFormGroup, Validators} from "@angular/forms";
/* Services */
import {ConfigService} from "../../../../services/config.service";
import {LocalStorageService} from "../../../../services/local-storage.service";
import {NgxUiLoaderService} from "ngx-ui-loader";
import {UtilsService} from "../../../../services/utils.service";
import {HitsSolverService} from "../../../../services/hits-solver.service";
import {ReadFile, ReadMode} from "ngx-file-helpers";
/* Models */
import type {Hit, HitDocument} from "../../../../models/skeleton/hit";
import {
    AttributeMain,
    type CountdownAttributeValue,
    type CountdownPositionValue,
    DocumentCategory,
    TaskSettings,
    type TaskSettingsConfig
} from "../../../../models/skeleton/task-settings";
import {S3Service} from "../../../../services/aws/s3.service";

interface AnnotatorType {
    value: string;
    viewValue: string;
}

interface ModalityType {
    value: string;
    viewValue: string;
}

@Component({
    selector: "app-task-settings-step",
    templateUrl: "./task-settings-step.component.html",
    styleUrls: ["../../generator.component.scss"],
    changeDetection: ChangeDetectionStrategy.Eager,
    standalone: false
})
export class TaskSettingsStepComponent implements OnInit {
    configService: ConfigService;
    /* Service which wraps the interaction with S3 */
    S3Service: S3Service;
    /* Service which wraps the interaction with browser's local storage */
    localStorageService: LocalStorageService;
    /* Service which wraps the interaction with the Hits solver*/
    HitsSolverService: HitsSolverService;
    /* Service to provide loading screens */
    ngxService: NgxUiLoaderService;
    utilsService: UtilsService;

    /* STEP #6 - Task Settings */
    dataStored: TaskSettings;
    private settingsSource: Partial<TaskSettingsConfig> = {};
    formStep: UntypedFormGroup;

    annotatorTypes: AnnotatorType[] = [
        {value: "options", viewValue: $localize`:@@generatorAnnotatorOptions:Options`},
        {value: "laws", viewValue: $localize`:@@generatorAnnotatorLaws:Laws`}
    ];
    modalityTypes: ModalityType[] = [
        {value: "pointwise", viewValue: $localize`:@@generatorAssessmentPointwise:Pointwise`},
        {value: "pairwise", viewValue: $localize`:@@generatorAssessmentPairwise:Pairwise`}
    ];
    countdownBehavior: ModalityType[] = [
        {value: "disable_forms", viewValue: $localize`:@@generatorCountdownDisableForms:Disable Forms`},
        {value: "hide_attributes", viewValue: $localize`:@@generatorCountdownHideAttributes:Hide Attributes`}
    ];
    additionalTimeModalities: ModalityType[] = [
        {value: "attribute", viewValue: $localize`:@@generatorCountdownByAttribute:Attribute`},
        {value: "position", viewValue: $localize`:@@generatorCountdownByPosition:Position`}
    ];

    batchesTree: Array<JSON>;
    batchesTreeInitialization: boolean;
    annotatorOptionColors: string[];

    /* Variables to handle hits file upload */
    hitsFile: ReadFile;
    hitsFileName: string;
    hitsParsed: Hit[];
    hitsParsedString: string;

    /* SAFER typings (fixed) */
    hitsAttributes: string[] = [];
    documentFields: string[] = [];
    hitsAttributesValues: Record<string, any[]> = {};
    hitsPositions: number;
    hitsSize: number;
    hitsDetected: number;
    readMode: ReadMode;

    /* Variables to handle docs file upload */
    docsFile: ReadFile;
    docsFileName: string;
    docsParsed: HitDocument[];
    docsParsedString: string;

    /* SAFER typings (fixed) */
    docsCategories: string[] = [];
    docsCategoriesValues: Record<string, any[]> = {};

    docsSize: number;
    docsDetected: number;
    errorMessage: string;
    solutionStatus: string;
    solverStatus: boolean;
    solverPending = false;
    private readonly destroyRef = inject(DestroyRef);
    private readonly solverLoaderId = "hit-solver";
    private solverRequest?: Subscription;
    hitDimension: number;

    configurationSerialized: string;

    @Output() formEmitter = new EventEmitter<UntypedFormGroup>();
    @Output() modalityEmitter = new EventEmitter<string>();

    /* trackBy for stable indices inside FormArray loops (prevents path glitches during CD) */
    trackByIndex = (i: number) => i;

    constructor(
        localStorageService: LocalStorageService,
        configService: ConfigService,
        S3Service: S3Service,
        ngxService: NgxUiLoaderService,
        HitsSolverService: HitsSolverService,
        utilsService: UtilsService,
        private _formBuilder: UntypedFormBuilder,
        private cd: ChangeDetectorRef
    ) {
        this.configService = configService;
        this.S3Service = S3Service;
        this.localStorageService = localStorageService;
        this.ngxService = ngxService;
        this.HitsSolverService = HitsSolverService;
        this.solverStatus = false;
        if (this.solverEnabled) this.initHitSolver();
        this.utilsService = utilsService;
        this.initializeControls();
    }

    /* ───────────────────────── Helpers (new) ───────────────────────── */

    /** Ensure a key exists as an array in a record and return it */
    private ensureArrayBucket<T>(map: Record<string, T[]>, key: string): T[] {
        return (map[key] ??= []);
    }

    /** Push into array if not already present (strict equality) */
    private pushUnique<T>(arr: T[], value: T): void {
        if (!arr.includes(value)) arr.push(value);
    }

    /* ───────────────────────── Solver init ───────────────────────── */

    get solverEnabled(): boolean {
        const environment = this.configService.environment;
        return !environment.production && !!environment.hit_solver_endpoint && environment.hit_solver_endpoint !== "None";
    }

    private initHitSolver() {
        timer(0, 5000).pipe(
            exhaustMap(() => this.HitsSolverService.getSolverConfiguration(this.configService).pipe(
                timeout({first: 5000}),
                catchError(() => of(null))
            )),
            takeUntilDestroyed(this.destroyRef)
        ).subscribe(response => {
            this.solverStatus = Array.isArray(response?.runners) && typeof response.runners[0] === "string"
                && response.runners[0].startsWith("/runner/");
            if (this.solverStatus) this.HitsSolverService.setRunners(response);
            this.cd.markForCheck();
        });
    }

    /* ───────────────────────── Forms bootstrap ───────────────────────── */

    public initializeControls() {
        /* Build a minimal, valid scaffold to avoid null parent errors in the template */
        this.dataStored = new TaskSettings();
        this.formStep = this._formBuilder.group({
            modality: "",
            require_video_completion: false,
            restrictWorkerFields: false,
            worker_document_fields: [[]],
            allowed_tries: "",
            time_check_amount: "",
            time_assessment: "",
            documents: this._formBuilder.group({
                min_docs_repetitions: 1,
                doc_categories: this._formBuilder.array([]),
                workers_number: ""
            }),
            attributes: this._formBuilder.array([]),
            setAnnotator: false,
            annotator: this._formBuilder.group({
                type: "",
                values: this._formBuilder.array([])
            }),
            setCountdownTime: "",
            countdown_time: "",
            countdown_behavior: "",
            setAdditionalTimes: "",
            countdown_modality: "",
            countdown_attribute: "",
            countdown_attribute_values: this._formBuilder.array([]),
            countdown_position_values: this._formBuilder.array([]),
            messages: this._formBuilder.array([]),
            logger: false,
            logger_option: false,
            server_endpoint: ""
        });
        this.hitDimension = 0;
        this.errorMessage = "";
        this.solutionStatus = "";
        /* Read mode during hits file upload*/
        this.readMode = ReadMode.Text;
    }

    /* ───────────────────────── Getters used in template (stable paths) ───────────────────────── */

    /* These getters provide a single source of truth for parent groups/arrays used in loops */
    get documentsFG(): UntypedFormGroup {
        return this.formStep.get("documents") as UntypedFormGroup;
    }

    get docCategoriesFA(): UntypedFormArray {
        return this.documentsFG.get("doc_categories") as UntypedFormArray;
    }

    get attributesFA(): UntypedFormArray {
        return this.formStep.get("attributes") as UntypedFormArray;
    }

    get annotatorFG(): UntypedFormGroup {
        return this.formStep.get("annotator") as UntypedFormGroup;
    }

    get annotatorValuesFA(): UntypedFormArray {
        return this.annotatorFG.get("values") as UntypedFormArray;
    }

    get countdownAttrValuesFA(): UntypedFormArray {
        return this.formStep.get("countdown_attribute_values") as UntypedFormArray;
    }

    get countdownPosValuesFA(): UntypedFormArray {
        return this.formStep.get("countdown_position_values") as UntypedFormArray;
    }

    get messagesFA(): UntypedFormArray {
        return this.formStep.get("messages") as UntypedFormArray;
    }

    /* Keep original helpers for backwards compatibility in TS (template now prefers getters) */
    hitAttributes() {
        return this.attributesFA;
    }

    documentsOptions(): UntypedFormGroup {
        return this.documentsFG;
    }

    docCategories(): UntypedFormArray {
        return this.docCategoriesFA;
    }

    docCategory(valueIndex: number) {
        return this.docCategoriesFA?.at(valueIndex);
    }

    annotator() {
        return this.annotatorFG;
    }

    annotatorOptionValues(): UntypedFormArray {
        return this.annotatorValuesFA;
    }

    countdownAttributeValues() {
        return this.countdownAttrValuesFA;
    }

    countdownPositionValues() {
        return this.countdownPosValuesFA;
    }

    messages() {
        return this.messagesFA;
    }

    /* ───────────────────────── Lifecycle ───────────────────────── */

    public async ngOnInit() {
        this.cancelSolverRequest();
        /* Load dataStored either from local storage or S3 */
        let serializedTaskSettings = this.localStorageService.getItem("task-settings");
        if (!serializedTaskSettings) this.initializeControls();
        const rawTaskSettings: TaskSettingsConfig = serializedTaskSettings
            ? JSON.parse(serializedTaskSettings)
            : await this.S3Service.downloadTaskSettings(this.configService.environment);
        this.settingsSource = JSON.parse(JSON.stringify(rawTaskSettings));
        this.dataStored = new TaskSettings(rawTaskSettings);
        this.localStorageService.setItem(`task-settings`, JSON.stringify(rawTaskSettings));

        /* Seed annotator colors if present */
        this.annotatorOptionColors = ["#FFFF7B"];
        if (this.dataStored.annotator) {
            if (this.dataStored.annotator.type == "options") {
                if (this.dataStored.annotator.values.length > 0) {
                    this.annotatorOptionColors = [];
                    this.dataStored.annotator.values.forEach((optionValue, _optionValueIndex) => {
                        this.annotatorOptionColors.push(optionValue["color"]);
                    });
                }
            }
        }

        /* Recreate the form with validators and arrays in place */
        this.formStep = this._formBuilder.group({
            modality: [this.dataStored ? (this.dataStored.modality ? this.dataStored.modality : "") : "", [Validators.required]],
            require_video_completion: this.dataStored.require_video_completion,
            restrictWorkerFields: "worker_document_fields" in rawTaskSettings,
            worker_document_fields: [rawTaskSettings.worker_document_fields?.filter(name => name !== "id") ?? []],
            allowed_tries: [
                this.dataStored ? (this.dataStored.allowed_tries ? this.dataStored.allowed_tries : "") : "",
                [Validators.required]
            ],
            time_check_amount: [
                this.dataStored?.time_check_amount ?? "",
                [Validators.required]
            ],
            time_assessment: [
                this.dataStored ? (this.dataStored.time_assessment ? this.dataStored.time_assessment : "") : "",
                [Validators.required]
            ],
            documents: this._formBuilder.group({
                min_docs_repetitions: 1,
                doc_categories: this._formBuilder.array([]),
                workers_number: ""
            }),
            attributes: this._formBuilder.array([]),
            setAnnotator: !!this.dataStored.annotator,
            annotator: this._formBuilder.group({
                type: this.dataStored.annotator ? (this.dataStored.annotator.type ? this.dataStored.annotator.type : "") : "",
                values: this._formBuilder.array([])
            }),
            setCountdownTime: this.dataStored.countdownEnabled,
            countdown_time: this.dataStored.countdownTime ?? "",
            countdown_behavior: this.dataStored.countdown_behavior ? this.dataStored.countdown_behavior : "",
            setAdditionalTimes: this.dataStored.countdown_modality ? true : "",
            countdown_modality: this.dataStored.countdown_modality
                ? this.dataStored.countdown_modality
                : "",
            countdown_attribute: this.dataStored.countdown_attribute ? this.dataStored.countdown_attribute : "",
            countdown_attribute_values: this._formBuilder.array([]),
            countdown_position_values: this._formBuilder.array([]),
            messages: this._formBuilder.array([]),
            logger: !!this.dataStored.logger_enable,
            logger_option: this.dataStored.logger_options,
            server_endpoint: this.dataStored.logger_server_endpoint ? this.dataStored.logger_server_endpoint : ""
        });

        /* Emit modality if present */
        if (this.dataStored.modality) this.emitModality(this.dataStored.modality);

        /* Restore messages */
        if (this.dataStored.messages)
            if (this.dataStored.messages.length > 0)
                this.dataStored.messages.forEach((message, _messageIndex) => this.addMessage(message));

        /* Restore annotator options */
        if (this.dataStored.annotator)
            if (this.dataStored.annotator.type == "options")
                this.dataStored.annotator.values.forEach((optionValue, _optionValueIndex) => this.addOptionValue(optionValue));

        /* Restore additional times */
        if (this.dataStored.countdownEnabled) {
            if (this.dataStored.countdown_modality == "attribute") {
                if (this.dataStored.countdown_attribute_values) {
                    for (let countdownAttribute of this.dataStored.countdown_attribute_values) {
                        this.updateCountdownAttribute(countdownAttribute);
                    }
                }
            }
        }
        if (this.dataStored.countdownEnabled) {
            if (this.dataStored.countdown_modality == "position") {
                if (this.dataStored.countdown_position_values) {
                    for (let countdownPosition of this.dataStored.countdown_position_values) {
                        this.updateCountdownPosition(countdownPosition);
                    }
                }
            }
        }

        /* Load hits (populates attributes form array safely) */
        await this.loadHits();

        this.formStep.setValidators(() => this.missingWorkerFields.length ? {workerFields: true} : null);
        this.formStep.updateValueAndValidity();

        /* Persist every change */
        this.formStep.valueChanges.subscribe((_form) => {
            this.serializeConfiguration();
        });
        this.serializeConfiguration();

        /* Pass form to parent */
        this.formEmitter.emit(this.formStep);
    }

    /* ───────────────────────── Hits load (hardened) ───────────────────────── */

    async loadHits() {
        let hits: Hit[] | undefined;
        try {
            const raw = this.localStorageService.getItem("hits");
            hits = raw ? JSON.parse(raw) : undefined;
        } catch {
            // ignore
        }

        if (!Array.isArray(hits)) {
            try {
                hits = await this.S3Service.downloadHits(this.configService.environment);
            } catch {
                hits = [];
            }
        }

        this.localStorageService.setItem(`hits`, JSON.stringify(hits));
        this.updateHitsFile(hits);
    }

    emitModality(data: any) {
        /* If the select emits just the string value, support both shapes */
        const value = typeof data === "string" ? data : data?.value;
        this.modalityEmitter.emit(value);
    }

    loadHitsFromResponse(hits: Hit[]) {
        this.localStorageService.setItem(`hits`, JSON.stringify(hits));
        this.hitsFile = undefined;
        this.updateHitsFile(hits);
    }

    updateLogger() {
        if (this.formStep?.get("logger").value == true) {
            this.formStep?.get("server_endpoint")?.addValidators([Validators.required]);
        } else {
            this.formStep?.get("server_endpoint")?.clearValidators();
        }
        this.formStep?.get("server_endpoint")?.updateValueAndValidity();
    }

    updateLoggerOption(el: string, action: string) {
        const current = this.formStep?.get("logger_option").value ?? {};
        const truthValue = current[el]?.[action] != true;
        if (action == "general") {
            for (let key in current[el]) {
                current[el][key] = truthValue;
            }
            this.formStep?.get("logger_option")?.setValue(current);
        } else {
            current[el][action] = truthValue;
            this.formStep?.get("logger_option")?.setValue(current);
        }
    }

    get loggerOptionValue(): { [key: string]: { [key: string]: boolean } } {
        return this.formStep.get("logger_option")?.value ?? {};
    }

    updateServerEndpoint() {
        return this.formStep?.get("server_endpoint").value;
    }

    /* ───────────────────────── updateHitsFile (fixed) ───────────────────────── */

    updateHitsFile(hits: Hit[] | null = null) {
        this.hitsParsed = hits ?? (JSON.parse(this.hitsFile.content) as Hit[]);
        this.hitsParsedString = JSON.stringify(this.hitsParsed);

        if (!hits) {
            this.localStorageService.setItem(`hits`, this.hitsParsedString);
        }

        if (this.hitsParsed?.length > 0) {
            const h0: Partial<Hit> = this.hitsParsed[0] ?? {};
            const valid =
                Array.isArray(h0.documents) &&
                "token_input" in h0 &&
                "token_output" in h0 &&
                "unit_id" in h0;
            this.hitsDetected = valid ? this.hitsParsed.length : 0;
        } else {
            this.hitsDetected = 0;
        }

        /* Reset attributes model */
        this.hitsAttributes = [];
        this.documentFields = [];
        this.hitsAttributesValues = {};
        this.hitsPositions = 0;

        if (this.hitsDetected > 0) {
            const copy: Hit[] = JSON.parse(JSON.stringify(this.hitsParsed));

            const firstDocs: HitDocument[] = Array.isArray(copy[0]?.documents) ? copy[0].documents : [];
            this.hitsPositions = firstDocs.length;

            /* Walk every document of every hit, discover attributes + distinct values safely */
            for (const hit of copy) {
                const docs: HitDocument[] = Array.isArray(hit?.documents) ? hit.documents : [];
                for (const doc of docs) {
                    for (const name of Object.keys(doc ?? {})) {
                        if (name !== "id") this.pushUnique(this.documentFields, name);
                    }
                    const statements = doc?.['statements'];
                    if (Array.isArray(statements) && statements[0] && typeof statements[0] === "object") {
                        for (const [attr, val] of Object.entries(statements[0])) {
                            if (!this.hitsAttributes.includes(attr)) this.hitsAttributes.push(attr);
                            const bucket = this.ensureArrayBucket(this.hitsAttributesValues, attr);
                            this.pushUnique(bucket, val);
                        }
                    } else if (doc && typeof doc === "object") {
                        for (const [attr, val] of Object.entries(doc)) {
                            if (!this.hitsAttributes.includes(attr)) this.hitsAttributes.push(attr);
                            const bucket = this.ensureArrayBucket(this.hitsAttributesValues, attr);
                            this.pushUnique(bucket, val);
                        }
                    }
                }
            }
        }

        /* Restore attributes by name; HIT keys may have a different order. */
        const storedAttributes = this.dataStored?.attributesMain ?? [];
        const storedNames = storedAttributes.map(attribute => attribute.name)
            .filter(name => this.hitsAttributes.includes(name));
        this.hitsAttributes = [...storedNames, ...this.hitsAttributes.filter(name => !storedNames.includes(name))];

        /* Rebuild form array for attributes with stable parent path */
        this.attributesFA.clear({emitEvent: true});
        for (let i = 0; i < this.hitsAttributes.length; i++) {
            const existing = storedAttributes.find(attribute => attribute.name === this.hitsAttributes[i]);
            this.addHitAttribute(this.hitsAttributes[i], existing ?? null);
        }

        /* File meta */
        if (this.hitsFile) {
            this.hitsSize = Math.round(this.hitsFile.size / 1024);
            this.hitsFileName = this.hitsFile.name;
        } else {
            this.hitsSize = Math.round((this.hitsParsedString?.length ?? 0) / 1024);
            this.hitsFileName = "hits.json";
        }
    }

    /* ───────────────────────── Docs parsing ───────────────────────── */

    selectDocsFile(file: ReadFile) {
        this.cancelSolverRequest();
        this.docsFile = file;
        this.docsDetected = 0;
        this.errorMessage = "";
    }

    updateDocsFile(docs: unknown = undefined) {
        this.docsParsed = [];
        this.errorMessage = "";
        try {
            const source = docs === undefined ? JSON.parse(this.docsFile.content) : docs;
            this.docsParsed = this.HitsSolverService.validateDocuments(source).documents;
        } catch (error) {
            if (error instanceof SyntaxError) {
                this.errorMessage = $localize`:@@solverInvalidJson:The document file is not valid JSON.`;
            } else {
                const message = error && typeof error === "object" && "message" in error ? error.message : error;
                this.errorMessage = String(message);
            }
        }
        this.docsParsedString = JSON.stringify(this.docsParsed);
        this.docsDetected = this.docsParsed.length;

        /* Clear & repopulate categories safely */
        this.resetCategorySelection();
        this.docCategoriesFA.clear({emitEvent: true});

        this.docsCategories = [];
        this.docsCategoriesValues = {};

        if (this.docsDetected > 0) {
            const docsCopy: HitDocument[] = JSON.parse(JSON.stringify(this.docsParsed));
            const doc_sample = docsCopy[0] ?? {};

            for (let attribute in doc_sample) {
                if (!this.docsCategories.includes(attribute)) {
                    this.docsCategories.push(attribute);
                    this.docsCategoriesValues[attribute] = [];
                }
            }

            for (let doc of docsCopy) {
                Object.entries(doc).forEach(([attribute, value]) => {
                    if (this.docsCategories.includes(attribute)) {
                        const bucket = this.ensureArrayBucket(this.docsCategoriesValues, attribute);
                        this.pushUnique(bucket, value);
                    }
                });
            }

            this.documentsFG
                ?.get("min_docs_repetitions")
                .valueChanges?.subscribe((data) => {
                if (data != null) this.updateWorkerNumber(data);
            });

            let VALUES_LIMIT = 6;

            this.docsCategories.forEach((category) => {
                if ((this.docsCategoriesValues[category] ?? []).length <= VALUES_LIMIT) {
                    this.addDocCategory(
                        category,
                        new DocumentCategory(category, (this.docsCategoriesValues[category] ?? []).length, 0),
                        this.categoryIsBalanced(category)
                    );
                }
            });

            for (let category of this.docCategoriesFA.controls) {
                if (!this?.categoryIsBalanced(category?.get("name").value)) category?.get("selected")?.disable();
            }
            this.resetWorkerAssignment();

            if (this.docCategoriesFA.length == 0) {
                this.docsDetected = 0;
                this.errorMessage = $localize`:@@solverNoBalancedCategory:There's no category with a balanced number of documents.`;
            }
        }

        if (this.docsFile) {
            this.docsSize = Math.round(this.docsFile.size / 1024);
            this.docsFileName = this.docsFile.name;
        } else {
            this.docsSize = Math.round((this.docsParsedString?.length ?? 0) / 1024);
            this.docsFileName = "docs.json";
        }
        this.solutionStatus = "";
    }

    get missingWorkerFields(): string[] {
        if (!this.formStep.get("restrictWorkerFields")?.value) return [];
        const selected = this.formStep.get("worker_document_fields").value as string[];
        const required = new Set<string>();
        for (const attribute of this.attributesFA.controls) {
            const {name, show} = attribute.value;
            if (show !== false && (!Array.isArray(show) || show.length) && this.documentFields.includes(name)) {
                required.add(name);
            }
        }
        if (this.formStep.get("modality").value === "pairwise" && this.documentFields.includes("subdocuments")) {
            required.add("subdocuments");
        }
        const post = this.settingsSource.post_assessment;
        if (post && typeof post === "object") {
            for (const attribute of post.attributes ?? []) {
                if (this.documentFields.includes(attribute.name)) required.add(attribute.name);
            }
        }
        const form = this.formStep.value;
        if (form.setCountdownTime && form.setAdditionalTimes && form.countdown_modality === "attribute") {
            required.add(form.countdown_attribute);
        }
        if (this.documentFields.includes("video_duration") && this.dataStored.attributesMain.some(attr => attr.is_video)) {
            required.add("video_duration");
        }
        return [...required].filter(name => name && name !== "id" && !selected.includes(name));
    }

    addHitAttribute(name: string, attribute: AttributeMain = null) {
        this.attributesFA?.push(
            this._formBuilder?.group({
                name: attribute ? attribute.name : name,
                name_pretty: attribute ? (attribute.name_pretty ? attribute.name_pretty : "") : "",
                show: [attribute ? attribute.show : !this.formStep.get("restrictWorkerFields").value],
                annotate: attribute ? (this.formStep?.get("setAnnotator").value ? attribute.annotate : false) : false,
                required: attribute ? (this.formStep?.get("setAnnotator").value ? attribute.required : false) : false
            })
        );
        this.resetHitAttributes();
    }

    resetHitAttributes() {
        for (let attribute of this.attributesFA.controls) {
            if (this.formStep?.get("setAnnotator").value == false) {
                attribute?.get("annotate")?.disable();
                attribute?.get("annotate")?.setValue(false);
                attribute?.get("required")?.disable();
                attribute?.get("required")?.setValue(false);
            } else {
                attribute?.get("annotate")?.enable();
                attribute?.get("required")?.enable();
            }
        }
    }

    updateHitAttribute(attributeIndex: number) {
        let attribute = this.attributesFA?.at(attributeIndex);
        if (attribute?.get("show").value == true) {
            attribute?.get("annotate")?.enable();
            attribute?.get("required")?.enable();
        } else {
            attribute?.get("annotate")?.disable();
            attribute?.get("required")?.disable();
            attribute?.get("annotate")?.setValue(false);
            attribute?.get("required")?.setValue(false);
        }
        if (attribute?.get("annotate").value == true) {
            attribute?.get("required")?.enable();
        } else {
            attribute?.get("required")?.disable();
            attribute?.get("required")?.setValue(false);
        }
        this.resetHitAttributes();
    }

    getCategoryReport(category: string) {
        let report = "";
        let MAX_VALUE_LENGTH = 12;
        (this.docsCategoriesValues[category] ?? []).forEach((element) => {
            let docs: HitDocument[] = [];
            for (let doc of this.docsParsed ?? []) {
                if (doc[category] == element) docs.push(doc);
            }
            const el = element
                ? (element.length > 0 ? (element.length > MAX_VALUE_LENGTH ? element.substring(0, MAX_VALUE_LENGTH) + ".." : element) : "NO VALUE")
                : "NO VALUE";
            report += report == "" ? `${el}: ${docs.length} documents` : `\n ${el}: ${docs.length} documents`;
        });
        return report;
    }

    addDocCategory(name: string, category: DocumentCategory = null, balanced: boolean) {
        this.docCategoriesFA.push(
            this._formBuilder.group({
                name: name,
                name_pretty: category ? (category.name_pretty ? category.name_pretty : name) : name,
                values_number: category ? (category.values_number ? category.values_number : 0) : 0,
                selected: category ? (category.selected ? category.selected : false) : false,
                worker_assignment: category ? (category.worker_assignment ? category.worker_assignment : 0) : 0,
                balanced: balanced
            })
        );
    }

    resetWorkerAssignment() {
        for (let category of this.docCategoriesFA.controls) {
            category?.get("worker_assignment")?.disable();
        }
    }

    updateDocCategory(categoryIndex: number) {
        let category = this.docCategoriesFA?.at(categoryIndex);
        if (category?.get("selected").value == true) {
            category?.get("worker_assignment")?.enable();
            category?.get("worker_assignment")?.setValue(1);
        } else {
            category?.get("worker_assignment")?.setValue(0);
            category?.get("worker_assignment")?.disable();
        }
    }

    /* (fixed) Safe + defensive */
    categoryIsBalanced(category: string): boolean {
        const values = this.docsCategoriesValues?.[category] ?? [];
        if (!values.length || !Array.isArray(this.docsParsed)) return false;

        const counts: number[] = [];
        for (const v of values) {
            let n = 0;
            for (const doc of this.docsParsed) if (doc?.[category] === v) n++;
            counts.push(n);
        }
        return counts.length > 0 && counts.every((el) => el === counts[0]);
    }

    checkCategoriesSelection() {
        // This array stores the number of documents to be judged for each selected category
        let hitDimensions: number[] = [];
        for (let category of this.docCategoriesFA.controls) {
            if (category?.get("selected").value == true) {
                let name = category?.get("name").value;
                let worker_assignment = Math?.round(category?.get("worker_assignment").value);
                let values = (this.docsCategoriesValues[name] ?? []).length;
                hitDimensions.push(worker_assignment * values);
            }
        }
        if (hitDimensions.length == 0) {
            this.hitDimension = 0;
        }
        if (hitDimensions.length > 0) {
            if (hitDimensions.every((val, _i, arr) => val == arr[0]) && hitDimensions[0] > 0) {
                this.hitDimension = hitDimensions[0];
                for (let category of this.docCategoriesFA.controls) {
                    category?.get("selected")?.disable();
                    category?.get("worker_assignment")?.disable();
                }
                let min_docs_rep = this.documentsFG?.get("min_docs_repetitions").value;
                let min_workers_number = Math.ceil((this.docsDetected * min_docs_rep) / this.hitDimension);

                let workers_number = this.documentsFG?.get("workers_number");
                workers_number.setValue(min_workers_number);
                workers_number.addValidators(Validators.min(min_workers_number));
            } else {
                this.hitDimension = -1;
            }
        }
    }

    cancelSolverRequest() {
        this.solverRequest?.unsubscribe();
        this.solutionStatus = "";
    }

    resetCategorySelection() {
        this.cancelSolverRequest();
        this.hitDimension = 0;
        this.resetWorkerAssignment();
        this.documentsFG?.get("min_docs_repetitions")?.setValue(1);
        this.documentsFG?.get("workers_number")?.setValue("");
        for (let category of this.docCategoriesFA.controls) {
            if (this?.categoryIsBalanced(category?.get("name").value)) category?.get("selected")?.enable();
            category?.get("selected")?.setValue(false);
            category?.get("worker_assignment")?.setValue(0);
        }
        let workers_number = this.documentsFG?.get("workers_number");
        workers_number.clearValidators();
        workers_number.addValidators(Validators.min(1));
    }

    updateWorkerNumber(min_docs_rep: number) {
        if (this.hitDimension > 0) {
            let min_workers_number = Math.ceil((this.docsDetected * min_docs_rep) / this.hitDimension);
            let workers_number = this.documentsFG?.get("workers_number");
            workers_number.setValue(min_workers_number);
            workers_number.addValidators(Validators.min(min_workers_number));
        }
    }

    sendRequestToHitSolver() {
        if (this.solverPending || !this.solverStatus || !this.docsDetected || this.hitDimension <= 0) return;

        const min_docs_rep = this.documentsFG?.get("min_docs_repetitions").value;
        const workers_number = this.documentsFG?.get("workers_number").value;
        const selectedCategories: string[] = [];
        const selectedWorkerAssignment: Record<string, number> = Object.create(null);
        for (const category of this.docCategoriesFA.controls) {
            if (category?.get("selected").value == true) {
                const name = category?.get("name").value;
                selectedCategories.push(name);
                selectedWorkerAssignment[name] = category?.get("worker_assignment").value;
            }
        }
        if ([min_docs_rep, workers_number, ...Object.values(selectedWorkerAssignment)]
            .some(value => !Number.isInteger(value) || value < 1)) {
            this.solutionStatus = $localize`:@@solverInvalidQuotas:Use positive whole numbers for document repetitions, the number of HITs, and category quotas.`;
            return;
        }

        const docs = this.docsParsed;
        const req = this.HitsSolverService.createRequest(
            docs,
            min_docs_rep,
            0,
            selectedCategories,
            selectedWorkerAssignment,
            workers_number
        );

        this.solverPending = true;
        this.solutionStatus = $localize`:@@solverWaiting:Waiting for the solver`;
        this.ngxService.startBackground(this.solverLoaderId);
        this.solverRequest = this.HitsSolverService.solve(req).pipe(
            map(solution => this.HitsSolverService.createHits(solution, docs, req)),
            tap(hits => this.loadHitsFromResponse(hits)),
            takeUntilDestroyed(this.destroyRef),
            finalize(() => {
                this.solverPending = false;
                this.ngxService.stopBackground(this.solverLoaderId);
                this.cd.markForCheck();
            })
        ).subscribe({
            next: () => {
                this.solutionStatus = $localize`:@@solverSolutionReceived:Solution from the solver has been received`;
            },
            error: error => {
                if (error instanceof TimeoutError) {
                    this.solutionStatus = $localize`:@@solverTimeout:The solver did not finish in time.`;
                } else if (error instanceof HttpErrorResponse) {
                    const reason = error.status === 422 ? (error.error?.additional_info ?? error.error?.reason) : undefined;
                    this.solutionStatus = typeof reason === "string"
                        ? reason
                        : $localize`:@@solverRequestFailed:The solver request failed. Check whether the solver is running.`;
                } else {
                    this.solutionStatus = error.message;
                }
            }
        });
    }

    resetCountdown() {
        if (this.formStep?.get("setCountdownTime").value == false) {
            this.formStep?.get("countdown_time")?.setValue("");
            this.formStep?.get("countdown_time")?.clearValidators();
            this.formStep?.get("countdown_time")?.updateValueAndValidity();
            this.formStep?.get("countdown_behavior")?.setValue("");
            this.formStep?.get("countdown_behavior")?.clearValidators();
            this.formStep?.get("countdown_behavior")?.updateValueAndValidity();
        } else {
            this.formStep?.get("countdown_time")?.setValidators([Validators.required, this.utilsService.positiveOrZeroNumber.bind(this)]);
            this.formStep?.get("countdown_time")?.updateValueAndValidity();
            this.formStep?.get("countdown_behavior")?.setValidators([Validators.required]);
            this.formStep?.get("countdown_behavior")?.updateValueAndValidity();
        }
        this.resetAdditionalTimes();
    }

    resetAdditionalTimes() {
        if (this.formStep?.get("setAdditionalTimes").value == false) {
            this.formStep?.get("countdown_modality")?.setValue("");
            this.formStep?.get("countdown_modality")?.clearValidators();
            this.formStep?.get("countdown_modality")?.updateValueAndValidity();
            this.formStep?.get("countdown_attribute")?.setValue("");
            this.formStep?.get("countdown_attribute")?.clearValidators();
            this.formStep?.get("countdown_attribute")?.updateValueAndValidity();
            this.countdownAttrValuesFA.clear();
            this.countdownAttrValuesFA.updateValueAndValidity();
            this.countdownPosValuesFA.clear();
            this.countdownPosValuesFA.updateValueAndValidity();
        } else {
            this.formStep?.get("countdown_modality")?.setValidators([Validators.required]);
            if (this.formStep?.get("countdown_modality").value == "attribute") this.formStep?.get("countdown_attribute")?.setValidators([Validators.required]);
        }
    }

    updateCountdownModality() {
        if (this.formStep?.get("countdown_modality").value == "attribute") {
            this.countdownPosValuesFA.clear();
        } else {
            this.formStep?.get("countdown_attribute")?.setValue(false);
            this.formStep?.get("countdown_attribute")?.clearValidators();
            this.countdownAttrValuesFA.clear();
            this.countdownAttrValuesFA.updateValueAndValidity();
            this.updateCountdownPosition();
        }
    }

    updateCountdownAttribute(countdownAttribute: CountdownAttributeValue | null = null) {
        if (countdownAttribute) {
            let control = this._formBuilder.group({
                name: countdownAttribute.name,
                time: countdownAttribute.time
            });
            this.countdownAttrValuesFA.push(control);
        } else {
            this.countdownAttrValuesFA.clear();
            let chosenAttribute = this.formStep?.get("countdown_attribute").value;
            const values = this.hitsAttributesValues[chosenAttribute] ?? [];
            for (let value of values) {
                let control = this._formBuilder.group({
                    name: value,
                    time: ""
                });
                this.countdownAttrValuesFA.push(control);
            }
        }
    }

    updateCountdownPosition(countdownPosition: CountdownPositionValue | null = null) {
        if (countdownPosition) {
            let control = this._formBuilder.group({
                position: countdownPosition.position ?? countdownPosition.name,
                time: countdownPosition.time
            });
            this.countdownPosValuesFA.push(control);
        } else {
            this.countdownPosValuesFA.clear();
            for (let index = 0; index < (this.hitsPositions ?? 0); index++) {
                let control = this._formBuilder.group({
                    position: index,
                    time: ""
                });
                this.countdownPosValuesFA.push(control);
            }
        }
    }

    setAnnotatorType() {
        if (this.annotatorFG?.get("type").value == "options" && this.annotatorValuesFA.length == 0) {
            this.annotatorValuesFA.push(
                this._formBuilder.group({
                    label: ["", [Validators.required]],
                    color: ["", [Validators.required]]
                })
            );
        }
    }

    resetAnnotator() {
        for (let attributeControl of this.attributesFA.controls) {
            attributeControl?.get("annotate")?.setValue(false);
        }
        if (this.formStep?.get("setAnnotator").value == false) {
            this.annotatorFG?.get("type")?.setValue("");
            this.annotatorFG?.get("type")?.clearValidators();
            this.annotatorFG?.get("type")?.clearAsyncValidators();
            for (let index = 0; index < this.annotatorValuesFA.controls.length; index++) {
                this.removeAnnotatorOptionValue(index);
            }
        } else {
            this.annotatorFG?.get("type")?.setValidators([Validators.required]);
            this.setAnnotatorType();
        }
        this.annotatorFG?.get("type")?.updateValueAndValidity();
        this.resetHitAttributes();
    }

    addOptionValue(option: any = null) {
        this.annotatorValuesFA.push(
            this._formBuilder.group({
                label: [option ? (option["label"] ? option["label"] : "") : "", [Validators.required]],
                color: [option ? (option["color"] ? option["color"] : "") : "", [Validators.required]]
            })
        );
        if (!option) {
            if (!this.annotatorOptionColors) this.annotatorOptionColors = [];
            this.annotatorOptionColors.push("");
        }
    }

    updateOptionColor(color: string, optionIndex: number) {
        this.annotatorOptionColors[optionIndex] = color;
    }

    removeAnnotatorOptionValue(valueIndex: number) {
        this.annotatorValuesFA.removeAt(valueIndex);
    }

    addMessage(message: string = null) {
        this.messagesFA.push(
            this._formBuilder.group({
                message: [message ? message : "", [Validators.required]]
            })
        );
    }

    removeMessage(messageIndex: number) {
        this.messagesFA.removeAt(messageIndex);
    }

    /* JSON Output */

    serializeConfiguration() {
        /* Keep settings that have no generator control. */
        let taskSettingsJSON = {...this.settingsSource, ...JSON.parse(JSON.stringify(this.formStep.value))};
        if (taskSettingsJSON.restrictWorkerFields) {
            taskSettingsJSON.worker_document_fields = ["id", ...taskSettingsJSON.worker_document_fields];
        } else {
            delete taskSettingsJSON.worker_document_fields;
        }
        delete taskSettingsJSON.restrictWorkerFields;
        if (!this.docsDetected) {
            if ("documents" in this.settingsSource) taskSettingsJSON.documents = this.settingsSource["documents"];
            else delete taskSettingsJSON.documents;
        }

        if (!taskSettingsJSON.time_assessment) {
            taskSettingsJSON.time_assessment = 2;
        }

        if (!taskSettingsJSON.setAnnotator) taskSettingsJSON.annotator = false;
        delete taskSettingsJSON.setAnnotator;

        if (taskSettingsJSON.annotator?.type == "options") {
            taskSettingsJSON.annotator.values.forEach((option, index) => {
                option["color"] = this.annotatorOptionColors[index];
            });
        }

        if (!taskSettingsJSON.setCountdownTime) {
            taskSettingsJSON.countdown_time = false;
            taskSettingsJSON.additional_times = false;
            taskSettingsJSON.countdown_behavior = false;
            taskSettingsJSON.countdown_modality = false;
            taskSettingsJSON.countdown_attribute = false;
            taskSettingsJSON.countdown_attribute_values = [];
            taskSettingsJSON.countdown_position_values = [];
        }
        if (!taskSettingsJSON.setAdditionalTimes) {
            taskSettingsJSON.additional_times = false;
            taskSettingsJSON.countdown_modality = false;
            taskSettingsJSON.countdown_attribute = false;
            taskSettingsJSON.countdown_attribute_values = [];
            taskSettingsJSON.countdown_position_values = [];
        } else {
            taskSettingsJSON.additional_times = taskSettingsJSON.setAdditionalTimes;
        }
        delete taskSettingsJSON.setCountdownTime;
        delete taskSettingsJSON.setAdditionalTimes;

        if ("attributes" in taskSettingsJSON) {
            for (let attributeIndex in taskSettingsJSON["attributes"]) {
                let attribute = taskSettingsJSON["attributes"][attributeIndex];
                attribute["name"] = this.hitsAttributes[attributeIndex];
                if (!attribute["show"]) {
                    attribute["annotate"] = false;
                    attribute["required"] = false;
                }
                if (!attribute["annotate"]) {
                    attribute["required"] = false;
                }
                if (!taskSettingsJSON.annotator) {
                    attribute["annotate"] = false;
                    attribute["required"] = false;
                }
                const storedAttribute = this.settingsSource["attributes"]?.find(item => item.name === attribute.name);
                if (storedAttribute && "name_pretty" in storedAttribute &&
                    !this.attributesFA.at(Number(attributeIndex)).get("name_pretty").dirty) {
                    attribute.name_pretty = storedAttribute.name_pretty;
                }
                taskSettingsJSON["attributes"][attributeIndex] = {...storedAttribute, ...attribute};
            }
        }

        if (taskSettingsJSON.messages.length == 0) {
            delete taskSettingsJSON.messages;
        } else {
            let messages: string[] = [];
            for (let messageIndex in taskSettingsJSON.messages) messages.push(taskSettingsJSON.messages[messageIndex].message);
            taskSettingsJSON.messages = messages;
        }

        this.localStorageService.setItem(`task-settings`, JSON.stringify(taskSettingsJSON));
        this.configurationSerialized = JSON.stringify(taskSettingsJSON);
    }
}
