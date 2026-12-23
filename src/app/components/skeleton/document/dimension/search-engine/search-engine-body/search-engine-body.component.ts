/* Core modules */
import {
  ChangeDetectorRef,
  Component,
  EventEmitter,
  Input,
  OnInit,
  Output,
  ViewChild,
  AfterViewInit,
  ChangeDetectionStrategy,
  DestroyRef,
  inject
} from "@angular/core";
import {defer, Observable, of} from "rxjs";
import {takeUntilDestroyed} from "@angular/core/rxjs-interop";
import {catchError, finalize, map, tap} from "rxjs/operators";
/* Loading screen module */
import {NgxUiLoaderService} from "ngx-ui-loader";
/* Material design modules */
import {MatPaginator} from "@angular/material/paginator";
/* Reactive forms modules */
import {
    UntypedFormBuilder,
    UntypedFormControl,
    UntypedFormGroup,
    Validators
} from "@angular/forms";
/* Models */
import {Task} from "../../../../../../models/skeleton/task";
import {Worker} from "../../../../../../models/worker/worker";
import {
    DisplayModality,
    PreRetrievedResultsSettings,
    SearchEngineSettings
} from "../../../../../../models/search-engine/search-engine-settings";
import {CustomDataSource} from "../../../../../../models/search-engine/custom-data-source";
import {BaseResponse} from "../../../../../../models/search-engine/base-response";
import type {SearchQueryEvent, SearchResultsEvent, SearchSelectionEvent, SearchVisitedResponse} from "../../../../../../models/search-engine/search-engine-events";
import {DataRecord, type SavedRetrievedResponses, type SavedSearchQuery, type SavedSearchResponse} from "../../../../../../models/skeleton/data-record";
import {Dimension} from "app/models/skeleton/dimension";
import {PubmedSearchResponse} from "../../../../../../models/search-engine/pubmed-search-response";
import {FakeSearchResponse} from "../../../../../../models/search-engine/fake-search-response";
import {BraveWebSearchResponse} from "../../../../../../models/search-engine/brave-web-search-response";
import {GoogleWebSearchResponse} from "../../../../../../models/search-engine/google-web-search-response";
import {BraveService} from "../../../../../../services/search-engine/brave.service";
import {GoogleService} from "../../../../../../services/search-engine/google.service";
import {PreRetrievedResult} from "../../../../../../models/search-engine/pre-retrieved-result";
import {SectionService} from "../../../../../../services/section.service";
import {ConfigService} from "../../../../../../services/config.service";
import {CookieService} from "ngx-cookie-service";
import {S3Service} from "../../../../../../services/aws/s3.service";
import {PubmedService} from "../../../../../../services/search-engine/pubmed.service";
import {FakerService} from "../../../../../../services/search-engine/faker.service";

@Component({
    selector: "app-search-engine-body",
    templateUrl: "./search-engine-body.component.html",
    styleUrls: ["./search-engine-body.component.scss"],
    changeDetection: ChangeDetectionStrategy.Eager,
    standalone: false
})
/*
 * This class implements a custom search engine which can be used within crowdsourcing tasks.
 */
export class SearchEngineBodyComponent implements OnInit, AfterViewInit {

    /* Pubmed free API key */
    pubmedApiKey: string;
    /* Brave Search API key */
    braveApiKey: string;
    /* Google Custom Search API key */
    googleApiKey: string;
    /* Google Programmable Search Engine ID (cx) */
    googleCx: string;

    /*
     * Object to wrap search engine settings
     * source: possible values are
     * "BraveWebSearch", "GoogleWebSearch",
     * "PubmedSearch", "FakerWebSearch"
     * domainsToFilter: array of domains to filter out from search results
     */
    settings: SearchEngineSettings;
    ngxService: NgxUiLoaderService;
    configService: ConfigService;
    S3Service: S3Service;
    cookieService: CookieService;
    sectionService: SectionService;
    changeDetector: ChangeDetectorRef;

    /* Implementation to query fakeJSON (Service + REST Interface)*/
    fakerService: FakerService;
    fakerSearchResponse: Array<FakeSearchResponse>;

    /* Implementation to query Pubmed (Service + REST Interface)*/
    pubmedService: PubmedService;
    pubmedSearchResponse: PubmedSearchResponse;

    /* Implementation to query Brave Web Search (Service + REST Interface) */
    braveService: BraveService;
    braveWebSearchResponse: BraveWebSearchResponse;

    /* Implementation to query Google Custom Search (Service + REST Interface) */
    googleService: GoogleService;
    googleWebSearchResponse: GoogleWebSearchResponse;

    /* Angular Reactive Form builder (see https://angular.io/guide/reactive-forms) */
    formBuilder: UntypedFormBuilder;

    @Input() worker: Worker;
    @Input() documentIndex: number;
    @Input() dimension: Dimension;
    @Input() resultsRetrievedForms: Array<Array<Object>>;
    @Input() resetEvent?: EventEmitter<void>;
    @Input() disableEvent?: Observable<boolean>;

