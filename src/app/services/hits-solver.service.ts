import {HttpClient} from '@angular/common/http';
import {HttpHeaders} from '@angular/common/http';
import {Injectable} from '@angular/core';
import {filter, Observable, repeat, switchMap, take, timeout} from 'rxjs';
import {HitResponse} from '../models/solver/hit-response';
import {HitRequest} from '../models/solver/hit-request';
import {HitSolution} from '../models/solver/hit-solution';
import {HitSolutionStatus} from '../models/solver/hit-solution-status';
import type {Hit, HitDocument} from '../models/skeleton/hit';

@Injectable({
    providedIn: 'root'
})

export class HitsSolverService {

    solverEndPoint: string;
    selectedRunner: string;
    runners: Array<string>
    client: HttpClient;

    constructor(client: HttpClient) {
        this.client = client;
    }

    getSolverConfiguration(config): Observable<{runners: string[]}> {
        this.solverEndPoint = config.environment.hit_solver_endpoint
        return this.client.get<{runners: string[]}>(this.solverEndPoint);
    }

    setRunners(response) {
        this.runners = response.runners;
        this.setRunner(0)
    }

    setRunner(idx: number) {
        this.selectedRunner = this.runners[idx];
    }

    getRunner() {
        this.selectedRunner;
    }

    getRunnerParameters(): Observable<JSON> {
        let url = `${this.solverEndPoint}${this.selectedRunner}`;
        return this.client.get<JSON>(url)
    }

    validateDocuments(docs: unknown): {documents: HitDocument[]; idAttribute: string} {
        if (!Array.isArray(docs) || docs.length === 0) {
            throw new Error($localize`:@@solverDocumentArrayRequired:The document file must contain a nonempty JSON array.`);
        }

        for (const [index, document] of docs.entries()) {
            if (!document || typeof document !== "object" || Array.isArray(document)) {
                const position = index + 1;
                throw new Error($localize`:@@solverInvalidDocument:Document ${position}:position: must be a JSON object.`);
            }
        }

        /* Older document files may use another unique string attribute. */
        if (docs.every(document => !Object.hasOwn(document, "id"))) {
            const idAttribute = Object.keys(docs[0]).find(attribute => {
                const values = docs.map(document => document[attribute]);
                return values.every(value => typeof value === "string" && value.trim()) &&
                    new Set(values).size === docs.length;
            });
            if (idAttribute !== undefined) return {documents: docs, idAttribute};
        }

        const ids = new Set<string>();
        for (const [index, document] of docs.entries()) {
            const position = index + 1;
            if (!Object.hasOwn(document, "id")) {
                throw new Error($localize`:@@solverDocumentMissingId:Document ${position}:position: is missing the id field.`);
            }

            const id = document["id"];
            if (typeof id !== "string" || !id.trim()) {
                throw new Error($localize`:@@solverInvalidDocumentId:Document ${position}:position: needs an id that is a nonempty string.`);
            }
            if (ids.has(id)) {
                throw new Error($localize`:@@solverDuplicateDocumentId:Document ${position}:position: has a duplicate id.`);
            }
            ids.add(id);
        }
        return {documents: docs, idAttribute: "id"};
    }

    createRequest(docs: HitDocument[], min_item_rep: number, min_item_quality_level: number, categories: Array<string>, worker_assignment: Record<string, number>, num_workers: number): HitRequest {
        let req = new HitRequest(min_item_rep, min_item_quality_level)
        categories.forEach(category => {
            req.addCategory(category, worker_assignment[category])
        })
        const {documents, idAttribute} = this.validateDocuments(docs);
        req.addItems(documents, idAttribute)
        req.createProperties()
        req.addWorkers(num_workers)

        return req
    }

    submitRequest(req: HitRequest): Observable<HitResponse> {
        let head = new HttpHeaders(
            {
                'Content-Type': 'application/json',
                'Accept': '*/*'
            });
        let url = `${this.solverEndPoint}${this.selectedRunner}`
        return this.client.post<HitResponse>(url, req,
            {headers: head});
    }

