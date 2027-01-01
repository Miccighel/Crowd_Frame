/* ============================================================================
 * AdminComponent
 * ----------------------------------------------------------------------------
 * Purpose
 *  • Minimal, robust admin console:
 *      - ACL: view ACL table rows (via GSI scan), client-side filter, paginate
 *      - DATA: query rows by identifier, client-side filter, paginate
 *              + load-all (per identifier) + global scan + bulk delete
 *      - Storage: list & delete private-bucket objects scoped to task/batch
 *      - Health: compare ACL vs hits.json and apply fixes
 *      - Generator: mounted lazily to avoid perf issues when not in use
 *
 * Notes
 *  • Cognito verifies login in both development and production builds.
 *  • Prefer small, deterministic, maintainable logic over cleverness here.
 *  • Tables use fixed columns for “at-a-glance” + expandable Details to show all attrs.
 * ========================================================================== */

import {
    AfterViewInit,
    ChangeDetectionStrategy,
    ChangeDetectorRef,
    Component,
    OnInit,
    OnDestroy
} from '@angular/core';
import {
    UntypedFormBuilder,
    UntypedFormControl,
    UntypedFormGroup,
    Validators
} from '@angular/forms';
import {MatSnackBar} from '@angular/material/snack-bar';
import {HttpClient} from '@angular/common/http';

/* UI + utils */
import {NgxUiLoaderService} from 'ngx-ui-loader';

/* App services */
import {ConfigService} from '../../services/config.service';
import {S3Service, S3Config} from '../../services/aws/s3.service';
import {DynamoDBService} from '../../services/aws/dynamodb.service';
import {AdminAuthService} from '../../services/aws/admin-auth.service';
import {firstValueFrom, Subscription} from 'rxjs';

/* Tabs order/type */
type Panel = 'acl' | 'data' | 'storage' | 'health' | 'generator';

/* ACL and DATA list rows */
interface SimpleRow {
    id: string;                    /* stable trackBy key (unit_id / identifier+sequence / fallback) */
    raw: Record<string, any>;      /* original item as returned by DDB DocumentClient */
}

/* Pagination + filter state for a simple table */
interface SimpleTableState {
    loading: boolean;
    error?: string;
    items: SimpleRow[];            /* all fetched items */
    view: SimpleRow[];             /* filtered items (client-side) */
    lastEvaluatedKey?: any;        /* DDB paging cursor */
    filter: string;
}

/* Private bucket table state */
interface S3Row {
    id: string;
    key: string;
    size: number;
    lastModified?: string;
    storageClass?: string;
    etag?: string;
    selected: boolean;
}

interface StorageState {
    isLoading: boolean;
    error?: string;
    items: S3Row[];
    view: S3Row[];
    filter: string;
    prefix: string;                /* computed from env.taskName/env.batchName */
    sortKey?: 'key' | 'size';
    sortDir: 'asc' | 'desc' | null;
    nextToken?: string;
}

/* Health mismatch row */
interface MismatchRow {
    unitId: string;
    aclTokenInput?: string;
    aclTokenOutput?: string;
    newTokenInput?: string;
    newTokenOutput?: string;
    recommend: 'adopt' | 'release' | 'none';
    selected?: boolean;
    rawAclItem?: any;
}

@Component({
    selector: 'app-admin',
    templateUrl: './admin.component.html',
    styleUrls: ['./admin.component.scss'],
    changeDetection: ChangeDetectionStrategy.OnPush,
    providers: [ConfigService, S3Service, DynamoDBService, AdminAuthService],
    standalone: false
})
export class AdminComponent implements OnInit, AfterViewInit, OnDestroy {

    /* ───────────────────────────── Login state ───────────────────────────── */

    /* The admin and its generator share a separate AWS session. */
    loginForm: UntypedFormGroup;
    usernameControl = new UntypedFormControl('', [Validators.required]);
    passwordControl = new UntypedFormControl('', [Validators.required]);
    loginAttempted = false;
    loginGranted = false;
    loginPending = false;
    loginError = '';
    admissionsPaused?: boolean;
    admissionsPending = false;
    sharedRecordsDelete = false;

    /* Sidebar + content */
    activePanel: Panel = 'acl';                /* default to ACL */
    get sharedAdministrator(): boolean {
        return !!this.configService.environment.generator_api_endpoint;
    }
    get canDeleteRecords(): boolean {
        return !this.sharedAdministrator || this.sharedRecordsDelete;
    }
    mount = {generator: false};               /* lazy-mount generator tab */
    private readonly ADMIN_LOADER_ID = 'admin';
    private authSubscription?: Subscription;
    private destroyed = false;

    /* ───────────────────────────── Health state ──────────────────────────── */

    deploymentMismatches: MismatchRow[] = [];
    healthChecked = false;
    isScanning = false;

    /* ───────────────────────────── ACL table ─────────────────────────────── */

    /* Fixed columns + expandable details, DDB scan via GSI, client filter */
    aclTable: SimpleTableState = {
        loading: false,
        error: undefined,
        items: [],
        view: [],
        lastEvaluatedKey: undefined,
        filter: ''
    };

    /* ───────────────────────────── DATA table ────────────────────────────── */