    private readonly destroyRef = inject(DestroyRef);

    task: Task;
    dimensionIndex: number;

    previousDataRecord: DataRecord;
    preRetrievedResultsSettings: PreRetrievedResultsSettings;
    preRetrievedResults: Array<PreRetrievedResult>;

    /* Search form UI controls */
    searchForm: UntypedFormGroup;
    searchStarted: boolean;
    searchInProgress: boolean;
    searchFailed = false;
    searchPerformed: boolean;
    query: UntypedFormControl;
    searchButtonEnabled: boolean;
    urls: UntypedFormControl;

    @ViewChild(MatPaginator) paginator: MatPaginator;

    /* Stored query text */
    queryValue: string;
    /* Last searched query text */
    lastQueryValue: string;

    /* Data source */
    dataSource: CustomDataSource;
    displayedColumns = ["name"];

    /* Data and search parameters */
    estimatedMatches = 0;
    resultsAmount = 0;
    searchAmount = 0;
    baseResponses: Array<BaseResponse> = [];
    private restoredQueryIndex?: number;
    private nextProviderOffset?: number | null;
    private readonly restoredResponses = new WeakMap<BaseResponse, {response: SearchVisitedResponse; queryIndex: number}>();

    /* Event emitters */
    /* EMITTER: Query inserted by user */
    @Output() queryEmitter = new EventEmitter<SearchQueryEvent>();
    /* EMITTER: Responses retrieved by search engine */
    @Output() resultEmitter = new EventEmitter<SearchResultsEvent>();
    /* EMITTER: Response selected by user */
    @Output() selectedRowEmitter = new EventEmitter<SearchSelectionEvent>();
    @Output() visitedRowEmitter = new EventEmitter<SearchVisitedResponse>();

    /* |--------- CONSTRUCTOR IMPLEMENTATION ---------| */
    constructor(
        changeDetector: ChangeDetectorRef,
        ngxService: NgxUiLoaderService,
        S3Service: S3Service,
        fakerService: FakerService,
        sectionService: SectionService,
        pubmedService: PubmedService,
        configService: ConfigService,
        formBuilder: UntypedFormBuilder,
        cookieService: CookieService,
        braveService: BraveService,
        googleService: GoogleService
    ) {
        this.changeDetector = changeDetector;
        this.ngxService = ngxService;
        this.S3Service = S3Service;
        this.fakerService = fakerService;
        this.pubmedService = pubmedService;
        this.braveService = braveService;
        this.googleService = googleService;
        this.configService = configService;
        this.sectionService = sectionService;
        this.formBuilder = formBuilder;
        this.cookieService = cookieService;

        this.task = this.sectionService.task;
        this.documentIndex = 0;
        this.searchStarted = true;
        this.searchInProgress = false;
        this.searchButtonEnabled = true;

        this.pubmedApiKey = this.configService.environment.pubmed_api_key;
        this.braveApiKey = this.configService.environment.brave_api_key;
        this.googleApiKey = this.configService.environment.google_api_key;
        this.googleCx = this.configService.environment.google_cx;

        if (this.configService.environment.production) {
            this.braveService.endPoint =
                `${this.configService.environment.api_gateway_endpoint}/brave`;
            this.googleService.endPoint =
                `${this.configService.environment.api_gateway_endpoint}/google`;
        }
    }

    /**
     * Defensive helper: ensures resultsRetrievedForms and all nested levels are arrays/objects as needed
     */
    private ensureResultsRetrievedFormsReady() {
        if (typeof this.documentIndex !== "number" || this.documentIndex < 0) return;
        if (typeof this.dimensionIndex !== "number" || this.dimensionIndex < 0) return;
        this.resultsRetrievedForms ??= [];
        this.resultsRetrievedForms[this.documentIndex] ??= [];
        this.resultsRetrievedForms[this.documentIndex][this.dimensionIndex] ??= {
            estimatedMatches: 0,
            lastQueryValue: "",
            pageIndex: 0,
            resultsAmount: 0
        };
    }

    /** Safely get the most recent query record for this doc/dimension (or null). */
    private getLastQueryRecordForDocDim(): SavedSearchQuery | null {
        try {
            const all = this.previousDataRecord?.loadSearchEngineQueries()?.data ?? [];
            if (!Array.isArray(all) || all.length === 0) return null;
            let last: SavedSearchQuery | null = null;
            for (const q of all) {
                if (q.document === this.documentIndex && q.dimension === this.dimensionIndex) {
                    if (!last || (q.timestamp ?? 0) > (last.timestamp ?? 0)) last = q;
                }
            }
            return last;
        } catch {
            return null;
        }
    }

    private savedPageOffset(group: SavedRetrievedResponses): number | undefined {
        const skipped = Number(group.results_to_skip);
        if (!(skipped > 0)) return 0;

        const retrieved = Number(group.results_retrieved);
        const amount = group.response?.length ?? 0;
        if (Number.isSafeInteger(skipped) && retrieved > 0 && retrieved === amount) return skipped;
        if (amount === Number(group.results_amount) && amount > retrieved) return 0;
        return undefined;
    }

