import hashlib
import json
from botocore.exceptions import ClientError


def require_settings(actual, expected, resource):
    # Shared authentication settings must be reviewed before changing them.
    for key, value in expected.items():
        if isinstance(value, dict):
            require_settings(actual.get(key, {}), value, resource)
        elif actual.get(key) != value:
            raise RuntimeError(f'{resource}: {key} differs. Review the existing configuration before retrying.')


def find_named(client, operation, result_key, name_key, name, **parameters):
    matches = []
    token = None
    while True:
        page = getattr(client, operation)(**parameters, **({'NextToken': token} if token else {}))
        matches.extend(item for item in page[result_key] if item.get(name_key) == name)
        token = page.get('NextToken')
        if not token:
            break
    if len(matches) > 1:
        raise RuntimeError(f'Multiple Cognito resources named {name}. Review them before retrying.')
    return matches[0] if matches else None


def validate_administrator_settings(username, password, task_name, batch_name):
    if not username or len(username) > 128 or any(character.isspace() for character in username):
        raise ValueError('admin_user must contain 1-128 characters without spaces.')
    if not password or len(password) < 12 or len(password) > 256 or any(character.isspace() for character in password):
        raise ValueError('admin_password must contain 12-256 characters without spaces.')
    prefix = f'{task_name}/{batch_name}/' if batch_name else f'{task_name}/'
    if any(character in prefix for character in ['*', '?']):
        raise ValueError('Task and batch names cannot contain IAM wildcard characters.')
    return prefix


def configure_administrator_pool(idp, pool_name, client_name):
    user_pool = find_named(idp, 'list_user_pools', 'UserPools', 'Name', pool_name, MaxResults=60)
    pool_settings = {
        'AdminCreateUserConfig': {'AllowAdminCreateUserOnly': True},
        'MfaConfiguration': 'OFF',
        'UsernameConfiguration': {'CaseSensitive': True},
        'UserPoolTier': 'LITE',
        'AccountRecoverySetting': {'RecoveryMechanisms': [{'Priority': 1, 'Name': 'admin_only'}]},
        'Policies': {'PasswordPolicy': {
            'MinimumLength': 12, 'RequireUppercase': False, 'RequireLowercase': False,
            'RequireNumbers': False, 'RequireSymbols': False
        }}
    }
    if user_pool:
        user_pool = idp.describe_user_pool(UserPoolId=user_pool['Id'])['UserPool']
        require_settings(user_pool, pool_settings, pool_name)
        if user_pool.get('LambdaConfig') or user_pool.get('UserPoolAddOns', {}).get('AdvancedSecurityMode', 'OFF') != 'OFF':
            raise RuntimeError(f'{pool_name}: review the existing authentication triggers or add-ons before retrying.')
    else:
        user_pool = idp.create_user_pool(
            PoolName=pool_name, DeletionProtection='ACTIVE',
            UserPoolTags={'Crowd_Frame': 'administrators'}, **pool_settings
        )['UserPool']
    pool_id = user_pool['Id']

    client = find_named(idp, 'list_user_pool_clients', 'UserPoolClients', 'ClientName', client_name,
                        UserPoolId=pool_id, MaxResults=60)
    client_settings = {
        'ExplicitAuthFlows': ['ALLOW_USER_PASSWORD_AUTH', 'ALLOW_REFRESH_TOKEN_AUTH'],
        'PreventUserExistenceErrors': 'ENABLED',
        'EnableTokenRevocation': True,
        'RefreshTokenValidity': 1, 'AccessTokenValidity': 1, 'IdTokenValidity': 1,
        'TokenValidityUnits': {'RefreshToken': 'days', 'AccessToken': 'hours', 'IdToken': 'hours'}
    }
    if client:
        client = idp.describe_user_pool_client(UserPoolId=pool_id, ClientId=client['ClientId'])['UserPoolClient']
        client_existing = client.copy()
        client_existing['ExplicitAuthFlows'] = sorted(client.get('ExplicitAuthFlows', []))
        client_expected = client_settings.copy()
        client_expected['ExplicitAuthFlows'] = sorted(client_settings['ExplicitAuthFlows'])
        require_settings(client_existing, client_expected, client_name)
        if client.get('ClientSecret') or client.get('AllowedOAuthFlowsUserPoolClient') or client.get('RefreshTokenRotation', {}).get('Feature', 'DISABLED') != 'DISABLED':
            raise RuntimeError(f'{client_name}: review the client secret, OAuth or refresh rotation settings before retrying.')
    else:
        client = idp.create_user_pool_client(
            UserPoolId=pool_id, ClientName=client_name, GenerateSecret=False, **client_settings
        )['UserPoolClient']
    client_id = client['ClientId']
    return pool_id, client_id