    dataTable: SimpleTableState & { identifierCtrl: UntypedFormControl; identifier?: string } = {
        loading: false,
        error: undefined,
        items: [],
        view: [],
        lastEvaluatedKey: undefined,
        filter: '',
        identifierCtrl: new UntypedFormControl('')
    };

    /* ───────────────────────────── Storage table ─────────────────────────── */

    storageState: StorageState = {
        isLoading: false,
        error: undefined,
        items: [],
        view: [],
        filter: '',
        prefix: '',                 /* read-only scope; calculated on tab enter */
        sortKey: 'key',
        sortDir: 'asc',
        nextToken: undefined
    };

    /* Debounce timers for input filters (keep CD calm) */
    private aclFilterTimer: any;
    private dataFilterTimer: any;
    private storageFilterTimer: any;

    /* Expand/collapse sets for Details rows */
    expandedAcl = new Set<string>();
    expandedData = new Set<string>();

    /* Selection for DATA rows (by row.id) */
    selectedDataIds = new Set<string>();

    constructor(
        private readonly cdr: ChangeDetectorRef,
        private readonly overlay: NgxUiLoaderService,
        private readonly auth: AdminAuthService,
        private readonly s3: S3Service,
        private readonly ddb: DynamoDBService,
        private readonly configService: ConfigService,
        private readonly formBuilder: UntypedFormBuilder,
        private readonly snackbar: MatSnackBar,
        private readonly http: HttpClient
    ) {
        /* Reactive form init */
        this.loginForm = this.formBuilder.group({
            username: this.usernameControl,
            password: this.passwordControl
        });
    }

    /* ───────────────────────────── Lifecycle ─────────────────────────────── */

    ngOnInit(): void {
        this.authSubscription = this.auth.sessionEnded.subscribe(() => {
            this.clearWorkspace();
            this.loginError = $localize`:@@adminLoginExpired:Your session has expired. Please sign in again.`;
            this.loginAttempted = true;
            this.cdr.markForCheck();
        });
    }

    ngOnDestroy(): void {
        this.destroyed = true;
        this.overlay.stopLoader(this.ADMIN_LOADER_ID);
        this.authSubscription?.unsubscribe();
        this.auth.destroy();
        this.s3.resetClients();
        this.ddb.resetClients();
        clearTimeout(this.aclFilterTimer);
        clearTimeout(this.dataFilterTimer);
        clearTimeout(this.storageFilterTimer);
    }

    ngAfterViewInit(): void {
        /* Drain overlay if it was pre-started */
        requestAnimationFrame(() => {
            try {
                this.overlay.stopLoader(this.ADMIN_LOADER_ID);
            } catch { /* noop */ }
        });
    }

    /* ───────────────────────────── UI helpers ────────────────────────────── */

    setActivePanel(next: Panel) {
        if (!this.loginGranted) return;
        this.activePanel = next;

        /* Lazy-mount generator to avoid heavy initialization on initial load */
        if (next !== 'generator') {
            this.mount.generator = false;
            /* Cloning reads another batch; admin operations use the deployed batch. */
            this.configService.resetTaskNames();
        }
        if (next === 'generator') {
            Promise.resolve().then(() => {
                if (!this.loginGranted || this.destroyed || this.activePanel !== 'generator') return;
                this.mount.generator = true;
                this.cdr.markForCheck();
            });
        }

        /* Storage: lock scope to current task/batch and load a fresh page */
        if (next === 'storage') {
            this.storageState.prefix = this.currentStoragePrefix();
            this.reloadStorage();
        }

        /* ACL: trigger first load on first visit */
        if (next === 'acl' && this.aclTable.items.length === 0 && !this.aclTable.loading) {
            this.reloadAcl();
        }

        this.cdr.markForCheck();
    }

    private showToast(message: string, durationMs: number): void {
        this.snackbar.open(message, $localize`:@@adminToastDismiss:Dismiss`, {duration: durationMs});
    }

    /* ───────────────────────────── Auth ──────────────────────────────────── */

    async verifyAdminCredentials(username: string, password: string): Promise<void> {
        if (this.loginPending || this.loginGranted) return;
        this.loginForm.patchValue({username, password});
        if (!this.loginForm.valid) {
            this.showToast($localize`:@@adminLoginMissingFields:Please fill in all fields.`, 4000);
            return;
        }

        this.loginPending = true;
        this.loginError = '';
        this.overlay.startLoader(this.ADMIN_LOADER_ID);
        try {
            await this.auth.signIn(username, password);
            if (this.destroyed) return;
            this.loginGranted = true;
            this.loginAttempted = true;
            this.showToast($localize`:@@adminLoginSuccess:Login successful. Welcome back, ${username}:username:.`, 5000);
            this.setActivePanel(this.sharedAdministrator ? 'generator' : 'acl');
            if (this.sharedAdministrator) {
                void this.updateAdmissions();
                void this.loadRecordPermissions();
            }
        } catch (error: any) {
            this.loginAttempted = true;
            this.loginError = ['NotAuthorizedException', 'UserNotFoundException'].includes(error?.name)
                ? $localize`:@@adminLoginInvalidCredentials:Invalid credentials.`
                : error?.message || $localize`:@@adminLoginFailed:Login unsuccessful. Please retry.`;
        } finally {
            this.passwordControl.reset('');
            this.loginPending = false;
            if (!this.destroyed) {
                this.overlay.stopLoader(this.ADMIN_LOADER_ID);
                this.cdr.markForCheck();
            }
        }
    }

