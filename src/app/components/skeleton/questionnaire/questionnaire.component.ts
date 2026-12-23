/* ###########################################################################
 *  Questionnaire component – Angular 19 strict-forms compliant
 *  --------------------------------------------------------------------------
 *  • Builds controls for visible questions and restores previously saved answers.
 *  • Resolves conditional questions within each repeated section.
 *  • Free-text controls created for both `free_text` and `freeText`.
 *  ########################################################################### */

import {
  DestroyRef,
  Component,
  EventEmitter,
  Input,
  OnInit,
  Output,
  ChangeDetectionStrategy
} from '@angular/core';
import {takeUntilDestroyed} from '@angular/core/rxjs-interop';
import {
    UntypedFormBuilder,
    UntypedFormControl,
    UntypedFormGroup,
    Validators
} from '@angular/forms';

/* Services ---------------------------------------------------------------- */
import {SectionService} from '../../../services/section.service';

/* Models ------------------------------------------------------------------ */
import {
    Questionnaire,
    QNode,
    matchesNumericQuestionAnswer,
    walkNode
} from '../../../models/skeleton/questionnaires/questionnaire';
import {Question} from '../../../models/skeleton/questionnaires/question';
import {Task} from '../../../models/skeleton/task';
import {DataRecord} from '../../../models/skeleton/data-record';

@Component({
    selector: 'app-questionnaire',
    templateUrl: './questionnaire.component.html',
    styleUrls: ['./questionnaire.component.scss'],
    changeDetection: ChangeDetectionStrategy.Eager,
    standalone: false
})
export class QuestionnaireComponent implements OnInit {

    /* ======================= INPUTS / OUTPUTS ============================ */
    @Input() questionnaireIndex!: number;
    @Input({required: true}) isLastStep!: boolean;
    @Input() questionnairesForm!: UntypedFormGroup[];
    @Input() navigationPending = false;

    @Output() formEmitter = new EventEmitter<{
        form: UntypedFormGroup;
        action: 'Back' | 'Next' | 'Finish' | null;
        position?: number;
    }>();

    /* =========================== STATE =================================== */
    questionnaireForm!: UntypedFormGroup;
    questionnaire!: Questionnaire;
    task!: Task;
    mostRecentDataRecord: DataRecord | null = null;
    ready = false; /* template gate */

    constructor(
        private destroyRef: DestroyRef,
        public sectionService: SectionService,
        private formBuilder: UntypedFormBuilder
    ) {
        this.task = this.sectionService.task;
    }

    async ngOnInit(): Promise<void> {
        /* ---------- base init --------------------------------------------- */
        this.questionnaire = this.task.questionnaires[this.questionnaireIndex];
        this.questionnaire.questionDependencies ??= {};
        const existingForm = this.questionnairesForm[this.questionnaireIndex];
        this.questionnaireForm = existingForm ?? this.formBuilder.group({});
        this.mostRecentDataRecord =
            this.task.retrieveMostRecentDataRecord('questionnaire', this.questionnaireIndex) ?? null;

        /* Restore saved answers only when building the form for the first time. */
        const previousAnswers = existingForm ? {} : {...this.mostRecentDataRecord?.loadAnswers()};
        if (!existingForm && this.mostRecentDataRecord) {
            /* Older radio buttons saved the option index as a string under the question name. */
            this.questionnaire.treeOriginal.questions?.forEach(question => {
                if (!this.questionnaire.isLegacyChoice(question)) return;
                const key = `${question.name}_answer`;
                const value = Object.hasOwn(previousAnswers, key) ? previousAnswers[key] : previousAnswers[question.name];
                const index = question.answers.findIndex((_, i) => i === value || String(i) === value);
                previousAnswers[key] = index < 0 ? '' : index;
            });
        }
        this.updateQuestionControls(previousAnswers);

        /* ---------- emit & subscribe to changes --------------------------- */
        this.formEmitter.emit({form: this.questionnaireForm, action: null});
        if (this.questionnaire.questions.some(q => q.dependant || q.repeat)) {
            this.questionnaireForm.valueChanges
                .pipe(takeUntilDestroyed(this.destroyRef))
                .subscribe(() => this.updateQuestionControls());
        }

        /* ---------- template can render now ------------------------------- */
        this.ready = true;
    }

