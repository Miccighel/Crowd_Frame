import {PreRetrievedResult, type PreRetrievedResultConfig} from "./pre-retrieved-result";

type PreRetrievedResultGroup = (PreRetrievedResultConfig | null)[] | Record<string, PreRetrievedResultConfig | null>;

export interface SearchEngineConfig {
    source?: string | boolean | null
    domains_filter?: string[]
    domains_to_filter?: string[] | null
    results_retrieved?: Record<string, PreRetrievedResultGroup> | null
    results_retrieved_settings?: { display_modality?: string | null } | null
}

export class SearchEngineSettings {

    source?: SearchEngineConfig['source']
    domains_filter: string[]
    pre_retrieved_results: PreRetrievedResult[]
    pre_retrieved_results_settings?: PreRetrievedResultsSettings | null

    constructor(data: SearchEngineConfig | null = null) {
        this.source = data ? data.source : null;
        this.domains_filter = data && 'domains_filter' in data ? [...data.domains_filter!] : [];
        this.pre_retrieved_results = [];
        if (!data) return;

        if (data.domains_to_filter) {
            for (const domain of data.domains_to_filter) this.domains_filter.push(domain);
        }

        const preRetrievedResultsSet = data.results_retrieved;
        if (preRetrievedResultsSet && typeof preRetrievedResultsSet === 'object') {
            for (const [elementId, results] of Object.entries(preRetrievedResultsSet)) {
                for (const result of Object.values(results)) {
                    this.pre_retrieved_results.push(new PreRetrievedResult(elementId, result));
                }
            }
        }

        this.pre_retrieved_results_settings = data.results_retrieved_settings
            ? new PreRetrievedResultsSettings(data)
            : null;
    }

}

export enum DisplayModality {
    Link = 'link',
    Summary = 'summary'
}

export class PreRetrievedResultsSettings {

    displayModality?: DisplayModality | null;

    constructor(data: SearchEngineConfig | null = null) {
        const modality = data?.results_retrieved_settings?.display_modality;
        if (modality) {
            this.displayModality = modality === DisplayModality.Link || modality === DisplayModality.Summary
                ? modality
                : null;
        } else if (!data) {
            this.displayModality = null;
        }
    }
}
