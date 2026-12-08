/*
 * This class provides a representation of a single dimension stored in the Amazon S3 bucket. which must be asked to each worker
 * Each field of such dimensions must be mapped to an attribute of this class and set up in the constructor as it is shown.
 */

import {BaseInstruction, type BaseInstructionConfig} from "./instructions/base-instruction";

interface JustificationConfig {
    text: string;
    min_words: number;
}

interface UrlConfig {
    enable?: boolean;
    instructions?: BaseInstructionConfig | false | null;
}

interface ScaleConfig<Type extends string> {
    type: Type;
    instructions?: BaseInstructionConfig | false | null;
}

interface MappingConfig {
    label: string;
    description?: string | false | null;
    value: string;
    separator?: boolean;
}

interface CategoricalScaleConfig extends ScaleConfig<'categorical'> {
    mapping: MappingConfig[];
    multiple_selection?: boolean;
}

interface IntervalScaleConfig extends ScaleConfig<'interval'> {
    min: number;
    max: number;
    step?: number;
}

interface MagnitudeScaleConfig extends ScaleConfig<'magnitude_estimation'> {
    min: number;
}

interface PairwiseScaleConfig extends ScaleConfig<'pairwise'> {
    id?: number;
}

interface StyleConfig {
    type: string;
    position: string;
    orientation?: string;
    separator?: boolean;
}

export interface DimensionConfig {
    name: string;
    task_type?: string[] | null;
    name_pretty?: string | false | null;
    description?: string | false | null;
    example?: string | false | null;
    justification?: JustificationConfig | false | null;
    url?: UrlConfig | boolean | null;
    pairwise?: boolean | null;
    scale?: CategoricalScaleConfig | IntervalScaleConfig | MagnitudeScaleConfig | PairwiseScaleConfig | false | null;
    style?: StyleConfig | false | null;
    gold?: boolean | null;
    gold_question_check?: boolean | null;
}

export class Dimension {

    index: number;

    name: string;
    name_pretty: string | null;
    description: string | null;
    example: string | null;
    justification: Justification | null;
    url: Url | null;
    pairwise: boolean | null;
    scale?: ScaleCategorical | ScaleInterval | ScaleMagnitude | ScalePairwise | null;
    gold: boolean | null;
    style: Style | null;
    task_type: string[] | null;

    constructor(
        index: number,
        data: DimensionConfig
    ) {
        this.index = index;

        if ('gold_question_check' in data) {
            data.gold = data.gold_question_check;
            delete data.gold_question_check;
        }
        this.name = data.name;
        this.task_type = data.task_type || null;
        this.name_pretty = data.name_pretty || null;
        this.description = data.description || null;
        this.example = data.example || null;
        this.justification = data.justification ? new Justification(data.justification) : null;
        this.url = data.url ? new Url(data.url) : null;
        this.pairwise = data.pairwise || null;
        if (data.scale) {
            switch (data.scale.type) {
                case 'categorical':
                    this.scale = new ScaleCategorical(data.scale);
                    break;
                case 'interval':
                    this.scale = new ScaleInterval(data.scale);
                    break;
                case 'magnitude_estimation':
                    this.scale = new ScaleMagnitude(data.scale);
                    break;
                case 'pairwise':
                    this.scale = new ScalePairwise(data.scale);
                    break;
            }
        } else {
            this.scale = null;
        }
        this.style = data.style ? new Style(data.style) : null;
        this.gold = data.gold || null;
    }

}


export class Justification {

    text: string;
    min_words: number;

    constructor(
        data: JustificationConfig
    ) {
        this.text = data.text;
        this.min_words = data.min_words;
    }

}

export class Url {

    enable: boolean;
    instructions: BaseInstruction | null;

    constructor(
        data: UrlConfig | boolean
    ) {
        const config = typeof data === 'object' ? data : null;
        this.enable = !!config?.enable;
        this.instructions = config?.instructions ? new BaseInstruction(0, config.instructions) : null;
    }

}


export class Scale<Type extends string = string> {

    type: Type;
    instructions: BaseInstruction | null;

    constructor(
        data: ScaleConfig<Type>
    ) {
        this.type = data.type;
        this.instructions = data.instructions ? new BaseInstruction(0, data.instructions) : null;
    }

}


export class ScalePairwise extends Scale<'pairwise'> {

    index?: number;

    constructor(
        data: PairwiseScaleConfig
    ) {
        super(data);
        this.index = data.id;
    }
}

export class ScaleCategorical extends Scale<'categorical'> {

    mapping: Mapping[];
    multipleSelection: boolean;

    constructor(
        data: CategoricalScaleConfig
    ) {
        super(data);
        this.mapping = data.mapping.map((value, index) => new Mapping(index, value));
        this.multipleSelection = !!data.multiple_selection;
    }

}

export class Mapping {

    index: number;
    label: string;
    description?: string | false | null;
    value: string;
    separator: boolean;

    constructor(
        index: number,
        data: MappingConfig
    ) {
        this.index = index;
        this.label = data.label;
        this.description = data.description;
        this.value = data.value;
        this.separator = data.separator || false;
    }

    labelSplitted() {
        return this.label.split(" ").join('<br />');
    }

}

export class ScaleInterval extends Scale<'interval'> {

    min: number;
    max: number;
    step?: number;

    constructor(
        data: IntervalScaleConfig
    ) {
        super(data);
        this.min = data.min;
        this.max = data.max;
        this.step = data.step;
    }

}

export class ScaleMagnitude extends Scale<'magnitude_estimation'> {

    min: number;

    constructor(
        data: MagnitudeScaleConfig
    ) {
        super(data);
        this.min = data.min;
    }

}

export class Style {

    type: string;
    position: string;
    orientation?: string;
    separator: boolean | null;

    constructor(
        data: StyleConfig
    ) {
        this.type = data.type;
        this.position = data.position;
        this.orientation = data.orientation;
        this.separator = data.separator || null;
    }

}