    /* ====================== UI helpers (styling) ====================== */

    public get isSingleOverallQuestionnaire(): boolean {
        const t = this.task as any;
        const total =
            (t?.questionnaireAmount ?? 0) ||
            (Array.isArray(t?.questionnaires) ? t.questionnaires.length : 0);
        return total === 1;
    }

    /* ====================== CONTROL BUILDERS ============================ */

    private updateQuestionControls(previousAnswers: Record<string, any> = {}): void {
        /* CRT and Likert questionnaires also accept questions without an explicit type. */
        const hasFixedQuestionType = this.questionnaire.type === 'crt' || this.questionnaire.type === 'likert';
        const visit = (node: QNode, targets: Map<string, QNode>, parentVisible: boolean) => {
            const base = node.nameFull ?? node.name;
            const answerable = node.type ? node.type !== 'section' : hasFixedQuestionType;
            const visible = parentVisible && (!node.dependant || this.matchesDependency(targets.get(node.target), node.needed));
            if (node.dependant) this.questionnaire.questionDependencies[base] = visible;

            if (!visible) {
                this.removeQuestionControls(base);
            } else if (answerable && !this.questionnaireForm.get(`${base}_answer`)) {
                this.addQuestionControls(node, previousAnswers);
            }

            if (node.repeat) this.updateRepeatBranches(node);
            if (node.name) targets.set(node.name, node);

            /* Each repetition can see earlier questions, but not the other repetitions. */
            node.questions?.forEach(child => visit(child, node.repeat ? new Map(targets) : targets, visible));
        };

        const targets = new Map<string, QNode>();
        this.questionnaire.treeCut.questions?.forEach(question => visit(question, targets, true));
    }

    private matchesDependency(target: QNode | undefined, needed: QNode['needed']): boolean {
        if (!target) return false;
        const value = this.questionnaireForm.get(`${target.nameFull ?? target.name}_answer`)?.value;
        if (value == null || value === '') return false;
        if (target.type === 'number') return matchesNumericQuestionAnswer(value, needed);

        /* Text, email and dropdowns store the value directly. */
        if (target.type === 'text' || target.type === 'email' || target.type === 'dropdown') return value === needed;
        if (target.type === 'list') {
            return target.answers?.some((label, index) => label === needed && value[index]) ?? false;
        }
        return target.answers?.[value] === needed;
    }

    private removeQuestionControls(base: string): void {
        for (const suffix of ['answer', 'free_text', 'list']) {
            const key = `${base}_${suffix}`;
            if (this.questionnaireForm.get(key)) this.questionnaireForm.removeControl(key, {emitEvent: false});
        }
    }

