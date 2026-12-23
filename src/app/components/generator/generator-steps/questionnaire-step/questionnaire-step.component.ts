/* =============================================================================
 * SAMPLE CONFIGURATION – EXPLANATION
 * -----------------------------------------------------------------------------
 * Structure
 *   • The configuration is an array of "questionnaires".
 *   • Each questionnaire has a type, a position and a tree of "questions".
 *     It can also have a name, a display title, a description and a caption.
 *
 * Questionnaire #1 (index: 1)
 *   • type: "standard", position: "start", allow_back: true
 *   • description: "Current Perception of Longitudinal Studies"
 *   • questions:
 *       1) SECTION previous_participation
 *          - Asks if the worker participated in prior longitudinal studies.
 *          - Contains:
 *              a) NUMBER how_many
 *                 - repeat: true, times: 3 (up to three repeated blocks)
 *                 - SECTION past_experiences
 *                   - text: "Describe your experience with the longitudinal study nr. "
 *                   - target: "how_many" (binds to the repeater above)
 *                   - Contains a set of questions describing each past study:
 *                     • when     : MCQ with time ranges (required)
 *                     • sessions : NUMBER (#sessions, required)
 *                     • time_interval : MCQ with time gaps (free_text allowed)
 *                     • time_duration : MCQ with durations  (free_text allowed)
 *                     • platform : MCQ listing platforms  (free_text allowed)
 *                     • payment_model : LIST ("Payment after each session", "Single final reward")
 *                     • SECTION satisfaction
 *                         - same_study : MCQ Yes/No (required)
 *                         - why        : TEXT (required)
 *                     • incentives : MCQ listing motivating factors (free_text allowed)
 *                     • task_completion : MCQ Yes/No (required)
 *                         - dependant children:
 *                             - yes : MCQ, dependant=true, target="task_completion", needed="Yes"
 *                             - no  : TEXT, dependant=true, target="task_completion", needed="No"
 *       2) TEXT  suitability (required)
 *       3) LIST  common     (statements; free_text allowed)
 *
 * Questionnaire #2 (index: 2)
 *   • type: "standard", position: "start", allow_back: true
 *   • description: "Your possible participation and commitment to longitudinal studies"
 *   • questions:
 *       • NUMBER daily_commitment              (required)
 *       • LIST   ls_decline                    (multi reasons)
 *       • MCQ    which_commitment              (preferred cadence)
 *       • NUMBER ideal_session                 (hours)
 *       • NUMBER ideal_hourly_payment          (USD)
 *       • NUMBER time_per_day                  (hours per day)
 *       • LIST   incentives_motivation         (motivators)
 *       • LIST   task_type                     (task families)
 *       • LIST   benefits                      (benefits)
 *       • LIST   downsides                     (downsides)
 *       • TEXT   suggestions                   (required)
 *
 * Questionnaire #3 (index: 3)
 *   • type: "standard", position: "start"
 *   • questions:
 *       • SECTION share_email
 *           - EMAIL address (optional), to be contacted for interview
 *
 * Conventions enforced by the editor/serializer
 *   • question.type ∈ {text, number, email, mcq, list, dropdown, section}
 *   • answer options are emitted as string[]
 *   • dependant logic uses {target, dependant: true, needed}
 *   • repeater logic uses {repeat: true, times}
 *   • Likert/CRT modes are supported independently (not used in this sample).
 * ============================================================================ */

import {Component, EventEmitter, OnInit, Output, ChangeDetectionStrategy} from "@angular/core";
import {
    FormControl,
    UntypedFormArray,
    UntypedFormBuilder,
    UntypedFormGroup,
    ValidatorFn,
    Validators,
} from "@angular/forms";

/* Services */
import {ConfigService} from "../../../../services/config.service";
import {LocalStorageService} from "../../../../services/local-storage.service";
import {S3Service} from "../../../../services/aws/s3.service";

/* Models */
import {Questionnaire, parseQuestionnaireNumber, type Mapping} from "../../../../models/skeleton/questionnaires/questionnaire";
import {Question} from "../../../../models/skeleton/questionnaires/question";

import {hasAnswerOptions} from "./question-item.component";