    private restoreSavedPages(groups: SavedRetrievedResponses[]): SavedSearchResponse[] {
        const positions = new Map<number, SavedSearchResponse>();
        for (const group of groups) {
            const offset = this.savedPageOffset(group);
            if (offset !== undefined) {
                group.response?.forEach((response, index) => positions.set(offset + index, response));
            }
        }

        /* Restore the contiguous results from the start of the search. */
        const responses: SavedSearchResponse[] = [];
        for (let index = 0; positions.has(index); index++) {
            responses.push(positions.get(index));
        }
        return responses;
    }

    protected get paginationLength(): number {
        if (this.nextProviderOffset === undefined) return this.estimatedMatches;
        if (this.nextProviderOffset === null) return this.resultsAmount;

        const pageSize: number = this.resultsRetrievedForms?.[this.documentIndex]?.[this.dimensionIndex]?.["pageSize"] ?? 10;
        const pages = Math.max(1, Math.ceil(this.resultsAmount / pageSize));
        return Math.max(this.estimatedMatches, pages * pageSize + 1);
    }

    private get nextProviderPage(): SearchResultsEvent["nextProviderPage"] {
        if (this.nextProviderOffset !== undefined) {
            return {source: String(this.settings.source), offset: this.nextProviderOffset};
        }
        return undefined;
    }

    private storeNextProviderOffset(offset: number | null, previousResultsAmount: number) {
        this.nextProviderOffset = offset;
        this.showAvailablePage(previousResultsAmount);
    }

    private showAvailablePage(previousResultsAmount = this.baseResponses.length) {
        const lastVisiblePage = Math.max(0, Math.ceil(this.baseResponses.length / this.currentPageSize()) - 1);
        this.paginator.pageIndex = previousResultsAmount ? Math.min(this.currentPageIndex(), lastVisiblePage) : 0;
        this.resultsRetrievedForms[this.documentIndex][this.dimensionIndex]["pageIndex"] = this.paginator.pageIndex;
    }

    /** Paginator-safe helpers used inside the dataSource loader */
    private currentPageIndex(): number {
        return this.paginator?.pageIndex ?? 0;
    }

    private currentPageSize(): number {
        return this.paginator?.pageSize ?? 10;
    }

    private visibleResponses(): BaseResponse[] {
        const pageSize = this.currentPageSize();
        const start = this.currentPageIndex() * pageSize;
        return this.baseResponses.slice(start, start + pageSize);
    }

