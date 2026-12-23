import type {BaseResponse} from "./base-response";

export type SearchVisitedResponse = Pick<BaseResponse, "url" | "name">;

export interface SearchQueryEvent {
    text: string;
    encoded: string;
}

export interface SearchSelectionEvent {
    response: BaseResponse;
    queryIndex?: number;
}

export interface SearchResultsEvent {
    queryIndex?: number;
    nextProviderPage?: {source: string; offset: number | null};
    requestFailed?: boolean;
    decodedResponses: BaseResponse[];
    estimatedMatches: number;
    resultsRetrieved: number;
    resultsToSkip: number;
    resultsAmount: number;
    pageIndex: number;
    pageSize: number;
}
