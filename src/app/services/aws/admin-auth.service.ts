import {Injectable} from '@angular/core';
import {Subject} from 'rxjs';
import {
    AuthenticationResultType,
    CognitoIdentityProviderClient,
    InitiateAuthCommand,
    RevokeTokenCommand
} from '@aws-sdk/client-cognito-identity-provider';
import {fromCognitoIdentityPool} from '@aws-sdk/credential-provider-cognito-identity';
import {AwsCredentials, ConfigService, type GeneratorRequest} from '../config.service';

interface AdminSession {
    generation: number;
    idToken: string;
    accessToken?: string;
    refreshing?: Promise<void>;
    refreshToken: string;
    expiresAt: number;
    credentials?: AwsCredentials;
    pending?: Promise<AwsCredentials>;
}

/* Cognito tokens and temporary AWS credentials stay in this admin session. */
@Injectable()
export class AdminAuthService {
    readonly sessionEnded = new Subject<void>();
    private client?: CognitoIdentityProviderClient;
    private session?: AdminSession;
    private generation = 0;
    private readonly REFRESH_MARGIN_MS = 60 * 1000;

    constructor(private readonly config: ConfigService) {
        /* The admin scope must never fall back to the public worker keys. */
        this.config.environment.aws_id_key = '';
        this.config.environment.aws_secret_key = '';
        delete this.config.environment.aws_session_token;
    }

    async signIn(username: string, password: string): Promise<void> {
        this.clearSession();
        const generation = this.generation;
        const env = this.config.environment;
        if (!env.cognito_user_pool_id || !env.cognito_client_id ||
            (!env.generator_api_endpoint && !env.cognito_identity_pool_id)) {
            throw new Error($localize`:@@adminLoginNotConfigured:Admin login is not configured. Run init.py to configure Cognito.`);
        }
        this.client ??= new CognitoIdentityProviderClient({region: env.region});
        try {
            const response = await this.client.send(new InitiateAuthCommand({
                ClientId: env.cognito_client_id,
                AuthFlow: 'USER_PASSWORD_AUTH',
                AuthParameters: {USERNAME: username, PASSWORD: password}
            }));
            if (generation !== this.generation) throw new Error($localize`:@@adminLoginCancelled:Login cancelled.`);
            if (response.ChallengeName) {
                throw new Error($localize`:@@adminLoginChallenge:This account requires an additional login step. Contact the administrator.`);
            }
            const result = response.AuthenticationResult;
            this.validateTokens(result);
            if (!result.RefreshToken) throw new Error($localize`:@@adminLoginMissingRefreshToken:Cognito did not return a refresh token.`);
            const session: AdminSession = {
                generation,
                idToken: result.IdToken,
                accessToken: result.AccessToken,
                refreshToken: result.RefreshToken,
                expiresAt: Date.now() + result.ExpiresIn * 1000
            };
            this.session = session;
            if (env.generator_api_endpoint) {
                const catalog = await this.requestGenerator(session, {operation: 'list'});
                if (!Array.isArray(catalog) || !catalog.includes(`${env.taskName}/${env.batchName}`)) {
                    throw new Error($localize`:@@adminLoginFailed:Login unsuccessful. Please retry.`);
                }
                this.assertCurrent(session);
                env.generator_request = payload => this.requestGenerator(session, payload);
            } else {
                /* Verify the IAM role before opening the console, including group membership. */
                await this.resolveCredentials(session);
                this.assertCurrent(session);
                env.aws_credentials = () => this.resolveCredentials(session);
                env.aws_credentials_context = 'admin';
            }
            env.aws_credentials_id = `admin-${generation}`;
        } catch (error) {
            if (generation === this.generation) this.clearSession();
            throw error;
        }
    }

    async signOut(): Promise<void> {
        const refreshToken = this.session?.refreshToken;
        this.clearSession();
        if (refreshToken && this.client) {
            try {
                await this.client.send(new RevokeTokenCommand({
                    ClientId: this.config.environment.cognito_client_id,
                    Token: refreshToken
                }));
            } catch {
                /* Local logout still removes the session when Cognito is unreachable. */
            }
        }
    }

    destroy(): void {
        this.clearSession();
        this.client?.destroy();
        this.sessionEnded.complete();
    }

