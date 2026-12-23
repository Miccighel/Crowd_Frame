/* Core */
import {Component, Input, OnDestroy, OnInit, ViewChild, ChangeDetectionStrategy} from '@angular/core';
import {AbstractControl, UntypedFormControl, UntypedFormGroup} from '@angular/forms';
/* Material Design */
import {MatStepper} from '@angular/material/stepper';
/* Services */
import {SectionService} from '../../../../../services/section.service';
/* Models */
import {Task} from '../../../../../models/skeleton/task';
import {Worker} from '../../../../../models/worker/worker';
import {Dimension} from '../../../../../models/skeleton/dimension';
import type {SearchResultsEvent, SearchSelectionEvent, SearchVisitedResponse} from '../../../../../models/search-engine/search-engine-events';
import {Document} from '../../../../../../../data/build/skeleton/document';

@Component({
    selector: 'app-search-engine',
    templateUrl: './search-engine.component.html',
    styleUrls: ['./search-engine.component.scss'],
    changeDetection: ChangeDetectionStrategy.Eager,
    standalone: false
})
export class SearchEngineComponent implements OnInit, OnDestroy {

    @Input() worker: Worker;
    @Input() documentIndex: number;
    @Input() dimensionIndex: number;
    @Input() assessmentForm: UntypedFormGroup;
    @Input() controlSuffix = '';
    @Input() resultsRetrievedForms: Array<Array<Object>>;

    /* #################### LOCAL ATTRIBUTES #################### */

    task: Task;
    dimension: Dimension;
    urlControl: UntypedFormControl | null;
    @ViewChild('stepper') stepper: MatStepper;

    private readonly urlValidator = (control: AbstractControl) => this.validateSearchEngineUrl(control);

    constructor(sectionService: SectionService) {
        this.task = sectionService.task;
    }

    ngOnInit() {
        this.dimension = this.task.dimensions[this.dimensionIndex];
        this.urlControl = this.assessmentForm.get(`${this.dimension.name}_url${this.controlSuffix}`) as UntypedFormControl | null;
        this.urlControl?.addValidators(this.urlValidator);
        this.urlControl?.updateValueAndValidity({emitEvent: false});
    }

    ngOnDestroy() {
        this.urlControl?.removeValidators(this.urlValidator);
        this.urlControl?.updateValueAndValidity({emitEvent: false});
    }

    /*
     * Validates the worker URL each time the user types/pastes or selects a result.
     * If the URL isn't among the results retrieved by the search engine for the current dimension,
     * an <invalidSearchEngineUrl> error is raised.
     * IMPORTANT: return null => field is valid.
     */
    public validateSearchEngineUrl(workerUrlFormControl: AbstractControl) {
        /* If the stepper is initialized, the task is started */
        if (this.stepper) {
            const idx = this.stepper?.selectedIndex ?? 0;
            if (idx >= this.task.questionnaireAmountStart &&
                idx < this.task.questionnaireAmountStart + this.task.documentsAmount) {
                /* If the worker has interacted with a dimension */
                if (this.task.currentDimension) {
                    const currentDocument = this.stepper.selectedIndex - this.task.questionnaireAmountStart;
                    /* If there are data for the current document */
                    if (this.task.searchEngineRetrievedResponses[currentDocument]) {
                        const retrievedResponses = this.task.searchEngineRetrievedResponses[currentDocument];
                        if (retrievedResponses.hasOwnProperty('data')) {
                            /* The current set of responses is the last one */
                            const currentSet = retrievedResponses['data'].length - 1;
                            const currentResponses = retrievedResponses['data'][currentSet]['response'];
                            const currentDimension = retrievedResponses['data'][currentSet]['dimension'];
                            /* Scan responses */
                            for (let index = 0; index < currentResponses.length; index++) {
                                /* If a URL matches for the current dimension the validation is successful */
                                if (workerUrlFormControl.value == currentResponses[index].url &&
                                    this.task.currentDimension == currentDimension) {
                                    return null;
                                }
                            }
                            /* No matching url found -> raise error */
                            return {invalidSearchEngineUrl: 'Select (or copy & paste) one of the URLs shown above.'};
                        }
                        return null;
                    }
                    return null;
                }
                return null;
            }
            return null;
        }
        return null;
    }

    public handleSearchEngineRetrievedResponse(retrievedResponseData: SearchResultsEvent, documentCurrent: Document, dimension: Dimension) {
        this.task.storeSearchEngineRetrievedResponse(retrievedResponseData, documentCurrent, dimension);
    }

    public handleSearchEngineSelectedResponse(selection: SearchSelectionEvent, document: Document, dimension: Dimension) {
        if (!this.urlControl?.enabled) return;
        this.task.storeSearchEngineSelectedResponse(selection.response, document, dimension, selection.queryIndex);
        this.urlControl.setValue(selection.response.url);
    }

    public handleSearchEngineVisitedResponse(visitedResponseData: SearchVisitedResponse, document: Document, dimension: Dimension) {
        this.task.storeSearchEngineVisitedResponse(visitedResponseData, document, dimension);
    }
}
