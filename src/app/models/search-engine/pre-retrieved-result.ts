export interface PreRetrievedResultConfig {
    result_uuid?: string | null
    page_name?: string | null
    page_snippet?: string | null
    page_url?: string | null
    page_title?: string | null
    page_summary?: string | null
    query_text?: string | null
}

export class PreRetrievedResult {

    elementID: string
    resultUUID?: string | null

    pageName?: string | null
    pageSnippet?: string | null
    pageUrl?: string | null
    pageTitle?: string | null
    pageSummary?: string | null

    queryText?: string | null

    visited = false
    constructor(
        elementID: string,
        data: PreRetrievedResultConfig | null
    ) {
        this.elementID = elementID
        this.resultUUID = data ? data["result_uuid"] : null;
        this.pageName = data ? data["page_name"] : null;
        this.pageSnippet = data ? data["page_snippet"] : null;
        this.pageUrl = data ? data["page_url"] : null;
        this.pageSummary = data ? data["page_summary"] : null;
        this.pageTitle = data ? data["page_title"] : null;
        this.queryText = data ? data["query_text"] : null;
    }

    public prettyPrintSummary() {
        if (!this.pageSummary) {
            return ''; // Return an empty string if no summary is provided or it's null/undefined
        }
        return this.pageSummary
    }

}