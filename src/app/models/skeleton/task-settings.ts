/* Local titleize helper — replaces package 'titleize' */
function titleize(str: string): string {
    return str
        .replace(/_/g, ' ')
        .toLowerCase()
        .split(' ')
        .map(w => w.charAt(0).toUpperCase() + w.slice(1))
        .join(' ');
}

type NumericSetting = number | string;

interface TimeCheckByElement {
    default?: number;
    document?: number;
    document_task_type?: Record<string, number>;
    document_id?: Record<string, number>;
    questionnaire?: number;
    questionnaire_position_start?: number;
    questionnaire_position_end?: number;
    questionnaire_name?: Record<string, number>;
}

interface AttributeConfig {
    name: string;
    name_pretty?: string | boolean | null;
    is_video?: boolean;
}

interface AttributeMainConfig extends AttributeConfig {
    show?: boolean | string[];
    annotate?: boolean;
    required?: boolean;
}

interface AttributePostConfig extends AttributeConfig {
    index: number;
    text?: string | boolean;
}

interface DimensionPostConfig {
    name: string;
    indexes: number[];
}

interface PostAssessmentConfig {
    attributes?: AttributePostConfig[];
    dimensions?: DimensionPostConfig[];
}

interface AnnotatorConfig {
    type: string;
    values?: AnnotatorValue[];
}

export interface CountdownAttributeValue {
    name: unknown;
    time: NumericSetting;
}

export interface CountdownPositionValue {
    position?: number;
    name?: number;
    time: NumericSetting;
}

type LoggerOptions = Record<string, Record<string, boolean | string>>;

export interface TaskSettingsConfig {
    modality?: string;
    allowed_tries: NumericSetting;
    time_assessment?: NumericSetting;
    time_check_amount: number | TimeCheckByElement;
    require_video_completion?: boolean;
    worker_document_fields?: string[];
    attributes?: AttributeMainConfig[];
    statements?: AttributeMainConfig[][];
    element_labels?: Record<string, string> | null;
    post_assessment?: PostAssessmentConfig | boolean | null;
    annotator?: AnnotatorConfig | boolean | null;
    countdown_time?: NumericSetting | boolean | null;
    countdown_behavior?: string | boolean | null;
    countdown_modality?: string | boolean | null;
    countdown_attribute?: string | boolean | null;
    countdown_attribute_values?: CountdownAttributeValue[];
    countdown_position_values?: CountdownPositionValue[];
    messages?: string[];
    logger?: boolean;
    logger_option?: LoggerOptions | boolean | null;
    server_endpoint?: string | null;
    domains_to_filter?: string[];
    domains_filter?: string[];
}

export class TaskSettings {
    modality?: string | null;
    allowed_tries: number;
    time_assessment: number;
    time_check_amount: number | TimeCheckByElement;
    require_video_completion: boolean;
    attributesMain: Array<AttributeMain>;
    element_labels: Record<string, string> | null;
    post_assessment: PostAssessmentConfig | boolean | null;
    attributesPost: Array<AttributePost>;
    dimensionsPost: Array<DimensionPost>;
    annotator: Annotator | null;
    countdownTime: number | null;
    countdown_behavior: string | boolean | null;
    countdown_modality: string | boolean | null;
    countdown_attribute: string | boolean | null;
    countdown_attribute_values: CountdownAttributeValue[];
    countdown_position_values: CountdownPositionValue[];
    messages: string[];
    logger_enable: boolean;
    logger_options: LoggerOptions | boolean;
    logger_server_endpoint: string | null;

    get countdownEnabled(): boolean {
        return this.countdownTime !== null;
    }