def ensure_administrator_user(idp, pool_id, username, password):
    try:
        user = idp.admin_get_user(UserPoolId=pool_id, Username=username)
    except ClientError as error:
        if error.response['Error']['Code'] != 'UserNotFoundException':
            raise
        user = idp.admin_create_user(UserPoolId=pool_id, Username=username,
                                     TemporaryPassword=password, MessageAction='SUPPRESS')['User']
    if not user.get('Enabled', True):
        raise RuntimeError(f'{username}: the administrator account is disabled. Review it before retrying.')
    if user['UserStatus'] == 'FORCE_CHANGE_PASSWORD':
        idp.admin_set_user_password(UserPoolId=pool_id, Username=username, Password=password, Permanent=True)
    elif user['UserStatus'] != 'CONFIRMED':
        raise RuntimeError(f'{username}: unexpected account status {user["UserStatus"]}. Review it before retrying.')
    return user


def configure_administrators(idp, identity, iam, region, account_id, bucket, task_name, batch_name,
                             table_acl_name, table_data_name, table_logging_name, username, password, iam_path):
    # Keep the administrator account and write permissions scoped to this task/batch.
    prefix = validate_administrator_settings(username, password, task_name, batch_name)
    suffix = hashlib.sha256(f'{bucket}/{prefix}'.encode()).hexdigest()[:12]
    pool_name = f'Crowd_Frame-Administrators-{suffix}'
    client_name = 'Crowd_Frame-Admin'
    role_name = f'CrowdFrameAdministrators-{region}-{suffix}'
    policy_name = 'CrowdFrameAdministration'
    group_name = 'administrators'

    pool_id, client_id = configure_administrator_pool(idp, pool_name, client_name)
    provider = f'cognito-idp.{region}.amazonaws.com/{pool_id}'

    identity_pool = find_named(identity, 'list_identity_pools', 'IdentityPools', 'IdentityPoolName', pool_name,
                               MaxResults=60)
    identity_settings = {
        'AllowUnauthenticatedIdentities': False,
        'AllowClassicFlow': False,
        'CognitoIdentityProviders': [{
            'ProviderName': provider, 'ClientId': client_id, 'ServerSideTokenCheck': True
        }]
    }
    if identity_pool:
        identity_pool = identity.describe_identity_pool(IdentityPoolId=identity_pool['IdentityPoolId'])
        require_settings(identity_pool, identity_settings, pool_name)
        if any(identity_pool.get(key) for key in ['SupportedLoginProviders', 'DeveloperProviderName', 'OpenIdConnectProviderARNs', 'SamlProviderARNs']):
            raise RuntimeError(f'{pool_name}: unexpected identity providers. Review them before retrying.')
    else:
        identity_pool = identity.create_identity_pool(
            IdentityPoolName=pool_name, IdentityPoolTags={'Crowd_Frame': 'administrators'}, **identity_settings
        )
    identity_id = identity_pool['IdentityPoolId']

    trust_policy = {
        'Version': '2012-10-17',
        'Statement': [{
            'Effect': 'Allow', 'Principal': {'Federated': 'cognito-identity.amazonaws.com'},
            'Action': 'sts:AssumeRoleWithWebIdentity',
            'Condition': {
                'StringEquals': {'cognito-identity.amazonaws.com:aud': identity_id},
                'ForAnyValue:StringLike': {'cognito-identity.amazonaws.com:amr': 'authenticated'}
            }
        }]
    }
    role_policy = {
        'Version': '2012-10-17',
        'Statement': [
            {'Sid': 'ListPrivateBucket', 'Effect': 'Allow', 'Action': ['s3:ListBucket'],
             'Resource': [f'arn:aws:s3:::{bucket}']},
            {'Sid': 'ReadTaskConfigurations', 'Effect': 'Allow', 'Action': ['s3:GetObject'],
             'Resource': [f'arn:aws:s3:::{bucket}/*']},
            {'Sid': 'ManagePrivateObjects', 'Effect': 'Allow',
             'Action': ['s3:PutObject', 's3:DeleteObject', 's3:AbortMultipartUpload'],
             'Resource': [f'arn:aws:s3:::{bucket}/{prefix}*']},
            {'Sid': 'ManageTaskData', 'Effect': 'Allow',
             'Action': ['dynamodb:DescribeTable', 'dynamodb:GetItem', 'dynamodb:Query', 'dynamodb:Scan',
                        'dynamodb:PutItem', 'dynamodb:UpdateItem', 'dynamodb:DeleteItem'],
             'Resource': [resource for table in [table_acl_name, table_data_name, table_logging_name]
                          for resource in [f'arn:aws:dynamodb:{region}:{account_id}:table/{table}',
                                           f'arn:aws:dynamodb:{region}:{account_id}:table/{table}/index/*']]},
            {'Sid': 'ListTaskTables', 'Effect': 'Allow', 'Action': ['dynamodb:ListTables'], 'Resource': '*'},
            {'Sid': 'DenyLoggerTableWrite', 'Effect': 'Deny',
             'Action': ['dynamodb:PutItem', 'dynamodb:UpdateItem', 'dynamodb:DeleteItem'],
             'Resource': [f'arn:aws:dynamodb:{region}:{account_id}:table/{table_logging_name}']}
        ]
    }
    try:
        role = iam.get_role(RoleName=role_name)['Role']
        if role['Path'] != iam_path or role['AssumeRolePolicyDocument'] != trust_policy:
            raise RuntimeError(f'{role_name}: trust policy differs. Review it before retrying.')
    except ClientError as error:
        if error.response['Error']['Code'] != 'NoSuchEntity':
            raise
        role = iam.create_role(RoleName=role_name, Path=iam_path, MaxSessionDuration=3600,
                               AssumeRolePolicyDocument=json.dumps(trust_policy))['Role']
    if iam.list_attached_role_policies(RoleName=role_name)['AttachedPolicies']:
        raise RuntimeError(f'{role_name}: unexpected managed policies. Review them before retrying.')
    if any(name != policy_name for name in iam.list_role_policies(RoleName=role_name)['PolicyNames']):
        raise RuntimeError(f'{role_name}: unexpected inline policies. Review them before retrying.')
    try:
        existing_policy = iam.get_role_policy(RoleName=role_name, PolicyName=policy_name)['PolicyDocument']
        if existing_policy != role_policy:
            raise RuntimeError(f'{role_name}: permissions differ. Review them before retrying.')
    except ClientError as error:
        if error.response['Error']['Code'] != 'NoSuchEntity':
            raise
        iam.put_role_policy(RoleName=role_name, PolicyName=policy_name, PolicyDocument=json.dumps(role_policy))

    roles = {'authenticated': role['Arn']}
    mappings = {f'{provider}:{client_id}': {
        'Type': 'Rules', 'AmbiguousRoleResolution': 'Deny',
        'RulesConfiguration': {'Rules': [{
            'Claim': 'cognito:groups', 'MatchType': 'Contains', 'Value': group_name, 'RoleARN': role['Arn']
        }]}
    }}
    existing_roles = identity.get_identity_pool_roles(IdentityPoolId=identity_id)
    if existing_roles.get('Roles') or existing_roles.get('RoleMappings'):
        require_settings(existing_roles, {'Roles': roles, 'RoleMappings': mappings}, pool_name)
        if existing_roles['Roles'] != roles or existing_roles['RoleMappings'] != mappings:
            raise RuntimeError(f'{pool_name}: unexpected role mappings. Review them before retrying.')
    else:
        identity.set_identity_pool_roles(IdentityPoolId=identity_id, Roles=roles, RoleMappings=mappings)

    try:
        idp.get_group(UserPoolId=pool_id, GroupName=group_name)
    except ClientError as error:
        if error.response['Error']['Code'] != 'ResourceNotFoundException':
            raise
        idp.create_group(UserPoolId=pool_id, GroupName=group_name)
    ensure_administrator_user(idp, pool_id, username, password)
    # Existing accounts keep their password; init.py only ensures group membership.
    idp.admin_add_user_to_group(UserPoolId=pool_id, Username=username, GroupName=group_name)

    return {'cognito_user_pool_id': pool_id, 'cognito_client_id': client_id,
            'cognito_identity_pool_id': identity_id, 'role_arn': role['Arn']}
