import hashlib
import json
import time
from base64 import b64encode
from io import BytesIO
from pathlib import Path
from typing import NamedTuple
from zipfile import ZipFile, ZipInfo

from boto3.dynamodb.types import TypeDeserializer, TypeSerializer
from botocore.exceptions import ClientError

from administrators import find_named, require_settings
from workers import shared_worker_role, worker_scope


class ResumeBatch(NamedTuple):
    table: str
    installation: str
    scope: str
    shared: bool


def resume_table_options(region, account, table, installation, scope):
    arn = f'arn:aws:dynamodb:{region}:{account}:table/{table}'
    # Older deployments used a shared worker IAM user with wildcard table access.
    policy = {'Version': '2012-10-17', 'Statement': [
        {'Sid': 'DenySharedWorker', 'Effect': 'Deny', 'Principal': '*', 'Action': 'dynamodb:*',
         'Resource': [arn, f'{arn}/index/*'],
         'Condition': {'ArnLike': {'aws:PrincipalArn': [
             f'arn:aws:iam::{account}:user/crowd-worker', f'arn:aws:iam::{account}:user/*/crowd-worker'
         ]}}}
    ]}
    return {'ResourcePolicy': json.dumps(policy), 'Tags': [
        {'Key': 'CrowdFrameResume', 'Value': installation}, {'Key': 'CrowdFrameBatch', 'Value': scope}
    ]}


def describe_table(db, name):
    try:
        return db.describe_table(TableName=name)['Table']
    except db.exceptions.ResourceNotFoundException:
        return None


def verify_resume_table(db, name, options):
    db.get_waiter('table_exists').wait(TableName=name)
    arn = db.describe_table(TableName=name)['Table']['TableArn']
    for attempt in range(12):
        tags = db.list_tags_of_resource(ResourceArn=arn)['Tags']
        try:
            policy = json.loads(db.get_resource_policy(ResourceArn=arn)['Policy'])
            if policy != json.loads(options['ResourcePolicy']):
                break
            if all(tag in tags for tag in options['Tags']):
                return
        except (db.exceptions.PolicyNotFoundException, db.exceptions.ResourceNotFoundException):
            pass
        if attempt < 11:
            time.sleep(2)
    raise RuntimeError(f'{name}: worker resume permissions differ. Review them before retrying.')


def register_resume_batch(db, iam, region, account, bucket, task, batch, acl, data, supported):
    installation = hashlib.sha256(bucket.encode()).hexdigest()[:12]
    table = f'Crowd_Frame-WorkerResume-{installation}'
    prefix = f'{task}/{batch}/'
    digest = worker_scope(bucket, task, batch)
    scope = digest[:32]
    role = f'CrowdFrameWorkers-{region}-{digest[:12]}'
    expected = {'key': f'BATCH#{scope}', 'task': task, 'batch': batch, 'prefix': prefix, 'acl': acl, 'data': data}
    shared_principal = f'arn:aws:sts::{account}:assumed-role/{shared_worker_role(region, installation)}/'
    dedicated_principal = f'arn:aws:sts::{account}:assumed-role/{role}/'
    schema = [{'AttributeName': 'key', 'KeyType': 'HASH'}]
    options = resume_table_options(region, account, table, installation, 'installation')
    description = describe_table(db, table)
    if description:
        require_settings(description, {'KeySchema': schema}, table)
        response = db.get_item(TableName=table, Key={'key': {'S': expected['key']}}, ConsistentRead=True)
        if 'Item' in response:
            saved = {key: TypeDeserializer().deserialize(value) for key, value in response['Item'].items()}
            shared = saved.get('shared_workers') is True
            principal = shared_principal if shared else dedicated_principal
            require_settings(saved, {**expected, 'principal': principal}, prefix)
            if not supported:
                raise RuntimeError(f'{prefix}: worker resume requires a task with steps.')
            verify_resume_table(db, table, options)
            return ResumeBatch(table, installation, scope, shared)
    if not supported or describe_table(db, acl) or describe_table(db, data):
        return None
    try:
        iam.get_role(RoleName=role)
    except iam.exceptions.NoSuchEntityException:
        pass
    else:
        return None

    # Record the mode before creating ACL/Data so a retry uses the same worker policy.
    if not description:
        try:
            db.create_table(TableName=table, KeySchema=schema, BillingMode='PAY_PER_REQUEST',
                            AttributeDefinitions=[{'AttributeName': 'key', 'AttributeType': 'S'}], **options)
        except db.exceptions.ResourceInUseException:
            pass
    verify_resume_table(db, table, options)
    expected.update(principal=shared_principal, shared_workers=True)
    try:
        db.put_item(TableName=table, Item={key: TypeSerializer().serialize(value)
                                         for key, value in {**expected, 'revision': 0}.items()},
                    ConditionExpression='attribute_not_exists(#key)', ExpressionAttributeNames={'#key': 'key'})
    except db.exceptions.ConditionalCheckFailedException:
        response = db.get_item(TableName=table, Key={'key': {'S': expected['key']}}, ConsistentRead=True)
        require_settings({key: TypeDeserializer().deserialize(value) for key, value in response.get('Item', {}).items()},
                         expected, prefix)
    return ResumeBatch(table, installation, scope, True)


