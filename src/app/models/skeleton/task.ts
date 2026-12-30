import type {UntypedFormGroup} from '@angular/forms';
/* Settings */
import {TaskSettings} from "./task-settings";
/* Models */
import type {Hit, HitDocument} from "./hit";
import {DataRecord, type SavedDataRecord} from "./data-record";
import type {SavedDimensionSelection, SavedRetrievedResponses, SavedSearchQuery, SavedSelectedResponse, SavedSeries} from "./data-record";
import {BaseInstruction} from "./instructions/base-instruction";
import {EvaluationInstruction} from "./instructions/evaluation-instruction";
import {Document} from "../../../../data/build/skeleton/document";
import {Questionnaire, type QuestionnaireConfig} from "./questionnaires/questionnaire";
import {Dimension, type DimensionConfig, ScaleInterval, ScaleMagnitude} from "./dimension";
/* Annotator */
import {Note} from "./annotators/notes";
import {NoteStandard} from "./annotators/notes-standard";
import {NoteLaws} from "./annotators/notes-laws";
/* Search Engine */
import {PreRetrievedResultsSettings, SearchEngineSettings} from "../search-engine/search-engine-settings";
import {PreRetrievedResult} from "../search-engine/pre-retrieved-result";
import type {BaseResponse} from "../search-engine/base-response";
import type {SearchQueryEvent, SearchResultsEvent, SearchVisitedResponse} from "../search-engine/search-engine-events";

export class Task {

    /* Task settings and parameters */
    public settings: TaskSettings;
    public platformName: string;
    public taskName: string;
    public batchName: string;
    public workerId: string;
    public unitId: string;
    public hit: Hit;
    public tokenInput: string;
    public tokenOutput: string;
    public tryCurrent: number;
    public instructionsGeneralAmount: number;
    public instructionsEvaluationGeneralAmount: number;
    public questionnaireAmount: number;
    public questionnaireAmountStart: number;
    public questionnaireAmountEnd: number;
    public documentsAmount: number;
    public dimensionsAmount: number;
    public sequenceNumber: number;
    public searchEngineSettings: SearchEngineSettings;

    /* Array of data records uploaded during a previous session */
    dataRecords: Array<DataRecord>
    private orderRecordsBySequence = false;
    /* Most recent data record for each document */
    mostRecentDataRecordsForDocuments: Array<DataRecord>
    /* Most recent data record for each questionnaire */
    mostRecentDataRecordsForQuestionnaires: Array<DataRecord>

    /* Array of documents */
    documents: Array<Document>;
    requiredVideos: string[][];
    completedVideos: Set<string>[];
    documentsPairwiseSelection: Array<Array<boolean>>;

    /* Array of task instructions. Each object represents a paragraph with an optional caption made of steps */
    instructionsGeneral: Array<BaseInstruction>;

    /* Array of evaluation instructions. Each object represents a paragraph with an optional caption made of steps */
    instructionsEvaluation: EvaluationInstruction;

    /* Reference to the current questionnaires */
    questionnaires: Array<Questionnaire>;
    questionnaireIndexesStart: number[] = [];
    questionnaireIndexesEnd: number[] = [];

    /* Reference to the current dimension */
    currentDimension: number;
    /* Array of dimensions to be assessed */
    dimensions: Array<Dimension>;
    /* Selected values for each dimension. Used to reconstruct worker's behavior. */
    dimensionsSelectedValues: Array<object>;
    dimensionsPairwiseSelection = [];
    /* Array of intervall minimum and maximum values for each document */
    dimensionIntervalMinValues: Array<number>;
    dimensionIntervalMaxValues: Array<number>;

    /* Array to store search engine queries and responses, one for each document within a Hit */
    searchEngineQueries: Array<object>;
    /* Reference to the current query */
    currentQuery: number;
    /* Array to store the responses retrieved by the search engine */
    searchEngineRetrievedResponses: Array<object>;
    /* Array to store the responses selected by workers within search engine results */
    searchEngineSelectedResponses: Array<object>;
    searchEnginePreRetrievedResults: Array<Array<PreRetrievedResult>>;
    searchEnginePreRetrievedResultsSettings: PreRetrievedResultsSettings;

    /* Array of accesses counters, one for each element (questionnaire + documents) */
    elementsAccesses: Array<number>;

    /* Arrays to record timestamps, one for each document within a Hit */
    timestampsStart: Array<Array<number>>;
    timestampsEnd: Array<Array<number>>;
    timestampsElapsed: Array<number>;

    /* Optional countdown to use for each document */
    documentsCountdownTime: Array<number>;
    documentsStartCountdownTime: Array<number>;
    /* Array of checks to see if the countdowns are expired; one for each document */
    countdownsExpired: Array<boolean>;
    /* Array of checks to see if the countdowns were started, one per document; kind of redundant but makes things easier */
    countdownsStarted: Array<boolean>;
    /* Per-document timestamp (epoch seconds) when the user started the countdown dialog. */
    countdownStartedTimestamp: (number | null)[] = [];
    /* Per-document last seen human-readable countdown string (e.g. "01:23"). */
    countdownLastText: (string | null)[] = [];
    /* Array to record when the countdown expires using a timestamp */
    countdownExpiredTimestamp: Array<number>;
    /* Array to record the excess time a worker takes to evaluate a document */
    overtime: Array<number>;

    /* Arrays to store user annotations, one for each document within a Hit */
    notes: Array<Array<Note>>;
    notesDone: Array<boolean>;
    /* Array of checks to understand if the annotation button should be disabled, one for each document */
    annotationsDisabled: Array<boolean>;

    /* Array of gold documents within a Hit */
    goldDocuments: Array<Document>;
    /* Array of gold dimensions within a Hit */
    goldDimensions: Array<Dimension>;

    /* Array of messages, one for each document, which indicate if the goldCheck fail message has to be shown */
    showMessageFailGoldCheck: Array<String>;

    /* Flags for the post-assessment phases opened for each document. */
    followingAssessmentAllowed: boolean[][];

    constructor() {
        this.dataRecords = new Array<DataRecord>()
        this.tryCurrent = 1;
        this.sequenceNumber = 0;
    }

    public getElementIndex(stepIndex) {
        let elementType = "";
        let elementIndex = 0;
        let elementLabel = "";
        if (
            stepIndex >= this.questionnaireAmountStart &&
            stepIndex < this.questionnaireAmountStart + this.documentsAmount
        ) {
            elementType = "S";
            elementIndex = stepIndex - this.questionnaireAmountStart;
            let documentCurrent = this.documents[stepIndex - this.questionnaireAmountStart];
            if (documentCurrent && documentCurrent.params && 'task_type' in documentCurrent.params) {
                const currentTaskType = (documentCurrent.params['task_type'] as string).toLowerCase();
                let elementIndexPretty = this.getDocumentTypeNumberAccordingToTaskType(documentCurrent)
                if (this.settings.element_labels) {
                    let label = Object.keys(this.settings.element_labels).find((label) => label.toLowerCase() == currentTaskType)
                    let shortLabel = Object.keys(this.settings.element_labels).find((label) => label.toLowerCase() == (currentTaskType + '_short'))

                    elementLabel = currentTaskType == "main" ? "E" : currentTaskType[0].toUpperCase()

                    if (label)
                        elementLabel = `${this.settings.element_labels[label][0].toUpperCase()}`

                    if (shortLabel)
                        elementLabel = `${this.settings.element_labels[shortLabel].toUpperCase()}`
                }
                elementLabel = `${elementLabel}${elementIndexPretty}`;
            } else {
                elementLabel = `E${this.getDocumentTypeNumberAccordingToTaskType(documentCurrent)}`
            }
        } else if (stepIndex < this.questionnaireAmountStart) {
            elementType = "Q";
            elementIndex = this.questionnaireIndexesStart[stepIndex];
            elementLabel = `Q${elementIndex + 1}`;
        } else if (
            stepIndex >= this.questionnaireAmountStart + this.documentsAmount &&
            stepIndex < this.getElementsNumber() &&
            this.questionnaireAmountEnd > 0
        ) {
            elementType = "Q";
            const offset = stepIndex - this.questionnaireAmountStart - this.documentsAmount;
            elementIndex = this.questionnaireIndexesEnd[offset];
            elementLabel = `Q${elementIndex + 1}`;
        } else if (
            stepIndex >= this.questionnaireAmountStart + this.documentsAmount &&
            this.questionnaireAmountEnd == 0
        ) {
            elementType = "Outcome";
            elementIndex = null;
            elementLabel = null;
        } else if (
            stepIndex >= this.questionnaireAmountStart + this.documentsAmount &&
            stepIndex >= this.getElementsNumber() &&
            this.questionnaireAmountEnd > 0
        ) {
            elementType = "Outcome";
            elementIndex = null;
            elementLabel = null;
        }
        return {
            elementType: elementType,
            elementIndex: elementIndex,
            overallIndex: stepIndex,
            elementLabel: elementLabel
        };
    }

