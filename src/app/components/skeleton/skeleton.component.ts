/// <reference types="@angular/localize" />

/* Angular Core Modules */
import {
    ChangeDetectionStrategy,
    ChangeDetectorRef,
    Component,
    ElementRef,
    OnDestroy,
    OnInit,
    QueryList,
    ViewChild,
    ViewChildren,
    ViewEncapsulation
} from "@angular/core";
import {UntypedFormBuilder, UntypedFormGroup} from "@angular/forms";
import {HttpClient} from "@angular/common/http";

/* Angular Material Components */
import {MatFormField} from "@angular/material/form-field";
import {MatStepper} from "@angular/material/stepper";
import {MatSnackBar} from "@angular/material/snack-bar";

/* RxJS Modules */
import {of, Subject} from "rxjs";
import {catchError, tap, takeUntil} from "rxjs/operators";

/* Services */
import {ConfigService} from "../../services/config.service";
import {S3Service} from "../../services/aws/s3.service";
import {DeviceDetectorService} from "ngx-device-detector";
import {ActionLogger} from "../../services/action-logger.service";
import {SectionService} from "../../services/section.service";
import {StatusCodes} from "../../services/section.service";
import {DynamoDBService} from "../../services/aws/dynamodb.service";
import {ParticipationError, WorkerParticipation, WorkerParticipationService, type WorkerSetup} from "../../services/aws/worker-participation.service";
import {UtilsService} from "../../services/utils.service";
import {DebugService} from "../../services/debug.service";
import {LocalStorageService} from "../../services/local-storage.service";
import {NgxUiLoaderService} from "ngx-ui-loader";

/* Models */
import {Task} from "../../models/skeleton/task";
import {TaskSettings} from "../../models/skeleton/task-settings";
import {SearchEngineSettings} from "../../models/search-engine/search-engine-settings";
import {DataRecord, type SavedDataRecord} from "../../models/skeleton/data-record";
import {Worker, type WorkerUrlParameters} from "../../models/worker/worker";
import {WorkerSettings, type WorkerSettingsConfig} from "../../models/worker/worker-settings";
import {GoldChecker} from "../../../../data/build/skeleton/goldChecker";

/* Custom Components */
import {type CommentState, OutcomeSectionComponent} from "./outcome/outcome-section.component";
import {DocumentComponent} from "./document/document.component";
import {QuestionnaireComponent} from "./questionnaire/questionnaire.component";

/* Base Component */
import {BaseComponent} from "../base/base.component";

/* Animations */
import {fadeIn} from "../chatbot/animations";
import {Title} from "@angular/platform-browser";

/* Component HTML Tag definition */
@Component({
    selector: "app-skeleton",
    templateUrl: "./skeleton.component.html",
    styleUrls: ["./skeleton.component.scss"],
    animations: [fadeIn],
    changeDetection: ChangeDetectionStrategy.OnPush,
    encapsulation: ViewEncapsulation.None,
    standalone: false
})
export class SkeletonComponent implements OnInit, OnDestroy {

    /* #################### SERVICES & CORE STUFF #################### */

    /* Change detector to manually intercept changes on DOM */
    changeDetector: ChangeDetectorRef;

    /* Service to provide an environment-based configuration */
    configService: ConfigService;
    /* Service which wraps the interaction with S3 */
    S3Service: S3Service;
    dynamoDBService: DynamoDBService;
    /* Service to detect user's device */
    deviceDetectorService: DeviceDetectorService;
    titleService: Title;
    /* Service to log to the server */
    actionLogger: ActionLogger | null;
    /* Service to track current section */
    sectionService: SectionService;
    utilsService: UtilsService;
    localStorageService: LocalStorageService;
    debugService: DebugService;

    /* HTTP client and headers */
    client: HttpClient;

    /* Angular Reactive Form builder (see https://angular.io/guide/reactive-forms) */
    formBuilder: UntypedFormBuilder;

    /* Snackbar reference */
    snackBar: MatSnackBar;

    /* Single global loader controller (host lives in BaseComponent) */
    ngx: NgxUiLoaderService;

    /* Single global loader controller state */
    private overlayStopped = false;

    /* This is a convention often used in Angular to manage the cleanup of subscriptions. It involves a Subject that emits a value when the component is
     * about to be destroyed, typically in the ngOnDestroy lifecycle hook. */
    private unsubscribe$ = new Subject<void>();

    /* #################### LOCAL ATTRIBUTES #################### */

    /* Object to encapsulate all task-related information */
    task: Task;
    /* Object to encapsulate all worker-related information */
    worker: Worker;
    /* Check to understand if the generator or the skeleton should be loader */
    generator: boolean;
    participationError?: {message: string; reload: boolean};

    navigationPending = false;
    prolificCompletionCode?: string;
    commentState: CommentState = 'idle';
    private readonly reachedSteps = new Set<number>();
    private stepperEvents?: AbortController;
    private stepperHost?: HTMLElement;
    private _stepper?: MatStepper;

    @ViewChild('stepper', {read: ElementRef})
    set stepperElement(ref: ElementRef<HTMLElement> | undefined) {
        this.stepperEvents?.abort();
        this.stepperHost = ref?.nativeElement;
        if (!ref) return;
        this.stepperEvents = new AbortController();
        const element = ref.nativeElement;
        const options = {capture: true, signal: this.stepperEvents.signal};
        const activateHeader = (event: MouseEvent | KeyboardEvent) => {
            if (!(event.target instanceof Element)) return;
            const header = event.target.closest('mat-step-header');
            if (!header) return;
            const position = Array.from(element.querySelectorAll('mat-step-header')).indexOf(header);
            if (position < 0) return;

            /* Handle activation before Material changes its selected index. */
            event.preventDefault();
            event.stopImmediatePropagation();
            this.navigateToStep(position);
        };
        element.addEventListener('click', activateHeader, options);
        element.addEventListener('keydown', event => {
            if (event.key === 'Enter' || event.key === ' ') activateHeader(event);
        }, options);
    }

    @ViewChild('stepper', {static: false})
    set stepperSetter(stepper: MatStepper | undefined) {
        this._stepper = stepper;
        if (!stepper) return;

        /* ----  RESTORE LAST POSITION  -------------------------------- */
        const last = this.worker?.getPositionCurrent() ?? 0;
        this._stepper.selectedIndex = last;
        this.sectionService.stepIndex = last;
        this.reachedSteps.add(last);

        /* Force CD so that bindings inside the newly-selected step update
           (kept with detectChanges here to sync immediately after view init) */
        this.changeDetector.detectChanges();

        /* Stop the global overlay only now: UI is actually present */
        this.stopGlobalOnNextPaint();
    }

    /* Expose a readonly getter elsewhere in the class if you still use `this.stepper` */
    get stepper(): MatStepper | undefined {
        return this._stepper;
    }

    /* Array of form references, one for each document within a Hit */
    documentsForm: Array<UntypedFormGroup>;
    documentsFormsAdditional: Array<Array<UntypedFormGroup>>;
    @ViewChildren(DocumentComponent) documentComponent: QueryList<DocumentComponent>;

    /* Array of form references, one for each questionnaire within a Hit */
    questionnairesForm: UntypedFormGroup[];
    @ViewChildren(QuestionnaireComponent) questionnaireComponent: QueryList<QuestionnaireComponent>;

    /* Search results, one array for each document within a Hit */
    resultsRetrievedForms: Array<Array<Object>>;
    @ViewChild("urlField") urlField: MatFormField;

    @ViewChild(OutcomeSectionComponent)
    set outcomeSectionSetter(cmp: OutcomeSectionComponent | undefined) {
        if (cmp) this.stopGlobalOnNextPaint();
    }

    constructor(
        private baseComponent: BaseComponent,
        changeDetector: ChangeDetectorRef,
        configService: ConfigService,
        S3Service: S3Service,
        dynamoDBService: DynamoDBService,
        deviceDetectorService: DeviceDetectorService,
        titleService: Title,
        client: HttpClient,
        formBuilder: UntypedFormBuilder,
        snackBar: MatSnackBar,
        actionLogger: ActionLogger,
        sectionService: SectionService,
        localStorageService: LocalStorageService,
        utilsService: UtilsService,
        debugService: DebugService,
        ngx: NgxUiLoaderService,
        public participation: WorkerParticipationService
    ) {
        this.changeDetector = changeDetector;
        this.configService = configService;
        this.S3Service = S3Service;
        this.dynamoDBService = dynamoDBService;
        this.actionLogger = actionLogger;
        this.sectionService = sectionService;
        this.deviceDetectorService = deviceDetectorService;
        this.titleService = titleService;
        this.utilsService = utilsService;
        this.localStorageService = localStorageService;
        this.debugService = debugService;

        this.client = client;
        this.formBuilder = formBuilder;
        this.snackBar = snackBar;

        this.generator = false;

        this.ngx = ngx; // store loader service
    }

    /* To follow the execution flow of the skeleton, the functions need to be read in order (i.e., from top to bottom). */
    ngOnInit() {
        /* Subscription is tied to component lifetime to avoid leaks. */
        this.baseComponent.initializationCompleted
            .pipe(takeUntil(this.unsubscribe$))
            .subscribe(_params => {
                this.task = this.sectionService.task;
                const urlParams = this.parseURLParams(new URL(window.location.href));
                this.startWorkerInitialization(urlParams);
            });
    }

