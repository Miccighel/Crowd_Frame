/* Core */
import { Component, EventEmitter, OnInit, Output, ChangeDetectionStrategy } from "@angular/core";
import {
    UntypedFormArray,
    UntypedFormBuilder,
    UntypedFormGroup,
    Validators,
} from "@angular/forms";
/* Services */
import { ConfigService } from "../../../../services/config.service";
import { LocalStorageService } from "../../../../services/local-storage.service";
/* Models */
import { SearchEngineSettings, type SearchEngineConfig } from "../../../../models/search-engine/search-engine-settings";
import { S3Service, type S3Config } from "../../../../services/aws/s3.service";

interface SourceType {
    value: string | null;
    viewValue: string;
}

interface CachedSearchEngineConfig {
    configuration: SearchEngineConfig;
}

@Component({
    selector: "app-search-engine-step",
    templateUrl: "./search-engine-step.component.html",
    styleUrls: ["../../generator.component.scss"],
    changeDetection: ChangeDetectionStrategy.Eager,
    standalone: false
})
export class SearchEngineStepComponent implements OnInit {
    configService: ConfigService;
    /* Service which wraps the interaction with S3 */
    S3Service: S3Service;
    /* Service which wraps the interaction with browser's local storage */
    localStorageService: LocalStorageService;

    /* STEP #5 - Search Engine */

    dataStored: SearchEngineSettings;

    formStep: UntypedFormGroup;

    /*
     * Available search engine sources:
     *  - BraveWebSearch        → Brave (general web search)
     *  - GoogleWebSearch       → Google Programmable Search
     *  - FakerWebSearch        → Synthetic/fake results (debug / sandbox)
     *  - PubmedSearch          → PubMed (biomedical literature)
     */
    sourceTypes: SourceType[] = [
        { value: null,              viewValue: $localize`:@@generatorNoSearchEngine:No search engine` },
        { value: "BraveWebSearch",  viewValue: $localize`:@@generatorSearchBrave:Brave (general web search)` },
        { value: "GoogleWebSearch", viewValue: $localize`:@@generatorSearchGoogle:Google (Programmable Search)` },
        { value: "FakerWebSearch",  viewValue: $localize`:@@generatorSearchFaker:Faker (synthetic debug search)` },
        { value: "PubmedSearch",    viewValue: $localize`:@@generatorSearchPubMed:PubMed (biomedical articles)` },
    ];

    @Output() formEmitter = new EventEmitter<UntypedFormGroup>();

    configurationSerialized = "";
    private preRetrievedConfig?: Pick<SearchEngineConfig, "results_retrieved" | "results_retrieved_settings">;

    constructor(
        localStorageService: LocalStorageService,
        configService: ConfigService,
        S3Service: S3Service,
        private _formBuilder: UntypedFormBuilder
    ) {
        this.configService = configService;
        this.S3Service = S3Service;
        this.localStorageService = localStorageService;
        this.initalizeControls();
    }

    public initalizeControls() {
        this.dataStored = new SearchEngineSettings();
        this.formStep = this._formBuilder.group({
            source: [""],
            domains_filter: this._formBuilder.array([]),
        });
    }

    private async loadConfiguration(env: S3Config): Promise<SearchEngineConfig | null> {
        const serialized = this.localStorageService.getItem("search-engine-settings");
        const cached: CachedSearchEngineConfig | SearchEngineConfig | null = serialized ? JSON.parse(serialized) : null;

        if (cached && "configuration" in cached) return cached.configuration;
        if (cached && ("results_retrieved" in cached || "results_retrieved_settings" in cached)) return cached;

        /* Older drafts saved only the editable fields. Read the results from the batch file. */
        const original = await Promise.resolve(this.S3Service.downloadSearchEngineSettings(env)).catch((error: unknown) => {
            if (cached && error instanceof Error && error.name === "NoSuchKey") return null;
            throw error;
        });
        if (!cached) return original;

        return {
            ...cached,
            results_retrieved: original?.results_retrieved,
            results_retrieved_settings: original?.results_retrieved_settings,
        };
    }

    public async ngOnInit() {
        this.configurationSerialized = "";
        this.preRetrievedConfig = undefined;
        this.initalizeControls();
        const loadingForm = this.formStep;
        const env = { ...this.configService.environment };
        const rawSettings = await this.loadConfiguration(env);

        const currentEnv = this.configService.environment;
        if (this.formStep !== loadingForm || env.configuration_local !== currentEnv.configuration_local
            || this.S3Service.getFolder(env) !== this.S3Service.getFolder(currentEnv)) return;

        this.dataStored = new SearchEngineSettings(rawSettings);
        this.preRetrievedConfig = {
            results_retrieved: rawSettings?.results_retrieved,
            results_retrieved_settings: rawSettings?.results_retrieved_settings,
        };

        /*
         * Backwards compatibility:
         * If an older configuration still has BingWebSearch set,
         * map it to FakerWebSearch by default (closest behaviour).
         */
        if (this.dataStored?.source === "BingWebSearch") {
            this.dataStored.source = "FakerWebSearch";
        }

        this.formStep = this._formBuilder.group({
            source: [this.dataStored ? this.dataStored.source : ""],
            domains_filter: this._formBuilder.array([]),
        });

        if (this.dataStored?.domains_filter?.length) {
            this.dataStored.domains_filter.forEach((domain) =>
                this.addDomain(domain)
            );
        }

        const form = this.formStep;
        form.valueChanges.subscribe(() => {
            if (this.formStep === form) this.serializeConfiguration();
        });

        this.serializeConfiguration();
        this.formEmitter.emit(this.formStep);
    }

    domains(): UntypedFormArray {
        return this.formStep?.get("domains_filter") as UntypedFormArray;
    }

    addDomain(domain: string | null = null) {
        this.domains().push(
            this._formBuilder.group({
                url: [domain ? domain : "", Validators.required],
            })
        );
    }

    removeDomain(domainIndex: number) {
        this.domains().removeAt(domainIndex);
    }

    /* JSON OUTPUT */

    serializeConfiguration() {
        if (!this.preRetrievedConfig) return;

        const formValue: { source: SearchEngineConfig["source"]; domains_filter: { url: string }[] } =
            JSON.parse(JSON.stringify(this.formStep.value));
        const configuration: SearchEngineConfig = {
            ...formValue,
            source: formValue.source || false,
            domains_filter: formValue.source ? formValue.domains_filter.map(domain => domain.url) : [],
            ...this.preRetrievedConfig,
        };

        this.configurationSerialized = JSON.stringify(configuration);
        const cached: CachedSearchEngineConfig = { configuration };
        this.localStorageService.setItem("search-engine-settings", JSON.stringify(cached));
    }
}
