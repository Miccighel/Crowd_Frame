import {Note} from "./annotators/notes";

export class DataRecord {

    identifier: string
    sequence: string
    index: number
    position?: number
    sequenceNumber: number
    tryCurrent: number
    access: number
    action: string
    time: Date
    element: string
    data: Object
    unitId: string

    constructor(rawRecord: JSON) {
        this.identifier = rawRecord['identifier']
        this.sequence = rawRecord['sequence']
        this.index = parseInt(rawRecord['index'])
        this.sequenceNumber = parseInt(rawRecord['sequence_number'])
        this.tryCurrent = parseInt(rawRecord['try'])
        this.access = parseInt(rawRecord['access'])
        this.action = rawRecord['action']
        this.time = new Date(rawRecord['time']);
        this.element = rawRecord['element']
        this.data = rawRecord['data']
        this.position = this.data?.['info']?.['position']
        this.unitId = rawRecord['unit_id']
        if (this.unitId == null) {
            let sequenceParts = this.sequence.split("-")
            for (let sequencePart of sequenceParts) {
                if (sequencePart.includes('unit'))
                    this.unitId = sequencePart
            }
        }
    }

    public loadSearchEngineQueries() {
        return this.data['queries']
    }

    public loadSearchEngineRetrievedResponses() {
        return this.data['responses_retrieved']
    }

    public loadSearchEngineSelectedResponses() {
        return this.data['responses_selected']
    }

    public loadDimensionsSelected() {
        return this.data['dimensions_selected']
    }

    public loadTimestampsStart() {
        return this.data['timestamps_start']
    }

    public loadTimestampsEnd() {
        return this.data['timestamps_end']
    }

    public loadTimestampsElapsed() {
        return this.data['timestamps_elapsed']
    }

    public loadAnswers() {
        return this.data['answers']
    }

    public loadAccesses() {
        return this.data['accesses']
    }

    public loadNotes(): Note[] {
        return this.data['notes']
    }

    private countdownValue(key: string) {
        const value = this.data[key];
        return Array.isArray(value) ? value[this.index] : value;
    }

    public loadCountdownTimeStart() : number {
        return this.countdownValue('countdown_time_start') ?? this.countdownValue('countdowns_times_start');
    }

    public loadCountdownTimeLeft() : number {
        return this.countdownValue('countdown_time_value') ??
            this.countdownValue('countdowns_times_left') ?? this.countdownValue('countdown');
    }

    public loadCountdownExpired() : boolean {
        return this.countdownValue('countdowns_expired');
    }

    public loadCountdownStarted() : boolean {
        return this.countdownValue('countdowns_started');
    }

    public loadCountdownStartedTimestamp(): number | null {
        return this.countdownValue('countdown_time_started') ?? this.countdownValue('countdown_started_timestamp') ?? null;
    }

    public loadCountdownExpiredTimestamp(): number{
        return this.countdownValue('countdown_time_expired') ?? this.countdownValue('countdown_expired_timestamp');
    }

    public loadOvertime(): number {
        return this.countdownValue('overtime');
    }
}