    ngOnDestroy() {
        this.stepperEvents?.abort();
        this.unsubscribe$.next();
        this.unsubscribe$.complete();
    }

    /* ------------------------------------------------------
       Parse URL params and normalize keys.
       Preserves original behavior (identifier autodetection).
       ------------------------------------------------------ */
    private parseURLParams(url: URL): WorkerUrlParameters {
        const paramsFetched: WorkerUrlParameters = {};
        url.searchParams.forEach((value, key) => {
            if (key.toLowerCase().includes("workerid")) {
                paramsFetched["identifier"] = value;
            } else {
                key = key.replace(/(?:^|\.?)([A-Z])/g, (_x, y) => "_" + y.toLowerCase()).replace(/^_/, "");
                paramsFetched[key] = value;
            }
        });
        return paramsFetched;
    }

    /* ------------------------------------------------------
       Begin worker initialization.
       - Enrich Worker with device/navigator info.
       - Fetch external IP hints (best-effort).
       - UI unlock is deferred to finalization to prevent flicker.
       ------------------------------------------------------ */
    private startWorkerInitialization(urlParams: WorkerUrlParameters) {
        this.worker = new Worker(urlParams);
        this.worker.updateProperties('ngxdevicedetector', this.deviceDetectorService.getDeviceInfo());
        this.worker.updateProperties('navigator', window.navigator);

        this.fetchExternalData()
            .pipe(takeUntil(this.unsubscribe$))
            .subscribe({
                complete: () => void this.finalizeWorkerInitialization(urlParams).catch(error => this.showParticipationError(error))
            });
    }

    /* ------------------------------------------------------
       Fetch external IP-related info.
       - Cloudflare trace attempted first (text).
       - ipify used as fallback (JSON).
       - On total failure, a status is set but UI is not unlocked here.
       - Prevents premature UI flip during transient network issues.
       ------------------------------------------------------ */
    private fetchExternalData() {
        return this.client?.get("https://1.0.0.1/cdn-cgi/trace", {responseType: "text"})?.pipe(
            tap(cloudflareData => this.worker.updateProperties("cloudflare", cloudflareData)),
            catchError(() => this.client.get<Record<string, unknown>>("https://api64.ipify.org?format=json").pipe(
                catchError(() => of(null)),
                tap(ipifyData => {
                    if (ipifyData) this.worker.updateProperties("ipify", ipifyData);
                })
            )),
            tap(data => {
                if (!data) {
                    this.worker.setParameter("status_code", StatusCodes.IP_INFORMATION_MISSING);
                    /* Do not unlock here; allow the normal init flow to decide. */
                }
            })
        );
    }

    /* ------------------------------------------------------
       Normalize Worker IP.
       Accepts string or object with ip/ipAddress fields.
       Centralizes IP handling to avoid shape errors.
       ------------------------------------------------------ */
    private getNormalizedWorkerIp(): string | null {
        const raw = this.worker?.getIP?.();
        if (typeof raw === 'string') return raw;
        if (raw && typeof raw === 'object') {
            const anyRaw: any = raw;
            return anyRaw.ip ?? anyRaw.ipAddress ?? null;
        }
        return null;
    }

    /* Persist a unit-level ACL row (HIT slot). Optional status and timestamp flags. */
    private async writeUnitAcl(entry: any, opts?: { statusCode?: StatusCodes, updateArrivalTime?: boolean, updateRemovalTime?: boolean }) {
        if (opts?.statusCode !== undefined && opts?.statusCode !== null) {
            entry["status_code"] = opts.statusCode;
        }
        await this.dynamoDBService.insertACLRecordUnitId(
            this.configService.environment,
            entry,
            this.task?.tryCurrent ?? 0,
            opts?.updateArrivalTime ?? false,
            opts?.updateRemovalTime ?? false
        );
    }