    async logout(): Promise<void> {
        this.clearWorkspace();
        this.loginAttempted = false;
        this.loginError = '';
        this.cdr.markForCheck();
        await this.auth.signOut();
    }

    async updateAdmissions(paused?: boolean): Promise<void> {
        const request = this.configService.environment.generator_request;
        if (!this.loginGranted || !request || this.admissionsPending) return;
        const sessionIsCurrent = this.captureSession();
        this.admissionsPending = true;
        this.cdr.markForCheck();
        try {
            const scope = this.configService.deployedBatch;
            const state = await request(paused === undefined
                ? {operation: 'admissions', ...scope}
                : {operation: 'set_admissions', ...scope, paused}) as {available: boolean; paused?: boolean};
            if (sessionIsCurrent()) this.admissionsPaused = state.available ? state.paused : undefined;
        } catch {
            if (sessionIsCurrent()) {
                this.showToast($localize`:@@admissionsRequestFailed:Could not check or update enrollment.`, 4000);
            }
        } finally {
            if (sessionIsCurrent()) {
                this.admissionsPending = false;
                this.cdr.markForCheck();
            }
        }
    }

    private async loadRecordPermissions(): Promise<void> {
        const request = this.configService.environment.generator_request;
        if (!request) return;
        const sessionIsCurrent = this.captureSession();
        try {
            const permissions = await request({operation: 'record_permissions', ...this.configService.deployedBatch}) as {delete?: boolean};
            if (sessionIsCurrent()) this.sharedRecordsDelete = permissions.delete === true;
        } catch {
            // Deployments with an older Generator API still provide read access.
            if (sessionIsCurrent()) this.sharedRecordsDelete = false;
        } finally {
            if (sessionIsCurrent()) this.cdr.markForCheck();
        }
    }

    private captureSession(): () => boolean {
        const sessionId = this.configService.environment.aws_credentials_id;
        return () => this.loginGranted && !this.destroyed &&
            !!sessionId && sessionId === this.configService.environment.aws_credentials_id;
    }

    private clearWorkspace(): void {
        this.loginGranted = false;
        this.admissionsPaused = undefined;
        this.admissionsPending = false;
        this.sharedRecordsDelete = false;
        this.mount.generator = false;
        this.configService.resetTaskNames();
        this.aclTable.items = this.aclTable.view = [];
        this.dataTable.items = this.dataTable.view = [];
        this.storageState.items = this.storageState.view = [];
        for (const table of [this.aclTable, this.dataTable]) {
            table.loading = false;
            table.lastEvaluatedKey = undefined;
            table.error = undefined;
            table.filter = '';
        }
        this.dataTable.identifierCtrl.reset('', {emitEvent: false});
        this.dataTable.identifier = undefined;
        this.storageState.isLoading = false;
        this.storageState.nextToken = undefined;
        this.storageState.error = undefined;
        this.storageState.filter = '';
        this.deploymentMismatches = [];
        this.healthChecked = false;
        this.isScanning = false;
        this.overlay.stopLoader(this.ADMIN_LOADER_ID);
        this.selectedDataIds.clear();
        this.expandedAcl.clear();
        this.expandedData.clear();
        this.s3.resetClients();
        this.ddb.resetClients();
    }

    /* ───────────────────────────── ACL (simple) ──────────────────────────── */

    async reloadAcl(): Promise<void> {
        if (!this.loginGranted || this.aclTable.loading) return;
        this.aclTable.items = [];
        this.aclTable.view = [];
        this.aclTable.lastEvaluatedKey = undefined;
        await this.loadMoreAcl();
    }

    async loadMoreAcl(): Promise<void> {
        if (!this.loginGranted || this.aclTable.loading) return;

        const sessionIsCurrent = this.captureSession();
        this.aclTable.loading = true;
        this.aclTable.error = undefined;
        this.cdr.markForCheck();

        try {
            /* Scan via unit_id-index for deterministic iteration */
            const page = await this.ddb.scanACLRecordUnitId(
                this.configService.environment,
                null,
                this.aclTable.lastEvaluatedKey ?? null,
                true
            );

            if (!sessionIsCurrent()) return;

            const appended = (page.Items ?? []).map((raw: any, i: number) => ({
                id: this.stableAclRowId(raw, this.aclTable.items.length + i),
                raw
            } as SimpleRow));

            this.aclTable.items = [...this.aclTable.items, ...appended];
            this.aclTable.lastEvaluatedKey = page.LastEvaluatedKey;
            this.recomputeAclView();
        } catch (err: any) {
            if (!sessionIsCurrent()) return;
            console.error('[Admin] ACL load error:', err);
            this.aclTable.error = err?.message || String(err);
        } finally {
            if (sessionIsCurrent()) {
                this.aclTable.loading = false;
                this.cdr.markForCheck();
            }
        }
    }

    private stableAclRowId(item: any, idx: number): string {
        const identifier = readStr(item, 'identifier');
        const address = readStr(item, 'ip_address');
        return identifier && address ? JSON.stringify([identifier, address]) : `acl-${idx}`;
    }

    onAclFilterChanged(value: string) {
        this.aclTable.filter = value || '';
        clearTimeout(this.aclFilterTimer);
        this.aclFilterTimer = setTimeout(() => {
            this.recomputeAclView();
            this.cdr.markForCheck();
        }, 80);
    }

