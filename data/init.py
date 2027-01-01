#!/usr/bin/env python
# coding: utf-8

import json
import base64
import pprint
import docker
import os
import pandas as pd
import subprocess
import sys
import datefinder
import glob
import random
import hashlib
import shutil
import textwrap
import boto3
import time
import warnings
import requests
import filecmp
import re
import mimetypes
from mako.template import Template
from python_on_whales import DockerClient
from datetime import datetime
from zipfile import ZipFile, ZipInfo, BadZipFile
from io import BytesIO
from typing import NamedTuple
from boto3.dynamodb.types import TypeDeserializer, TypeSerializer
from pathlib import Path
from secrets import token_hex
from urllib.parse import urlparse
from shutil import copy2
from botocore.exceptions import BotoCoreError, ClientError, WaiterError
from dotenv import load_dotenv
from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.progress import track
from dateutil import tz
from shared import handle_aws_error
from shared import serialize_json
from shared import read_json
from shared import remove_json
from shared import strtobool

warnings.simplefilter(action='ignore', category=FutureWarning)

console = Console()

home = str(Path.home())
iam_path = '/Crowd_Frame/'

config_user_name = 'config-user'
mturk_user_name = 'mturk-user'

step_index = 1

console.rule(f"{step_index} - Initialization")
step_index = step_index + 1

# ------------------------------------------------------------------
# Resolve project roots (do not depend on the current working dir)
# init.py path: <project-root>/data/init.py
# ------------------------------------------------------------------

DATA_DIR = Path(__file__).resolve().parent  # <project-root>/data
CORE_DIR = DATA_DIR.parent  # <project-root>

# ------------------------------------------------------------------
# Paths (anchored to DATA_DIR / CORE_DIR)
# ------------------------------------------------------------------

folder_aws_path = f"{DATA_DIR}/aws/"
folder_aws_generated_path = f"{DATA_DIR}/aws/generated/"

folder_build_path = f"{DATA_DIR}/build/"
folder_build_task_path = f"{DATA_DIR}/build/task/"
folder_build_mturk_path = f"{DATA_DIR}/build/mturk/"
folder_build_env_path = f"{DATA_DIR}/build/environments/"
folder_build_deploy_path = f"{DATA_DIR}/build/deploy/"
folder_build_skeleton_path = f"{DATA_DIR}/build/skeleton/"

folder_tasks_path = f"{DATA_DIR}/tasks/"

filename_hits_config = "hits.json"
filename_dimensions_config = "dimensions.json"
filename_instructions_general_config = "instructions_general.json"
filename_instructions_evaluation_config = "instructions_evaluation.json"
filename_questionnaires_config = "questionnaires.json"
filename_search_engine_config = "search_engine.json"
filename_task_settings_config = "task.json"
filename_workers_settings_config = "workers.json"

task_config_filenames = [
    filename_hits_config,
    filename_questionnaires_config,
    filename_instructions_evaluation_config,
    filename_instructions_general_config,
    filename_dimensions_config,
    filename_search_engine_config,
    filename_task_settings_config,
    filename_workers_settings_config
]


# Generator Lambda source and shared administrator setup.
# ------------------------------------------------------------------
# Cognito administrators
# ------------------------------------------------------------------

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


# ------------------------------------------------------------------
# Cognito workers and budgeting
# ------------------------------------------------------------------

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


# ------------------------------------------------------------------
# Worker sessions and Lambda packages
# ------------------------------------------------------------------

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


def package_lambda_code(filename, source, create_system=3):
    package = BytesIO()
    entry = ZipInfo(filename)
    entry.create_system = create_system  # Keep ZIP metadata independent of the local OS.
    with ZipFile(package, 'w') as archive:
        archive.writestr(entry, source)
    return package.getvalue()


def lambda_package_hash(package):
    return base64.b64encode(hashlib.sha256(package).digest()).decode('ascii')


def lambda_source_matches(filename, source, deployed_hash):
    # Deployments made before fixed ZIP metadata may have used either OS format.
    source = source.replace(b'\r\n', b'\n')
    return any(lambda_package_hash(package_lambda_code(filename, content, system)) == deployed_hash
               for content in (source, source.replace(b'\n', b'\r\n'))
               for system in (3, 0))


def configure_resume_route(session, region, account, bucket, resume, api_id, origins, iam_path):
    table, installation, scope, shared = resume
    function = f'Crowd_Frame-WorkerResume-{installation}'
    iam = session.client('iam')
    client = session.client('lambda')
    api = session.client('apigatewayv2')
    source_path = Path(__file__).parent / 'aws' / 'worker_resume.py'
    source = source_path.read_bytes().replace(b'\r\n', b'\n')
    code = package_lambda_code(source_path.name, source)
    version = {'CodeSha256': lambda_package_hash(code), 'State': 'Active', 'LastUpdateStatus': 'Successful'}
    try:
        config = client.get_function_configuration(FunctionName=function)
    except client.exceptions.ResourceNotFoundException:
        config = None
    if config:
        if lambda_source_matches(source_path.name, source, config.get('CodeSha256')):
            version['CodeSha256'] = config['CodeSha256']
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


# ------------------------------------------------------------------
# Generator API
# ------------------------------------------------------------------

GENERATOR_LAMBDA_SOURCE = r'''"""Generator configuration API for the administrator pilot.

Use an HTTP API JWT authorizer with the administrator user pool. The private
GENERATOR_ACCESS_TABLE uses administrator (Cognito sub) and batch (task/batch)
as keys, with separate read and write flags. GENERATOR_BUCKET holds the JSON
files.
"""

import base64
import json
import os
from decimal import Decimal
from functools import cache
from ipaddress import ip_address
from secrets import token_hex

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError


FILES = frozenset({
    'dimensions.json', 'hits.json', 'instructions_evaluation.json', 'instructions_general.json',
    'questionnaires.json', 'search_engine.json', 'task.json', 'workers.json'
})
MAX_BYTES = 4 * 1024 * 1024


def valid_part(value):
    return (isinstance(value, str) and value not in ('', '.', '..') and len(value.encode()) <= 500
            and all(part.isprintable() and part not in '/\\*?' for part in value))


@cache
def resources():
    db = boto3.resource('dynamodb')
    return db, db.Table(os.environ['GENERATOR_ACCESS_TABLE']), boto3.client('s3'), os.environ['GENERATOR_BUCKET']


def reply(status, body):
    return {'statusCode': status,
            'headers': {'Content-Type': 'application/json', 'Cache-Control': 'private, no-store'},
            'body': json.dumps(body, ensure_ascii=False, separators=(',', ':'), allow_nan=False, default=record_json)}


def may_read(grant):
    return grant.get('read') is True or grant.get('write') is True


def batches(table, administrator):
    query = {'KeyConditionExpression': Key('administrator').eq(administrator), 'ConsistentRead': True}
    result = []
    while True:
        page = table.query(**query)
        result.extend(item['batch'] for item in page['Items'] if may_read(item))
        after = page.get('LastEvaluatedKey')
        if not after:
            return result
        query['ExclusiveStartKey'] = after


def record_json(value):
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, set):
        return list(value)
    if hasattr(value, 'value') and isinstance(value.value, bytes):
        return base64.b64encode(value.value).decode()
    raise TypeError('Unsupported record value')


def read_records(dynamodb, batch, request):
    is_acl = request['operation'] == 'acl_records'
    table_name = batch.get('acl_table' if is_acl else 'data_table')
    if not table_name:
        return reply(404, {'error': 'not_found'})

    keys = ('identifier', 'ip_address', 'unit_id', 'time_arrival') if is_acl else ('identifier', 'sequence')
    cursor = request.get('cursor')
    if cursor is not None and (not isinstance(cursor, dict) or set(cursor) != set(keys)
                               or any(not isinstance(value, str) or not 0 < len(value.encode()) <= 2048
                                      for value in cursor.values())):
        return reply(400, {'error': 'invalid_cursor'})
    options = {'Limit': 50}
    if cursor:
        options['ExclusiveStartKey'] = cursor
    records = dynamodb.Table(table_name)
    if is_acl:
        page = records.scan(IndexName='unit_id-index', **options)
    else:
        identifier = request.get('identifier')
        if not isinstance(identifier, str) or not 0 < len(identifier.encode()) <= 2048:
            return reply(400, {'error': 'invalid_identifier'})
        if cursor and cursor['identifier'] != identifier:
            return reply(400, {'error': 'invalid_cursor'})
        page = records.query(KeyConditionExpression=Key('identifier').eq(identifier), **options)
    return reply(200, {'Items': page['Items'], 'LastEvaluatedKey': page.get('LastEvaluatedKey')})


def delete_record(dynamodb, batch, request):
    is_acl = request['operation'] == 'delete_acl_record'
    table_name = batch.get('acl_table' if is_acl else 'data_table')
    if not table_name:
        return reply(404, {'error': 'not_found'})

    keys = ('identifier', 'ip_address') if is_acl else ('identifier', 'sequence')
    fields = (*keys, 'unit_id', 'time_arrival') if is_acl else (*keys, 'time')
    record = request.get('record')
    if (not isinstance(record, dict) or set(record) != set(fields)
            or any(not isinstance(value, str) or not 0 < len(value.encode()) <= 1024
                   for value in record.values())):
        return reply(400, {'error': 'invalid_record'})

    options = {'Key': {field: record[field] for field in keys}}
    if is_acl:
        # The same ACL key can be reused by a different assignment.
        options.update(ConditionExpression='#unit = :unit AND #arrival = :arrival',
                       ExpressionAttributeNames={'#unit': 'unit_id', '#arrival': 'time_arrival'},
                       ExpressionAttributeValues={':unit': record['unit_id'], ':arrival': record['time_arrival']})
    else:
        # A saved snapshot can be overwritten at the same sequence.
        options.update(ConditionExpression='#time = :time',
                       ExpressionAttributeNames={'#time': 'time'},
                       ExpressionAttributeValues={':time': record['time']})
    try:
        dynamodb.Table(table_name).delete_item(**options)
    except ClientError as error:
        if error.response['Error']['Code'] != 'ConditionalCheckFailedException':
            raise
        return reply(409, {'error': 'record_changed'})
    return reply(200, {'deleted': True})


def read_config(s3, bucket, key):
    with s3.get_object(Bucket=bucket, Key=key)['Body'] as stream:
        raw = stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        return None, reply(413, {'error': 'too_large'})
    return json.loads(raw), None


def list_storage(s3, bucket, prefix, cursor):
    options = {'Bucket': bucket, 'Prefix': prefix + '/', 'MaxKeys': 200}
    if cursor is not None:
        if not isinstance(cursor, str) or not 0 < len(cursor) <= 8192:
            return reply(400, {'error': 'invalid_cursor'})
        options['ContinuationToken'] = cursor
    page = s3.list_objects_v2(**options)
    return reply(200, {
        'Contents': [{'Key': obj['Key'], 'Size': obj['Size'], 'LastModified': obj['LastModified'].isoformat(),
                      'StorageClass': obj.get('StorageClass')}
                     for obj in page.get('Contents', []) if obj['Key'].startswith(options['Prefix'])],
        'NextContinuationToken': page.get('NextContinuationToken')
    })


def deployment_health(dynamodb, table_name, s3, bucket, prefix, source_ip):
    if not table_name:
        return reply(404, {'error': 'not_found'})
    ip_address(source_ip)
    hits, error = read_config(s3, bucket, f'{prefix}/Task/hits.json')
    if error:
        return error
    tokens = {hit['unit_id']: (hit['token_input'], hit['token_output']) for hit in hits}
    acl = dynamodb.Table(table_name)
    options = {'IndexName': 'ip_address-index', 'KeyConditionExpression': Key('ip_address').eq(source_ip),
               'ProjectionExpression': 'unit_id, token_input, token_output'}
    mismatches = []
    while True:
        page = acl.query(**options)
        for row in page['Items']:
            unit = row.get('unit_id')
            if not all(row.get(field) for field in ('unit_id', 'token_input', 'token_output')):
                continue
            if unit not in tokens:
                mismatches.append({'unitId': unit, 'recommend': 'release'})
            elif tokens[unit] != (row['token_input'], row['token_output']):
                mismatches.append({'unitId': unit, 'recommend': 'adopt'})
        if not page.get('LastEvaluatedKey'):
            return reply(200, mismatches)
        options['ExclusiveStartKey'] = page['LastEvaluatedKey']


def admissions(dynamodb, registry, prefix, grant, request):
    method = request['operation']
    if grant.get('admissions_manage') is not True:
        return reply(200, {'available': False}) if method == 'admissions' else reply(403, {'error': 'forbidden'})
    batch = registry.get_item(Key={'administrator': 'BATCH', 'batch': prefix},
                              ConsistentRead=True).get('Item', {})
    admission_key = batch.get('admission_key')
    if not admission_key:
        return reply(200, {'available': False}) if method == 'admissions' else reply(404, {'error': 'not_found'})
    table = dynamodb.Table(registry.name.replace('-Generator-', '-WorkerResume-', 1))
    key = {'key': admission_key}
    if method == 'set_admissions':
        paused = request.get('paused')
        if type(paused) is not bool:
            return reply(400, {'error': 'invalid'})
        table.update_item(Key=key, UpdateExpression='SET paused = :paused',
                          ExpressionAttributeValues={':paused': paused})
    else:
        paused = table.get_item(Key=key, ConsistentRead=True).get('Item', {}).get('paused') is True
    return reply(200, {'available': True, 'paused': paused})


def handler(event, _context):
    if event.get('routeKey') != os.environ.get('GENERATOR_ROUTE', 'POST /generator'):
        return reply(404, {'error': 'not_found'})
    context = event.get('requestContext', {})
    claims = context.get('authorizer', {}).get('jwt', {}).get('claims', {})
    administrator = claims.get('sub')
    if claims.get('token_use') != 'access' or not isinstance(administrator, str) or not administrator:
        return reply(401, {'error': 'unauthenticated'})

    try:
        body = event.get('body') or ''
        if len(body) > 2 * MAX_BYTES:
            return reply(413, {'error': 'too_large'})
        if event.get('isBase64Encoded'):
            body = base64.b64decode(body, validate=True).decode()
        if len(body.encode()) > MAX_BYTES:
            return reply(413, {'error': 'too_large'})
        request = json.loads(body)
        if not isinstance(request, dict):
            return reply(400, {'error': 'invalid'})

        db, table, s3, bucket = resources()
        operation = request.get('operation')
        if operation == 'list':
            return reply(200, batches(table, administrator))

        task, batch, filename = (request.get(key) for key in ('task', 'batch', 'filename'))
        if not all(valid_part(part) for part in (task, batch)):
            return reply(400, {'error': 'invalid'})
        admin_view = operation in ('acl_records', 'data_records', 'storage', 'health')
        manages_admissions = operation in ('admissions', 'set_admissions')
        deletes_record = operation in ('delete_acl_record', 'delete_data_record')
        if not (admin_view or manages_admissions or deletes_record or operation == 'record_permissions') and (operation not in ('read', 'write') or not isinstance(filename, str) or filename not in FILES):
            return reply(400, {'error': 'invalid'})
        prefix = f'{task}/{batch}'
        grant = table.get_item(Key={'administrator': administrator, 'batch': prefix},
                               ConsistentRead=True).get('Item', {})
        if manages_admissions:
            return admissions(db, table, prefix, grant, request)
        can_delete = grant.get('records_read') is True and grant.get('records_delete') is True
        if operation == 'record_permissions':
            return reply(200, {'delete': can_delete})
        if admin_view or deletes_record:
            if grant.get('records_read') is not True or (deletes_record and not can_delete):
                return reply(403, {'error': 'forbidden'})
            registered = table.get_item(Key={'administrator': 'BATCH', 'batch': prefix},
                                        ConsistentRead=True).get('Item')
            if not registered:
                return reply(404, {'error': 'not_found'})
            if deletes_record:
                return delete_record(db, registered, request)
            if operation == 'storage':
                return list_storage(s3, bucket, prefix, request.get('cursor'))
            if operation == 'health':
                return deployment_health(db, registered.get('acl_table'), s3, bucket, prefix,
                                         context.get('http', {}).get('sourceIp'))
            return read_records(db, registered, request)
        key = f'{prefix}/Task/{filename}'
        if operation == 'read':
            if not may_read(grant):
                return reply(403, {'error': 'forbidden'})
            data, error = read_config(s3, bucket, key)
            if error:
                return error
            if filename == 'hits.json' and grant.get('write') is not True:
                # Templates must not carry the source batch's live tokens.
                data = [{**hit, 'token_input': token_hex(16), 'token_output': token_hex(16)} for hit in data]
            return reply(200, data)

        if grant.get('write') is not True:
            return reply(403, {'error': 'forbidden'})
        if not table.get_item(Key={'administrator': 'BATCH', 'batch': prefix},
                              ConsistentRead=True).get('Item'):
            return reply(403, {'error': 'forbidden'})
        if 'data' not in request:
            return reply(400, {'error': 'invalid'})
        payload = json.dumps(request['data'], ensure_ascii=False, separators=(',', ':'), allow_nan=False)
        s3.put_object(Bucket=bucket, Key=key, Body=payload.encode(),
                      ContentType='application/json', CacheControl='private, no-cache')
        return reply(200, {'saved': True})
    except (ValueError, UnicodeError):
        return reply(400, {'error': 'invalid'})
    except ClientError as error:
        code = error.response['Error']['Code']
        if code in ('NoSuchKey', '404'):
            return reply(404, {'error': 'not_found'})
        print(f'Generator storage error: {code}')
        return reply(503, {'error': 'unavailable'})
'''

# Generator packages shipped before batch record deletion.
GENERATOR_PREVIOUS_HASHES = {
    'TbcuMhHKtWeRda5O3IakFqsIdJNyD2Njd5BvQLSN8cU=',
    'cVIFQiabchRPgo/048+ZbSpj0AMJNRQPKCRlDHlYb4g=',
    'Dk3i7MYn1/WcMcEvIck+m4T5uMl2B+gnHU8q6tvpuTw=',
    's9iIqNGVChZqm7Iy4N3JZ3JsUvM2D/KjLOpnx2pcvJM=',
}


def generator_path_part(value):
    return (isinstance(value, str) and value not in ('', '.', '..') and len(value.encode()) <= 500
            and all(part.isprintable() and part not in '/\\*?' for part in value))


GENERATOR_SCHEMA = [
    {'AttributeName': 'administrator', 'KeyType': 'HASH'},
    {'AttributeName': 'batch', 'KeyType': 'RANGE'}
]


def register_generator_batch(session, region, bucket, deploy_bucket, task, batch, acl, data, logger):
    installation = hashlib.sha256(bucket.encode()).hexdigest()[:12]
    table = f'Crowd_Frame-Generator-{installation}'
    prefix = f'{task}/{batch}'
    db = session.client('dynamodb')
    description = describe_table(db, table)
    key = {'administrator': {'S': 'BATCH'}, 'batch': {'S': prefix}}
    if description:
        require_settings(description, {'KeySchema': GENERATOR_SCHEMA}, table)
        if db.get_item(TableName=table, Key=key, ConsistentRead=True).get('Item'):
            return table, installation

    # Preserve the administrator mode of any batch deployed before the shared Generator.
    if any(describe_table(db, name) for name in (acl, data, logger)):
        return None
    legacy_suffix = hashlib.sha256(f'{bucket}/{prefix}/'.encode()).hexdigest()[:12]
    iam = session.client('iam')
    try:
        iam.get_role(RoleName=f'CrowdFrameAdministrators-{region}-{legacy_suffix}')
        return None
    except iam.exceptions.NoSuchEntityException:
        pass
    if session.client('s3').list_objects_v2(Bucket=deploy_bucket, Prefix=f'{prefix}/', MaxKeys=1).get('Contents'):
        return None
    if not generator_path_part(task) or not generator_path_part(batch):
        raise ValueError('The Generator requires task and batch names without path separators.')

    if not description:
        try:
            db.create_table(TableName=table, KeySchema=GENERATOR_SCHEMA, BillingMode='PAY_PER_REQUEST',
                            AttributeDefinitions=[{'AttributeName': entry['AttributeName'], 'AttributeType': 'S'}
                                                  for entry in GENERATOR_SCHEMA],
                            Tags=[{'Key': 'Crowd_Frame', 'Value': 'generator'}])
        except db.exceptions.ResourceInUseException:
            pass
        db.get_waiter('table_exists').wait(TableName=table)
        require_settings(describe_table(db, table), {'KeySchema': GENERATOR_SCHEMA}, table)
    try:
        db.put_item(TableName=table, Item=key, ConditionExpression='attribute_not_exists(administrator)')
    except db.exceptions.ConditionalCheckFailedException:
        pass
    return table, installation


def generator_record_tags(installation, task, batch):
    scope = hashlib.sha256(f'{task}/{batch}'.encode()).hexdigest()
    return [{'Key': 'CrowdFrameGenerator', 'Value': installation}, {'Key': 'CrowdFrameGeneratorBatch', 'Value': scope}]


def register_generator_record_tables(db, setup, task, batch, acl, data):
    table, installation = setup
    for name in (acl, data):
        db.get_waiter('table_exists').wait(TableName=name)
        arn = db.describe_table(TableName=name)['Table']['TableArn']
        tags = db.list_tags_of_resource(ResourceArn=arn)['Tags']
        if not all(tag in tags for tag in generator_record_tags(installation, task, batch)):
            raise RuntimeError(f'{name}: table ownership differs. Review the existing table before retrying.')
    db.update_item(TableName=table,
                   Key={'administrator': {'S': 'BATCH'}, 'batch': {'S': f'{task}/{batch}'}},
                   UpdateExpression='SET acl_table = :acl, data_table = :data',
                   ConditionExpression=('attribute_exists(administrator) AND '
                                        '(attribute_not_exists(acl_table) OR acl_table = :acl) AND '
                                        '(attribute_not_exists(data_table) OR data_table = :data)'),
                   ExpressionAttributeValues={':acl': {'S': acl}, ':data': {'S': data}})