    /*
  * Finalize worker initialization.
  * - Rehydrates or creates the worker ACL entry.
  * - Optionally assigns a HIT (FREE scan in order → recovery from abandonment → inconsistency sweep).
  * - Writes TASK_OVERBOOKING / TASK_COMPLETED_BY_OTHERS outcomes back to ACL for auditability.
  * - Uses best-effort unit claim helper; behavior is preserved, data consistency is improved.
  */
    private async finalizeWorkerInitialization(urlParams: WorkerUrlParameters) {
        if (this.participation.enabled) {
            await this.initializeParticipation(urlParams);
            return;
        }
        /* Flag to indicate if a HIT is assigned to the current worker. */
        let hitAssigned = false;
        let returningStatus: string | null = null;
        const env = this.configService.environment;

        /* Retrieve existing ACL records by IP (if any).
           FIX: normalize IP to avoid object-vs-string mismatches that caused everyone to be treated as "new". */
        const aclByIp = await this.dynamoDBService.getACLRecordIpAddress(env, this.getNormalizedWorkerIp());
        const aclItems = aclByIp?.Items ?? [];
        const usesStepper = this.task.settings.modality !== 'conversational';
        while (aclItems.length > 0) {
            const current = await this.dynamoDBService.getCurrentACLRecord(env, aclItems[0]);
            if (current) {
                aclItems[0] = current;
                break;
            }
            aclItems.shift();
        }

        /* Track whether we generated a worker id locally. */
        let workerIdGenerated = String(false);
        const workerIdentifierProvided = this.worker.identifier;

        if (aclItems.length <= 0) {
            /* -------------------------
               NEW WORKER INITIALIZATION
               ------------------------- */

            /* Ensure we have a worker identifier. */
            if (this.worker.identifier == null) {
                const generatedId = this.utilsService.randomIdentifier(14).toUpperCase();
                this.worker.setParameter("identifier", generatedId);
                this.worker.identifier = generatedId;
                workerIdGenerated = String(true);
            }

            /* Persist batch/task metadata. */
            this.worker.setParameter("task_name", env.taskName);
            this.worker.setParameter("batch_name", env.batchName);
            if (this.worker.getParameter("platform") == null) this.worker.setParameter("platform", "custom");
            this.worker.setParameter("folder", this.S3Service.getWorkerFolder(env, this.worker));
            this.worker.setParameter("access_counter", String(1));
            this.worker.setParameter("paid", String(false));
            this.worker.setParameter("generated", workerIdGenerated);
            this.worker.setParameter("in_progress", String(true));
            this.worker.setParameter("position_current", String(0));
            this.worker.setParameter("try_current", String(this.task.tryCurrent));
            this.worker.setParameter("try_left", String(this.task.settings.allowed_tries));

            /* Arrival/expiration timestamps for assessment window. */
            const timeArrival = new Date();
            const timeExpiration = new Date(timeArrival.getTime() + this.task.settings.time_assessment * 60 * 60 * 1000);
            this.worker.setParameter("time_arrival", timeArrival.toUTCString());
            this.worker.setParameter("time_expiration", timeExpiration.toUTCString());

            /* Look up most recent expiration across active entries. */
            const nearestExpiration = await this.retrieveMostRecentExpirationDate();
            this.worker.setParameter("time_expiration_nearest", nearestExpiration ?? timeExpiration.toUTCString());
            this.worker.setParameter("time_expired", String(false));

            /* Persist network/user agent hints. */
            const ipStr = this.getNormalizedWorkerIp();
            this.worker.setParameter("ip_address", ipStr ?? String(false));
            const rawIp = this.worker?.getIP?.();
            const ipSource = (rawIp && typeof rawIp === 'object') ? rawIp.source ?? null : null;
            if (ipSource != null) this.worker.setParameter("ip_source", ipSource);
            this.worker.setParameter("user_agent", this.worker.getUAG()["uag"]);
            this.worker.setParameter("user_agent_source", this.worker.getUAG()["source"]);

        } else {
            /* -----------------------------
               RETURNING/EXISTING WORKER FLOW
               ----------------------------- */

            const aclEntry = aclItems[0];

            const attempt = Number(aclEntry['try_current']);
            if (Number.isInteger(attempt) && attempt > 0) this.task.tryCurrent = attempt;

            /* Refresh nearest expiration across active unpaid entries. */
            const nearestExpiration = await this.retrieveMostRecentExpirationDate();
            this.worker.setParameter("time_expiration_nearest", nearestExpiration ?? String(false));

            if (/true/i.test(aclEntry["paid"]) == true) {
                /* Already paid worker → mark as completed and write status. */
                this.sectionService.taskAlreadyCompleted = true;
                /* An IP match alone does not identify the participant who completed this HIT. */
                if (workerIdentifierProvided && workerIdentifierProvided === aclEntry['identifier'] && aclEntry['unit_id']) {
                    this.task.unitId = aclEntry['unit_id'];
                    this.task.tokenInput = aclEntry['token_input'];
                    this.task.tokenOutput = aclEntry['token_output'];
                }
                Object.entries(aclEntry).forEach(([k, v]) => this.worker.setParameter(k, v));
                this.worker.setParameter('identifiers_provided', this.worker.storeIdentifiersProvided(workerIdentifierProvided, aclEntry['identifiers_provided']));
                await this.dynamoDBService.updateWorkerAcl(env, this.worker, StatusCodes.TASK_ALREADY_COMPLETED);

            } else {
                /* Not paid yet → check validity window and progress state. */
                Object.entries(aclEntry).forEach(([k, v]) => this.worker.setParameter(k, v));

                const timeArrivalMs = Date.parse(aclEntry["time_arrival"] ?? "");
                const nowMs = Date.now();
                const hoursElapsed = Math.abs(nowMs - (Number.isFinite(timeArrivalMs) ? timeArrivalMs : nowMs)) / 36e5;

                const savedStatus = String(aclEntry['status_code'] ?? '');
                const inProgress = /true/i.test(aclEntry['in_progress']);
                const expiredTime = inProgress && hoursElapsed > this.task.settings.time_assessment;
                const exhaustedTries = this.task.tryCurrent > this.task.settings.allowed_tries ||
                    savedStatus === StatusCodes.TASK_FAILED_NO_TRIES;

                if (expiredTime || exhaustedTries || !inProgress) {
                    const noTries = exhaustedTries || (!inProgress && parseInt(aclEntry['try_left']) < 1);
                    const status = expiredTime ? StatusCodes.TASK_TIME_EXPIRED :
                        noTries ? StatusCodes.TASK_FAILED_NO_TRIES : StatusCodes.WORKER_RETURNING_BLOCK;

                    this.worker.setParameter('in_progress', String(false));
                    this.worker.setParameter('time_removal', new Date().toUTCString());
                    this.sectionService.taskFailed = true;
                    this.worker.setParameter('identifiers_provided', this.worker.storeIdentifiersProvided(workerIdentifierProvided, aclEntry['identifiers_provided']));
                    await this.dynamoDBService.updateWorkerAcl(env, this.worker, status);
                } else {
                    /* Valid, in-progress slot retained by this worker. */
                    this.worker.identifier = this.worker.getParameter("identifier");
                    this.worker.setParameter("access_counter", (parseInt(String(this.worker.getParameter("access_counter"))) + 1).toString());
                    this.worker.setParameter('identifiers_provided', this.worker.storeIdentifiersProvided(workerIdentifierProvided, aclEntry['identifiers_provided']));
                    returningStatus = savedStatus;
                    hitAssigned = true;
                }
            }
        }

        /* --------------------------------------
           Continue only if we’re not already done
           -------------------------------------- */
        if (!this.sectionService.taskAlreadyCompleted && !this.sectionService.taskFailed) {

            /* Load per-batch worker settings from S3. */
            this.worker.settings = new WorkerSettings(await this.S3Service.downloadWorkers(env));

            /* Init logger only if enabled. */
            if (this.task.settings.logger_enable)
                this.initializeLogger(
                    this.worker.identifier,
                    env.taskName,
                    env.batchName,
                    env.region,
                    this.client,
                    env.log_on_console
                );
            else
                this.actionLogger = null;

            /* Run allowlist/denylist checks, then assign a HIT if needed. */
            await this.performWorkerStatusCheck().then(async (taskAllowed) => {
                this.sectionService.taskAllowed = taskAllowed;

                const hitCompletedOrInProgress: Record<string, boolean> = {};

                if (taskAllowed) {
                    if (!hitAssigned) {
                        /* ------------------------------------------------------
                           Try to claim an unassigned HIT first (SEQUENTIAL SCAN)
                           Policy:
                            - Completed (paid=true)  → skip.
                            - Active (in_progress=true & paid=false) → skip (move to next).
                            - First FREE (not completed & not active) → attempt claim.
                           This continues "until exhaustion".
                           ------------------------------------------------------ */
                        const hits = await this.S3Service.downloadHits(env);

                        if ((aclItems?.length ?? 0) <= 0) {

                            /* Helper to evaluate unit status from ACL rows. */
                            const evalUnitStatus = (items: any[]) => {
                                const paid = items.some(it => String(it?.['paid']).toLowerCase() === 'true');
                                const activeUnpaid = items.some(it =>
                                    String(it?.['in_progress']).toLowerCase() === 'true' &&
                                    String(it?.['paid']).toLowerCase() !== 'true'
                                );
                                const free = !paid && !activeUnpaid;
                                return {paid, activeUnpaid, free};
                            };

                            const ipStr = this.getNormalizedWorkerIp();

                            for (let idx = 0; idx < hits.length && !hitAssigned; idx++) {
                                const hit = hits[idx];

                                /* Read current ACL state for this unit. */
                                const page = await this.dynamoDBService.getACLRecordUnitId(env, hit.unit_id);
                                const items = page?.Items ?? [];
                                const {paid, activeUnpaid, free} = evalUnitStatus(items);

                                /* Bookkeeping for final summary (optional). */
                                hitCompletedOrInProgress[hit.unit_id] = paid || activeUnpaid;

                                if (paid) {
                                    /* Completed → not assignable; continue scanning. */
                                    continue;
                                }

                                if (activeUnpaid) {
                                    /* Active holder → skip to the next unit (desired behavior). */
                                    continue;
                                }

                                if (free) {
                                    /* Attempt claim using existing service (post-verify yields on race).
                                       Enrich with minimal metadata required by the downloader. */
                                    const unitEntry: any = {
                                        unit_id: hit.unit_id,
                                        token_input: hit.token_input,
                                        token_output: hit.token_output,
                                        identifier: this.worker.identifier,
                                        ip_address: ipStr ?? String(false),
                                        in_progress: String(true),
                                        paid: String(false),
                                        time_arrival: new Date().toUTCString(),
                                        task_name: env.taskName,
                                        batch_name: env.batchName,
                                        user_agent: this.worker.getUAG()['uag']
                                    };

                                    const {claimed} = await this.dynamoDBService.claimUnitIfUnassigned(env, unitEntry);

                                    if (claimed) {
                                        /* Store unit metadata on worker and write status. */
                                        this.worker.setParameter("unit_id", hit.unit_id);
                                        this.worker.setParameter("token_input", hit.token_input);
                                        this.worker.setParameter("token_output", hit.token_output);

                                        /* Also enforce minimal metadata on the worker ACL row */
                                        await this.dynamoDBService.updateWorkerAcl(
                                            env,
                                            this.worker,
                                            StatusCodes.TASK_HIT_ASSIGNED,
                                            {
                                                task_name: env.taskName,
                                                batch_name: env.batchName,
                                                user_agent: this.worker.getUAG()['uag']
                                            }
                                        );

                                        hitAssigned = true;
                                        break;
                                    } else {
                                        /* Lost the race (unit became active during claim) → keep scanning. */
                                        hitCompletedOrInProgress[hit.unit_id] = true;
                                    }
                                }
                            }

                            /* ----------------------------
                               Recovery: expired/abandoned
                               ---------------------------- */
                            if (!hitAssigned) {
                                const myIp = this.getNormalizedWorkerIp();
                                let wholeEntries = await this.retrieveAllACLEntries();

                                for (const aclEntry of wholeEntries) {
                                    if ((aclEntry["ip_address"] ?? null) !== (myIp ?? null)) {
                                        /* A slot can be recovered if it elapsed or tries are almost gone. */
                                        const timeArrival = Date.parse(aclEntry["time_arrival"] ?? "");
                                        const hoursElapsed = Math.abs(Date.now() - (Number.isFinite(timeArrival) ? timeArrival : Date.now())) / 36e5;

                                        if ((/true/i.test(aclEntry["paid"]) == false && /true/i.test(aclEntry["in_progress"]) == true && hoursElapsed >= this.task.settings.time_assessment) ||
                                            (/true/i.test(aclEntry["paid"]) == false && /true/i.test(aclEntry["in_progress"]) == true && parseInt(aclEntry["try_left"]) <= 1)) {

                                            hitAssigned = true;

                                            /* Close the abandoned entry. */
                                            aclEntry["time_expired"] = String(true);
                                            aclEntry["in_progress"] = String(false);
                                            await this.writeUnitAcl(aclEntry, {updateRemovalTime: true});

                                            /* Assign slot to current worker (ensure metadata present). */
                                            this.worker.setParameter("token_input", aclEntry["token_input"]);
                                            this.worker.setParameter("token_output", aclEntry["token_output"]);
                                            this.worker.setParameter("unit_id", aclEntry["unit_id"]);
                                            this.worker.setParameter("time_arrival", new Date().toUTCString());

                                            await this.dynamoDBService.updateWorkerAcl(
                                                env,
                                                this.worker,
                                                StatusCodes.TASK_HIT_ASSIGNED,
                                                {
                                                    task_name: env.taskName,
                                                    batch_name: env.batchName,
                                                    user_agent: this.worker.getUAG()['uag']
                                                }
                                            );
                                        }
                                    }
                                    if (hitAssigned) break;
                                }

                                /* ----------------------------------------------
                                   Sweep for inconsistent (no active holder) units
                                   ---------------------------------------------- */
                                if (!hitAssigned) {
                                    let whole = await this.retrieveAllACLEntries();
                                    for (const hit of hits) {
                                        const unitId = hit.unit_id;
                                        let mostRecent: any = null;
                                        for (const aclEntry of whole) {
                                            if ((/true/i.test(aclEntry["paid"]) == false && /true/i.test(aclEntry["in_progress"]) == false) &&
                                                unitId == aclEntry['unit_id']) {
                                                mostRecent = aclEntry;
                                            }
                                        }
                                        if (mostRecent) {
                                            hitAssigned = true;

                                            this.worker.setParameter("token_input", mostRecent["token_input"]);
                                            this.worker.setParameter("token_output", mostRecent["token_output"]);
                                            this.worker.setParameter("unit_id", mostRecent["unit_id"]);
                                            this.worker.setParameter("time_arrival", new Date().toUTCString());

                                            await this.dynamoDBService.updateWorkerAcl(
                                                env,
                                                this.worker,
                                                StatusCodes.TASK_HIT_ASSIGNED_AFTER_INCONSISTENCY_CHECK,
                                                {
                                                    task_name: env.taskName,
                                                    batch_name: env.batchName,
                                                    user_agent: this.worker.getUAG()['uag']
                                                }
                                            );
                                            break;
                                        }
                                    }
                                }
                            }

                            /* ----------------------------------------------------
                               If still not assigned: decide terminal status.
                               - allCompleted → TASK_COMPLETED_BY_OTHERS
                               - otherwise (i.e., all busy/active) → TASK_OVERBOOKING
                               ---------------------------------------------------- */
                            if (!hitAssigned) {
                                let allCompleted = true;
                                let anyBusy = false;
                                for (const hit of hits) {
                                    const page = await this.dynamoDBService.getACLRecordUnitId(env, hit.unit_id);
                                    const items = page?.Items ?? [];
                                    const paid = items.some(it => String(it?.['paid']).toLowerCase() === 'true');
                                    const activeUnpaid = items.some(it =>
                                        String(it?.['in_progress']).toLowerCase() === 'true' &&
                                        String(it?.['paid']).toLowerCase() !== 'true'
                                    );
                                    if (!paid) allCompleted = false;
                                    if (activeUnpaid) anyBusy = true;
                                }

                                if (allCompleted) {
                                    await this.dynamoDBService.updateWorkerAcl(env, this.worker, StatusCodes.TASK_COMPLETED_BY_OTHERS);
                                } else if (anyBusy) {
                                    await this.dynamoDBService.updateWorkerAcl(env, this.worker, StatusCodes.TASK_OVERBOOKING);
                                } else {
                                    /* Fallback: treat as overbooking if ambiguous. */
                                    await this.dynamoDBService.updateWorkerAcl(env, this.worker, StatusCodes.TASK_OVERBOOKING);
                                }
                            }
                        }
                    }

                    /* Load existing data records, configure task, then unlock UI. */
                    const storedAttempt = this.task.tryCurrent;
                    this.task.storeDataRecords(await this.retrieveDataRecords());
                    let retryPending = false;
                    if (returningStatus !== null) {
                        const unit = this.worker.getParameter('unit_id');
                        const records = this.task.dataRecords.filter(record => record.unitId === unit);
                        this.task.tryCurrent = records.reduce((latest, record) =>
                            record.tryCurrent > latest ? record.tryCurrent : latest, storedAttempt);
                        retryPending = usesStepper && returningStatus === StatusCodes.TASK_FAILED_WITH_TRIES &&
                            this.isLegacyRetryPending(records);
                        const triesLeft = Math.max(0, this.task.settings.allowed_tries - this.task.tryCurrent + (retryPending ? 0 : 1));
                        const status = triesLeft === 0 ? StatusCodes.TASK_FAILED_NO_TRIES :
                            retryPending ? StatusCodes.TASK_FAILED_WITH_TRIES : StatusCodes.TASK_HIT_ASSIGNED;
                        await this.dynamoDBService.updateWorkerAcl(env, this.worker, status, {
                            try_current: String(this.task.tryCurrent),
                            try_left: String(triesLeft),
                            in_progress: String(triesLeft > 0)
                        });
                        if (triesLeft === 0) {
                            this.sectionService.taskFailed = true;
                            this.unlockTask(false);
                            return;
                        }
                    }

                    await this.performTaskSetup();
                    if (retryPending) this.showRetryOutcome();
                    this.unlockTask(hitAssigned);

                } else {
                    /* Not allowed to run → show the appropriate branch and stop overlay. */
                    this.unlockTask(false);
                }
            });

        } else {
            if (this.sectionService.taskAlreadyCompleted && this.task.unitId) {
                await this.restoreOutcome();
            } else {
                this.unlockTask(false);
            }
        }

        /* Ensure change detection picks up the new branch. */
        this.changeDetector.markForCheck();
    }