    private recomputeAclView() {
        const needle = (this.aclTable.filter || '').trim().toLowerCase();
        const source = this.aclTable.items;
        this.aclTable.view = needle
            ? source.filter(r => JSON.stringify(r.raw).toLowerCase().includes(needle))
            : source.slice();
    }

    async deleteAclRow(row: SimpleRow): Promise<void> {
        if (!this.canDeleteRecords || !this.loginGranted) return;

        const unitId = readStr(row.raw, 'unit_id') ?? 'unknown';
        const identifier = readStr(row.raw, 'identifier') ?? 'unknown';

        const ok = confirm(
            `Delete this ACL record?\n\nunit_id = ${unitId}\nidentifier = ${identifier}\n\nThis cannot be undone.`
        );
        if (!ok) return;

        const sessionIsCurrent = this.captureSession();
        this.overlay.startLoader(this.ADMIN_LOADER_ID);
        try {
            await this.ddb.deleteItemFromTable(
                this.configService.environment,
                'ACL',
                row.raw
            );

            if (!sessionIsCurrent()) return;

            this.aclTable.items = this.aclTable.items.filter(r => r.id !== row.id);
            this.aclTable.view = this.aclTable.view.filter(r => r.id !== row.id);
            this.expandedAcl.delete(row.id);

            this.showToast('ACL record deleted.', 2500);
        } catch (err) {
            if (!sessionIsCurrent()) return;
            console.error('[Admin] deleteAclRow error:', err);
            this.showToast('Failed to delete ACL record. See console for details.', 4000);
        } finally {
            if (sessionIsCurrent()) {
                this.overlay.stopLoader(this.ADMIN_LOADER_ID);
                this.cdr.markForCheck();
            }
        }
    }

    /* ───────────────────────────── DATA (simple) ─────────────────────────── */

    async reloadData(): Promise<void> {
        if (!this.loginGranted || this.dataTable.loading) return;
        const identifier = String(this.dataTable.identifierCtrl.value || '').trim();
        if (!identifier) {
            this.showToast('Enter a worker ID to load records.', 2500);
            return;
        }

        this.dataTable.items = [];
        this.dataTable.view = [];
        this.dataTable.identifier = identifier;
        this.dataTable.lastEvaluatedKey = undefined;
        this.selectedDataIds.clear();
        await this.loadMoreData();
    }

    async loadMoreData(): Promise<void> {
        if (!this.loginGranted || this.dataTable.loading) return;

        const identifier = this.dataTable.identifier;
        if (!identifier) return;

        const sessionIsCurrent = this.captureSession();
        this.dataTable.loading = true;
        this.dataTable.error = undefined;
        this.cdr.markForCheck();

        try {
            const page = await this.ddb.getDataRecord(
                this.configService.environment,
                identifier,
                null,
                this.dataTable.lastEvaluatedKey ?? null
            );

            if (!sessionIsCurrent()) return;

            const appended = (page.Items ?? []).map((raw: any, i: number) => ({
                id: this.stableDataRowId(raw, this.dataTable.items.length + i),
                raw
            } as SimpleRow));

            this.dataTable.items = [...this.dataTable.items, ...appended];
            this.dataTable.lastEvaluatedKey = page.LastEvaluatedKey;
            this.recomputeDataView();
        } catch (err: any) {
            if (!sessionIsCurrent()) return;
            console.error('[Admin] DATA load error:', err);
            this.dataTable.error = err?.message || String(err);
        } finally {
            if (sessionIsCurrent()) {
                this.dataTable.loading = false;
                this.cdr.markForCheck();
            }
        }
    }

    private stableDataRowId(item: any, idx: number): string {
        /* Prefer identifier+sequence; otherwise identifier; fallback to index */
        const id = readStr(item, 'identifier');
        const seq = readStr(item, 'sequence');
        return (id && seq) ? `${id}::${seq}` : (id ?? `data-${idx}`);
    }

    async loadAllData(): Promise<void> {
        if (!this.loginGranted || this.dataTable.loading) return;

        const identifier = String(this.dataTable.identifierCtrl.value || '').trim();
        if (!identifier) {
            this.showToast('Enter a worker ID to load records.', 2500);
            return;
        }

        const sessionIsCurrent = this.captureSession();
        this.overlay.startLoader(this.ADMIN_LOADER_ID);
        try {
            this.dataTable.items = [];
            this.dataTable.view = [];
            this.dataTable.identifier = identifier;
            this.dataTable.lastEvaluatedKey = undefined;
            this.selectedDataIds.clear();

            await this.loadMoreData();  /* first page */

            while (sessionIsCurrent() && this.dataTable.lastEvaluatedKey && !this.dataTable.error) {
                await this.loadMoreData();
            }

            if (sessionIsCurrent() && !this.dataTable.error) {
                this.showToast(`Loaded ${this.dataTable.items.length} DATA record(s) for "${identifier}".`, 3000);
            }
        } finally {
            if (sessionIsCurrent()) {
                this.overlay.stopLoader(this.ADMIN_LOADER_ID);
                this.cdr.markForCheck();
            }
        }
    }