/* These settings apply both in the editor and in the saved questionnaire. */
const CRT_QUESTION = {type: "number", required: true};
const LIKERT_QUESTION = {type: "mcq", required: true, free_text: false};

interface QuestionnaireTypeOption {
    value: string;
    viewValue: string;
}

interface QuestionnairePositionOption {
    value: string;
    viewValue: string;
}

@Component({
    selector: "app-questionnaire-step",
    templateUrl: "./questionnaire-step.component.html",
    styleUrls: ["../../generator.component.scss", "./questionnaire-step.component.scss"],
    changeDetection: ChangeDetectionStrategy.Eager,
    standalone: false,
})
export class QuestionnaireStepComponent implements OnInit {
    /* Service references */
    configService: ConfigService;
    s3Service: S3Service;
    localStorageService: LocalStorageService;

    /* Backing store from LocalStorage or S3 */
    persistedQuestionnaires: Array<Questionnaire> = [];

    /* Root form for the step */
    formStep: UntypedFormGroup;

    /* Select options */
    questionnaireTypes: QuestionnaireTypeOption[] = [
        {value: "crt", viewValue: "CRT"},
        {value: "likert", viewValue: "Likert"},
        {value: "standard", viewValue: "Standard"},
    ];
    questionnairePosition: QuestionnairePositionOption[] = [
        {value: "start", viewValue: $localize`:@@generatorQuestionnairePositionStart:Start`},
        {value: "end", viewValue: $localize`:@@generatorQuestionnairePositionEnd:End`},
    ];

    /* Serialized preview bound to the next step */
    configurationSerialized = "";

    /* Emitter to notify the parent stepper */
    @Output() formEmitter: EventEmitter<UntypedFormGroup>;

    constructor(
        localStorageService: LocalStorageService,
        configService: ConfigService,
        s3Service: S3Service,
        private formBuilder: UntypedFormBuilder
    ) {
        this.configService = configService;
        this.s3Service = s3Service;
        this.localStorageService = localStorageService;

        this.formStep = this.formBuilder.group({
            questionnaires: this.formBuilder.array([]),
        });

        this.formEmitter = new EventEmitter<UntypedFormGroup>();
    }

    public async ngOnInit() {
        this.persistedQuestionnaires = [];
        this.questionnairesArray().clear({emitEvent: false});
        /* Load from LocalStorage if present; otherwise bootstrap from S3. */
        const questionnaireKeys = Object.keys(localStorage).filter((key) =>
            key.startsWith("questionnaire-")
        );

        if (questionnaireKeys.length > 0) {
            questionnaireKeys.forEach((key) => {
                const indexString = key.split("-")[1];
                const draft = JSON.parse(this.localStorageService.getItem(key));
                const questionnaire = new Questionnaire(parseInt(indexString, 10), draft);
                /* An empty position in a local draft still requires an explicit choice. */
                if (draft.position === "") questionnaire.position = "";
                this.persistedQuestionnaires.push(questionnaire);
            });
            this.persistedQuestionnaires.sort((a, b) => (a.index > b.index ? 1 : -1));
        } else {
            const downloaded = await this.s3Service.downloadQuestionnaires(
                this.configService.environment
            );
            downloaded.forEach((raw, idx) => {
                this.persistedQuestionnaires.push(new Questionnaire(idx, raw));
            });
        }

        /* Hydrate the form with existing questionnaires if available. */
        if (this.persistedQuestionnaires.length > 0) {
            this.persistedQuestionnaires.forEach((q, idx) =>
                this.addQuestionnaire(idx, q)
            );
        }

        /* Auto-serialize on changes. */
        this.formStep.valueChanges.subscribe(() => this.serializeConfiguration());
        this.serializeConfiguration();

        /* Notify parent stepper. */
        this.formEmitter.emit(this.formStep);
    }

    /* -------------------- Accessors -------------------- */
    questionnairesArray(): UntypedFormArray {
        return this.formStep.get("questionnaires") as UntypedFormArray;
    }

    questionArrayAt(questionnaireIndex: number): UntypedFormArray {
        return this.questionnairesArray()
            .at(questionnaireIndex)
            .get("questions") as UntypedFormArray;
    }