    private isLegacyRetryPending(records: DataRecord[]): boolean {
        const current = records.filter(record => record.tryCurrent === this.task.tryCurrent);
        /* Older clients could save a new attempt while retaining the previous failure status. */
        return current.some(record => record.element === 'checks' || record.action === 'Finish') ||
            !current.some(record => record.element === 'document' || record.element === 'questionnaire');
    }

    private showRetryOutcome(): void {
        this.sectionService.taskFailed = true;
        this.sectionService.taskCompleted = true;
        this.sectionService.taskInstructionsRead = true;
    }

    private async initializeParticipation(urlParams: WorkerUrlParameters) {
        const env = this.configService.environment;
        try {
            const params = {...urlParams};
            delete params['resume'];
            const status = this.worker.getParameter('status_code');
            if (status !== undefined) params['status_code'] = status;

            const view = await this.participation.open(params);
            if (view.state === 'blocked') {
                this.worker.setParameter('status_code', view.status);
                this.worker.setParameter('time_expiration_nearest', view.time_expiration_nearest);
                this.unlockTask(false);
                return;
            }

            this.applyParticipation(view);
            if (view.state === 'paid' || view.state === 'failed') {
                this.task.unitId = view.acl['unit_id'];
                this.task.tokenInput = view.acl['token_input'];
                if (view.state === 'paid') {
                    await this.loadCompletionToken();
                    this.worker.setParameter('status_code', StatusCodes.TASK_ALREADY_COMPLETED);
                    this.sectionService.taskAlreadyCompleted = true;
                } else {
                    this.sectionService.taskFailed = true;
                }
                await this.restoreOutcome();
                return;
            }

            const setup = this.configService.usesWorkerSetup ? await this.participation.setup() : undefined;
            if (setup) {
                this.task.settings = new TaskSettings(setup.task_settings);
                this.task.initializeInstructionsGeneral(setup.general_instructions);
                this.task.searchEngineSettings = new SearchEngineSettings(setup.search_engine_settings);
                this.actionLogger.opt = this.task.settings.logger_options;
                this.actionLogger.isActive = this.task.settings.logger_enable;
                this.actionLogger.endpoint = this.task.settings.logger_server_endpoint || '';
            }

            if (this.task.settings.logger_enable) {
                this.initializeLogger(this.worker.identifier, env.taskName, env.batchName, env.region,
                    this.client, env.log_on_console);
            } else {
                this.actionLogger = null;
            }
            this.task.storeDataRecords(await this.participation.records(view.acl['unit_id']), true);
            /* Keep the stored attempt and next sequence even between attempts. */
            this.applyParticipation(view);
            await this.performTaskSetup(setup);
            if (view.state === 'retry') this.showRetryOutcome();
            this.unlockTask(true);
        } catch (error) {
            this.showParticipationError(error);
        }
    }

    private async loadCompletionToken(): Promise<void> {
        const result = await this.participation.completionToken();
        this.task.tokenOutput = result.token_output;
        this.prolificCompletionCode = result.prolific_completion_code;
    }

    private applyParticipation(view: WorkerParticipation) {
        if (view.state === 'blocked') return;
        this.worker.paramsFetched = {...view.acl};
        this.worker.identifier = view.acl['identifier'];
        this.task.tryCurrent = Number(view.acl['try_current']);
        this.task.settings.allowed_tries = view.allowed;
        this.task.sequenceNumber = view.sequence;
    }

    private showParticipationError(error: unknown) {
        const code = error instanceof ParticipationError ? error.code : 'unavailable';
        let message: string;
        let reload = false;
        if (code === 'personal_link' || code === 'invalid_link') {
            message = $localize`:@@workerPersonalLinkRequired:Open your personal link for this batch to continue your task.`;
        } else if (code === 'secure_connection') {
            message = $localize`:@@workerSecureConnection:Open this task over HTTPS to use your personal link.`;
        } else if (code === 'expired') {
            this.worker.setParameter('status_code', StatusCodes.TASK_TIME_EXPIRED);
            this.unlockTask(false);
            return;
        } else {
            message = $localize`:@@workerSaveError:The task could not load or save your progress. Reload to continue from the last saved step.`;
            reload = true;
        }
        this.participationError = {message, reload};
        this.changeDetector.markForCheck();
        this.stopGlobalOnNextPaint();
    }

    async copyPersonalLink() {
        const link = this.participation.personalLink();
        try {
            await navigator.clipboard.writeText(link);
            this.showSnackbar($localize`:@@workerPersonalLinkCopied:Personal link copied.`, undefined, 2500);
        } catch {
            /* Keep the link out of the page selection recorded by the action logger. */
            window.prompt($localize`:@@workerCopyPersonalLink:Copy your personal link`, link);
        }
    }

    reloadParticipation() {
        window.location.reload();
    }