    public getQuestionnaireStepIndex(questionnaireIndex: number): number {
        const start = this.questionnaireIndexesStart.indexOf(questionnaireIndex);
        if (start >= 0) return start;
        return this.questionnaireAmountStart + this.documentsAmount +
            this.questionnaireIndexesEnd.indexOf(questionnaireIndex);
    }

    public getElementsNumber() {
        return (this.questionnaireAmountStart + this.documentsAmount + this.questionnaireAmountEnd);
    }

    /* This function retrieves data records previously generated by the current worker. It is called just before 'performTaskSetup.' Each data record is parsed using the corresponding class.
     * The 'sequenceNumber' and 'tryCurrent' must be carefully restored to avoid inconsistencies. It's important to note that the sequence number must be incremented after data upload,
     * whether it's a 'Back' or 'Next' action. On the other hand, 'tryCurrent' should be the highest value found in the data records, i.e., the most recent one */
    public storeDataRecords(previousRecords: SavedDataRecord[], orderBySequence = false) {
        this.orderRecordsBySequence = orderBySequence;
        for (let record of previousRecords) {
            let recordCurrent = new DataRecord(record)
            this.dataRecords.push(recordCurrent)
            this.sequenceNumber = Math.max(this.sequenceNumber, recordCurrent.sequenceNumber) + 1
            this.tryCurrent = Math.max(this.tryCurrent, recordCurrent.tryCurrent)
        }
    }

    /* This function retrieves the latest data record for the specified element type at the provided index. The 'elementType' can be either 'document' or 'questionnaire'. */
    public retrieveMostRecentDataRecord(elementType: string, index: number) {
        let dataRecords = []
        for (let dataRecord of this.dataRecords) {
            if (dataRecord.element == elementType && dataRecord.index == index && dataRecord.unitId == this.unitId)
                dataRecords.push(dataRecord)
        }
        dataRecords.sort(this.orderRecordsBySequence
            ? (a, b) => a.sequenceNumber - b.sequenceNumber
            : (a, b) => a.time > b.time ? 1 : -1);
        if (dataRecords.length > 0)
            return dataRecords.slice(-1)[0]
        else
            return null

    }

    /* #################### CONFIGURATION INITIALIZATION #################### */

    public initializeDocuments(rawDocuments: HitDocument[], documentsParams?: Hit['documents_params']) {
        this.documents = new Array<Document>();
        this.showMessageFailGoldCheck = new Array<String>();

        /* Parse and store each raw document into the Task.documents array */
        for (let index = 0; index < rawDocuments.length; index++) {
            const currentDocument = rawDocuments[index];
            const currentParams = documentsParams?.[String(currentDocument.id)] ?? {};
            /* The generated Document constructor still declares its inputs as JSON. */
            this.documents.push(new Document(index, currentDocument as unknown as JSON, currentParams as unknown as JSON));
            this.showMessageFailGoldCheck.push(null);
        }

        /* Restore the most recent data record per document, if available */
        this.mostRecentDataRecordsForDocuments = new Array<DataRecord>(this.documentsAmount);
        for (let index = 0; index < this.documentsAmount; index++) {
            this.mostRecentDataRecordsForDocuments[index] = this.retrieveMostRecentDataRecord('document', index);
        }

        /* Initialize search engine queries per document (empty by default, restored from history if possible) */
        this.searchEngineQueries = new Array<object>(this.documentsAmount);
        this.currentQuery = 0;
        for (let index = 0; index < this.searchEngineQueries.length; index++) {
            this.searchEngineQueries[index] = {};
            this.searchEngineQueries[index]["data"] = [];
            this.searchEngineQueries[index]["amount"] = 0;
            const existing = this.mostRecentDataRecordsForDocuments[index]?.loadSearchEngineQueries();
            if (existing) {
                this.searchEngineQueries[index]["data"] = existing.data;
                this.searchEngineQueries[index]["amount"] = existing.amount;
                this.currentQuery = existing.amount - 1;
            }
        }

        /* Initialize retrieved responses for search engine per document */
        this.searchEngineRetrievedResponses = new Array<object>(this.documentsAmount);
        for (let index = 0; index < this.searchEngineRetrievedResponses.length; index++) {
            this.searchEngineRetrievedResponses[index] = {};
            this.searchEngineRetrievedResponses[index]["data"] = [];
            this.searchEngineRetrievedResponses[index]["amount"] = 0;
            this.searchEngineRetrievedResponses[index]["groups"] = 0;
            const existing = this.mostRecentDataRecordsForDocuments[index]?.loadSearchEngineRetrievedResponses();
            if (existing) {
                this.searchEngineRetrievedResponses[index]["data"] = existing.data;
                this.searchEngineRetrievedResponses[index]["amount"] = existing.amount;
                this.searchEngineRetrievedResponses[index]["groups"] = existing.data?.length ?? 0;
            }
        }

        /* Initialize selected responses for search engine per document */
        this.searchEngineSelectedResponses = new Array<object>(this.documentsAmount);
        for (let index = 0; index < this.searchEngineSelectedResponses.length; index++) {
            this.searchEngineSelectedResponses[index] = {};
            this.searchEngineSelectedResponses[index]["data"] = [];
            this.searchEngineSelectedResponses[index]["amount"] = 0;
            const existing = this.mostRecentDataRecordsForDocuments[index]?.loadSearchEngineSelectedResponses();
            if (existing) {
                this.searchEngineSelectedResponses[index]["data"] = existing.data;
                this.searchEngineSelectedResponses[index]["amount"] = existing.amount;
            }
        }

        /* Initialize pre-retrieved results per document */
        this.searchEnginePreRetrievedResults = new Array<Array<PreRetrievedResult>>(this.documentsAmount);
        for (let index = 0; index < this.searchEnginePreRetrievedResults.length; index++) {
            this.searchEnginePreRetrievedResults[index] = this.retrieveSearchEnginePreRetrievedResults(index);
        }
        this.searchEnginePreRetrievedResultsSettings = this.searchEngineSettings.pre_retrieved_results_settings;

        /* Notes / annotator structures */
        this.notesDone = new Array<boolean>();
        this.annotationsDisabled = new Array<boolean>();
        if (this.settings.annotator) {
            switch (this.settings.annotator.type) {
                case "options":
                    this.notes = new Array<Array<NoteStandard>>(this.documentsAmount);
                    for (let i = 0; i < this.notes.length; i++) this.notes[i] = [];
                    for (let index = 0; index < this.notes.length; index++) this.annotationsDisabled.push(true);
                    break;
                case "laws":
                    this.notes = new Array<Array<NoteLaws>>(this.documentsAmount);
                    this.notesDone = new Array<boolean>(this.documentsAmount);
                    for (let i = 0; i < this.notes.length; i++) this.notes[i] = [];
                    for (let i = 0; i < this.notesDone.length; i++) this.notesDone[i] = false;
                    break;
            }
        } else {
            this.notes = new Array<Array<NoteStandard>>(this.documentsAmount);
            for (let i = 0; i < this.notes.length; i++) this.notes[i] = [];
            for (let index = 0; index < this.notes.length; index++) this.annotationsDisabled.push(true);
        }

        /* Initialize selection flags per document.
           Non-pairwise → empty array; pairwise → N flags (one per subdoc).
           Cast to `any` locally so TS doesn't require those fields on the interface. */
        this.documentsPairwiseSelection = new Array<Array<boolean>>(this.documentsAmount);
        for (let i = 0; i < this.documentsAmount; i++) {
            const d: any = this.documents[i];
            const pairCount = (d?.pairwise_split && Array.isArray(d?.subdocuments)) ? d.subdocuments.length : 0;
            this.documentsPairwiseSelection[i] = pairCount > 0 ? Array(pairCount).fill(false) : [];
        }

        /* Countdown arrays */
        this.documentsCountdownTime = new Array<number>(this.documentsAmount);
        this.documentsStartCountdownTime = new Array<number>(this.documentsAmount);
        this.countdownsStarted = new Array<boolean>(this.documentsAmount);
        this.countdownsExpired = new Array<boolean>(this.documentsAmount);
        this.countdownStartedTimestamp = new Array<number | null>(this.documentsAmount);
        this.countdownExpiredTimestamp = new Array<number>(this.documentsAmount);
        this.overtime = new Array<number>(this.documentsAmount);

        for (let index = 0; index < this.documents.length; index++) {
            const document = this.documents[index];
            const record = this.mostRecentDataRecordsForDocuments[index];
            let extraTime = 0;
            if (this.settings.countdown_modality === "attribute") {
                const countdownAttribute = String(this.settings.countdown_attribute);
                const value = this.settings.countdown_attribute_values.find(item =>
                    item.name === document[countdownAttribute]);
                extraTime = Number(value?.time ?? 0);
            } else if (this.settings.countdown_modality === "position") {
                const value = this.settings.countdown_position_values.find(item => item.position === document.index);
                extraTime = Number(value?.time ?? 0);
            }

            const configuredSeconds = (this.settings.countdownTime ?? 0) + (Number.isFinite(extraTime) ? extraTime : 0);
            this.documentsStartCountdownTime[index] = record?.loadCountdownTimeStart() ?? configuredSeconds;
            const startSeconds = this.getCountdownSeconds(index);
            const savedSeconds = record?.loadCountdownTimeLeft();
            this.documentsCountdownTime[index] = startSeconds > 0 ? savedSeconds ?? startSeconds : null;
            this.countdownsStarted[index] = startSeconds > 0 && record?.loadCountdownStarted() === true;
            this.countdownStartedTimestamp[index] = startSeconds > 0 ? record?.loadCountdownStartedTimestamp() ?? null : null;
            this.countdownsExpired[index] = startSeconds > 0 && record?.loadCountdownExpired() === true;
            this.countdownExpiredTimestamp[index] = startSeconds > 0 ? record?.loadCountdownExpiredTimestamp() ?? -1 : -1;
            this.overtime[index] = startSeconds > 0 ? record?.loadOvertime() ?? 0 : 0;
        }

        /* Only the native player reports which parts of the video were played. */
        this.requiredVideos = this.documents.map((document, index) => {
            if (!this.settings.require_video_completion || this.settings.modality !== 'pointwise' ||
                this.settings.annotator || (this.hasCountdown(index) && this.settings.countdown_behavior === 'hide_attributes')) return [];
            return this.getVideoAttributes(index)
                .filter(attribute => !this.youtubeEmbedUrl(document[attribute.name]))
                .map(attribute => attribute.name);
        });
        this.completedVideos = this.mostRecentDataRecordsForDocuments.map(record =>
            new Set(record?.tryCurrent === this.tryCurrent ? record.data.videos_completed : [])
        );

        if (this.requiredVideos.some(names => names.length)) {
            this.instructionsGeneral.push(new BaseInstruction(this.instructionsGeneralAmount++, {
                text: $localize`:@@videoPlaybackInstruction:Watch each video from start to finish before continuing. You can pause and replay it. Skipping to the end does not count.`
            }));
        }

        /* Gold documents detection */
        this.goldDocuments = new Array<Document>();
        for (let index = 0; index < this.documentsAmount; index++) {
            if ("id" in this.documents[index]) {
                if (this.documents[index]["id"].includes("GOLD")) {
                    this.goldDocuments.push(this.documents[index]);
                }
            }
        }
    }