    ngOnInit() {
        this.dimensionIndex = this.dimension.index;

        /* Defensive: ensure preRetrievedResults and forms arrays exist at all levels */
        if (!this.task.searchEnginePreRetrievedResults) {
            this.task.searchEnginePreRetrievedResults = [];
        }
        if (!this.task.searchEnginePreRetrievedResults[this.documentIndex]) {
            this.task.searchEnginePreRetrievedResults[this.documentIndex] = [];
        }
        this.preRetrievedResults =
            this.task.searchEnginePreRetrievedResults[this.documentIndex] ?? [];
        this.preRetrievedResultsSettings =
            this.task.searchEnginePreRetrievedResultsSettings;
        this.ensureResultsRetrievedFormsReady();

        this.settings = this.task.searchEngineSettings;
        if (this.task.settings.modality !== "conversational") {
            this.previousDataRecord = this.task.mostRecentDataRecordsForDocuments[this.documentIndex];
        }

        const makeLoader = (
            performFetch: (
                query: string,
                resultsToSkip: number,
                queryIndex?: number
            ) => Observable<unknown>
        ) =>
            new CustomDataSource(
                (query = this.lastQueryValue, resultsToSkip, querySentByUser = false) => {
                    this.ensureResultsRetrievedFormsReady();
                    const resultSliceEnd = (this.currentPageIndex() + 1) * this.currentPageSize();

                    const needMore =
                        querySentByUser ||
                        (resultSliceEnd > this.resultsAmount &&
                            this.estimatedMatches > this.resultsAmount) ||
                        this.resultsAmount === 0;

                    const canFetch = this.nextProviderOffset === undefined ? needMore
                        : this.nextProviderOffset !== null && resultSliceEnd > this.resultsAmount;

                    if (canFetch && query) {
                        if (querySentByUser) {
                            this.restoredQueryIndex = undefined;
                            /* EMITTER: The user query is emitted to provide it to an eventual parent component, when the query is sent manually */
                            this.queryEmitter.emit({
                                text: this.lastQueryValue,
                                encoded: encodeURIComponent(this.lastQueryValue)
                            });
                            this.baseResponses = [];
                            this.resultsRetrievedForms[this.documentIndex][
                                this.dimensionIndex
                                ]["baseResponses"] = this.baseResponses;
                        }

                        this.searchFailed = false;
                        this.ngxService.startBackgroundLoader("search-loader");
                        this.searchInProgress = true;

                        const queryIndex = this.restoredQueryIndex;
                        return defer(() => performFetch(query, resultsToSkip, queryIndex)).pipe(
                            map(() => this.visibleResponses()),
                            catchError(() => {
                                this.searchFailed = true;
                                if (querySentByUser) {
                                    this.estimatedMatches = 0;
                                    this.resultsRetrievedForms[this.documentIndex][this.dimensionIndex]["estimatedMatches"] = 0;
                                }
                                this.showAvailablePage();
                                this.resultEmitter.emit({
                                    queryIndex,
                                    nextProviderPage: this.nextProviderPage,
                                    requestFailed: true,
                                    decodedResponses: [],
                                    estimatedMatches: this.estimatedMatches,
                                    resultsRetrieved: 0,
                                    resultsToSkip: resultsToSkip,
                                    resultsAmount: this.resultsAmount,
                                    pageIndex: this.currentPageIndex(),
                                    pageSize: this.currentPageSize()
                                });
                                return of(this.visibleResponses());
                            }),
                            takeUntilDestroyed(this.destroyRef),
                            finalize(() => {
                                this.searchInProgress = false;
                                this.ngxService.stopBackgroundLoader("search-loader");
                            })
                        );
                    }
                    return of(this.visibleResponses());
                }
            );

        if (this.preRetrievedResults.length <= 0) {
            switch (this.settings.source) {
                case "BraveWebSearch":
                    this.searchAmount = this.braveService.SEARCH_AMOUNT;
                    this.dataSource = makeLoader((query, resultsToSkip, queryIndex) => {
                        const providerOffset = this.nextProviderOffset ?? resultsToSkip;
                        return this.braveService
                            .performWebSearch(
                                this.braveApiKey,
                                encodeURIComponent(query),
                                providerOffset,
                                this.searchAmount
                            )
                            .pipe(
                                map((searchResponse) => {
                                    this.braveWebSearchResponse =
                                        this.braveService.filterResponse(
                                            searchResponse,
                                            this.settings.domains_filter
                                        );

                                    const decodedResponses =
                                        this.braveService.decodeResponse(
                                            this.braveWebSearchResponse
                                        );

                                    this.baseResponses = this.baseResponses.concat(
                                        decodedResponses
                                    );
                                    this.resultsAmount = this.baseResponses.length;

                                    const page = Math.floor(providerOffset / this.searchAmount);
                                    const moreAvailable = this.braveWebSearchResponse.query?.more_results_available &&
                                        page < this.braveService.MAX_PAGE_OFFSET;
                                    this.storeNextProviderOffset(moreAvailable ? (page + 1) * this.searchAmount : null, resultsToSkip);

                                    /* Estimate one more page while Brave reports more results. */
                                    this.estimatedMatches = moreAvailable
                                        ? this.resultsAmount + this.searchAmount
                                        : this.resultsAmount;

                                    this.ensureResultsRetrievedFormsReady();
                                    this.resultsRetrievedForms[this.documentIndex][
                                        this.dimensionIndex
                                        ]["baseResponses"] = this.baseResponses;
                                    this.resultsRetrievedForms[this.documentIndex][
                                        this.dimensionIndex
                                        ]["resultsAmount"] = this.resultsAmount;
                                    this.resultsRetrievedForms[this.documentIndex][
                                        this.dimensionIndex
                                        ]["estimatedMatches"] = this.estimatedMatches;

                                    this.resultEmitter.emit({
                                        queryIndex,
                                        nextProviderPage: this.nextProviderPage,
                                        decodedResponses: this.baseResponses,
                                        estimatedMatches: this.estimatedMatches,
                                        resultsRetrieved: decodedResponses.length,
                                        resultsToSkip: resultsToSkip,
                                        resultsAmount: this.resultsAmount,
                                        pageIndex: this.currentPageIndex(),
                                        pageSize: this.currentPageSize()
                                    });

                                    return true;
                                })
                            );
                    });
                    break;

                case "GoogleWebSearch":
                    this.searchAmount = this.googleService.SEARCH_AMOUNT;
                    this.dataSource = makeLoader((query, resultsToSkip, queryIndex) => {
                        const providerOffset = this.nextProviderOffset ?? resultsToSkip;
                        return this.googleService
                            .performWebSearch(
                                this.googleApiKey,
                                this.googleCx,
                                encodeURIComponent(query),
                                providerOffset,
                                this.searchAmount
                            )
                            .pipe(
                                map((searchResponse) => {
                                    this.googleWebSearchResponse =
                                        this.googleService.filterResponse(
                                            searchResponse,
                                            this.settings.domains_filter
                                        );

                                    const decodedResponses =
                                        this.googleService.decodeResponse(
                                            this.googleWebSearchResponse
                                        );

                                    this.baseResponses = this.baseResponses.concat(
                                        decodedResponses
                                    );
                                    this.resultsAmount = this.baseResponses.length;

                                    const nextOffset = (searchResponse.queries?.nextPage?.[0]?.startIndex ?? 0) - 1;
                                    const moreAvailable = Number.isSafeInteger(nextOffset) && nextOffset > providerOffset &&
                                        nextOffset < this.googleService.RESULTS_LIMIT - 1;
                                    this.storeNextProviderOffset(moreAvailable ? nextOffset : null, resultsToSkip);

                                    /* Estimated matches from Google totalResults if available */
                                    const totalResultsStr =
                                        this.googleWebSearchResponse
                                            .searchInformation
                                            ?.totalResults ?? "0";
                                    const totalResults =
                                        parseInt(totalResultsStr, 10) || 0;
                                    this.estimatedMatches =
                                        totalResults > 0
                                            ? totalResults
                                            : this.resultsAmount;

                                    this.ensureResultsRetrievedFormsReady();
                                    this.resultsRetrievedForms[this.documentIndex][
                                        this.dimensionIndex
                                        ]["baseResponses"] = this.baseResponses;
                                    this.resultsRetrievedForms[this.documentIndex][
                                        this.dimensionIndex
                                        ]["resultsAmount"] = this.resultsAmount;
                                    this.resultsRetrievedForms[this.documentIndex][
                                        this.dimensionIndex
                                        ]["estimatedMatches"] = this.estimatedMatches;

                                    this.resultEmitter.emit({
                                        queryIndex,
                                        nextProviderPage: this.nextProviderPage,
                                        decodedResponses: this.baseResponses,
                                        estimatedMatches: this.estimatedMatches,
                                        resultsRetrieved: decodedResponses.length,
                                        resultsToSkip: resultsToSkip,
                                        resultsAmount: this.resultsAmount,
                                        pageIndex: this.currentPageIndex(),
                                        pageSize: this.currentPageSize()
                                    });

                                    return true;
                                })
                            );
                    });
                    break;

                case "PubmedSearch":
                    this.searchAmount = this.pubmedService.SEARCH_AMOUNT;
                    this.dataSource = makeLoader((query, resultsToSkip, queryIndex) => {
                        return this.pubmedService
                            .performWebSearch(
                                this.pubmedApiKey,
                                encodeURIComponent(query),
                                resultsToSkip
                            )
                            .pipe(
                                map((searchResponse) => {
                                    this.pubmedSearchResponse =
                                        searchResponse["firstRequestData"];

                                    // PubMed eSearch returns `count` as a string — convert to number
                                    const countStr =
                                        this.pubmedSearchResponse.esearchresult
                                            .count ?? "0";
                                    this.estimatedMatches =
                                        parseInt(countStr, 10) || 0;

                                    const decodedResponses =
                                        this.pubmedService.decodeResponse(
                                            searchResponse["additionalResponses"]
                                        );
                                    this.baseResponses = this.baseResponses.concat(
                                        decodedResponses
                                    );
                                    this.resultsAmount = this.baseResponses.length;

                                    this.ensureResultsRetrievedFormsReady();
                                    this.resultsRetrievedForms[this.documentIndex][
                                        this.dimensionIndex
                                        ]["baseResponses"] = this.baseResponses;
                                    this.resultsRetrievedForms[this.documentIndex][
                                        this.dimensionIndex
                                        ]["resultsAmount"] = this.resultsAmount;
                                    this.resultsRetrievedForms[this.documentIndex][
                                        this.dimensionIndex
                                        ]["estimatedMatches"] = this.estimatedMatches;

                                    this.resultEmitter.emit({
                                        queryIndex,
                                        decodedResponses: this.baseResponses,
                                        estimatedMatches: this.estimatedMatches,
                                        resultsRetrieved: decodedResponses.length,
                                        resultsToSkip: resultsToSkip,
                                        resultsAmount: this.resultsAmount,
                                        pageIndex: this.currentPageIndex(),
                                        pageSize: this.currentPageSize()
                                    });
                                    return true;
                                })
                            );
                    });
                    break;

                case "FakerWebSearch":
                    this.searchAmount = this.fakerService.SEARCH_AMOUNT;
                    this.dataSource = makeLoader((query, resultsToSkip, queryIndex) => {
                        return this.fakerService
                            .performWebSearch(encodeURIComponent(query))
                            .pipe(
                                map((searchResponses) => {
                                    const decodedResponses =
                                        this.fakerService.decodeResponse(
                                            searchResponses
                                        );
                                    this.estimatedMatches =
                                        decodedResponses.length;
                                    this.baseResponses = this.baseResponses.concat(
                                        decodedResponses
                                    );
                                    this.resultsAmount = this.baseResponses.length;

                                    this.ensureResultsRetrievedFormsReady();
                                    this.resultsRetrievedForms[this.documentIndex][
                                        this.dimensionIndex
                                        ]["baseResponses"] = this.baseResponses;
                                    this.resultsRetrievedForms[this.documentIndex][
                                        this.dimensionIndex
                                        ]["resultsAmount"] = this.resultsAmount;
                                    this.resultsRetrievedForms[this.documentIndex][
                                        this.dimensionIndex
                                        ]["estimatedMatches"] = this.estimatedMatches;

                                    this.resultEmitter.emit({
                                        queryIndex,
                                        decodedResponses: this.baseResponses,
                                        estimatedMatches: this.estimatedMatches,
                                        resultsRetrieved: decodedResponses.length,
                                        resultsToSkip: resultsToSkip,
                                        resultsAmount: this.resultsAmount,
                                        pageIndex: this.currentPageIndex(),
                                        pageSize: this.currentPageSize()
                                    });
                                    return true;
                                })
                            );
                    });
                    break;
            }
        } else {
            this.queryValue =
                this.preRetrievedResults?.at(0)?.queryText ?? "";
            this.lastQueryValue = this.queryValue;
            this.queryEmitter.emit({
                text: this.lastQueryValue,
                encoded: encodeURIComponent(this.lastQueryValue)
            });
            this.searchAmount = this.preRetrievedResults.length;
            this.dataSource = new CustomDataSource(() => of(this.visibleResponses()));
        }

        /* Restore or init form controls, always guarded */
        let urlValue = "";
        let pageSize = 10;
        let pageIndex = 0;

        if (this.previousDataRecord) {
            const previousQuery = this.getLastQueryRecordForDocDim();
            if (previousQuery) {
                this.lastQueryValue = previousQuery.text;
                this.queryValue = previousQuery.text;
            }

            const groups = (this.previousDataRecord.loadSearchEngineRetrievedResponses()?.data ?? []).filter(
                group => group.document === this.documentIndex &&
                    group.dimension === this.dimensionIndex &&
                    (group.response == null || Array.isArray(group.response))
            );
            if (groups.length > 0) {
                const matchingGroups = groups.filter(group => !previousQuery || group.query === previousQuery.index);
                const retrievedForThis = matchingGroups.length ? matchingGroups : groups;
                retrievedForThis.sort(
                    (a, b) => (a.timestamp ?? 0) - (b.timestamp ?? 0)
                );
                const last =
                    retrievedForThis[retrievedForThis.length - 1];
                const storedQueries = this.previousDataRecord.loadSearchEngineQueries()?.data ?? [];
                const restoredQuery = Object.values(storedQueries).find(query =>
                    query.index === last.query && query.document === this.documentIndex && query.dimension === this.dimensionIndex
                );
                this.restoredQueryIndex = restoredQuery?.index ?? -1;
                this.lastQueryValue = restoredQuery?.text ?? "";
                /* Older failed requests saved an empty page with the previous result count. */
                const recoverCachedResults = Number(last.results_amount) > 0 && !last.response?.length &&
                    (last.request_failed || Number(last.results_to_skip) > 0);
                const storedResults = recoverCachedResults
                    ? retrievedForThis.filter(group => group.query === last.query && group.response?.length).at(-1) ?? last
                    : last;
                const savedProviderPage = last.next_provider_page ?? storedResults.next_provider_page;
                if (savedProviderPage) {
                    this.nextProviderOffset = savedProviderPage.source === this.settings.source ? savedProviderPage.offset : null;
                } else if (this.settings.domains_filter?.length &&
                    (this.settings.source === "BraveWebSearch" || this.settings.source === "GoogleWebSearch")) {
                    this.nextProviderOffset = null;
                }
                const savedAsPages = this.savedPageOffset(storedResults) > 0;
                let savedResponses = storedResults.response ?? [];
                if (savedAsPages) {
                    savedResponses = restoredQuery
                        ? this.restoreSavedPages(retrievedForThis.filter(group => group.query === restoredQuery.index))
                        : [];
                }
                const baseResponses: BaseResponse[] = [];
                for (const pr of savedResponses) {
                    const br = new BaseResponse(
                        pr.url,
                        pr.name,
                        pr.snippet,
                        pr.visited
                    );
                    Object.entries(pr.parameters ?? {}).forEach(
                        ([name, value]) =>
                            br.setParameter(name, value)
                    );
                    this.restoredResponses.set(br, {response: pr, queryIndex: this.restoredQueryIndex});
                    baseResponses.push(br);
                }
                this.baseResponses = baseResponses;
                this.estimatedMatches =
                    parseInt(String(storedResults.estimated_matches), 10) || 0;
                this.resultsAmount =
                    parseInt(String(last.results_amount), 10) ||
                    this.baseResponses.length;
                pageSize = parseInt(String(last.page_size), 10) || pageSize;
                pageIndex = parseInt(String(last.page_index), 10) || pageIndex;
                if (savedAsPages || recoverCachedResults) {
                    this.resultsAmount = baseResponses.length;
                    this.estimatedMatches = Math.max(this.estimatedMatches, this.resultsAmount);
                }
                if (savedAsPages || recoverCachedResults || this.nextProviderOffset === null) {
                    const lastAvailablePage = Math.max(0, Math.ceil(this.resultsAmount / pageSize) - 1);
                    pageIndex = Math.min(pageIndex, lastAvailablePage);
                }
            }

            const prevSelected =
                this.previousDataRecord
                    .loadSearchEngineSelectedResponses()?.data ?? [];
            if (prevSelected.length > 0) {
                prevSelected.sort(
                    (a, b) => (a.timestamp ?? 0) - (b.timestamp ?? 0)
                );
                const queryIndex = this.restoredQueryIndex ?? previousQuery?.index;
                const candidates = prevSelected.filter(
                    s =>
                        s.document === this.documentIndex &&
                        s.dimension === this.dimensionIndex &&
                        (queryIndex === undefined || s.query === queryIndex)
                );
                if (candidates.length > 0) {
                    urlValue =
                        candidates[candidates.length - 1].response.url;
                }
            }
        }

        if (this.preRetrievedResults.length > 0) {
            /* The configuration supplies the list. Saved rows supply the visit flags. */
            const savedResponses = this.baseResponses;
            this.baseResponses = this.preRetrievedResults.map((prepared, index) => {
                const saved = savedResponses[index];
                const matches = saved?.url === prepared.pageUrl &&
                    saved?.name === prepared.pageName &&
                    (saved?.getParameter("resultUUID") ?? null) === (prepared.resultUUID ?? null);
                const visited = matches ? (saved?.visited ?? false) : false;
                const result = new BaseResponse(prepared.pageUrl, prepared.pageName, prepared.pageSnippet, visited);
                result.setParameter("resultUUID", prepared.resultUUID);
                return result;
            });
            this.resultsAmount = this.baseResponses.length;
            this.estimatedMatches = this.resultsAmount;
            this.restoredQueryIndex = undefined;
            this.queryValue = this.preRetrievedResults[0].queryText ?? "";
            this.lastQueryValue = this.queryValue;
            pageIndex = Math.min(pageIndex, Math.floor((this.resultsAmount - 1) / pageSize));
        }

        this.query = new UntypedFormControl(this.queryValue, [
            Validators.required
        ]);
        this.urls = new UntypedFormControl(urlValue, [Validators.required]);
        this.searchForm = this.formBuilder.group({
            query: this.query,
            urls: this.urls
        });

        this.ensureResultsRetrievedFormsReady();
        this.resultsRetrievedForms[this.documentIndex][
            this.dimensionIndex
            ]["form"] = this.searchForm;
        this.resultsRetrievedForms[this.documentIndex][
            this.dimensionIndex
            ]["pageSize"] = pageSize;
        this.resultsRetrievedForms[this.documentIndex][
            this.dimensionIndex
            ]["pageIndex"] = pageIndex;
        this.resultsRetrievedForms[this.documentIndex][
            this.dimensionIndex
            ]["lastQueryValue"] = this.queryValue ?? "";
        this.resultsRetrievedForms[this.documentIndex][
            this.dimensionIndex
            ]["baseResponses"] = this.baseResponses;
        this.resultsRetrievedForms[this.documentIndex][
            this.dimensionIndex
            ]["resultsAmount"] = this.resultsAmount;
        this.resultsRetrievedForms[this.documentIndex][
            this.dimensionIndex
            ]["estimatedMatches"] = this.estimatedMatches;

        if (this.task.settings.modality == "conversational") {
            this.resetEvent?.pipe(takeUntilDestroyed(this.destroyRef))
                .subscribe(() => this.resetSearchEngineState());
            this.disableSearchEngine(true);
            this.disableEvent?.pipe(takeUntilDestroyed(this.destroyRef))
                .subscribe(disable => this.disableSearchEngine(disable));
        }

        /* Useful properties that can be sent to search APIs for improving the search experience */
        const ip = this.worker.getIP()?.ip;
        if (ip) {
            this.braveService.ipAddress = ip;
        }
        if (this.worker.latitude) {
            this.braveService.latitude = this.worker.latitude;
        }
        if (this.worker.longitude) {
            this.braveService.longitude = this.worker.longitude;
        }
    }