    /* ------------------------------------------------------
       Scan all ACL entries (paged) and return them ordered
       by time_arrival ascending. Original semantics preserved.
       ------------------------------------------------------ */
    public async retrieveAllACLEntries() {
        /* The whole set of ACL records must be scanned to find the oldest worker that participated in the task but abandoned it */
        const env = this.configService.environment;
        const wholeEntries: any[] = [];

        let page = await this.dynamoDBService.scanACLRecordUnitId(env);
        (page.Items ?? []).forEach(e => wholeEntries.push(e));
        let lastEvaluatedKey = page.LastEvaluatedKey;

        while (typeof lastEvaluatedKey != "undefined") {
            page = await this.dynamoDBService.scanACLRecordUnitId(env, null, lastEvaluatedKey);
            lastEvaluatedKey = page.LastEvaluatedKey;
            (page.Items ?? []).forEach(e => wholeEntries.push(e));
        }

        /* Each ACL record is sorted considering the timestamp, in ascending order */
        wholeEntries.sort((a, b) => {
            const ta = Date.parse(a?.time_arrival ?? "");
            const tb = Date.parse(b?.time_arrival ?? "");
            const na = Number.isFinite(ta) ? ta : 0;
            const nb = Number.isFinite(tb) ? tb : 0;
            return na - nb;
        });

        return wholeEntries;
    }

    /* ------------------------------------------------------
       Return the most recent expiration date among active,
       unpaid entries. Paged scan is used; memory usage is bounded.
       ------------------------------------------------------ */
    public async retrieveMostRecentExpirationDate() {
        let mostRecentExpirationEpoch: number | null = null;
        let mostRecentExpirationISO: string | null = null;
        const env = this.configService.environment;

        const consider = (entry: any) => {
            if (!(entry && entry.in_progress && entry.paid == false)) return;
            const iso = entry.time_expiration as string | undefined;
            if (!iso) return;
            const t = Date.parse(iso);
            if (!Number.isFinite(t)) return;
            if (mostRecentExpirationEpoch === null || t > mostRecentExpirationEpoch) {
                mostRecentExpirationEpoch = t;
                mostRecentExpirationISO = iso;
            }
        };

        let page = await this.dynamoDBService.scanACLRecordUnitId(env);
        (page.Items ?? []).forEach(consider);
        let lastEvaluatedKey = page.LastEvaluatedKey;

        while (typeof lastEvaluatedKey !== "undefined") {
            page = await this.dynamoDBService.scanACLRecordUnitId(env, null, lastEvaluatedKey);
            lastEvaluatedKey = page.LastEvaluatedKey;
            (page.Items ?? []).forEach(consider);
        }

        return mostRecentExpirationISO;
    }

    /*
     * Goal
     * ----
     * Decide whether the current worker is allowed to run the task.
     *
     * Check order (kept consistent with original intent):
     *  1) Previous-batch BLACKLIST (via DynamoDB ACL if available, else S3 identifier list)
     *  2) Previous-batch WHITELIST (can override 1)
     *  3) Current-batch ACL "returning" block (DynamoDB) if settings.block === true
     *  4) Current-batch manual BLACKLIST (S3)
     *  5) Current-batch manual WHITELIST (S3)
     *
     * Key fixes:
     *  - Inline, type-safe IP normalization (no `.ip` on Object error).
     *  - Correctly load previous-batch WHITELIST from S3 `whitelist` (not `blacklist`).
     *  - Exact ACL table name match instead of loose `includes`.
     *  - Robust DynamoDB item IP extraction (DocumentClient vs low-level).
     *  - Parallel S3 reads where independent.
     */
    public async performWorkerStatusCheck() {
        let taskAllowed = true;

        /* Normalize environment and worker IP. */
        const env = this.configService.environment;
        const rawIp: unknown = this.worker.getIP();
        const ip: string | undefined =
            typeof rawIp === 'string'
                ? rawIp
                : (rawIp && typeof rawIp === 'object' && typeof (rawIp as any).ip === 'string'
                    ? (rawIp as any).ip
                    : (rawIp && typeof rawIp === 'object' && typeof (rawIp as any).ipAddress === 'string'
                        ? (rawIp as any).ipAddress
                        : undefined));

        /* Conservative block if IP cannot be determined. */
        if (!ip) {
            this.worker.setParameter('status_code', StatusCodes.WORKER_RETURNING_BLOCK);
            return false;
        }

        /* Read table list and current manual lists in parallel. */
        const [tables, workersManual] = await Promise.all([
            this.dynamoDBService.listTables(env),
            this.S3Service.downloadWorkers(env)
        ]);

        const tableNames: string[] = (tables && (tables as any).TableNames) ? (tables as any).TableNames : [];

        /* Consolidate previous-batch metadata once. */
        const prevBlacklistBatches: string[] = this.worker.settings?.blacklist_batches ?? [];
        const prevWhitelistBatches: string[] = this.worker.settings?.whitelist_batches ?? [];
        const allPrevBatches: string[] = Array.from(new Set([...prevBlacklistBatches, ...prevWhitelistBatches]));

        const prevBatchEntries = await Promise.all(
            allPrevBatches.map(async (batchName) => {
                const parts = (batchName ?? '').split('/');
                const previousTaskName = parts[0];
                const previousBatchName = parts[1];

                const s3Workers = await this.S3Service.downloadWorkers(env, batchName);
                const tableName = previousTaskName && previousBatchName
                    ? tableNames.find(t => t === `Crowd_Frame-${previousTaskName}_${previousBatchName}_ACL`)
                    : undefined;

                const meta: Pick<WorkerSettingsConfig, 'blacklist' | 'whitelist'> & {tableName?: string} = {};
                if (tableName) meta.tableName = tableName;
                if (prevBlacklistBatches.includes(batchName)) meta.blacklist = s3Workers?.blacklist ?? [];
                if (prevWhitelistBatches.includes(batchName)) meta.whitelist = s3Workers?.whitelist ?? [];
                return [batchName, meta] as const;
            })
        );
        const batchesStatus = new Map(prevBatchEntries);

        /* 1) Previous-batch BLACKLIST. */
        for (const [batchName, meta] of batchesStatus.entries()) {
            if (!prevBlacklistBatches.includes(batchName)) continue;
            if (meta.tableName) {
                const match = await this.dynamoDBService.hasACLRecordIpAddress(env, ip, meta.tableName);
                if (match) {
                    taskAllowed = false;
                    this.worker.setParameter('status_code', StatusCodes.WORKER_BLACKLIST_PREVIOUS);
                    break;
                }
            }
            if (taskAllowed && Array.isArray(meta.blacklist) && meta.blacklist.includes(this.worker.identifier)) {
                taskAllowed = false;
                this.worker.setParameter('status_code', StatusCodes.WORKER_BLACKLIST_PREVIOUS);
                break;
            }
        }

        /* 2) Previous-batch WHITELIST can override. */
        if (!taskAllowed) {
            for (const [batchName, meta] of batchesStatus.entries()) {
                if (!prevWhitelistBatches.includes(batchName)) continue;
                if (meta.tableName) {
                    const match = await this.dynamoDBService.hasACLRecordIpAddress(env, ip, meta.tableName);
                    if (match) {
                        taskAllowed = true;
                        this.worker.setParameter('status_code', StatusCodes.WORKER_WHITELIST_PREVIOUS);
                        break;
                    }
                }
                if (!taskAllowed && Array.isArray(meta.whitelist) && meta.whitelist.includes(this.worker.identifier)) {
                    taskAllowed = true;
                    this.worker.setParameter('status_code', StatusCodes.WORKER_WHITELIST_PREVIOUS);
                    break;
                }
            }
        }

        /* 3) Current-batch returning block. */
        if (this.worker.settings?.block) {
            const currentAcl = await this.dynamoDBService.getACLRecordIpAddress(env, ip /* current table inferred */);
            const items: any[] = currentAcl?.Items ?? [];
            const seen = items.some((it: any) => {
                const itemIp: string | undefined =
                    (it && typeof it === 'object' && ((it as any).ip_address?.S ?? (it as any).ip_address ?? (it as any).ipAddress?.S ?? (it as any).ipAddress)) as string | undefined;
                return itemIp === ip;
            });
            if (seen) {
                this.worker.setParameter('status_code', StatusCodes.WORKER_RETURNING_BLOCK);
                return false;
            }
        }

        /* 4) Current-batch manual BLACKLIST. */
        if (workersManual?.blacklist?.includes?.(this.worker.identifier)) {
            this.worker.setParameter('status_code', StatusCodes.WORKER_BLACKLIST_CURRENT);
            return false;
        }

        /* 5) Current-batch manual WHITELIST. */
        if (workersManual?.whitelist?.includes?.(this.worker.identifier)) {
            this.worker.setParameter('status_code', StatusCodes.WORKER_WHITELIST_CURRENT);
            return true;
        }

        return taskAllowed;
    }

    /* ------------------------------------------------------
       Unlock the task based on the status check outcome.
       Stop the global overlay **after paint** from here as a catch-all.
       Stepper/outcome setters will also call it, but it’s idempotent.
       ------------------------------------------------------ */
    public unlockTask(taskAllowed: boolean) {
        this.sectionService.taskAllowed = taskAllowed;
        this.sectionService.checkCompleted = true;

        // Ensure first paint of whichever branch is about to render
        this.changeDetector.markForCheck();
        this.changeDetector.detectChanges?.();

        // Always schedule a stop after paint; safe & idempotent
        this.stopGlobalOnNextPaint();
    }