def configure_generator_role(iam, region, account, table, function, bucket, iam_path):
    name = f'CrowdFrameGenerator-{region}-{table.rsplit("-", 1)[-1]}'
    policy_name = 'CrowdFrameGenerator'
    trust = {'Version': '2012-10-17', 'Statement': [
        {'Effect': 'Allow', 'Principal': {'Service': 'lambda.amazonaws.com'}, 'Action': 'sts:AssumeRole'}
    ]}
    table_arn = f'arn:aws:dynamodb:{region}:{account}:table/Crowd_Frame-'
    condition = {'StringEquals': {'aws:ResourceTag/CrowdFrameGenerator': table.rsplit('-', 1)[-1]}}
    policy = {'Version': '2012-10-17', 'Statement': [
        {'Effect': 'Allow', 'Action': 'dynamodb:Scan',
         'Resource': [f'{table_arn}*_ACL', f'{table_arn}*_ACL/index/unit_id-index'],
         'Condition': condition},
        {'Effect': 'Allow', 'Action': 'dynamodb:Query', 'Resource': [f'{table_arn}*_Data', f'{table_arn}*_ACL', f'{table_arn}*_ACL/index/ip_address-index'],
         'Condition': condition},
        {'Effect': 'Allow', 'Action': ['dynamodb:GetItem', 'dynamodb:Query'],
         'Resource': f'arn:aws:dynamodb:{region}:{account}:table/{table}'},
        {'Effect': 'Allow', 'Action': ['dynamodb:GetItem', 'dynamodb:UpdateItem'],
         'Resource': f'arn:aws:dynamodb:{region}:{account}:table/{table.replace("-Generator-", "-WorkerResume-", 1)}',
         'Condition': {'ForAllValues:StringLike': {'dynamodb:LeadingKeys': ['ADMISSION#*']},
                       'Null': {'dynamodb:LeadingKeys': 'false'}}},
        {'Effect': 'Allow', 'Action': 's3:ListBucket', 'Resource': f'arn:aws:s3:::{bucket}',
         'Condition': {'StringLike': {'s3:prefix': '?*/?*/'}}},
        {'Effect': 'Allow', 'Action': ['s3:GetObject', 's3:PutObject'],
         'Resource': [f'arn:aws:s3:::{bucket}/*/*/Task/{name}' for name in sorted(task_config_filenames)]},
        {'Effect': 'Allow', 'Action': ['logs:CreateLogGroup', 'logs:CreateLogStream', 'logs:PutLogEvents'],
         'Resource': f'arn:aws:logs:{region}:{account}:log-group:/aws/lambda/{function}:*'}
    ]}
    delete_permission = {'Effect': 'Allow', 'Action': 'dynamodb:DeleteItem',
                         'Resource': [f'{table_arn}*_ACL', f'{table_arn}*_Data'], 'Condition': condition}
    try:
        role = iam.get_role(RoleName=name)['Role']
    except iam.exceptions.NoSuchEntityException:
        role = iam.create_role(RoleName=name, Path=iam_path, AssumeRolePolicyDocument=json.dumps(trust))['Role']
    require_settings(role, {'Path': iam_path, 'AssumeRolePolicyDocument': trust}, name)
    if role.get('PermissionsBoundary') or iam.list_attached_role_policies(RoleName=name)['AttachedPolicies']:
        raise RuntimeError(f'{name}: unexpected role permissions.')
    if set(iam.list_role_policies(RoleName=name)['PolicyNames']) - {policy_name}:
        raise RuntimeError(f'{name}: unexpected inline policies.')
    updated_policy = {**policy, 'Statement': [*policy['Statement'], delete_permission]}
    try:
        existing = iam.get_role_policy(RoleName=name, PolicyName=policy_name)['PolicyDocument']
        if existing not in (policy, updated_policy):
            raise RuntimeError(f'{name}: permissions differ.')
    except iam.exceptions.NoSuchEntityException:
        existing = None
    if existing != updated_policy:
        iam.put_role_policy(RoleName=name, PolicyName=policy_name, PolicyDocument=json.dumps(updated_policy))
    return role['Arn']


def configure_generator_lambda(session, region, account, table, installation, bucket, route, iam_path):
    function = f'Crowd_Frame-Generator-{installation}'
    client = session.client('lambda')
    source = GENERATOR_LAMBDA_SOURCE.encode().replace(b'\r\n', b'\n')
    code = package_lambda_code('generator.py', source)
    version = {'CodeSha256': lambda_package_hash(code), 'State': 'Active', 'LastUpdateStatus': 'Successful'}
    try:
        config = client.get_function_configuration(FunctionName=function)
    except client.exceptions.ResourceNotFoundException:
        config = None
    upgrade = config is not None and config.get('CodeSha256') in GENERATOR_PREVIOUS_HASHES
    if config and not upgrade:
        if lambda_source_matches('generator.py', source, config.get('CodeSha256')):
            version['CodeSha256'] = config['CodeSha256']
        require_settings(config, version, function)
    role = configure_generator_role(session.client('iam'), region, account, table, function, bucket, iam_path)
    expected = {'Role': role, 'Handler': 'generator.handler', 'Runtime': 'python3.13', 'Timeout': 25,
                'Environment': {'Variables': {
                    'GENERATOR_BUCKET': bucket, 'GENERATOR_ACCESS_TABLE': table, 'GENERATOR_ROUTE': route
                }}}
    if upgrade:
        require_settings(config, {**expected, 'State': 'Active', 'LastUpdateStatus': 'Successful'}, function)
        client.update_function_code(FunctionName=function, ZipFile=code, RevisionId=config['RevisionId'])
        client.get_waiter('function_updated_v2').wait(FunctionName=function)
        config = client.get_function_configuration(FunctionName=function)
    elif config is None:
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
    return client, config['FunctionArn']


def configure_generator_route(session, region, account, api_id, installation, pool, app, client, arn, origins):
    api = session.client('apigatewayv2')
    name = f'CrowdFrameGenerator-{installation}'
    path = f'/generator/{installation}'
    required = {'AuthorizerType': 'JWT', 'IdentitySource': ['$request.header.Authorization'],
                'JwtConfiguration': {'Issuer': f'https://cognito-idp.{region}.amazonaws.com/{pool}',
                                     'Audience': [app]}}
    auth = find_named(api, 'get_authorizers', 'Items', 'Name', name, ApiId=api_id)
    if auth:
        require_settings(auth, required, name)
    else:
        auth = api.create_authorizer(ApiId=api_id, Name=name, **required)

    source_arn = f'arn:aws:execute-api:{region}:{account}:{api_id}/$default/POST{path}'
    sid = f'Generator-{api_id}'
    try:
        client.add_permission(FunctionName=arn, StatementId=sid, Action='lambda:InvokeFunction',
                              Principal='apigateway.amazonaws.com', SourceArn=source_arn, SourceAccount=account)
    except client.exceptions.ResourceConflictException:
        statements = json.loads(client.get_policy(FunctionName=arn)['Policy'])['Statement']
        require_settings(next((item for item in statements if item['Sid'] == sid), {}), {
            'Effect': 'Allow', 'Action': 'lambda:InvokeFunction', 'Principal': {'Service': 'apigateway.amazonaws.com'},
            'Condition': {'ArnLike': {'AWS:SourceArn': source_arn}, 'StringEquals': {'AWS:SourceAccount': account}}
        }, name)

    integration = find_named(api, 'get_integrations', 'Items', 'IntegrationUri', arn, ApiId=api_id)
    required = {'IntegrationType': 'AWS_PROXY', 'IntegrationMethod': 'POST', 'PayloadFormatVersion': '2.0'}
    if integration:
        require_settings(integration, required, name)
    else:
        integration = api.create_integration(ApiId=api_id, IntegrationUri=arn, TimeoutInMillis=26_000, **required)
    route = f'POST {path}'
    required = {'Target': f"integrations/{integration['IntegrationId']}", 'AuthorizationType': 'JWT',
                'AuthorizerId': auth['AuthorizerId'], 'AuthorizationScopes': ['aws.cognito.signin.user.admin']}
    current = find_named(api, 'get_routes', 'Items', 'RouteKey', route, ApiId=api_id)
    if current:
        require_settings(current, required, route)
    else:
        api.create_route(ApiId=api_id, RouteKey=route, **required)

    cors = api.get_api(ApiId=api_id).get('CorsConfiguration', {})
    required = {
        'AllowOrigins': list(dict.fromkeys(cors.get('AllowOrigins', []) + list(origins))),
        'AllowHeaders': list(dict.fromkeys(cors.get('AllowHeaders', []) + ['authorization', 'content-type'])),
        'AllowMethods': list(dict.fromkeys(cors.get('AllowMethods', []) + ['POST', 'OPTIONS']))
    }
    if any(cors.get(key) != value for key, value in required.items()):
        api.update_api(ApiId=api_id, CorsConfiguration={**cors, **required})
    return path


def grant_generator_access(db, table, administrator, task, batch, *, write=False, records_read=False,
                           records_delete=False, admissions_manage=False):
    key = {'administrator': {'S': administrator}, 'batch': {'S': f'{task}/{batch}'}}
    expected = {'read': {'BOOL': True}, 'write': {'BOOL': write}}
    if records_read:
        expected['records_read'] = {'BOOL': True}
    if admissions_manage:
        expected['admissions_manage'] = {'BOOL': True}
    item = {**key, **expected}
    if records_delete:
        item['records_delete'] = {'BOOL': True}
    try:
        db.put_item(TableName=table, Item=item,
                    ConditionExpression='attribute_not_exists(administrator)')
    except db.exceptions.ConditionalCheckFailedException:
        saved = db.get_item(TableName=table, Key=key, ConsistentRead=True).get('Item', {})
        require_settings(saved, expected, key['batch']['S'])
        if records_delete and 'records_delete' not in saved:
            db.update_item(TableName=table, Key=key,
                           UpdateExpression='SET records_delete = if_not_exists(records_delete, :yes)',
                           ConditionExpression='attribute_exists(administrator) AND #write = :yes AND records_read = :yes',
                           ExpressionAttributeNames={'#write': 'write'},
                           ExpressionAttributeValues={':yes': {'BOOL': True}})


def configure_generator(session, region, account, bucket, task, batch, setup, api_id, origins,
                        username, password, iam_path, resume=None):
    table, installation = setup
    idp = session.client('cognito-idp')
    pool, app = configure_administrator_pool(idp, f'Crowd_Frame-Generator-{installation}', 'Crowd_Frame-Generator')
    user = ensure_administrator_user(idp, pool, username, password)
    subject = next(item['Value'] for item in user.get('UserAttributes', user.get('Attributes', []))
                   if item['Name'] == 'sub')
    db = session.client('dynamodb')
    grant = db.get_item(TableName=table, Key={'administrator': {'S': subject}, 'batch': {'S': f'{task}/{batch}'}},
                        ConsistentRead=True).get('Item')
    if not grant or 'records_delete' not in grant:
        # Verify the current password before granting access to a batch or adding deletion.
        auth = idp.initiate_auth(ClientId=app, AuthFlow='USER_PASSWORD_AUTH',
                                 AuthParameters={'USERNAME': username, 'PASSWORD': password})
        if 'AuthenticationResult' not in auth:
            raise RuntimeError(f'{username}: complete administrator authentication before adding a batch.')
        token = auth['AuthenticationResult'].get('RefreshToken')
        if token:
            idp.revoke_token(ClientId=app, Token=token)
    route = f'POST /generator/{installation}'
    client, arn = configure_generator_lambda(session, region, account, table, installation, bucket, route, iam_path)
    path = configure_generator_route(session, region, account, api_id, installation, pool, app, client, arn, origins)
    can_manage_admissions = bool(resume and resume.shared)
    if can_manage_admissions:
        require_settings({'installation': resume.installation}, {'installation': installation}, table)
        db.update_item(TableName=table,
                       Key={'administrator': {'S': 'BATCH'}, 'batch': {'S': f'{task}/{batch}'}},
                       UpdateExpression='SET admission_key = :admission',
                       ConditionExpression=('attribute_exists(administrator) AND '
                                            '(attribute_not_exists(admission_key) OR admission_key = :admission)'),
                       ExpressionAttributeValues={':admission': {'S': f'ADMISSION#{resume.scope}'}})
    grant_generator_access(db, table, subject, task, batch, write=True, records_read=True,
                           records_delete=True, admissions_manage=can_manage_admissions)
    return {'cognito_user_pool_id': pool, 'cognito_client_id': app, 'generator_path': path}

def stop_sequence():
    console.print('\n\n')
    with console.status("Stopping the ship...", spinner="aesthetic"):
        exit()


def key_cont():
    console.input('[yellow]Press enter to continue...')


# ------------------------------------------------------------------
# Load .env (data/.env only)
# ------------------------------------------------------------------

env_path = DATA_DIR / ".env"
if not env_path.exists():
    raise FileNotFoundError(f".env not found at expected path: {env_path}")

load_dotenv(dotenv_path=env_path)
console.print(f".env loaded from: [bold]{env_path}[/bold]")

mail_contact = os.getenv('mail_contact')
platform = os.getenv('platform')
profile_name = os.getenv('profile_name')
task_name = os.getenv('task_name')
batch_name = os.getenv('batch_name')
prefer_local_config = os.getenv('prefer_local_config', '').strip()
task_title = os.getenv('task_title')
batch_prefix = os.getenv('batch_prefix')
admin_user = os.getenv('admin_user')
admin_password = os.getenv('admin_password')
server_config = os.getenv('server_config')
enable_solver = strtobool(os.getenv('enable_solver')) if os.getenv('enable_solver') is not None else False
aws_region = os.getenv('aws_region')
language_code = os.getenv('language_code')
aws_private_bucket = os.getenv('aws_private_bucket')
aws_deploy_bucket = os.getenv('aws_deploy_bucket')
aws_dataset_bucket = os.getenv('aws_dataset_bucket')
prolific_completion_code = os.getenv('prolific_completion_code')
prolific_api_token = os.getenv('prolific_api_token')
prolific_project_id = os.getenv('prolific_project_id')
budget_limit = os.getenv('budget_limit')
brave_api_key = os.getenv('brave_api_key')
pubmed_api_key = os.getenv('pubmed_api_key')
google_api_key = os.getenv('google_api_key')
google_cx = os.getenv('google_cx')
ip_info_token = os.getenv('ip_info_token')
ip_geolocation_api_key = os.getenv('ip_geolocation_api_key')
ip_api_api_key = os.getenv('ip_api_api_key')
user_stack_token = os.getenv('user_stack_token')
table_logging_name = f"Crowd_Frame-{task_name}_{batch_name}_Logger"
table_data_name = f"Crowd_Frame-{task_name}_{batch_name}_Data"
table_acl_name = f"Crowd_Frame-{task_name}_{batch_name}_ACL"
api_gateway_name = 'Crowd_Frame-API'

if profile_name is None:
    profile_name = 'default'

if prefer_local_config == 'all':
    preferred_local_files = set(task_config_filenames)
else:
    preferred_local_files = {name.strip() for name in prefer_local_config.split(',')} if prefer_local_config else set()
unknown_config_files = preferred_local_files.difference(task_config_filenames)
if unknown_config_files:
    raise ValueError(f'Unknown filenames in prefer_local_config: {", ".join(repr(name) for name in sorted(unknown_config_files))}.')
if preferred_local_files and not (task_name and batch_name):
    raise ValueError('Set task_name and batch_name when using prefer_local_config.')
for filename in sorted(preferred_local_files):
    local_path = Path(folder_build_task_path) / filename
    if not local_path.is_file():
        raise FileNotFoundError(f'prefer_local_config requires the local file {local_path}.')
    try:
        with local_path.open(encoding='utf-8') as config_file:
            json.load(config_file)
    except ValueError as error:
        raise ValueError(f'prefer_local_config requires valid JSON in {local_path}: {error}') from error

iam_client = boto3.Session(profile_name=profile_name).client('iam', region_name=aws_region)

console.print(f"Working directory: [bold]{os.getcwd()}[/bold]")

if batch_prefix is None:
    batch_prefix = ''

if task_title is None:
    task_title = 'none'

if platform is None:
    platform = 'none'

if language_code is None:
    language_code = 'en-US'

if platform == 'toloka':
    console.print("[red]Toloka support has been removed from Crowd_Frame. Please set 'platform' to 'mturk', 'prolific', or 'none' in data/.env.[/red]")
    stop_sequence()

validate_administrator_settings(admin_user, admin_password, task_name, batch_name)
validate_worker_settings(task_name, batch_name, table_acl_name, table_data_name)

if language_code == 'it':
    subprocess.run([sys.executable, str(CORE_DIR / 'scripts' / 'update_translations.py'), '--check'],
                   cwd=CORE_DIR, check=True)

console.rule(f"{step_index} - Configuration Policy")
step_index = step_index + 1

