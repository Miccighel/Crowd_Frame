interface SearchResponseParameters extends Record<string, unknown> {
    identifier?: string;
    date_last_crawled?: string;
    display_url?: string;
    page_language?: string;
    is_navigational?: boolean;
    is_family_friendly?: boolean;
    extra_snippets?: string[];
    sort_title?: string;
    resultUUID?: string | null;
}

/*
 * This class provides an implementation for the base type of response emitted by SearchEngineBodyComponent using a <<resultEmitter>>.
 * It represents the result of the <<decodeResponse>> operation applied to a raw responses returned by one of the search engine services.
 * It is the standard interface to handle the result of queries performed to a service through SearchEngineBodyComponent.
 */
export class BaseResponse {

    /* Core parameters */
    url: string;
    name: string;
    snippet: string;
    visited: boolean;

    /* Additional parameters*/
    parameters: SearchResponseParameters = {};

    constructor(
        url: string,
        name: string,
        snippet: string,
        visited: boolean
    ) {
        this.url = url;
        this.name = name;
        this.snippet = snippet;
        this.visited = visited;
    }

    public setParameter<K extends string>(parameter: K, value: SearchResponseParameters[K]) {
        this.parameters[parameter] = value
    }

    public getParameter<K extends string>(parameter: K): SearchResponseParameters[K] {
        return this.parameters[parameter]
    }

}