    public initializeInstructionsGeneral(rawGeneralInstructions) {
        this.instructionsGeneralAmount = rawGeneralInstructions.length;
        /* The instructions are parsed using the Instruction class */
        this.instructionsGeneral = new Array<BaseInstruction>();
        for (let index = 0; index < this.instructionsGeneralAmount; index++) {
            this.instructionsGeneral.push(new BaseInstruction(index, rawGeneralInstructions[index]));
        }
    }

    public initializeQuestionnaires(rawQuestionnaires: QuestionnaireConfig[]) {
        /* The array of questionnaires is initialized */
        this.questionnaires = new Array<Questionnaire>();
        this.questionnaireAmount = rawQuestionnaires.length;
        this.questionnaireIndexesStart = [];
        this.questionnaireIndexesEnd = [];
        /* Each questionnaire is parsed using the Questionnaire class */
        for (let index = 0; index < this.questionnaireAmount; index++) {
            let questionnaire = new Questionnaire(index, rawQuestionnaires[index]);
            this.questionnaires.push(questionnaire);
            if (questionnaire.position === "end") this.questionnaireIndexesEnd.push(index);
            else this.questionnaireIndexesStart.push(index);
        }
        this.questionnaireAmountStart = this.questionnaireIndexesStart.length;
        this.questionnaireAmountEnd = this.questionnaireIndexesEnd.length;
        this.mostRecentDataRecordsForQuestionnaires = new Array<DataRecord>(this.questionnaireAmount)
        for (let index = 0; index < this.questionnaireAmount; index++)
            this.mostRecentDataRecordsForQuestionnaires[index] = this.retrieveMostRecentDataRecord('questionnaire', index)
    }

    public initializeInstructionsEvaluation(rawEvaluationInstructions) {
        this.instructionsEvaluationGeneralAmount = !!rawEvaluationInstructions["instructions"] ? rawEvaluationInstructions["instructions"].length : 0;
        this.instructionsEvaluation = new EvaluationInstruction(
            rawEvaluationInstructions
        );
    }

    public initializeDimensions(rawDimensions: DimensionConfig[]) {
        /* The array of dimensions is initialized */
        this.dimensions = new Array<Dimension>();
        this.dimensionsAmount = rawDimensions.length;

        /* Each dimension is parsed using the Dimension class */
        for (let index = 0; index < this.dimensionsAmount; index++) {
            this.dimensions.push(new Dimension(index, rawDimensions[index]));
        }

        this.dimensionsSelectedValues = new Array<object>(this.documentsAmount);
        for (let index = 0; index < this.dimensionsSelectedValues.length; index++) {
            this.dimensionsSelectedValues[index] = {};
            this.dimensionsSelectedValues[index]["data"] = [];
            this.dimensionsSelectedValues[index]["amount"] = 0;
            const existing = this.mostRecentDataRecordsForDocuments?.[index]?.loadDimensionsSelected();
            if (existing) {
                this.dimensionsSelectedValues[index]["data"] = existing.data;
                this.dimensionsSelectedValues[index]["amount"] = existing.amount;
            }
        }

        /* Interval scales (min/max per document) */
        if (this.dimensions.some(dimension => dimension.scale instanceof ScaleInterval)) {
            this.dimensionIntervalMinValues = new Array<number>(this.documentsAmount);
            this.dimensionIntervalMaxValues = new Array<number>(this.documentsAmount);

            for (let index = 0; index < this.documentsAmount; index++) {
                const document = this.documents[index];
                const interval = this.dimensions.find(dimension => dimension.scale instanceof ScaleInterval &&
                    this.checkCurrentTaskType(document, dimension.task_type));
                if (!(interval?.scale instanceof ScaleInterval)) continue;

                const duration = this.getVideoAttributes(index).length ? document['video_duration'] : null;
                this.dimensionIntervalMinValues[index] = interval.scale.min;
                this.dimensionIntervalMaxValues[index] = duration || interval.scale.max;
            }
        }

        /* Restore which elements were already rated in each pairwise dimension. */
        for (let i = 0; i < this.documentsAmount; i++) {
            this.dimensionsPairwiseSelection[i] = [];

            const pairCount = this.documentsPairwiseSelection?.[i]?.length ?? 0;
            const answers = this.mostRecentDataRecordsForDocuments?.[i]?.loadAnswers() ?? {};
            for (let j = 0; j < this.dimensionsAmount; j++) {
                const dimension = this.dimensions[j];
                this.dimensionsPairwiseSelection[i][j] = Array.from({length: pairCount}, (_, elementIndex) => {
                    const value = answers[`${dimension.name}_value_element_${elementIndex}`];
                    return !!dimension.pairwise && value != null && value !== "";
                });
            }
        }

        /* Gold dimensions */
        this.goldDimensions = new Array<Dimension>();
        for (let index = 0; index < this.dimensionsAmount; index++) {
            if (this.dimensions[index].gold) {
                this.goldDimensions.push(this.dimensions[index]);
            }
        }
    }