    /*
     * This function enables the task when the worker clicks on "Proceed" inside the main instructions page.
     */
    public enableTask() {
        /* The main-instructions card is now dismissed */
        this.sectionService.taskInstructionsRead = true;

        /* Update the browser tab title – keeps the original logic */
        if (this.configService.environment.taskTitle !== "none") {
            this.titleService.setTitle(
                `${this.configService.environment.taskTitle}: ${this.task.getElementIndex(this.worker.getPositionCurrent()).elementType}${this.worker.getPositionCurrent()}`
            );
        } else {
            this.titleService.setTitle(
                `${this.configService.environment.taskName}: ${this.task.getElementIndex(this.worker.getPositionCurrent()).elementType}${this.worker.getPositionCurrent()}`
            );
        }

        /* Helper message */
        this.showSnackbar(
            "If you have a very slow internet connection, please wait a few seconds for the page to load.",
            "Dismiss",
            8000
        );

        /* A saved video or countdown may already have an open visit. */
        const position = this.worker.getPositionCurrent();
        const starts = this.task.timestampsStart[position];
        if (starts.length === this.task.timestampsEnd[position].length) {
            starts.push(Date.now() / 1000);
        }
    }

    /*
     *  This function retrieves the hit identified by the validated token input inserted by the current worker and sets the task up accordingly.
     *  Such hit is represented by a Hit object. The task is set up by parsing the hit content as an Array of Document objects.
     *  Therefore, to use a customized the task the Document interface must be adapted to correctly parse each document's field.
     *  The Document interface can be found at this path: ../../../../data/build/task/document.ts
     *
     *  Improvement:
     *  - Direct lookup by unit_id instead of scanning all hits.
     *  - Static assets (questionnaires/instructions/dimensions) are fetched in parallel.
     *  - Arrays are preallocated to reduce churn. Semantics are preserved.
     */
    public async performTaskSetup(setup?: WorkerSetup) {
        /* The token input has been already validated, this is just to be sure */

        this.sectionService.taskStarted = true;

        const env = this.configService.environment;
        const unitId = this.worker.getParameter('unit_id');
        const currentHit = setup ? {...setup.hit, token_output: ''} : this.participation.enabled
            ? await this.participation.assignedHit()
            : (await this.S3Service.downloadHits(env)).find(hit => hit.unit_id === unitId);

        if (!currentHit) {
            /* Defensive guard: assignment became stale or corrupted.
            -> Show Outcome immediately (failed state), no snackbar. */
            this.sectionService.taskFailed = true;
            this.sectionService.taskSuccessful = false;
            this.sectionService.taskCompleted = true;

            /* Force a render so Outcome mounts (and the overlay stops via outcomeSectionSetter) */
            this.changeDetector.markForCheck();
            this.changeDetector.detectChanges();

            return;
        }

        this.task.tokenInput = currentHit.token_input;
        this.task.tokenOutput = currentHit.token_output;
        this.task.unitId = currentHit.unit_id;
        this.task.documentsAmount = currentHit.documents.length;
        this.task.hit = currentHit;
        /* The array of documents is initialized */
        this.task.initializeDocuments(currentHit.documents, currentHit.documents_params);

        if (this.task.settings.logger_enable)
            this.actionLogger!.unitId = this.task.unitId;

        /* Preallocate document arrays. */
        this.documentsForm = new Array<UntypedFormGroup>(this.task.documentsAmount);
        this.documentsFormsAdditional = Array.from({length: this.task.documentsAmount}, () => []);
        this.resultsRetrievedForms = new Array<Array<Object>>(this.task.documentsAmount);

        /* Static assets are read in parallel. */
        const [questionnaires, instructions, dimensions] = setup
            ? [setup.questionnaires, setup.evaluation_instructions, setup.dimensions] as const
            : await Promise.all([
                this.S3Service.downloadQuestionnaires(env),
                this.S3Service.downloadEvaluationInstructions(env),
                this.S3Service.downloadDimensions(env)
            ]);
        this.task.initializeQuestionnaires(questionnaires);

        /* A form for each questionnaire is initialized */
        this.questionnairesForm = new Array<UntypedFormGroup>(this.task.questionnaireAmount);

        /* The evaluation instructions stored on Amazon S3 are retrieved */
        this.task.initializeInstructionsEvaluation(instructions);
        this.task.initializeDimensions(dimensions);

        this.task.initializeAccessCounter();
        this.task.initializeTimestamps();
        this.task.initializePostAssessment();
        this.restoreReachedSteps();

        /* Initial data record is written only once per worker. */
        if (!(this.worker.identifier == null)) {
            if (this.task.dataRecords.length <= 0) {
                const taskInitialPayload = this.task.buildTaskInitialPayload(this.worker);
                if (this.participation.enabled) {
                    this.applyParticipation(await this.participation.write('save', {
                        records: [taskInitialPayload], attempt: this.task.tryCurrent
                    }));
                } else {
                    await this.dynamoDBService.insertDataRecord(env, this.worker, this.task, taskInitialPayload);
                }
            }
        }

        this.changeDetector.detectChanges();
    }

    private restoreReachedSteps() {
        this.reachedSteps.clear();
        const positions = this.sectionService.stepIndexes();
        const elements = positions.map(position => this.task.getElementIndex(position));

        for (const record of this.task.dataRecords) {
            if (record.unitId !== this.task.unitId || record.tryCurrent !== Number(this.task.tryCurrent)) continue;
            const type = record.element === 'document' ? 'S' : record.element === 'questionnaire' ? 'Q' : null;
            const origin = elements.findIndex(element => element.elementType === type && element.elementIndex === record.index);
            if (origin === -1) continue;
            this.reachedSteps.add(origin);

            /* Historical records only carry the action and the element left. */
            const destination = record.position ?? (
                record.action === 'Next' ? origin + 1 : record.action === 'Back' ? origin - 1 : origin
            );
            if (positions.includes(destination)) this.reachedSteps.add(destination);
        }
    }

    private getStepComponent(position: number): DocumentComponent | QuestionnaireComponent | undefined {
        const element = this.task.getElementIndex(position);
        return element.elementType === 'S'
            ? this.documentComponent?.get(element.elementIndex)
            : this.questionnaireComponent?.find(component => component.questionnaireIndex === element.elementIndex);
    }

    private navigateToStep(position: number) {
        const current = this.stepper?.selectedIndex;
        if (current == null || current === position || this.navigationPending || this.sectionService.taskCompleted) return;

        if (position < current) {
            if (!this.reachedSteps.has(position)) return;
            for (let step = current; step > position; step--) {
                if (!this.getStepComponent(step)?.canGoBack()) return;
            }
        } else if (position > current + 1) {
            if (!this.reachedSteps.has(position)) return;
            for (let step = current + 1; step < position; step++) {
                const component = this.getStepComponent(step);
                if (!this.reachedSteps.has(step) || !component?.canGoForward()) return;
                if (component instanceof DocumentComponent && !component.passesGoldCheck()) return;
            }
        }

        const component = this.getStepComponent(current);
        const action = position < current ? 'Back' : 'Next';
        if (component instanceof DocumentComponent) component.handleAssessmentCompletion(action, position);
        else component?.handleQuestionnaireCompletion(action, position);
    }

    /* #################### LOGGER #################### */

    /* Logging service initialization */
    public initializeLogger(workerIdentifier, taskName, batchName, regionName, http: HttpClient, logOnConsole: boolean) {
        this.actionLogger!.logInit(this.configService.environment.bucket, workerIdentifier, taskName, batchName, regionName, http, logOnConsole);
    }

    /* #################### QUALITY CHECKS #################### */

    public performQualityChecks() {
        /*
         * This section performs the necessary checks to ensure the quality of the worker's output.
         * Three checks are conducted:
         * 1) GLOBAL VALIDITY CHECK (QUESTIONNAIRE + DOCUMENTS)
         * 2) GOLD QUESTION CHECK
         * 3) TIME SPENT CHECK
         */

        /* 1) GLOBAL VALIDITY CHECK performed here */
        const globalValidityCheck = this.performGlobalValidityCheck();

        /* 2) GOLD ELEMENTS CHECK performed here */
        const goldConfiguration = this.task.generateGoldConfiguration(
            this.task.goldDocuments,
            this.task.goldDimensions,
            this.documentsForm,
            this.task.notes
        );
        const goldChecks = GoldChecker.performGoldCheck(goldConfiguration);

        /* 3) TIME SPENT CHECK performed here (centralized in Task) */
        const timeSpentCheck = this.task.timeSpentOk();

        const qualityCheckData = {
            globalOutcome: null as boolean | null,
            globalFormValidity: globalValidityCheck,
            timeSpentCheck: timeSpentCheck,
            goldChecks: goldChecks,
            goldConfiguration: goldConfiguration,
        };

        const checker = (arr: boolean[]) => arr.every(Boolean);
        qualityCheckData.globalOutcome = checker([
            qualityCheckData.globalFormValidity,
            qualityCheckData.timeSpentCheck,
            checker(qualityCheckData.goldChecks),
        ]);

        /* If each check is true, the task is successful; otherwise, the task fails. */
        return qualityCheckData;
    }


    private isDocumentFormValid(index: number): boolean {
        const postAssessmentCount = this.task.settings.attributesPost.length;
        const form = this.documentsForm[index];
        if (!form?.valid && !(postAssessmentCount > 0 && form?.disabled)) return false;

        const postForms = this.documentsFormsAdditional[index]?.slice(0, postAssessmentCount) ?? [];
        return this.task.validatePostAssessmentForms(postForms) &&
            this.task.hasRequiredSearchSources(index, [form, ...postForms]);
    }