    async loadAllDataGlobal(): Promise<void> {
        if (this.sharedAdministrator || !this.loginGranted || this.dataTable.loading) return;

        const ok = confirm(
            'Scan all DATA records in the table?\n\nThis may fetch a large number of items.'
        );
        if (!ok) return;

        const sessionIsCurrent = this.captureSession();
        this.dataTable.loading = true;
        this.dataTable.error = undefined;
        this.dataTable.items = [];
        this.dataTable.view = [];
        this.dataTable.identifier = undefined;
        this.dataTable.lastEvaluatedKey = undefined;
        this.selectedDataIds.clear();
        this.overlay.startLoader(this.ADMIN_LOADER_ID);
        this.cdr.markForCheck();

        try {
            let startKey: Record<string, unknown> | undefined = undefined;

            do {
                const page = await this.ddb.scanTable(
                    this.configService.environment,
                    'DATA',
                    200,
                    startKey
                );

                if (!sessionIsCurrent()) return;

                const baseIndex = this.dataTable.items.length;
                const appended: SimpleRow[] = (page.Items ?? []).map((raw: any, i: number) => ({
                    id: this.stableDataRowId(raw, baseIndex + i),
                    raw
                }));

                this.dataTable.items = [...this.dataTable.items, ...appended];
                this.recomputeDataView();
                this.cdr.markForCheck();

                startKey = page.LastEvaluatedKey;
            } while (startKey);

            this.showToast(`Loaded ${this.dataTable.items.length} DATA record(s).`, 3000);
        } catch (err: any) {
            if (!sessionIsCurrent()) return;
            console.error('[Admin] DATA global scan error:', err);
            this.dataTable.error = err?.message || String(err);
            this.showToast('Global DATA scan failed. See console for details.', 4000);
        } finally {
            if (sessionIsCurrent()) {
                this.dataTable.loading = false;
                this.dataTable.lastEvaluatedKey = undefined;
                this.overlay.stopLoader(this.ADMIN_LOADER_ID);
                this.cdr.markForCheck();
            }
        }
    }

    onDataFilterChanged(value: string) {
        this.dataTable.filter = value || '';
        clearTimeout(this.dataFilterTimer);
        this.dataFilterTimer = setTimeout(() => {
            this.recomputeDataView();
            this.cdr.markForCheck();
        }, 80);
    }

    private recomputeDataView() {
        const needle = (this.dataTable.filter || '').trim().toLowerCase();
        const source = this.dataTable.items;
        this.dataTable.view = needle
            ? source.filter(r => JSON.stringify(r.raw).toLowerCase().includes(needle))
            : source.slice();
    }

    isDataRowSelected(id: string): boolean {
        return this.selectedDataIds.has(id);
    }

    toggleDataRowSelection(row: SimpleRow, checked: boolean): void {
        if (checked) {
            this.selectedDataIds.add(row.id);
        } else {
            this.selectedDataIds.delete(row.id);
        }
        this.cdr.markForCheck();
    }

    dataAllSelected(): boolean {
        return this.dataTable.view.length > 0 &&
            this.dataTable.view.every(r => this.selectedDataIds.has(r.id));
    }

    dataToggleAll(checked: boolean): void {
        if (checked) {
            for (const r of this.dataTable.view) {
                this.selectedDataIds.add(r.id);
            }
        } else {
            for (const r of this.dataTable.view) {
                this.selectedDataIds.delete(r.id);
            }
        }
        this.cdr.markForCheck();
    }

    dataHasSelection(): boolean {
        return this.selectedDataIds.size > 0;
    }

    /* Copy JSON (shared by ACL/DATA tables) */
    copyRowJson(row: { raw: any }): void {
        const text = JSON.stringify(row.raw, null, 2);
        if (navigator?.clipboard?.writeText) {
            navigator.clipboard.writeText(text).then(() => this.showToast('JSON copied.', 1500));
        } else {
            const ta = document.createElement('textarea');
            ta.value = text;
            document.body.appendChild(ta);
            ta.select();
            document.execCommand('copy');
            document.body.removeChild(ta);
            this.showToast('JSON copied.', 1500);
        }
    }

    async deleteDataRow(row: SimpleRow): Promise<void> {
        if (!this.canDeleteRecords || !this.loginGranted) return;

        const identifier = readStr(row.raw, 'identifier') ?? 'unknown';
        const sequence = readStr(row.raw, 'sequence') ?? 'unknown';

        const ok = confirm(
            `Delete this DATA record?\n\nidentifier = ${identifier}\nsequence = ${sequence}\n\nThis cannot be undone.`
        );
        if (!ok) return;

        const sessionIsCurrent = this.captureSession();
        this.overlay.startLoader(this.ADMIN_LOADER_ID);
        try {
            await this.ddb.deleteItemFromTable(
                this.configService.environment,
                'DATA',
                row.raw
            );

            if (!sessionIsCurrent()) return;

            this.dataTable.items = this.dataTable.items.filter(r => r.id !== row.id);
            this.dataTable.view = this.dataTable.view.filter(r => r.id !== row.id);
            this.expandedData.delete(row.id);
            this.selectedDataIds.delete(row.id);

            this.showToast('DATA record deleted.', 2500);
            this.cdr.markForCheck();
        } catch (err) {
            if (!sessionIsCurrent()) return;
            console.error('[Admin] deleteDataRow error:', err);
            this.showToast('Failed to delete DATA record. See console for details.', 4000);
        } finally {
            if (sessionIsCurrent()) {
                this.overlay.stopLoader(this.ADMIN_LOADER_ID);
            }
        }
    }