    answersArrayAt(questionnaireIndex: number, questionIndex: number): UntypedFormArray {
        return this.questionArrayAt(questionnaireIndex)
            .at(questionIndex)
            .get("answers") as UntypedFormArray;
    }

    mappingArrayAt(questionnaireIndex: number): UntypedFormArray {
        return this.questionnairesArray()
            .at(questionnaireIndex)
            .get("mapping") as UntypedFormArray;
    }

    /* Helpers for template error display */
    hasQuestionnaireErrors(i: number): boolean {
        return !!this.questionnairesArray().at(i).errors;
    }

    getQuestionnaireErrors(i: number): any {
        return this.questionnairesArray().at(i).errors || {};
    }

    /* Mark everything as touched to reveal errors (used on Next) */
    markAllAsTouched(): void {
        const qArr = this.questionnairesArray();
        qArr.controls.forEach((qg) => {
            qg.markAllAsTouched();
            (qg.get('questions') as UntypedFormArray)?.controls.forEach(c => c.markAllAsTouched());
            (qg.get('mapping') as UntypedFormArray)?.controls.forEach(c => c.markAllAsTouched());
        });
    }

    /* ---------------- Questionnaire mutations ---------------- */
    addQuestionnaire(
        questionnaireIndex: number | null = null,
        seed: Questionnaire | any | null = null
    ) {
        const questionnaireGroup = this.formBuilder.group({
            type: [seed?.type ?? "", [Validators.required]],
            position: [seed?.position ?? "", [Validators.required]], /* now required */
            name: [seed?.name ?? ""],
            name_pretty: [seed?.name_pretty ?? ""],
            /* Older configurations use false to hide the description or caption. */
            description: [seed?.description === false ? null : seed?.description ?? ""],
            caption: [seed?.caption === false ? null : seed?.caption ?? ""],
            allow_back: [seed?.allow_back ?? false],
            questions: this.formBuilder.array([]),
            mapping: this.formBuilder.array([]), /* UI control name is "mapping" */
        });

        /* Attach cross-node validator and validate once. */
        questionnaireGroup.setValidators(this.questionnaireStructureValidator);
        questionnaireGroup.updateValueAndValidity({emitEvent: false});

        this.questionnairesArray().push(questionnaireGroup);

        const resolvedIndex =
            questionnaireIndex ?? this.questionnairesArray().length - 1;

        /* The original tree includes the template for each repeated block. */
        const questions = seed?.treeOriginal?.questions ?? seed?.questions;
        questions?.forEach((question, i) => {
            /* The worker tree supplies the missing type for older standard and CRT questions. */
            const source = question.type == null && seed.treeCut?.questions?.[i]?.type
                ? seed.treeCut.questions[i] : question;
            this.addQuestion(resolvedIndex, source);
        });

        /* Hydrate mapping from either "mapping" (UI/JSON) or "mappings" (model). */
        const incomingMapping = seed?.mapping ?? seed?.mappings ?? [];
        if (Array.isArray(incomingMapping)) {
            incomingMapping.forEach(mapping => this.addMapping(resolvedIndex, mapping));
        }
    }

    removeQuestionnaire(questionnaireIndex: number): void {
        this.questionnairesArray().removeAt(questionnaireIndex);
    }

    updateQuestionnaire(questionnaireIndex: number): void {
        /* Resets questions and mapping for a clean state on type change. */
        const questionnaireGroup = this.questionnairesArray().at(questionnaireIndex);
        const questionArray = questionnaireGroup.get("questions") as UntypedFormArray;
        const mappingArray = questionnaireGroup.get("mapping") as UntypedFormArray;

        questionArray.clear();
        mappingArray.clear();

        this.addQuestion(questionnaireIndex);

        if (questionnaireGroup.get("type")?.value === "likert") {
            this.addMapping(questionnaireIndex);
        }

        /* Re-validate after structural changes. */
        questionnaireGroup.updateValueAndValidity();
    }

    /* ----------------- Question mutations ----------------- */
    addQuestion(
        questionnaireIndex: number,
        seed: Question | any | null = null
    ): void {
        const type = this.questionnairesArray().at(questionnaireIndex).get("type")?.value;
        if (type === "crt") seed = {...seed, ...CRT_QUESTION, answers: []};
        if (type === "likert") seed = {...seed, ...LIKERT_QUESTION, answers: []};
        this.questionArrayAt(questionnaireIndex).push(this.buildQuestionGroup(seed));
    }