def configure_prolific_completion(db, resume, code):
    # Keep the code separate from the batch record replaced during enrollment.
    db.put_item(TableName=resume.table, Item={'key': {'S': f'PROLIFIC#{resume.scope}'}, 'code': {'S': code}})


def configure_resume_role(iam, region, account, table, installation, bucket, function, iam_path, shared):
    name = f'CrowdFrameWorkerResume-{region}-{installation}'
    policy_name = 'CrowdFrameWorkerResume'
    trust = {'Version': '2012-10-17', 'Statement': [
        {'Effect': 'Allow', 'Principal': {'Service': 'lambda.amazonaws.com'}, 'Action': 'sts:AssumeRole'}
    ]}
    dynamodb = f'arn:aws:dynamodb:{region}:{account}:table/'
    policy = {'Version': '2012-10-17', 'Statement': [
        {'Effect': 'Allow', 'Action': ['dynamodb:GetItem', 'dynamodb:PutItem'], 'Resource': f'{dynamodb}{table}'},
        {'Effect': 'Allow', 'Action': ['dynamodb:GetItem', 'dynamodb:PutItem', 'dynamodb:Query', 'dynamodb:Scan'],
         'Resource': [f'{dynamodb}Crowd_Frame-*_ACL', f'{dynamodb}Crowd_Frame-*_Data'],
         'Condition': {'StringEquals': {'aws:ResourceTag/CrowdFrameResume': installation}}},
        {'Effect': 'Allow', 'Action': 'dynamodb:DescribeTable', 'Resource': f'{dynamodb}Crowd_Frame-*_ACL'},
        {'Effect': 'Allow', 'Action': ['dynamodb:Scan', 'dynamodb:Query'],
         'Resource': [f'{dynamodb}Crowd_Frame-*_ACL', f'{dynamodb}Crowd_Frame-*_ACL/index/ip_address-index'],
         'Condition': {'StringEquals': {'dynamodb:Select': 'COUNT'}}},
        {'Effect': 'Allow', 'Action': 's3:GetObject',
         'Resource': [f'arn:aws:s3:::{bucket}/*/Task/{name}' for name in ('hits.json', 'task.json', 'workers.json')]},
        {'Effect': 'Allow', 'Action': ['logs:CreateLogGroup', 'logs:CreateLogStream', 'logs:PutLogEvents'],
         'Resource': f'arn:aws:logs:{region}:{account}:log-group:/aws/lambda/{function}:*'}
    ]}
    previous_shared_policy = {**policy, 'Statement': [*policy['Statement'], {
        'Effect': 'Allow', 'Action': 's3:GetObject',
        'Resource': [f'arn:aws:s3:::{bucket}/*/Task/{name}' for name in (
            'instructions_general.json', 'instructions_evaluation.json', 'search_engine.json',
            'questionnaires.json', 'dimensions.json'
        )]
    }]}
    shared_policy = {**policy, 'Statement': [*previous_shared_policy['Statement'], {
        'Effect': 'Allow', 'Action': 'dynamodb:ConditionCheckItem', 'Resource': f'{dynamodb}{table}',
        'Condition': {'ForAllValues:StringLike': {'dynamodb:LeadingKeys': ['ADMISSION#*']},
                      'Null': {'dynamodb:LeadingKeys': 'false'}}
    }]}
    try:
        role = iam.get_role(RoleName=name)['Role']
    except iam.exceptions.NoSuchEntityException:
        role = iam.create_role(RoleName=name, Path=iam_path, AssumeRolePolicyDocument=json.dumps(trust))['Role']
    require_settings(role, {'Path': iam_path, 'AssumeRolePolicyDocument': trust}, name)
    if role.get('PermissionsBoundary') or iam.list_attached_role_policies(RoleName=name)['AttachedPolicies']:
        raise RuntimeError(f'{name}: unexpected role permissions.')
    if any(name != policy_name for name in iam.list_role_policies(RoleName=name)['PolicyNames']):
        raise RuntimeError(f'{name}: unexpected inline policies.')
    try:
        existing = iam.get_role_policy(RoleName=name, PolicyName=policy_name)['PolicyDocument']
        if shared and existing in (policy, previous_shared_policy):
            iam.put_role_policy(RoleName=name, PolicyName=policy_name, PolicyDocument=json.dumps(shared_policy))
        elif existing not in (policy, previous_shared_policy, shared_policy):
            raise RuntimeError(f'{name}: permissions differ. Review them before retrying.')
    except iam.exceptions.NoSuchEntityException:
        iam.put_role_policy(RoleName=name, PolicyName=policy_name,
                            PolicyDocument=json.dumps(shared_policy if shared else policy))
    return role['Arn']


