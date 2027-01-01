/* Core modules */
import {environment} from '../../../data/build/environments/environment';
import {Injectable} from "@angular/core";

declare const CROWD_FRAME_LOCAL_CONFIGURATION: boolean;

export interface AwsCredentials {
  accessKeyId: string;
  secretAccessKey: string;
  sessionToken?: string;
  expiration?: Date;
}

export type AwsCredentialProvider = () => Promise<AwsCredentials>;

export interface AwsAccess {
  aws_id_key: string;
  aws_secret_key: string;
  aws_session_token?: string;
  aws_credentials?: AwsCredentialProvider;
  aws_credentials_id?: string;
  aws_credentials_context?: 'worker' | 'admin';
  generator_request?: (payload: GeneratorRequest) => Promise<unknown>;
}

export type GeneratorRequest =
  | {operation: 'list'}
  | {operation: 'record_permissions'; task: string; batch: string}
  | {operation: 'delete_acl_record' | 'delete_data_record'; task: string; batch: string;
     record: Record<string, unknown>}
  | {operation: 'admissions'; task: string; batch: string}
  | {operation: 'set_admissions'; task: string; batch: string; paused: boolean}
  | {operation: 'storage' | 'health'; task: string; batch: string; cursor?: string}
  | {operation: 'acl_records' | 'data_records'; task: string; batch: string;
     identifier?: string; cursor?: Record<string, unknown> | null}
  | {operation: 'read' | 'write'; task: string; batch: string; filename: string; data?: unknown};

@Injectable({
  providedIn: 'root'
})

/*
 * This class provide an implementation of a service used to provide environment variables
 */
export class ConfigService {
  private readonly configurationLocal = CROWD_FRAME_LOCAL_CONFIGURATION || environment.configuration_local;
  /* Each injector owns its config; admin credentials never reach the worker. */
  environment: typeof environment & AwsAccess & {
    cognito_user_pool_id?: string;
    cognito_client_id?: string;
    cognito_identity_pool_id?: string;
    cognito_worker_identity_pool_id?: string;
    worker_resume_endpoint?: string;
    generator_api_endpoint?: string;
  } = {
    ...environment,
    configuration_local: this.configurationLocal
  }

  get usesWorkerSetup(): boolean {
    const env = this.environment;
    return !env.configuration_local && /\/worker-shared\/[a-f0-9]{32}$/.test(env.worker_resume_endpoint ?? '');
  }

  get deployedBatch(): {task: string; batch: string} {
    return {task: environment.taskName, batch: environment.batchName};
  }

  resetTaskNames(): void {
    this.environment.taskName = environment.taskName;
    this.environment.batchName = environment.batchName;
    this.environment.configuration_local = this.configurationLocal;
  }
}