    ngAfterViewInit() {
        this.ensureResultsRetrievedFormsReady();
        this.paginator.page
            .pipe(
                tap(pageEvent => {
                    this.ensureResultsRetrievedFormsReady();
                    const retrieved = this.resultsRetrievedForms[this.documentIndex][this.dimensionIndex];
                    if (this.searchInProgress) {
                        this.paginator.pageSize = retrieved["pageSize"];
                        this.paginator.pageIndex = retrieved["pageIndex"];
                        return;
                    }

                    retrieved["pageSize"] = pageEvent.pageSize;
                    retrieved["pageIndex"] = pageEvent.pageIndex;
                    const pageStart = pageEvent.pageSize * pageEvent.pageIndex;
                    if (pageStart < this.resultsAmount || (this.lastQueryValue && pageStart < this.paginationLength)) {
                        this.dataSource.loadData(
                            this.lastQueryValue,
                            this.resultsAmount,
                            false
                        );
                    }
                    if (this.task.settings.modality === "conversational") return;

                    const retrievedResponseData = {
                        queryIndex: this.restoredQueryIndex,
                        nextProviderPage: this.nextProviderPage,
                        decodedResponses: this.baseResponses,
                        estimatedMatches: this.estimatedMatches,
                        resultsRetrieved: 0,
                        resultsToSkip: 0,
                        resultsAmount: this.resultsAmount,
                        pageIndex: this.currentPageIndex(),
                        pageSize: this.currentPageSize()
                    };
                    this.task.storeSearchEngineRetrievedResponse(
                        retrievedResponseData,
                        this.task.documents[this.documentIndex],
                        this.dimension
                    );
                }),
                takeUntilDestroyed(this.destroyRef)
            )
            .subscribe();

        if (
            this.resultsRetrievedForms[this.documentIndex] &&
            this.resultsRetrievedForms[this.documentIndex][this.dimensionIndex] &&
            this.resultsRetrievedForms[this.documentIndex][this.dimensionIndex][
                "resultsAmount"
                ] > 0
        ) {
            this.paginator.pageSize =
                this.resultsRetrievedForms[this.documentIndex][
                    this.dimensionIndex
                    ]["pageSize"];
            this.paginator.pageIndex =
                this.resultsRetrievedForms[this.documentIndex][
                    this.dimensionIndex
                    ]["pageIndex"];
            this.dataSource.loadData(
                this.lastQueryValue,
                this.resultsAmount,
                false
            );
        }

        if (this.preRetrievedResults.length > 0) {
            this.resultEmitter.emit({
                decodedResponses: this.baseResponses,
                estimatedMatches: this.estimatedMatches,
                resultsRetrieved: this.resultsAmount,
                resultsToSkip: 0,
                resultsAmount: this.resultsAmount,
                pageIndex: this.currentPageIndex(),
                pageSize: this.currentPageSize()
            });
            this.query.disable();
        }
    }

