// questionnaire.ts

import {Question, type QuestionConfig} from './question';

export interface QNode extends QuestionConfig {
    position?: string | null;
    questions?: QNode[] | null;
}

interface QNodeConfig extends QNode {
    questions?: QNodeConfig[] | null;
    children?: QNodeConfig[] | null;
}

interface MappingConfig {
    label: string;
    key?: string;
    value: string;
    spacing?: boolean | string;
}

export interface QuestionnaireConfig extends QNodeConfig {
    type: string;
    name_pretty?: string | null;
    description?: string | null;
    caption?: string | boolean | null;
    allow_back?: boolean | null;
    mapping?: MappingConfig[] | null;
}

export function parseQuestionnaireNumber(value: unknown): number | undefined {
    if (typeof value !== 'number' && (typeof value !== 'string' || value.trim() === '')) return undefined;

    const number = Number(value);
    return Number.isFinite(number) ? number : undefined;
}

export function matchesNumericQuestionAnswer(value: unknown, needed: unknown): boolean {
    const expected = parseQuestionnaireNumber(needed);
    return expected !== undefined && parseQuestionnaireNumber(value) === expected;
}

export function walkNode(node: QNode, fn: (n: QNode) => void): void {
    fn(node);
    node.questions?.forEach(c => walkNode(c, fn));
}

export function firstNode(
    node: QNode,
    pred: (n: QNode) => boolean
): QNode | null {
    if (pred(node)) return node;
    for (const c of node.questions ?? []) {
        const res = firstNode(c, pred);
        if (res) return res;
    }
    return null;
}

export function allNodes(node: QNode, pred: (n: QNode) => boolean): QNode[] {
    const acc: QNode[] = [];
    walkNode(node, n => {
        if (pred(n)) acc.push(n);
    });
    return acc;
}

export function addChildNode(parent: QNode, child: QNode): void {
    if (!parent.questions) parent.questions = [];
    parent.questions.push(child);
}

export function dropNode(root: QNode, victim: QNode): void {
    if (!root.questions?.length) return;
    root.questions = root.questions.filter(c => c !== victim);
    root.questions.forEach(c => dropNode(c, victim));
}

export class Mapping {
    index: number;
    label: string;
    key?: string;
    value: string;
    spacing?: boolean | string;

    constructor(index: number, data: MappingConfig) {
        this.index = index;
        this.label = data.label;
        this.key = data.key;
        this.value = data.value;
        this.spacing = data.spacing;
    }
}

export class Questionnaire {
    index: number;
    name: string | null;
    name_pretty: string | null;
    type: string;
    description?: string | null;
    caption?: string | boolean | null;
    position?: string | null;
    allow_back: boolean;
    mappings: Mapping[] = [];
    questions: Question[] = [];
    treeOriginal!: QNode;
    treeCut!: QNode;
    lastQuestionIndex = 0;
    questionsToRepeat: Question[] = [];
    questionDependencies: Record<string, boolean> = {};

    constructor(index: number, raw: QuestionnaireConfig) {
        this.index = index;
        this.name = raw.name ?? null;
        this.name_pretty = raw.name_pretty ?? null;
        this.description = raw.description ?? null;
        this.caption = raw.caption ?? null;
        /* Older questionnaires without a position came before the documents. */
        this.position = raw.position || 'start';
        this.allow_back = raw.allow_back ?? false;
        this.type = raw.type;

        const clone = (o: QNodeConfig): QNode => {
            const kids = o.questions ?? o.children;
            const node = {...o};
            delete node.children;
            if (kids?.length) node.questions = kids.map(clone);
            return node;
        };
        this.treeCut = clone(raw);
        this.treeOriginal = JSON.parse(JSON.stringify(this.treeCut));

        /* Older questionnaires omitted the type of required radio buttons and CRT numbers. */
        this.treeCut.questions?.forEach((question, i) => {
            if (this.isLegacyChoice(question)) question.type = 'mcq';
            else if (this.type === 'crt' && question.type == null) question.type = 'number';
            else return;

            question.required ??= true;
            question.index ??= i;
        });

        const nodesToDrop: string[] = [];

        // First pass: indexFull and nameFull assignment
        walkNode(this.treeCut, node => {
            if (node === this.treeCut) return;
            if (!node.nameFull) {
                node.indexFull = `${Number(node.index) + 1}`;
                node.nameFull = node.name;
            }
            node.questions?.forEach(child => {
                child.indexFull = `${node.indexFull}.${(child.index ?? 0) + 1}`;
                child.nameFull = `${node.nameFull}_${child.name}`;
                if (node.repeat) nodesToDrop.push(child.nameFull!);
            });
        });

        // Second pass: Create Question objects
        walkNode(this.treeCut, node => {
            if (node === this.treeCut) return;
            const rawIdx = node.indexFull;
            if (rawIdx === undefined) return;
            const q = new Question(this.lastQuestionIndex, node);
            q.indexFull = rawIdx;
            q.nameFull = node.nameFull;
            q.dropped = true;
            this.lastQuestionIndex++;
            this.questions.push(q);
        });

        // Remove repeat placeholder nodes
        nodesToDrop.forEach(nf => {
            const vic = firstNode(this.treeCut, n => n.nameFull === nf);
            if (vic) dropNode(this.treeCut, vic);
        });

        // Mark non-dropped questions
        walkNode(this.treeCut, node => {
            const hit = this.questions.find(q => q.nameFull === node.nameFull);
            if (hit) hit.dropped = false;
        });

        // Optional mappings
        raw.mapping?.forEach((m, i) => this.mappings.push(new Mapping(i, m)));
    }