    public initializeTimestamps() {
        /* Arrays of start, end and elapsed timestamps are initialized to track how much time the worker spends
         * on each document, including each questionnaire */
        this.timestampsStart = new Array<Array<number>>(this.getElementsNumber());
        this.timestampsEnd = new Array<Array<number>>(this.getElementsNumber());
        this.timestampsElapsed = new Array<number>(this.getElementsNumber());
        for (let i = 0; i < this.timestampsStart.length; i++) {
            this.timestampsStart[i] = [];
            if (this.getElementIndex(i)['elementType'] == 'Q') {
                let mostRecentDataRecord = this.mostRecentDataRecordsForQuestionnaires[this.getElementIndex(i)['elementIndex']]
                if (mostRecentDataRecord) {
                    this.timestampsStart[i] = mostRecentDataRecord.loadTimestampsStart()
                }
            } else {
                let mostRecentDataRecord = this.mostRecentDataRecordsForDocuments[this.getElementIndex(i)['elementIndex']]
                if (mostRecentDataRecord)
                    this.timestampsStart[i] = mostRecentDataRecord.loadTimestampsStart()
            }
        }
        for (let i = 0; i < this.timestampsEnd.length; i++) {
            this.timestampsEnd[i] = [];
            if (this.getElementIndex(i)['elementType'] == 'Q') {
                let mostRecentDataRecord = this.mostRecentDataRecordsForQuestionnaires[this.getElementIndex(i)['elementIndex']]
                if (mostRecentDataRecord) {
                    this.timestampsEnd[i] = mostRecentDataRecord.loadTimestampsEnd()
                }
            } else {
                let mostRecentDataRecord = this.mostRecentDataRecordsForDocuments[this.getElementIndex(i)['elementIndex']]
                if (mostRecentDataRecord)
                    this.timestampsEnd[i] = mostRecentDataRecord.loadTimestampsEnd()
            }
        }
        for (let i = 0; i < this.timestampsElapsed.length; i++) {
            if (this.getElementIndex(i)['elementType'] == 'Q') {
                let mostRecentDataRecord = this.mostRecentDataRecordsForQuestionnaires[this.getElementIndex(i)['elementIndex']]
                if (mostRecentDataRecord)
                    this.timestampsElapsed[i] = mostRecentDataRecord.loadTimestampsElapsed()
            } else {
                let mostRecentDataRecord = this.mostRecentDataRecordsForDocuments[this.getElementIndex(i)['elementIndex']]
                if (mostRecentDataRecord)
                    this.timestampsElapsed[i] = mostRecentDataRecord.loadTimestampsElapsed()
            }
        }
    }

    public initializeAccessCounter() {
        /* Initializes the array of access counters. */
        let elementsAmount = this.getElementsNumber();
        this.elementsAccesses = new Array<number>(elementsAmount);
        for (let index = 0; index < this.elementsAccesses.length; index++) {
            this.elementsAccesses[index] = 0;
            if (this.getElementIndex(index)['elementType'] == 'Q') {
                let mostRecentDataRecord = this.mostRecentDataRecordsForQuestionnaires[this.getElementIndex(index)['elementIndex']]
                if (mostRecentDataRecord) {
                    this.elementsAccesses[index] = mostRecentDataRecord.loadAccesses()
                }
            } else {
                let mostRecentDataRecord = this.mostRecentDataRecordsForDocuments[this.getElementIndex(index)['elementIndex']]
                if (mostRecentDataRecord)
                    this.elementsAccesses[index] = mostRecentDataRecord.loadAccesses()
            }
        }
    }

    public initializePostAssessment() {
        this.followingAssessmentAllowed = this.documents.map(() => this.settings.attributesPost.map(() => false));
    }

    /* #################### GOLD CHECKS #################### */

    public generateGoldConfiguration(
        goldDocuments: Document[],
        goldDimensions: Dimension[],
        documentsForm: Array<UntypedFormGroup | undefined>,
        notes?: Note[][]
    ) {
        const goldConfiguration = [];
        const dimensionsByName = new Map(goldDimensions.map(dimension => [dimension.name, dimension]));
        const fieldSuffix = /_(value|justification|url|list)(?:_(?:element|post)_\d+)?$/;

        for (const document of goldDocuments) {
            const form = documentsForm[document.index];
            if (!form) continue;

            const answers: Record<string, unknown> = {};
            for (const [attribute, value] of Object.entries(form.value)) {
                const field = fieldSuffix.exec(attribute);
                if (!field) continue;

                const dimension = dimensionsByName.get(attribute.slice(0, field.index));
                if (!dimension) continue;

                answers[attribute] = field[1] === 'value' && dimension.scale instanceof ScaleMagnitude
                    ? +String(value).replace(/,/g, "")
                    : value;
            }

            goldConfiguration.push({document, answers, notes: notes ? notes[document.index] : []});
        }

        return goldConfiguration;
    }

    public getTimesCheckAmount() {
        let times = []
        let timeCheckAmount = this.settings.time_check_amount;

        for (let i = 0; i < this.questionnaireAmount + this.documentsAmount; i++) {
            let currentTime

            if (typeof timeCheckAmount === 'number')
                currentTime = timeCheckAmount
            else {
                currentTime = timeCheckAmount["default"]
                if (i >= this.questionnaireAmountStart && i < this.questionnaireAmountStart + this.documentsAmount) {

                    if (timeCheckAmount["document"])
                        currentTime = timeCheckAmount["document"]

                    let currentTaskType = this.documents[i - this.questionnaireAmountStart]["params"]["task_type"]

                    if (timeCheckAmount["document_task_type"]) {
                        let taskType = Object.keys(timeCheckAmount["document_task_type"]).find((t) => t.toLowerCase() == currentTaskType.toLowerCase())
                        if (taskType)
                            currentTime = timeCheckAmount["document_task_type"][taskType]
                    }

                    let currentId = this.documents[i - this.questionnaireAmountStart]["id"]
                    if (timeCheckAmount["document_id"] && timeCheckAmount["document_id"][currentId])
                        currentTime = timeCheckAmount["document_id"][currentId]

                } else {

                    if (timeCheckAmount["questionnaire"])
                        currentTime = timeCheckAmount["questionnaire"]

                    let isStart = i < this.questionnaireAmountStart
                    if (timeCheckAmount["questionnaire_position_start"] && isStart)
                        currentTime = timeCheckAmount["questionnaire_position_start"]
                    if (timeCheckAmount["questionnaire_position_end"] && !isStart)
                        currentTime = timeCheckAmount["questionnaire_position_end"]

                    const idx = this.getElementIndex(i).elementIndex
                    let currentName = this.questionnaires[idx]["name"]
                    if (timeCheckAmount["questionnaire_name"] && timeCheckAmount["questionnaire_name"][currentName])
                        currentTime = timeCheckAmount["questionnaire_name"][currentName]
                }
            }
            times.push(currentTime)
        }
        return times
    }

    public timeSpentOk(skippedSteps?: ReadonlySet<number>): boolean {
        const required = this.getTimesCheckAmount();
        for (let i = 0; i < this.timestampsElapsed.length; i++) {
            if (!skippedSteps?.has(i) && this.timestampsElapsed[i] < required[i]) return false;
        }
        return true;
    }

    /* #################### DIMENSION HANDLING #################### */

    /* This function is used to sort each dimension that a worker have to assess according the position specified */
    public filterDimensions(kind: string, position: string) {
        let filteredDimensions = [];
        for (let dimension of this.dimensions) {
            if (dimension.style) {
                if (
                    dimension.style.type == kind &&
                    dimension.style.position == position
                )
                    filteredDimensions.push(dimension);
            }
        }
        return filteredDimensions;
    }

    /**
     * Returns the first dimension in a given position.
     * By default it requires the dimension to have a `scale` (same as legacy).
     * You can optionally restrict by style kind ('list' | 'matrix').
     */
    public retrieveFirstDimension(
        position: 'top' | 'middle' | 'bottom',
        kind?: 'list' | 'matrix',
        requireScale: boolean = true
    ): Dimension | null {
        const dims = (this as any).dimensions as Dimension[] | undefined;
        if (!Array.isArray(dims)) return null;

        for (const d of dims) {
            if (!d?.style) continue;
            if (d.style.position !== position) continue;
            if (kind && d.style.type !== kind) continue;
            if (requireScale && !d.scale) continue;
            return d;
        }
        return null;
    }

    /**
     * Counts dimensions in a given position.
     * Optional filters:
     *  - kind: limit to 'list' or 'matrix'
     *  - requireScale: count only those that have a `scale` (default = false to match legacy)
     */
    public verifyDimensionsQuantity(
        position: 'top' | 'middle' | 'bottom',
        kind?: 'list' | 'matrix',
        requireScale: boolean = false
    ): number {
        const dims = (this as any).dimensions as Dimension[] | undefined;
        if (!Array.isArray(dims)) return 0;

        let count = 0;
        for (const d of dims) {
            if (!d?.style) continue;
            if (d.style.position !== position) continue;
            if (kind && d.style.type !== kind) continue;
            if (requireScale && !d.scale) continue;
            count++;
        }
        return count;
    }

