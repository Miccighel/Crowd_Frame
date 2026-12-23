interface DetailElementConfig {
    key: string;
    items: string[];
}

interface DetailConfig {
    text: string;
    elements: DetailElementConfig[];
}

export interface QuestionConfig {
    index?: number | null;
    indexFull?: string;
    name?: string | null;
    nameFull?: string | null;
    type?: string;
    text?: string | null;
    required?: boolean;
    repeat?: boolean | null;
    times?: number | string | null;
    target?: string | null;
    dependant?: boolean | null;
    needed?: string | number | null;
    answers?: string[] | null;
    detail?: DetailConfig | null;
    show_detail?: boolean | null;
    free_text?: boolean | null;
    show_index?: boolean | null;
}

export class Question {
    /* DO NOT REMOVE THIS ATTRIBUTE */
    index: number;
    indexFull?: string;

    name?: string | null;
    type?: string;
    repeat: boolean | null;
    times: number | null;
    dependant: boolean | null;
    needed: string | number | null;
    target: string | null;
    nameFull?: string | null;
    required?: boolean;
    text: string | null;
    detail: Detail | null;
    showDetail: boolean | null;
    freeText: boolean | null;
    answers?: string[];
    showIndex?: boolean;

    dropped = false;

    constructor(index: number, data: QuestionConfig) {
        /* DO NOT REMOVE THIS LINE */
        this.index = index;
        this.indexFull = `${index + 1}`;

        this.name = data['name'];
        this.type = data['type'];
        this.nameFull = data['nameFull'] ?? null;
        this.text = data['text'] ?? null;
        this.dependant = data['dependant'] ?? null;
        this.repeat = data['repeat'] ?? null;
        this.needed = data['needed'] ?? null;
        this.target = data['target'] ?? null;
        this.times = data['times'] ? parseInt(String(data['times']), 10) : null;
        this.required = data['required'];

        if (data['answers']) {
            this.answers = [...data['answers']];   // plain strings
        }

        this.detail = data['detail'] ? new Detail(data['detail']) : null;
        this.showDetail = data['show_detail'] ?? null;
        this.freeText = data['free_text'] ?? null;
        this.showIndex = data['show_index'] ?? true;
    }
}

export class Detail {
    text: string;
    elements: Element[];

    constructor(data: DetailConfig) {
        this.text = data['text'];
        this.elements = data['elements'].map((el, idx) => new Element(idx, el));
    }
}

export class Element {
    /* DO NOT REMOVE THIS ATTRIBUTE */
    index: number;

    key: string;
    items: string[];

    constructor(index: number, data: DetailElementConfig) {
        /* DO NOT REMOVE THIS LINE */
        this.index = index;

        this.key = data['key'];
        this.items = [...data['items']];
    }
}