    public saveQueryText(query: string) {
        this.queryValue = query;
    }

    /*
     * This function uses the text received as a parameter to perform a request using the chosen service.
     */
    public performWebSearch() {
        if (this.searchInProgress || this.preRetrievedResults.length > 0) return;

        if (this.queryValue && this.queryValue.length > 0) {
            this.lastQueryValue = this.queryValue;
            this.nextProviderOffset = undefined;
            if (this.paginator) {
                this.paginator.pageIndex = 0;
            }
            this.resultsAmount = 0;
            this.ensureResultsRetrievedFormsReady();
            this.resultsRetrievedForms[this.documentIndex][
                this.dimensionIndex
                ]["lastQueryValue"] = this.lastQueryValue;
            this.resultsRetrievedForms[this.documentIndex][
                this.dimensionIndex
                ]["pageIndex"] = 0;
            this.resultsRetrievedForms[this.documentIndex][
                this.dimensionIndex
                ]["resultsAmount"] = 0;
            this.dataSource.loadData(this.lastQueryValue, 0, true);
        }
    }

    public storeCookie(identifier: string, value: string, expireDate: Date) {
        this.cookieService.set(identifier, value, expireDate, "/");
    }

    /* EMITTER: The response item clicked by user is emitted to provide it to an eventual parent component */
    public selectBaseResponse(response: BaseResponse) {
        this.selectedRowEmitter.emit({response, queryIndex: this.restoredResponses.get(response)?.queryIndex});
    }