    solve(req: HitRequest): Observable<HitSolution> {
        return this.submitRequest(req).pipe(
            switchMap(response => {
                const taskId = response?.task_id;
                if (typeof taskId !== "string" || !taskId || response.url !== `/running/${encodeURIComponent(taskId)}`) {
                    throw new Error($localize`:@@solverInvalidRequestStatus:The solver returned an invalid request status.`);
                }

                return this.client.get<HitSolutionStatus>(`${this.solverEndPoint}${response.url}`).pipe(
                    repeat({delay: 2000}),
                    filter(status => {
                        if (typeof status?.finished !== "boolean") {
                            throw new Error($localize`:@@solverMissingRequestStatus:The solver could not report the status of this request.`);
                        }
                        return status.finished;
                    }),
                    take(1),
                    switchMap(() => this.client.get<HitSolution>(`${this.solverEndPoint}/solution/${encodeURIComponent(taskId)}`))
                );
            }),
            timeout({first: 120_000})
        );
    }

    generateToken(length: number) {
        let token = ""
        let characters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
        for (let i = 0; i < length; i++) {
            token += characters.charAt(Math.floor(Math.random() * characters.length))
        }
        return token
    }

    addToken(length: number, tokens: Set<string>) {
        let token = this.generateToken(length);
        while (tokens.has(token)) token = this.generateToken(length);
        tokens.add(token);
        return token;
    }

    createHits(response: HitSolution, docs: HitDocument[], request: HitRequest): Hit[] {
        const assignments = response?.solution?.Workers;
        if (!Array.isArray(assignments) || assignments.length !== request.workers.length) {
            throw new Error($localize`:@@solverUnexpectedHitCount:The solver returned an unexpected number of HITs.`);
        }
        if (response.cost?.violations !== 0) {
            throw new Error($localize`:@@solverUnsatisfiedConstraints:The solver returned an allocation with unsatisfied constraints.`);
        }

        const workerIds = new Set(request.workers.map(worker => worker.id));
        for (const assignment of assignments) {
            if (!workerIds.delete(assignment?.Id)) {
                throw new Error($localize`:@@solverInvalidWorkerAssignment:The solver returned an unknown or duplicate worker assignment.`);
            }
        }

        const {documents, idAttribute} = this.validateDocuments(docs);
        const docsById = new Map(documents.map(doc => [doc[idAttribute] as string, doc]));

        const hitSize = request.categories[0].levels.length * request.categories[0].worker_assignments;
        const repetitions = new Map<string, number>();
        const tokens = new Set<string>();
        const hits = assignments.map((assignment, index) => {
            const ids = assignment?.Assignments;
            if (!Array.isArray(ids) || ids.length !== hitSize) {
                throw new Error($localize`:@@solverInvalidDocumentCount:The solver returned a HIT with an incorrect number of documents.`);
            }

            if (new Set(ids).size !== ids.length) {
                throw new Error($localize`:@@solverDuplicateHitDocuments:The solver returned a HIT with duplicate documents.`);
            }

            const documents = ids.map(id => {
                const document = docsById.get(id);
                if (!document) throw new Error($localize`:@@solverUnknownDocument:The solver returned an unknown document.`);
                repetitions.set(id, (repetitions.get(id) ?? 0) + 1);
                return document;
            });

            for (const category of request.categories) {
                const counts = new Map<unknown, number>();
                for (const document of documents) {
                    const value = document[category.id];
                    counts.set(value, (counts.get(value) ?? 0) + 1);
                }
                if (counts.size !== category.levels.length ||
                    category.levels.some(level => counts.get(level) !== category.worker_assignments)) {
                    throw new Error($localize`:@@solverUnmetCategoryQuotas:The solver returned a HIT that does not meet the category quotas.`);
                }
            }

            return {
                documents_number: documents.length,
                documents,
                unit_id: `unit_${index}`,
                token_input: this.addToken(11, tokens),
                token_output: this.addToken(11, tokens)
            };
        });

        if ([...docsById.keys()].some(id => (repetitions.get(id) ?? 0) < request.min_item_repetitions)) {
            throw new Error($localize`:@@solverUnmetDocumentRepetitions:The solver returned fewer repetitions than requested for some documents.`);
        }
        return hits;
    }
}