    public performGlobalValidityCheck() {
        for (const form of this.questionnairesForm) {
            if (!form?.valid) return false;
        }
        for (let index = 0; index < this.documentsForm.length; index++) {
            if (!this.isDocumentFormValid(index)) return false;
        }
        return true;
    }

    public async performReset() {
        const attempt = Number(this.task.tryCurrent);
        if (this.navigationPending || !this.sectionService.taskCompleted || !this.sectionService.taskFailed) return;
        if (!Number.isInteger(attempt) || attempt < 1 || attempt >= this.task.settings.allowed_tries) return;

        this.navigationPending = true;
        this.changeDetector.markForCheck();
        try {
            let jumpIndex: number;
            if (this.participation.enabled) {
                this.applyParticipation(await this.participation.write('retry', {attempt}));
                jumpIndex = this.worker.getPositionCurrent();
            } else {
                const savedPosition = this.worker.getPositionCurrent();
                jumpIndex = Number.isInteger(savedPosition) && savedPosition >= 0 && savedPosition < this.task.getElementsNumber()
                    ? savedPosition
                    : this.computeJumpIndex();
                const nextAttempt = attempt + 1;
                const nextWorker = Object.assign(new Worker({}), this.worker, {paramsFetched: {...this.worker.paramsFetched}});
                await this.dynamoDBService.updateWorkerAcl(this.configService.environment, nextWorker, StatusCodes.TASK_HIT_ASSIGNED, {
                    try_current: String(nextAttempt),
                    try_left: String(this.task.settings.allowed_tries - attempt),
                    position_current: String(jumpIndex)
                });
                this.worker.paramsFetched = nextWorker.paramsFetched;
                this.task.tryCurrent = nextAttempt;
            }

            this.worker.setParameter('try_current', String(this.task.tryCurrent));
            this.worker.setParameter('position_current', String(jumpIndex));

            this.sectionService.taskFailed = false;
            this.sectionService.taskSuccessful = false;
            this.sectionService.taskCompleted = false;
            this.sectionService.taskStarted = true;
            this.reachedSteps.clear();
            this.reachedSteps.add(jumpIndex);
            this.task.completedVideos.forEach(videos => videos.clear());

            /* Restore the stepper before selecting the saved position. */
            this.changeDetector.detectChanges();
            this.task.timestampsStart[jumpIndex] ??= [];
            this.task.timestampsStart[jumpIndex].push(Date.now() / 1000);
            this.selectTaskStep(jumpIndex);
        } catch (error) {
            this.showParticipationError(error);
        } finally {
            this.navigationPending = false;
            this.changeDetector.markForCheck();
        }
    }

    private selectTaskStep(position: number): void {
        this.sectionService.stepIndex = position;
        const stepper = this.stepper;
        if (!stepper) return;
        if (stepper.selectedIndex !== position) {
            stepper.selectedIndex = position;
            return;
        }

        /* Selecting the same step does not emit a selection change. */
        const {elementType, elementIndex} = this.task.getElementIndex(position);
        if (elementType === 'S') {
            this.documentComponent?.get(elementIndex)?.startOrPromptCountdown(position);
        }
    }

    public computeJumpIndex() {
        const lastIndex = this.task.getElementsNumber() - 1;
        const resetDocument = this.task.documents.find(document => document.params['reset_jump'] === true);
        const destination = this.task.documentsAmount > 0
            ? this.task.questionnaireAmountStart + (resetDocument?.index ?? 0)
            : 0;
        const jumpIndex = Math.min(destination, lastIndex);
        const requiredTime = this.task.getTimesCheckAmount();
        let restartFrom = 0;
        let failedCheck = false;

        for (let position = 0; position <= jumpIndex; position++) {
            const {elementType, elementIndex} = this.task.getElementIndex(position);
            const isDocument = elementType === 'S';
            const valid = isDocument
                ? this.isDocumentFormValid(elementIndex)
                : this.questionnairesForm[elementIndex]?.valid;
            const stepFailed = !valid || this.task.timestampsElapsed[position] < requiredTime[position];
            const backLocked = isDocument
                ? elementIndex === 0 || this.task.documents[elementIndex].params['allow_back'] === false
                : !this.task.questionnaires[elementIndex].allow_back;

            /* Check a locked questionnaire before passing it. A locked document can be retried from its own step. */
            if (!isDocument) failedCheck ||= stepFailed;
            if (backLocked) {
                if (failedCheck) return restartFrom;
                restartFrom = isDocument ? position : position + 1;
            }
            failedCheck ||= stepFailed;
        }

        return Math.min(Math.max(jumpIndex, restartFrom), lastIndex);
    }

    /* ------------------------------------------------------
       Data records retrieval.
       - Paged query by identifier is used (no full-table scan).
       - Entries are filtered by sequence IP match (normalized).
       - Items are parsed incrementally to cap memory usage.
       ------------------------------------------------------ */
    public async retrieveDataRecords(): Promise<SavedDataRecord[]> {
        const env = this.configService.environment;
        const out: SavedDataRecord[] = [];
        const ip = this.getNormalizedWorkerIp();
        const ipNeedle = ip ?? this.worker.getIP()?.ip ?? '';

        let page = await this.dynamoDBService.getDataRecord(env, this.worker.identifier);
        for (const it of (page.Items ?? [])) {
            if (this.worker.identifier == it["identifier"] && String(it["sequence"] ?? '').includes(ipNeedle)) {
                try {
                    it["data"] = JSON.parse(it["data"]);
                } catch { /* keep original if parsing fails */
                }
                out.push(it as SavedDataRecord);
            }
        }

        let lastEvaluatedKey = page.LastEvaluatedKey;
        while (typeof lastEvaluatedKey != "undefined") {
            page = await this.dynamoDBService.getDataRecord(env, this.worker.identifier, null, lastEvaluatedKey);
            lastEvaluatedKey = page.LastEvaluatedKey;
            for (const it of (page.Items ?? [])) {
                if (this.worker.identifier == it["identifier"] && String(it["sequence"] ?? '').includes(ipNeedle)) {
                    try {
                        it["data"] = JSON.parse(it["data"]);
                    } catch { /* ignore */
                    }
                    out.push(it as SavedDataRecord);
                }
            }
        }

        return out;
    }

    /* =========================================================
     * Child -> parent questionnaire emit handler
     * - Keeps original behavior: register the form once and
     *   forward any action to produceData with the selected destination.
     * - Adds light guards to avoid runtime errors.
     * ========================================================= */
    public storeQuestionnaireForm(data: any, stepIndex: number) {
        try {
            /* Resolve the element metadata; ignore if not a questionnaire */
            const el = this.task.getElementIndex(stepIndex);
            if (!el || el.elementType !== 'Q') return;

            /* Extract payload bits defensively */
            const form = data?.form;
            const action: string | undefined = data?.action;

            /* Ensure the array exists */
            this.questionnairesForm ??= [];

            /* Index of the questionnaire in Task */
            const qIndex: number = el.elementIndex;

            /* Register the form exactly once (first time we see it) */
            if (!this.questionnairesForm[qIndex] && form && typeof form.get === 'function') {
                this.questionnairesForm[qIndex] = form;
            }

            if (action && typeof action === 'string') {
                void this.produceData(action, stepIndex, data.position);
            }
        } catch (err) {
            /* Fail-soft: ignore malformed emissions but keep the app running */
            console.warn('[storeQuestionnaireForm] skipped due to error:', err);
        }
    }

    /* =========================================================
     * Child -> parent document emit handler
     * - Keeps original behavior:
     *   - store initial form in documentsForm[docIdx] once
     *   - store each post form at its phase index
     *   - call produceData when a destination is requested
     * - Adds null-safety and duplicate-guarding.
     * ========================================================= */
    public storeDocumentForm(data: any, stepIndex: number) {
        try {
            /* Resolve the element metadata; ignore if not a document */
            const el = this.task.getElementIndex(stepIndex);
            if (!el || el.elementType !== 'S') return;

            /* Extract payload defensively */
            const form = data?.form;
            const type = (data?.type ?? 'initial') as 'initial' | 'post';
            const action: string | undefined = data?.action;

            /* Ensure storage arrays exist */
            this.documentsForm ??= [];
            this.documentsFormsAdditional ??= [];

            /* Index of the document in Task */
            const docIdx: number = el.elementIndex;

            /* Ensure nested array for additional/post forms exists */
            this.documentsFormsAdditional[docIdx] ??= [];

            if (type === 'initial' || type == null) {
                /* Register the initial form once */
                if (!this.documentsForm[docIdx] && form && typeof form.get === 'function') {
                    this.documentsForm[docIdx] = form;
                }
            } else if (type === 'post') {
                const phase = Number(data?.postAssessmentIndex);
                if (Number.isInteger(phase) && phase > 0 && form && typeof form.get === 'function') {
                    this.documentsFormsAdditional[docIdx][phase - 1] ??= form;
                }
            }

            if (action && typeof action === 'string') {
                void this.produceData(action, stepIndex, data.position);
            }
        } catch (err) {
            /* Fail-soft: ignore malformed emissions but keep the app running */
            console.warn('[storeDocumentForm] skipped due to error:', err);
        }
    }