    /*
         * This function intercepts a <changeEvent> triggered by the value controls of a dimension.
         * The parameters are:
         * - A JSON object that holds the selected value.
         * - A reference to the current document.
         * - A reference to the current dimension.
         * This array can be empty if the worker does not select any value and leaves the task or if a dimension does not require a value.
         * This information is parsed and stored in the corresponding data structure.
         */
    public storeDimensionValue(
        eventData,
        document: number,
        dimension: number,
        postAssessment: number = null,
        justification: boolean = false
    ) {
        /* The event triggered by a MatRadioButton is an object with two keys: 'source' and 'value'. The latter contains the selected value. */
        /* The event triggered by a MatInput, on the other hand, is a complex object stored with the 'source' key.
         * This time, the value can be accessed by exploring the 'target' attribute within the 'source' object. */
        const value = Object.keys(eventData).includes('value') ? eventData.value : eventData.target.value;
        const currentValue = !justification && value && typeof value === 'object' && !Array.isArray(value)
            && Object.values(value).every(checked => typeof checked === 'boolean') ? {...value} : String(value);
        /* The current document, dimension and user query are copied from parameters */
        let currentDocument = document;
        let currentDimension = dimension;
        /* A reference to the current dimension is saved */
        this.currentDimension = currentDimension;
        let timeInSeconds = Date.now() / 1000;
        let prevSelectionTimestamp = -1;
        /* If some data for the current document already exists*/
        if (this.dimensionsSelectedValues[currentDocument]["amount"] > 0) {
            /* The new query is pushed into current document data array along with a document_index used to identify such query*/
            let selectedValues = Object.values(
                this.dimensionsSelectedValues[currentDocument]["data"]
            );
            prevSelectionTimestamp = this.dimensionsSelectedValues[currentDocument]["data"][selectedValues.length - 1]["timestamp"]
            let selectedValue = {
                document: currentDocument,
                dimension: currentDimension,
                index: selectedValues.length,
                timestamp: timeInSeconds,
                try: this.tryCurrent,
                value: currentValue,
            }
            if (postAssessment)
                selectedValue['post_assessment'] = postAssessment
            /* If the justification flag is true, the current value represents the justification required for the current dimension. Therefore, the payload is adjusted accordingly */
            if (justification) {
                delete selectedValue['value']
                selectedValue['justification'] = String(value)
            }
            selectedValues.push(selectedValue);
            /* The data array within the data structure is updated */
            this.dimensionsSelectedValues[currentDocument]["data"] = selectedValues;
            /* The total amount of selected values for the current document is updated */
            this.dimensionsSelectedValues[currentDocument]["amount"] = selectedValues.length;
        } else {
            /* The data slot for the current document is created */
            this.dimensionsSelectedValues[currentDocument] = {};
            /* A new data array for the current document is created and the fist selected value is pushed */

            let selectedValue = {
                document: currentDocument,
                dimension: currentDimension,
                index: 0,
                timestamp: timeInSeconds,
                try: this.tryCurrent,
                value: currentValue,
            }
            if (postAssessment)
                selectedValue['post_assessment'] = postAssessment
            if (justification) {
                delete selectedValue['value']
                selectedValue['justification'] = String(value)
            }
            this.dimensionsSelectedValues[currentDocument]["data"] = [selectedValue];
            /* The total amount of selected values for the current document is set to 1. */
            /* IMPORTANT: The document_index of the last selected value for a document will be <amount - 1>. */
            this.dimensionsSelectedValues[currentDocument]["amount"] = 1;
        }

        /* If the document has an (expired) countdown and the modality is hide_attributes, we compute the excess time */
        if (this.isCountdownExpired(currentDocument) && this.settings.countdown_behavior === 'hide_attributes') {
            const element = [...Array(this.getElementsNumber()).keys()].find(i => this.getElementIndex(i).elementIndex == currentDocument);
            if (this.overtime[currentDocument] > 0)
                this.overtime[currentDocument] += timeInSeconds - Math.max(this.timestampsStart[element][this.timestampsStart[element].length - 1], prevSelectionTimestamp, this.countdownExpiredTimestamp[currentDocument])
            else
                this.overtime[currentDocument] = timeInSeconds - this.countdownExpiredTimestamp[currentDocument]
        }
    }

    /*
     * This function intercepts a <queryEmitter> triggered by an instance of the search engine.
     * The parameter is a JSON object that holds the query typed by the worker within a given document.
     * This information is parsed and stored in the corresponding data structure.
     */
    public storeSearchEngineUserQuery(
        queryData: SearchQueryEvent,
        document: Document,
        dimension: Dimension
    ) {
        this.currentDimension = dimension.index;
        let currentQueryText = queryData["text"];
        let currentQueryTextEncoded = queryData["encoded"];
        let timeInSeconds = Date.now() / 1000;
        /* If some data for the current document already exists*/
        if (this.searchEngineQueries[document.index]["amount"] > 0) {
            /* The new query is pushed into current document data array along with a document_index used to identify such query*/
            let storedQueries = Object.values(
                this.searchEngineQueries[document.index]["data"]
            );
            storedQueries.push({
                document: document.index,
                dimension: dimension.index,
                index: storedQueries.length,
                timestamp: timeInSeconds,
                text: currentQueryText,
                textEncoded: currentQueryTextEncoded,
            });
            this.currentQuery = storedQueries.length - 1;
            /* The data array within the data structure is updated */
            this.searchEngineQueries[document.index]["data"] = storedQueries;
            /* The total amount of query for the current document is updated */
            this.searchEngineQueries[document.index]["amount"] =
                storedQueries.length;
        } else {
            /* The data slot for the current document is created */
            this.searchEngineQueries[document.index] = {};
            /* A new data array for the current document is created and the fist query is pushed */
            this.searchEngineQueries[document.index]["data"] = [
                {
                    document: document.index,
                    dimension: dimension.index,
                    index: 0,
                    timestamp: timeInSeconds,
                    text: currentQueryText,
                    textEncoded: currentQueryTextEncoded,
                },
            ];
            this.currentQuery = 0;
            /* The total amount of query for the current document is set to 1 */
            /* IMPORTANT: the document_index of the last query inserted for a document will be <amount -1> */
            this.searchEngineQueries[document.index]["amount"] = 1;
        }
    }

    private latestSearchQueryIndex(document: Document, dimension: Dimension): number {
        const queries = this.searchEngineQueries[document.index]?.["data"] ?? [];
        return Object.values<SavedSearchQuery>(queries)
            .filter(query => query.document === document.index && query.dimension === dimension.index)
            .at(-1)?.index ?? -1;
    }

    private searchResultGroups(document: Document, dimension: Dimension): SavedRetrievedResponses[] {
        const responses = this.searchEngineRetrievedResponses[document.index]?.["data"] ?? [];
        return Object.values<SavedRetrievedResponses>(responses).filter(group =>
            group.document === document.index && group.dimension === dimension.index && Array.isArray(group.response)
        );
    }

    /*
     * This function intercepts a <resultEmitter> triggered by an instance of the search engine.
     * The parameter is a JSON object which holds an array of <BaseResponse> objects, one for each search result.
     * This array CAN BE EMPTY, if the search engine does not find anything for the current query.
     * These information are parsed and stored in the corresponding data structure.
     */
    public storeSearchEngineRetrievedResponse(
        retrievedResponseData: SearchResultsEvent,
        document: Document,
        dimension: Dimension
    ) {
        let currentRetrievedResponses = retrievedResponseData['decodedResponses'];
        let timeInSeconds = Date.now() / 1000;
        const query = retrievedResponseData.queryIndex ?? this.latestSearchQueryIndex(document, dimension);
        /* If some responses for the current document already exists*/
        if (this.searchEngineRetrievedResponses[document.index]["groups"] > 0) {
            /* The new response is pushed into current document data array along with its query document_index */
            let storedResponses = Object.values(
                this.searchEngineRetrievedResponses[document.index]["data"]
            );
            storedResponses.push({
                document: document.index,
                dimension: dimension.index,
                query,
                index: storedResponses.length,
                timestamp: timeInSeconds,
                estimated_matches: retrievedResponseData['estimatedMatches'],
                results_retrieved: retrievedResponseData['resultsRetrieved'],
                results_to_skip: retrievedResponseData['resultsToSkip'],
                next_provider_page: retrievedResponseData.nextProviderPage,
                request_failed: retrievedResponseData.requestFailed,
                results_amount: retrievedResponseData['resultsAmount'],
                page_index: retrievedResponseData['pageIndex'],
                page_size: retrievedResponseData['pageSize'],
                response: currentRetrievedResponses
            });
            /* The data array within the data structure is updated */
            this.searchEngineRetrievedResponses[document.index]["data"] = storedResponses;
            /* The total amount retrieved responses for the current document is updated */
            this.searchEngineRetrievedResponses[document.index]["amount"] = this.searchEngineRetrievedResponses[document.index]["amount"] + currentRetrievedResponses.length;
            /* The total amount of groups of retrieved responses for the current document is updated */
            this.searchEngineRetrievedResponses[document.index]["groups"] = storedResponses.length;
        } else {
            /* The data slot for the current document is created */
            this.searchEngineRetrievedResponses[document.index] = {};
            /* A new data array for the current document is created and the fist response is pushed */
            this.searchEngineRetrievedResponses[document.index]["data"] = [
                {
                    document: document.index,
                    dimension: dimension.index,
                    query,
                    index: 0,
                    timestamp: timeInSeconds,
                    estimated_matches: retrievedResponseData['estimatedMatches'],
                    results_retrieved: retrievedResponseData['resultsRetrieved'],
                    results_to_skip: retrievedResponseData['resultsToSkip'],
                    next_provider_page: retrievedResponseData.nextProviderPage,
                    request_failed: retrievedResponseData.requestFailed,
                    results_amount: retrievedResponseData['resultsAmount'],
                    page_index: retrievedResponseData['pageIndex'],
                    page_size: retrievedResponseData['pageSize'],
                    response: currentRetrievedResponses
                },
            ];
            /* The total amount of retrieved responses for the current document is set to the length of the first group */
            /* IMPORTANT: the document_index of the last retrieved response for a document will be <amount -1> */
            this.searchEngineRetrievedResponses[document.index]["amount"] = currentRetrievedResponses.length;
            /* The total amount of groups retrieved responses for the current document is set to 1 */
            this.searchEngineRetrievedResponses[document.index]["groups"] = 1;
        }
    }