def package_resume_code(source):
    package = BytesIO()
    with ZipFile(package, 'w') as archive:
        archive.writestr(ZipInfo('worker_resume.py'), source)
    return package.getvalue()


def configure_resume_route(session, region, account, bucket, resume, api_id, origins, iam_path):
    table, installation, scope, shared = resume
    function = f'Crowd_Frame-WorkerResume-{installation}'
    iam = session.client('iam')
    client = session.client('lambda')
    api = session.client('apigatewayv2')
    source_path = Path(__file__).parent / 'aws' / 'worker_resume.py'
    source = source_path.read_bytes().replace(b'\r\n', b'\n')
    code = package_resume_code(source)
    version = {'CodeSha256': b64encode(hashlib.sha256(code).digest()).decode(),
               'State': 'Active', 'LastUpdateStatus': 'Successful'}
    try:
        config = client.get_function_configuration(FunctionName=function)
    except client.exceptions.ResourceNotFoundException:
        config = None
    if config:
        # Older deployments packaged the checkout's line endings as-is.
        if config.get('CodeSha256') != version['CodeSha256']:
            legacy_code = package_resume_code(source.replace(b'\n', b'\r\n'))
            version['CodeSha256'] = b64encode(hashlib.sha256(legacy_code).digest()).decode()
        # Stop on code drift before widening the existing execution policy.
        require_settings(config, version, function)
    role = configure_resume_role(iam, region, account, table, installation, bucket, function, iam_path, shared)
    expected = {'Role': role, 'Runtime': 'python3.13', 'Handler': 'worker_resume.handler', 'Timeout': 25,
                'Environment': {'Variables': {'RESUME_TABLE': table, 'TASK_BUCKET': bucket}}}
    if config is None:
        # The execution role may take a moment to propagate after creation.
        for attempt in range(15):
            try:
                client.create_function(FunctionName=function, Code={'ZipFile': code}, **expected)
                break
            except client.exceptions.InvalidParameterValueException as error:
                if attempt == 14 or 'cannot be assumed' not in str(error):
                    raise
                time.sleep(2)
        client.get_waiter('function_active_v2').wait(FunctionName=function)
        config = client.get_function_configuration(FunctionName=function)
    require_settings(config, {**expected, **version}, function)

    arn = config['FunctionArn']
    path = 'worker-shared' if shared else 'worker'
    source_arn = f'arn:aws:execute-api:{region}:{account}:{api_id}/$default/POST/{path}/*'
    sid = f'WorkerResumeShared-{api_id}' if shared else f'WorkerResume-{api_id}'
    try:
        client.add_permission(FunctionName=function, StatementId=sid, Action='lambda:InvokeFunction',
                              Principal='apigateway.amazonaws.com', SourceArn=source_arn, SourceAccount=account)
    except client.exceptions.ResourceConflictException:
        statements = json.loads(client.get_policy(FunctionName=function)['Policy'])['Statement']
        permission = next((statement for statement in statements if statement['Sid'] == sid), {})
        require_settings(permission, {
            'Effect': 'Allow', 'Action': 'lambda:InvokeFunction', 'Principal': {'Service': 'apigateway.amazonaws.com'},
            'Condition': {'ArnLike': {'AWS:SourceArn': source_arn}, 'StringEquals': {'AWS:SourceAccount': account}}
        }, function)

    integration = find_named(api, 'get_integrations', 'Items', 'IntegrationUri', arn, ApiId=api_id)
    required = {'IntegrationType': 'AWS_PROXY', 'IntegrationMethod': 'POST', 'PayloadFormatVersion': '2.0'}
    if integration:
        require_settings(integration, required, function)
    else:
        integration = api.create_integration(ApiId=api_id, IntegrationUri=arn, TimeoutInMillis=26_000, **required)
    route = f'POST /{path}/{{batch}}'
    current = find_named(api, 'get_routes', 'Items', 'RouteKey', route, ApiId=api_id)
    required = {'Target': f"integrations/{integration['IntegrationId']}", 'AuthorizationType': 'AWS_IAM'}
    if current:
        require_settings(current, required, route)
    else:
        api.create_route(ApiId=api_id, RouteKey=route, **required)

    cors = api.get_api(ApiId=api_id).get('CorsConfiguration', {})
    required = {
        'AllowOrigins': list(dict.fromkeys(cors.get('AllowOrigins', []) + list(origins))),
        'AllowHeaders': list(dict.fromkeys(cors.get('AllowHeaders', []) + [
            'authorization', 'content-type', 'x-amz-content-sha256', 'x-amz-date', 'x-amz-security-token'
        ])),
        'AllowMethods': list(dict.fromkeys(cors.get('AllowMethods', []) + ['POST', 'OPTIONS']))
    }
    if any(cors.get(key) != value for key, value in required.items()):
        api.update_api(ApiId=api_id, CorsConfiguration={**cors, **required})
    return f'/{path}/{scope}', source_arn if shared else source_arn.removesuffix('*') + scope