    private addQuestionControls(questionModel: QNode & {freeText?: boolean}, previousAnswers: Record<string, any>): void {
        const controlKeyBase = questionModel.nameFull ?? questionModel.name;

        /* Validators */
        const validators: any[] = [];
        if (questionModel.required) validators.push(Validators.required);
        if (questionModel.type === 'number') validators.push(Validators.min(0), Validators.max(100));
        if (questionModel.type === 'email') validators.push(Validators.email);
        if (questionModel.repeat) {
            validators.push(Validators.pattern(/^\d+$/), Validators.max(Number(questionModel.times ?? 100)));
        }

        /* Previous values */
        const answerKey = `${controlKeyBase}_answer`;
        const freeTextKey = `${controlKeyBase}_free_text`;
        const listKey = `${controlKeyBase}_list`;

        /* Older CRT forms saved the number under the question name. */
        const useQuestionName = this.questionnaire.type === 'crt' && !Object.hasOwn(previousAnswers, answerKey)
            && Object.hasOwn(previousAnswers, questionModel.name);
        const prevAnswer = previousAnswers[useQuestionName ? questionModel.name : answerKey] ?? '';
        const prevFreeText = previousAnswers[freeTextKey] ?? '';

        /* List/checkbox group (boolean map keyed by option index) */
        if (questionModel.type === 'list') {
            const options: string[] = Array.isArray(questionModel.answers)
                ? questionModel.answers
                : Object.values(questionModel.answers ?? {});
            const checkboxState: Record<number, boolean> = {};
            options.forEach((_, optionIndex) => checkboxState[optionIndex] = !!(prevAnswer?.[optionIndex]));
            this.questionnaireForm.addControl(listKey, this.formBuilder.group(checkboxState), {emitEvent: false});
        }

        /* Main answer control */
        this.questionnaireForm.addControl(answerKey, new UntypedFormControl(prevAnswer, validators), {emitEvent: false});

        /* Free-text sibling — support both `free_text` and `freeText` */
        if (questionModel.freeText ?? questionModel.free_text) {
            this.questionnaireForm.addControl(freeTextKey, new UntypedFormControl(prevFreeText), {emitEvent: false});
        }
    }

    /* =============== QUESTION INTERACTION HELPERS ====================== */

    public handleCheckbox(listQuestion: Question | any, checkboxGroupName: string): void {
        let anyOptionChecked = false;
        const group = this.questionnaireForm.get(checkboxGroupName);
        const answerControl = this.questionnaireForm.get(`${(listQuestion.nameFull ?? listQuestion.name)}_answer`);
        Object.values(group?.value ?? {}).forEach(v => anyOptionChecked ||= !!v);
        answerControl?.setValue(anyOptionChecked ? group?.value : '');
        answerControl?.markAsTouched();
    }

    public displayCheckedLabels(listQuestion: Question | any): string {
        const answerKey = `${(listQuestion.nameFull ?? listQuestion.name)}_answer`;
        const answerValue = this.questionnaireForm.get(answerKey)?.value;
        if (!answerValue || typeof answerValue !== 'object') return '';
        const checkedIndices = Object.entries(answerValue)
            .filter(([, isChecked]) => isChecked)
            .map(([idx]) => Number(idx));
        const options: string[] = Array.isArray(listQuestion.answers)
            ? listQuestion.answers
            : Object.values(listQuestion.answers ?? {});
        return checkedIndices.map(i => options[i]).join(', ');
    }

    /* ========================= REPEATS ================================= */

    private updateRepeatBranches(controller: QNode): void {
        const base = controller.nameFull ?? controller.name;
        const control = this.questionnaireForm.get(`${base}_answer`);
        const count = Number(control?.value ?? 0);
        if (!Number.isInteger(count) || count < 0 || count > Number(controller.times ?? 100)) return;

        for (const branch of this.questionnaire.updateRepeatBranches(controller, count)) {
            walkNode(branch, node => this.removeQuestionControls(node.nameFull ?? node.name));
        }
    }

    /* ===================== NAVIGATION =================== */

    public canGoBack(): boolean {
        return this.task.getQuestionnaireStepIndex(this.questionnaire.index) > 0 && this.questionnaire.allow_back;
    }

    public canGoForward(): boolean {
        return this.questionnaireForm.valid;
    }

    public handleQuestionnaireCompletion(action: 'Back' | 'Next' | 'Finish', position?: number): void {
        if (this.navigationPending || this.sectionService.taskCompleted) return;
        if (action === 'Finish' && !this.isLastStep) return;
        if (action === 'Back' ? !this.canGoBack() : !this.canGoForward()) return;

        const destination = position ?? this.sectionService.stepIndex + (action === 'Back' ? -1 : 1);
        this.formEmitter.emit({form: this.questionnaireForm, action, position: destination});
    }
}
