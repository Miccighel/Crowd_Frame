import {Injectable} from '@angular/core';
import {Sha256Js} from '@smithy/core/checksum';
import {SignatureV4} from '@smithy/signature-v4';
import {ConfigService} from '../config.service';
import type {SavedDataRecord} from '../../models/skeleton/data-record';
import type {Hit} from '../../models/skeleton/hit';
import type {TaskSettingsConfig} from '../../models/skeleton/task-settings';
import type {SearchEngineConfig} from '../../models/search-engine/search-engine-settings';
import type {BaseInstructionConfig} from '../../models/skeleton/instructions/base-instruction';
import type {QuestionnaireConfig} from '../../models/skeleton/questionnaires/questionnaire';
import type {DimensionConfig} from '../../models/skeleton/dimension';
import type {WorkerParticipationData, WorkerUrlParameters} from '../../models/worker/worker';

type Payload = Record<string, any>;

interface WorkerParticipationAcl extends WorkerParticipationData {
    identifier: string;
    unit_id: string;
    token_input: string;
    try_current: string;
}

export type WorkerParticipation =
    | {state: 'blocked'; status: string; time_expiration_nearest?: string}
    | {state: 'active' | 'retry' | 'paid' | 'failed'; acl: WorkerParticipationAcl; allowed: number; sequence: number};

export interface WorkerSetup {
    hit: Omit<Hit, 'token_output'>;
    task_settings: TaskSettingsConfig;
    general_instructions: BaseInstructionConfig[];
    search_engine_settings: SearchEngineConfig | null;
    questionnaires: QuestionnaireConfig[];
    evaluation_instructions: object;
    dimensions: DimensionConfig[];
}

export class ParticipationError extends Error {
    constructor(readonly code: string) {
        super(code);
    }
}

@Injectable({providedIn: 'root'})
export class WorkerParticipationService {
    private readonly client = this.randomCode();
    private code?: string;
    private ready = false;
    private pending = Promise.resolve();
    private writeError?: unknown;

    constructor(private readonly config: ConfigService) {
    }

    get enabled(): boolean {
        return !!this.config.environment.worker_resume_endpoint;
    }

    get available(): boolean {
        return this.ready;
    }

    personalLink(): string {
        const url = new URL(window.location.href);
        /* S3 REST URLs need the object key even if the router shows the batch directory. */
        if (/\.s3[.-][^.]+\.amazonaws\.com$/i.test(url.hostname) && url.pathname.endsWith('/')) {
            url.pathname += 'index.html';
        }
        url.search = '';
        url.hash = 'resume=' + this.code;
        return url.href;
    }

    async open(params: WorkerUrlParameters): Promise<WorkerParticipation> {
        this.ready = false;
        if (!window.isSecureContext) throw new ParticipationError('secure_connection');

        const url = new URL(window.location.href);
        const fragment = new URLSearchParams(url.hash.slice(1)).get('resume');
        const key = 'CrowdFrameWorker:' + this.config.environment.worker_resume_endpoint;
        const identifier = params['identifier'] ?? null;
        let saved: {code: string; identifier: string | null; pending: boolean} | null = null;
        try {
            saved = JSON.parse(sessionStorage.getItem(key) ?? 'null');
        } catch { /* Storage may be disabled. The personal link still works. */ }
        const existing = saved?.identifier === identifier && /^[a-f0-9]{64}$/.test(saved.code) ? saved : null;
        this.code = fragment ?? existing?.code ?? this.randomCode();
        if (!/^[a-f0-9]{64}$/.test(this.code)) throw new ParticipationError('invalid_link');

        const isNew = fragment === null && (!existing || existing.pending);
        if (isNew) {
            /* Keep the code if the enrollment response is lost after saving. */
            try {
                sessionStorage.setItem(key, JSON.stringify({code: this.code, identifier, pending: true}));
            } catch { /* The copy button remains available after enrollment. */ }
        }
        const view = await this.request<WorkerParticipation>(isNew ? 'start' : 'open', isNew ? {params} : {});
        this.ready = view.state !== 'blocked';
        if (this.ready) {
            try {
                sessionStorage.setItem(key, JSON.stringify({code: this.code, identifier, pending: false}));
                if (fragment !== null) {
                    url.hash = '';
                    window.history.replaceState(window.history.state, '', url);
                }
            } catch { /* Retain the fragment when storage is disabled. */ }
        }
        return view;
    }

    setup(): Promise<WorkerSetup> {
        return this.request('setup', {});
    }

    async assignedHit(): Promise<Hit> {
        const hit = await this.request<Omit<Hit, 'token_output'>>('hit', {});
        return {...hit, token_output: ''};
    }

    completionToken(): Promise<{token_output: string; prolific_completion_code?: string}> {
        return this.request('completion_token', {});
    }

    async records(unitId: string): Promise<SavedDataRecord[]> {
        const records: SavedDataRecord[] = [];
        let after: string | null = null;
        do {
            const page = await this.request<{records: SavedDataRecord<string>[]; after: string | null}>('records', {after});
            for (const record of page.records) {
                records.push({...record, data: JSON.parse(record.data), unit_id: unitId});
            }
            after = page.after;
        } while (after);
        return records;
    }

    write(operation: 'save' | 'snapshot' | 'retry' | 'comment', args: Payload): Promise<WorkerParticipation> {
        /* Serialize countdown, progress and outcome writes from this tab. */
        const payload = JSON.stringify({operation, code: this.code, client: this.client, ...args});
        const result = this.pending.then(() => {
            if (this.writeError) throw this.writeError;
            return this.send<WorkerParticipation>(payload);
        });
        this.pending = result.then(() => undefined, error => {
            /* A failed optional comment can be retried without reopening the task. */
            if (operation === 'save' || operation === 'retry') this.writeError = error;
        });
        return result;
    }

    private request<T>(operation: string, args: Payload): Promise<T> {
        return this.send<T>(
            JSON.stringify({operation, code: this.code, client: this.client, ...args}),
            operation === 'start' ? 12 : 3
        );
    }

    private async send<T>(body: string, retries = 3): Promise<T> {
        const env = this.config.environment;
        if (env.aws_credentials_context !== 'worker' || !env.aws_credentials) {
            throw new ParticipationError('unavailable');
        }
        const url = new URL(env.worker_resume_endpoint);
        if (url.protocol !== 'https:' || url.username || url.password || url.search || url.hash) {
            throw new ParticipationError('unavailable');
        }
        const signer = new SignatureV4({
            region: env.region, service: 'execute-api', credentials: env.aws_credentials, sha256: Sha256Js
        });
        for (let attempt = 0; ; attempt++) {
            const {headers} = await signer.sign({
                method: 'POST', protocol: url.protocol, hostname: url.hostname, path: url.pathname, body,
                headers: {host: url.host, 'content-type': 'application/json'}
            });
            delete headers['host'];
            const response = await fetch(url, {
                method: 'POST', headers, body, cache: 'no-store', redirect: 'error', referrerPolicy: 'no-referrer'
            });
            const result = await response.json();
            if (response.ok) return result as T;
            if (result.error !== 'retry_request' || attempt >= retries) {
                throw new ParticipationError(result.error ?? 'unavailable');
            }
            const delay = Math.min(80 * 2 ** attempt, 1200);
            await new Promise(resolve => setTimeout(resolve, delay * (0.5 + Math.random())));
        }
    }

    private randomCode(): string {
        return Array.from(crypto.getRandomValues(new Uint8Array(32)), byte => byte.toString(16).padStart(2, '0')).join('');
    }
}
