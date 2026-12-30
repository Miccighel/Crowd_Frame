import hashlib
import json
from botocore.exceptions import ClientError
from administrators import find_named, require_settings


def validate_worker_settings(task_name, batch_name, table_acl_name, table_data_name):
    prefix = f'{task_name}/{batch_name}/'
    if not task_name or not batch_name or any(character in prefix for character in ['*', '?']):
        raise ValueError('Worker access requires task and batch names without IAM wildcard characters.')
    if [table_acl_name, table_data_name] != [f'Crowd_Frame-{task_name}_{batch_name}_ACL',
                                           f'Crowd_Frame-{task_name}_{batch_name}_Data']:
        raise ValueError('Worker tables must belong to the configured task/batch.')
    return prefix


def worker_scope(bucket, task_name, batch_name):
    return hashlib.sha256(f'{bucket}/{task_name}/{batch_name}/'.encode()).hexdigest()


def build_worker_policy(region, account_id, bucket, deploy_bucket, dataset_bucket, task_name, batch_name,
                        table_acl_name, table_data_name, resume_invoke_arn=None, *, protect_hits=True):
    prefix = validate_worker_settings(task_name, batch_name, table_acl_name, table_data_name)
    tables = [table_acl_name, table_data_name]
    table_arn = f'arn:aws:dynamodb:{region}:{account_id}:table/'
    statements = [
        {'Sid': 'ReadCurrentTask', 'Effect': 'Allow', 'Action': ['s3:GetObject'],
         'Resource': [f'arn:aws:s3:::{bucket}/{prefix}Task/*']},
        {'Sid': 'ReadWorkerLists', 'Effect': 'Allow', 'Action': ['s3:GetObject'],
         'Resource': [f'arn:aws:s3:::{bucket}/*/Task/workers.json']},
        {'Sid': 'CurrentBatchData', 'Effect': 'Allow',
         'Action': ['dynamodb:DescribeTable', 'dynamodb:GetItem', 'dynamodb:Query', 'dynamodb:Scan',
                    'dynamodb:PutItem', 'dynamodb:UpdateItem'],
         'Resource': [resource for table in tables
                      for resource in [f'{table_arn}{table}', f'{table_arn}{table}/index/*']]},
        {'Sid': 'PreviousACLMetadata', 'Effect': 'Allow', 'Action': ['dynamodb:DescribeTable'],
         'Resource': [f'{table_arn}Crowd_Frame-*_ACL']},
        {'Sid': 'PreviousParticipation', 'Effect': 'Allow', 'Action': ['dynamodb:Query', 'dynamodb:Scan'],
         'Resource': [f'{table_arn}Crowd_Frame-*_ACL', f'{table_arn}Crowd_Frame-*_ACL/index/ip_address-index'],
         'Condition': {'StringEquals': {'dynamodb:Select': 'COUNT'}}},
        {'Sid': 'ListTables', 'Effect': 'Allow', 'Action': ['dynamodb:ListTables'], 'Resource': '*'},
        {'Sid': 'DenyTaskWrites', 'Effect': 'Deny',
         'Action': ['s3:PutObject', 's3:PutObjectAcl', 's3:DeleteObject'],
         'Resource': [f'arn:aws:s3:::{bucket}/*', f'arn:aws:s3:::{deploy_bucket}/*']},
        {'Sid': 'DenyDatabaseDelete', 'Effect': 'Deny', 'Action': ['dynamodb:DeleteItem'],
         'Resource': [f'{table_arn}Crowd_Frame-*']},
        {'Sid': 'DenyDirectLoggerWrites', 'Effect': 'Deny',
         'Action': ['dynamodb:PutItem', 'dynamodb:UpdateItem', 'dynamodb:DeleteItem'],
         'Resource': [f'{table_arn}Crowd_Frame-*_Logger']}
    ]
    if dataset_bucket:
        statements.insert(2, {'Sid': 'ReadSharedDatasets', 'Effect': 'Allow', 'Action': ['s3:GetObject'],
                              'Resource': [f'arn:aws:s3:::{dataset_bucket}/*']})
    if resume_invoke_arn:
        # The resume service owns the ACL/Data operations for this batch.
        legacy_access = {'ReadWorkerLists', 'CurrentBatchData', 'PreviousACLMetadata', 'PreviousParticipation',
                         'ListTables'}
        statements = [statement for statement in statements if statement['Sid'] not in legacy_access]
        statements.append({'Sid': 'WorkerParticipation', 'Effect': 'Allow',
                           'Action': 'execute-api:Invoke', 'Resource': resume_invoke_arn})
        if protect_hits:
            statements.append({'Sid': 'ProtectCompletionTokens', 'Effect': 'Deny',
                               'Action': ['s3:GetObject', 's3:GetObjectVersion'],
                               'Resource': f'arn:aws:s3:::{bucket}/{prefix}Task/hits.json'})
    return {'Version': '2012-10-17', 'Statement': statements}


def shared_worker_role(region, installation):
    return f'CrowdFrameSharedWorkers-{region}-{installation}'