    /*
     * This function intercepts a <selectedRowEmitter> triggered by an instance of the search engine.
     * The parameter is a JSON object which holds the selected search engine result within a given document.
     * This array CAN BE EMPTY, if the search engine does not find anything for the current query.
     * These information are parsed and stored in the corresponding data structure.
     */
    public storeSearchEngineSelectedResponse(
        selectedResponseData: BaseResponse,
        document: Document,
        dimension: Dimension,
        queryIndex?: number
    ) {
        let currentSelectedResponse = selectedResponseData;
        let timeInSeconds = Date.now() / 1000;
        const originalGroup = this.searchResultGroups(document, dimension)
            .find(group => group.response.includes(selectedResponseData));
        const query = queryIndex ?? originalGroup?.query ?? this.latestSearchQueryIndex(document, dimension);
        /* If some responses for the current document already exists*/
        if (this.searchEngineSelectedResponses[document.index]["amount"] > 0) {
            /* The new response is pushed into current document data array along with its query document_index */
            let storedResponses = Object.values(
                this.searchEngineSelectedResponses[document.index]["data"]
            );
            storedResponses.push({
                document: document.index,
                dimension: dimension.index,
                query,
                index: storedResponses.length,
                timestamp: timeInSeconds,
                response: currentSelectedResponse,
            });
            /* The data array within the data structure is updated */
            this.searchEngineSelectedResponses[document.index]["data"] =
                storedResponses;
            /* The total amount of selected responses for the current document is updated */
            this.searchEngineSelectedResponses[document.index]["amount"] =
                storedResponses.length;
        } else {
            /* The data slot for the current document is created */
            this.searchEngineSelectedResponses[document.index] = {};
            /* A new data array for the current document is created and the fist response is pushed */
            this.searchEngineSelectedResponses[document.index]["data"] = [
                {
                    document: document.index,
                    dimension: dimension.index,
                    query,
                    index: 0,
                    timestamp: timeInSeconds,
                    response: currentSelectedResponse,
                },
            ];
            /* The total amount of selected responses for the current document is set to 1 */
            /* IMPORTANT: the document_index of the last selected response for a document will be <amount -1> */
            this.searchEngineSelectedResponses[document.index]["amount"] = 1;
        }
    }


    public storeSearchEngineVisitedResponse(
        visitedResponseData: SearchVisitedResponse,
        document: Document,
        dimension: Dimension
    ) {
        const groups = this.searchResultGroups(document, dimension);
        const originalGroup = groups.find(group => group.response.some(response => response === visitedResponseData));
        const query = originalGroup?.query ?? this.latestSearchQueryIndex(document, dimension);

        for (const group of groups) {
            if (group.query !== query) continue;
            for (const response of group.response) {
                if (response.url === visitedResponseData.url && response.name === visitedResponseData.name) {
                    response.visited = true;
                }
            }
        }
    }

    public retrieveSearchEnginePreRetrievedResults(documentIndex: number) {
        let documentCurrent = this.documents[documentIndex]
        let preRetrievedResults: Array<PreRetrievedResult> = []
        for (let resultPreRetrieved of this.searchEngineSettings.pre_retrieved_results) {
            if (resultPreRetrieved.elementID == documentCurrent['id']) {
                preRetrievedResults.push(resultPreRetrieved)
            }
        }
        return preRetrievedResults
    }

    public retrieveSearchEnginePreRetrievedResult(resultUUID: string) {
        for (let resultPreRetrieved of this.searchEngineSettings.pre_retrieved_results) {
            if ((resultPreRetrieved.resultUUID == resultUUID)) {
                return resultPreRetrieved
            }
        }
        return null
    }

    /*
     * This function checks if each undeleted note of a document has a corresponding
     * option; if this is true the worker can proceed to the following element
     */
    public checkAnnotationConsistency(documentIndex: number) {
        let requiredAttributes = [];
        for (let attribute of this.settings.attributesMain) {
            if (attribute.required) {
                requiredAttributes.push(attribute.index);
            }
        }
        let check = false;
        this.notes[documentIndex].forEach((element) => {
            if (element instanceof NoteStandard) {
                if (!element.deleted && element.option != "not_selected") {
                    const index = requiredAttributes.indexOf(
                        element.attribute_index
                    );
                    if (index > -1) {
                        requiredAttributes.splice(index, 1);
                    }
                    check = true;
                }
            } else {
                if (!element.deleted) check = true;
            }
        });
        if (requiredAttributes.length > 0) {
            check = false;
        }
        if (!this.settings.annotator) {
            check = true;
        }
        return check;
    }

    /*
     * This function checks the presence of undeleted worker's notes. If there it as least one undeleted note, the summary table is shown
     */
    public checkUndeletedNotesPresence(notes) {
        let undeletedNotes = false;
        for (let note of notes) {
            if (note.deleted == false && note.option != "not_selected") {
                undeletedNotes = true;
                break;
            }
        }
        return undeletedNotes;
    }

    /* #################### TASK TYPE HANDLING #################### */

    public getDocumentTypeNumberAccordingToTaskType(doc: Document) {
        let count = 0
        for (let index = 0; index <= doc.index; index++) {
            if (doc.params['task_type'].toLowerCase() == this.documents[index].params['task_type'].toLowerCase())
                count++;
        }
        return count;
    }

