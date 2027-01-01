import type {BaseResponse} from "../search-engine/base-response";
import type {SearchResultsEvent} from "../search-engine/search-engine-events";
import type {Note} from "./annotators/notes";

type CountdownValue<T> = T | (T | null)[] | null;

export interface SavedSeries<Entry = unknown> {
    data: Entry[];
    amount: number;
    groups?: number;
}

interface SavedSearchEntry {
    document: number;
    dimension: number;
    timestamp?: number;
    index?: number;
}

export interface SavedSearchQuery extends SavedSearchEntry {
    index: number;
    text: string;
    textEncoded?: string;
}

export type SavedSearchResponse = Pick<BaseResponse, 'url' | 'name' | 'snippet' | 'visited'> &
    Partial<Pick<BaseResponse, 'parameters'>>;

export interface SavedRetrievedResponses extends SavedSearchEntry {
    query: number;
    estimated_matches?: string | number;
    results_retrieved?: string | number;
    results_to_skip?: string | number;
    next_provider_page?: SearchResultsEvent["nextProviderPage"];
    request_failed?: boolean;
    results_amount?: string | number;
    page_size?: string | number;
    page_index?: string | number;
    response?: SavedSearchResponse[];
}

export interface SavedSelectedResponse extends SavedSearchEntry {
    query: number;
    response: Pick<BaseResponse, 'url'>;
}

export interface SavedDimensionSelection {
    document: number;
    dimension: number;
    index: number;
    timestamp: number;
    try?: number;
    value?: string | Record<string, boolean> | null;
    justification?: string;
    url?: string | null;
    post_assessment?: number;
}

interface DataRecordPayload {
    task?: {settings?: {messages?: string[]}};
    info?: {position?: number};
    queries?: SavedSeries<SavedSearchQuery>;
    responses_retrieved?: SavedSeries<SavedRetrievedResponses>;
    responses_selected?: SavedSeries<SavedSelectedResponse>;
    dimensions_selected?: SavedSeries<SavedDimensionSelection>;
    timestamps_start?: (number | null)[];
    timestamps_end?: (number | null)[];
    timestamps_elapsed?: number;
    answers?: Record<string, unknown>;
    additional_answers?: Record<string, unknown>;
    videos_completed?: string[];
    accesses?: number;
    notes?: Note[];
    countdown?: CountdownValue<number>;
    countdown_time_start?: CountdownValue<number>;
    countdown_time_value?: CountdownValue<number>;
    countdown_time_started?: CountdownValue<number>;
    countdown_time_expired?: CountdownValue<number>;
    countdowns_times_start?: CountdownValue<number>;
    countdowns_times_left?: CountdownValue<number>;
    countdowns_started?: CountdownValue<boolean>;
    countdowns_expired?: CountdownValue<boolean>;
    countdown_started_timestamp?: CountdownValue<number>;
    countdown_expired_timestamp?: CountdownValue<number>;
    overtime?: CountdownValue<number>;
}

export interface SavedDataRecord<Payload = DataRecordPayload> {
    identifier: string;
    sequence: string;
    sequence_number: string | number;
    try: string | number;
    index?: string | number;
    access?: string | number;
    action?: string;
    time: string | number;
    element: string;
    unit_id?: string | null;
    data: Payload;
}

function isStoredAddress(value: string): boolean {
    if (['', 'unknown', 'undefined', 'null'].includes(value)) return true;
    const ipv6 = value.includes(':') && /^[\da-f:.]+$/i.test(value);
    if (!ipv6 && !/^(\d{1,3}\.){3}\d{1,3}$/.test(value)) return false;
    try {
        const address = new URL(`http://${ipv6 ? `[${value}]` : value}/`);
        return ipv6 || address.hostname === value;
    } catch {
        return false;
    }
}

export class DataRecord {

    identifier: string;
    sequence: string;
    index: number;
    position?: number;
    sequenceNumber: number;
    tryCurrent: number;
    access: number;
    action?: string;
    time: Date;
    element: string;
    data: DataRecordPayload;
    unitId?: string | null;