def configure_workers(identity, iam, region, account_id, bucket, deploy_bucket, dataset_bucket, task_name,
                      batch_name, table_acl_name, table_data_name, iam_path, resume_invoke_arn=None,
                      *, shared_installation=None):
    if shared_installation:
        if not resume_invoke_arn or not resume_invoke_arn.endswith('/POST/worker-shared/*'):
            raise ValueError('The shared worker role requires the shared participation route.')
        pool_name = f'Crowd_Frame-SharedWorkers-{shared_installation}'
        role_name = shared_worker_role(region, shared_installation)
        role_policy = {'Version': '2012-10-17', 'Statement': [
            {'Effect': 'Allow', 'Action': 'execute-api:Invoke', 'Resource': resume_invoke_arn}
        ]}
    else:
        suffix = worker_scope(bucket, task_name, batch_name)[:12]
        pool_name = f'Crowd_Frame-Workers-{suffix}'
        role_name = f'CrowdFrameWorkers-{region}-{suffix}'
        role_policy = build_worker_policy(region, account_id, bucket, deploy_bucket, dataset_bucket, task_name,
                                          batch_name, table_acl_name, table_data_name, resume_invoke_arn)
    policy_name = 'CrowdFrameParticipation'
    settings = {'AllowUnauthenticatedIdentities': True, 'AllowClassicFlow': False}
    pool = find_named(identity, 'list_identity_pools', 'IdentityPools', 'IdentityPoolName', pool_name, MaxResults=60)
    if pool:
        pool = identity.describe_identity_pool(IdentityPoolId=pool['IdentityPoolId'])
        require_settings(pool, settings, pool_name)
        if any(pool.get(key) for key in ['CognitoIdentityProviders', 'SupportedLoginProviders',
                                       'DeveloperProviderName', 'OpenIdConnectProviderARNs', 'SamlProviderARNs']):
            raise RuntimeError(f'{pool_name}: unexpected identity providers. Review them before retrying.')
    else:
        pool = identity.create_identity_pool(
            IdentityPoolName=pool_name, IdentityPoolTags={'Crowd_Frame': 'workers'}, **settings
        )
    identity_id = pool['IdentityPoolId']
    trust_policy = {
        'Version': '2012-10-17',
        'Statement': [{
            'Effect': 'Allow', 'Principal': {'Federated': 'cognito-identity.amazonaws.com'},
            'Action': 'sts:AssumeRoleWithWebIdentity',
            'Condition': {
                'StringEquals': {'cognito-identity.amazonaws.com:aud': identity_id},
                'ForAnyValue:StringLike': {'cognito-identity.amazonaws.com:amr': 'unauthenticated'}
            }
        }]
    }
    try:
        role = iam.get_role(RoleName=role_name)['Role']
        if role['Path'] != iam_path or role['AssumeRolePolicyDocument'] != trust_policy:
            raise RuntimeError(f'{role_name}: trust policy differs. Review it before retrying.')
        if role.get('MaxSessionDuration') != 3600 or role.get('PermissionsBoundary'):
            raise RuntimeError(f'{role_name}: session duration or permissions boundary differs. Review it before retrying.')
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
        existing = iam.get_role_policy(RoleName=role_name, PolicyName=policy_name)['PolicyDocument']
        if existing != role_policy:
            if shared_installation:
                raise RuntimeError(f'{role_name}: permissions differ. Review them before retrying.')
            previous = build_worker_policy(region, account_id, bucket, deploy_bucket, dataset_bucket, task_name,
                                           batch_name, table_acl_name, table_data_name, resume_invoke_arn,
                                           protect_hits=False)
            if not resume_invoke_arn or existing != previous:
                raise RuntimeError(f'{role_name}: permissions differ. Review them before retrying.')
            iam.put_role_policy(RoleName=role_name, PolicyName=policy_name, PolicyDocument=json.dumps(role_policy))
    except ClientError as error:
        if error.response['Error']['Code'] != 'NoSuchEntity':
            raise
        iam.put_role_policy(RoleName=role_name, PolicyName=policy_name, PolicyDocument=json.dumps(role_policy))
    roles = {'unauthenticated': role['Arn']}
    existing_roles = identity.get_identity_pool_roles(IdentityPoolId=identity_id)
    if existing_roles.get('Roles') or existing_roles.get('RoleMappings'):
        if existing_roles.get('Roles') != roles or existing_roles.get('RoleMappings'):
            raise RuntimeError(f'{pool_name}: role mappings differ. Review them before retrying.')
    else:
        identity.set_identity_pool_roles(IdentityPoolId=identity_id, Roles=roles)
    return {
        'cognito_worker_identity_pool_id': identity_id,
        'worker_role_arn': role['Arn'],
        'worker_role_name': role_name
    }


def configure_worker_budget(iam, account_id, execution_role_name, worker_role_arn, user_names, iam_path):
    # A new budget action can apply and reverse the same policy for its IAM targets.
    policy_name = f'CrowdFrameWorkerBudget-{worker_role_arn.rsplit("-", 1)[-1]}'
    deny_policy = 'arn:aws:iam::aws:policy/AWSDenyAll'
    policy = {
        'Version': '2012-10-17',
        'Statement': [
            {'Effect': 'Allow', 'Action': ['iam:AttachRolePolicy', 'iam:DetachRolePolicy'],
             'Resource': [worker_role_arn],
             'Condition': {'ArnEquals': {'iam:PolicyARN': deny_policy}}},
            {'Effect': 'Allow', 'Action': ['iam:DetachUserPolicy'],
             'Resource': [f'arn:aws:iam::{account_id}:user{iam_path}{name}' for name in user_names],
             'Condition': {'ArnEquals': {'iam:PolicyARN': deny_policy}}}
        ]
    }
    try:
        existing = iam.get_role_policy(RoleName=execution_role_name, PolicyName=policy_name)['PolicyDocument']
        if existing != policy:
            raise RuntimeError('Worker budget permissions differ. Review them before retrying.')
    except ClientError as error:
        if error.response['Error']['Code'] != 'NoSuchEntity':
            raise
        iam.put_role_policy(RoleName=execution_role_name, PolicyName=policy_name, PolicyDocument=json.dumps(policy))