    removeQuestion(questionnaireIndex: number, questionIndex: number): void {
        this.questionArrayAt(questionnaireIndex).removeAt(questionIndex);
    }

    addAnswer(
        questionnaireIndex: number,
        questionIndex: number,
        answerText: string | null = null
    ): void {
        this.answersArrayAt(questionnaireIndex, questionIndex).push(
            this.formBuilder.group({answer: [answerText ?? "", [Validators.required]]})
        );
    }

    removeAnswer(
        questionnaireIndex: number,
        questionIndex: number,
        answerIndex: number
    ): void {
        this.answersArrayAt(questionnaireIndex, questionIndex).removeAt(answerIndex);
    }

    addMapping(questionnaireIndex: number, mapping?: Mapping): void {
        this.mappingArrayAt(questionnaireIndex).push(
            this.formBuilder.group({
                label: [mapping?.label ?? "", [Validators.required]],
                value: [mapping?.value ?? "", [Validators.required]],
                key: [mapping?.key ?? ""],
                spacing: [mapping?.spacing ?? null],
            })
        );
    }

    removeMapping(questionnaireIndex: number, mappingIndex: number): void {
        this.mappingArrayAt(questionnaireIndex).removeAt(mappingIndex);
    }

    /* ----------------------- Builders (recursive) ----------------------- */
    private buildQuestionGroup(seed: any | null): UntypedFormGroup {
        const questionGroup = this.formBuilder.group({
            name: [seed?.name ?? "", [Validators.required]],
            type: [seed?.type ?? "text", [Validators.required]], /* text|number|email|mcq|list|dropdown|section */
            text: [seed?.text ?? "", [Validators.required]],
            required: [seed?.required ?? false],
            detail: [seed?.detail ?? null],
            show_detail: [seed?.show_detail ?? false],
            show_index: [seed?.show_index ?? null],
            free_text: [seed?.free_text ?? false],
            repeat: [seed?.repeat ?? false],
            times: [seed?.times ?? null],
            target: [seed?.target ?? ""],
            dependant: [seed?.dependant ?? false],
            needed: [seed?.needed ?? ""],
            answers: this.formBuilder.array([]),
            questions: this.formBuilder.array([]),
        });

        const currentType = questionGroup.get("type")?.value;

        /* Hydrate answer options from string[] or {answer}[]. */
        if (hasAnswerOptions(currentType) && Array.isArray(seed?.answers)) {
            const answersArray = questionGroup.get("answers") as UntypedFormArray;
            (seed.answers as any[]).forEach((a: any) =>
                answersArray.push(
                    this.formBuilder.group({
                        answer: [typeof a === "string" ? a : a?.answer ?? "", [Validators.required]],
                    })
                )
            );
        }

        /* A question can contain a section or follow-up questions. */
        if (seed?.questions && Array.isArray(seed.questions)) {
            const childrenArray = questionGroup.get("questions") as UntypedFormArray;
            seed.questions.forEach((child: any) =>
                childrenArray.push(this.buildQuestionGroup(child))
            );
        }

        return questionGroup;
    }