    constructor(data: TaskSettingsConfig | null = null) {
        if (data) {
            if ('domains_to_filter' in data) {
                data.domains_filter = data.domains_to_filter;
                delete data.domains_to_filter;
            }
        }

        this.modality = data ? data.modality : null;
        this.allowed_tries = data ? parseInt(String(data.allowed_tries)) : 0;
        /* An existing task can omit its time limit. */
        this.time_assessment = data ? parseFloat(String(data.time_assessment)) : 2;
        this.time_check_amount = data ? data.time_check_amount : 0;
        if (typeof this.time_check_amount !== 'number' && !this.time_check_amount.default) {
            this.time_check_amount.default = 0;
        }

        this.require_video_completion = data?.require_video_completion === true;
        this.attributesMain = [];
        for (const attributes of [data?.attributes ?? [], data?.statements?.[0] ?? []]) {
            for (const [index, attribute] of attributes.entries()) {
                this.attributesMain.push(new AttributeMain(index, attribute));
            }
        }

        this.post_assessment = data?.post_assessment ?? null;
        this.attributesPost = [];
        this.dimensionsPost = [];

        if (this.post_assessment && typeof this.post_assessment === 'object') {
            for (const attr of this.post_assessment.attributes ?? []) {
                this.attributesPost.push(new AttributePost(attr));
            }
            for (const dim of this.post_assessment.dimensions ?? []) {
                this.dimensionsPost.push(new DimensionPost(dim));
            }
        }

        this.element_labels = data?.element_labels ?? null;
        this.annotator = data?.annotator && typeof data.annotator === 'object' ? new Annotator(data.annotator) : null;
        const configuredCountdown = data?.countdown_time;
        const countdownSeconds = parseInt(String(configuredCountdown));
        this.countdownTime = Number.isFinite(countdownSeconds) && Number(configuredCountdown) >= 0 ? countdownSeconds : null;

        const countdownBehavior = data?.countdown_behavior ?? null;
        /* Older configurations saved by the Generator used the singular value. */
        this.countdown_behavior = countdownBehavior === 'disable_form' ? 'disable_forms' : countdownBehavior;
        this.countdown_modality = data?.countdown_modality ?? null;
        this.countdown_attribute = data?.countdown_attribute ?? null;

        this.countdown_attribute_values = [...(data?.countdown_attribute_values ?? [])];
        this.countdown_position_values = [...(data?.countdown_position_values ?? [])];

        this.logger_enable = !!data?.logger;
        this.logger_options = data
            ? data.logger_option ?? {
            button: {general: 'false', click: 'false'},
            mouse: {general: 'false', mouseMovements: 'false', leftClicks: 'false', rightClicks: 'false'},
            keyboard: {general: 'false', shortcuts: 'false', keys: 'false'},
            textInput: {general: 'false', paste: 'false', delete: 'false'},
            clipboard: {general: 'false', copy: 'false', cut: 'false'},
            radio: {general: 'false', change: 'false'},
            'search-engine-body': {general: 'false', query: 'false', result: 'false'},
            various: {general: 'false', selection: 'false', unload: 'false', 'focus&blur': 'false', scroll: 'false', resize: 'false'}
        }
            : {};

        this.logger_server_endpoint = data?.server_endpoint ?? null;
        this.messages = [...(data?.messages ?? [])];
    }
}

export class DocumentCategory {
    name: string;
    name_pretty: string;
    values_number: number;
    selected: boolean;
    worker_assignment: number;

    constructor(name: string, values_number: number, worker_assignment: number, selected?: boolean, name_pretty?: string) {
        this.name = name;
        this.name_pretty = name_pretty ?? titleize(name);
        this.values_number = values_number;
        this.selected = selected ?? false;
        this.worker_assignment = worker_assignment;
    }
}

export class Attribute {
    index: number;
    name: string;
    name_pretty: string;
    is_video: boolean;

    constructor(index: number, data: AttributeConfig) {
        this.index = index;
        this.name = data.name;
        this.name_pretty = typeof data.name_pretty === 'string' && data.name_pretty ? data.name_pretty : titleize(this.name);

        /* unified video detection */
        this.is_video = !!data.is_video;
    }

    public isImage(v: string): boolean {
        return this.name.toLowerCase().includes('image') && /\.(png|jpe?g|gif|svg)$/i.test(v);
    }
}

export class AttributeMain extends Attribute {
    show?: boolean | string[];
    annotate: boolean;
    required: boolean;

    constructor(index: number, data: AttributeMainConfig) {
        super(index, data);
        this.show = data.show;
        this.annotate = !!data.annotate;
        this.required = !!data.required;
    }
}


export class DimensionPost {
    name: string;
    indexes: Array<number>;

    constructor(data: DimensionPostConfig) {
        this.name = data.name;
        this.indexes = [...data.indexes];
    }
}

export class AttributePost extends Attribute {
    text?: string | boolean;

    constructor(data: AttributePostConfig) {
        super(data.index, data);
        this.text = 'text' in data ? data.text : false;
    }
}

export class Annotator {
    type: string;
    values: AnnotatorValue[] = [];

    constructor(data: AnnotatorConfig) {
        this.type = data.type;
        if (Array.isArray(data.values)) {
            this.values = data.values;
        }
    }
}

export interface AnnotatorValue {
    label: string;
    color: string;
}