with console.status("Generating configuration policy", spinner="aesthetic") as status:
    configuration_policies = {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Sid": "EnableConfiguration",
                "Effect": "Allow",
                "Action": [
                    "iam:SimulatePrincipalPolicy",
                    "iam:GetUser",
                    "iam:CreatePolicy",
                    "iam:GetPolicy",
                    "iam:CreateUser",
                    "iam:AttachUserPolicy",
                    "iam:ListAccessKeys",
                    "iam:DeleteAccessKey",
                    "iam:CreateAccessKey",
                    "iam:CreateRole",
                    "iam:AttachRolePolicy",
                    "iam:PassRole",
                    "s3:ListAllMyBuckets",
                    "s3:CreateBucket",
                    "s3:PutBucketPublicAccessBlock",
                    "s3:GetBucketPolicy",
                    "s3:PutBucketPolicy",
                    "s3:GetBucketCORS",
                    "s3:PutBucketCORS",
                    "s3:PutObject",
                    "s3:PutObjectAcl",
                    "s3:GetObject",
                    "s3:ListBucket",
                    "s3:PutBucketOwnershipControls",
                    "s3:PutBucketPublicAccessBlock",
                    "sqs:ListQueues",
                    "sqs:CreateQueue",
                    "sqs:GetQueueUrl",
                    "sqs:GetQueueAttributes",
                    "apigateway:GET",
                    "apigateway:POST",
                    "apigateway:PATCH",
                    "dynamodb:CreateTable",
                    "lambda:CreateFunction",
                    "lambda:CreateEventSourceMapping",
                    "lambda:ListEventSourceMappings",
                    "lambda:UpdateEventSourceMapping",
                    "lambda:DeleteEventSourceMapping",
                ],
                "Resource": "*"
            }
        ]
    }

    try:
        policy = iam_client.create_policy(
            PolicyName='Configuration',
            Description="Provides access to the services required by Crowd_Frame",
            PolicyDocument=json.dumps(configuration_policies),
            Path=iam_path
        )
        console.print(f"[green]Policy creation completed[/green], HTTP STATUS CODE: {policy['ResponseMetadata']['HTTPStatusCode']}.")
        policy = policy['Policy']
    except iam_client.exceptions.EntityAlreadyExistsException:
        policies = iam_client.list_policies(
            PathPrefix=iam_path
        )['Policies']
        for result in policies:
            if result['PolicyName'] == 'Configuration':
                policy = result
                console.print(f"[yellow]Policy already created")
                break
    serialize_json(folder_aws_generated_path, f"policy_{policy['PolicyName']}.json", policy)

    console.rule(f"{step_index} - [yellow]{config_user_name}[/yellow] Creation")
    step_index = step_index + 1

    status.start()
    status.update(f"Generating user [yellow]{config_user_name}[/yellow] and attaching configuration policy")
    try:
        user = iam_client.create_user(UserName=config_user_name, Path=iam_path)
        console.print(f"[green]User created[/green], HTTP STATUS CODE: {user['ResponseMetadata']['HTTPStatusCode']}.")
    except iam_client.exceptions.EntityAlreadyExistsException:
        console.print("[yellow]User already created")
        user = iam_client.get_user(UserName=config_user_name)
    iam_client.attach_user_policy(UserName=config_user_name, PolicyArn=policy['Arn'])
    serialize_json(folder_aws_generated_path, f"user_{user['User']['UserName']}.json", user)

    console.rule(f"{step_index} - Amazon Mechanical Turk Policy")
    step_index = step_index + 1

    status.start()
    status.update(f"Generating Amazon Mechanical Turk read-only access policy")

    policy = {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Sid": "EnableReadOnlyAccess",
                "Effect": "Allow",
                "Action": [
                    "mechanicalturk:SearchHITs",
                    "mechanicalturk:GetReviewableHITs",
                    "mechanicalturk:GetHIT",
                    "mechanicalturk:ListAssignmentsForHIT",
                    "mechanicalturk:GetAssignment",
                    "mechanicalturk:ListHITs"
                ],
                "Resource": ["*"]
            }
        ]
    }

    try:
        policy = iam_client.create_policy(
            PolicyName='MTurkAccess',
            Description="Provides read-only access to Amazon Mechanical Turk",
            PolicyDocument=json.dumps(policy),
            Path=iam_path
        )
        console.print(f"[green]Policy creation completed[/green], HTTP STATUS CODE: {policy['ResponseMetadata']['HTTPStatusCode']}.")
        policy = policy['Policy']
    except iam_client.exceptions.EntityAlreadyExistsException:
        policies = iam_client.list_policies(PathPrefix=iam_path)['Policies']
        for result in policies:
            if result['PolicyName'] == 'MTurkAccess':
                policy = result
                console.print(f"[yellow]Policy already created")
                break
    serialize_json(folder_aws_generated_path, f"policy_{policy['PolicyName']}.json", policy)

    console.rule(f"{step_index} - [yellow]{mturk_user_name}[/yellow] Creation")
    step_index = step_index + 1

    status.start()
    status.update(f"Generating user [yellow]{mturk_user_name}[/yellow] and attaching read-only Amazon MTurk access policy")
    try:
        user = iam_client.create_user(UserName=mturk_user_name, Path=iam_path)
        console.print(f"[green]User created[/green], HTTP STATUS CODE: {user['ResponseMetadata']['HTTPStatusCode']}.")
    except iam_client.exceptions.EntityAlreadyExistsException:
        console.print("[yellow]User already created")
        user = iam_client.get_user(UserName=mturk_user_name)
    iam_client.attach_user_policy(UserName=mturk_user_name, PolicyArn=policy['Arn'])
    serialize_json(folder_aws_generated_path, f"user_{user['User']['UserName']}.json", user)

    console.rule(f"{step_index} - Local Configuration File")
    step_index = step_index + 1

    status.start()
    status.update("Adding users to local configuration file")

    users = [config_user_name, mturk_user_name]

    for user in users:
        file_credentials = f'{home}/.aws/credentials'
        key_valid = False
        if os.path.exists(file_credentials):
            keys_online = iam_client.list_access_keys(UserName=user)['AccessKeyMetadata']

            # We try to search for credentials in .aws/credentials file
            keys_credentials = []
            with open(file_credentials, 'r') as f:
                for line in f:
                    if line.strip().find(f'[{user}]') == 0:
                        key_line = f.readline().strip()
                        secret_line = f.readline().strip()
                        if key_line.find('aws_access_key_id = ') != -1 and secret_line.find('aws_secret_access_key = ') != -1:
                            key_id = key_line.split(' ')[2]
                            keys_credentials.append(key_id)
            # If we find a key which is also online, then we are good
            for key_credentials in keys_credentials:
                for key_online in keys_online:
                    if key_credentials == key_online['AccessKeyId']:
                        key_valid = True
                        console.print(f"[bold green]Valid key for user {user} found in /.credentials file")

            # We try to look for a key serialized in .aws/generated folder
            if not key_valid:
                key = None
                keys_serialized = [str(path) for path in Path(folder_aws_generated_path).resolve().glob(f"**/*{user}_access_key*.json")]
                for key_file in keys_serialized:
                    with open(key_file, 'r') as f:
                        key_serialized = json.load(f)
                    for key_online in keys_online:
                        if key_serialized['AccessKeyId'] == key_online['AccessKeyId']:
                            key = key_serialized
                            key_valid = True
                            console.print(f"[green]Valid key for user {user} found at path: [yellow] {key_file}")
                            with open(file_credentials, "r") as f:
                                line_index = None
                                line_counter = 0
                                lines = f.readlines()
                                for line in lines:
                                    if line.strip() == f'[{user}]':
                                        line_index = line_counter
                                    line_counter += 1
                            if line_index is not None:
                                del lines[line_index:line_index + 3]
                            lines.append(f'\n[{user}]\n')
                            lines.append(f'aws_access_key_id = {key["AccessKeyId"]}\n')
                            lines.append(f'aws_secret_access_key = {key["SecretAccessKey"]}\n')
                            with open(file_credentials, "w") as f:
                                for line in lines:
                                    f.write(line)
                            console.print(f"[green]Credentials file updated with user {user} key")

            # At last, we try to generate a new key for the user
            if not key_valid:
                keys_serialized = [str(path) for path in Path(folder_aws_generated_path).resolve().glob(f"**/*{user}_access_key*.json")]
                console.print(f"[green]Generating new valid key for user {user}")
                try:
                    key = iam_client.create_access_key(UserName=user)['AccessKey']
                except ClientError as error:
                    if error.response['Error']['Code'] != 'LimitExceeded':
                        raise
                    raise RuntimeError(
                        f"IAM access key limit reached for {user}. "
                        f"Configure the '{user}' AWS profile with an existing active key or rotate the keys separately in IAM before retrying."
                    ) from error
                with open(file_credentials, 'a') as f:
                    f.write(f'\n[{user}]\n')
                    f.write(f'aws_access_key_id = {key["AccessKeyId"]}\n')
                    f.write(f'aws_secret_access_key = {key["SecretAccessKey"]}\n')
                serialize_json(folder_aws_generated_path, f"user_{user}_access_key_{key['AccessKeyId']}.json", key)
                for key_invalid in keys_serialized:
                    console.print(f"[red]Removing invalid key at path: {key_invalid}")
                    os.remove(key_invalid)
                console.print(f"[bold green]New credentials generated for user {user}")
                console.print(f'[bold green]Access Key ID = {key["AccessKeyId"]}')
                console.print(f'[bold green]Secret Access Key = <hidden>')
                console.print(f'[bold green]Credentials file updated at path: {file_credentials}')
                console.print(f"[bold green]Profile for user {user} ready!")
        else:
            console.print('[bold red]Before using this tool you MUST install AWS CLI, run `aws configure` command and insert the credentials of a valid IAM user with admin access')

    console.rule(f"{step_index} - [yellow]{config_user_name}[/yellow] Authentication")
    step_index = step_index + 1

    status.start()
    status.update("Checking local configuration file")

    method = None
    status.stop()

    boto_session = boto3.Session(profile_name=config_user_name, region_name=aws_region)

    iam_resource = boto_session.resource('iam')
    root_user = iam_resource.CurrentUser()
    aws_account_id = root_user.arn.split(':')[4]

    console.print(f"ID: [bold cyan on white]{root_user.user_id}")
    console.print(f"Username: [bold cyan on white]{root_user.user_name}")
    console.print(f"ARN: [bold cyan on white]{root_user.arn}")
    console.print(f"AWS Account ID: [bold cyan on white]{aws_account_id}")

    api_gateway_client = boto_session.client('apigatewayv2', region_name=aws_region)
    s3_client = boto_session.client('s3', region_name=aws_region)
    s3_resource = boto_session.resource('s3')
    sqs_client = boto_session.client('sqs', region_name=aws_region)
    dynamodb_client = boto_session.client('dynamodb', region_name=aws_region)
    lambda_client = boto_session.client('lambda', region_name=aws_region)
    budget_client = boto3.Session(profile_name=profile_name).client('budgets', region_name=aws_region)

    console.rule(f"{step_index} - [yellow]{root_user.user_name}[/yellow] Policies Check")
    step_index = step_index + 1

    status.start()
    status.update(f"Checking if the required policies are correctly set up")

    required_policies = {
        "server": [
            "iam:GetUser",
            "iam:CreatePolicy",
            "iam:GetPolicy",
            "iam:CreateUser",
            "iam:AttachUserPolicy",
            "iam:ListAccessKeys",
            "iam:DeleteAccessKey",
            "iam:CreateAccessKey",
            "iam:CreateRole",
            "iam:AttachRolePolicy",
            "iam:PassRole",
            "s3:ListAllMyBuckets",
            "s3:CreateBucket",
            "s3:PutBucketPublicAccessBlock",
            "s3:GetBucketPolicy",
            "s3:PutBucketPolicy",
            "s3:GetBucketCORS",
            "s3:PutBucketCORS",
            "s3:PutObject",
            "s3:GetObject",
            "s3:ListBucket",
            "sqs:ListQueues",
            "sqs:CreateQueue",
            "sqs:GetQueueAttributes",
            "sqs:GetQueueUrl",
            "apigateway:GET",
            "apigateway:POST",
            "dynamodb:CreateTable",
            "lambda:CreateFunction",
            "lambda:CreateEventSourceMapping",
            "cloudfront:ListDistributions",
            "cloudfront:CreateDistribution",
            "cloudfront:ListOriginAccessControls",
            "cloudfront:CreateOriginAccessControl"
        ],
        "no_server": [
            "iam:GetUser",
            "iam:CreatePolicy",
            "iam:GetPolicy",
            "iam:CreateUser",
            "iam:AttachUserPolicy",
            "iam:ListAccessKeys",
            "iam:DeleteAccessKey",
            "iam:CreateAccessKey",
            "iam:CreateRole",
            "iam:AttachRolePolicy",
            "iam:PassRole",
            "s3:ListAllMyBuckets",
            "s3:CreateBucket",
            "s3:PutBucketPublicAccessBlock",
            "s3:GetBucketPolicy",
            "s3:PutBucketPolicy",
            "s3:GetBucketCORS",
            "s3:PutBucketCORS",
            "s3:PutObject",
            "s3:GetObject",
            "s3:ListBucket",
            "dynamodb:CreateTable",
            "cloudfront:ListDistributions",
            "cloudfront:CreateDistribution",
            "cloudfront:ListOriginAccessControls",
            "cloudfront:CreateOriginAccessControl"
        ]
    }

    denied = []
    endpoint = ""
    if server_config == "aws":
        actions = required_policies['server']
    else:
        actions = required_policies['no_server']
    try:
        response = iam_client.simulate_principal_policy(
            PolicySourceArn=root_user.arn,
            ActionNames=actions
        )
        console.print(f"[green]Policy compliance evaluation completed for user {root_user.user_name}")
        serialize_json(folder_aws_generated_path, f"user_{root_user.user_name}_policies_evaluation.json", response)
        for result in response['EvaluationResults']:
            if result['EvalDecision'].find('Deny') != -1:
                denied.append(result['EvalActionName'])
        if denied:
            status.stop()
            console.print(f"\nTo continue you must provide these missing permissions: {denied}\n")
            stop_sequence()
        else:
            console.print(f"[green]Each permission is correctly set up!")
    except ClientError as error:
        status.stop()
        handle_aws_error(error.response)
        stop_sequence()

    console.rule(f"{step_index} - Private Bucket [cyan underline]{aws_private_bucket}[/cyan underline] Creation")
    step_index = step_index + 1

    status.start()
    status.update(f"Creating bucket")

    buckets = []
    for bucket in s3_resource.buckets.all():
        buckets.append(bucket.name)

    try:
        if aws_region == 'us-east-1':
            private_bucket = s3_client.create_bucket(Bucket=aws_private_bucket)
        else:
            private_bucket = s3_client.create_bucket(
                Bucket=aws_private_bucket,
                CreateBucketConfiguration={'LocationConstraint': aws_region}
            )
        serialize_json(folder_aws_generated_path, f"bucket_{aws_private_bucket}.json", private_bucket)
        console.print(f"[green]Bucket creation completed[/green], HTTP STATUS CODE: {private_bucket['ResponseMetadata']['HTTPStatusCode']}.")
    except s3_client.exceptions.BucketAlreadyOwnedByYou as error:
        console.print(f"[yellow]Bucket already created[/yellow], HTTP STATUS CODE: {error.response['ResponseMetadata']['HTTPStatusCode']}.")

    response = s3_client.put_public_access_block(
        Bucket=aws_private_bucket,
        PublicAccessBlockConfiguration={
            'BlockPublicAcls': True,
            'IgnorePublicAcls': True,
            'BlockPublicPolicy': True,
            'RestrictPublicBuckets': True
        },
    )
    console.print(f"[green]Public access blocked[/green], HTTP STATUS CODE: {response['ResponseMetadata']['HTTPStatusCode']}.")

    private_bucket_policy = {
        "Version": "2012-10-17",
        "Id": "PrivateBucket",
        "Statement": [
            {
                "Sid": "AllowPrivateBucketInteraction",
                "Effect": "Allow",
                "Principal": {
                    "AWS": [
                        f"arn:aws:iam::{aws_account_id}:user{iam_path}{config_user_name}"
                    ]
                },
                "Action": [
                    "s3:PutObject",
                    "s3:GetObject",
                    "s3:ListBucket"
                ],
                "Resource": [
                    f"arn:aws:s3:::{aws_private_bucket}",
                    f"arn:aws:s3:::{aws_private_bucket}/*"
                ]
            }
        ]
    }

    try:
        policy = s3_client.get_bucket_policy(Bucket=aws_private_bucket)
        policy['Policy'] = json.loads(policy['Policy'])
        console.print(f"[yellow]Policy already created[/yellow], HTTP STATUS CODE: {response['ResponseMetadata']['HTTPStatusCode']}.")
    except ClientError as e:
        if e.response['Error']['Code'] != 'NoSuchBucketPolicy':
            raise
        response = s3_client.put_bucket_policy(Bucket=aws_private_bucket, Policy=json.dumps(private_bucket_policy))
        console.print(f"[green]Policy configuration completed[/green], HTTP STATUS CODE: {response['ResponseMetadata']['HTTPStatusCode']}.")
        policy = s3_client.get_bucket_policy(Bucket=aws_private_bucket)
        policy['Policy'] = json.loads(policy['Policy'])
    serialize_json(folder_aws_generated_path, f"bucket_{aws_private_bucket}_policy.json", policy)

    cors_configuration = {
        'CORSRules': [{
            'AllowedHeaders': ['*'],
            'AllowedMethods': ['GET', 'HEAD', 'PUT', 'POST', 'DELETE'],
            'AllowedOrigins': ['*'],
            'ExposeHeaders': [],
            'MaxAgeSeconds': 3000
        }]
    }

    try:
        cors_configuration = s3_client.get_bucket_cors(Bucket=aws_private_bucket)
        console.print(f"[yellow]CORS Configuration already created[/yellow], HTTP STATUS CODE: {cors_configuration['ResponseMetadata']['HTTPStatusCode']}.")
    except ClientError as error:
        if error.response['Error']['Code'] != 'NoSuchCORSConfiguration':
            raise
        response = s3_client.put_bucket_cors(Bucket=aws_private_bucket, CORSConfiguration=cors_configuration)
        console.print(f"[green]CORS configuration completed[green], HTTP STATUS CODE: {response['ResponseMetadata']['HTTPStatusCode']}.")
    else:
        cors_updated = False
        for rule in cors_configuration['CORSRules']:
            # Keep existing origins; multipart upload and bulk deletion use POST.
            if 'PUT' in rule['AllowedMethods']:
                for method in ['POST', 'DELETE']:
                    if method not in rule['AllowedMethods']:
                        rule['AllowedMethods'].append(method)
                        cors_updated = True
        if cors_updated:
            s3_client.put_bucket_cors(Bucket=aws_private_bucket, CORSConfiguration={'CORSRules': cors_configuration['CORSRules']})
    cors_configuration = s3_client.get_bucket_cors(Bucket=aws_private_bucket)
    serialize_json(folder_aws_generated_path, f"bucket_{aws_private_bucket}_cors.json", cors_configuration)

    console.rule(f"{step_index} - Deploy Bucket [cyan underline]{aws_deploy_bucket}[/cyan underline] Creation")
    step_index = step_index + 1

    status.start()
    status.update(f"Creating bucket")

    try:
        if aws_region == 'us-east-1':
            deploy_bucket = s3_client.create_bucket(Bucket=aws_deploy_bucket, ObjectOwnership='ObjectWriter')
        else:
            deploy_bucket = s3_client.create_bucket(Bucket=aws_deploy_bucket, ObjectOwnership='ObjectWriter', CreateBucketConfiguration={'LocationConstraint': aws_region})
        serialize_json(folder_aws_generated_path, f"bucket_{aws_deploy_bucket}.json", deploy_bucket)
        console.print(f"[green]Bucket creation completed[/green], HTTP STATUS CODE: {deploy_bucket['ResponseMetadata']['HTTPStatusCode']}.")
    except s3_client.exceptions.BucketAlreadyOwnedByYou as error:
        deploy_bucket = s3_resource.Bucket(aws_deploy_bucket)
        console.print(f"[yellow]Bucket already created[/yellow], HTTP STATUS CODE: {error.response['ResponseMetadata']['HTTPStatusCode']}.")

    deploy_bucket_policy = {
        "Version": "2012-10-17",
        "Id": "DeployBucket",
        "Statement": [
            {
                "Sid": "AllowPublicBucketInteraction",
                "Effect": "Allow",
                "Principal": {
                    "AWS": f"arn:aws:iam::{aws_account_id}:user{iam_path}{config_user_name}"
                },
                "Action": [
                    "s3:PutObject",
                    "s3:GetObject",
                    "s3:ListBucket"
                ],
                "Resource": [
                    f"arn:aws:s3:::{aws_deploy_bucket}",
                    f"arn:aws:s3:::{aws_deploy_bucket}/*"
                ]
            },
            {
                "Sid": "AllowPublicBucketAdministration",
                "Effect": "Allow",
                "Principal": {
                    "AWS": root_user.arn
                },
                "Action": [
                    "s3:*",
                ],
                "Resource": [
                    f"arn:aws:s3:::{aws_deploy_bucket}",
                    f"arn:aws:s3:::{aws_deploy_bucket}/*"
                ]
            }
        ]
    }

    status.update(f"Setting bucket policy")

    try:
        policy = s3_client.get_bucket_policy(Bucket=aws_deploy_bucket)
        policy['Policy'] = json.loads(policy['Policy'])
        console.print(f"[yellow]Policy already created[/yellow], HTTP STATUS CODE: {response['ResponseMetadata']['HTTPStatusCode']}.")
    except ClientError as e:
        if e.response['Error']['Code'] == 'NoSuchBucketPolicy':
            response = s3_client.put_bucket_policy(Bucket=aws_deploy_bucket, Policy=json.dumps(deploy_bucket_policy))
            console.print(f"[green]Policy configuration completed[/green], HTTP STATUS CODE: {response['ResponseMetadata']['HTTPStatusCode']}.")
        policy = s3_client.get_bucket_policy(Bucket=aws_deploy_bucket)
        policy['Policy'] = json.loads(policy['Policy'])
    serialize_json(folder_aws_generated_path, f"bucket_{aws_deploy_bucket}_policy.json", policy)

    status.update(f"Updating public access block configuration")

    response = s3_client.get_public_access_block(Bucket=aws_deploy_bucket)
    public_access_configuration = response['PublicAccessBlockConfiguration']
    serialize_json(folder_aws_generated_path, f"bucket_{aws_deploy_bucket}_public_access_configuration.json", response)

    response = s3_client.put_public_access_block(
        Bucket=aws_deploy_bucket,
        PublicAccessBlockConfiguration={
            'BlockPublicAcls': False,
            'IgnorePublicAcls': False,
            'BlockPublicPolicy': False,
            'RestrictPublicBuckets': False
        }
    )
    serialize_json(folder_aws_generated_path, f"bucket_{aws_deploy_bucket}_public_access_removal.json", response)

    status.update(f"Enabling static website hosting")

    website_configuration = {
        'IndexDocument': {'Suffix': 'index.html'},
        'ErrorDocument': {'Key': 'index.html'}
    }

    response = s3_client.put_bucket_website(
        Bucket=aws_deploy_bucket,
        WebsiteConfiguration=website_configuration
    )
    serialize_json(folder_aws_generated_path, f"bucket_{aws_deploy_bucket}_static_website_hosting.json", response)

    website_endpoint = f"http://{aws_deploy_bucket}.s3-website.{aws_region}.amazonaws.com"
    console.print(f"[green]Static website hosting initialized[/green], HTTP STATUS CODE: {response['ResponseMetadata']['HTTPStatusCode']}.")
    console.print(f"Website endpoint: [cyan]{website_endpoint}")

    if aws_dataset_bucket is not None:

        console.rule(f"{step_index} - Dataset Bucket [cyan underline]{aws_dataset_bucket}[/cyan underline] Creation")
        step_index = step_index + 1

        status.start()
        status.update(f"Creating bucket")

        try:
            if aws_region == 'us-east-1':
                dataset_bucket = s3_client.create_bucket(Bucket=aws_dataset_bucket)
            else:
                dataset_bucket = s3_client.create_bucket(
                    Bucket=aws_dataset_bucket,
                    CreateBucketConfiguration={'LocationConstraint': aws_region}
                )
            serialize_json(folder_aws_generated_path, f"bucket_{aws_dataset_bucket}.json", dataset_bucket)
            console.print(f"[green]Bucket creation completed[/green], HTTP STATUS CODE: {dataset_bucket['ResponseMetadata']['HTTPStatusCode']}.")
        except s3_client.exceptions.BucketAlreadyOwnedByYou as error:
            console.print(f"[yellow]Bucket already created[/yellow], HTTP STATUS CODE: {error.response['ResponseMetadata']['HTTPStatusCode']}.")

        status.update(f"Updating public access configuration")

        # Ensure public access settings allow policies
        response = s3_client.put_public_access_block(
            Bucket=aws_dataset_bucket,
            PublicAccessBlockConfiguration={
                'BlockPublicAcls': True,
                'IgnorePublicAcls': True,
                'BlockPublicPolicy': False,
                'RestrictPublicBuckets': False
            },
        )
        serialize_json(folder_aws_generated_path, f"bucket_{aws_dataset_bucket}_public_access_configuration.json", response)

    console.rule(f"{step_index} - Configuring Cloudfront Distribution For {aws_deploy_bucket}")
    step_index = step_index + 1

    cloudfront_client = boto3.Session(profile_name=profile_name).client('cloudfront')
    paginator = cloudfront_client.get_paginator('list_distributions')

    origin_domain = website_endpoint.replace("http://", '')

    # CloudFront distribution configuration
    distribution_config = {
        'CallerReference': f"{aws_deploy_bucket}-distribution",  # A unique string that ensures idempotence
        'Comment': f"Cloudfront distribution for {aws_deploy_bucket}",
        'Enabled': True,
        'Origins': {
            'Quantity': 1,
            'Items': [{
                'Id': 'S3-' + aws_deploy_bucket,
                'DomainName': origin_domain,
                'CustomOriginConfig': {
                    'HTTPPort': 80,
                    'HTTPSPort': 443,
                    'OriginProtocolPolicy': 'http-only',  # Can also be https-only or match-viewer
                    'OriginSslProtocols': {
                        'Quantity': 3,
                        'Items': ['TLSv1.2', 'TLSv1.1', 'TLSv1']
                    }
                }
            }]
        },
        'DefaultCacheBehavior': {
            'TargetOriginId': 'S3-' + aws_deploy_bucket,
            'ViewerProtocolPolicy': 'redirect-to-https',
            'AllowedMethods': {
                'Quantity': 2,
                'Items': ['GET', 'HEAD'],
                'CachedMethods': {
                    'Quantity': 2,
                    'Items': ['GET', 'HEAD']
                }
            },
            'Compress': True,
            'ForwardedValues': {
                'QueryString': False,
                'Cookies': {'Forward': 'none'}
            },
            'MinTTL': 86400
        }
    }

    distribution_found = False
    distribution = None
    cloudfront_endpoint = None

    # Iterate through all CloudFront distributions
    try:
        for page in paginator.paginate():
            # Check each distribution for the specific S3 bucket as an origin
            for distribution_current in page['DistributionList'].get('Items', []):
                # Look at each origin within this distribution
                for origin in distribution_current['Origins']['Items']:
                    if origin['DomainName'] == origin_domain:
                        distribution_found = True
                        distribution = distribution_current
                        break
                if distribution_found:
                    break
            if distribution_found:
                break
    except Exception as e:
        print(f"An error occurred: {e}")

    if distribution:
        console.print("[yellow]CloudFront distribution already created[/yellow].")
    else:
        response = cloudfront_client.create_distribution(DistributionConfig=distribution_config)
        distribution = response['Distribution']
        console.print(f"[green]Cloudfront distribution initialized[/green], HTTP STATUS CODE: {response['ResponseMetadata']['HTTPStatusCode']}.")
    console.print(f"Domain name: [cyan]{distribution['DomainName']}")
    console.print(f"Comment: [cyan]{distribution.get('DistributionConfig', distribution).get('Comment', '')}")
    cloudfront_endpoint = distribution['DomainName']
    serialize_json(folder_aws_generated_path, f"cloudfront_distribution_{distribution['Id']}.json", distribution)

    if aws_dataset_bucket is not None:

        console.rule(f"{step_index} - Configuring Cloudfront Distribution For {aws_dataset_bucket}")
        step_index = step_index + 1

        dataset_origin_domain = f"{aws_dataset_bucket}.s3.us-east-2.amazonaws.com"
        caller_reference = f"{aws_dataset_bucket}-distribution"
        oac_name = f"{aws_dataset_bucket}-oac"

        # Try to retrieve existing OAC
        try:
            oac_list_response = cloudfront_client.list_origin_access_controls()
            existing_oacs = oac_list_response.get('OriginAccessControlList', {}).get('Items', [])
            oac = next((o for o in existing_oacs if o['Name'] == oac_name), None)

            if oac:
                oac_id = oac['Id']
                console.print(f"[yellow]Origin Access Control '{oac_name}' already exists[/yellow], ID: {oac_id}")
            else:
                oac_response = cloudfront_client.create_origin_access_control(
                    OriginAccessControlConfig={
                        'Name': oac_name,
                        'OriginAccessControlOriginType': 's3',
                        'SigningBehavior': 'always',
                        'SigningProtocol': 'sigv4',
                        'Description': f"OAC for {aws_dataset_bucket}"
                    }
                )
                oac_id = oac_response['OriginAccessControl']['Id']
                console.print(f"[green]Created new Origin Access Control '{oac_name}'[/green], ID: {oac_id}")
                serialize_json(folder_aws_generated_path, f"origin_access_control_{oac_id}.json", oac_response)
        except Exception as e:
            console.print(f"[red]Failed to retrieve or create Origin Access Control[/red]: {e}")
            raise

        # Check if CloudFront distribution already exists
        paginator = cloudfront_client.get_paginator('list_distributions')
        dataset_distribution = None

        try:
            for page in paginator.paginate():
                for distribution_current in page['DistributionList'].get('Items', []):
                    for origin in distribution_current['Origins']['Items']:
                        if origin['DomainName'] == dataset_origin_domain:
                            dataset_distribution = distribution_current
                            break
                    if dataset_distribution:
                        break
                if dataset_distribution:
                    break

            if dataset_distribution:
                distribution_id = dataset_distribution['Id']
                console.print(f"[yellow]CloudFront distribution already exists[/yellow], ID: {distribution_id}")
                serialize_json(folder_aws_generated_path, f"cloudfront_distribution_{distribution_id}.json", dataset_distribution)
            else:
                console.print(f"[green]No existing CloudFront distribution found for origin '{dataset_origin_domain}'[/green]")
        except Exception as e:
            console.print(f"[red]An error occurred while checking existing distributions[/red]: {e}")
            raise

        if not dataset_distribution:
            try:
                dataset_response = cloudfront_client.create_distribution(
                    DistributionConfig={
                        'CallerReference': caller_reference,
                        'Comment': f"CloudFront distribution for {aws_dataset_bucket}",
                        'Enabled': True,
                        'Origins': {
                            'Quantity': 1,
                            'Items': [{
                                'Id': f"S3-{aws_dataset_bucket}",
                                'DomainName': dataset_origin_domain,
                                'OriginAccessControlId': oac_id,
                                'S3OriginConfig': {
                                    'OriginAccessIdentity': ''
                                }
                            }]
                        },
                        'DefaultCacheBehavior': {
                            'TargetOriginId': f"S3-{aws_dataset_bucket}",
                            'ViewerProtocolPolicy': 'redirect-to-https',
                            'AllowedMethods': {
                                'Quantity': 2,
                                'Items': ['GET', 'HEAD'],
                                'CachedMethods': {
                                    'Quantity': 2,
                                    'Items': ['GET', 'HEAD']
                                }
                            },
                            'Compress': True,
                            'ForwardedValues': {
                                'QueryString': False,
                                'Cookies': {'Forward': 'none'}
                            },
                            'MinTTL': 86400
                        }
                    }
                )
                dataset_distribution = dataset_response['Distribution']
                console.print(f"[green]CloudFront distribution for dataset bucket created[/green], HTTP STATUS CODE: {dataset_response['ResponseMetadata']['HTTPStatusCode']}")
                serialize_json(folder_aws_generated_path, f"cloudfront_distribution_{dataset_distribution['Id']}.json", dataset_response)
            except Exception as e:
                console.print(f"[red]Failed to create CloudFront distribution[/red]: {e}")
                raise

        console.print(f"Domain name: [cyan]{dataset_distribution['DomainName']}")
        console.print(f"Comment: [cyan]{dataset_distribution.get('DistributionConfig', dataset_distribution).get('Comment', '')}")

    console.rule(f"{step_index} - Task Configuration Synchronization")
    step_index = step_index + 1

    status.start()
    status.update(f"Checking metadata of existing configuration items")

    s3 = boto_session.client('s3', region_name=aws_region)

    def sync_task_configs_simple(
        s3,
        *,
        aws_private_bucket: str,
        task_name: str,
        batch_name: str,
        task_config_filenames,
        folder_build_task_path: str,
        preferred_local_files,
        console
    ):
        """
        One-shot sync:
          - prefers the exact batch or falls back to a single partial match
          - stops when several partial matches make the configuration source ambiguous
          - compares LastModified vs local mtime; downloads if remote is newer or local missing
          - with prefer_local_config, uses the exact batch and keeps the selected local files
        """

        expected = list(task_config_filenames)
        expected_set = set(expected)
        local_dir = Path(folder_build_task_path)
        local_dir.mkdir(parents=True, exist_ok=True)

        # Collect batch names (top-level dirs under task_name/)
        prefix_root = f"{task_name}/"
        paginator = s3.get_paginator("list_objects_v2")
        matching_batches = set()

        for page in paginator.paginate(Bucket=aws_private_bucket, Prefix=prefix_root, Delimiter="/"):
            for cp in page.get("CommonPrefixes", []):
                name = cp["Prefix"].split("/")[1]  # "TaskName/BatchX/" -> "BatchX"
                if name == batch_name or (not preferred_local_files and batch_name in name):
                    matching_batches.add(name)

        if batch_name in matching_batches:
            matching_batches = {batch_name}
        elif len(matching_batches) > 1:
            raise RuntimeError(
                f"Multiple batches match {batch_name!r} under {task_name!r}: "
                f"{', '.join(sorted(matching_batches))}. Use an exact batch name."
            )

        if not matching_batches:
            console.print(f"[yellow]No batches found[/yellow] under [blue]{task_name}/[/blue] matching '{batch_name}'")

        # Build newest remote per filename in the selected batch
        newest_remote_by_name = {}  # filename -> obj dict with Key, LastModified, ...
        for bn in matching_batches:
            console.print(f"Remote configuration batch: [blue]{bn}[/blue]")
            prefix = f"{task_name}/{bn}/Task/"
            for page in paginator.paginate(Bucket=aws_private_bucket, Prefix=prefix):
                for obj in page.get("Contents", []):
                    fname = Path(obj["Key"]).name
                    if fname in expected_set:
                        prev = newest_remote_by_name.get(fname)
                        if prev is None or obj["LastModified"] > prev["LastModified"]:
                            newest_remote_by_name[fname] = obj

        # Counters
        task_config_items_updated = 0  # pulled from REMOTE
        task_config_items_updated_names = []
        task_config_items_updated_local = 0  # kept LOCAL
        task_config_items_updated_names_local = []
        task_config_items_to_generate = 0

        # Decide for each expected file
        for filename in expected:
            local_path = local_dir / filename
            if filename in preferred_local_files:
                console.print(f"Configuration item [blue]{filename}[/blue]: using [green]LOCAL[/green] (prefer_local_config)")
                task_config_items_updated_local += 1
                task_config_items_updated_names_local.append(filename)
                continue

            remote_obj = newest_remote_by_name.get(filename)

            if remote_obj is None:
                if local_path.exists():
                    console.print(
                        f"Configuration item [blue]{filename}[/blue] status: "
                        f"[green]LOCAL[/green] detected, [green]REMOTE[/green] not detected"
                    )
                    task_config_items_updated_local += 1
                    task_config_items_updated_names_local.append(filename)
                else:
                    console.print(
                        f"Configuration item [blue]{filename}[/blue] status: "
                        f"[green]LOCAL[/green] not detected, [green]REMOTE[/green] not detected"
                    )
                    console.print("Sample generation during next step")
                    task_config_items_to_generate += 1
                continue

            # Remote present
            remote_key = remote_obj["Key"]
            remote_dt = remote_obj["LastModified"]  # tz-aware datetime
            remote_ts = remote_dt.timestamp()

            if local_path.exists():
                local_ts = local_path.stat().st_mtime
                console.print(
                    f"Configuration item [blue]{filename}[/blue] status: "
                    f"[green]LOCAL[/green] detected, [green]REMOTE[/green] detected"
                )
                if remote_ts > local_ts:
                    console.print(f"Most recent version: [blue underline]REMOTE[/blue underline], date: {remote_dt}")
                    tmp_path = local_path.with_suffix(local_path.suffix + ".tmp")
                    s3.download_file(aws_private_bucket, remote_key, str(tmp_path))
                    os.replace(tmp_path, local_path)  # atomic move
                    task_config_items_updated += 1
                    task_config_items_updated_names.append(filename)
                else:
                    console.print(
                        f"Most recent version: [blue underline]LOCAL[/blue underline], date: {datetime.fromtimestamp(local_ts)}"
                    )
                    task_config_items_updated_local += 1
                    task_config_items_updated_names_local.append(filename)
            else:
                console.print(
                    f"Configuration item [blue]{filename}[/blue] status: "
                    f"[green]LOCAL[/green] not detected, [green]REMOTE[/green] detected"
                )
                console.print(f"Fetching remote version, date: {remote_dt}")
                tmp_path = local_path.with_suffix(local_path.suffix + ".tmp")
                s3.download_file(aws_private_bucket, remote_key, str(tmp_path))
                os.replace(tmp_path, local_path)
                task_config_items_updated += 1
                task_config_items_updated_names.append(filename)

        # Summary (kept identical in spirit to your original)
        console.print(f"Configuration items synchronized: {task_config_items_updated}")
        console.print(f"Items fetched from [green]REMOTE[/green]: {task_config_items_updated}, {task_config_items_updated_names}")
        console.print(f"Items available from [green]LOCAL[/green]: {task_config_items_updated_local}, {task_config_items_updated_names_local}")
        console.print(f"Items to generate: {task_config_items_to_generate}")


    sync_task_configs_simple(
        s3,
        aws_private_bucket=aws_private_bucket,
        task_name=task_name,
        batch_name=batch_name,
        task_config_filenames=task_config_filenames,
        folder_build_task_path=folder_build_task_path,
        preferred_local_files=preferred_local_files,
        console=console,
    )

    status.stop()

    # Enable worker resume only for new batches with a stepper.
    setup_session = boto3.Session(profile_name=profile_name, region_name=aws_region)
    task_settings_file = Path(folder_build_task_path) / filename_task_settings_config
    supports_resume = (not task_settings_file.exists()
                       or read_json(task_settings_file).get('modality') != 'conversational')
    setup_dynamodb = setup_session.client('dynamodb')
    generator_setup = register_generator_batch(
        setup_session, aws_region, aws_private_bucket, aws_deploy_bucket, task_name, batch_name,
        table_acl_name, table_data_name, table_logging_name
    )
    resume = register_resume_batch(
        setup_dynamodb, iam_client, aws_region, aws_account_id, aws_private_bucket, task_name, batch_name,
        table_acl_name, table_data_name, supports_resume
    )
    batch_dynamodb = setup_dynamodb if resume or generator_setup else dynamodb_client
    generator_tags = generator_record_tags(generator_setup[1], task_name, batch_name) if generator_setup else []

    console.rule(f"{step_index} - Table [cyan underline]{table_data_name}[/cyan underline] Setup")
    step_index = step_index + 1

    try:
        table_name = table_data_name
        options = resume_table_options(aws_region, aws_account_id, table_name, resume.installation, resume.scope) if resume else {}
        if generator_tags:
            options['Tags'] = options.get('Tags', []) + generator_tags
        table = batch_dynamodb.create_table(
            TableName=table_name,
            AttributeDefinitions=[
                {'AttributeName': 'identifier', 'AttributeType': 'S'},
                {'AttributeName': 'sequence', 'AttributeType': 'S'},
                {'AttributeName': 'sequence_number', 'AttributeType': 'S'},
            ],
            KeySchema=[
                {'AttributeName': 'identifier', 'KeyType': 'HASH'},
                {'AttributeName': 'sequence', 'KeyType': 'RANGE'}
            ],
            GlobalSecondaryIndexes=[
                {
                    'IndexName': 'identifier-sequence_number',
                    'KeySchema': [
                        {
                            'AttributeName': 'identifier',
                            'KeyType': 'HASH',
                        },
                        {
                            'AttributeName': 'sequence_number',
                            'KeyType': 'RANGE'
                        }
                    ],
                    "Projection": {
                        "ProjectionType": "ALL"
                    },
                }
            ],
            BillingMode='PAY_PER_REQUEST', **options
        )
        serialize_json(folder_aws_generated_path, f"dynamodb_table_{table_name}.json", table)
        status.stop()
        console.print(f"{table_data_name} created")
    except batch_dynamodb.exceptions.ResourceInUseException:
        status.stop()
        console.print(f"Table [cyan underline]{table_data_name}[/cyan underline] already created")

    console.rule(f"{step_index} - Table [cyan underline]{table_acl_name}[/cyan underline] Setup")
    step_index = step_index + 1

    try:
        table_name = table_acl_name
        options = resume_table_options(aws_region, aws_account_id, table_name, resume.installation, resume.scope) if resume else {}
        if generator_tags:
            options['Tags'] = options.get('Tags', []) + generator_tags
        table = batch_dynamodb.create_table(
            TableName=table_name,
            AttributeDefinitions=[
                {'AttributeName': 'identifier', 'AttributeType': 'S'},
                {'AttributeName': 'unit_id', 'AttributeType': 'S'},
                {'AttributeName': 'time_arrival', 'AttributeType': 'S'},
                {'AttributeName': 'ip_address', 'AttributeType': 'S'},
            ],
            KeySchema=[
                {'AttributeName': 'identifier', 'KeyType': 'HASH'},
                # If you want to use ip_address as part of the primary key:
                {'AttributeName': 'ip_address', 'KeyType': 'RANGE'}
            ],
            GlobalSecondaryIndexes=[
                {
                    'IndexName': 'unit_id-index',
                    'KeySchema': [
                        {
                            'AttributeName': 'unit_id',
                            'KeyType': 'HASH',
                        },
                        {
                            'AttributeName': 'time_arrival',
                            'KeyType': 'RANGE'
                        }
                    ],
                    "Projection": {
                        "ProjectionType": "ALL"
                    },
                },
                {
                    'IndexName': 'identifier-index',
                    'KeySchema': [
                        {
                            'AttributeName': 'identifier',
                            'KeyType': 'HASH',
                        },
                        {
                            'AttributeName': 'time_arrival',
                            'KeyType': 'RANGE'
                        }
                    ],
                    "Projection": {
                        "ProjectionType": "ALL"
                    },
                },
                {
                    'IndexName': 'ip_address-index',
                    'KeySchema': [
                        {
                            'AttributeName': 'ip_address',
                            'KeyType': 'HASH',
                        },
                        {
                            'AttributeName': 'time_arrival',
                            'KeyType': 'RANGE'
                        }
                    ],
                    "Projection": {
                        "ProjectionType": "ALL"
                    },
                }
            ],
            BillingMode='PAY_PER_REQUEST', **options
        )
        serialize_json(folder_aws_generated_path, f"dynamodb_table_{table_name}.json", table)
        console.print(f"Table [green]{table_acl_name}[/green] created")
    except batch_dynamodb.exceptions.ResourceInUseException:
        console.print(f"Table [cyan underline]{table_acl_name}[/cyan underline] already created")

    if resume:
        for table_name in (table_acl_name, table_data_name):
            verify_resume_table(
                batch_dynamodb, table_name, resume_table_options(aws_region, aws_account_id, table_name, resume.installation, resume.scope)
            )

    if generator_setup:
        register_generator_record_tables(setup_dynamodb, generator_setup, task_name, batch_name,
                                         table_acl_name, table_data_name)

    console.rule(f"{step_index} - API Gateway {api_gateway_name} Setup")
    step_index = step_index + 1

    status.start()
    status.update(f"Creating gateway")

    api_gateway_available = [item for page in api_gateway_client.get_paginator('get_apis').paginate()
                             for item in page['Items']]
    if not any(api for api in api_gateway_available if api['Name'] == api_gateway_name):
        response = api_gateway_client.create_api(
            CorsConfiguration={
                'AllowCredentials': False,
                'AllowHeaders': [
                    '*'
                ],
                'AllowMethods': [
                    'GET',
                    'POST',
                    'OPTIONS'
                ],
                'AllowOrigins': [
                    f"https://{aws_deploy_bucket}.s3.{aws_region}.amazonaws.com",
                    f"https://{cloudfront_endpoint}",
                    f"{website_endpoint}",
                ],
                'ExposeHeaders': [
                    'x-msedge-clientid',
                    'x-msedge-clientip',
                    'x-search-location'
                ],
                'MaxAge': 300
            },
            Name=api_gateway_name,
            ProtocolType='HTTP'
        )
        api_gateway = response
        serialize_json(folder_aws_generated_path, f"api_gateway_{api_gateway_name}.json", response)
        console.print(f"[green]API Gateway created, HTTP STATUS CODE: {response['ResponseMetadata']['HTTPStatusCode']}.")
    else:
        console.print("[yellow]API Gateway already created.")
        api_gateway = [api for api in api_gateway_available if api['Name'] == api_gateway_name][0]
        origin_allowed = f"https://{aws_deploy_bucket}.s3.{aws_region}.amazonaws.com"
        cors_configuration = api_gateway.get('CorsConfiguration', {})
        origins_already_allowed = cors_configuration.get('AllowOrigins', [])
        if origin_allowed not in origins_already_allowed:
            cors_configuration = {
                **cors_configuration,
                "AllowOrigins": [*origins_already_allowed, origin_allowed],
                "AllowMethods": list(dict.fromkeys(cors_configuration.get('AllowMethods', []) + ["GET", "POST", "OPTIONS"]))
            }
            response = api_gateway_client.update_api(ApiId=api_gateway['ApiId'], CorsConfiguration=cors_configuration)
            console.print(f"CORS configuration updated")
            console.print(f"Allowed origin: {origin_allowed}")
        status.stop()
    console.print(f"Identifier: [cyan]{api_gateway['ApiId']}[/cyan]")
    console.print(f"Endpoint: [cyan]{api_gateway['ApiEndpoint']}[/cyan]")

    status.update(f"Fetching available integrations")
    api_integrations = [item for page in api_gateway_client.get_paginator('get_integrations').paginate(
        ApiId=api_gateway['ApiId']
    ) for item in page['Items']]

    status.update("Creating Brave HTTP proxy integration")
    brave_integration_uri = "https://api.search.brave.com/res/v1/web/search"
    brave_api_integration = None

    for api_integration_current in api_integrations:
        if (
            api_integration_current["IntegrationType"] == "HTTP_PROXY"
            and api_integration_current["IntegrationUri"] == brave_integration_uri
        ):
            brave_api_integration = api_integration_current
            console.print("[yellow]Brave HTTP proxy integration already created")
            break

    if not brave_api_integration:
        brave_api_integration = api_gateway_client.create_integration(
            ApiId=api_gateway["ApiId"],
            IntegrationType="HTTP_PROXY",
            IntegrationMethod="GET",
            PayloadFormatVersion="1.0",
            IntegrationUri=brave_integration_uri,
        )
        console.print("[green]Brave HTTP proxy integration created")

    console.print(f"Identifier: [cyan underline]{brave_api_integration['IntegrationId']}")
    console.print(f"URI: [cyan underline]{brave_api_integration['IntegrationUri']}")
    serialize_json(
        folder_aws_generated_path,
        f"api_gateway_{api_gateway_name}_integration_{brave_api_integration['IntegrationId']}.json",
        brave_api_integration,
    )

    status.update("Creating Google HTTP proxy integration")
    google_integration_uri = "https://www.googleapis.com/customsearch/v1"
    google_api_integration = None

    for api_integration_current in api_integrations:
        if (
            api_integration_current["IntegrationType"] == "HTTP_PROXY"
            and api_integration_current["IntegrationUri"] == google_integration_uri
        ):
            google_api_integration = api_integration_current
            console.print("[yellow]Google HTTP proxy integration already created")
            break

    if not google_api_integration:
        google_api_integration = api_gateway_client.create_integration(
            ApiId=api_gateway["ApiId"],
            IntegrationType="HTTP_PROXY",
            IntegrationMethod="GET",
            PayloadFormatVersion="1.0",
            IntegrationUri=google_integration_uri,
        )
        console.print("[green]Google HTTP proxy integration created")

    console.print(f"Identifier: [cyan underline]{google_api_integration['IntegrationId']}")
    console.print(f"URI: [cyan underline]{google_api_integration['IntegrationUri']}")
    serialize_json(
        folder_aws_generated_path,
        f"api_gateway_{api_gateway_name}_integration_{google_api_integration['IntegrationId']}.json",
        google_api_integration,
    )

    status.update(f"Fetching available API routes")
    api_routes = [item for page in api_gateway_client.get_paginator('get_routes').paginate(
        ApiId=api_gateway['ApiId']
    ) for item in page['Items']]

    brave_route_name = "GET /brave"
    status.update(f"Creating {brave_route_name} api route")

    try:
        brave_response = api_gateway_client.create_route(
            ApiId=api_gateway["ApiId"],
            RouteKey=brave_route_name,
            Target=f"integrations/{brave_api_integration['IntegrationId']}",
        )
        brave_api_route = brave_response
        console.print(
            "[green]Brave API route created[/green], "
            f"HTTP STATUS CODE: {brave_response['ResponseMetadata']['HTTPStatusCode']}."
        )
    except api_gateway_client.exceptions.ConflictException:
        for api_route_candidate in api_routes:
            if api_route_candidate["RouteKey"] == brave_route_name:
                brave_api_route = api_route_candidate
                console.print(
                    f"[yellow]Brave API route [cyan]{brave_route_name}[/cyan] already created."
                )
                break

    console.print(f"Identifier: [cyan underline]{brave_api_route['RouteId']}")
    console.print(f"Key: [cyan underline]{brave_api_route['RouteKey']}")
    console.print(f"Target: [cyan underline]{brave_api_route['Target']}")
    serialize_json(
        folder_aws_generated_path,
        f"api_gateway_{api_gateway_name}_route_{brave_api_route['RouteId']}.json",
        brave_api_route,
    )

    google_route_name = "GET /google"
    status.update(f"Creating {google_route_name} api route")

    try:
        google_response = api_gateway_client.create_route(
            ApiId=api_gateway["ApiId"],
            RouteKey=google_route_name,
            Target=f"integrations/{google_api_integration['IntegrationId']}",
        )
        google_api_route = google_response
        console.print(
            "[green]Google API route created[/green], "
            f"HTTP STATUS CODE: {google_response['ResponseMetadata']['HTTPStatusCode']}."
        )
    except api_gateway_client.exceptions.ConflictException:
        for api_route_candidate in api_routes:
            if api_route_candidate["RouteKey"] == google_route_name:
                google_api_route = api_route_candidate
                console.print(
                    f"[yellow]Google API route [cyan]{google_route_name}[/cyan] already created."
                )
                break

    console.print(f"Identifier: [cyan underline]{google_api_route['RouteId']}")
    console.print(f"Key: [cyan underline]{google_api_route['RouteKey']}")
    console.print(f"Target: [cyan underline]{google_api_route['Target']}")
    serialize_json(
        folder_aws_generated_path,
        f"api_gateway_{api_gateway_name}_route_{google_api_route['RouteId']}.json",
        google_api_route,
    )

    status.update(f"Creating auto deployment stage")
    try:
        response = api_gateway_client.create_stage(
            ApiId=api_gateway['ApiId'],
            StageName="$default",
            AutoDeploy=True
        )
        console.print(f"[green]Deployment stage created, HTTP STATUS CODE: {response['ResponseMetadata']['HTTPStatusCode']}.")
    except api_gateway_client.exceptions.ConflictException:
        console.print("[yellow]Deployment stage already created.")
    response = api_gateway_client.get_stage(
        ApiId=api_gateway['ApiId'],
        StageName="$default",
    )
    api_stage = response
    api_stage_endpoint = f"https://{api_gateway['ApiId']}.execute-api.{aws_region}.amazonaws.com"
    console.print(f"Endpoint: [cyan]{api_stage_endpoint}[/cyan]")
    serialize_json(folder_aws_generated_path, f"api_gateway_{api_gateway_name}_stage_default.json", response)

    console.rule(f"{step_index} - Logging Infrastructure Setup")
    step_index = step_index + 1

    status.start()
    console.print(f"Modality chosen: [cyan on white]{server_config}")

    endpoint = ""  # default logging endpoint for the frontend

    if server_config == "aws":

        status.update(f"Setting up policies")

        policies = []
        roles = []

        policy_list = [file for file in os.listdir(f"{folder_aws_path}policy") if 'To' in file]
        for file in track(policy_list, description="Setting up policies and roles..."):
            name = file.split('.')[0]
            with open(f"{folder_aws_path}policy/{file}") as f:
                policy_document = json.dumps(json.load(f))
            try:
                policy = iam_client.create_policy(
                    PolicyName=name,
                    PolicyDocument=policy_document,
                    Path=iam_path,
                    Description="Required by Crowd_Frame's logging system"
                )['Policy']
                serialize_json(folder_aws_generated_path, f"policy_{policy['PolicyName']}.json", policy)
            except iam_client.exceptions.EntityAlreadyExistsException:
                policies.append(name)

            with open(f"{folder_aws_path}policy/{name.split('To')[0]}.json") as f:
                policy_document = json.dumps(json.load(f))
            try:
                role = iam_client.create_role(
                    RoleName=name,
                    AssumeRolePolicyDocument=policy_document,
                    Path=iam_path,
                    Description="Required by Crowd_Frame's logging system"
                )['Role']
                serialize_json(folder_aws_generated_path, f"role_{role['RoleName']}.json", role)
            except iam_client.exceptions.EntityAlreadyExistsException:
                roles.append(name)
            iam_client.attach_role_policy(
                RoleName=name,
                PolicyArn=f"arn:aws:iam::{aws_account_id}:policy{iam_path}{name}"
            )
        # Keep the logger timestamp update permission scoped to this region and attribute.
        logger_update_policy_name = f"LoggerProcessingTimeUpdate-{aws_region}"
        logger_update_policy = {
            "Version": "2012-10-17",
            "Statement": [{
                "Sid": "AllowLoggerProcessingTimeUpdate",
                "Effect": "Allow",
                "Action": ["dynamodb:UpdateItem"],
                "Resource": [f"arn:aws:dynamodb:{aws_region}:{aws_account_id}:table/Crowd_Frame-*_Logger"],
                "Condition": {
                    "ForAllValues:StringEquals": {
                        "dynamodb:Attributes": ["worker", "sequence", "last_processed_time"]
                    },
                    "StringEquals": {"dynamodb:ReturnValues": "NONE"}
                }
            }]
        }
        try:
            logger_update_policy_existing = iam_client.get_role_policy(
                RoleName='LambdaToDynamoDBAndS3', PolicyName=logger_update_policy_name
            )['PolicyDocument']
        except iam_client.exceptions.NoSuchEntityException:
            iam_client.put_role_policy(
                RoleName='LambdaToDynamoDBAndS3',
                PolicyName=logger_update_policy_name,
                PolicyDocument=json.dumps(logger_update_policy)
            )
        else:
            if logger_update_policy_existing != logger_update_policy:
                raise ValueError(f"Policy {logger_update_policy_name} differs from the expected logger permissions; review it before updating.")
        serialize_json(folder_aws_generated_path, f"policy_{logger_update_policy_name}.json", logger_update_policy)
        status.stop()
        if policies:
            console.print(f"The following policies were already created {policies}")
        if roles:
            console.print(f"The following roles were already created {roles}")
        if not policies and roles:
            console.print("[green]Policies correctly set up")

        status.start()
        status.update(f"Table {table_logging_name} Setup")

        try:
            table_name = table_logging_name
            table = dynamodb_client.create_table(
                TableName=table_name,
                AttributeDefinitions=[{'AttributeName': 'sequence', 'AttributeType': 'S'}, {'AttributeName': 'worker', 'AttributeType': 'S'}],
                KeySchema=[{'AttributeName': 'worker', 'KeyType': 'HASH'}, {'AttributeName': 'sequence', 'KeyType': 'RANGE'}],
                BillingMode='PAY_PER_REQUEST'
            )
            serialize_json(folder_aws_generated_path, f"dynamodb_table_{table_name}.json", table)
            status.stop()
            console.print(f"[green] Table {table_logging_name} created")
        except dynamodb_client.exceptions.ResourceInUseException:
            status.stop()
            console.print(f"[yellow] Table {table_logging_name} already created")

        status.start()
        status.update('Queue service setup')

        queue = {}
        queue_name = "Crowd_Frame-Queue"
        function_name = 'Crowd_Frame-Logger'
        dead_letter_queue_name = f"{queue_name}-DLQ"
        try:
            dead_letter_queue = sqs_client.get_queue_url(
                QueueName=dead_letter_queue_name, QueueOwnerAWSAccountId=aws_account_id
            )
        except sqs_client.exceptions.QueueDoesNotExist:
            dead_letter_queue = sqs_client.create_queue(
                QueueName=dead_letter_queue_name,
                Attributes={'MessageRetentionPeriod': '1209600'}
            )
        dead_letter_attributes = sqs_client.get_queue_attributes(
            QueueUrl=dead_letter_queue['QueueUrl'], AttributeNames=['All']
        )['Attributes']
        if int(dead_letter_attributes['MessageRetentionPeriod']) != 1209600:
            raise RuntimeError(f"Queue {dead_letter_queue_name} has a different retention period; review it before updating.")
        redrive_policy = {
            'deadLetterTargetArn': dead_letter_attributes['QueueArn'],
            'maxReceiveCount': '5'
        }
        queue_new = False
        try:
            queue = sqs_client.get_queue_url(QueueName=queue_name, QueueOwnerAWSAccountId=aws_account_id)
        except sqs_client.exceptions.QueueDoesNotExist:
            with open(f"{folder_aws_path}policy/SQSPolicy.json") as f:
                policy_document = json.dumps(json.load(f))
            queue = sqs_client.create_queue(
                QueueName=queue_name,
                Attributes={
                    'Policy': policy_document,
                    'VisibilityTimeout': '120',
                    'RedrivePolicy': json.dumps(redrive_policy)
                }
            )
            queue_new = True
            status.stop()
            console.print("Queue created")
        else:
            status.stop()
            console.print("Queue already created")
        attributes = sqs_client.get_queue_attributes(
            QueueUrl=queue['QueueUrl'],
            AttributeNames=['All']
        )
        queue['Attributes'] = attributes['Attributes']
        if int(queue['Attributes'].get('MessageRetentionPeriod', '345600')) >= 1209600:
            raise RuntimeError(f"Queue {queue_name} must retain messages for less time than its dead-letter queue.")
        if 'RedrivePolicy' in queue['Attributes']:
            redrive_policy_existing = json.loads(queue['Attributes']['RedrivePolicy'])
            if redrive_policy_existing.get('deadLetterTargetArn') != redrive_policy['deadLetterTargetArn'] or str(redrive_policy_existing.get('maxReceiveCount')) != redrive_policy['maxReceiveCount']:
                raise RuntimeError(f"Queue {queue_name} has different dead-letter settings; review them before updating.")
        else:
            # Use the setup profile to configure the shared queue without broadening config-user permissions.
            sqs_update_client = boto3.Session(profile_name=profile_name, region_name=aws_region).client('sqs')
            sqs_update_client.set_queue_attributes(
                QueueUrl=queue['QueueUrl'],
                Attributes={'RedrivePolicy': json.dumps(redrive_policy)}
            )
        for attempt in range(30):
            queue['Attributes'] = sqs_client.get_queue_attributes(
                QueueUrl=queue['QueueUrl'], AttributeNames=['All']
            )['Attributes']
            redrive_policy_current = json.loads(queue['Attributes'].get('RedrivePolicy', '{}'))
            if redrive_policy_current.get('deadLetterTargetArn') == redrive_policy['deadLetterTargetArn'] and str(redrive_policy_current.get('maxReceiveCount')) == redrive_policy['maxReceiveCount']:
                break
            time.sleep(2)
        else:
            raise RuntimeError(f"Queue {queue_name} did not enable its dead-letter queue.")
        serialize_json(folder_aws_generated_path, f"queue_{queue_name}.json", queue)

        # Enable individual SQS failures before publishing updated Lambda code.
        try:
            source_mappings = lambda_client.list_event_source_mappings(
                EventSourceArn=queue['Attributes']['QueueArn'], FunctionName=function_name
            )['EventSourceMappings']
        except lambda_client.exceptions.ResourceNotFoundException:
            source_mappings = []
        for mapping in source_mappings:
            if mapping.get('FunctionResponseTypes', []) != ['ReportBatchItemFailures']:
                lambda_client.update_event_source_mapping(
                    UUID=mapping['UUID'], FunctionResponseTypes=['ReportBatchItemFailures']
                )
                for attempt in range(30):
                    updated_mappings = lambda_client.list_event_source_mappings(
                        EventSourceArn=queue['Attributes']['QueueArn'], FunctionName=function_name
                    )['EventSourceMappings']
                    updated_mapping = next((item for item in updated_mappings if item['UUID'] == mapping['UUID']), None)
                    if updated_mapping and updated_mapping.get('FunctionResponseTypes') == ['ReportBatchItemFailures'] and updated_mapping['State'] in ['Enabled', 'Disabled']:
                        break
                    time.sleep(2)
                else:
                    raise RuntimeError(f"Event source mapping {mapping['UUID']} did not enable individual SQS failures.")

        status.start()
        status.update('Lambda setup')
        function_runtime = 'nodejs24.x'
        function_handler = 'index.handler'
        function_role = f'arn:aws:iam::{aws_account_id}:role{iam_path}LambdaToDynamoDBAndS3'
        function_timeout = 20
        function_package_type = 'Zip'
        function_new = False
        with open(f"{folder_aws_path}index.js", 'rb') as f:
            function_source = f.read().replace(b'\r\n', b'\n')
        # Reuse the existing ZIP when the source matches across checkouts.
        try:
            with ZipFile(f"{folder_aws_path}index.zip") as zipf:
                function_package_current = (zipf.namelist() == ['index.js']
                                            and zipf.read('index.js').replace(b'\r\n', b'\n') == function_source)
        except (FileNotFoundError, BadZipFile):
            function_package_current = False
        if not function_package_current:
            Path(folder_aws_path, 'index.zip').write_bytes(package_lambda_code('index.js', function_source))
        with open(f"{folder_aws_path}index.zip", 'rb') as f:
            function_code = f.read()
        try:
            response = lambda_client.create_function(
                FunctionName=function_name,
                Runtime=function_runtime,
                Handler=function_handler,
                Role=function_role,
                Code={'ZipFile': function_code},
                Timeout=function_timeout,
                PackageType=function_package_type
            )
            function_new = True
            serialize_json(folder_aws_generated_path, f"lambda_{function_name}.json", response)
            console.print('[green]Function created.')
        except lambda_client.exceptions.ResourceConflictException as error:
            # Use the setup profile to update existing code without broadening config-user permissions.
            lambda_update_client = boto3.Session(profile_name=profile_name, region_name=aws_region).client('lambda')
            response = lambda_update_client.get_function_configuration(FunctionName=function_name)
            function_configuration_expected = {
                'Handler': function_handler,
                'Role': function_role,
                'Timeout': function_timeout,
                'PackageType': function_package_type
            }
            function_configuration_different = {
                field: (response.get(field), expected)
                for field, expected in function_configuration_expected.items()
                if response.get(field) != expected
            }
            if function_configuration_different:
                status.stop()
                console.print(f"[yellow]Function {function_name} in {aws_region} has different configuration.")
                for field, (online, local) in function_configuration_different.items():
                    console.print(f"{field}: online {online}, local {local}.")
                raise RuntimeError('Review the shared Lambda configuration before retrying. The function was not updated.')
            function_code_hash = lambda_package_hash(function_code)
            function_code_changed = (response['CodeSha256'] != function_code_hash
                                     and not lambda_source_matches('index.js', function_source, response['CodeSha256']))
            function_runtime_changed = response['Runtime'] != function_runtime
            expected_code_hash = function_code_hash if function_code_changed else response['CodeSha256']
            if function_code_changed or function_runtime_changed:
                status.stop()
                console.print(f"[yellow]Function {function_name} in {aws_region} is shared by all tasks in this region.")
                if function_code_changed:
                    console.print(f"Code package differs: online {response['CodeSha256']}, local {function_code_hash}.")
                if function_runtime_changed:
                    console.print(f"Runtime differs: online {response['Runtime']}, local {function_runtime}.")
                if console.input('[yellow]Update the shared function to the local version? [y/N] ').strip().lower() != 'y':
                    raise RuntimeError('Lambda differs from the local version. Initialization stopped without updating the function.')
                status.start()
                if function_runtime_changed:
                    lambda_update_client.update_function_configuration(
                        FunctionName=function_name,
                        Runtime=function_runtime,
                        RevisionId=response['RevisionId']
                    )
                    lambda_update_client.get_waiter('function_updated_v2').wait(FunctionName=function_name)
                    response = lambda_update_client.get_function_configuration(FunctionName=function_name)
                if function_code_changed:
                    lambda_update_client.update_function_code(
                        FunctionName=function_name,
                        ZipFile=function_code,
                        RevisionId=response['RevisionId']
                    )
                    lambda_update_client.get_waiter('function_updated_v2').wait(FunctionName=function_name)
                    response = lambda_update_client.get_function_configuration(FunctionName=function_name)
                if response['CodeSha256'] != expected_code_hash or response['Runtime'] != function_runtime:
                    raise RuntimeError('Lambda update did not match the local code and runtime. Initialization stopped.')
                console.print('[green]Function updated to the local code and runtime.')
            else:
                console.print(f"[yellow]Function already up to date.")
            serialize_json(folder_aws_generated_path, f"lambda_{function_name}.json", response)
        status.stop()

        status.start()
        status.update('Event source mapping between queue and lambda setup')
        source_mappings = lambda_client.list_event_source_mappings(
            EventSourceArn=queue['Attributes']['QueueArn'], FunctionName=function_name
        )
        if queue_new or function_new or len(source_mappings['EventSourceMappings']) <= 0:
            for mapping in source_mappings['EventSourceMappings']:
                lambda_client.delete_event_source_mapping(UUID=mapping['UUID'])
            time.sleep(61)
            response = lambda_client.create_event_source_mapping(
                EventSourceArn=queue['Attributes']['QueueArn'],
                FunctionName=function_name,
                Enabled=True,
                FunctionResponseTypes=['ReportBatchItemFailures'],
            )
            console.print(f"[green]Event source mapping between {queue_name} and {function_name} created.")
            serialize_json(folder_aws_generated_path, f"lambda_event_source_mapping_{response['UUID']}.json", response)
        else:
            console.print(f"[yellow]Event source mapping already created.")
        status.stop()

        status.start()
        status.update("Fetching available integrations")
        api_integrations = api_gateway_client.get_integrations(
            ApiId=api_gateway["ApiId"],
            MaxResults="5",
        )["Items"]

        # ----------------------------------------------------------------------
        # SQS logging integration (AWS_PROXY) — used by POST /log
        # ----------------------------------------------------------------------
        queue_url = f"https://sqs.{aws_region}.amazonaws.com/{aws_account_id}/{queue_name}"

        status.update("Creating gateway integration between /log route and SQS queue")
        sqs_integration = None
        for api_integration_current in api_integrations:
            if (
                api_integration_current["IntegrationType"] == "AWS_PROXY"
                and api_integration_current.get("IntegrationSubtype") == "SQS-SendMessage"
                and api_integration_current.get("RequestParameters", {}).get("QueueUrl") == queue_url
            ):
                sqs_integration = api_integration_current
                console.print("[yellow]AWS proxy integration with SQS already created.")
                break

        if not sqs_integration:
            response = api_gateway_client.create_integration(
                ApiId=api_gateway["ApiId"],
                IntegrationType="AWS_PROXY",
                IntegrationSubtype="SQS-SendMessage",
                PayloadFormatVersion="1.0",
                CredentialsArn=f"arn:aws:iam::{aws_account_id}:role{iam_path}GatewayToSQS",
                RequestParameters={
                    "QueueUrl": queue_url,
                    "MessageBody": "$request.body",
                },
            )
            sqs_integration = response
            console.print(
                "[green]AWS proxy integration with SQS created, "
                f"HTTP STATUS CODE: {response['ResponseMetadata']['HTTPStatusCode']}"
            )

        console.print(f"Identifier: [cyan underline]{sqs_integration['IntegrationId']}")
        console.print(f"Queue URL: [cyan underline]{queue_url}")
        serialize_json(
            folder_aws_generated_path,
            f"api_gateway_{api_gateway_name}_integration_{sqs_integration['IntegrationId']}.json",
            sqs_integration,
        )

        # ----------------------------------------------------------------------
        # Route POST /log → SQS integration
        # ----------------------------------------------------------------------
        api_route_name = "POST /log"
        status.update(f"Creating {api_route_name} api route")

        log_route = None
        try:
            response = api_gateway_client.create_route(
                ApiId=api_gateway["ApiId"],
                RouteKey=api_route_name,
                Target=f"integrations/{sqs_integration['IntegrationId']}",
            )
            log_route = response
            console.print(
                "[green]API route created[/green], "
                f"HTTP STATUS CODE: {response['ResponseMetadata']['HTTPStatusCode']}."
            )
        except api_gateway_client.exceptions.ConflictException:
            for api_route_candidate in api_routes:
                if api_route_candidate["RouteKey"] == api_route_name:
                    log_route = api_route_candidate
                    console.print(
                        f"[yellow]API route [cyan]{api_route_name}[/cyan] already created."
                    )
                    break

        console.print(f"Identifier: [cyan underline]{log_route['RouteId']}")
        console.print(f"Key: [cyan underline]{log_route['RouteKey']}")
        console.print(f"Target: [cyan underline]{log_route['Target']}")
        serialize_json(
            folder_aws_generated_path,
            f"api_gateway_{api_gateway_name}_route_{log_route['RouteId']}.json",
            log_route,
        )

        # Limit logging traffic without changing the other API routes.
        log_route_throttling = {"ThrottlingRateLimit": 500.0, "ThrottlingBurstLimit": 1000}
        default_route_settings = api_stage.get('DefaultRouteSettings', {})
        for setting, limit in log_route_throttling.items():
            if setting in default_route_settings and default_route_settings[setting] < limit:
                raise RuntimeError(f"The default API throttling is stricter than {api_route_name}; review it before updating.")
        route_settings = api_stage.get('RouteSettings', {}).copy()
        log_route_settings = route_settings.get(api_route_name, {}).copy()
        for setting, limit in log_route_throttling.items():
            if setting in log_route_settings and log_route_settings[setting] != limit:
                raise RuntimeError(f"Existing {api_route_name} throttling differs; review it before updating.")
        if any(setting not in log_route_settings for setting in log_route_throttling):
            log_route_settings.update(log_route_throttling)
            route_settings[api_route_name] = log_route_settings
            api_gateway_client.update_stage(
                ApiId=api_gateway['ApiId'], StageName="$default", RouteSettings=route_settings
            )
            api_stage = api_gateway_client.get_stage(ApiId=api_gateway['ApiId'], StageName="$default")
            serialize_json(folder_aws_generated_path, f"api_gateway_{api_gateway_name}_stage_default.json", api_stage)
            console.print(f"[green]Throttling configured for {api_route_name}[/green]")

        # Derive the API Gateway /log endpoint for the frontend
        endpoint = f"{api_stage_endpoint}/log"

    elif server_config == "custom":
        console.print("Please insert your custom logging endpoint: ")
        endpoint = console.input()
    elif server_config == "none":
        console.print("Logging infrastructure not deployed")
        endpoint = ""
    else:
        raise Exception(
            "Your [italic]server_config[/italic] environment variable must be set to [white on black]aws[/white on black], [white on black]custom[/white on black] or [white on black]none[/white on black]")

    status.stop()

    console.rule(f"{step_index} - HITs Solver Setup")
    step_index = step_index + 1

    console.print(f"Environment variable [blue]enable_solver[/blue] value: [cyan]{enable_solver}")

    if enable_solver:

        console.print(f"HITs solver deployment started")

        docker_client = docker.from_env()
        solver_compose = DATA_DIR / "docker" / "docker-compose.yml"
        docker_whales = DockerClient(compose_files=[str(solver_compose)])

        status.update(f"Starting solver")

        # Remove the reverse proxy created by earlier configurations of this project.
        old_proxies = docker_client.containers.list(all=True, filters={"label": "com.docker.compose.service=reverse-proxy"})
        for old_proxy in old_proxies:
            if old_proxy.labels.get("com.docker.compose.project.working_dir") == str(solver_compose.parent):
                old_proxy.remove(force=True)

        docker_whales.compose.up(detach=True, pull="missing", wait=True, wait_timeout=60)

        for container in docker_whales.compose.ps():
            console.print(f"Container with name [green]{container.name}[/green] and {container.image} deployed")

        hit_solver_endpoint = "/hit-solver"

    else:
        console.print("HITs solver not deployed")
        hit_solver_endpoint = None

    console.rule(f"{step_index} - Cognito Workers Configuration")
    step_index = step_index + 1

    status.start()
    status.update('Configuring worker access')
    worker_resume_endpoint = ''
    resume_invoke_arn = None
    if resume:
        route, resume_invoke_arn = configure_resume_route(
            setup_session, aws_region, aws_account_id, aws_private_bucket, resume, api_gateway['ApiId'],
            (f'https://{cloudfront_endpoint}', f'https://{aws_deploy_bucket}.s3.{aws_region}.amazonaws.com',
             website_endpoint, 'http://localhost:4200', 'http://127.0.0.1:4200'), iam_path
        )
        worker_resume_endpoint = f'{api_stage_endpoint}{route}'
    worker_configuration = configure_workers(
        setup_session.client('cognito-identity'), iam_client,
        aws_region, aws_account_id, aws_private_bucket, aws_deploy_bucket, aws_dataset_bucket,
        task_name, batch_name, table_acl_name, table_data_name, iam_path, resume_invoke_arn,
        shared_installation=resume.installation if resume and resume.shared else None
    )
    serialize_json(folder_aws_generated_path, 'cognito_workers.json', worker_configuration)
    console.print('[green]Cognito worker access configured for this task/batch.')

    console.rule(f"{step_index} - Budgeting Setting")
    step_index = step_index + 1

    status.start()
    status.update(f"Creating role")

    role_name = "Budgeting"
    budget_name = "crowdsourcing-tasks"

    budget_policy_document = {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Effect": "Allow",
                "Action": [
                    "iam:PassRole"
                ],
                "Resource": "*",
                "Condition": {
                    "StringEquals": {
                        "iam:PassedToService": "budgets.amazonaws.com"
                    }
                }
            },
            {
                "Effect": "Allow",
                "Action": [
                    "budgets:*",
                    "billing:GetBillingDetails",
                    "billing:UpdateBillingPreferences",
                    "ec2:DescribeInstances",
                    "iam:ListGroups",
                    "iam:ListPolicies",
                    "iam:ListRoles",
                    "iam:ListUsers",
                    "iam:AttachUserPolicy",
                    "organizations:ListAccounts",
                    "organizations:ListOrganizationalUnitsForParent",
                    "organizations:ListPolicies",
                    "organizations:ListRoots",
                    "rds:DescribeDBInstances",
                    "sns:ListTopics"
                ],
                "Resource": "*"
            }
        ]
    }

    try:
        policy = iam_client.create_policy(
            PolicyName='Budgeting',
            Description="Provides access to the budgeting configuration required by Crowd_Frame",
            PolicyDocument=json.dumps(budget_policy_document),
            Path=iam_path
        )
        console.print(f"[green]Policy creation completed[/green], HTTP STATUS CODE: {policy['ResponseMetadata']['HTTPStatusCode']}.")
        policy = policy['Policy']
    except iam_client.exceptions.EntityAlreadyExistsException:
        policies = iam_client.list_policies(
            PathPrefix=iam_path
        )['Policies']
        for result in policies:
            if result['PolicyName'] == 'Budgeting':
                policy = result
                console.print(f"[yellow]Policy already created")
                break
    serialize_json(folder_aws_generated_path, f"policy_{policy['PolicyName']}.json", policy)

    role_policy_document = {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Sid": "",
                "Effect": "Allow",
                "Principal": {
                    "Service": "budgets.amazonaws.com"
                },
                "Action": [
                    "sts:AssumeRole",
                ]
            }
        ]
    }

    try:
        role = iam_client.create_role(
            RoleName=role_name,
            Path=iam_path,
            AssumeRolePolicyDocument=json.dumps(role_policy_document),
            Description="Allows Budgets to create and manage AWS resources on your behalf "
        )
        console.print(f"[green]Role {role_name} created")
        serialize_json(folder_aws_generated_path, f"role_{role['Role']['RoleName']}.json", role)
    except iam_client.exceptions.EntityAlreadyExistsException:
        console.print(f"[yellow]Role {role_name} already created")
    iam_client.attach_role_policy(RoleName=role_name, PolicyArn=policy['Arn'])

    try:
        response = budget_client.create_budget(
            AccountId=aws_account_id,
            Budget={
                'BudgetName': budget_name,
                'BudgetLimit': {
                    'Amount': budget_limit,
                    'Unit': 'USD'
                },
                'CostTypes': {
                    'IncludeTax': True,
                    'IncludeSubscription': True,
                    'UseBlended': False,
                    'IncludeRefund': False,
                    'IncludeCredit': False,
                    'IncludeUpfront': True,
                    'IncludeRecurring': True,
                    'IncludeOtherSubscription': True,
                    'IncludeSupport': True,
                    'IncludeDiscount': True,
                    'UseAmortized': False
                },
                'TimeUnit': "MONTHLY",
                'TimePeriod': {
                    'Start': datetime.now(),
                    'End': datetime(2087, 6, 15)
                },
                'BudgetType': "COST",
                'LastUpdatedTime': datetime.now()
            }
        )
        console.print(f"[green]Budget {budget_name} created")
    except ClientError as e:
        if e.response['Error']['Code'] == 'DuplicateRecordException':
            console.print(f"[yellow]Budget {budget_name} already created")
            response = budget_client.describe_budget(
                AccountId=aws_account_id,
                BudgetName=budget_name
            )
    serialize_json(folder_aws_generated_path, f"budget_{budget_name}.json", response)

    try:
        response = budget_client.describe_budget_actions_for_budget(
            AccountId=aws_account_id,
            BudgetName=budget_name,
        )
        if response['Actions'] or response.get('NextToken'):
            console.print("[yellow]Existing budget actions are kept as configured. Review their targets for the new worker role.")
        elif resume and resume.shared:
            console.print("[yellow]No automatic IAM budget action was created for the shared worker role.")
        else:
            budget_users = [config_user_name, mturk_user_name]
            configure_worker_budget(
                iam_client, aws_account_id, role_name, worker_configuration['worker_role_arn'], budget_users, iam_path
            )
            response = budget_client.create_budget_action(
                AccountId=aws_account_id,
                BudgetName=budget_name,
                NotificationType='ACTUAL',
                ActionType='APPLY_IAM_POLICY',
                ActionThreshold={
                    'ActionThresholdValue': 95.0,
                    'ActionThresholdType': 'PERCENTAGE'
                },
                Definition={
                    'IamActionDefinition': {
                        'PolicyArn': 'arn:aws:iam::aws:policy/AWSDenyAll',
                        'Users': budget_users,
                        'Roles': [worker_configuration['worker_role_name']]
                    }
                },
                ExecutionRoleArn=f"arn:aws:iam::{aws_account_id}:role{iam_path}{role_name}",
                ApprovalModel='AUTOMATIC',
                Subscribers=[
                    {
                        'SubscriptionType': 'EMAIL',
                        'Address': mail_contact
                    },
                ]
            )
            serialize_json(folder_aws_generated_path, f"budget_{budget_name}_action_{response['ActionId']}.json", response)
    except ClientError as e:
        if e.response['Error']['Code'] == 'AccessDenied':
            console.print(f"[yellow] Access denied to budget information for current user")
        else:
            print("An unexpected error occurred: ", {e})

    console.rule(f"{step_index} - Cognito Administrators Configuration")
    step_index = step_index + 1

    status.start()
    status.update('Configuring administrator authentication')
    if generator_setup:
        admin_configuration = configure_generator(
            setup_session, aws_region, aws_account_id, aws_private_bucket, task_name, batch_name,
            generator_setup, api_gateway['ApiId'],
            (f'https://{cloudfront_endpoint}', f'https://{aws_deploy_bucket}.s3.{aws_region}.amazonaws.com',
             'http://localhost:4200', 'http://127.0.0.1:4200'),
            admin_user, admin_password, iam_path, resume
        )
        admin_configuration['generator_api_endpoint'] = f"{api_stage_endpoint}{admin_configuration['generator_path']}"
    else:
        admin_configuration = configure_administrators(
            setup_session.client('cognito-idp'), setup_session.client('cognito-identity'), iam_client,
            aws_region, aws_account_id, aws_private_bucket, task_name, batch_name,
            table_acl_name, table_data_name, table_logging_name, admin_user, admin_password, iam_path
        )
    serialize_json(folder_aws_generated_path, 'cognito_administrators.json', admin_configuration)
    console.print('[green]Cognito administrator login configured. Existing account passwords were not changed.')

    console.rule(f"{step_index} - Environment: [cyan underline]PRODUCTION[/cyan underline] Creation")
    step_index = step_index + 1

    status.start()
    status.update(f"Creating environment")

    environment_development = f"{folder_build_env_path}environment.ts"
    environment_production = f"{folder_build_env_path}environment.prod.ts"

    environment_dict = {
        "production": 'true',
        "configuration_local": 'false',
        "platform": platform if platform else 'none',
        "taskName": task_name,
        "batchName": batch_name,
        "taskTitle": task_title,
        "region": aws_region,
        "bucket": aws_private_bucket,
        "bucket_deploy": aws_deploy_bucket,
        "websiteEndpoint": website_endpoint,
        "cloudfrontEndpoint": cloudfront_endpoint,
        "languageCode": language_code,
        "aws_id_key": "",
        "aws_secret_key": "",
        "cognito_worker_identity_pool_id": worker_configuration['cognito_worker_identity_pool_id'],
        "worker_resume_endpoint": worker_resume_endpoint,
        "cognito_user_pool_id": admin_configuration['cognito_user_pool_id'],
        "cognito_client_id": admin_configuration['cognito_client_id'],
        "cognito_identity_pool_id": admin_configuration.get('cognito_identity_pool_id', ''),
        "generator_api_endpoint": admin_configuration.get('generator_api_endpoint', ''),
        "prolific_completion_code": prolific_completion_code if not resume and prolific_completion_code else 'false',
        "brave_api_key": brave_api_key,
        "google_api_key": google_api_key,
        "google_cx": google_cx,
        "pubmed_api_key": pubmed_api_key,
        "log_on_console": 'false',
        "log_server_config": f"{server_config}",
        "table_acl_name": f"{table_acl_name}",
        "table_data_name": f"{table_data_name}",
        "table_log_name": f"{table_logging_name}",
        "api_gateway_endpoint": f"{api_stage_endpoint}",
        "hit_solver_endpoint": f"{hit_solver_endpoint}",
        "log_endpoint": f"{endpoint}",
    }

    os.makedirs(folder_build_env_path, exist_ok=True)

    with open(environment_production, 'w') as file:
        print("export const environment = {", file=file)
        for (env_var, value) in environment_dict.items():
            if env_var == 'production' or env_var == 'configuration_local' or env_var == 'log_on_console':
                print(f"\t{env_var}: {value},", file=file)
            elif env_var == 'prolific_completion_code':
                if value != 'false':
                    print(f"\t{env_var}: \"{value}\",", file=file)
                else:
                    print(f"\t{env_var}: {value},", file=file)
            else:
                print(f"\t{env_var}: \"{value}\",", file=file)
        print("};", file=file)

    console.print("File [cyan underline]environment.prod.ts[/cyan underline] generated")
    console.print(f"Path: [italic]{environment_production}[/italic]")

    console.rule(f"{step_index} - Environment: [cyan underline]DEVELOPMENT[/cyan underline] Creation")
    step_index = step_index + 1

    status.start()
    status.update(f"Creating environment")

    environment_dict = {
        "production": 'false',
        "configuration_local": 'false',
        "platform": platform if platform else 'mturk',
        "taskName": task_name,
        "batchName": batch_name,
        "taskTitle": task_title,
        "region": aws_region,
        "bucket": aws_private_bucket,
        "bucket_deploy": aws_deploy_bucket,
        "websiteEndpoint": website_endpoint,
        "cloudfrontEndpoint": cloudfront_endpoint,
        "languageCode": language_code,
        "aws_id_key": "",
        "aws_secret_key": "",
        "cognito_worker_identity_pool_id": worker_configuration['cognito_worker_identity_pool_id'],
        "worker_resume_endpoint": worker_resume_endpoint,
        "cognito_user_pool_id": admin_configuration['cognito_user_pool_id'],
        "cognito_client_id": admin_configuration['cognito_client_id'],
        "cognito_identity_pool_id": admin_configuration.get('cognito_identity_pool_id', ''),
        "generator_api_endpoint": admin_configuration.get('generator_api_endpoint', ''),
        "prolific_completion_code": prolific_completion_code if not resume and prolific_completion_code else 'false',
        "brave_api_key": brave_api_key,
        "pubmed_api_key": pubmed_api_key,
        "google_api_key": google_api_key,
        "google_cx": google_cx,
        "log_on_console": 'true',
        "log_server_config": f"{server_config}",
        "table_acl_name": f"{table_acl_name}",
        "table_data_name": f"{table_data_name}",
        "table_log_name": f"{table_logging_name}",
        "api_gateway_endpoint": f"{api_stage_endpoint}",
        "hit_solver_endpoint": f"{hit_solver_endpoint}",
        "log_endpoint": f"{endpoint}",
    }

    with open(environment_development, 'w') as file:
        print("export const environment = {", file=file)
        for (env_var, value) in environment_dict.items():
            if env_var == 'production' or env_var == 'configuration_local' or env_var == 'log_on_console':
                print(f"\t{env_var}: {value},", file=file)
            elif env_var == 'prolific_completion_code':
                if value != 'false':
                    print(f"\t{env_var}: \"{value}\",", file=file)
                else:
                    print(f"\t{env_var}: {value},", file=file)
            else:
                print(f"\t{env_var}: \"{value}\",", file=file)
        print("};", file=file)

    console.print("File [cyan underline]environment.ts[/cyan underline] generated")
    console.print(f"Path: [italic]{environment_development}[/italic]")

    console.rule(f"{step_index} - Sample Task Configuration")
    step_index = step_index + 1

    status.start()
    status.update(f"Generating a sample configuration if needed")

    if not os.path.exists(folder_build_task_path):
        os.makedirs(folder_build_task_path, exist_ok=True)

    filename = filename_hits_config
    hits_config = None
    if os.path.exists(f"{folder_build_task_path}{filename}"):
        hits_config = read_json(f"{folder_build_task_path}{filename}")
        console.print(f"Config. file [italic white on green]{filename}[/italic white on green] detected, skipping generation")
    else:
        console.print(f"Config. file [italic white on yellow]{filename}[/italic white on yellow] not detected, generating a sample")
        with open(f"{folder_build_task_path}{filename}", 'w') as file:
            sample_units = [{
                "unit_id": "unit_0",
                "token_input": "ABCDEFGHILM",
                "token_output": "MNOPQRSTUVZ",
                "documents_number": 1,
                "documents_params": {
                    "identifier_1": {
                        "task_type": "Main",
                        "allow_back": True,
                        "check_gold": {
                            "message": None,
                            "jump": None
                        },
                        "reset_jump": False
                    }
                },
                "documents": [
                    {
                        "id": "identifier_1",
                        "text": "Lorem ipsum dolor sit amet"
                    }
                ]
            }]
            print(json.dumps(sample_units, indent=4), file=file)

    filename = filename_questionnaires_config
    questionnaire_config = None
    if os.path.exists(f"{folder_build_task_path}{filename}"):
        questionnaire_config = read_json(f"{folder_build_task_path}{filename}")
        console.print(f"Config. file [italic white on green]{filename}[/italic white on green] detected, skipping generation")
    else:
        console.print(f"Config. file [italic white on yellow]{filename}[/italic white on yellow] not detected, generating a sample")
        with open(f"{folder_build_task_path}{filename}", 'w') as file:
            sample_questionnaires = [
                {
                    "type": "standard",
                    "name": "questionnaire_1",
                    "description": "This is a standard questionnaire",
                    "caption": False,
                    "position": "start",
                    "allow_back": False,
                    "questions": [
                        {
                            "index": 0,
                            "name": "age",
                            "text": "What is your age range?",
                            "type": "mcq",
                            "required": True,
                            "free_text": False,
                            "show_detail": False,
                            "detail": None,
                            "answers": [
                                "0-18",
                                "19-25",
                                "26-35",
                                "36-50",
                                "50-80",
                                "80"
                            ]
                        }
                    ]
                },
                {
                    "type": "crt",
                    "name": "questionnaire_2",
                    "description": "This is a CRT questionnaire",
                    "caption": False,
                    "position": "start",
                    "allow_back": False,
                    "questions": [
                        {
                            "index": 0,
                            "name": "farmers",
                            "text": "If three farmers can plant three trees in three hours, how long would it take nine farmers to plant nine trees?"
                        }
                    ]
                },
            ]
            print(json.dumps(sample_questionnaires, indent=4), file=file)

    filename = filename_dimensions_config
    dimensions_config = None
    if os.path.exists(f"{folder_build_task_path}{filename}"):
        dimensions_config = read_json(f"{folder_build_task_path}{filename}")
        console.print(f"Config. file [italic white on green]{filename}[/italic white on green] detected, skipping generation")
    else:
        console.print(f"Config. file [italic white on yellow]{filename}[/italic white on yellow] not detected, generating a sample")
        with open(f"{folder_build_task_path}{filename}", 'w') as file:
            sample_dimensions = [{
                "name": "sample-dimension",
                "name_pretty": "Sample Dimension",
                "description": "Lorem ipsum dolor sit amet",
                "task_type": [
                    "Main"
                ],
                "example": False,
                "gold": False,
                "pairwise": False,
                "url": False,
                "justification": False,
                "scale": {
                    "type": "categorical",
                    "multiple_selection": False,
                    "instructions": {
                        "label": "Label",
                        "caption": "Caption",
                        "text": "Instruction text"
                    },
                    "mapping": [
                        {
                            "label": "False",
                            "description": "...",
                            "value": "0"
                        },
                        {
                            "label": "True",
                            "description": "...",
                            "value": "1"
                        }
                    ]
                },
                "style": {
                    "type": "list",
                    "position": "middle",
                    "orientation": "vertical",
                    "separator": False
                }
            }]
            print(json.dumps(sample_dimensions, indent=4), file=file)

    filename = filename_instructions_general_config
    instructions_general_config = None
    if os.path.exists(f"{folder_build_task_path}{filename}"):
        instructions_general_config = read_json(f"{folder_build_task_path}{filename}")
        console.print(f"Config. file [italic white on green]{filename}[/italic white on green] detected, skipping generation")
    else:
        console.print(
            f"Config. file [italic white on yellow]{filename}[/italic white on yellow] not detected, generating a sample")
        with open(f"{folder_build_task_path}{filename}", 'w') as file:
            sample_instructions = [
                {
                    "caption": "Task Instructions",
                    "text": "<p>Lorem ipsum <strong>dolor</strong> sit amet.</p>"
                }
            ]
            print(json.dumps(sample_instructions, indent=4), file=file)

    filename = filename_instructions_evaluation_config
    instructions_evaluation_config = None
    if os.path.exists(f"{folder_build_task_path}{filename}"):
        instructions_evaluation_config = read_json(f"{folder_build_task_path}{filename}")
        console.print(f"Config. file [italic white on green]{filename}[/italic white on green] detected, skipping generation")
    else:
        console.print(f"Config. file [italic white on yellow]{filename}[/italic white on yellow] not detected, generating a sample")
        with open(f"{folder_build_task_path}{filename}", 'w') as file:
            sample_instructions = {
                "instructions": [
                    {
                        "caption": "Evaluation Instructions",
                        "text": "<p>Lorem ipsum <strong>dolor</strong> sit amet.</p>",
                        "task_type": [
                            "Main"
                        ]
                    }
                ],
                "element": {
                    "label": "Label",
                    "caption": "Caption",
                    "text": "Instruction text"
                }
            }
            print(json.dumps(sample_instructions, indent=4), file=file)

    filename = filename_search_engine_config
    if os.path.exists(f"{folder_build_task_path}{filename}"):
        search_engine_config = read_json(f"{folder_build_task_path}{filename}")
        console.print(f"Config. file [italic white on green]{filename}[/italic white on green] detected, skipping generation")
    else:
        console.print(f"Config. file [italic white on yellow]{filename}[/italic white on yellow] not detected, generating a sample")
        with open(f"{folder_build_task_path}{filename}", 'w') as file:
            search_engine_config = {
                "source": "FakerWebSearch",
                "domains_filter": []
            }

            print(json.dumps(search_engine_config, indent=4), file=file)

    filename = filename_task_settings_config
    task_settings_config = None
    if os.path.exists(f"{folder_build_task_path}{filename}"):
        task_settings_config = read_json(f"{folder_build_task_path}{filename}")
        console.print(f"Config. file [italic white on green]{filename}[/italic white on green] detected, skipping generation")
    else:
        console.print(f"Config. file [italic white on yellow]{filename}[/italic white on yellow] not detected, generating a sample")
        try:
            logging_endpoint = f'{api_stage_endpoint}/log'
        except NameError:
            logging_endpoint = endpoint
        with open(f"{folder_build_task_path}{filename}", 'w') as file:
            sample_settings = {
                "modality": f"pointwise",
                "allowed_tries": 10,
                "time_assessment": 2,
                "time_check_amount": 3,
                "attributes": [
                    {
                        "name": "id",
                        "name_pretty": False,
                        "show": False,
                        "annotate": False,
                        "required": False
                    },
                    {
                        "name": "text",
                        "name_pretty": False,
                        "show": True,
                        "required": False,
                        "annotate": False
                    }
                ],
                "element_labels": {
                    "main": "Element",
                    "main_short": "E"
                },
                "annotator": False,
                "countdown_time": False,
                "countdown_behavior": False,
                "additional_times": False,
                "countdown_modality": False,
                "countdown_attribute": False,
                "countdown_attribute_values": [],
                "countdown_position_values": [],
                "logger": False,
                "logger_option": {
                    "button": {
                        "general": False,
                        "click": False
                    },
                    "mouse": {
                        "general": False,
                        "mouseMovements": False,
                        "leftClicks": False,
                        "rightClicks": False
                    },
                    "keyboard": {
                        "general": False,
                        "shortcuts": False,
                        "keys": False
                    },
                    "textInput": {
                        "general": False,
                        "paste": False,
                        "delete": False
                    },
                    "clipboard": {
                        "general": False,
                        "copy": False,
                        "cut": False
                    },
                    "radio": {
                        "general": False,
                        "change": False
                    },
                    "search-engine-body": {
                        "general": False,
                        "query": False,
                        "result": False
                    },
                    "various": {
                        "general": False,
                        "selection": False,
                        "unload": False,
                        "focus&blur": False,
                        "scroll": False,
                        "resize": False
                    }
                },
                "server_endpoint": logging_endpoint,
                "messages": ["You have already started this task without finishing it"]
            }
            print(json.dumps(sample_settings, indent=4), file=file)

    filename = filename_workers_settings_config
    worker_settings_config = None
    if os.path.exists(f"{folder_build_task_path}{filename}"):
        worker_settings_config = read_json(f"{folder_build_task_path}{filename}")
        console.print(f"Config. file [italic white on green]{filename}[/italic white on green] detected, skipping generation")
    else:
        console.print(f"Config. file [italic white on yellow]{filename}[/italic white on yellow] not detected, generating a sample")
        with open(f"{folder_build_task_path}{filename}", 'w') as file:
            sample_worker_checks = {
                "block": False,
                "blacklist": [],
                "whitelist": [],
                "blacklist_batches": [],
                "whitelist_batches": [],
            }
            print(json.dumps(sample_worker_checks, indent=4), file=file)

    console.print(f"Path: [italic white on black]{folder_build_task_path}[/italic white on black]")

    console.rule(f"{step_index} - Interface [cyan underline]document.ts")
    step_index = step_index + 1

    hits_file = f"{folder_build_task_path}{filename_hits_config}"
    document_interface = f"{folder_build_skeleton_path}document.ts"
    if not os.path.exists(folder_build_skeleton_path):
        os.makedirs(folder_build_skeleton_path, exist_ok=True)

    console.print(f"Reading hits file")
    console.print(f"Path: [italic]{hits_file}[/italic]")
    hits = read_json(hits_file)

    # This class provides a representation of a single document stored in single hit stored in the Amazon S3 bucket.
    # The attribute <document_index> is additional and should not be touched and passed in the constructor.
    # Each field of such Document must be mapped to an attribute of this class and set up in the constructor as it is shown.

    with open(document_interface, 'w') as file:
        print("export class Document {", file=file)
        print("", file=file)
        wrapper = textwrap.TextWrapper(initial_indent='\t\t', subsequent_indent='\t\t', width=500, break_long_words=False)
        print(wrapper.fill("index: number;"), file=file)
        print(wrapper.fill("params: { };"), file=file)
        contents = []
        for unit in hits:
            if len(unit['documents']) > 0:
                for idx_s_e, sample_element in enumerate(unit['documents']):
                    if not 'id' in sample_element.keys():
                        raise Exception(f"In your {filename_hits_config} file, the document number {idx_s_e + 1} in HIT {unit['unit_id']} does not contain the required attribute \"id\"!")
                    for attribute, value in sample_element.items():
                        if attribute not in contents:
                            contents += [attribute]
                            try:
                                element = value if (value == 'false' or value == 'true') else json.loads(value)
                                if isinstance(element, bool):
                                    print(wrapper.fill(f"{attribute}: boolean;"), file=file)
                                if isinstance(element, dict):
                                    print(wrapper.fill(f"{attribute}: Array<JSON>;"), file=file)
                                elif isinstance(element, int) or isinstance(element, float):
                                    if attribute == "id":
                                        print(wrapper.fill(f"{attribute}: string;"), file=file)
                                    else:
                                        print(wrapper.fill(f"{attribute}: number;"), file=file)
                                elif isinstance(element, list):
                                    print(wrapper.fill(f"{attribute}: Array<String>;"), file=file)
                                else:
                                    print(wrapper.fill(f"{attribute}: string;"), file=file)
                                console.print(
                                    f"Attribute with name: [cyan underline]{attribute}[/cyan underline] and type: {type(element)} found")
                            except (TypeError, ValueError) as e:
                                if isinstance(value, list):
                                    if len(value) == 0:
                                        print(wrapper.fill(f"{attribute}: Array<String>;"), file=file)
                                    else:
                                        first = value[0]
                                        if isinstance(first, dict):
                                            print(wrapper.fill(f"{attribute}: Array<JSON>;"), file=file)
                                        elif isinstance(first, str):
                                            print(wrapper.fill(f"{attribute}: Array<String>;"), file=file)
                                        elif isinstance(first, (int, float)):
                                            print(wrapper.fill(f"{attribute}: Array<Number>;"), file=file)
                                        elif isinstance(first, list):
                                            # Optionally, handle nested lists here if needed
                                            print(wrapper.fill(f"{attribute}: Array<Array<String>>;"), file=file)
                                        else:
                                            print(wrapper.fill(f"{attribute}: Array<String>;"), file=file)
                                elif isinstance(value, bool):
                                    print(wrapper.fill(f"{attribute}: boolean;"), file=file)
                                elif isinstance(value, int) or isinstance(value, float):
                                    print(wrapper.fill(f"{attribute}: number;"), file=file)
                                else:
                                    print(wrapper.fill(f"{attribute}: string;"), file=file)
                                console.print(f"Attribute with name: [cyan underline]{attribute}[/cyan underline] and type: {type(value)} found")
        print("", file=file)
        print(wrapper.fill(f"constructor ("), file=file)
        wrapper = textwrap.TextWrapper(initial_indent='\t\t\t', subsequent_indent='\t\t\t', width=500, break_long_words=False)
        print(wrapper.fill("index: number,"), file=file)
        if not len(unit.get('documents', [])) > 0:
            print(wrapper.fill("// @ts-expect-error TS6133: 'data' is declared but its value is never read"), file=file)
        print(wrapper.fill("data: JSON,"), file=file)
        print(wrapper.fill("params: JSON"), file=file)
        wrapper = textwrap.TextWrapper(initial_indent='\t\t', subsequent_indent='\t\t', width=500, break_long_words=False)
        print(wrapper.fill(") {"), file=file)
        print("", file=file)
        wrapper = textwrap.TextWrapper(initial_indent='\t\t\t', width=500, break_long_words=False)
        print(wrapper.fill("this.index = index"), file=file)
        print(wrapper.fill("this.params = { }"), file=file)
        print(wrapper.fill("this.params[\"task_type\"] = params[\"task_type\"] || \"Main\" "), file=file)
        print(wrapper.fill("this.params[\"allow_back\"] = params[\"allow_back\"]"), file=file)
        print(wrapper.fill("this.params[\"check_gold\"] = params[\"check_gold\"]"), file=file)
        print(wrapper.fill("this.params[\"reset_jump\"] = params[\"reset_jump\"]"), file=file)
        contents = []
        for unit in hits:
            if len(unit['documents']) > 0:
                for idx_s_e, sample_element in enumerate(unit['documents']):
                    if not 'id' in sample_element.keys():
                        raise Exception(f"In your {filename_hits_config} file, the document number {idx_s_e + 1} in HIT {unit['unit_id']} does not contain the required attribute \"id\"!")
                    for attribute, value in sample_element.items():
                        if attribute not in contents:
                            contents += [attribute]
                            try:
                                element = value if (value == 'false' or value == 'true') else json.loads(value)
                                if isinstance(element, dict):
                                    print(wrapper.fill(f"this.{attribute} = new Array<JSON>()"), file=file)
                                    print(wrapper.fill(f"for (let index = 0; index < data[\"{attribute}\"].length; index++) this.{attribute}.push(data[\"{attribute}\"][index])"), file=file)
                                elif isinstance(element, list):
                                    print(wrapper.fill(f"this.{attribute} = new Array<String>()"), file=file)
                                    print(wrapper.fill(f"for (let index = 0; index < data[\"{attribute}\"].length; index++) this.{attribute}.push(data[\"{attribute}\"])"), file=file)
                                else:
                                    wrapper = textwrap.TextWrapper(initial_indent='\t\t\t', width=500, break_long_words=False)
                                    print(wrapper.fill(f"this.{attribute} = data[\"{attribute}\"]"), file=file)
                            except (TypeError, ValueError) as e:
                                if isinstance(value, list):
                                    if len(value) == 0:
                                        print(wrapper.fill(f"this.{attribute} = new Array<String>()"), file=file)
                                    else:
                                        first = value[0]
                                        if isinstance(first, dict):
                                            print(wrapper.fill(f"this.{attribute} = new Array<JSON>()"), file=file)
                                            print(wrapper.fill(f"for (let index = 0; index < data[\"{attribute}\"].length; index++) this.{attribute}.push(data[\"{attribute}\"][index])"),
                                                  file=file)
                                        elif isinstance(first, str):
                                            print(wrapper.fill(f"this.{attribute} = new Array<String>()"), file=file)
                                            print(wrapper.fill(f"for (let index = 0; index < data[\"{attribute}\"].length; index++) this.{attribute}.push(data[\"{attribute}\"][index])"),
                                                  file=file)
                                        elif isinstance(first, (int, float)):
                                            print(wrapper.fill(f"this.{attribute} = new Array<Number>()"), file=file)
                                            print(wrapper.fill(f"for (let index = 0; index < data[\"{attribute}\"].length; index++) this.{attribute}.push(data[\"{attribute}\"][index])"),
                                                  file=file)
                                        elif isinstance(first, list):
                                            print(wrapper.fill(f"this.{attribute} = new Array<Array<String>>()"), file=file)
                                            print(wrapper.fill(f"for (let index = 0; index < data[\"{attribute}\"].length; index++) this.{attribute}.push(data[\"{attribute}\"][index])"),
                                                  file=file)
                                        else:
                                            print(wrapper.fill(f"this.{attribute} = new Array<String>()"), file=file)
                                            print(wrapper.fill(f"for (let index = 0; index < data[\"{attribute}\"].length; index++) this.{attribute}.push(data[\"{attribute}\"][index])"),
                                                  file=file)
                                else:
                                    wrapper = textwrap.TextWrapper(initial_indent='\t\t\t', width=500, break_long_words=False)
                                    print(wrapper.fill(f"this.{attribute} = data[\"{attribute}\"]"), file=file)
        wrapper = textwrap.TextWrapper(initial_indent='\t\t', subsequent_indent='\t\t', width=500, break_long_words=False)
        print("", file=file)
        print(wrapper.fill("}"), file=file)
        print("", file=file)
        print("}", file=file)

    console.print("Interface built")
    console.print(f"Path: [italic]{document_interface}[/italic]")

    console.rule(f"{step_index} - Class [cyan underline]goldChecker.ts")
    step_index = step_index + 1

    # This class provides a stub to implement the gold elements check.
    # We keep strict TypeScript checks enabled; the generated stub must compile cleanly.
    # To avoid TS6133 (unused locals/params) without @ts-ignore, we generate a small
    # helper (markAsUsed) and call it with placeholder variables.
    #
    # IMPORTANT: keep the legacy API stable so existing README/examples do not break:
    # - performGoldCheck(goldConfiguration : Array<Object>, taskType = null)
    # - variable names: document, answers, notes

    filename = "goldChecker.ts"
    if os.path.exists(f"{folder_build_skeleton_path}{filename}"):
        console.print(f"Gold checker [italic white on green]{filename}[/italic white on green] detected, skipping generation")
    else:
        console.print(f"Gold checker [italic white on yellow]{filename}[/italic white on yellow] not detected, generating a sample")
        with open(f"{folder_build_skeleton_path}{filename}", "w") as file:

            def ts_line(indent_level: int, line: str) -> None:
                indent = "\t" * indent_level
                print(f"{indent}{line}", file=file)


            def ts_block_comment(indent_level: int, lines) -> None:
                ts_line(indent_level, "/*")
                for comment_line in lines:
                    ts_line(indent_level, f" * {comment_line}")
                ts_line(indent_level, " */")


            ts_line(0, "export class GoldChecker {")
            ts_line(0, "")

            ts_block_comment(1, [
                "Helper for template stubs:",
                "- keeps strict TypeScript checks enabled (noUnusedLocals/noUnusedParameters)",
                "- avoids TS6133 while leaving placeholders for the developer to implement the check",
                "- kept as a small no-op so existing examples/snippets remain valid",
            ])
            ts_line(1, "private static markAsUsed(...values: unknown[]): void {")
            ts_line(2, "void values;")
            ts_line(1, "}")
            ts_line(0, "")

            # Legacy signature preserved on purpose
            ts_line(1, "static performGoldCheck(goldConfiguration : Array<Object>, taskType = null) {")
            ts_line(0, "")
            ts_line(2, "let goldChecks = new Array<boolean>()")
            ts_line(0, "")

            ts_line(2, "/* If there are no gold elements there is nothing to be checked */")
            ts_line(2, "if(goldConfiguration.length<=0) {")
            ts_line(3, "goldChecks.push(true)")
            ts_line(3, "return goldChecks")
            ts_line(2, "}")
            ts_line(0, "")

            ts_line(2, "for (let goldElement of goldConfiguration) {")
            ts_line(0, "")

            ts_line(3, "/* Element attributes */")
            ts_line(3, 'let document = goldElement["document"]')
            ts_line(3, "/* Worker's answers for each gold dimensions */")
            ts_line(3, 'let answers = goldElement["answers"]')
            ts_line(3, "/* Worker's notes*/")
            ts_line(3, 'let notes = goldElement["notes"]')
            ts_line(0, "")

            ts_block_comment(3, [
                "Placeholders intentionally extracted for the developer-provided control logic.",
                "Until the check is implemented, they are marked as used to avoid TS6133.",
                "You may remove this call once all variables/params are used by your implementation.",
            ])
            ts_line(3, "GoldChecker.markAsUsed(taskType, document, answers, notes);")
            ts_line(0, "")

            ts_line(3, "let goldCheck = true")
            ts_line(0, "")

            ts_block_comment(3, [
                "Developer guidelines",
                "- Implement the validation logic inside the CONTROL section below",
                "- One boolean is produced per gold element (goldChecks[i])",
                "- goldCheck must remain true to pass; set it to false when a condition fails",
                "- Use document to access the gold item content/metadata for the current element",
                "- Use answers and notes to validate the worker output for the current element",
                "- Handle missing/undefined fields defensively (treat invalid/missing as failure unless intended)",
                "- Keep the check deterministic and side-effect free (do not mutate inputs, no network calls)",
                "- If you have multiple conditions, combine them explicitly (e.g., goldCheck = goldCheck && condition)",
                "- Use taskType only for task-specific branching (optional)",
            ])
            ts_line(0, "")

            ts_line(3, "/* CONTROL IMPLEMENTATION STARTS HERE */")
            ts_line(3, "/* Write your code; the check for the current element holds if goldCheck remains set to true */")
            ts_line(0, "")
            ts_line(3, "/* CONTROL IMPLEMENTATION ENDS HERE */")
            ts_line(3, "/* Push goldCheck inside goldChecks array for the current gold element */")
            ts_line(3, "goldChecks.push(goldCheck)")
            ts_line(0, "")

            ts_line(2, "}")
            ts_line(0, "")
            ts_line(2, "return goldChecks")
            ts_line(0, "")
            ts_line(1, "}")
            ts_line(0, "")
            ts_line(0, "}")
            ts_line(0, "")

        console.print("Class built")
        console.print(f"Path: [italic]{filename}[/italic]")

    if platform == 'mturk':

        console.rule(f"{step_index} - Amazon Mechanical Turk Landing Page")
        step_index = step_index + 1

        status.start()
        status.update(f"Instantiating Mako model")

        model = Template(filename=f"{folder_build_mturk_path}model.html")
        if 'results_retrieved' in search_engine_config:
            if len(search_engine_config['results_retrieved']) > 0:
                mturk_page = model.render(aws_region=aws_region, aws_deploy_bucket=aws_deploy_bucket, task_name=task_name, batch_name=batch_name, cloudfront_endpoint=cloudfront_endpoint)
            else:
                mturk_page = model.render(aws_region=aws_region, aws_deploy_bucket=aws_deploy_bucket, task_name=task_name, batch_name=batch_name, cloudfront_endpoint=None)
        else:
            mturk_page = model.render(aws_region=aws_region, aws_deploy_bucket=aws_deploy_bucket, task_name=task_name, batch_name=batch_name, cloudfront_endpoint=None)
        mturk_page_file = f"{folder_build_mturk_path}index.html"
        with open(mturk_page_file, 'w') as file:
            print(mturk_page, file=file)

        console.print(f"Model istantiated")
        console.print(f"Path: {mturk_page_file}")

        status.update(f"Generating tokens")

        hits_file = f"{folder_build_task_path}{filename_hits_config}"
        mturk_tokens_file = f"{folder_build_mturk_path}tokens.csv"
        console.print(f"Loading [cyan underline]{filename_hits_config}[/cyan underline] file")
        console.print(f"Path: [ital]{hits_file}")
        hits = read_json(hits_file)
        token_df = pd.DataFrame(columns=["tokens"])

        for hit in hits:
            tokens = ""
            for hit in hits:
                tokens = f"{tokens};{hit['token_output']}"
            tokens = tokens[1:]
            token_df = pd.concat([token_df, pd.DataFrame({"tokens": [tokens]})], ignore_index=True)
        token_df.to_csv(mturk_tokens_file, index=False)
        console.print(f"Tokens for {len(hits)} hits generated")
        console.print(f"Path: [italic]{mturk_tokens_file}")

    if platform == "prolific":
        status.update("Prolific Workspace / Project Sanity Check")

        headers = {"Authorization": f"Token {prolific_api_token}"}

        # Build study description from general instructions (HTML preserved)
        study_description = "<Edit the study description here>"

        if instructions_general_config:
            description_parts = []
            for block in instructions_general_config:
                caption = (block.get("caption") or "").strip()
                text_html = (block.get("text") or "").strip()

                # Keep HTML; add a heading for the caption if present
                if caption:
                    description_parts.append(f"<h3>{caption}</h3>")
                if text_html:
                    description_parts.append(text_html)

            if description_parts:
                study_description = "\n\n".join(description_parts)

        # 1) Decide which project to use
        project_id = prolific_project_id  # <- defined above from .env

        if project_id:
            console.print(
                "[bold]Prolific project[/bold]: using id from "
                "env var [cyan]prolific_project_id[/cyan] "
                f"→ [blue]{project_id}[/blue]"
            )
        else:
            # Fallback: ask Prolific which project is "current" for this user
            try:
                user_resp = requests.get(
                    "https://api.prolific.com/api/v1/users/me/",
                    headers=headers,
                )
                if user_resp.ok:
                    user_data = user_resp.json()
                    current_project_id = user_data.get("current_project_id")
                    if current_project_id:
                        project_id = current_project_id
                        console.print(
                            "[bold]Prolific project[/bold]: using "
                            f"[green]current_project_id[/green] from /users/me "
                            f"→ [blue]{project_id}[/blue]"
                        )
                    else:
                        console.print(
                            "[red]/users/me does not expose current_project_id. "
                            "Set prolific_project_id in your .env.[/red]"
                        )
                        raise SystemExit(1)
                else:
                    console.print(
                        f"[red]Failed to call /users/me: {user_resp.status_code}[/red]"
                    )
                    console.print(user_resp.text)
                    raise SystemExit(1)
            except Exception as e:
                console.print(
                    f"[red]Error while probing Prolific current project:[/red] {e}"
                )
                console.print(
                    "[red]Set prolific_project_id in your .env to fix this.[/red]"
                )
                raise SystemExit(1)

        # Optional: log project info
        try:
            project_resp = requests.get(
                f"https://api.prolific.com/api/v1/projects/{project_id}/",
                headers=headers,
            )
            if project_resp.ok:
                project = project_resp.json()
                project_name = project.get("title") or project.get("name", "<unknown>")
                console.print(
                    "[bold]Confirmed Prolific project[/bold]: "
                    f"[green]{project_name}[/green] "
                    f"(id: [blue]{project_id}[/blue])"
                )
            else:
                console.print(
                    f"[yellow]Warning: could not retrieve project {project_id}: "
                    f"{project_resp.status_code}[/yellow]"
                )
        except Exception as e:
            console.print(
                f"[yellow]Warning: error fetching project {project_id}: {e}[/yellow]"
            )

        # 2) Prolific study find-or-create
        console.rule(f"{step_index} - Prolific Study Creation")
        step_index = step_index + 1

        status.start()
        status.update("Checking Prolific study existence")

        study_url = "https://api.prolific.com/api/v1/studies/"
        study_matches = []
        seen_study_pages = set()
        while study_url:
            parsed = urlparse(study_url)
            if (parsed.scheme, parsed.netloc, parsed.path) != ('https', 'api.prolific.com', '/api/v1/studies/'):
                raise RuntimeError("Unexpected Prolific study list URL.")
            if study_url in seen_study_pages:
                raise RuntimeError("Prolific repeated a page of the study list.")
            seen_study_pages.add(study_url)
            response = requests.get(study_url, headers=headers, timeout=30)
            response.raise_for_status()
            page = response.json()
            study_matches.extend(study for study in page.get("results", [])
                                 if study.get("internal_name") == f"{task_name}_{batch_name}")
            study_url = page.get("next")

        if len(study_matches) > 1:
            raise RuntimeError("Multiple Prolific studies match the task and batch.")
        study_current = next(iter(study_matches), None)
        completion_code_source = "reused from the existing study"
        if study_current is None:
            status.update("Creating Prolific study")

            base_external_url = (
                f"https://{aws_deploy_bucket}.s3.{aws_region}.amazonaws.com/"
                f"{task_name}/{batch_name}/index.html"
            )

            external_study_url = (
                base_external_url
                + "?workerID={{%PROLIFIC_PID%}}"
                + "&studyID={{%STUDY_ID%}}"
                + "&sessionID={{%SESSION_ID%}}"
                + "&platform=prolific"
            )

            completion_code = prolific_completion_code or token_hex(8).upper()
            completion_code_source = "reused from configuration" if prolific_completion_code else "generated"

            study_data = {
                "name": task_title if task_title else task_name,
                "internal_name": f"{task_name}_{batch_name}",
                "description": study_description,
                "external_study_url": external_study_url,
                "prolific_id_option": "url_parameters",
                "completion_option": "url",
                "completion_codes": [
                    {
                        "code": completion_code,
                        "code_type": "COMPLETED",
                        "actions": [
                            {"action": "AUTOMATICALLY_APPROVE"},
                        ],
                    }
                ],
                "total_available_places": len(hits),
                "estimated_completion_time": 30,
                "reward": 5,
                "device_compatibility": ["desktop"],
                "peripheral_requirements": [],
                "filters": [],
            }

            response = requests.post(
                f"https://api.prolific.com/api/v1/projects/{project_id}/studies/",
                json=study_data,
                headers={
                    "Authorization": f"Token {prolific_api_token}",
                    "Content-Type": "application/json",
                },
            )

            if response.status_code == 201:
                study_current = response.json()
                console.print("[green]Study created successfully[/green]")

            else:
                console.print(
                    f"[red]Failed to create study: {response.status_code}[/red]"
                )

                try:
                    error_json = response.json()
                    error_root = error_json.get("error") or error_json
                    error_title = error_root.get("title", "<no title>")
                    error_detail = error_root.get("detail")

                    console.print("[red]  Error:[/red]", escape(str(error_title).replace(completion_code, "[redacted]")))

                    if error_detail:
                        console.print("[yellow]  Detail:[/yellow]", escape(str(error_detail).replace(completion_code, "[redacted]")))
                    else:
                        console.print(escape(str(error_json).replace(completion_code, "[redacted]")))

                except ValueError:
                    console.print(escape(response.text.replace(completion_code, "[redacted]")))
                response.raise_for_status()
                raise RuntimeError("Prolific did not return a newly created study.")

        study_id = study_current["id"]
        study_name = study_current.get("name") or study_current.get("internal_name", "<unknown>")
        study_status = study_current.get("status", "<unknown>")
        study_link = f"https://app.prolific.com/researcher/studies/{study_id}"
        console.print(
            f"Prolific study: {escape(str(study_name))} | ID: {study_id} | Status: {study_status}"
            f" | Completion code: {completion_code_source}"
        )
        console.print(f"Open in Prolific: {study_link}")

        if resume:
            study_response = requests.get(
                f"https://api.prolific.com/api/v1/studies/{study_current['id']}/", headers=headers, timeout=30
            )
            study_response.raise_for_status()
            codes = [item["code"] for item in study_response.json().get("completion_codes", [])
                     if item.get("code_type") == "COMPLETED" and item.get("code")]
            if prolific_completion_code:
                codes = [code for code in codes if code == prolific_completion_code]
            if len(codes) != 1:
                raise RuntimeError("Set prolific_completion_code to one completed code from this Prolific study.")
            configure_prolific_completion(setup_dynamodb, resume, codes[0])

    console.rule(
        f"{step_index} - Task [cyan underline]{task_name}[/cyan underline]/[yellow underline]{batch_name}[/yellow underline] build"
    )
    step_index = step_index + 1

    console.print(f"Deployment language code: [cyan underline]{language_code}[/cyan underline]")

    # dist folder must be computed from the Angular workspace root (CORE_DIR), not from cwd
    folder_build_result_path = CORE_DIR / "dist" / "Crowd_Frame" / language_code
    console.print(f"Build output folder: [cyan underline]{folder_build_result_path}[/cyan underline]")


    # ------------------------------------------------------------------
    # Subprocess helpers (stream stderr too, fail fast, and enforce cwd)
    # ------------------------------------------------------------------

    def _build_node_env(project_root: Path) -> dict:
        env = os.environ.copy()

        raw_parts = (env.get("PATH") or "").split(os.pathsep)
        path_parts = [p for p in raw_parts if p and os.path.isdir(p)]

        extra_dirs: list[str] = []

        # Common macOS/Homebrew paths
        for d in ("/usr/local/bin", "/opt/homebrew/bin", "/opt/homebrew/sbin"):
            if os.path.isdir(d):
                extra_dirs.append(d)

        # NVM (macOS/Linux)
        nvm_root = Path.home() / ".nvm" / "versions" / "node"
        if nvm_root.exists():
            for p in sorted(nvm_root.glob("*/bin")):
                if p.is_dir():
                    extra_dirs.append(str(p))

        # Windows (if any)
        program_files = os.environ.get("ProgramFiles")
        if program_files:
            nodejs_dir = os.path.join(program_files, "nodejs")
            if os.path.isdir(nodejs_dir):
                extra_dirs.append(nodejs_dir)

        # Local node bin
        local_bin = project_root / "node_modules" / ".bin"
        if local_bin.is_dir():
            extra_dirs.append(str(local_bin))

        merged: list[str] = []
        for d in path_parts + extra_dirs:
            if d not in merged:
                merged.append(d)

        env["PATH"] = os.pathsep.join(merged)
        return env


    def _resolve_exe(name: str, env: dict) -> str:
        exe = shutil.which(name, path=env.get("PATH", ""))
        if not exe:
            raise RuntimeError(f"{name} not found in PATH. PATH={env.get('PATH', '')}")
        return exe


    def _run_streamed(args: list[str], title: str, cwd: Path, env: dict) -> None:
        status.update(title)
        console.print(f"Command: [green on black]{' '.join(args)}[/green on black]")

        process = subprocess.Popen(
            args,
            cwd=str(cwd),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding='utf-8',
            errors='replace',
            bufsize=1,
        )

        assert process.stdout is not None
        for line in process.stdout:
            line_clean = line.strip()
            if "Initial Total" in line_clean:
                line_clean = line_clean[2:]
            if line_clean:
                console.print(line_clean)

        return_code = process.wait()
        if return_code != 0:
            raise RuntimeError(f"Command failed (exit {return_code}): {' '.join(args)}")


    node_env = _build_node_env(CORE_DIR)
    yarn_exe = _resolve_exe("yarn", node_env)

    # ------------------------------------------------------------------
    # Angular build (run from CORE_DIR)
    # ------------------------------------------------------------------

    configuration = "production" if language_code == "en-US" else f"production-{language_code}"
    _run_streamed(
        [
            yarn_exe,
            "run",
            "build",
            "--configuration",
            configuration,
            "--output-hashing=none",
            "--named-chunks=false",
            "--base-href",
            f"/{task_name}/{batch_name}/",
        ],
        "Executing build command, please wait",
        cwd=CORE_DIR,
        env=node_env,
    )

    build_styles_file = folder_build_result_path / "styles.css"
    if not build_styles_file.exists():
        raise RuntimeError(f"styles.css not found after Angular build in {folder_build_result_path}")
    shutil.copy2(build_styles_file, Path(folder_build_deploy_path) / "styles.css")

    if not (folder_build_result_path / "assets" / "ae-icons" / "icons.svg").is_file():
        raise RuntimeError(f"Editor icons not found after Angular build in {folder_build_result_path}")
    static_asset_paths = []
    static_folder_names = ("assets", "media")
    for folder_name in static_folder_names:
        build_folder = folder_build_result_path / folder_name
        if build_folder.is_dir():
            for asset_file in build_folder.rglob("*"):
                if asset_file.is_file():
                    relative_path = asset_file.relative_to(folder_build_result_path)
                    deploy_file = Path(folder_build_deploy_path) / relative_path
                    deploy_file.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(asset_file, deploy_file)
                    static_asset_paths.append(relative_path)

    # ------------------------------------------------------------------
    # Merge JS assets with esbuild
    # ------------------------------------------------------------------

    status.update("Merging Javascript assets (via esbuild single bundle)")

    script_merged_file_path = Path(folder_build_deploy_path) / "scripts.js"
    entry_script_source_path = folder_build_result_path / "entry-for-esbuild.js"
    temp_bundle_file_path = Path(str(script_merged_file_path) + ".tmp")

    for p in [entry_script_source_path, temp_bundle_file_path]:
        if p.exists():
            p.unlink()

    # main*.js (fallback to accommodate possible layout changes)
    main_candidates = list(folder_build_result_path.rglob("main*.js"))
    if not main_candidates:
        console.print("[bold red]main*.js not found, cannot continue![/bold red]")
        raise RuntimeError(f"main*.js not found after Angular build in {folder_build_result_path}")
    main_script_source_path = main_candidates[0]

    # polyfills*.js (optional)
    polyfills_candidates = list(folder_build_result_path.rglob("polyfills*.js"))
    polyfills_source_path = polyfills_candidates[0] if polyfills_candidates else None

    with open(entry_script_source_path, "w") as entry_file:
        if polyfills_source_path is not None:
            poly_rel = polyfills_source_path.relative_to(folder_build_result_path).as_posix()
            console.print(f"Entry will include: [italic purple on black]{polyfills_source_path}[/italic purple on black]")
            entry_file.write(f"import './{poly_rel}';\n")
        else:
            console.print("[yellow]Warning: polyfills not detected, proceeding without it[/yellow]")

        main_rel = main_script_source_path.relative_to(folder_build_result_path).as_posix()
        console.print(f"Entry will include: [italic purple on black]{main_script_source_path}[/italic purple on black]")
        entry_file.write(f"import './{main_rel}';\n")

    _run_streamed(
        [
            yarn_exe,
            "esbuild",
            str(entry_script_source_path),
            "--bundle",
            f"--outfile={temp_bundle_file_path}",
            "--format=esm",
        ],
        "Running esbuild to create single JS bundle (temp file)",
        cwd=CORE_DIR,
        env=node_env,
    )

    try:
        if script_merged_file_path.exists() and filecmp.cmp(
            str(temp_bundle_file_path), str(script_merged_file_path), shallow=False
        ):
            console.print("[green]No changes in JS bundle, skipping overwrite[/green]")
            temp_bundle_file_path.unlink(missing_ok=True)
        else:
            shutil.move(str(temp_bundle_file_path), str(script_merged_file_path))
            console.print(f"[cyan]Bundle updated: {script_merged_file_path}[/cyan]")
    finally:
        if entry_script_source_path.exists():
            entry_script_source_path.unlink()
        if temp_bundle_file_path.exists():
            temp_bundle_file_path.unlink()

    console.print("Deleting build folder")
    build_folder_to_delete = CORE_DIR / "dist" / "Crowd_Frame"
    if build_folder_to_delete.exists():
        console.print(f"Path: [italic underline]{build_folder_to_delete}[/italic underline]")
        shutil.rmtree(build_folder_to_delete)
    else:
        console.print(f"Build folder not detected: [italic underline]{build_folder_to_delete}[/italic underline]")

    # ------------------------------------------------------------------
    # Create index.html from template
    # ------------------------------------------------------------------

    model = Template(filename=f"{folder_build_deploy_path}model.html")
    index_page = model.render(
        task_title=task_title if task_title else None,
        language_code=language_code,
        task_name=task_name,
        batch_name=batch_name,
        script_version=hashlib.sha256(script_merged_file_path.read_bytes()).hexdigest(),
        style_version=hashlib.sha256((Path(folder_build_deploy_path) / "styles.css").read_bytes()).hexdigest(),
    )

    index_page_file = f"{folder_build_deploy_path}index.html"
    with open(index_page_file, "w") as file:
        print(index_page, file=file)

    console.print("Model instantiated")
    console.print(f"Path: [italic underline]{index_page_file}[/italic underline]")

    # ------------------------------------------------------------------
    # Packaging Task folders + copy artifacts
    # ------------------------------------------------------------------

    console.rule(f"{step_index} - Packaging Task [cyan underline]tasks/{task_name}/{batch_name}[/cyan underline]")
    step_index = step_index + 1

    status.start()
    status.update("Starting")

    folder_tasks_batch_path = f"{folder_tasks_path}{task_name}/{batch_name}/"
    folder_tasks_batch_deploy_path = f"{folder_tasks_batch_path}deploy/"
    folder_tasks_batch_env_path = f"{folder_tasks_batch_path}environments/"
    folder_tasks_batch_mturk_path = f"{folder_tasks_batch_path}mturk/"
    folder_tasks_batch_task_path = f"{folder_tasks_batch_path}task/"
    folder_tasks_batch_skeleton_path = f"{folder_tasks_batch_path}skeleton/"

    os.makedirs(folder_tasks_batch_deploy_path, exist_ok=True)
    os.makedirs(folder_tasks_batch_env_path, exist_ok=True)
    os.makedirs(folder_tasks_batch_task_path, exist_ok=True)
    os.makedirs(folder_tasks_batch_skeleton_path, exist_ok=True)

    if platform == "mturk":
        os.makedirs(folder_tasks_batch_mturk_path, exist_ok=True)

    console.print(f"Path: [italic]{folder_tasks_batch_deploy_path}[/italic]")
    console.print(f"Path: [italic]{folder_tasks_batch_env_path}[/italic]")
    console.print(f"Path: [italic]{folder_tasks_batch_task_path}[/italic]")
    console.print(f"Path: [italic]{folder_tasks_batch_skeleton_path}[/italic]")


    def copy(source: str, destination: str, title: str) -> None:
        panel = Panel(
            f"Source: [italic white on black]{source}[/italic white on black]\n"
            f"Destination: [italic white on black]{destination}[/italic white on black]",
            title=title,
        )
        console.print(panel)
        copy2(source, destination)


    console.print(
        f"Copying files for [blue underline on white]{folder_build_deploy_path}[/blue underline on white] folder"
    )

    copy(f"{folder_build_deploy_path}scripts.js", f"{folder_tasks_batch_deploy_path}scripts.js", "Javascript Assets")
    copy(f"{folder_build_deploy_path}styles.css", f"{folder_tasks_batch_deploy_path}styles.css", "CSS Styles")
    copy(f"{folder_build_deploy_path}index.html", f"{folder_tasks_batch_deploy_path}index.html", "Task Homepage")
    for relative_path in static_asset_paths:
        deploy_file = Path(folder_build_deploy_path) / relative_path
        task_file = Path(folder_tasks_batch_deploy_path) / relative_path
        task_file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(deploy_file, task_file)

    console.print(f"Copying files for [blue underline on white]{folder_build_env_path}[/blue underline on white] folder")
    copy(f"{folder_build_env_path}environment.ts", f"{folder_tasks_batch_env_path}environment.ts", "Dev Environment")
    copy(f"{folder_build_env_path}environment.prod.ts", f"{folder_tasks_batch_env_path}environment.prod.ts", "Prod Environment")


    if platform == "mturk":
        console.print(f"Copying files for [blue underline on white]{folder_build_mturk_path}[/blue underline on white] folder")
        copy(f"{folder_build_mturk_path}index.html", f"{folder_tasks_batch_mturk_path}index.html", "Amazon Mechanical Turk landing page")
        copy(f"{folder_build_mturk_path}tokens.csv", f"{folder_tasks_batch_mturk_path}tokens.csv", "Hits tokens")

    console.print(f"Copying files for [blue underline on white]{folder_build_task_path}[/blue underline on white] folder")
    copy(f"{folder_build_task_path}{filename_hits_config}", f"{folder_tasks_batch_task_path}{filename_hits_config}", "Hits")
    copy(f"{folder_build_task_path}{filename_dimensions_config}", f"{folder_tasks_batch_task_path}{filename_dimensions_config}", "Dimensions")
    copy(f"{folder_build_task_path}{filename_instructions_evaluation_config}", f"{folder_tasks_batch_task_path}{filename_instructions_evaluation_config}", "Assessment Instructions")
    copy(f"{folder_build_task_path}{filename_instructions_general_config}", f"{folder_tasks_batch_task_path}{filename_instructions_general_config}", "General Instructions")
    copy(f"{folder_build_task_path}{filename_questionnaires_config}", f"{folder_tasks_batch_task_path}{filename_questionnaires_config}", "Questionnaires")
    copy(f"{folder_build_task_path}{filename_search_engine_config}", f"{folder_tasks_batch_task_path}{filename_search_engine_config}", "Search Engine")
    copy(f"{folder_build_task_path}{filename_task_settings_config}", f"{folder_tasks_batch_task_path}{filename_task_settings_config}", "Task Settings")
    copy(f"{folder_build_task_path}{filename_workers_settings_config}", f"{folder_tasks_batch_task_path}{filename_workers_settings_config}", "Workers Settings")

    console.print(f"Copying files for [yellow underline on white]{folder_tasks_batch_skeleton_path}[/yellow underline on white] folder")
    copy(f"{folder_build_skeleton_path}document.ts", f"{folder_tasks_batch_skeleton_path}document.ts", "Document Interface")
    copy(f"{folder_build_skeleton_path}goldChecker.ts", f"{folder_tasks_batch_skeleton_path}goldChecker.ts", "Gold Checker")

    # ------------------------------------------------------------------
    # Deploy (upload to S3)
    # ------------------------------------------------------------------

    console.rule(f"{step_index} - Task [cyan underline]tasks/{task_name}/{batch_name} Deploy[/cyan underline]")
    step_index = step_index + 1

    status.start()
    status.update("Starting")

    s3_private_task_path = f"{task_name}/{batch_name}/Task/"
    s3_deploy_path = f"{task_name}/{batch_name}/"


    def upload(path: str, bucket: str, key: str, title: str, content_type: str, acl: str | None = None) -> None:
        destination = f"s3://{bucket}/{key}"
        options = {}
        if bucket == aws_private_bucket and key.startswith(s3_private_task_path) and content_type == "application/json":
            options["CacheControl"] = "private, no-cache"
        elif content_type == "text/html" or key in (f"{s3_deploy_path}scripts.js", f"{s3_deploy_path}styles.css"):
            options["CacheControl"] = "no-cache"
        if acl:
            options["ACL"] = acl

        try:
            with open(path, "rb") as fh:
                response = s3_client.put_object(
                    Body=fh, Bucket=bucket, Key=key, ContentType=content_type, **options
                )
        except (ClientError, BotoCoreError, OSError) as error:
            code = error.response["Error"]["Code"] if isinstance(error, ClientError) else type(error).__name__
            console.print(
                f"[red]Upload failed[/red] | {escape(title)} | {escape(path)} -> {escape(destination)}"
                f" | Region: {aws_region} | ACL: {acl} | Error: {code}"
            )
            raise

        console.print(
            f"[green]Uploaded[/green] | {escape(title)} | {escape(path)} -> {escape(destination)}"
            f" | Region: {aws_region} | ACL: {acl}"
            f" | HTTP: {response['ResponseMetadata']['HTTPStatusCode']} | ETag: {response['ETag']}"
        )


    console.print("[white on green bold]Task configuration[/white on green bold]")
    upload(
        f"{folder_tasks_batch_task_path}{filename_hits_config}",
        aws_private_bucket,
        f"{s3_private_task_path}{filename_hits_config}",
        "Hits",
        "application/json",
        "bucket-owner-full-control",
    )
    upload(
        f"{folder_tasks_batch_task_path}{filename_instructions_evaluation_config}",
        aws_private_bucket,
        f"{s3_private_task_path}{filename_instructions_evaluation_config}",
        "Assessment Instructions",
        "application/json",
        "bucket-owner-full-control",
    )
    upload(
        f"{folder_tasks_batch_task_path}{filename_instructions_general_config}",
        aws_private_bucket,
        f"{s3_private_task_path}{filename_instructions_general_config}",
        "General Instructions",
        "application/json",
        "bucket-owner-full-control",
    )
    upload(
        f"{folder_tasks_batch_task_path}{filename_questionnaires_config}",
        aws_private_bucket,
        f"{s3_private_task_path}{filename_questionnaires_config}",
        "Questionnaires",
        "application/json",
        "bucket-owner-full-control",
    )
    upload(
        f"{folder_tasks_batch_task_path}{filename_dimensions_config}",
        aws_private_bucket,
        f"{s3_private_task_path}{filename_dimensions_config}",
        "Dimensions",
        "application/json",
        "bucket-owner-full-control",
    )
    upload(
        f"{folder_tasks_batch_task_path}{filename_search_engine_config}",
        aws_private_bucket,
        f"{s3_private_task_path}{filename_search_engine_config}",
        "Search Engine",
        "application/json",
        "bucket-owner-full-control",
    )
    upload(
        f"{folder_tasks_batch_task_path}{filename_task_settings_config}",
        aws_private_bucket,
        f"{s3_private_task_path}{filename_task_settings_config}",
        "Task Settings",
        "application/json",
        "bucket-owner-full-control",
    )
    upload(
        f"{folder_tasks_batch_task_path}{filename_workers_settings_config}",
        aws_private_bucket,
        f"{s3_private_task_path}{filename_workers_settings_config}",
        "Workers Settings",
        "application/json",
        "bucket-owner-full-control",
    )

    console.print("[white on purple bold]Angular Application[/white on purple bold]")
    deploy_folder = Path(folder_tasks_batch_deploy_path)
    public_files = [
        (deploy_folder / "scripts.js", "scripts.js", "Javascript Assets", "text/javascript"),
        (deploy_folder / "styles.css", "styles.css", "CSS Styles", "text/css"),
    ]
    for relative_path in static_asset_paths:
        public_files.append((
            deploy_folder / relative_path, relative_path.as_posix(), "Static Assets",
            mimetypes.guess_type(relative_path.name)[0] or "application/octet-stream",
        ))
    public_files.extend((
        (deploy_folder / "index.html", "index.html", "Task Homepage", "text/html"),
        # Serve the Angular admin route directly on static hosting.
        (deploy_folder / "index.html", "admin", "Admin Homepage", "text/html"),
    ))

    distribution_id = distribution["Id"]
    files = {}
    for path, key, _, content_type in public_files:
        with path.open("rb") as fh:
            files[key] = {"sha256": hashlib.file_digest(fh, "sha256").hexdigest(), "content_type": content_type}
    complete_deploy = {"distribution": distribution_id, "bucket": aws_deploy_bucket, "files": files}
    deploy_state_key = f"{s3_deploy_path}.cloudfront-deploy.json"
    try:
        deploy_state = s3_client.get_object(Bucket=aws_private_bucket, Key=deploy_state_key)
    except s3_client.exceptions.NoSuchKey:
        deploy_state = None

    last_deploy = None
    if deploy_state:
        with deploy_state["Body"] as body:
            try:
                last_deploy = json.load(body)
            except ValueError:
                pass

    invalidate = last_deploy != complete_deploy
    if invalidate:
        # Mark the batch as pending before replacing any public file. A retry
        # must invalidate even if it restores the last published set of files.
        invalidation_reference = token_hex(16)
        pending = s3_client.put_object(
            Bucket=aws_private_bucket, Key=deploy_state_key,
            Body=json.dumps({"pending": invalidation_reference}).encode("utf-8"),
            ContentType="application/json",
            **({"IfMatch": deploy_state["ETag"]} if deploy_state else {"IfNoneMatch": "*"}),
        )

    for path, key, title, content_type in public_files:
        upload(str(path), aws_deploy_bucket, f"{s3_deploy_path}{key}", title, content_type, "public-read")

    if invalidate:
        console.rule(f"{step_index} - Invalidating Contents on CloudFront distribution")
        step_index += 1
        # Cover the batch directory URL and all files under that directory.
        invalidation_items = [f"/{s3_deploy_path.rstrip('/')}", f"/{s3_deploy_path}*"]
        invalidation_id = None
        try:
            invalidation = cloudfront_client.create_invalidation(
                DistributionId=distribution_id,
                InvalidationBatch={
                    "Paths": {"Quantity": len(invalidation_items), "Items": invalidation_items},
                    "CallerReference": invalidation_reference,
                },
            )
            invalidation_id = invalidation["Invalidation"]["Id"]
            status.update(f"Waiting for CloudFront invalidation {invalidation_id}")
            cloudfront_client.get_waiter("invalidation_completed").wait(
                DistributionId=distribution_id, Id=invalidation_id
            )
        except (ClientError, BotoCoreError) as error:
            if isinstance(error, ClientError):
                reason = error.response["Error"]["Code"]
            elif isinstance(error, WaiterError):
                reason = error.last_response.get("Error", {}).get("Code") or type(error).__name__
            else:
                reason = type(error).__name__
            console.print(
                f"[red]CloudFront invalidation failed[/red] | Distribution: {distribution_id}"
                f" | Invalidation: {invalidation_id or 'not created'}"
                f" | Paths: {escape(', '.join(invalidation_items))} | Error: {reason}"
            )
            raise
        s3_client.put_object(
            Bucket=aws_private_bucket, Key=deploy_state_key,
            Body=json.dumps(complete_deploy).encode("utf-8"), ContentType="application/json",
            IfMatch=pending["ETag"],
        )

    status.stop()
    console.rule(f"{step_index} - Deployment Summary")
    step_index = step_index + 1
    console.print(f"Batch: {escape(task_name)}/{escape(batch_name)}")
    if invalidate:
        console.print(f"CloudFront: invalidation {invalidation_id} completed.")
    else:
        console.print("CloudFront: public files unchanged. Invalidation skipped.")
    if platform == "prolific":
        console.print(f"Prolific study: {study_id} | Status: {study_status} | {study_link}")

    console.print("Deploy Bucket Endpoint")
    console.print(
        f"[bold white on black]https://{aws_deploy_bucket}.s3.{aws_region}.amazonaws.com/{task_name}/{batch_name}/index.html[/bold white on black]"
    )

    console.print("Static Website Endpoint")
    console.print(
        f"[bold white on black]http://{aws_deploy_bucket}.s3-website.{aws_region}.amazonaws.com/{task_name}/{batch_name}/[/bold white on black]"
    )

    console.print("CloudFront Endpoint")
    console.print(
        f"[bold white on black]https://{cloudfront_endpoint}/{task_name}/{batch_name}/[/bold white on black]"
    )

    console.print("Admin Endpoint")
    console.print(
        f"[bold white on black]https://{cloudfront_endpoint}/{task_name}/{batch_name}/admin[/bold white on black]"
    )