    /* ------------------------- Serialization ------------------------- */
    serializeConfiguration(): void {
        /* Clear persisted items so LocalStorage mirrors the form. */
        const questionnaireKeys = Object.keys(localStorage).filter((key) =>
            key.startsWith("questionnaire-")
        );
        questionnaireKeys.forEach((key) => this.localStorageService.removeItem(key));

        /* Deep clone current value. */
        const questionnairesValue = JSON.parse(
            JSON.stringify(this.formStep.get("questionnaires")?.value ?? [])
        );

        /* Produce required JSON structure. */
        const serialized = questionnairesValue.map((q: any, i: number) => {
            const base: any = {
                index: i + 1,
                name: q.name || undefined,
                name_pretty: q.name_pretty || undefined,
                description: q.description ?? false,
                caption: q.caption === "" ? undefined : q.caption ?? false,
                position: q.position ?? "",
                type: q.type ?? "",
                allow_back: q.allow_back ?? false,
                questions: (q.questions ?? []).map((node: any, qi: number) =>
                    this.serializeQuestionNode(node, qi)
                ),
            };

            /* CRT: forces numeric questions, required, drops answers/mapping. */
            if (q.type === "crt") {
                if (q.description === "") base.description = null;
                base.questions = (q.questions ?? []).map((node: any, qi: number) => {
                    const crtNode = this.serializeQuestionNode(node, qi);
                    Object.assign(crtNode, CRT_QUESTION);
                    delete crtNode.answers;
                    return crtNode;
                });
            }

            /* Likert: emits mapping and coerces questions into mcq/required. */
            if (q.type === "likert") {
                base.mapping = q.mapping.map((m: Mapping) => ({
                    label: m.label,
                    value: m.value,
                    key: m.key || undefined,
                    spacing: m.spacing ?? undefined,
                }));

                base.questions = (q.questions ?? []).map((node: any, qi: number) => {
                    const likertNode = this.serializeQuestionNode(node, qi);
                    Object.assign(likertNode, LIKERT_QUESTION);
                    likertNode.detail = likertNode.detail ?? null;
                    likertNode.show_detail = likertNode.show_detail ?? false;
                    if (node.show_index != null) likertNode.show_index = node.show_index;
                    delete likertNode.answers;
                    return likertNode;
                });
            }

            /* Persist each questionnaire individually as before. */
            this.localStorageService.setItem(
                `questionnaire-${i}`,
                JSON.stringify(base)
            );

            return base;
        });

        this.configurationSerialized = JSON.stringify(serialized);
    }

    private serializeQuestionNode(node: any, index: number): any {
        const type = node.type ?? "text";
        const out: any = {
            /* Use the current position among siblings, also after a removal. */
            index,
            name: node.name ?? "",
            type,
            text: node.text ?? "",
            required: !!node.required,
            detail: node.detail ?? null,
            show_detail: !!node.show_detail,
            free_text: !!node.free_text,
        };

        /* Optional branching/repeat fields only when meaningful. */
        if (node.repeat) out.repeat = true;
        if (node.repeat && node.times != null) out.times = node.times;
        if (node.target) out.target = node.target;
        if (node.dependant) out.dependant = true;
        if (node.needed || node.needed === 0) out.needed = node.needed;

        /* Keep the original order and text of the options. */
        if (hasAnswerOptions(type) && Array.isArray(node.answers)) {
            out.answers = node.answers
                .map((a: any) => (typeof a === "string" ? a : a?.answer))
                .filter((s: any) => typeof s === "string");
        }

        /* Keep each child under the question that controls it. */
        if (type === "section" || node.questions?.length) {
            out.questions = (node.questions ?? []).map((child: any, ci: number) =>
                this.serializeQuestionNode(child, ci)
            );
        }

        return out;
    }

