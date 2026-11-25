import {Injectable} from '@angular/core';
import {fromCognitoIdentityPool} from '@aws-sdk/credential-provider-cognito-identity';
import {AwsCredentials, ConfigService} from '../config.service';

/* Workers receive temporary credentials without a separate login. */
@Injectable({providedIn: 'root'})
export class WorkerAuthService {
    constructor(private readonly config: ConfigService) {
    }

    initialize(): void {
        const env = this.config.environment;
        if (!env.cognito_worker_identity_pool_id) return;

        /* A migrated batch must never fall back to the shared worker keys. */
        env.aws_id_key = '';
        env.aws_secret_key = '';
        delete env.aws_session_token;
        const provider = fromCognitoIdentityPool({
            clientConfig: {region: env.region},
            identityPoolId: env.cognito_worker_identity_pool_id
        });
        env.aws_credentials_id = 'worker-' + env.cognito_worker_identity_pool_id;
        env.aws_credentials_context = 'worker';
        /* Share the current session between S3 and DynamoDB. */
        let credentials: AwsCredentials | undefined;
        let pending: Promise<AwsCredentials> | undefined;
        env.aws_credentials = () => {
            if (credentials?.expiration?.getTime() > Date.now() + 60_000) return Promise.resolve(credentials);

            pending ??= provider().then(session => {
                if (!session.sessionToken || !session.expiration || session.expiration.getTime() <= Date.now()) {
                    throw new Error('Cognito did not return a valid temporary worker session.');
                }
                credentials = session;
                return session;
            }).finally(() => {
                pending = undefined;
            });
            return pending;
        };
    }
}
