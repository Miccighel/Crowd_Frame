/*
 * This class provides a representation of the general task instructions stored in the Amazon S3 bucket.
 * Each field of such instructions must be mapped to an attribute of this class and set up in the constructor as it is shown.
 */
export interface BaseInstructionConfig {
    label?: string | false | null;
    caption?: string | false | null;
    label_repetition?: string | false | null;
    caption_repetition?: string | false | null;
    text?: string | false | null;
    steps?: string[] | false | null;
    task_type?: string[] | null;
}

export class BaseInstruction {

    /* DO NOT REMOVE THIS ATTRIBUTE */
    index: number;
    label: string | null;
    caption: string | null;
    labelRepetition: string | null;
    captionRepetition: string | null;
    text: string | null;
    task_type: string[] | null;

    constructor(
        index: number,
        data: BaseInstructionConfig
    ) {
        /* DO NOT REMOVE THIS LINE */
        this.index = index;
        this.label = data.label || null;
        this.caption = data.caption || null;
        this.labelRepetition = data.label_repetition || null;
        this.captionRepetition = data.caption_repetition || null;
        if (data.steps) {
            this.text = data.steps.join("\r\n");
            delete data.steps;
        } else {
            this.text = data.text || null;
        }
        this.task_type = data.task_type || null;
    }

}