    async deleteSelectedData(): Promise<void> {
        if (this.sharedAdministrator || !this.loginGranted || this.selectedDataIds.size === 0) return;

        const identifier = this.dataTable.identifier || 'current selection';
        const total = this.selectedDataIds.size;

        const ok = confirm(
            `Delete ${total} DATA record(s) for "${identifier}"?\n\nThis cannot be undone.`
        );
        if (!ok) return;

        const sessionIsCurrent = this.captureSession();
        this.overlay.startLoader(this.ADMIN_LOADER_ID);

        const deletedIds = new Set<string>();
        let failed = 0;

        try {
            const rowsToDelete = this.dataTable.items.filter(r => this.selectedDataIds.has(r.id));

            for (const row of rowsToDelete) {
                if (!sessionIsCurrent()) return;
                try {
                    await this.ddb.deleteItemFromTable(
                        this.configService.environment,
                        'DATA',
                        row.raw
                    );
                    deletedIds.add(row.id);
                } catch (err) {
                    console.error('[Admin] deleteSelectedData error on row', row.id, err);
                    failed++;
                }
            }

            if (!sessionIsCurrent()) return;
            this.dataTable.items = this.dataTable.items.filter(r => !deletedIds.has(r.id));
            this.recomputeDataView();
            for (const id of deletedIds) {
                this.selectedDataIds.delete(id);
                this.expandedData.delete(id);
            }

            this.showToast(
                `Deleted ${deletedIds.size} DATA record(s).${failed ? ' Failed: ' + failed : ''}`,
                4000
            );
            this.cdr.markForCheck();
        } finally {
            if (sessionIsCurrent()) {
                this.overlay.stopLoader(this.ADMIN_LOADER_ID);
            }
        }
    }

    /* Details row helpers (ACL/DATA) */
    toggleAclExpand(id: string) {
        if (this.expandedAcl.has(id)) this.expandedAcl.delete(id);
        else this.expandedAcl.add(id);
    }

    isAclExpanded(id: string): boolean {
        return this.expandedAcl.has(id);
    }

    toggleDataExpand(id: string) {
        if (this.expandedData.has(id)) this.expandedData.delete(id);
        else this.expandedData.add(id);
    }

    isDataExpanded(id: string): boolean {
        return this.expandedData.has(id);
    }

    /* Returns sorted key/value pairs for display (top-level only) */
    entriesOf(obj: any): Array<{ key: string; value: string }> {
        if (!obj || typeof obj !== 'object') return [];
        const keys = Object.keys(obj).sort((a, b) => a.localeCompare(b));
        return keys.map(key => ({key, value: this.formatValue(obj[key])}));
    }

    private formatValue(v: any): string {
        if (v === undefined) return 'undefined';
        if (v === null) return 'null';
        if (typeof v === 'object') {
            try {
                return JSON.stringify(v);
            } catch {
                return String(v);
            }
        }
        return String(v);
    }

    /* ───────────────────────────── Storage (scoped) ──────────────────────── */

    private recomputeStorageView(): void {
        const s = this.storageState;
        const needle = (s.filter || '').trim().toLowerCase();

        let arr = needle ? s.items.filter(r => r.key.toLowerCase().includes(needle)) : [...s.items];

        if (s.sortKey && s.sortDir) {
            const dir = s.sortDir === 'asc' ? 1 : -1;
            const value = (r: S3Row) => (s.sortKey === 'size' ? r.size : r.key);
            arr.sort((a, b) => {
                const va = value(a) as any, vb = value(b) as any;
                return (typeof va === 'number' ? (va - vb) : String(va).localeCompare(String(vb))) * dir;
            });
        }

        s.view = arr;
    }

    onStorageFilterChanged(value: string) {
        this.storageState.filter = value;
        clearTimeout(this.storageFilterTimer);
        this.storageFilterTimer = setTimeout(() => {
            this.recomputeStorageView();
            this.cdr.markForCheck();
        }, 120);
    }

    toggleStorageSort(column: 'key' | 'size') {
        const s = this.storageState;
        if (s.sortKey !== column) {
            s.sortKey = column;
            s.sortDir = 'asc';
        } else {
            s.sortDir = s.sortDir === 'asc' ? 'desc' : (s.sortDir === 'desc' ? null : 'asc');
            if (!s.sortDir) s.sortKey = undefined;
        }
        this.recomputeStorageView();
        this.cdr.markForCheck();
    }

    storageAllSelected(): boolean {
        return this.storageState.view.length > 0 && this.storageState.view.every(r => r.selected);
    }

    storageToggleAll(checked: boolean) {
        for (const r of this.storageState.view) r.selected = checked;
    }

    storageHasSelection(): boolean {
        return this.storageState.items.some(r => r.selected);
    }

    async reloadStorage(): Promise<void> {
        /* Recompute prefix each time (task/batch may have changed) */
        this.storageState.prefix = this.currentStoragePrefix();
        this.storageState.nextToken = undefined;
        this.storageState.items = [];
        await this.loadStoragePage(true);
    }