    public markAsVisited(response: BaseResponse) {
        response.visited = true;
        this.visitedRowEmitter.emit(this.restoredResponses.get(response)?.response ?? response);
    }

    public checkCookie(identifier: string) {
        return this.cookieService.check(identifier);
    }

    public loadCookie(identifier: string) {
        return this.cookieService?.get(identifier);
    }

    /* UTF-8 URL decode for special characters in URL */
    public decodeURI(uri: string): string {
        return decodeURIComponent(uri);
    }

    /* Timeout setting */
    public delay(ms: number) {
        return new Promise(resolve => setTimeout(resolve, ms));
    }

    private resetSearchEngineState() {
        this.searchForm.reset({query: this.preRetrievedResults[0]?.queryText ?? null});
        this.searchFailed = false;
        this.estimatedMatches = this.preRetrievedResults.length;
        this.nextProviderOffset = undefined;
        this.ensureResultsRetrievedFormsReady();
        this.resultsRetrievedForms[this.documentIndex][
            this.dimensionIndex
            ]["estimatedMatches"] = this.estimatedMatches;
    }

    private disableSearchEngine(disable: boolean) {
        disable ? this.searchForm.disable() : this.searchForm.enable();
        if (this.preRetrievedResults.length > 0) this.query.disable();
    }

    protected generatePreRetrievedResultSummaryUrl(resultUUID: string) {
        if (this.configService.environment.production) {
            return `https://${this.configService.environment.cloudfrontEndpoint}/${this.configService.environment.taskName}/${this.configService.environment.batchName}/?result-summary=${resultUUID}`;
        } else {
            return `${window.location.origin}/?result-summary=${resultUUID}`;
        }
    }

    protected readonly DisplayModality = DisplayModality;
}
