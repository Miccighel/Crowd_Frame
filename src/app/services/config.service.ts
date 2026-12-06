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
}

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
  } = {
    ...environment,
    configuration_local: this.configurationLocal
  }

  resetTaskNames(): void {
    this.environment.taskName = environment.taskName;
    this.environment.batchName = environment.batchName;
    this.environment.configuration_local = this.configurationLocal;
  }
}