    async loadMoreStorage(): Promise<void> {
        if (!this.storageState.nextToken && this.storageState.items.length > 0) return;
        await this.loadStoragePage(false);
    }

    private async loadStoragePage(reset: boolean): Promise<void> {
        if (!this.loginGranted || this.storageState.isLoading) return;
        const sessionIsCurrent = this.captureSession();
        this.storageState.isLoading = true;
        this.storageState.error = undefined;
        this.cdr.markForCheck();

        try {
            const env = this.configService.environment as S3Config;
            const res = await this.s3.listPrivateObjects(env, {
                prefix: this.storageState.prefix || '',
                continuationToken: reset ? undefined : this.storageState.nextToken,
                maxKeys: 200
            });

            if (!sessionIsCurrent()) return;

            const objs: S3Row[] = (res?.Contents ?? [])
                .filter((o: any) => (o?.Key || '').startsWith(this.storageState.prefix)) // hard-scope
                .map((o: any) => ({
                    id: String(o.Key),
                    key: String(o.Key),
                    size: Number(o.Size ?? 0),
                    lastModified: o.LastModified ? new Date(o.LastModified).toISOString() : undefined,
                    storageClass: o.StorageClass,
                    etag: o.ETag,
                    selected: false
                }));

            this.storageState.items = reset ? objs : [...this.storageState.items, ...objs];
            this.storageState.nextToken = res?.NextContinuationToken;

            this.recomputeStorageView();
        } catch (err: any) {
            if (!sessionIsCurrent()) return;
            console.error('[AdminComponent] listPrivateObjects error:', err);
            this.storageState.error = err?.message || String(err);
            this.showToast('Listing failed. See console for details.', 4000);
        } finally {
            if (sessionIsCurrent()) {
                this.storageState.isLoading = false;
                this.cdr.markForCheck();
            }
        }
    }

    async deleteSelectedStorage(): Promise<void> {
        if (!this.loginGranted || this.sharedAdministrator) return;
        const keys = this.storageState.items.filter(r => r.selected).map(r => r.key);
        if (keys.length === 0) return;

        const prefix = this.currentStoragePrefix();
        const scoped = keys.filter(k => k.startsWith(prefix));
        const skipped = keys.length - scoped.length;

        if (scoped.length === 0) {
            this.showToast('No in-scope objects to delete.', 2500);
            return;
        }

        const ok = confirm(`Delete ${scoped.length} object(s) under "${prefix}"?\nThis cannot be undone.`);
        if (!ok) return;

        const sessionIsCurrent = this.captureSession();
        this.overlay.startLoader(this.ADMIN_LOADER_ID);
        try {
            const env = this.configService.environment as S3Config;
            const deleted = await this.s3.deletePrivateObjects(env, scoped);
            if (!sessionIsCurrent()) return;
            const failed = scoped.length - deleted;
            this.showToast(
                `Deleted ${deleted} object(s).${failed ? ' Failed: ' + failed + '.' : ''}` +
                (skipped ? ` Skipped ${skipped} out-of-scope object(s).` : ''),
                failed ? 4000 : 2500
            );
            await this.reloadStorage();
        } catch (err) {
            if (!sessionIsCurrent()) return;
            console.error('[AdminComponent] deletePrivateObjects error:', err);
            this.showToast('Delete failed. See console for details.', 4000);
        } finally {
            if (sessionIsCurrent()) {
                this.overlay.stopLoader(this.ADMIN_LOADER_ID);
            }
        }
    }

    /* Build read-only storage prefix from current env (task/batch only) */
    private currentStoragePrefix(): string {
        const env = this.configService.environment as S3Config;
        const task = String(env.taskName || '').replace(/^\/|\/$/g, '');
        const batch = String(env.batchName || '').replace(/^\/|\/$/g, '');
        return batch ? `${task}/${batch}/` : (task ? `${task}/` : '');
    }

    /* ───────────────────────────── Health (unchanged core) ───────────────── */