    /* =========================
     * Cross-node VALIDATION
     * ========================= */
    private questionnaireStructureValidator: ValidatorFn = group => {
        const errors: any = {};
        const questionnaireType = group.get("type")?.value;
        const names = new Set<string>();
        const duplicates: string[] = [];
        const badDeps: string[] = [];
        const badAnswers: string[] = [];
        const emptySections: string[] = [];
        const badRepeat: string[] = [];
        const badTemplates: string[] = [];
        let hasQuestions = false;

        /* Visit each question once, in the same order as the worker form. */
        const visit = (n: any, targets: Map<string, any>) => {
            if (n?.type && n.type !== "section") hasQuestions = true;
            /* unique names */
            if (n?.name) {
                const k = n.name.trim();
                if (names.has(k)) duplicates.push(k);
                names.add(k);
            }

            /* Only standard questions have their own answer options. */
            if (questionnaireType === "standard" && hasAnswerOptions(n?.type)) {
                const ans = (n.answers ?? [])
                    .map((a: any) => (typeof a === "string" ? a : a?.answer))
                    .filter(Boolean);
                if (ans.length < 2) badAnswers.push(n.name || "(unnamed)");
            }

            /* section must contain at least one child */
            if (n?.type === "section") {
                if (!Array.isArray(n.questions) || n.questions.length === 0) {
                    emptySections.push(n.name || "(unnamed section)");
                }
            }

            /* repeat requires positive integer times */
            if (n?.repeat) {
                const t = Number(n?.times);
                if (!Number.isInteger(t) || t < 1) badRepeat.push(n.name || "(repeater)");
                if (n.questions?.length !== 1 || n.questions[0].target !== n.name) {
                    badTemplates.push(n.name || "(repeater)");
                }
            }

            /* The target must precede the question and accept the requested value. */
            if (n?.dependant) {
                const questionName = n.name || $localize`:@@questionnaireDependencyUnnamed:Unnamed question`;
                const target = targets.get(n.target);
                if (!n?.target || !target) {
                    badDeps.push($localize`:@@questionnaireDependencyTarget:For “${questionName}:questionName:”, select an earlier question under “Question to check”.`);
                } else if (target.type === "section") {
                    badDeps.push($localize`:@@questionnaireDependencySection:For “${questionName}:questionName:”, choose a question with an answer. “${target.name}:targetName:” is a section.`);
                } else if (target.type === "number") {
                    const expected = parseQuestionnaireNumber(n.needed);
                    const max = target.repeat ? Math.min(Number(target.times ?? 100), 100) : 100;
                    if (expected === undefined || expected < 0 || expected > max ||
                        (target.repeat && !Number.isInteger(expected))) {
                        badDeps.push(target.repeat
                            ? $localize`:@@questionnaireDependencyWholeNumber:For “${questionName}:questionName:”, match a whole number from 0 to ${max}:max: for “${target.name}:targetName:”.`
                            : $localize`:@@questionnaireDependencyNumber:For “${questionName}:questionName:”, match a number from 0 to ${max}:max: for “${target.name}:targetName:”.`);
                    }
                } else if (target.type === "email" &&
                    (typeof n.needed !== "string" || !n.needed || new FormControl(n.needed, Validators.email).invalid)) {
                    badDeps.push($localize`:@@questionnaireDependencyEmail:For “${questionName}:questionName:”, enter a valid email address to match “${target.name}:targetName:”.`);
                } else if (hasAnswerOptions(target.type)) {
                    const ans = (target.answers ?? [])
                        .map((a: any) => (typeof a === "string" ? a : a?.answer))
                        .filter(Boolean);
                    if (!ans.includes(n.needed)) {
                        badDeps.push($localize`:@@questionnaireDependencyOption:For “${questionName}:questionName:”, match one of the answer options from “${target.name}:targetName:”.`);
                    }
                }
            }

            /* Questions in a repetition are only available within that repetition. */
            if (n.name) targets.set(n.name, n);
            n.questions?.forEach(child => visit(child, n.repeat ? new Map(targets) : targets));
        };
        const targets = new Map<string, any>();
        const questions = (group.get("questions") as UntypedFormArray).value;
        questions.forEach(question => visit(question, targets));

        /* Likert mapping check (when type is likert) */
        if (questionnaireType === "likert") {
            const mapping = (group.get("mapping") as UntypedFormArray)?.value ?? [];
            const labels = new Set<string>();
            const values = new Set<string>();
            if (mapping.length < 2) errors["likertMapping"] = "Provide at least two mapping rows.";
            mapping.forEach((m: any) => {
                const label = String(m?.label ?? "").trim();
                const value = String(m?.value ?? "").trim();
                if (!label || !value) errors["likertMapping"] = "Mapping rows require both label and value.";
                if (labels.has(label) || values.has(value)) errors["likertMappingUnique"] = "Mapping labels/values must be unique.";
                labels.add(label);
                values.add(value);
            });
        }

        if (!hasQuestions) errors["emptyQuestionnaire"] = true;
        if (duplicates.length) errors["duplicateNames"] = duplicates;
        if (badDeps.length) errors["invalidDependencies"] = badDeps;
        if (badAnswers.length) errors["insufficientAnswers"] = badAnswers;
        if (emptySections.length) errors["emptySections"] = emptySections;
        if (badRepeat.length) errors["invalidRepeaters"] = badRepeat;
        if (badTemplates.length) errors["invalidTemplates"] = badTemplates;

        return Object.keys(errors).length ? errors : null;
    };
}
