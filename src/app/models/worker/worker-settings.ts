export interface WorkerSettingsConfig {
    block?: boolean;
    blacklist?: readonly string[];
    whitelist?: readonly string[];
    blacklist_batches?: readonly string[];
    whitelist_batches?: readonly string[];
}

export class WorkerSettings {

    block: boolean;
    blacklist: Array<string>;
    whitelist: Array<string>;
    /* Batches to blacklist */
    blacklist_batches: Array<string>;
    /* Batches to whitelist */
    whitelist_batches: Array<string>;

    constructor(data: WorkerSettingsConfig | null = null) {
        const settings = data || {};
        this.block = 'block' in settings ? settings.block! : false;
        this.blacklist = 'blacklist' in settings ? [...settings.blacklist!] : [];
        this.whitelist = 'whitelist' in settings ? [...settings.whitelist!] : [];
        this.blacklist_batches = 'blacklist_batches' in settings ? [...settings.blacklist_batches!] : [];
        this.whitelist_batches = 'whitelist_batches' in settings ? [...settings.whitelist_batches!] : [];
    }

}