    async scanDeploymentHealth(): Promise<void> {
        if (!this.loginGranted || this.isScanning) return;

        const sessionIsCurrent = this.captureSession();
        this.isScanning = true;
        this.healthChecked = false;
        this.deploymentMismatches = [];
        this.cdr.markForCheck();
        this.overlay.startLoader(this.ADMIN_LOADER_ID);

        try {
            const env = this.configService.environment;

            if (env.generator_request) {
                const mismatches = await env.generator_request({
                    operation: 'health', task: env.taskName, batch: env.batchName
                }) as MismatchRow[];
                if (sessionIsCurrent()) {
                    this.deploymentMismatches = mismatches;
                    this.healthChecked = true;
                }
                return;
            }

            /* 1) Current public IP */
            const currentPublicIp = await this.resolvePublicIp();
            if (!sessionIsCurrent()) return;

            /* 2) hits.json → map by unit_id */
            const hitsArray = await this.s3.downloadHits(env);
            if (!sessionIsCurrent()) return;
            const hitsByUnitMap = new Map<string, { tokenIn: string; tokenOut: string }>();
            for (const hit of (hitsArray ?? [])) {
                hitsByUnitMap.set(hit.unit_id, {
                    tokenIn: String(hit.token_input),
                    tokenOut: String(hit.token_output)
                });
            }

            /* 3) ACL rows for this IP (current table inferred) */
            const aclQueryResponse = await this.ddb.getACLRecordIpAddress(this.configService.environment, currentPublicIp);
            if (!sessionIsCurrent()) return;
            const aclItemsForIp: any[] = aclQueryResponse?.Items ?? [];

            /* 4) Compare → build rows */
            const mismatchRows: MismatchRow[] = [];
            for (const aclItem of aclItemsForIp) {
                const unitId = readStr(aclItem, 'unit_id');
                const aclTokenIn = readStr(aclItem, 'token_input');
                const aclTokenOut = readStr(aclItem, 'token_output');
                if (!unitId || !aclTokenIn || !aclTokenOut) continue;

                const freshTokens = hitsByUnitMap.get(unitId);
                if (!freshTokens) {
                    mismatchRows.push({
                        unitId,
                        aclTokenInput: aclTokenIn,
                        aclTokenOutput: aclTokenOut,
                        newTokenInput: '',
                        newTokenOutput: '',
                        recommend: 'release',
                        selected: true,
                        rawAclItem: aclItem
                    });
                } else if (freshTokens.tokenIn !== aclTokenIn || freshTokens.tokenOut !== aclTokenOut) {
                    mismatchRows.push({
                        unitId,
                        aclTokenInput: aclTokenIn,
                        aclTokenOutput: aclTokenOut,
                        newTokenInput: freshTokens.tokenIn,
                        newTokenOutput: freshTokens.tokenOut,
                        recommend: 'adopt',
                        selected: true,
                        rawAclItem: aclItem
                    });
                }
            }

            this.deploymentMismatches = mismatchRows;
            this.healthChecked = true;
            this.cdr.markForCheck();
        } catch (error) {
            if (!sessionIsCurrent()) return;
            console.error('[AdminComponent] scanDeploymentHealth error:', error);
            this.showToast('Scan failed. See console for details.', 5000);
        } finally {
            if (sessionIsCurrent()) {
                this.isScanning = false;
                this.overlay.stopLoader(this.ADMIN_LOADER_ID);
                this.cdr.markForCheck();
            }
        }
    }

    async applySelectedFixes(): Promise<void> {
        if (!this.loginGranted || this.sharedAdministrator) return;

        const selectedRows = this.deploymentMismatches.filter(r => r.selected && r.recommend !== 'none');
        if (selectedRows.length === 0) {
            this.showToast('Nothing selected.', 3000);
            return;
        }

        const sessionIsCurrent = this.captureSession();
        this.overlay.startLoader(this.ADMIN_LOADER_ID);

        let appliedOk = 0;
        let appliedFail = 0;

        try {
            for (const row of selectedRows) {
                if (!sessionIsCurrent()) return;
                try {
                    if (row.recommend === 'adopt') {
                        const patched = {...row.rawAclItem};
                        writeStr(patched, 'token_input', row.newTokenInput || '');
                        writeStr(patched, 'token_output', row.newTokenOutput || '');
                        await this.ddb.insertACLRecordUnitId(this.configService.environment, patched, 0, false, false);
                    } else if (row.recommend === 'release') {
                        const patched = {...row.rawAclItem};
                        writeStr(patched, 'in_progress', String(false));
                        writeStr(patched, 'time_removal', new Date().toUTCString());
                        await this.ddb.insertACLRecordUnitId(this.configService.environment, patched, 0, false, true);
                    }
                    appliedOk++;
                } catch (error) {
                    console.error('[AdminComponent] apply fix failed for', row.unitId, error);
                    appliedFail++;
                }
            }

            if (!sessionIsCurrent()) return;
            this.showToast(`Fixes applied: ${appliedOk} ok, ${appliedFail} failed.`, 5000);
            await this.scanDeploymentHealth();
        } finally {
            if (sessionIsCurrent()) {
                this.overlay.stopLoader(this.ADMIN_LOADER_ID);
                this.cdr.markForCheck();
            }
        }
    }

    /* Best-effort public IP */
    private async resolvePublicIp(): Promise<string> {
        try {
            const cfTraceText = await firstValueFrom(
                this.http.get('https://1.0.0.1/cdn-cgi/trace', {responseType: 'text'})
            );
            const ipLine = (cfTraceText || '').split('\n').find(l => l.startsWith('ip='));
            const cfIp = (ipLine || '').split('=')[1]?.trim();
            if (cfIp) return cfIp;
            throw new Error('No ip in Cloudflare trace');
        } catch {
            try {
                const ipifyJson = await firstValueFrom(
                    this.http.get<{ ip: string }>('https://api64.ipify.org?format=json')
                );
                if (ipifyJson?.ip) return ipifyJson.ip;
            } catch { /* ignore */ }
        }
        return '';
    }
}

/* ─────────────────────────── DDB marshalling helpers ─────────────────────────── */

function readStr(item: any, key: string): string | undefined {
    if (!item) return undefined;
    const value = item[key];
    if (value == null) return undefined;
    if (typeof value === 'string') return value;
    if (typeof value === 'object') {
        if (typeof (value as any).S === 'string') return (value as any).S;
        if (typeof (value as any).N === 'string') return (value as any).N;
        if (typeof (value as any).value === 'string') return (value as any).value;
    }
    return String(value);
}

/** Always write plain JS strings; DocumentClient handles marshalling. */
function writeStr(item: any, key: string, next: string): void {
    if (!item) return;
    item[key] = next;
}