    public youtubeEmbedUrl(source: unknown): string | null {
        if (typeof source !== 'string') return null;
        let url: URL;
        try {
            url = new URL(source.startsWith('//') ? 'https:' + source : source);
        } catch {
            return null;
        }
        if (url.protocol !== 'https:' && url.protocol !== 'http:') return null;

        const shortLink = ['youtu.be', 'www.youtu.be'].includes(url.hostname);
        const privacyEnhanced = ['youtube-nocookie.com', 'www.youtube-nocookie.com'].includes(url.hostname);
        const youtubeLink = ['youtube.com', 'www.youtube.com', 'm.youtube.com'].includes(url.hostname);
        if (!youtubeLink && !shortLink && !privacyEnhanced) return null;

        const path = url.pathname.replace(/\/$/, '');
        const origin = privacyEnhanced ? 'https://www.youtube-nocookie.com' : 'https://www.youtube.com';
        if (!shortLink && /^\/embed(?:\/[\w-]+)?$/.test(path)) {
            return origin + path + url.search + url.hash;
        }
        if (privacyEnhanced) return null;

        let videoId: string | null | undefined;
        if (shortLink) videoId = /^\/([\w-]+)$/.exec(path)?.[1];
        else if (path === '/watch') videoId = url.searchParams.get('v');
        else videoId = /^\/shorts\/([\w-]+)$/.exec(path)?.[1];
        if (!videoId || !/^[\w-]+$/.test(videoId)) return null;

        const embedUrl = new URL(origin + '/embed/' + videoId);
        const start = url.searchParams.get('start') || url.searchParams.get('t') ||
            new URLSearchParams(url.hash.slice(1)).get('t') || '';
        const parts = /^(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?$/.exec(start);
        const seconds = /^\d+$/.test(start) ? Number(start) :
            Number(parts?.[1] ?? 0) * 3600 + Number(parts?.[2] ?? 0) * 60 + Number(parts?.[3] ?? 0);
        if (seconds > 0 && Number.isSafeInteger(seconds)) embedUrl.searchParams.set('start', String(seconds));
        return embedUrl.href;
    }

    public getVideoAttributes(documentIndex: number) {
        const document = this.documents[documentIndex];
        return this.settings.attributesMain.filter(attribute => {
            const source = document?.[attribute.name];
            return attribute.is_video && typeof source === 'string' && source.trim() !== '' &&
                this.checkCurrentTaskType(document, attribute.show);
        });
    }

    public checkCurrentTaskType(document: Document, taskTypesList) {
        // Explicitly hidden
        if (taskTypesList === false) return false;

        // Always visible
        if (taskTypesList === true) return true;

        // If not defined (null or undefined), attribute is visible
        // Change to 'return false;' if you prefer to hide by default
        if (taskTypesList == null) return true;

        // If an array
        if (Array.isArray(taskTypesList)) {
            // Empty array = never visible
            if (taskTypesList.length === 0) return false;

            // Visible only if document type matches one in the array
            return taskTypesList.some(
                type => {
                    return type.toLowerCase() === document.params['task_type'].toLowerCase();
                }
            );
        }

        // Fallback: not visible
        return false;
    }

    public hasRequiredSearchSources(
        documentIndex: number,
        forms: Array<UntypedFormGroup | undefined>,
        position = 'bottom'
    ): boolean {
        const positions = ['top', 'middle', 'bottom'];
        const lastPosition = positions.indexOf(position);
        const document = this.documents[documentIndex];

        for (const dimension of this.dimensions) {
            if (!dimension.url || (typeof dimension.url !== 'boolean' && !dimension.url.enable)) continue;
            const layout = dimension.style;
            if (layout?.type !== 'list' && (layout?.type !== 'matrix' || dimension.pairwise)) continue;
            const dimensionPosition = positions.indexOf(layout.position);
            if (dimensionPosition < 0 || dimensionPosition > lastPosition) continue;
            if (!this.checkCurrentTaskType(document, dimension.task_type)) continue;

            const urlKey = `${dimension.name}_url`;
            const hasSource = forms.some((form, index) => {
                const key = index > 0 ? `${urlKey}_post_${index}` : urlKey;
                const url = form?.get(key)?.value;
                return typeof url === 'string' && url.trim().length > 0;
            });
            if (!hasSource) return false;
        }
        return true;
    }

    /* #################### POST ASSESSMENT #################### */
    public getAttributeForPostAssessmentStep(postAssessmentIndex: number) {
        for (let attributeMain of this.settings.attributesMain) {
            for (let attributePost of this.settings.attributesPost) {
                if (attributePost.index == postAssessmentIndex && attributeMain.name == attributePost.name) {
                    return attributePost
                }
            }
        }
        return null
    }

    public getFirstPostAssessmentStepInWhichDimensionAppears(dimensionName: string) {
        let firstOccurrence = 0
        let dimension = null
        for (let dimensionCurr of this.dimensions) {
            if (dimensionCurr.name == dimensionName)
                dimension = dimensionCurr
        }
        for (let dimensionPost of this.settings.dimensionsPost) {
            if (dimension.name == dimensionPost.name) {
                for (let postAssessmentIndex of dimensionPost.indexes) {
                    firstOccurrence = Math.max(firstOccurrence, postAssessmentIndex)
                }
            }
        }
        return firstOccurrence
    }

    public getAllPostAssessmentStepsInWhichDimensionAppears(dimensionName: string) {
        let dimension = null
        let indexes = []
        for (let dimensionCurr of this.dimensions) {
            if (dimensionCurr.name == dimensionName)
                dimension = dimensionCurr
        }
        for (let dimensionPost of this.settings.dimensionsPost) {
            if (dimension.name == dimensionPost.name) {
                indexes = dimensionPost.indexes
            }
        }
        return indexes
    }

    public retrieveMostRecentAnswersForPostAssessment(documentIndex: number, postAssessmentIndex: number) {
        let mostRecentDataRecord = this.mostRecentDataRecordsForDocuments[documentIndex]
        let dimensions = this.dimensions;
        let controlSuffix = `_post_${postAssessmentIndex}`
        let postAssessmentAnswers = {}
        if (mostRecentDataRecord) {
            let answers = mostRecentDataRecord.loadAnswers(true)
            for (const [answer, value] of Object.entries(answers)) {
                for (let dimension of dimensions) {
                    if (
                        (answer == `${dimension.name}_justification${controlSuffix}`) ||
                        (answer == `${dimension.name}_value${controlSuffix}`) ||
                        (answer == `${dimension.name}_list${controlSuffix}`) ||
                        (answer == `${dimension.name}_url${controlSuffix}`)
                    ) {
                        postAssessmentAnswers[answer] = value
                    }
                }
            }
        }
        return postAssessmentAnswers
    }

    public validatePostAssessmentForms(forms: UntypedFormGroup[] = []): boolean {
        const lastIndex = this.settings.attributesPost.length - 1;
        for (let index = 0; index <= lastIndex; index++) {
            const form = forms[index];
            if (form?.valid) continue;
            if (index < lastIndex && form?.disabled) continue;
            return false;
        }
        return true;
    }

    /* #################### PAYLOADS #################### */

    public collectAdditionalAssessmentAnswers(forms: UntypedFormGroup[] = []): Record<string, unknown> {
        const answers: Record<string, unknown> = {};
        for (const form of forms) {
            if (!form) continue;
            for (const [name, control] of Object.entries(form.controls)) {
                answers[name] = control.value;
            }
        }
        return answers;
    }

    public buildTaskInitialPayload(worker) {
        let data = {};
        let actionInfo = {
            try: this.tryCurrent,
            sequence: this.sequenceNumber,
            element: "data",
        };
        /* The full information about task setup (currentDocument.e., its document and questionnaire structures) are uploaded, only once */
        let taskData = {
            platform_name: this.platformName,
            task_id: this.taskName,
            batch_name: this.batchName,
            worker_id: this.workerId,
            unit_id: this.unitId,
            token_input: this.tokenInput,
            token_output: this.tokenOutput,
            tries_amount: this.settings.allowed_tries,
            questionnaire_amount: this.questionnaireAmount,
            questionnaire_amount_start: this.questionnaireAmountStart,
            questionnaire_amount_end: this.questionnaireAmountEnd,
            documents_amount: this.documentsAmount,
            dimensions_amount: this.dimensionsAmount,
            settings: this.settings,
            search_engine_settings: this.searchEngineSettings,
            search_engine_results_retrieved: {},
            search_engine_results_retrieved_settings: this.searchEnginePreRetrievedResultsSettings,
        };
        data["info"] = actionInfo;
        /* General info about task */
        /* Given that a scenario involves pre-retrieving a set of search results, the resulting payload can become too big for DynamoDB.
        *  Therefore, the set of pre-retrieved results is simplified using their IDs only and stored under the search_engine_results_retrieved key. */
        let searchEngineSettingsCopy = {...this.searchEngineSettings};
        let preRetrievedResultsSimplified = {}
        for (let preRetrievedResult of searchEngineSettingsCopy.pre_retrieved_results) {
            if (!(preRetrievedResult.elementID in preRetrievedResultsSimplified))
                preRetrievedResultsSimplified[preRetrievedResult.elementID] = []
            preRetrievedResultsSimplified[preRetrievedResult.elementID].push(preRetrievedResult.resultUUID)
        }
        delete searchEngineSettingsCopy.pre_retrieved_results
        taskData['search_engine_settings'] = searchEngineSettingsCopy
        taskData['search_engine_results_retrieved'] = preRetrievedResultsSimplified
        data["task"] = taskData;
        /* The answers of the current worker to the questionnaire */
        let questionnaires = [];
        for (let questionnaire of this.questionnaires) {
            questionnaires.push(questionnaire.serializable());
        }
        data["questionnaires"] = questionnaires;
        /* The parsed document contained in current worker's hit */
        data["documents"] = this.documents;
        /* The dimensions of the answers of each worker */
        data["dimensions"] = this.dimensions;
        /* General info about worker */
        data["worker"] = worker;
        return data;
    }

    public buildTaskQuestionnairePayload(elementData, answers, action) {
        /* If the worker has completed the first questionnaire
         * The partial data about the completed questionnaire are uploaded */
        let data = {};
        let questionnaire = this.questionnaires[elementData['elementIndex']];
        /* Info about the performed action ("Next"? "Back"? From where?) */
        data["info"] = {
            action: action,
            access: this.elementsAccesses[elementData['overallIndex']],
            try: this.tryCurrent,
            index: elementData['elementIndex'],
            sequence: this.sequenceNumber,
            element: "questionnaire",
        };
        /* Worker's answers to the current questionnaire */
        let questionsFull = [];
        for (let question of questionnaire.questions) {
            if (!question.dropped) questionsFull.push(question);
        }
        data["questions"] = questionsFull;
        data["answers"] = answers;
        /* Start, end and elapsed timestamps for the current questionnaire */

        data["timestamps_start"] = this.timestampsStart[elementData['overallIndex']];
        data["timestamps_end"] = this.timestampsEnd[elementData['overallIndex']];
        data["timestamps_elapsed"] = this.timestampsElapsed[elementData['overallIndex']];
        /* Number of accesses to the current questionnaire */
        data["accesses"] = this.elementsAccesses[elementData['overallIndex']];

        return data;
    }


    public buildTaskDocumentPayload(
        /* Element meta returned by getElementIndex(stepIndex) */
        elementMeta: {
            elementType: string;
            elementIndex: number;
            overallIndex: number;
            elementLabel: string;
        },
        /* Values from the main (initial) assessment form */
        answers: Record<string, any>,
        /* Values from any additional/post-assessment forms (optional) */
        additionalAnswers: Record<string, any> = {},
        /* Remaining seconds on the document countdown, or null if not applicable */
        countdown: number | null = null,
        /* Action that produced this payload: "Next" | "Back" | "Finish" | "Update" */
        action: string = "Next",
        /* Optional extras (used by Chat widget to attach telemetry) */
        opts?: {
            chatExtras?: {
                dimensions_selected?: SavedSeries<SavedDimensionSelection>;
                queries?: SavedSeries<SavedSearchQuery>;
                responses_retrieved?: SavedSeries<SavedRetrievedResponses>;
                responses_selected?: SavedSeries<SavedSelectedResponse>;
            };
        }
    ): Record<string, any> {
        /* Resolve overall index (safeguard if caller forgets to pass it). */
        const overallIndex =
            typeof elementMeta.overallIndex === "number"
                ? elementMeta.overallIndex
                : this.questionnaireAmount + elementMeta.elementIndex;

        /* Document index within this.documents[]. */
        const documentIndex = elementMeta.elementIndex;

        /* ------------------ Countdown context (per document) ------------------ */

        /* Configured duration of the countdown for this document, in seconds.
         * Example: 130 for a 130-second timer. Null if countdown is not enabled. */
        const configuredSeconds =
            this.getCountdownSeconds(documentIndex) || null;

        /* Whether the worker has ever confirmed the countdown dialog on this document. */
        const countdownStartedFlag =
            typeof this.countdownsStarted?.[documentIndex] === "boolean"
                ? this.countdownsStarted[documentIndex]
                : false;

        /* Timestamp (epoch seconds) when the worker confirmed the dialog
         * and the countdown actually started on this document. */
        const countdownStartedTs =
            this.countdownStartedTimestamp?.[documentIndex] ?? null;

        /* Whether the countdown for this document has ever reached 0. */
        const countdownExpiredFlag =
            typeof this.countdownsExpired?.[documentIndex] === "boolean"
                ? this.countdownsExpired[documentIndex]
                : false;

        /* Timestamp (epoch seconds) when the countdown first hit 0 on this document. */
        const countdownExpiredTs =
            this.countdownExpiredTimestamp?.[documentIndex] ?? null;

        /* Last seen human-readable countdown string for this document (e.g., "01:58"). */
        const countdownTimeText =
            this.countdownLastText?.[documentIndex] ?? null;

        /* "Overtime" in seconds: how much the worker exceeded the configured limit.
         *  - null  → countdown not configured
         *  - 0     → finished within the time limit
         *  - > 0   → extra seconds spent beyond the limit */
        let overtime: number | null = null;
        if (configuredSeconds != null) {
            const elapsed = this.timestampsElapsed?.[overallIndex];
            if (typeof elapsed === "number") {
                overtime = Math.max(0, elapsed - configuredSeconds);
            }
        }

        const documentAnswers = {...answers};
        const pairwiseSelection = this.documentsPairwiseSelection?.[documentIndex];
        if (this.settings.modality === "pairwise" && pairwiseSelection?.includes(true)) {
            pairwiseSelection.forEach((selected, index) => {
                documentAnswers[`element_${index}_selected`] = selected;
            });
        }

        /* ---------- Core envelope (stable fields) ---------- */
        const data: Record<string, any> = {
            /* Info block: mirrors ACL/data sequencing and element identity. */
            info: {
                action,                                  /* "Next" | "Back" | "Finish" | "Update" */
                element: "document",                     /* constant discriminator */
                index: documentIndex,                    /* document index within documents[] */
                sequence: this.sequenceNumber,           /* monotonic sequence for auditing */
                try: this.tryCurrent,                    /* attempt number */
                access: this.elementsAccesses?.[overallIndex] ?? 0 /* #times this element was accessed */
            },

            /* Answers at this event. */
            answers: documentAnswers,                       /* initial assessment answers */
            ...(this.requiredVideos[documentIndex].length ? {videos_completed: [...this.completedVideos[documentIndex]]} : {}),
            additional_answers: additionalAnswers ?? {},    /* post-assessment answers (if any) */

            /* Free-form notes collected by annotators (if your flow uses them). */
            notes: this.notes?.[documentIndex] ?? [],

            /* ------------------ Countdown snapshot + telemetry ------------------ */

            /* Numeric seconds left at this event (or null if no countdown). */
            countdown,

            /* Configured duration in seconds for this document's countdown. */
            countdown_time_start: configuredSeconds,

            /* Seconds left at this event (same as "countdown"). */
            countdown_time_value: countdown,

            /* Last seen human-readable representation (e.g., "01:58") for this document. */
            countdown_time_text: countdownTimeText,

            /* When the user started the countdown on this document (epoch seconds, or null). */
            countdown_time_started: countdownStartedTs,

            /* When the countdown hit 0 on this document (epoch seconds, or null). */
            countdown_time_expired: countdownExpiredTs,

            /* Boolean flags: kept for compatibility / quick checks. */
            countdowns_started: countdownStartedFlag,
            countdowns_expired: countdownExpiredFlag,

            /* Seconds beyond the allowed limit, or null if no countdown. */
            overtime,

            /* ------------------ Generic timing & access ------------------ */
            timestamps_start: this.timestampsStart?.[overallIndex] ?? [],
            timestamps_end: this.timestampsEnd?.[overallIndex] ?? [],
            timestamps_elapsed: this.timestampsElapsed?.[overallIndex] ?? 0,

            /* Redundant numeric access count (kept for backward compatibility). */
            accesses: this.elementsAccesses?.[overallIndex] ?? 0
        };

        /* Attach chat/search telemetry (either from opts or from internal state). */
        if (opts?.chatExtras) {
            const x = opts.chatExtras;
            if (x.dimensions_selected) data["dimensions_selected"] = x.dimensions_selected;     /* { data, amount } */
            if (x.queries) data["queries"] = x.queries;                                         /* { data, amount } */
            if (x.responses_retrieved) data["responses_retrieved"] = x.responses_retrieved;     /* { data, amount, groups? } */
            if (x.responses_selected) data["responses_selected"] = x.responses_selected;         /* { data, amount } */
        } else {
            const dimensionsSelected = this.dimensionsSelectedValues?.[documentIndex];
            if (dimensionsSelected) data["dimensions_selected"] = dimensionsSelected;

            const queries = this.searchEngineQueries?.[documentIndex];
            if (queries) data["queries"] = queries;

            const responsesRetrieved = this.searchEngineRetrievedResponses?.[documentIndex];
            if (responsesRetrieved) data["responses_retrieved"] = responsesRetrieved;

            const responsesSelected = this.searchEngineSelectedResponses?.[documentIndex];
            if (responsesSelected) data["responses_selected"] = responsesSelected;
        }

        /* Return a plain JSON-serialisable object ready for persistence. */
        return data;
    }


    public buildQualityChecksPayload(qualityChecks) {
        let checks = {};
        checks["info"] = {
            try: this.tryCurrent,
            sequence: this.sequenceNumber,
            element: "checks",
        };
        checks["checks"] = qualityChecks;
        return checks;
    }

    public buildCommentPayload(comment) {
        let data = {};
        data["info"] = {
            try: this.tryCurrent,
            sequence: this.sequenceNumber,
            element: "comment",
        };
        data["comment"] = comment;
        this.sequenceNumber = this.sequenceNumber + 1;
        return data;
    }

    public hasCountdown(documentIndex: number): boolean {
        return this.getCountdownSeconds(documentIndex) > 0;
    }

    public isCountdownExpired(documentIndex: number): boolean {
        return this.hasCountdown(documentIndex) && this.countdownsExpired[documentIndex] === true;
    }

    public isAssessmentLocked(documentIndex: number): boolean {
        return this.settings.countdown_behavior === 'disable_forms' && this.isCountdownExpired(documentIndex);
    }

    public getCountdownSeconds(documentIndex: number): number {
        if (!this.settings.countdownEnabled) return 0;

        /* Use the initial duration, even when the remaining time on a resumed document is zero. */
        const seconds = Number(this.documentsStartCountdownTime?.[documentIndex] ?? this.settings.countdownTime);
        return Number.isFinite(seconds) && seconds > 0 ? seconds : 0;
    }

}