    private clearSession(): void {
        this.generation++;
        this.session = undefined;
        delete this.config.environment.aws_credentials;
        delete this.config.environment.aws_credentials_id;
        delete this.config.environment.aws_credentials_context;
        delete this.config.environment.generator_request;
    }

    private assertCurrent(session: AdminSession): void {
        if (this.session !== session || session.generation !== this.generation) {
            throw new Error($localize`:@@adminLoginEnded:Admin session has ended. Please sign in again.`);
        }
    }

    private validateTokens(result?: AuthenticationResultType): void {
        if (!result?.IdToken || !result.ExpiresIn || result.ExpiresIn <= 0) {
            throw new Error($localize`:@@adminLoginIncompleteSession:Cognito returned an incomplete login session.`);
        }
    }

    private async resolveCredentials(session: AdminSession): Promise<AwsCredentials> {
        this.assertCurrent(session);
        if (session.credentials?.expiration?.getTime() > Date.now() + this.REFRESH_MARGIN_MS &&
            session.expiresAt > Date.now() + this.REFRESH_MARGIN_MS) {
            return session.credentials;
        }
        /* Configuration downloads/uploads can request credentials concurrently. */
        session.pending ??= this.refreshCredentials(session).finally(() => {
            session.pending = undefined;
        });
        return session.pending;
    }

    private async requestGenerator(session: AdminSession, payload: GeneratorRequest): Promise<unknown> {
        this.assertCurrent(session);
        const url = new URL(this.config.environment.generator_api_endpoint);
        if (url.protocol !== 'https:' || url.username || url.password || url.search || url.hash) {
            throw new Error('Invalid Generator API URL.');
        }
        try {
            await this.refreshTokens(session);
        } catch (error) {
            this.handleExpiredSession(session, error);
            throw error;
        }
        if (!session.accessToken) throw new Error('Cognito did not return an access token.');
        const response = await fetch(url, {
            method: 'POST', headers: {Authorization: `Bearer ${session.accessToken}`, 'Content-Type': 'application/json'},
            body: JSON.stringify(payload), cache: 'no-store', redirect: 'error', referrerPolicy: 'no-referrer'
        });
        this.assertCurrent(session);
        if (!response.ok) {
            if (response.status === 401 && this.session === session) {
                this.clearSession();
                this.sessionEnded.next();
            }
            throw new Error(`Generator request failed (HTTP ${response.status}).`);
        }
        return response.json();
    }

    private async refreshTokens(session: AdminSession): Promise<void> {
        if (session.expiresAt > Date.now() + this.REFRESH_MARGIN_MS) return;
        session.refreshing ??= this.client.send(new InitiateAuthCommand({
            ClientId: this.config.environment.cognito_client_id,
            AuthFlow: 'REFRESH_TOKEN_AUTH',
            AuthParameters: {REFRESH_TOKEN: session.refreshToken}
        })).then(response => {
            this.assertCurrent(session);
            this.validateTokens(response.AuthenticationResult);
            session.idToken = response.AuthenticationResult.IdToken;
            session.accessToken = response.AuthenticationResult.AccessToken;
            session.expiresAt = Date.now() + response.AuthenticationResult.ExpiresIn * 1000;
        }).finally(() => { session.refreshing = undefined; });
        await session.refreshing;
    }

    private handleExpiredSession(session: AdminSession, error: unknown): void {
        if (this.session === session && error instanceof Error &&
            ['NotAuthorizedException', 'UserNotFoundException'].includes(error.name)) {
            this.clearSession();
            this.sessionEnded.next();
        }
    }

    private async refreshCredentials(session: AdminSession): Promise<AwsCredentials> {
        const env = this.config.environment;
        try {
            await this.refreshTokens(session);
            const provider = fromCognitoIdentityPool({
                clientConfig: {region: env.region},
                identityPoolId: env.cognito_identity_pool_id,
                logins: {[`cognito-idp.${env.region}.amazonaws.com/${env.cognito_user_pool_id}`]: session.idToken}
            });
            const credentials = await provider();
            this.assertCurrent(session);
            if (!credentials.sessionToken || !credentials.expiration) {
                throw new Error($localize`:@@adminLoginMissingAwsCredentials:Cognito did not return temporary AWS credentials.`);
            }
            session.credentials = credentials;
            return credentials;
        } catch (error) {
            this.handleExpiredSession(session, error);
            throw error;
        }
    }
}