    public isLegacyChoice(question: QNode): boolean {
        return this.type === 'standard' && question.type == null && !!question.name &&
            Array.isArray(question.answers) && question.answers.length > 0;
    }

    public updateRepeatBranches(controller: QNode, count: number): QNode[] {
        if (!Number.isInteger(count) || count < 0 || count > Number(controller.times ?? 100)) return [];
        const branches = controller.questions?.filter(child => child.target === controller.name) ?? [];
        if (count > branches.length) {
            const template = firstNode(this.treeOriginal, node => node.target === controller.name);
            if (!template) return [];
            for (let index = branches.length; index < count; index++) {
                const branch: QNode = JSON.parse(JSON.stringify(template));
                this.updateIndicesForRepeat(branch, controller.indexFull, controller.nameFull ?? controller.name, index);
                walkNode(branch, node => {
                    // I modelli delle ripetizioni annidate restano nell'albero originale.
                    if (node.repeat) node.questions = [];
                });
                this.registerQuestionsFromNode(branch);
                addChildNode(controller, branch);
            }
        }

        const removed = branches.slice(count);
        for (const branch of removed) {
            dropNode(controller, branch);
            walkNode(branch, node => {
                const question = this.questions.find(q => q.nameFull === node.nameFull);
                if (question) question.dropped = true;
                delete this.questionDependencies[node.nameFull ?? node.name];
            });
        }
        return removed;
    }

    /**
     * Recursively update indexFull and nameFull for a QNode subtree.
     * Ensures dot-separated string for indexFull at all times.
     */
    public updateIndicesForRepeat(
        node: QNode,
        parentIndexFull: string | undefined,
        parentNameFull: string | undefined,
        repeatIndex: number
    ): void {
        const parentIdxArr = parentIndexFull
            ? parentIndexFull.split('.')
            : [];
        node.indexFull = parentIdxArr.length
            ? parentIdxArr.concat([String(repeatIndex + 1)]).join('.')
            : String(repeatIndex + 1);

        node.nameFull = parentNameFull
            ? `${parentNameFull}_${node.name}_${repeatIndex}`
            : `${node.name}_${repeatIndex}`;
        if (node.questions && node.questions.length) {
            node.questions.forEach((child, idx) =>
                this.updateIndicesForRepeat(child, node.indexFull, node.nameFull, idx)
            );
        }
    }

    /**
     * Recursively register all Questions from a (newly cloned) QNode subtree.
     */
    public registerQuestionsFromNode(node: QNode): void {
        /* Reuse the original index when a worker adds a removed repetition again. */
        let question = this.questions.find(q => q.nameFull === node.nameFull);
        if (!question) {
            question = new Question(this.lastQuestionIndex++, node);
            question.indexFull = node.indexFull;
            this.questions.push(question);
        }
        question.dropped = false;
        if (node.questions) node.questions.forEach(child =>
            this.registerQuestionsFromNode(child)
        );
    }

    serializable(): Questionnaire {
        const copy: any = {...this};
        delete copy.treeOriginal;
        delete copy.treeCut;
        delete copy.lastQuestionIndex;
        delete copy.questionsToRepeat;
        delete copy.questionDependencies;
        return copy as Questionnaire;
    }
}