    /* Reopening a completed assignment skips setup. Show the outcome before reading feedback. */
    private async restoreOutcome(): Promise<void> {
        this.commentState = 'loading';
        this.unlockTask(false);
        try {
            this.commentState = await this.hasSavedComment() ? 'sent' : 'idle';
        } catch {
            this.commentState = 'unverified';
        }
        this.changeDetector.markForCheck();
    }

    private async hasSavedComment(): Promise<boolean> {
        if (this.participation.enabled) {
            const records = await this.participation.records(this.task.unitId);
            const messages = records.find(record => record.element === 'data')?.data.task?.settings?.messages;
            if (this.configService.usesWorkerSetup && Array.isArray(messages)) {
                this.task.settings.messages = messages;
            }
            return records.some(record => record.element === 'comment');
        }

        /* Direct DynamoDB writes use the sequence suffix as part of the key. */
        const records = await this.retrieveDataRecords();
        for (const raw of records) {
            const record = new DataRecord(raw);
            if (record.unitId !== this.task.unitId || record.tryCurrent !== this.task.tryCurrent) continue;
            if (record.element === 'comment') return true;
            const sequence = Number(record.sequence.split('-').pop());
            if (Number.isSafeInteger(sequence)) {
                this.task.sequenceNumber = Math.max(this.task.sequenceNumber, sequence + 1);
            }
        }
        return false;
    }

    /* Keep optional feedback separate from the task outcome. */
    public async storeComment(comment: string): Promise<void> {
        if (this.commentState === 'sent' || this.commentState === 'saving' ||
            this.commentState === 'loading' || !this.task.unitId) return;
        const checkSavedComment = this.commentState !== 'idle';
        this.commentState = 'saving';
        try {
            if (this.worker.identifier == null) throw new Error('Missing worker identifier.');
            /* The server may have saved the comment before the connection failed. */
            if (checkSavedComment && await this.hasSavedComment()) {
                this.commentState = 'sent';
                return;
            }
            const payload = this.task.buildCommentPayload(comment);
            if (this.participation.enabled) {
                const view = await this.participation.write('comment', {
                    records: [payload], attempt: this.task.tryCurrent
                });
                if (view.state === 'blocked') throw new Error('Comment not saved.');
                this.task.sequenceNumber = view.sequence;
            } else {
                await this.dynamoDBService.insertDataRecord(this.configService.environment, this.worker, this.task, payload);
            }
            this.commentState = 'sent';
        } catch {
            this.commentState = 'error';
        } finally {
            this.changeDetector.markForCheck();
        }
    }

    /*
     * The data include questionnaire results, quality checks, worker hit, search engine results, etc.
     */
    public async produceData(action: string, completedElement: number, position: number) {
        if (this.navigationPending || this.sectionService.taskCompleted ||
            this.stepper?.selectedIndex !== completedElement) return;

        const finish = action === 'Finish';
        const lastIndex = this.task.getElementsNumber() - 1;
        if (finish && completedElement !== lastIndex) return;

        const destination = finish ? completedElement : position;
        if (!Number.isInteger(destination) || destination < 0 || destination > lastIndex) return;

        this.navigationPending = true;
        this.changeDetector.markForCheck();
        try {
            const save = () => this.saveStep(action, completedElement, destination);
            if (finish) await this.withGlobalOverlay(save);
            else await save();
        } catch (error) {
            this.showParticipationError(error);
        } finally {
            this.navigationPending = false;
            this.changeDetector.markForCheck();
        }
    }

    private async saveStep(action: string, completedElement: number, destination: number) {
        const env = this.configService.environment;
        const finish = action === 'Finish';
        const completed = this.task.getElementIndex(completedElement);
        const {elementType, elementIndex} = completed;
        const document = elementType === 'S' ? this.documentComponent.get(elementIndex) : undefined;

        this.task.elementsAccesses[completedElement]++;
        if (document && !this.task.isCountdownExpired(elementIndex)) document.countdown?.pause();
        this.computeTimestamps(completedElement);

        if (document && this.task.settings.annotator?.type === 'options') {
            document.annotatorOptions.first?.handleNotes();
        }

        const records: Record<string, any>[] = [];
        if (elementType === 'Q') {
            records.push(this.task.buildTaskQuestionnairePayload(
                completed, this.questionnairesForm[elementIndex].value, action
            ));
        } else if (elementType === 'S') {
            const countdownMs = this.task.hasCountdown(elementIndex) ? document?.countdown?.i().value : null;
            const countdown = countdownMs == null ? null : Math.round(countdownMs / 1000);
            const additionalAnswers = this.task.collectAdditionalAssessmentAnswers(
                this.documentsFormsAdditional[elementIndex]
            );

            records.push(this.task.buildTaskDocumentPayload(
                completed, this.documentsForm[elementIndex].value, additionalAnswers, countdown, action
            ));
        }

        const qualityChecks = finish ? this.performQualityChecks() : null;
        let successful = !!qualityChecks?.globalOutcome;
        const position = finish && !successful ? this.computeJumpIndex() : destination;
        if (records.length) records[0]['info']['position'] = position;
        if (finish) records.push(this.task.buildQualityChecksPayload(qualityChecks));

        if (this.worker.identifier != null && records.length) {
            if (this.participation.enabled) {
                const view = await this.participation.write('save', {
                    records, position, attempt: this.task.tryCurrent, ...(finish ? {successful} : {})
                });
                this.applyParticipation(view);
                if (finish) {
                    successful = view.state === 'paid';
                    if (successful) await this.loadCompletionToken();
                }
            } else {
                for (const record of records) {
                    await this.dynamoDBService.insertDataRecord(env, this.worker, this.task, record);
                }
                this.worker.setParameter('position_current', String(position));
                if (finish) {
                    const triesLeft = Math.max(0, this.task.settings.allowed_tries - this.task.tryCurrent);
                    this.worker.setParameter('time_completion', new Date().toUTCString());
                    this.worker.setParameter('paid', String(successful));
                    this.worker.setParameter('in_progress', String(!successful));
                    if (!successful) {
                        this.worker.setParameter('try_left', String(triesLeft));
                        this.worker.setParameter('try_current', String(this.task.tryCurrent));
                    }
                    const status = successful ? StatusCodes.TASK_SUCCESSFUL :
                        triesLeft > 0 ? StatusCodes.TASK_FAILED_WITH_TRIES : StatusCodes.TASK_FAILED_NO_TRIES;
                    await this.dynamoDBService.updateWorkerAcl(env, this.worker, status);
                } else {
                    await this.dynamoDBService.insertACLRecordWorkerID(env, this.worker);
                }
            }
        }

        if (finish) {
            this.sectionService.taskSuccessful = successful;
            this.sectionService.taskFailed = !successful;
            this.sectionService.taskCompleted = true;
            return;
        }

        this.reachedSteps.add(destination);
        this.task.timestampsStart[destination].push(Date.now() / 1000);
        this.selectTaskStep(destination);
        if (destination !== completedElement) {
            requestAnimationFrame(() => {
                if (this.stepper?.selectedIndex === destination) {
                    this.stepperHost?.scrollIntoView({block: 'start', behavior: 'instant'});
                }
            });
        }

        const next = this.task.getElementIndex(destination);
        const title = env.taskTitle !== 'none' ? env.taskTitle : env.taskName;
        this.titleService.setTitle(`${title}: ${next.elementType}${destination}`);
    }

    public computeTimestamps(completedElement: number) {
        this.task.timestampsEnd[completedElement].push(Date.now() / 1000);
        for (let i = 0; i < this.task.getElementsNumber(); i++) {
            let totalSecondsElapsed = 0;
            for (let k = 0; k < this.task.timestampsEnd[i].length; k++) {
                if (this.task.timestampsStart[i][k] !== null && this.task.timestampsEnd[i][k] !== null) {
                    totalSecondsElapsed += Number(this.task.timestampsEnd[i][k]) - Number(this.task.timestampsStart[i][k]);
                }
            }
            this.task.timestampsElapsed[i] = totalSecondsElapsed;
        }
    }


    public showSnackbar(message, action, duration) {
        this.snackBar.open(message, action, {
            duration: duration,
        });
    }

    /* ------------------------------------------------------
       Global loader stop (idempotent).
       - Double rAF: stop after layout & paint of the new branch.
       - Drain a few times in case upstream incremented multiple times.
       ------------------------------------------------------ */
    private stopGlobalOnNextPaint(): void {
        if (this.overlayStopped) return;
        const stop = () => {
            for (let i = 0; i < 3; i++) {
                try {
                    this.ngx.stopLoader('global');
                } catch {
                    break;
                }
            }
            this.overlayStopped = true;
        };
        requestAnimationFrame(() => requestAnimationFrame(stop));
    }

    /** Runs async work under the global overlay. Always stops it (finally). */
    private async withGlobalOverlay<T>(work: () => Promise<T>): Promise<T> {
        /* Start overlay (named instance kept consistent with other calls) */
        try {
            this.ngx.startLoader('global');
        } catch {
            this.ngx.start?.();
        }

        try {
            return await work();
        } finally {
            /* Always stop, even if the task throws */
            try {
                this.ngx.stopLoader('global');
            } catch {
                this.ngx.stop?.();
            }
        }
    }

}