    constructor(rawRecord: SavedDataRecord) {
        this.identifier = rawRecord.identifier;
        this.sequence = rawRecord.sequence;
        this.index = parseInt(String(rawRecord.index));
        this.sequenceNumber = parseInt(String(rawRecord.sequence_number));
        this.tryCurrent = parseInt(String(rawRecord.try));
        this.access = parseInt(String(rawRecord.access));
        this.action = rawRecord.action;
        this.time = new Date(rawRecord.time);
        this.element = rawRecord.element;
        this.data = rawRecord.data;
        this.position = this.data?.info?.position;
        this.unitId = rawRecord.unit_id ?? this.unitFromSequence() ?? rawRecord.unit_id;
    }

    private unitFromSequence(): string | undefined {
        const prefix = this.identifier + '-';
        if (this.sequence.startsWith(prefix)) {
            const scope = this.sequence.slice(prefix.length).match(/^(.+)-\d+-\d+$/)?.[1];
            if (scope) {
                /* Stored sequences can include an address before the unit. */
                const separator = scope.indexOf('-');
                if (separator >= 0 && isStoredAddress(scope.slice(0, separator))) {
                    return scope.slice(separator + 1);
                }
                return scope;
            }
        }
        /* Keep the fallback for records that predate the current sequence format. */
        return this.sequence.split('-').reverse().find(part => part.includes('unit'));
    }

    public loadSearchEngineQueries(): SavedSeries<SavedSearchQuery> | undefined {
        return this.data.queries;
    }

    public loadSearchEngineRetrievedResponses(): SavedSeries<SavedRetrievedResponses> | undefined {
        return this.data.responses_retrieved;
    }

    public loadSearchEngineSelectedResponses(): SavedSeries<SavedSelectedResponse> | undefined {
        return this.data.responses_selected;
    }

    public loadDimensionsSelected(): SavedSeries<SavedDimensionSelection> | undefined {
        return this.data.dimensions_selected;
    }

    public loadTimestampsStart(): (number | null)[] {
        return this.data.timestamps_start ?? [];
    }

    public loadTimestampsEnd(): (number | null)[] {
        return this.data.timestamps_end ?? [];
    }

    public loadTimestampsElapsed(): number | undefined {
        return this.data.timestamps_elapsed;
    }

    public loadAnswers(includeAdditional = false): Record<string, unknown> {
        const answers = this.data.answers ?? {};
        return includeAdditional ? {...answers, ...this.data.additional_answers} : answers;
    }

    public loadAccesses(): number | undefined {
        return this.data.accesses;
    }

    public loadNotes(): Note[] {
        return this.data.notes ?? [];
    }

    private countdownValue<T>(value: CountdownValue<T> | undefined): T | null | undefined {
        return Array.isArray(value) ? value[this.index] : value;
    }

    public loadCountdownTimeStart(): number | null | undefined {
        return this.countdownValue(this.data.countdown_time_start) ?? this.countdownValue(this.data.countdowns_times_start);
    }

    public loadCountdownTimeLeft(): number | null | undefined {
        return this.countdownValue(this.data.countdown_time_value) ??
            this.countdownValue(this.data.countdowns_times_left) ?? this.countdownValue(this.data.countdown);
    }

    public loadCountdownExpired(): boolean | null | undefined {
        return this.countdownValue(this.data.countdowns_expired);
    }

    public loadCountdownStarted(): boolean | null | undefined {
        return this.countdownValue(this.data.countdowns_started);
    }

    public loadCountdownStartedTimestamp(): number | null {
        return this.countdownValue(this.data.countdown_time_started) ?? this.countdownValue(this.data.countdown_started_timestamp) ?? null;
    }

    public loadCountdownExpiredTimestamp(): number | null | undefined {
        return this.countdownValue(this.data.countdown_time_expired) ?? this.countdownValue(this.data.countdown_expired_timestamp);
    }

    public loadOvertime(): number | null | undefined {
        return this.countdownValue(this.data.overtime);
    }
}
