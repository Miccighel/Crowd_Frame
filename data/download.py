#!/usr/bin/env python
# coding: utf-8

# Standard library imports
import asyncio
import csv
import hashlib
import ipaddress
import json
import os
import re
import shutil
import sys
import unicodedata
import uuid
import warnings
import xml.etree.ElementTree as Xml
from datetime import datetime
from glob import glob
from html.parser import HTMLParser
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp

# Third-party imports
import aiohttp
import boto3
import chardet
import ipinfo
import numpy as np
import pandas as pd
import pycountry
import requests
from tqdm import tqdm
from aiohttp import (
    ClientConnectorError,
    ClientOSError,
    ClientPayloadError,
    ClientResponseError,
    ServerDisconnectedError,
    TooManyRedirects,
)
from botocore.exceptions import BotoCoreError, ClientError
from dotenv import load_dotenv
from pytz import timezone
from rich.columns import Columns
from rich.console import Console
from urllib.parse import unquote, urlparse

# Local application imports
from data.shared import (
    camel_to_snake,
    find_date_string,
    flatten,
    merge_dicts,
    move_dict_key,
    read_json,
    remove_json,
    rename_dict_key,
    sanitize_string,
    strtobool,
)

pd.set_option('display.max_columns', None)

warnings.simplefilter(action='ignore', category=FutureWarning)
warnings.simplefilter(action='ignore', category=pd.errors.PerformanceWarning)

console = Console()

# ------------------------------------------------------------------
# Resolve project roots (do not depend on the current working dir)
# download.py path: <project-root>/data/download.py
# ------------------------------------------------------------------

step_index = 1
console.rule(f"{step_index} - Initialization")
step_index = step_index + 1

DATA_DIR = Path(__file__).resolve().parent  # <project-root>/data
CORE_DIR = DATA_DIR.parent                 # <project-root>

# ------------------------------------------------------------------
# Load .env (data/.env only, per project instructions)
# ------------------------------------------------------------------

env_path = DATA_DIR / ".env"
if not env_path.exists():
    raise FileNotFoundError(f".env not found at expected path: {env_path}")

load_dotenv(dotenv_path=env_path)
console.print(f".env loaded from: [bold]{env_path}[/bold]")

# ------------------------------------------------------------------
# Read configuration from environment
# ------------------------------------------------------------------

mail_contact = os.getenv('mail_contact')
profile_name = os.getenv('profile_name')
task_name = os.getenv('task_name')
batch_prefix = os.getenv('batch_prefix')
admin_user = os.getenv('admin_user')
admin_password = os.getenv('admin_password')
server_config = os.getenv('server_config')
enable_solver = strtobool(os.getenv('enable_solver')) if os.getenv('enable_solver') is not None else False
enable_crawling = strtobool(os.getenv('enable_crawling')) if os.getenv('enable_crawling') is not None else False
aws_region = os.getenv('aws_region')
aws_private_bucket = os.getenv('aws_private_bucket')
aws_deploy_bucket = os.getenv('aws_deploy_bucket')
prolific_completion_code = os.getenv('prolific_completion_code')
prolific_api_token = os.getenv('prolific_api_token')
budget_limit = os.getenv('budget_limit')
bing_api_key = os.getenv('bing_api_key')
ip_info_token = os.getenv('ip_info_token')
ip_geolocation_api_key = os.getenv('ip_geolocation_api_key')
ip_api_api_key = os.getenv('ipapi_api_key')
user_stack_token = os.getenv('user_stack_token')

if not task_name:
    raise RuntimeError("Missing required env var: task_name (check data/.env)")

# ------------------------------------------------------------------
# Paths (anchored to DATA_DIR; no os.chdir needed)
# ------------------------------------------------------------------

result_root = DATA_DIR / "result" / task_name
models_dir = result_root / "Dataframe"
resources_dir = result_root / "Resources"
data_dir = result_root / "Data"
crawling_dir = result_root / "Crawling"
crawling_source_dir = crawling_dir / "Source"
crawling_metadata_dir = crawling_dir / "Metadata"
task_config_dir = result_root / "Task"

# Keep concurrent downloads of the same task from replacing each other's results.
result_root.mkdir(parents=True, exist_ok=True)
download_lock = (result_root / '.download.lock').open('a+b')
try:
    if os.name == 'nt':
        import msvcrt

        download_lock.seek(0)
        msvcrt.locking(download_lock.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(download_lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
except OSError as error:
    download_lock.close()
    raise RuntimeError(f"Could not lock the download for task {task_name}: {error}") from error

# Build the export before replacing the previous results.
export_workspace = TemporaryDirectory(prefix='.download-', dir=result_root)
export_dir = Path(export_workspace.name)
export_data_dir = export_dir / 'Data'
export_resources_dir = export_dir / 'Resources'
export_models_dir = export_dir / 'Dataframe'
result_csv_rows = {}
reused_reports = []
export_data_dir.mkdir()
export_models_dir.mkdir()


def write_result_csv(dataframe, path):
    dataframe.to_csv(path, index=False)
    result_csv_rows[Path(path)] = len(dataframe)


# Keep original variable names as strings to minimize downstream edits
folder_result_path = f"{result_root}/"
models_path = f"{models_dir}/"
resources_path = f"{export_resources_dir}/"
data_path = f"{export_data_dir}/"
crawling_path = f"{crawling_dir}/"
crawling_path_source = f"{crawling_source_dir}/"
crawling_path_metadata = f"{crawling_metadata_dir}/"
df_log_partial_folder_path = f"{export_models_dir / 'Logs-Partial'}/"

# Output CSV paths
df_mturk_data_path = export_models_dir / 'workers_mturk_data.csv'
df_prolific_study_data_path = export_models_dir / 'workers_prolific_study_data.csv'
df_prolific_demographic_data_path = export_models_dir / 'workers_prolific_demographic_data.csv'
df_acl_path = f"{export_models_dir / 'workers_acl.csv'}"
df_ip_path = f"{export_models_dir / 'workers_ip_addresses.csv'}"
df_uag_path = f"{export_models_dir / 'workers_user_agents.csv'}"
df_docs_path = f"{export_models_dir / 'workers_documents.csv'}"
df_log_path = f"{export_models_dir / 'workers_logs.csv'}"
df_quest_path = f"{export_models_dir / 'workers_questionnaire.csv'}"
df_comm_path = f"{export_models_dir / 'workers_comments.csv'}"
df_data_path = f"{export_models_dir / 'workers_answers.csv'}"
df_notes_path = f"{export_models_dir / 'workers_notes.csv'}"
df_dim_path = f"{export_models_dir / 'workers_dimensions_selection.csv'}"
df_url_path = f"{export_models_dir / 'workers_urls.csv'}"
df_crawl_path = f"{export_models_dir / 'workers_crawling.csv'}"

# Filenames
filename_hits_config = "hits.json"
filename_dimensions_config = "dimensions.json"
filename_instructions_general_config = "instructions_general.json"
filename_instructions_evaluation_config = "instructions_evaluation.json"
filename_questionnaires_config = "questionnaires.json"
filename_search_engine_config = "search_engine.json"
filename_task_settings_config = "task.json"
filename_workers_settings_config = "workers.json"

console.print(f"Working directory: [bold]{os.getcwd()}[/bold]")
console.print(f"Results root: [bold]{result_root}[/bold]")

os.makedirs(folder_result_path, exist_ok=True)
os.makedirs(models_path, exist_ok=True)
os.makedirs(resources_path, exist_ok=True)
resources_dir.mkdir(exist_ok=True)
data_dir.mkdir(exist_ok=True)
if enable_crawling:
    os.makedirs(crawling_path, exist_ok=True)
    os.makedirs(crawling_path_source, exist_ok=True)
    os.makedirs(crawling_path_metadata, exist_ok=True)

if profile_name is None:
    profile_name = 'default'

boto_session = boto3.Session(profile_name='mturk-user')
mturk = boto_session.client('mturk', region_name='us-east-1')
boto_session = boto3.Session(profile_name='config-user')
s3 = boto_session.client('s3', region_name=aws_region)
s3_resource = boto_session.resource('s3')
bucket = s3_resource.Bucket(aws_private_bucket)
boto_session = boto3.Session(profile_name=profile_name)
dynamo_db = boto_session.client('dynamodb', region_name=aws_region)
dynamo_db_resource = boto3.resource('dynamodb', region_name=aws_region)
ec2_client = boto_session.client('ec2', region_name=aws_region)
aws_region_names = []
for region_data in ec2_client.describe_regions()['Regions']:
    aws_region_names.append(region_data['RegionName'])

if batch_prefix is None:
    batch_prefix = ''

dynamo_db_tables = []
paginator = dynamo_db.get_paginator('list_tables')
for page in paginator.paginate():
    dynamo_db_tables.extend(page['TableNames'])
available_tables = set(dynamo_db_tables)

prefix = f"{task_name}/"
paginator = s3.get_paginator('list_objects_v2')
s3_batch_names = set()
for page in paginator.paginate(Bucket=aws_private_bucket, Prefix=prefix, Delimiter='/'):
    for path in page.get('CommonPrefixes', []):
        s3_batch_names.add(path['Prefix'].split('/')[1])

# Local copies also identify historical batches whose configuration is no longer in S3.
local_batch_configs = {
    path.parent.parent.name: path.parent
    for path in (DATA_DIR / 'tasks' / task_name).glob(f"*/task/{filename_hits_config}")
    if path.is_file()
}
cached_batch_names = {
    path.parent.name
    for path in task_config_dir.glob(f"*/{filename_hits_config}")
    if path.is_file()
}

task_batch_names = []
table_types = ('Data', 'ACL', 'Logger')
task_table_types = {}
for current_batch_name in sorted(s3_batch_names | cached_batch_names | local_batch_configs.keys()):
    if batch_prefix not in current_batch_name:
        continue
    batch_tables = {
        f"Crowd_Frame-{task_name}_{current_batch_name}_{table_type}": table_type
        for table_type in table_types
    }
    if current_batch_name in s3_batch_names or available_tables.intersection(batch_tables):
        task_batch_names.append(current_batch_name)
        task_table_types.update(batch_tables)

if not task_batch_names:
    raise RuntimeError(f"No batches found for task {task_name} with batch_prefix {batch_prefix!r}.")

task_tables = {table_type: [] for table_type in table_types}
for table_name in dynamo_db_tables:
    table_type = task_table_types.get(table_name)
    if table_type is not None:
        task_tables[table_type].append(table_name)

task_data_tables = task_tables['Data']
task_acl_tables = task_tables['ACL']
task_log_tables = task_tables['Logger']

# The CSV export uses the ACL tables to discover the workers of each batch.
missing_acl_batches = [
    current_batch_name for current_batch_name in task_batch_names
    if f"Crowd_Frame-{task_name}_{current_batch_name}_ACL" not in available_tables
]
if missing_acl_batches:
    raise RuntimeError(
        f"Missing ACL tables for batches {', '.join(missing_acl_batches)} in task {task_name}. "
        "The saved results have been preserved."
    )

console.print(f"Batch names: [cyan]{', '.join(task_batch_names)}")
console.print(f"Tables data: [cyan]{', '.join(task_data_tables)}")
console.print(f"Tables ACL: [cyan]{', '.join(task_acl_tables)}")
if len(task_log_tables) > 0:
    console.print(f"Tables log: [cyan]{', '.join(task_log_tables)}")

console.rule(f"{step_index} - Fetching [green]{task_name}[/green] Configuration")
step_index = step_index + 1

for current_batch_name in task_batch_names:
    batch_config_dir = task_config_dir / current_batch_name
    staged_batch_config_dir = export_dir / 'Task' / current_batch_name

    task_files = []
    if current_batch_name in s3_batch_names:
        batch_config_prefix = f"{prefix}{current_batch_name}/Task/"
        for page in paginator.paginate(Bucket=aws_private_bucket, Prefix=batch_config_prefix, Delimiter='/'):
            task_files.extend(obj['Key'] for obj in page.get('Contents', []) if obj['Key'] != batch_config_prefix)

    if task_files:
        for file_key in task_files:
            file_name = file_key.split('/')[-1]
            destination_path = batch_config_dir / file_name
            if not destination_path.exists():
                console.print(f"Source: [cyan on white]{file_key}[/cyan on white], Destination: [cyan on white]{destination_path}[/cyan on white]")
                staged_batch_config_dir.mkdir(parents=True, exist_ok=True)
                try:
                    s3.download_file(aws_private_bucket, file_key, str(staged_batch_config_dir / file_name))
                except (ClientError, BotoCoreError, OSError) as error:
                    code = error.response['Error']['Code'] if isinstance(error, ClientError) else type(error).__name__
                    console.print(
                        f"Configuration download failed for batch {current_batch_name}: "
                        f"s3://{aws_private_bucket}/{file_key} -> {destination_path} ({code}).",
                        style="red", markup=False,
                    )
                    raise
    elif current_batch_name in local_batch_configs:
        for path in local_batch_configs[current_batch_name].glob('*.json'):
            destination_path = batch_config_dir / path.name
            if not destination_path.exists():
                console.print(f"Source: [cyan on white]{path}[/cyan on white], Destination: [cyan on white]{destination_path}[/cyan on white]")
                staged_batch_config_dir.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, staged_batch_config_dir / path.name)

    if staged_batch_config_dir.is_dir():
        batch_config_dir.mkdir(parents=True, exist_ok=True)
        for staged_file in staged_batch_config_dir.iterdir():
            staged_file.replace(batch_config_dir / staged_file.name)


def fetch_uag_data(worker_file_stem, worker_uag, properties_fetched=None):
    data = {}
    properties_moved = []
    uag_file = f"{resources_path}{worker_file_stem}_uag.json"
    if os.path.exists(uag_file):
        data = read_json(uag_file)
    if worker_uag is not None:
        if worker_uag not in data:
            try:
                ua_data = []
                if user_stack_token:
                    url = f"http://api.userstack.com/detect?access_key={user_stack_token}&ua={worker_uag}"
                    response = requests.get(url)
                    data_fetched = flatten(response.json())
                    if 'success' in data_fetched.keys():
                        if not data_fetched['success']:
                            raise ValueError(f"Request to Userstack UAG detection service failed with error code {data_fetched['error_code']}. Remove of replace your `user_stack_token`")
                    rename_dict_key(data_fetched, 'ua_type', 'type')
                    rename_dict_key(data_fetched, 'ua_url', 'url')
                    rename_dict_key(data_fetched, 'device_is_crawler', 'crawler_is_crawler')
                    data_fetched.pop('brand')
                    data_fetched.pop('name')
                    ua_data.append(data_fetched)
                if ip_geolocation_api_key:
                    url = f"https://api.ipgeolocation.io/user-agent?apiKey={ip_geolocation_api_key}"
                    response = requests.get(url, headers={'User-Agent': worker_uag})
                    if response.status_code != 200:
                        raise ValueError(
                            f"Request to IP Geolocation UAG detection service (user-agent endpoint) failed with error code {response.status_code} and reason: `{response.text}`. Remove of replace your `ip_geolocation_api_key`")
                    else:
                        data_fetched = flatten(requests.get(url, headers={'User-Agent': worker_uag}).json())
                    ua_data.append(data_fetched)
                if properties_fetched is not None:
                    ua_cf_data = {}
                    ua_nav_data = {}
                    ua_ngx_data = {}
                    properties_moved.append(move_dict_key(properties_fetched, ua_cf_data, 'cf_uag', 'ua'))
                    ua_data.append(ua_cf_data)
                    # Reference: https://koderlabs.github.io/ngx-device-detector/index.html
                    properties_moved.append(move_dict_key(properties_fetched, ua_ngx_data, 'ngx_os', 'os_name'))
                    properties_moved.append(move_dict_key(properties_fetched, ua_ngx_data, 'ngx_device_type', 'device_type'))
                    properties_moved.append(move_dict_key(properties_fetched, ua_ngx_data, 'ngx_orientation', 'device_orientation'))
                    properties_moved.append(move_dict_key(properties_fetched, ua_ngx_data, 'ngx_os_version', 'os_version'))
                    properties_moved.append(move_dict_key(properties_fetched, ua_ngx_data, 'ngx_os_name', 'os_name'))
                    properties_moved.append(move_dict_key(properties_fetched, ua_ngx_data, 'ngx_user_agent', 'ua'))
                    properties_moved.append(move_dict_key(properties_fetched, ua_ngx_data, 'ngx_browser', 'browser_name'))
                    properties_moved.append(move_dict_key(properties_fetched, ua_ngx_data, 'ngx_browser_version', 'browser_version'))
                    properties_moved.append(move_dict_key(properties_fetched, ua_ngx_data, 'ngx_device', 'device_name'))
                    properties_moved.append(move_dict_key(properties_fetched, ua_ngx_data, 'ngx_user_agent', 'ua'))
                    ua_data.append(ua_ngx_data)
                    # Reference: https://developer.mozilla.org/en-US/docs/Web/API/Navigator/onLine
                    properties_moved.append(move_dict_key(properties_fetched, ua_nav_data, 'nav_connection_downlink', 'connection_downlink'))
                    properties_moved.append(move_dict_key(properties_fetched, ua_nav_data, 'nav_connection_downlink_max', 'connection_downlink_max'))
                    properties_moved.append(move_dict_key(properties_fetched, ua_nav_data, 'nav_connection_effective_type', 'connection_effective_type'))
                    properties_moved.append(move_dict_key(properties_fetched, ua_nav_data, 'nav_connection_onchange', 'connection_on_change'))
                    properties_moved.append(move_dict_key(properties_fetched, ua_nav_data, 'nav_connection_ontypechange', 'connection_on_type_change'))
                    properties_moved.append(move_dict_key(properties_fetched, ua_nav_data, 'nav_connection_rtt', 'connection_rtt'))
                    properties_moved.append(move_dict_key(properties_fetched, ua_nav_data, 'nav_connection_save_data', 'connection_save_data'))
                    properties_moved.append(move_dict_key(properties_fetched, ua_nav_data, 'nav_connection_type', 'connection_type'))
                    properties_moved.append(move_dict_key(properties_fetched, ua_nav_data, 'nav_device_memory', 'device_memory'))
                    properties_moved.append(move_dict_key(properties_fetched, ua_nav_data, 'nav_max_touch_points', 'device_max_touch_points'))
                    properties_moved.append(move_dict_key(properties_fetched, ua_nav_data, 'nav_hardware_concurrency', 'device_hardware_concurrency'))
                    properties_moved.append(move_dict_key(properties_fetched, ua_nav_data, 'nav_window_controls_overlay_visible', 'os_window_controls_overlay_visible'))
                    properties_moved.append(move_dict_key(properties_fetched, ua_nav_data, 'nav_window_controls_overlay_ongeometrychange', 'os_window_controls_on_geometry_change'))
                    properties_moved.append(move_dict_key(properties_fetched, ua_nav_data, 'nav_pdf_viewer_enabled', 'browser_pdf_viewer_enabled'))
                    properties_moved.append(move_dict_key(properties_fetched, ua_nav_data, 'nav_product', 'browser_product'))
                    properties_moved.append(move_dict_key(properties_fetched, ua_nav_data, 'nav_product_sub', 'browser_product_sub'))
                    properties_moved.append(move_dict_key(properties_fetched, ua_nav_data, 'nav_vendor', 'browser_vendor'))
                    properties_moved.append(move_dict_key(properties_fetched, ua_nav_data, 'nav_vendor_sub', 'browser_vendor_sub'))
                    properties_moved.append(move_dict_key(properties_fetched, ua_nav_data, 'nav_oscpu', 'os_name_alternative'))
                    properties_moved.append(move_dict_key(properties_fetched, ua_nav_data, 'nav_build_i_d', 'browser_build_identifier'))
                    properties_moved.append(move_dict_key(properties_fetched, ua_nav_data, 'nav_do_not_track', 'browser_do_not_track'))
                    properties_moved.append(move_dict_key(properties_fetched, ua_nav_data, 'nav_webdriver', 'ua_webdriver'))
                    properties_moved.append(move_dict_key(properties_fetched, ua_nav_data, 'nav_app_code_name', 'browser_app_code_name'))
                    properties_moved.append(move_dict_key(properties_fetched, ua_nav_data, 'nav_app_name', 'browser_app_name'))
                    properties_moved.append(move_dict_key(properties_fetched, ua_nav_data, 'nav_app_version', 'browser_app_version'))
                    properties_moved.append(move_dict_key(properties_fetched, ua_nav_data, 'nav_language', 'device_language_code'))
                    properties_moved.append(move_dict_key(properties_fetched, ua_nav_data, 'nav_platform', 'browser_platform'))
                    properties_moved.append(move_dict_key(properties_fetched, ua_nav_data, 'nav_cookie_enabled', 'browser_cookie_enabled'))
                    properties_moved.append(move_dict_key(properties_fetched, ua_nav_data, 'nav_on_line', 'browser_on_line'))
                    properties_moved.append(move_dict_key(properties_fetched, ua_nav_data, 'nav_user_agent', 'ua'))
                    ua_data.append(ua_nav_data)
                ua_data = merge_dicts(ua_data)
                ua_data = {camel_to_snake(key): ua_data[key] for key in ua_data}
                data[worker_uag] = {}
                for attribute, value in ua_data.items():
                    if type(value) == dict:
                        for attribute_sub, value_sub in value.items():
                            data[worker_uag][f"{attribute}_{attribute_sub}"] = value_sub
                    else:
                        data[worker_uag][attribute] = value
                data[worker_uag] = dict(sorted(data[worker_uag].items()))
                with open(uag_file, 'w', encoding='utf-8') as f:
                    json.dump(data, f, ensure_ascii=False, indent=4)
            except ValueError as error:
                console.print(f"[red]{error}")
                sys.exit(1)
    return data, properties_moved


def fetch_ip_data(worker_file_stem, worker_ip, properties_fetched=None):
    data = {}
    properties_moved = []
    ip_file = f"{resources_path}{worker_file_stem}_ip.json"
    if os.path.exists(ip_file):
        data = read_json(ip_file)
    if worker_ip is not None:
        if worker_ip not in data:
            try:
                ip_data = []
                if ip_info_token:
                    ip_info_handler = ipinfo.getHandler(ip_info_token)
                    data_fetched = flatten(ip_info_handler.getDetails(worker_ip).all)
                    rename_dict_key(data_fetched, 'location_name', 'city')
                    rename_dict_key(data_fetched, 'country_currency_code_iso3', 'country_currency_code')
                    rename_dict_key(data_fetched, 'country_code_iso2', 'country')
                    rename_dict_key(data_fetched, 'country_flag_emoji_unicode', 'country_flag_unicode')
                    rename_dict_key(data_fetched, 'country_is_eu', 'isEU')
                    rename_dict_key(data_fetched, 'location_coordinates', 'loc')
                    rename_dict_key(data_fetched, 'location_postal_code', 'postal')
                    rename_dict_key(data_fetched, 'provider_name', 'org')
                    rename_dict_key(data_fetched, 'region_name', 'region')
                    rename_dict_key(data_fetched, 'provider_name', 'org')
                    rename_dict_key(data_fetched, 'timezone_name', 'timezone')
                    ip_data.append(data_fetched)
                if ip_geolocation_api_key:
                    url = f"https://api.ipgeolocation.io/ipgeo?apiKey={ip_geolocation_api_key}&ip={worker_ip}&include=hostnameFallbackLive,security"
                    data_fixed = {}
                    response = requests.get(url)
                    if response.status_code == 423:
                        console.print(f"Bogon detected: {worker_ip}")
                    else:
                        if response.status_code != 200:
                            raise ValueError(
                                f"Request to IP Geolocation service (ipgeo endpoint) failed with error code {response.status_code} and reason: `{response.text}`. Remove of replace your `ip_geolocation_api_key`")
                        else:
                            for key, item in flatten(response.json()).items():
                                if key.startswith('geo_'):
                                    data_fixed[key.replace('geo_', '')] = item
                                else:
                                    data_fixed[key] = item
                    ip_data.append(data_fixed)
                    url = f"https://api.ipgeolocation.io/timezone?apiKey={ip_geolocation_api_key}&ip={worker_ip}"
                    data_fixed = {}
                    response = requests.get(url)
                    if response.status_code == 423:
                        pass
                    else:
                        if response.status_code != 200:
                            raise ValueError(
                                f"Request to IP Geolocation service (timezone endpoint) failed with error code {response.status_code} and reason: `{response.text}`. Remove of replace your `ip_geolocation_api_key`")
                        else:
                            for key, item in flatten(response.json()).items():
                                if key.startswith('timezone_') or key.startswith('geo_'):
                                    key_fixed = key.replace('timezone_', '').replace('geo_', '')
                                    data_fixed[key_fixed] = item
                                else:
                                    data_fixed[key] = item
                    ip_data.append(data_fixed)
                    url = f"https://api.ipgeolocation.io/astronomy?apiKey={ip_geolocation_api_key}&ip={worker_ip}"
                    data_fixed = {}
                    response = requests.get(url)
                    if response.status_code == 423:
                        pass
                    else:
                        if response.status_code != 200:
                            raise ValueError(
                                f"Request to IP Geolocation service (astronomy endpoint) failed with error code {response.status_code} and reason: `{response.text}`. Remove of replace your `ip_geolocation_api_key`")
                        else:
                            for key, item in flatten(response.json()).items():
                                if key.startswith('location_'):
                                    data_fixed[key.replace('location_', '')] = item
                                else:
                                    data_fixed[key] = item
                    ip_data.append(data_fixed)
                if ip_api_api_key:
                    url = f"http://api.ipapi.com/{worker_ip}?access_key={ip_api_api_key}"
                    response = requests.get(url)
                    data_fetched = flatten(response.json())
                    if 'success' in data_fetched.keys():
                        if not data_fetched['success']:
                            raise ValueError(f"Request to IPApi IP detection service failed with error code {data_fetched['error_code']}. Remove of replace your `ipapi_api_key`")
                    data_fetched = flatten(requests.get(url).json())
                    rename_dict_key(data_fetched, 'country_code_iso2', 'country_code')
                    rename_dict_key(data_fetched, 'country_capital', 'location_capital')
                    rename_dict_key(data_fetched, 'ip_address_type', 'type')
                    rename_dict_key(data_fetched, 'location_name', 'city')
                    rename_dict_key(data_fetched, 'location_postal_code', 'zip')
                    rename_dict_key(data_fetched, 'country_flag', 'location_country_flag')
                    rename_dict_key(data_fetched, 'country_flag_url', 'country_flag')
                    rename_dict_key(data_fetched, 'country_flag_emoji', 'location_country_flag_emoji')
                    rename_dict_key(data_fetched, 'country_flag_emoji_unicode', 'location_country_flag_emoji_unicode')
                    if 'location_languages' in data_fetched:
                        location_languages = data_fetched.pop('location_languages')
                        data_fetched['location_languages'] = []
                        if location_languages is not None:
                            for index_lang, lang_data in enumerate(location_languages):
                                location_language = {}
                                location_language["location_language_index"] = index_lang
                                location_language["location_language_code_iso2"] = lang_data['code']
                                language_data = pycountry.languages.get(alpha_2=location_language["location_language_code_iso2"])
                                location_language[f"location_language_code_iso3"] = language_data.alpha_3
                                location_language[f"location_language_scope"] = language_data.scope
                                location_language[f"location_language_type"] = language_data.type
                                data_fetched['location_languages'].append(location_language)
                    ip_data.append(data_fetched)
                country_code = None
                for ip_data_partial in ip_data:
                    if 'country_code_iso2' in ip_data_partial:
                        country_code = ip_data_partial['country_code_iso2']
                if country_code is not None:
                    country_data = pycountry.countries.get(alpha_2=country_code)
                    data_fetched = {
                        'country_code_iso2': country_data.alpha_2,
                        'country_code_iso3': country_data.alpha_3,
                        'country_name': country_data.name,
                        'country_numeric': country_data.numeric,
                    }
                    try:
                        data_fetched['country_name_official'] = country_data.official_name
                    except AttributeError:
                        data_fetched['country_name_official'] = np.nan
                    ip_data.append(data_fetched)
                currency_code = None
                for ip_data_partial in ip_data:
                    if 'country_currency_code_iso3' in ip_data_partial:
                        currency_code = ip_data_partial['country_currency_code_iso3']
                if currency_code is not None:
                    currency_data = pycountry.currencies.get(alpha_3=currency_code)
                    if currency_data is not None:
                        data_fetched = {
                            'country_currency_name': currency_data.name,
                            'country_currency_numeric': currency_data.numeric,
                        }
                        ip_data.append(data_fetched)
                region_code = None
                for ip_data_partial in ip_data:
                    if 'region_code' in ip_data_partial:
                        region_code = ip_data_partial['region_code']
                if region_code is not None and country_code is not None:
                    region_data = pycountry.subdivisions.get(code=f"{country_code}-{region_code}")
                    if region_data is not None:
                        data_fetched = {
                            'region_code_full': region_data.code,
                            'region_code_parent': region_data.parent_code,
                            'region_type': region_data.type,
                            'region_name': region_data.name,
                        }
                        ip_data.append(data_fetched)
                if properties_fetched is not None:
                    ip_cf_data = {}
                    # Reference:
                    # fl = Cloudflare WebServer Instance
                    # h = WebServer Hostname
                    # ip = IP Address of client
                    # ts = Epoch Time in seconds.millis(Similar to `date + % s. % 3 N` in bash)
                    # visit_scheme = https or http
                    # uag = User Agent
                    # colo = IATA location identifier (https://en.wikipedia.org/wiki/IATA_airport_code)
                    # sliver = Whether the request is split
                    # http = HTTP Version
                    # loc = Country Code
                    # tls = TLS or SSL Version
                    # sni = Whether SNI encrypted or plaintext (https://en.wikipedia.org/wiki/Server_Name_Indication)
                    # warp = Whether client over Cloudflares Wireguard VPN
                    # gateway = Whether client over Cloudflare Gateway (https://www.cloudflare.com/products/zero-trust/gateway/)
                    # rbi = Whether client over Cloudflares Remote Browser Isolation (https://www.cloudflare.com/learning/access-management/what-is-browser-isolation/)
                    # kex = Key exchange method for TLS (https://en.wikipedia.org/wiki/Key_exchange)
                    properties_moved.append(move_dict_key(properties_fetched, ip_cf_data, 'cf_ip', 'ip'))
                    properties_moved.append(move_dict_key(properties_fetched, ip_cf_data, 'cf_fl', 'cloudflare_webserver_instance'))
                    properties_moved.append(move_dict_key(properties_fetched, ip_cf_data, 'cf_ts', 'visit_timestamp_epoch'))
                    properties_moved.append(move_dict_key(properties_fetched, ip_cf_data, 'cf_kex', 'tls_key_exchange_method'))
                    properties_moved.append(move_dict_key(properties_fetched, ip_cf_data, 'cf_visit_scheme', 'visit_scheme'))
                    properties_moved.append(move_dict_key(properties_fetched, ip_cf_data, 'cf_tls', 'tls_version'))
                    properties_moved.append(move_dict_key(properties_fetched, ip_cf_data, 'cf_sni', 'tls_server_name_indication'))
                    properties_moved.append(move_dict_key(properties_fetched, ip_cf_data, 'cf_http', 'http_version'))
                    properties_moved.append(move_dict_key(properties_fetched, ip_cf_data, 'cf_loc', 'country_code_iso2'))
                    properties_moved.append(move_dict_key(properties_fetched, ip_cf_data, 'cf_colo', 'location_identifier'))
                    properties_moved.append(move_dict_key(properties_fetched, ip_cf_data, 'cf_h', 'cloudflare_webserver_hostname'))
                    properties_moved.append(move_dict_key(properties_fetched, ip_cf_data, 'cf_sliver', 'client_request_split'))
                    properties_moved.append(move_dict_key(properties_fetched, ip_cf_data, 'cf_gateway', 'client_over_cloudflare_gateway'))
                    properties_moved.append(move_dict_key(properties_fetched, ip_cf_data, 'cf_warp', 'client_over_cloudflare_wireguard_vpn'))
                    properties_moved.append(move_dict_key(properties_fetched, ip_cf_data, 'cf_rbi', 'client_over_cloudflare_remote_browser_isolation'))

                    if 'visit_timestamp_epoch' in ip_cf_data:
                        ip_cf_data['visit_timestamp_parsed'] = find_date_string(datetime.fromtimestamp(float(ip_cf_data['visit_timestamp_epoch']), timezone('GMT')).strftime('%c'))
                    else:
                        ip_cf_data['visit_timestamp_parsed'] = None
                    ip_data.append(ip_cf_data)
                ip_data = merge_dicts(ip_data)
                ip_data = {camel_to_snake(key): ip_data[key] for key in ip_data}
                data[worker_ip] = {}
                for attribute, value in ip_data.items():
                    data[worker_ip][attribute] = value
                data[worker_ip] = dict(sorted(data[worker_ip].items()))
                with open(ip_file, 'w', encoding='utf-8') as f:
                    json.dump(data, f, ensure_ascii=False, indent=4)
            except ValueError as error:
                console.print(f"[red]{error}")
                sys.exit(1)
    return data, properties_moved


def dynamo_pages(operation, table_name, **parameters):
    try:
        yield from dynamo_db.get_paginator(operation).paginate(TableName=table_name, **parameters)
    except (ClientError, BotoCoreError) as error:
        code = error.response['Error']['Code'] if isinstance(error, ClientError) else type(error).__name__
        console.print(f"DynamoDB {operation} failed for table {table_name} ({code}).", style="red", markup=False)
        raise


console.rule(f"{step_index} - Fetching Workers Snapshots")
step_index = step_index + 1

worker_identifiers = []
worker_ip_addresses = {}
worker_ip_batches = {}
worker_user_agents = {}
worker_user_agents_batches = {}
for table_acl in task_acl_tables:
    for page in dynamo_pages('scan', table_acl, Select='ALL_ATTRIBUTES'):
        for item in page['Items']:
            worker_id = item['identifier']['S']
            ip_address = item['ip_address']['S']
            batch_name = item['batch_name']['S']
            user_agent = item['user_agent']['S']
            time_arrival = item['time_arrival']['S']
            if worker_id not in worker_identifiers:
                worker_identifiers.append(worker_id)
            if worker_id not in worker_ip_addresses:
                worker_ip_addresses[worker_id] = {}
            if worker_id not in worker_ip_batches:
                worker_ip_batches[worker_id] = {}
            if ip_address not in worker_ip_addresses[worker_id]:
                worker_ip_addresses[worker_id][ip_address] = {
                    'fetched': False,
                    'batches': {
                        batch_name: {
                            'time_submit': time_arrival,
                            'time_submit_parsed': find_date_string(time_arrival)
                        }
                    }
                }
                worker_ip_batches[worker_id][ip_address] = [batch_name]
            else:
                worker_ip_addresses[worker_id][ip_address]['batches'][batch_name] = {}
                worker_ip_addresses[worker_id][ip_address]['batches'][batch_name]['time_submit'] = time_arrival
                worker_ip_addresses[worker_id][ip_address]['batches'][batch_name]['time_submit_parsed'] = find_date_string(time_arrival)
                worker_ip_batches[worker_id][ip_address].append(batch_name)
            if worker_id not in worker_user_agents:
                worker_user_agents[worker_id] = {}
            if worker_id not in worker_user_agents_batches:
                worker_user_agents_batches[worker_id] = {}
            if user_agent not in worker_user_agents[worker_id]:
                worker_user_agents[worker_id][user_agent] = {
                    'fetched': False,
                    'batches': {
                        batch_name: {
                            'time_submit': time_arrival,
                            'time_submit_parsed': find_date_string(time_arrival)
                        }
                    }
                }
                worker_user_agents_batches[worker_id][user_agent] = [batch_name]
            else:
                worker_user_agents[worker_id][user_agent]['batches'][batch_name] = {}
                worker_user_agents[worker_id][user_agent]['batches'][batch_name]['time_submit'] = time_arrival
                worker_user_agents[worker_id][user_agent]['batches'][batch_name]['time_submit_parsed'] = find_date_string(time_arrival)
                worker_user_agents_batches[worker_id][user_agent].append(batch_name)
console.print(f"Unique worker identifiers found: [green]{len(worker_identifiers)}")

# Keep the local copy of a selected batch when its Data table has been removed.
selected_data_tables = {
    f"Crowd_Frame-{task_name}_{current_batch_name}_Data"
    for current_batch_name in task_batch_names
}
missing_data_tables = selected_data_tables.difference(task_data_tables)


def fetch_worker_logs(worker_id, log_data_source):
    logs = []
    if log_data_source:
        for page in dynamo_pages(
            'query', log_data_source,
            KeyConditionExpression="worker = :worker",
            ExpressionAttributeValues={
                ":worker": {'S': worker_id}
            }, Select='ALL_ATTRIBUTES'
        ):
            for item in page['Items']:
                data = {
                    'worker': item['worker']['S'],
                    'task': item['task']['S'],
                    'batch': item['batch']['S'],
                    'unit_id': item['unitId']['S'] if 'unitId' in item else None,
                    'sequence': item['sequence']['S'].split("_")[1],
                    'type': item['type']['S'],
                    'time_server': item['server_time']['N'],
                    'time_client': item['client_time']['N'],
                    'details': json.loads(item['details']['S']) if 'S' in item['details'] else None,
                    'event_id': item['sequence']['S'],
                    'write_attempt': int(item['write_attempt']['N']) if 'N' in item.get('write_attempt', {}) else None,
                    'last_processed_time': int(item['last_processed_time']['N']) if 'N' in item.get('last_processed_time', {}) else None
                }
                logs.append(data)
        # Keep reloaded sessions in event-time order; their counters can restart.
        logs.sort(key=lambda log: (float(log['time_client']), int(log['sequence']), float(log['time_server'])))
    return logs


def worker_filename_key(stem):
    return unicodedata.normalize('NFC', stem).casefold()


def is_portable_worker_filename(stem):
    # Leave room for the resource file suffixes.
    if not stem or len(stem.encode('utf-8')) > 246 or stem.endswith((' ', '.')):
        return False
    if re.search(r'[\x00-\x1f<>:"/\\|?*]', stem):
        return False
    first_component = stem.split('.', 1)[0].rstrip().upper()
    return re.fullmatch(r'CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[0-9\u00b9\u00b2\u00b3]', first_component) is None


def worker_files_by_stem(folder, suffixes):
    files = {}
    for path in folder.iterdir():
        for suffix in suffixes:
            if path.name.lower().endswith(suffix):
                stem = path.name[:-len(suffix)]
                files.setdefault(worker_filename_key(stem), []).append(path)
                break
    return files


worker_alias_pattern = re.compile(r'(.+--(?:[0-9a-f]{12}|[0-9a-f]{64}))(?:-[0-9]+)?')
worker_resource_suffixes = ('_ip.json', '_uag.json')
saved_worker_files = worker_files_by_stem(data_dir, ('.json',))
saved_resource_files = worker_files_by_stem(resources_dir, worker_resource_suffixes)
saved_worker_aliases = {}
for key, paths in saved_worker_files.items():
    alias_match = worker_alias_pattern.fullmatch(key)
    if alias_match:
        saved_worker_aliases.setdefault(alias_match[1], []).extend(paths)
occupied_worker_names = set(saved_worker_files) | set(saved_resource_files)
claimed_worker_snapshots = set()


def read_saved_worker_snapshot(path, worker_id, alias_paths):
    if path.suffix != '.json' or path.is_symlink() or not path.is_file():
        return None
    try:
        snapshots = read_json(path)
        if not isinstance(snapshots, list):
            return None
        if not snapshots:
            # Empty snapshots written by earlier runs have only the filename.
            key = worker_filename_key(path.stem)
            if worker_alias_pattern.fullmatch(key):
                return [] if path in alias_paths else None
            return [] if path.stem == worker_id else None
        if all(
            snapshot['worker'].get('identifier', snapshot['worker'].get('id')) == worker_id
            for snapshot in snapshots
        ):
            return snapshots
    except (AttributeError, KeyError, TypeError, ValueError, OSError):
        pass
    return None


def cached_worker_resources(snapshot_path):
    expected_names = {f"{snapshot_path.stem}{suffix}" for suffix in worker_resource_suffixes}
    paths = saved_resource_files.get(worker_filename_key(snapshot_path.stem), [])
    return [path for path in paths if path.name in expected_names and not path.is_symlink() and path.is_file()]


def worker_filename_available(stem):
    if worker_filename_key(stem) in occupied_worker_names:
        return False
    paths = [folder / f"{stem}.json" for folder in (data_dir, export_data_dir)]
    paths.extend(
        folder / f"{stem}{suffix}"
        for folder in (resources_dir, export_resources_dir)
        for suffix in worker_resource_suffixes
    )
    return not any(path.exists() or path.is_symlink() for path in paths)


def choose_worker_filename(worker_id):
    readable = re.sub(r'[^A-Za-z0-9_-]+', '_', worker_id[:48]).strip('_-') or 'worker'
    digest = hashlib.sha256(worker_id.encode('utf-8')).hexdigest()
    alias = f"{readable}--{digest[:12]}"
    original_key = worker_filename_key(worker_id)
    alias_paths = saved_worker_aliases.get(worker_filename_key(alias), [])
    # Read archives created with the full digest as well.
    long_alias = f"{readable}--{digest}"
    alias_paths = alias_paths + saved_worker_aliases.get(worker_filename_key(long_alias), [])
    candidates = alias_paths + saved_worker_files.get(original_key, [])
    saved_path = None
    saved_snapshots = []
    for path in candidates:
        if path in claimed_worker_snapshots:
            continue
        snapshots = read_saved_worker_snapshot(path, worker_id, alias_paths)
        if snapshots:
            saved_path = path
            saved_snapshots = snapshots
            break
        if snapshots == [] and saved_path is None:
            saved_path = path
    if saved_path is not None:
        claimed_worker_snapshots.add(saved_path)
        saved_key = worker_filename_key(saved_path.stem)
        cached_resources = cached_worker_resources(saved_path) if saved_snapshots else []
        if (
            is_portable_worker_filename(saved_path.stem)
            and len(saved_worker_files[saved_key]) == 1
            and len(cached_resources) == len(saved_resource_files.get(saved_key, []))
        ):
            return saved_path.stem, saved_path, saved_snapshots
    elif (
        is_portable_worker_filename(worker_id)
        and not worker_alias_pattern.fullmatch(original_key)
        and worker_filename_available(worker_id)
    ):
        occupied_worker_names.add(original_key)
        return worker_id, None, []

    stem = alias
    index = 2
    while not worker_filename_available(stem):
        stem = f"{alias}-{index}"
        index += 1
    occupied_worker_names.add(worker_filename_key(stem))
    return stem, saved_path, saved_snapshots


worker_file_stems = {}
previous_worker_snapshots = {}
worker_files_to_move = set()


def data_sequence_scope(sequence_key, worker_id):
    remainder = sequence_key.removeprefix(f"{worker_id}-")
    worker_ip, separator, unit_id = remainder.partition('-')
    if separator:
        if worker_ip in ('', 'unknown', 'undefined', 'null'):
            return worker_ip, unit_id
        try:
            ipaddress.ip_address(worker_ip)
        except ValueError:
            pass
        else:
            return worker_ip, unit_id
    return None, remainder


def write_worker_snapshot(path, snapshots):
    with path.open('w', encoding='utf-8') as file:
        json.dump(snapshots, file, ensure_ascii=False, indent=4, separators=(',', ':'))


worker_counter = 0
worker_properties_unhandled = []
with console.status(f"Workers Amount: {len(worker_identifiers)}", spinner="aesthetic") as status:
    status.start()

    for worker_id in tqdm(worker_identifiers):

        worker_file_stem, previous_snapshot, saved_worker_snapshot = choose_worker_filename(worker_id)
        worker_file_stems[worker_id] = worker_file_stem
        staged_snapshot_path = export_data_dir / f"{worker_file_stem}.json"
        snapshot_path = data_dir / staged_snapshot_path.name
        worker_snapshot_path = snapshot_path.relative_to(DATA_DIR).as_posix()
        if previous_snapshot is not None:
            previous_worker_snapshots[staged_snapshot_path.name] = previous_snapshot
            if previous_snapshot != snapshot_path:
                worker_files_to_move.add(previous_snapshot)
            cached_resources = cached_worker_resources(previous_snapshot) if saved_worker_snapshot else []
            for resource in cached_resources:
                suffix = resource.name[len(previous_snapshot.stem):]
                staged_resource = export_resources_dir / f"{worker_file_stem}{suffix}"
                shutil.copy2(resource, staged_resource)
                if resource.name != staged_resource.name:
                    worker_files_to_move.add(resource)
        worker_snapshot = [
            snapshot for snapshot in saved_worker_snapshot
            if snapshot.get('source_data') in missing_data_tables
        ]
        for snapshot in worker_snapshot:
            snapshot['source_path'] = worker_snapshot_path
            log_data_source = f"{snapshot['source_data'].removesuffix('_Data')}_Logger"
            if log_data_source in task_log_tables:
                snapshot['source_log'] = log_data_source
                snapshot['logs'] = fetch_worker_logs(worker_id, log_data_source)

        saved_snapshots_by_source = {
            (snapshot.get('source_data'), snapshot.get('sequence_key')): snapshot
            for snapshot in saved_worker_snapshot
        }

        status.update(f"Downloading worker data, Identifier: {worker_id}, Total: {worker_counter}/{len(worker_identifiers)}")

        if task_data_tables:

            worker_data = {}
            for table_name in task_data_tables:
                worker_data[table_name] = []
            for table_name in task_data_tables:
                for page in dynamo_pages(
                    'query', table_name,
                    KeyConditionExpression="identifier = :worker",
                    ExpressionAttributeValues={
                        ":worker": {'S': worker_id}
                    }, Select='ALL_ATTRIBUTES'
                ):
                    for item in page['Items']:
                        worker_data[table_name].append(item)

            for data_source, worker_session in worker_data.items():

                if len(worker_session) > 0:

                    table_base_name = data_source.removesuffix('_Data')
                    acl_data_source = f"{table_base_name}_ACL"
                    if acl_data_source not in task_acl_tables:
                        acl_data_source = None
                    log_data_source = f"{table_base_name}_Logger"
                    if log_data_source not in task_log_tables:
                        log_data_source = None

                    data_sequences = {}
                    for element in worker_session:
                        sequence_key, current_try, sequence_number_current = element['sequence']['S'].rsplit('-', 2)
                        data_sequences.setdefault(sequence_key, []).append((element, current_try, sequence_number_current))

                    for data_sequence_key, worker_session_across_tries in data_sequences.items():

                        task_key_found = False
                        worker_ip, unit_id = data_sequence_scope(data_sequence_key, worker_id)
                        snapshot = {
                            "sequence_key": data_sequence_key,
                            "source_path": worker_snapshot_path,
                            "source_data": data_source,
                            "source_acl": acl_data_source,
                            "source_log": log_data_source,
                            "data_items": len(worker_session_across_tries),
                            "task": {},
                            "worker": {
                                "identifier": worker_id
                            },
                            "ip": {
                                "info": {},
                                "serialization": {}
                            },
                            "uag": {
                                "info": {},
                                "serialization": {}
                            },
                            "checks": [],
                            "questionnaires_answers": [],
                            "documents_answers": [],
                            "comments": [],
                            "logs": [],
                            "questionnaires": {},
                            "documents": {},
                            "dimensions": {}
                        }

                        sequence_number = 0

                        for element, current_try, sequence_number_current in worker_session_across_tries:
                            data = json.loads(element['data']['S'])
                            time = element['time']['S']

                            if data:
                                if data['info']['element'] == 'data':
                                    if len(data['task'].items()) > 0:
                                        task_key_found = True
                                    for attribute, value in data['task'].items():
                                        if attribute == 'task_id':
                                            snapshot['task']['task_name'] = value
                                        else:
                                            snapshot['task'][attribute] = value
                                    snapshot['task']['try_last'] = current_try
                                    snapshot['task']['time_submit'] = time
                                    snapshot['task']['time_submit_parsed'] = find_date_string(time)
                                    snapshot['task']['info'] = data['info']
                                    if 'settings' in snapshot['task']:
                                        settings = snapshot['task'].pop('settings')
                                        snapshot['task']['settings'] = settings
                                    snapshot['questionnaires'] = data.pop('questionnaires')
                                    snapshot['documents'] = data.pop('documents')
                                    snapshot['dimensions'] = data.pop('dimensions')
                                    snapshot['worker'] = data.pop('worker')
                                    if 'propertiesFetched' in snapshot['worker'].keys():
                                        snapshot['worker']['properties_fetched'] = snapshot['worker'].pop('propertiesFetched')
                                    if 'paramsFetched' in snapshot['worker'].keys():
                                        snapshot['worker']['params_fetched'] = snapshot['worker'].pop('paramsFetched')
                                    if 'previousIPAddresses' in snapshot['worker'].keys():
                                        snapshot['worker'].pop('previousIPAddresses')
                                    if 'identifiersProvided' in snapshot['worker'].keys():
                                        snapshot['worker'].pop('identifiersProvided')
                                    snapshot['worker'] = dict(sorted(snapshot['worker'].items()))
                                elif data['info']['element'] == 'document':
                                    snapshot['documents_answers'].append({
                                        "time_submit": time,
                                        "serialization": data
                                    })
                                elif data['info']['element'] == 'questionnaire':
                                    snapshot['questionnaires_answers'].append({
                                        "time_submit": time,
                                        "serialization": data
                                    })
                                elif data['info']['element'] == 'checks':
                                    snapshot['checks'].append({
                                        "time_submit": time,
                                        "serialization": data
                                    })
                                elif data['info']['element'] == 'comment':
                                    snapshot['comments'].append({
                                        "time_submit": time,
                                        "serialization": data
                                    })

                            if int(sequence_number_current) > int(sequence_number):
                                if 'try_last' in snapshot['task'].keys():
                                    snapshot['task']['try_last'] = max(int(snapshot['task']['try_last']), int(current_try))
                                snapshot['task']['unit_id'] = unit_id
                                sequence_number = sequence_number_current

                        if not task_key_found and acl_data_source:

                            for page in dynamo_pages(
                                'query', acl_data_source,
                                KeyConditionExpression="identifier = :identifier",
                                ExpressionAttributeValues={
                                    ":identifier": {'S': worker_id}
                                }, Select='ALL_ATTRIBUTES'
                            ):

                                for item in page['Items']:
                                    unit_id_acl = item.get('unit_id', {}).get('S')
                                    if not unit_id_acl or unit_id_acl != unit_id:
                                        continue
                                    ip_address = item['ip_address']['S']
                                    if worker_ip is not None and ip_address != worker_ip:
                                        continue

                                    task_key_found = True
                                    task_name_acl = item['task_name']['S'] if 'task_name' in item else item['task_id']['S']
                                    batch_name = item['batch_name']['S']
                                    user_agent = item['user_agent']['S']
                                    time_arrival = item['time_arrival']['S']
                                    time_arrival_parsed = find_date_string(time_arrival)

                                    snapshot['task']['task_name'] = task_name_acl
                                    snapshot['task']['batch_name'] = batch_name
                                    snapshot['task']['unit_id'] = unit_id
                                    snapshot['task']['try_last'] = current_try
                                    snapshot['task']['time_submit'] = time
                                    snapshot['task']['time_submit_parsed'] = find_date_string(time)

                                    if ip_address is not None:
                                        if ip_address not in worker_ip_addresses[worker_id]:
                                            worker_ip_addresses[worker_id][ip_address] = {}
                                            worker_ip_addresses[worker_id][ip_address]['fetched'] = False
                                            worker_ip_addresses[worker_id][ip_address]['batches'] = {batch_name: {}}
                                            worker_ip_addresses[worker_id][ip_address]['batches'][batch_name]['time_submit'] = time_arrival
                                            worker_ip_addresses[worker_id][ip_address]['batches'][batch_name]['time_submit_parsed'] = time_arrival_parsed
                                        else:
                                            worker_ip_addresses[worker_id][ip_address]['batches'][batch_name] = {}
                                            worker_ip_addresses[worker_id][ip_address]['batches'][batch_name]['time_submit'] = time_arrival
                                            worker_ip_addresses[worker_id][ip_address]['batches'][batch_name]['time_submit_parsed'] = time_arrival_parsed

                                        if ip_address in worker_ip_batches[worker_id]:
                                            worker_ip_batches[worker_id][ip_address].append(batch_name)
                                        else:
                                            worker_ip_batches[worker_id][ip_address] = [batch_name]
                                    for ip_address_current in worker_ip_addresses[worker_id]:
                                        if batch_name in worker_ip_batches[worker_id][ip_address_current]:
                                            ip_data, properties_moved_ip = fetch_ip_data(worker_file_stem, ip_address_current, properties_fetched)
                                            worker_ip_addresses[worker_id][ip_address_current]['fetched'] = True

                                    if user_agent is not None:
                                        if user_agent not in worker_user_agents[worker_id]:
                                            worker_user_agents[worker_id][user_agent] = {}
                                            worker_user_agents[worker_id][user_agent]['fetched'] = False
                                            worker_user_agents[worker_id][user_agent]['batches'] = {batch_name: {}}
                                            worker_user_agents[worker_id][user_agent]['batches'][batch_name]['time_submit'] = time_arrival
                                            worker_user_agents[worker_id][user_agent]['batches'][batch_name]['time_submit_parsed'] = time_arrival_parsed
                                        else:
                                            worker_user_agents[worker_id][user_agent]['batches'][batch_name] = {}
                                            worker_user_agents[worker_id][user_agent]['batches'][batch_name]['time_submit'] = time_arrival
                                            worker_user_agents[worker_id][user_agent]['batches'][batch_name]['time_submit_parsed'] = time_arrival_parsed
                                        if user_agent in worker_user_agents_batches[worker_id]:
                                            worker_user_agents_batches[worker_id][user_agent].append(batch_name)
                                        else:
                                            worker_user_agents_batches[worker_id][user_agent] = [batch_name]
                                    for user_agent_current in worker_user_agents[worker_id]:
                                        if batch_name in worker_user_agents_batches[worker_id][user_agent_current]:
                                            ua_data, properties_moved_ua = fetch_uag_data(worker_file_stem, user_agent_current, properties_fetched)
                                            worker_user_agents[worker_id][user_agent_current]['fetched'] = True
                        if 'params_fetched' in snapshot['worker'].keys():
                            properties_fetched = snapshot['worker']['properties_fetched']
                            properties_fetched_copy = snapshot['worker']['properties_fetched'].copy()
                            ip_address = None
                            user_agent = None
                            if 'cf_ip' in properties_fetched:
                                ip_address = properties_fetched['cf_ip']
                            elif 'ipify_ip' in properties_fetched:
                                ip_address = properties_fetched['ipify_ip']
                            if 'cf_uag' in properties_fetched:
                                user_agent = properties_fetched['cf_uag']
                            elif 'ngx_user_agent' in properties_fetched:
                                user_agent = properties_fetched['ngx_user_agent']
                            else:
                                user_agent = properties_fetched['nav_user_agent']
                            if ip_address is not None:
                                if ip_address not in worker_ip_addresses[worker_id]:
                                    worker_ip_addresses[worker_id][ip_address] = {}
                                    worker_ip_addresses[worker_id][ip_address]['fetched'] = False
                                    worker_ip_addresses[worker_id][ip_address]['batches'] = {snapshot['task']['batch_name']: {}}
                                    worker_ip_addresses[worker_id][ip_address]['batches'][snapshot['task']['batch_name']]['time_submit'] = snapshot['task']['time_submit']
                                    worker_ip_addresses[worker_id][ip_address]['batches'][snapshot['task']['batch_name']]['time_submit_parsed'] = snapshot['task']['time_submit_parsed']
                                else:
                                    worker_ip_addresses[worker_id][ip_address]['batches'][snapshot['task']['batch_name']] = {}
                                    worker_ip_addresses[worker_id][ip_address]['batches'][snapshot['task']['batch_name']]['time_submit'] = snapshot['task']['time_submit']
                                    worker_ip_addresses[worker_id][ip_address]['batches'][snapshot['task']['batch_name']]['time_submit_parsed'] = snapshot['task']['time_submit_parsed']
                                if ip_address in worker_ip_batches[worker_id]:
                                    worker_ip_batches[worker_id][ip_address].append(snapshot['task']['batch_name'])
                                else:
                                    worker_ip_batches[worker_id][ip_address] = [snapshot['task']['batch_name']]
                            for ip_address_current in worker_ip_addresses[worker_id]:
                                if not worker_ip_addresses[worker_id][ip_address_current]['fetched']:
                                    fetch_ip_data(worker_file_stem, ip_address_current, properties_fetched)
                                    worker_ip_addresses[worker_id][ip_address_current]['fetched'] = True
                            if user_agent is not None:
                                if user_agent not in worker_user_agents[worker_id]:
                                    worker_user_agents[worker_id][user_agent] = {}
                                    worker_user_agents[worker_id][user_agent]['fetched'] = False
                                    worker_user_agents[worker_id][user_agent]['batches'] = {snapshot['task']['batch_name']: {}}
                                    worker_user_agents[worker_id][user_agent]['batches'][snapshot['task']['batch_name']]['time_submit'] = snapshot['task']['time_submit']
                                    worker_user_agents[worker_id][user_agent]['batches'][snapshot['task']['batch_name']]['time_submit_parsed'] = snapshot['task']['time_submit_parsed']
                                else:
                                    worker_user_agents[worker_id][user_agent]['batches'][snapshot['task']['batch_name']] = {}
                                    worker_user_agents[worker_id][user_agent]['batches'][snapshot['task']['batch_name']]['time_submit'] = snapshot['task']['time_submit']
                                    worker_user_agents[worker_id][user_agent]['batches'][snapshot['task']['batch_name']]['time_submit_parsed'] = snapshot['task']['time_submit_parsed']

                                if user_agent in worker_user_agents_batches[worker_id]:
                                    worker_user_agents_batches[worker_id][user_agent].append(snapshot['task']['batch_name'])
                                else:
                                    worker_user_agents_batches[worker_id][user_agent] = [snapshot['task']['batch_name']]
                            for user_agent_current in worker_user_agents[worker_id]:
                                if not worker_user_agents[worker_id][user_agent_current]['fetched']:
                                    fetch_uag_data(worker_file_stem, user_agent_current, properties_fetched)
                                    worker_user_agents[worker_id][user_agent_current]['fetched'] = True

                            ip_data, properties_moved_ip = fetch_ip_data(worker_file_stem, ip_address, properties_fetched)
                            uag_data, properties_moved_uag = fetch_uag_data(worker_file_stem, user_agent, properties_fetched)
                            worker_ip_addresses[worker_id][ip_address]['fetched'] = True
                            worker_user_agents[worker_id][user_agent]['fetched'] = True
                            properties_unhandled = set(properties_fetched.keys()) - set(properties_moved_ip + properties_moved_uag)
                            if len(properties_unhandled) > 0:
                                for property_key in properties_unhandled:
                                    if property_key not in properties_unhandled:
                                        worker_properties_unhandled.append(property_key)
                                        console.print(f"Worker {worker_id} property unhandled: [orange]{property_key}")
                            snapshot['worker']['properties_fetched'] = properties_fetched_copy
                            if worker_ip is not None:
                                for ip_current, ip_data_current in worker_ip_addresses[worker_id].items():
                                    if snapshot['task']['batch_name'] in worker_ip_batches[worker_id][ip_current] and ip_current == worker_ip:
                                        snapshot['ip']['info'][ip_current] = {}
                                        snapshot['ip']['info'][ip_current][snapshot['task']['batch_name']] = worker_ip_addresses[worker_id][ip_current]['batches'][snapshot['task']['batch_name']]
                                        snapshot['ip']['serialization'][ip_current] = ip_data[ip_current]
                            else:
                                for ip_current, ip_data_current in worker_ip_addresses[worker_id].items():
                                    if snapshot['task']['batch_name'] in worker_ip_batches[worker_id][ip_current]:
                                        snapshot['ip']['info'][ip_current] = {}
                                        snapshot['ip']['info'][ip_current][snapshot['task']['batch_name']] = worker_ip_addresses[worker_id][ip_current]['batches'][snapshot['task']['batch_name']]
                                        snapshot['ip']['serialization'][ip_current] = ip_data[ip_current]
                            for ua_current, ua_data_current in worker_user_agents[worker_id].items():
                                if snapshot['task']['batch_name'] in worker_user_agents_batches[worker_id][ua_current]:
                                    snapshot['uag']['info'][ua_current] = {}
                                    snapshot['uag']['info'][ua_current][snapshot['task']['batch_name']] = worker_user_agents[worker_id][ua_current]['batches'][snapshot['task']['batch_name']]
                                    snapshot['uag']['serialization'][ua_current] = uag_data[ua_current]

                        snapshot['logs'] = fetch_worker_logs(worker_id, log_data_source)
                        if not log_data_source:
                            saved_snapshot = saved_snapshots_by_source.get((data_source, data_sequence_key), {})
                            snapshot['logs'] = [
                                log for log in saved_snapshot.get('logs', [])
                                if log.get('task') == task_name and log.get('batch') == snapshot['task'].get('batch_name')
                            ]
                            if snapshot['logs']:
                                snapshot['source_log'] = f"{table_base_name}_Logger"

                        if task_key_found:
                            worker_snapshot.append(snapshot)

        write_worker_snapshot(staged_snapshot_path, worker_snapshot)
        worker_counter += 1

    if worker_counter > 0:
        console.print(f"Data fetching for {worker_counter} workers [green]completed")

if len(worker_properties_unhandled) > 0:
    console.print(f"Worker properties not handled: {len(properties_unhandled)}")
    for property_key in properties_unhandled:
        console.print(f"Property name: [orange]{property_key}")

def read_staged_worker_snapshot(worker_id):
    worker_file_stem = worker_file_stems.get(worker_id)
    if worker_file_stem is None:
        return []
    return read_json(export_data_dir / f"{worker_file_stem}.json")


def find_snapshot_for_record(acl_record, include_empty=False):
    snapshots = read_staged_worker_snapshot(acl_record['worker_id'])
    for snapshot in snapshots:
        if not include_empty:
            if int(snapshot['data_items']) > 0:
                if snapshot['worker']['identifier'] == acl_record['worker_id'] and \
                    snapshot['task']['task_name'] == acl_record['task_name'] and \
                    snapshot['task']['batch_name'] == acl_record['batch_name'] and \
                    snapshot['task']['unit_id'] == acl_record['unit_id']:
                    return snapshot

        else:
            try:
                if snapshot['worker']['identifier'] == acl_record['worker_id'] and \
                    snapshot['task']['task_name'] == acl_record['task_name'] and \
                    snapshot['task']['batch_name'] == acl_record['batch_name'] and \
                    snapshot['task']['unit_id'] == acl_record['unit_id']:
                    return snapshot
            except KeyError as error:
                console.print(
                    f"Worker snapshot from {snapshot.get('source_data', '<unknown table>')} "
                    f"is missing field {error}.",
                    style="red", markup=False,
                )
                raise


console.rule(f"{step_index} - Fetching Workers ACL")
step_index = step_index + 1

if worker_identifiers:

    console.print(f"Checking worker presence in tables: {len(task_acl_tables)}")

    workers_participations = {}
    for table_acl in tqdm(task_acl_tables):
        for page in dynamo_pages('scan', table_acl, Select='ALL_ATTRIBUTES'):
            if len(page['Items']) > 0:
                for item in page['Items']:
                    worker_id = item['identifier']['S']
                    if worker_id not in workers_participations:
                        workers_participations[worker_id] = [table_acl]
                    else:
                        if table_acl not in workers_participations[worker_id]:
                            workers_participations[worker_id].append(table_acl)

    worker_identifiers = set(workers_participations.keys())

    console.print(f"Unique worker identifiers found: {len(worker_identifiers)}")

    df_acl = pd.DataFrame(columns=[
        'worker_id',
        'identifiers_provided',
        'generated',
        'in_progress',
        'paid',
        'platform',
        'task_name',
        'batch_name',
        'unit_id',
        'token_input',
        'token_output',
        'position_current',
        'try_current',
        'try_last',
        'try_left',
        'tries_amount',
        'status_code',
        'access_counter',
        'time_arrival',
        'time_arrival_parsed',
        'time_submit',
        'time_submit_parsed',
        'time_completion',
        'time_completion_parsed',
        'time_expiration_nearest',
        'time_expiration_nearest_parsed',
        'time_expiration',
        'time_expiration_parsed',
        'time_expired',
        'time_removal',
        'time_removal_parsed',
        'questionnaire_amount',
        'questionnaire_amount_start',
        'questionnaire_amount_end',
        'dimensions_amount',
        'documents_amount',
        'ip_address',
        'ip_source',
        'user_agent',
        'user_agent_source',
        'folder',
        'source_path',
        'source_acl',
        'source_data',
        'source_log'
    ])

    acl_rows_without_assignment = []
    for worker_id in tqdm(worker_identifiers):

        worker_snapshots = read_staged_worker_snapshot(worker_id)
        worker_acl_tables = workers_participations[worker_id]

        for table_acl in worker_acl_tables:

            for page in dynamo_pages(
                'query', table_acl,
                KeyConditionExpression="identifier = :worker",
                ExpressionAttributeValues={
                    ":worker": {'S': worker_id},
                }, Select='ALL_ATTRIBUTES'
            ):
                if len(page['Items']) > 0:
                    for item in page['Items']:

                        # Workers can have ACL entries without ever receiving a HIT.
                        unit_id_acl = item.get('unit_id', {}).get('S')
                        row = {'worker_id': worker_id, 'paid': None}
                        task_name_acl = item['task_name']['S'] if 'task_name' in item else item['task_id']['S']
                        batch_name_acl = item['batch_name']['S']

                        for attribute, value in item.items():
                            if attribute == 'paid':
                                paid = str(value.get('S', value.get('BOOL', ''))).strip()
                                if paid:
                                    row['paid'] = bool(strtobool(paid))
                            elif attribute != 'identifier' and (attribute != 'unit_id' or unit_id_acl):
                                value = value['S']
                                if value in ('false', 'true'):
                                    value = bool(strtobool(value))
                                if attribute == 'task_id':
                                    row['task_name'] = value
                                else:
                                    if unit_id_acl and attribute not in df_acl.columns:
                                        df_acl[attribute] = np.nan
                                    row[attribute] = value
                        if 'identifiers_provided' not in row.keys():
                            row['identifiers_provided'] = np.nan

                        row['time_arrival_parsed'] = find_date_string(row['time_arrival'])
                        if not unit_id_acl:
                            row['unit_id'] = None
                            row['source_acl'] = table_acl
                            acl_rows_without_assignment.append(row)
                            continue

                        sequence_keys = [
                            f"{row['worker_id']}-{row['ip_address']}-{row['unit_id']}",
                            f"{row['worker_id']}-{row['unit_id']}"
                        ]

                        snapshot_found = False
                        for worker_snapshot in worker_snapshots:
                            if worker_snapshot['sequence_key'] in sequence_keys:
                                task = worker_snapshot['task']
                                task_name_snapshot = task['task_name'] if 'task_name' in task else task['task_id']
                                batch_name_snapshot = task['batch_name']
                                unit_id_snapshot = task['unit_id']
                                if task_name_acl == task_name_snapshot and batch_name_acl == batch_name_snapshot and unit_id_acl == unit_id_snapshot:
                                    row['source_acl'] = worker_snapshot['source_acl']
                                    row['source_data'] = worker_snapshot['source_data']
                                    row['source_log'] = worker_snapshot.get('source_log') or np.nan
                                    row['source_path'] = worker_snapshot['source_path']
                                    for attribute, value in task.items():
                                        if attribute not in ('paid', 'settings', 'info', 'task_id', 'search_engine_settings',
                                                             'search_engine_results_retrieved', 'search_engine_results_retrieved_settings'):
                                            row[attribute] = value
                                    if 'time_arrival' in row:
                                        row['time_arrival_parsed'] = find_date_string(row['time_arrival'])
                                    if 'time_completion' in row:
                                        row['time_completion_parsed'] = find_date_string(row['time_completion'])
                                    if 'time_removal' in row:
                                        row['time_removal_parsed'] = find_date_string(row['time_removal'])
                                    if 'time_expiration' in row:
                                        row['time_expiration_parsed'] = find_date_string(row['time_expiration'])
                                    if 'time_expiration_nearest' in row:
                                        row['time_expiration_nearest_parsed'] = find_date_string(row['time_expiration_nearest'])
                                    df_acl = pd.concat([df_acl, pd.DataFrame([row])], ignore_index=True)
                                    snapshot_found = True
                        if not snapshot_found:
                            df_acl = pd.concat([df_acl, pd.DataFrame([row])], ignore_index=True)

    if len(df_acl) > 0:
        empty_cols = [col for col in df_acl.columns if col != 'paid' and df_acl[col].isnull().all()]
        if len(empty_cols) > 0:
            console.print(f"Dropping unused columns: [yellow]{', '.join(empty_cols)}")
        df_acl = df_acl.drop(empty_cols, axis=1)
        if 'time_arrival_parsed' in df_acl:
            df_acl = df_acl.sort_values(by='time_arrival_parsed')
    acl_export = df_acl
    if acl_rows_without_assignment:
        # Keep access records in the CSV and use only assignments for the analysis below.
        unassigned = pd.DataFrame(acl_rows_without_assignment)
        acl_export = pd.concat([df_acl, unassigned], ignore_index=True).sort_values(by='time_arrival_parsed')
        console.print(f"Workers ACL includes {len(unassigned)} access record(s) without a HIT assignment.")
    write_result_csv(acl_export, df_acl_path)
    console.print(f"Dataframe shape: {acl_export.shape}")
    console.print(f"Workers info dataframe serialized at path: [cyan on white]{models_dir / Path(df_acl_path).name}")

else:
    df_acl = pd.DataFrame(columns=['platform'])

platforms = np.unique(df_acl['platform'].astype(str).values)

console.rule(f"{step_index} - Checking Missing Units")
step_index = step_index + 1

hits_by_batch = {
    current_batch_name: read_json(task_config_dir / current_batch_name / filename_hits_config)
    for current_batch_name in task_batch_names
}
paid_units = {
    (record['batch_name'], record['unit_id'])
    for _, record in df_acl.iterrows() if record.get('paid') == True
}
for current_batch_name, batch_hits in hits_by_batch.items():
    units = [
        hit['unit_id'] for hit in batch_hits
        if (current_batch_name, hit['unit_id']) not in paid_units
    ]
    console.print(f"Batch [cyan]{current_batch_name}[/cyan]: [cyan on white]{len(units)}/{len(batch_hits)}[/cyan on white] units not yet evaluated")
    if units:
        sorted_units = sorted(units, key=lambda u: int(re.search(r'\d+', u).group()))
        console.print(Columns(sorted_units, equal=True, expand=True))

if 'mturk' in platforms:

    console.rule(f"{step_index} - Fetching MTurk Data")
    step_index = step_index + 1

    class MTurkTaskLinks(HTMLParser):

        def __init__(self):
            super().__init__()
            self.links = set()

        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs)
            if tag == 'a' and attrs.get('id') == 'task-link' and attrs.get('href'):
                self.links.add(attrs['href'].strip())

    # The published MTurk wrapper includes a link to the task and batch.
    mturk_paths = {
        f"/{task_name}/{current_batch_name}{suffix}": current_batch_name
        for current_batch_name in task_batch_names
        for suffix in ('', '/', '/index.html')
    }
    mturk_batches = set(df_acl.loc[df_acl['platform'] == 'mturk', 'batch_name']).intersection(task_batch_names)
    found_mturk_batches = set()
    seen_hit_ids = set()
    seen_assignment_ids = set()
    rows = []

    hit_df = pd.DataFrame(columns=[
        'task_name', 'batch_name',
        "HITId", "HITTypeId", "Title", "Description", "Keywords", "Reward", "CreationTime", "MaxAssignments",
        "RequesterAnnotation", "AssignmentDurationInSeconds", "AutoApprovalDelayInSeconds", "Expiration",
        "NumberOfSimilarHITs", "LifetimeInSeconds", "AssignmentId", "WorkerId", "AssignmentStatus", "AcceptTime",
        "SubmitTime", "AutoApprovalTime", "ApprovalTime", "RejectionTime", "RequesterFeedback", "WorkTimeInSeconds",
        "LifetimeApprovalRate", "Last30DaysApprovalRate", "Last7DaysApprovalRate", "Input.token_input", "Input.token_output"
    ])

    hit_pages = mturk.get_paginator('list_hits')
    assignment_pages = mturk.get_paginator('list_assignments_for_hit')
    with console.status("Downloading MTurk HITs", spinner="aesthetic") as status:
        for page in hit_pages.paginate():
            for item in page['HITs']:
                hit_id = item['HITId']
                if hit_id in seen_hit_ids:
                    continue
                seen_hit_ids.add(hit_id)
                hit_status = item if item.get('Question') else mturk.get_hit(HITId=hit_id)['HIT']
                question_text = hit_status.get('Question')
                if not question_text:
                    continue

                question = Xml.fromstring(question_text)
                html_content = question.findtext('{*}HTMLContent') or ''
                if html_content:
                    parser = MTurkTaskLinks()
                    parser.feed(html_content)
                    parser.close()
                    links = parser.links
                else:
                    external_url = question.findtext('{*}ExternalURL')
                    links = {external_url.strip()} if external_url else set()

                if len(links) != 1:
                    continue
                href = next(iter(links))
                link = urlparse(href)
                if not link.scheme:
                    # Older MTurk wrappers omitted the scheme from CloudFront links.
                    legacy = urlparse('//' + href.lstrip('/'), scheme='https')
                    if legacy.hostname and legacy.hostname.endswith('.cloudfront.net'):
                        link = legacy
                if link.scheme not in ('http', 'https') or not link.hostname:
                    continue
                hit_batch = mturk_paths.get(unquote(link.path))
                if hit_batch is None:
                    continue

                found_mturk_batches.add(hit_batch)
                status.update(f"Downloading approved MTurk assignments for batch [cyan]{hit_batch}[/cyan]")
                hit_fields = {key: value for key, value in hit_status.items()
                              if key not in ('Question', 'QualificationRequirements')}
                hit_fields.update(task_name=task_name, batch_name=hit_batch)

                for line in html_content.splitlines():
                    line = sanitize_string(line)
                    if 'tokenInputtext' in line:
                        hit_fields['Input.token_input'] = line.replace('tokenInputtext', '')
                    if 'tokenOutputonchangeiftokenOutputval' in line:
                        hit_fields['Input.token_output'] = line.replace('tokenOutputonchangeiftokenOutputval', '').split(" ")[0]

                for assignment_page in assignment_pages.paginate(HITId=hit_id, AssignmentStatuses=['Approved']):
                    for assignment in assignment_page['Assignments']:
                        assignment_id = assignment['AssignmentId']
                        if assignment_id in seen_assignment_ids:
                            continue
                        seen_assignment_ids.add(assignment_id)
                        row = {**hit_fields, **{key: value for key, value in assignment.items() if key != 'Answer'}}
                        if assignment.get('Answer'):
                            answer = Xml.fromstring(assignment['Answer']).find('{*}Answer')
                            if answer is not None:
                                row[f"Answer.{answer.findtext('{*}QuestionIdentifier')}"] = answer.findtext('{*}FreeText')
                        rows.append(row)

    missing_mturk_batches = mturk_batches - found_mturk_batches
    if missing_mturk_batches:
        message = f"MTurk HITs not found for batches {', '.join(sorted(missing_mturk_batches))} in task {task_name}"
        if (models_dir / df_mturk_data_path.name).is_file():
            raise RuntimeError(f"{message}. The saved results have been preserved.")
        console.print(f"[yellow]{message}[/yellow]")

    if rows:
        hit_df = pd.concat([hit_df, pd.DataFrame(rows)], ignore_index=True)
    write_result_csv(hit_df, df_mturk_data_path)
    console.print(f"MTurk HITs data serialized at path: [cyan on white]{models_dir / df_mturk_data_path.name}")

if 'prolific' in platforms:

    study_batches = {
        f"{task_name}_{current_batch_name}": current_batch_name for current_batch_name in task_batch_names
    }
    prolific_batches = set(df_acl.loc[df_acl['platform'] == 'prolific', 'batch_name'])
    expected_study_names = {
        study_name for study_name, study_batch_name in study_batches.items() if study_batch_name in prolific_batches
    }

    identifier_columns = ['task_name', 'batch_name', 'study_id', 'submission_id', 'worker_id']

    study_columns = [
        *identifier_columns,
        'worker_ip',
        "workspace_id",
        "project_id",
        "study_date_created",
        "study_date_created_parsed",
        "study_date_published",
        "study_date_published_parsed",
        "study_publish_at",
        "study_name",
        "study_name_internal",
        "study_completion_codes",
        "study_prolific_id_option",
        "study_status",
        "study_type",
        "study_share_id",
        "study_participant_eligible_count",
        "study_participant_pool_total",
        "study_number_of_submissions",
        "study_places_taken",
        "study_places_total_available",
        "study_places_total_cost",
        "study_fees_per_submission",
        "study_fees_percentage",
        "study_fees_percentage_service_margin",
        "study_fees_percentage_vat",
        "study_fees_discount_from_coupon",
        "study_fees_stars_remaining",
        "study_receipt",
        "study_currency_code",
        "study_reward",
        "study_reward_minimum_per_hour",
        "study_reward_average_per_hour",
        "study_reward_average_per_hour_without_adjustment",
        "study_reward_level_below_original_estimate",
        "study_reward_level_below_prolific_min",
        "study_reward_has_had_adjustment",
        "study_time_allowed_maximum",
        "study_time_average_taken",
        "study_time_completion_estimated",
        "study_is_reallocated",
        "study_is_underpaying",
        "study_privacy_notice",
        "study_device_compatibility",
        "study_peripheral_requirements",
        "study_url_external",
        'submission_status',
        'submission_return_requested',
        'submission_completion_code',
        'submission_date_started',
        'submission_date_started_parsed',
        'submission_date_completed',
        'submission_date_completed_parsed',
        'submission_is_complete',
        'submission_time_elapsed_seconds',
        'submission_reward',
        'submission_star_awarded',
        'submission_bonus_payments',
    ]

    demographic_columns = [
        *identifier_columns,
        "workspace_id", "project_id", "study_custom_tncs_accepted",
        'submission_date_started', 'submission_date_started_parsed',
        'submission_date_completed', 'submission_date_completed_parsed',
        'submission_date_reviewed', 'submission_date_reviewed_parsed',
        'submission_date_archived', 'submission_date_archived_parsed',
        'submission_time_elapsed_seconds', 'submission_status', 'submission_completion_code',
        'worker_total_approvals', 'worker_sex', 'worker_age', 'worker_ethnicity_simplified',
        'worker_country_birth', 'worker_country_residence', 'worker_nationality',
        'worker_language', 'worker_languages_fluent', 'worker_student_status',
        'worker_employment_status',
    ]

    # Reuse matching reports when the Prolific API token is unavailable.
    saved_study_path = models_dir / df_prolific_study_data_path.name
    saved_demographic_path = models_dir / df_prolific_demographic_data_path.name
    reuse_prolific_reports = False
    if not prolific_api_token and saved_study_path.is_file() and saved_demographic_path.is_file():
        try:
            saved_study_columns = pd.read_csv(saved_study_path, nrows=0).columns.tolist()
            saved_demographic_columns = pd.read_csv(saved_demographic_path, nrows=0).columns.tolist()
            if saved_study_columns == study_columns and saved_demographic_columns == demographic_columns:
                saved_studies = pd.read_csv(
                    saved_study_path, usecols=['study_name_internal', 'study_id'], dtype=str, keep_default_na=False
                )
                saved_demographics = pd.read_csv(
                    saved_demographic_path, usecols=['study_id'], dtype=str, keep_default_na=False
                )
                saved_study_names = set(saved_studies['study_name_internal'])
                saved_study_ids = set(saved_studies['study_id'])
                reuse_prolific_reports = (
                    expected_study_names <= saved_study_names <= study_batches.keys()
                    and bool(saved_study_ids)
                    and '' not in saved_study_ids
                    and saved_study_ids == set(saved_demographics['study_id'])
                )
            else:
                console.print("[yellow]Saved Prolific reports use a different CSV schema.[/yellow]")
        except ValueError:
            console.print("[yellow]Could not check the saved Prolific reports.[/yellow]")

    console.rule(f"{step_index} - Fetching Prolific Study Data")
    step_index = step_index + 1

    if not reuse_prolific_reports:

        if not prolific_api_token:
            raise RuntimeError("Set prolific_api_token to fetch the Prolific reports for the selected batches.")

        prolific_headers = {'Authorization': f"Token {prolific_api_token}"}
        response = requests.get("https://api.prolific.com/api/v1/studies/", headers=prolific_headers)
        response.raise_for_status()
        study_list = []
        seen_study_ids = set()
        skipped_study_dupes = 0
        for study_data in response.json()['results']:
            if study_data.get('internal_name') not in study_batches:
                continue
            study_id = study_data['id']
            if study_id in seen_study_ids:
                skipped_study_dupes += 1
                continue
            seen_study_ids.add(study_id)
            study_list.append(study_data)

        missing_study_names = expected_study_names - {study_data['internal_name'] for study_data in study_list}
        if missing_study_names:
            message = f"Prolific studies not found: {', '.join(sorted(missing_study_names))}"
            if saved_study_path.is_file() or saved_demographic_path.is_file():
                raise RuntimeError(f"{message}. The saved results have been preserved.")
            console.print(f"[yellow]{message}[/yellow]")

        df_prolific_study_data = pd.DataFrame(columns=study_columns)

        study_counter = 0
        submissions_counter = 0

        seen_submission_ids = set()
        skipped_submission_dupes = 0

        for study_current in study_list:

            console.print(f"Processing study [cyan]{study_current['internal_name']}")

            study_counter += 1

            if int(study_current['number_of_submissions']) > 0:

                response = requests.get(
                    f"https://api.prolific.com/api/v1/studies/{study_current['id']}/",
                    headers=prolific_headers
                )
                response.raise_for_status()
                study_current_add = response.json()
                study_batch_name = study_batches[study_current['internal_name']]
                fees_per_submission = study_current_add.get('fees_per_submission')
                minimum_reward_per_hour = study_current_add.get(
                    'minimum_reward_per_hour', study_current.get('minimum_reward_per_hour')
                )
                completion_codes = study_current_add.get('completion_codes')
                if completion_codes is None and study_current_add.get('completion_code'):
                    completion_codes = [{'code': study_current_add['completion_code']}]
                study_completion_codes = json.dumps(completion_codes, ensure_ascii=False) if completion_codes is not None else np.nan

                submissions_list = []
                submission_ids = set()
                total_submissions = None
                page_count = 0
                max_pages = 100
                next_url = f"https://api.prolific.com/api/v1/studies/{study_current['id']}/submissions/"
                seen_urls = set()

                with tqdm(total=None, desc="Downloading submissions", unit=" page") as pbar:
                    while next_url and page_count < max_pages:
                        if next_url in seen_urls:
                            pbar.set_postfix_str("repeated next_url, stopping")
                            break
                        seen_urls.add(next_url)

                        response = requests.get(next_url, headers=prolific_headers)
                        if response.status_code != 200:
                            raise Exception(f"Request failed with status {response.status_code}")

                        submissions_list_response = response.json()
                        page_submissions = submissions_list_response['results']
                        submissions_list.extend(page_submissions)
                        submission_ids.update(submission['id'] for submission in page_submissions if submission.get('id'))
                        reported_count = (submissions_list_response.get('meta') or {}).get('count')
                        if type(reported_count) is int and reported_count >= 0:
                            total_submissions = reported_count

                        page_count += 1
                        pbar.update(1)

                        pbar.set_postfix({"page": page_count, "offset": next_url.split("offset=")[-1] if "offset=" in next_url else ""})
                        # Prolific can return a next link even when the response contains every submission.
                        next_link = (submissions_list_response.get('_links') or {}).get('next')
                        next_url = next_link.get('href') if next_link else None
                        if len(submission_ids) == total_submissions:
                            next_url = None

                if next_url or (total_submissions is not None and len(submission_ids) != total_submissions):
                    raise RuntimeError(
                        f"Prolific submissions download incomplete for study {study_current['id']} after {page_count} pages. "
                        "The saved results have been preserved."
                    )

                for submission_current in tqdm(submissions_list, desc="Processing submissions", unit=" record"):

                    submission_id = submission_current.get('id', None)
                    if submission_id is None or submission_id in seen_submission_ids:
                        skipped_submission_dupes += 1
                        continue
                    seen_submission_ids.add(submission_id)

                    submissions_counter += 1

                    row = {
                        "task_name": task_name,
                        "batch_name": study_batch_name,
                        "study_id": study_current['id'],
                        "submission_id": submission_id,
                        "worker_id": submission_current.get('participant_id', np.nan),
                        "workspace_id": study_current_add.get('workspace', np.nan),
                        "project_id": study_current_add.get('project', np.nan),
                        "study_date_created": study_current.get('date_created', np.nan),
                        "study_date_created_parsed": find_date_string(study_current.get('date_created')) if study_current.get('date_created') else np.nan,
                        "study_date_published": study_current_add.get('published_at', np.nan),
                        "study_date_published_parsed": find_date_string(study_current_add.get('published_at')) if study_current_add.get('published_at') else np.nan,
                        "study_name": study_current.get('name', np.nan),
                        "study_name_internal": study_current.get('internal_name', np.nan),
                        "study_completion_codes": study_completion_codes,
                        "study_prolific_id_option": study_current_add.get('prolific_id_option', np.nan),
                        "study_status": study_current.get('status', np.nan),
                        "study_type": study_current.get('study_type', np.nan),
                        "study_share_id": study_current_add.get('share_id', np.nan),
                        "study_participant_eligible_count": int(study_current_add.get('eligible_participant_count', 0)),
                        "study_participant_pool_total": int(study_current_add.get('total_participant_pool', 0)),
                        "study_number_of_submissions": int(study_current.get('number_of_submissions', 0)),
                        "study_places_taken": int(study_current.get('places_taken', 0)),
                        "study_places_total_available": int(study_current.get('total_available_places', 0)),
                        "study_places_total_cost": float(study_current.get('total_cost', 0.0)),
                        "study_fees_per_submission": float(fees_per_submission) if fees_per_submission is not None else np.nan,
                        "study_fees_percentage": float(study_current_add.get('fees_percentage', 0.0)),
                        "study_fees_percentage_service_margin": float(study_current_add.get('service_margin_percentage', 0.0)),
                        "study_fees_percentage_vat": float(study_current_add.get('vat_percentage', 0.0)),
                        "study_fees_discount_from_coupon": float(study_current_add.get('discount_from_coupons', 0.0)),
                        "study_fees_stars_remaining": float(study_current_add.get('stars_remaining', np.nan)),
                        "study_receipt": float(study_current_add.get('receipt')) if study_current_add.get('receipt') else np.nan,
                        "study_currency_code": study_current_add.get('currency_code', np.nan),
                        "study_reward": float(study_current.get('reward', 0.0)),
                        "study_reward_minimum_per_hour": float(minimum_reward_per_hour) if minimum_reward_per_hour is not None else np.nan,
                        "study_reward_average_per_hour": float(study_current_add.get('average_reward_per_hour', 0.0)),
                        "study_reward_average_per_hour_without_adjustment": float(study_current_add.get('average_reward_per_hour_without_adjustment', 0.0)),
                        "study_reward_has_had_adjustment": study_current_add.get('has_had_adjustment', np.nan),
                        "study_reward_level_below_original_estimate": study_current.get('reward_level', {}).get('below_original_estimate', np.nan),
                        "study_reward_level_below_prolific_min": study_current.get('reward_level', {}).get('below_prolific_min', np.nan),
                        "study_time_allowed_maximum": float(study_current_add.get('maximum_allowed_time', 0.0)),
                        "study_time_average_taken": float(study_current_add.get('average_time_taken', 0.0)),
                        "study_time_completion_estimated": float(study_current_add.get('estimated_completion_time', 0.0)),
                        "study_is_reallocated": study_current.get('is_reallocated', np.nan),
                        "study_is_underpaying": study_current.get('is_underpaying', np.nan),
                        "study_privacy_notice": study_current.get('privacy_notice', np.nan),
                        "study_publish_at": study_current.get('publish_at', np.nan),
                        "study_device_compatibility": ':::'.join(study_current_add.get('device_compatibility', [])),
                        "study_peripheral_requirements": ':::'.join(study_current_add.get('peripheral_requirements', [])) if study_current_add.get('peripheral_requirements') else np.nan,
                        "study_url_external": study_current_add.get('external_study_url', np.nan),
                        "worker_ip": submission_current.get('ip', np.nan),
                        "submission_status": submission_current.get('status', np.nan),
                        "submission_return_requested": submission_current.get('return_requested', np.nan),
                        "submission_completion_code": submission_current.get('study_code', np.nan),
                        "submission_date_started": submission_current.get('started_at', np.nan),
                        "submission_date_started_parsed": find_date_string(submission_current.get('started_at')) if submission_current.get('started_at') else np.nan,
                        "submission_date_completed": submission_current.get('completed_at', np.nan),
                        "submission_date_completed_parsed": find_date_string(submission_current.get('completed_at')) if submission_current.get('completed_at') else np.nan,
                        "submission_is_complete": submission_current.get('is_complete', np.nan),
                        "submission_time_elapsed_seconds": int(submission_current.get('time_taken', 0)) if submission_current.get('time_taken') else np.nan,
                        "submission_reward": float(submission_current.get('reward', np.nan)),
                        "submission_star_awarded": float(submission_current.get('star_awarded', np.nan)),
                        "submission_bonus_payments": ':::'.join(map(str, submission_current.get('bonus_payments') or []))
                    }

                    df_prolific_study_data.loc[len(df_prolific_study_data)] = row

        console.print(f"Skipped [red]{skipped_study_dupes}[/red] duplicate studies based on ID.")
        console.print(f"Skipped [red]{skipped_submission_dupes}[/red] duplicate submissions based on ID.")

        console.print(f"Study found for the current task: [green]{study_counter}[/green]")
        console.print(f"Submissions found for the current task: [green]{submissions_counter}[/green]")
        console.print(f"Dataframe shape: {df_prolific_study_data.shape}")
        if df_prolific_study_data.shape[0] > 0:
            write_result_csv(df_prolific_study_data, df_prolific_study_data_path)
            console.print(f"Prolific study dataframe serialized at path: [cyan on black]{models_dir / Path(df_prolific_study_data_path).name}")
        else:
            console.print(f"Dataframe study shape: {df_prolific_study_data.shape}")
            console.print(f"Prolific dataframe [yellow]empty[/yellow], dataframe not serialized.")

    else:

        console.print(f"Reusing the Prolific study report at path: [cyan on black]{saved_study_path}")
        reused_reports.append(saved_study_path)

    if not reuse_prolific_reports:

        console.rule(f"{step_index} - Fetching Prolific Demographic Data")
        step_index += 1

        df_prolific_demo_data = pd.DataFrame(columns=demographic_columns)

        def prolific_fluent_language_values(study_filters):
            values = set()
            for study_filter in study_filters:
                if study_filter.get('filter_id') == 'fluent_languages':
                    values.update(study_filter['selected_values'])
                elif study_filter.get('selected_filters'):
                    values.update(prolific_fluent_language_values(study_filter['selected_filters']))
            return values

        for study_current in study_list:
            study_url = f"https://api.prolific.com/api/v1/studies/{study_current['id']}/"
            response = requests.get(study_url, headers=prolific_headers)
            response.raise_for_status()
            study_current_add = response.json()
            study_batch_name = study_batches[study_current['internal_name']]

            console.print(f"Processing study [cyan]{study_current['internal_name']}")

            with requests.Session() as session:
                # Prolific limits new filter combinations, so reuse the latest export selection.
                response = session.get(f"{study_url}demographic-export-history/", headers=prolific_headers)
                response.raise_for_status()
                export_history = response.json()
                export_filters = export_history['filters']
                if export_history['count'] == 0:
                    fluent_language_values = prolific_fluent_language_values(study_current_add.get('filters') or [])
                    if fluent_language_values:
                        export_filters = [{
                            'filter_id': 'fluent_languages',
                            'selected_values': sorted(fluent_language_values),
                        }]

                response = session.post(
                    f"{study_url}demographic-export/", headers=prolific_headers,
                    json={'filters': export_filters, 'include_filter_id_columns': bool(export_filters)}
                )
                response.raise_for_status()

                content_type = response.headers.get('Content-Type', '').split(';', 1)[0].strip().lower()
                decoded_content = response.json() if content_type == 'application/json' else response.content.decode('utf-8')
                if not isinstance(decoded_content, str):
                    raise ValueError(f"Invalid demographic export for Prolific study {study_current['id']}.")

                reader = csv.reader(StringIO(decoded_content.lstrip('\ufeff'), newline=''), delimiter=',', strict=True)
                demo_list = [row for row in reader if row]
                if not demo_list or not {'Submission id', 'Participant id'}.issubset(demo_list[0]):
                    raise ValueError(f"Missing demographic CSV headers for Prolific study {study_current['id']}.")

                if len(demo_list) > 1:
                    df_demo_raw = pd.DataFrame(demo_list[1:], columns=demo_list[0])

                    for _, row_raw in tqdm(df_demo_raw.iterrows(), total=len(df_demo_raw), desc=f"Downloading demographics", unit=" row"):
                        languages_fluent = row_raw.get('fluent_languages') or row_raw.get('Fluent languages')
                        row = {
                            "task_name": task_name,
                            "batch_name": study_batch_name,
                            "study_id": study_current['id'],
                            "submission_id": row_raw.get('Submission id', np.nan),
                            "worker_id": row_raw.get('Participant id', np.nan),
                            "workspace_id": study_current_add.get('workspace', np.nan),
                            "project_id": study_current_add.get('project', np.nan),
                            "study_custom_tncs_accepted": row_raw.get('Custom study tncs accepted at', np.nan),
                            'submission_date_started': row_raw.get('Started at', np.nan),
                            'submission_date_started_parsed': find_date_string(row_raw.get('Started at'), seconds=True) if row_raw.get('Started at') else np.nan,
                            'submission_date_completed': row_raw.get('Completed at', np.nan),
                            'submission_date_completed_parsed': find_date_string(row_raw.get('Completed at'), seconds=True) if row_raw.get('Completed at') else np.nan,
                            'submission_date_reviewed': row_raw.get('Reviewed at', np.nan),
                            'submission_date_reviewed_parsed': find_date_string(row_raw.get('Reviewed at'), seconds=True) if row_raw.get('Reviewed at') else np.nan,
                            'submission_date_archived': row_raw.get('Archived at', np.nan),
                            'submission_date_archived_parsed': find_date_string(row_raw.get('Archived at'), seconds=True) if row_raw.get('Archived at') else np.nan,
                            'submission_time_elapsed_seconds': float(row_raw.get('Time taken')) if row_raw.get('Time taken', '') else np.nan,
                            'submission_status': row_raw.get('Status', np.nan),
                            'submission_completion_code': row_raw.get('Completion code', np.nan),
                            'worker_total_approvals': row_raw.get('Total approvals', np.nan),
                            'worker_sex': row_raw.get('Sex', np.nan),
                            'worker_age': row_raw.get('Age', np.nan),
                            'worker_ethnicity_simplified': row_raw.get('Ethnicity simplified', np.nan),
                            'worker_country_birth': row_raw.get('Country of birth', np.nan),
                            'worker_country_residence': row_raw.get('Current country of residence') or row_raw.get('Country of residence', np.nan),
                            'worker_nationality': row_raw.get('Nationality', np.nan),
                            'worker_language': row_raw.get('First language') or row_raw.get('Language', np.nan),
                            'worker_languages_fluent': ":::".join(languages_fluent.split(", ")) if languages_fluent else np.nan,
                            'worker_student_status': row_raw.get('Student status', np.nan),
                            'worker_employment_status': row_raw.get('Employment status', np.nan),
                        }
                        df_prolific_demo_data = pd.concat([df_prolific_demo_data, pd.DataFrame([row])], ignore_index=True)

        if df_prolific_demo_data.shape[0] > 0:
            write_result_csv(df_prolific_demo_data, df_prolific_demographic_data_path)
            console.print(f"Prolific demographic dataframe serialized at path: [cyan on black]{models_dir / Path(df_prolific_demographic_data_path).name}")
        else:
            console.print(f"Dataframe shape: {df_prolific_demo_data.shape}")
            console.print(f"Prolific demographic dataframe [yellow]empty[/yellow], dataframe not serialized.")
        if (
            (saved_study_path.is_file() and not df_prolific_study_data_path.is_file())
            or (saved_demographic_path.is_file() and not df_prolific_demographic_data_path.is_file())
        ):
            raise RuntimeError("The Prolific reports for the selected batches are incomplete. The saved results have been preserved.")

    else:
        console.print(f"Reusing the Prolific demographic report at path: [cyan on black]{saved_demographic_path}")
        reused_reports.append(saved_demographic_path)

console.rule(f"{step_index} - Building [cyan on white]workers_ip_addresses[/cyan on white] Dataframe")
step_index = step_index + 1

if not df_acl.empty:

    df_ip = pd.DataFrame()

    for index, acl_record in tqdm(df_acl.iterrows(), total=df_acl.shape[0]):

        worker_id = acl_record['worker_id']
        sequence_key = f"{acl_record['worker_id']}-{acl_record['ip_address']}-{acl_record['unit_id']}"
        worker_snapshot = find_snapshot_for_record(acl_record, include_empty=True)

        if worker_snapshot is not None:

            worker_paid = acl_record['paid']
            task = worker_snapshot['task']
            checks = worker_snapshot['checks']
            ip_data = worker_snapshot['ip']

            ip_info = ip_data['info']
            ip_serialization = ip_data['serialization']

            for ip_address, ip_info_details in ip_info.items():

                for ip_batch, batch_data in ip_info_details.items():

                    row = {
                        'worker_id': worker_id,
                        'paid': worker_paid,
                        'task_name': task['task_name'],
                        'batch_name': ip_batch,
                        'unit_id': task['unit_id'],
                        'ip_address': ip_address,
                        'time_submit': batch_data['time_submit'],
                        'time_submit_parsed': batch_data['time_submit_parsed'],
                    }

                    ip_properties = ip_serialization[ip_address]
                    for property, value in ip_properties.items():
                        if property == 'location_languages':
                            for index_lang, location_language_data in enumerate(value):
                                for lang_property, lang_value in location_language_data.items():
                                    row[f"{lang_property}_{index_lang}"] = lang_value
                        else:
                            row[property] = value
                    df_ip = pd.concat([df_ip, pd.DataFrame([row])])

    if len(df_ip) > 0:
        df_ip = df_ip.sort_values(by=['worker_id', 'batch_name', 'time_submit_parsed'])
        write_result_csv(df_ip, df_ip_path)
        console.print(f"Dataframe shape: {df_ip.shape}")
        console.print(f"Workers IP addresses dataframe serialized at path: [cyan on white]{models_dir / Path(df_ip_path).name}")


console.rule(f"{step_index} - Building [cyan on white]workers_user_agents[/cyan on white] Dataframe")
step_index = step_index + 1

if not df_acl.empty:

    df_ua = pd.DataFrame()

    for index, acl_record in tqdm(df_acl.iterrows(), total=df_acl.shape[0]):

        worker_id = acl_record['worker_id']
        worker_snapshot = find_snapshot_for_record(acl_record, include_empty=True)

        if worker_snapshot is not None:

            worker_paid = acl_record['paid']
            task = worker_snapshot['task']
            checks = worker_snapshot['checks']
            ua_data = worker_snapshot['uag']

            ua_info = ua_data['info']
            ua_serialization = ua_data['serialization']

            for user_agent, user_agent_details in ua_info.items():

                for ua_batch, batch_data in user_agent_details.items():

                    row = {
                        'worker_id': worker_id,
                        'paid': worker_paid,
                        'task_name': task['task_name'] if 'task_name' in task else task['task_id'],
                        'batch_name': ua_batch,
                        'unit_id': task['unit_id'],
                        'user_agent': user_agent,
                        'time_submit': batch_data['time_submit'],
                        'time_submit_parsed': batch_data['time_submit_parsed'],
                    }

                    ua_properties = ua_serialization[user_agent]
                    for property, value in ua_properties.items():
                        row[property] = value
                    df_ua = pd.concat([df_ua, pd.DataFrame([row])], ignore_index=True)

    if len(df_ua) > 0:
        df_ua = df_ua.sort_values(by=['worker_id', 'batch_name', 'time_submit_parsed'])
        write_result_csv(df_ua, df_uag_path)
        console.print(f"Dataframe shape: {df_ua.shape}")
        console.print(f"Workers user agents dataframe serialized at path: [cyan on white]{models_dir / Path(df_uag_path).name}")


console.rule(f"{step_index} - Building [cyan on white]workers_comments[/cyan on white] dataframe")
step_index = step_index + 1


def load_comment_col_names():
    columns = []

    columns.append("worker_id")
    columns.append("paid")
    columns.append("task_name")
    columns.append("batch_name")
    columns.append("unit_id")
    columns.append("time_submit")
    columns.append("time_submit_parsed")
    columns.append("try_current")
    columns.append("sequence_number")
    columns.append("text")

    return columns


if not df_acl.empty:

    df_comm = pd.DataFrame(columns=load_comment_col_names())

    for index, acl_record in tqdm(df_acl.iterrows(), total=df_acl.shape[0]):

        worker_id = acl_record['worker_id']
        worker_snapshot = find_snapshot_for_record(acl_record, include_empty=True)

        if worker_snapshot is not None:

            worker_paid = acl_record['paid']
            checks = worker_snapshot['checks']
            task = worker_snapshot['task']
            task_name = task['task_name']
            batch_name = task['batch_name']
            unit_id = task['unit_id']

            row = {
                'worker_id': worker_id,
                'paid': worker_paid,
                'task_name': task_name,
                'batch_name': batch_name,
                'unit_id': unit_id
            }

            if 'comments' in worker_snapshot:

                comments = worker_snapshot['comments']

                for comment in comments:

                    if len(comment['serialization']['comment']) > 0:
                        row['try_current'] = comment['serialization']['info']['try']
                        row['time_submit'] = comment['time_submit']
                        row['time_submit_parsed'] = find_date_string(row['time_submit'])
                        row['sequence_number'] = int(comment['serialization']['info']['sequence'])
                        row['text'] = sanitize_string(comment['serialization']['comment'])
                        df_comm = pd.concat([df_comm, pd.DataFrame([row])], ignore_index=True)

    if df_comm.shape[0] > 0:
        df_comm = df_comm.sort_values(by='time_submit_parsed')
        empty_cols = [col for col in df_comm.columns if col != 'paid' and df_comm[col].isnull().all()]
        if len(empty_cols) > 0:
            console.print(f"Dropping unused columns: [yellow]{', '.join(empty_cols)}")
        df_comm = df_comm.drop(empty_cols, axis=1)
        df_comm["paid"] = df_comm["paid"].replace({0.0: False, 1.0: True}).astype("boolean")
        write_result_csv(df_comm, df_comm_path)
        console.print(f"Dataframe shape: {df_comm.shape}")
        console.print(f"Workers comments dataframe serialized at path: [cyan on white]{models_dir / Path(df_comm_path).name}")
    else:
        console.print(f"Dataframe shape: {df_comm.shape}")
        console.print(f"Workers comments dataframe [yellow]empty[/yellow], dataframe not serialized.")


console.rule(f"{step_index} - Building [cyan on white]workers_questionnaire[/cyan on white] dataframe")
step_index = step_index + 1


def saved_elapsed_seconds(serialization):
    try:
        elapsed = float(serialization.get('timestamps_elapsed'))
    except (TypeError, ValueError, OverflowError):
        elapsed = np.nan
    if np.isfinite(elapsed):
        return round(elapsed, 2)

    # Rebuild the total from completed visits when older records omit it.
    durations = []
    starts = serialization.get('timestamps_start') or []
    ends = serialization.get('timestamps_end') or []
    for start, end in zip(starts, ends):
        try:
            duration = float(end) - float(start)
        except (TypeError, ValueError, OverflowError):
            continue
        if np.isfinite(duration) and duration >= 0:
            durations.append(duration)
    return round(sum(durations), 2) if durations else np.nan


def questionnaire_record_order(record):
    sequence = record['serialization']['info'].get('sequence')
    try:
        sequence = int(sequence)
    except (TypeError, ValueError, OverflowError):
        sequence = 0
    return sequence, find_date_string(record['time_submit']) or ''


def load_quest_col_names(questionnaires):
    columns = []

    columns.append("worker_id")
    columns.append("paid")
    columns.append("task_name")
    columns.append("batch_name")
    columns.append("unit_id")
    columns.append("try_current")
    columns.append("action")
    columns.append("time_submit")
    columns.append("time_submit_parsed")

    for questionnaire in questionnaires:
        for attribute, value in questionnaire.items():
            if type(value) != list:
                column_name = f"questionnaire_{attribute}"
                if column_name not in columns:
                    columns.append(column_name)
    columns.append(f"questionnaire_time_elapsed")
    columns.append(f"questionnaire_accesses")
    for questionnaire in questionnaires:
        for question in questionnaire['questions']:
            if 'dropped' in question:
                if not question['dropped']:
                    for attribute, value in question.items():
                        if type(value) != list:
                            column_name = f"question_attribute_{attribute}"
                            if column_name not in columns:
                                columns.append(column_name)
            else:
                for attribute, value in question.items():
                    if type(value) != list:
                        column_name = f"question_attribute_{attribute}"
                        if column_name not in columns:
                            columns.append(column_name)
        columns.append(f"question_answers_values")
        columns.append(f"question_answers_labels")
        columns.append(f"question_answer_value")
        columns.append(f"question_answer_text")
        columns.append(f"question_answer_free_text")
        if questionnaire['type'] == 'likert':
            columns.append(f"question_answer_mapping_index")
            columns.append(f"question_answer_mapping_key")
            columns.append(f"question_answer_mapping_label")
            columns.append(f"question_answer_mapping_value")

    return columns


def read_questionnaire_export_config(batch_name, filename):
    path = task_config_dir / batch_name / filename
    try:
        return read_json(path)
    except (OSError, ValueError) as error:
        console.print(f"Could not read {path}: {error}", style="yellow", markup=False)
        return {}


def load_batch_questionnaires(batch_name):
    questionnaires = read_questionnaire_export_config(batch_name, filename_questionnaires_config)
    if not isinstance(questionnaires, list):
        return {}

    # The file stores questionnaire positions and Likert scales in generator format.
    return {
        index: {
            **questionnaire,
            'index': index,
            'position': questionnaire.get('position') or 'start',
            'allow_back': questionnaire.get('allow_back') or False,
            'questions': questionnaire.get('questions') or questionnaire.get('children') or [],
            'mappings': [
                {**mapping, 'index': mapping_index}
                for mapping_index, mapping in enumerate(questionnaire.get('mapping') or [])
            ],
        }
        for index, questionnaire in enumerate(questionnaires)
        if isinstance(questionnaire, dict) and questionnaire.get('type')
    }


def add_questionnaire_columns(dataframe, questionnaires):
    for column in load_quest_col_names(questionnaires):
        if column not in dataframe:
            # Keep integer answers and codes intact when some questions are unanswered.
            if column in ('question_answer_value', 'question_answer_mapping_value'):
                dataframe[column] = pd.Series(index=dataframe.index, dtype=object)
            else:
                dataframe[column] = np.nan


def questionnaire_option_label(options, value):
    if isinstance(value, bool) or (isinstance(value, float) and not value.is_integer()):
        return ''
    try:
        index = int(value)
    except (TypeError, ValueError, OverflowError):
        return ''
    return options[index] if 0 <= index < len(options) else ''


def parse_answers(row, questionnaire, question, answers, conversational=False):
    question_name = question.get('nameFull') or question['name']
    answer_key = f"{question_name}_answer"
    # Older standard questionnaires stored the option index under the question name.
    legacy_choice = (
        questionnaire['type'] == 'standard' and question.get('type') is None
        and bool(question.get('name')) and isinstance(question.get('answers'), list)
        and len(question['answers']) > 0
    )
    if legacy_choice and answer_key not in answers:
        answer_key = question['name']
    if conversational and answer_key not in answers:
        # The chat saves answers under the question's short name.
        answer_key = f"{question.get('name') or question_name}_answer"

    # Older CRT forms saved the number under the question name.
    if questionnaire['type'] == 'crt' and answer_key not in answers and question.get('name'):
        answer_key = question['name']

    free_text_key = f"{question_name}_free_text"
    # Visible unanswered controls still have a key in the saved form.
    if answer_key not in answers and free_text_key not in answers:
        return None

    answer_value = answers.get(answer_key)
    selection_map = isinstance(answer_value, dict)
    if selection_map:
        answer_value = ';'.join(option for option, selected in answer_value.items() if selected)
    answer_free_text = answers.get(free_text_key)

    options = [str(label) if label is not None else '' for label in (question.get('answers') or [])]
    for attribute, value in question.items():
        if attribute == 'answers':
            row['question_answers_values'] = ':::'.join(str(index) for index in range(len(options)))
            row['question_answers_labels'] = ':::'.join(options)
        if type(value) is not list:
            row[f"question_attribute_{attribute}"] = value

    row[f"question_answer_value"] = answer_value
    row[f"question_answer_free_text"] = answer_free_text
    row["question_answer_text"] = None

    if questionnaire['type'] == 'standard':
        question_type = question.get('type')
        # A previous chat answer or a dropdown can contain a label that looks like an index.
        saves_label = not selection_map and (conversational or question_type == 'dropdown')
        if saves_label and isinstance(answer_value, str) and answer_value in options:
            row["question_answer_text"] = answer_value
            return row
        if (question_type == 'mcq' or legacy_choice) and answer_value is not None:
            row["question_answer_text"] = questionnaire_option_label(options, answer_value)
        if question_type == 'list' and answer_value is not None:
            # Keep each label aligned with its saved index, even if an option is missing.
            selected = answer_value.split(';') if isinstance(answer_value, str) else [answer_value]
            labels = [questionnaire_option_label(options, option) for option in selected]
            row["question_answer_text"] = ';'.join(labels) if any(labels) else ''

    elif questionnaire['type'] == 'likert' and answer_value not in (None, ''):
        mappings = questionnaire.get('mappings') or []
        mapping = next((item for item in mappings if item.get('value') == answer_value), None)
        if mapping is None and isinstance(answer_value, str):
            # Older radio buttons saved numeric scores as strings.
            mapping = next((
                item for item in mappings
                if type(item.get('value')) in (int, float) and str(item['value']) == answer_value
            ), None)
        if mapping is not None:
            row["question_answer_mapping_index"] = mapping['index']
            row["question_answer_mapping_key"] = mapping.get('key')
            row["question_answer_mapping_label"] = mapping['label']
            row["question_answer_mapping_value"] = mapping['value']

    return row


if not df_acl.empty:

    df_quest = pd.DataFrame()
    batch_questionnaires = {}
    batch_modalities = {}
    missing_questionnaires = set()
    seen_questionnaire_attempts = set()

    for index, acl_record in tqdm(df_acl.iterrows(), total=df_acl.shape[0]):

        worker_id = acl_record['worker_id']
        worker_snapshot = find_snapshot_for_record(acl_record, include_empty=True)

        if worker_snapshot is not None:

            worker_paid = acl_record['paid']
            task = worker_snapshot['task']
            questionnaires = worker_snapshot.get('questionnaires') or []
            # The first row per questionnaire and attempt comes from the latest save.
            questionnaires_answers = sorted(worker_snapshot['questionnaires_answers'], key=questionnaire_record_order, reverse=True)
            modality = (task.get('settings') or {}).get('modality')

            task_name = task['task_name']
            batch_name = task['batch_name']
            unit_id = task['unit_id']

            add_questionnaire_columns(df_quest, questionnaires)

            if len(questionnaires_answers) > 0:

                for questionnaire_data in questionnaires_answers:

                    row = {}
                    row['worker_id'] = worker_id
                    row['paid'] = worker_paid
                    row['task_name'] = task_name
                    row['batch_name'] = batch_name
                    row['unit_id'] = unit_id
                    row['time_submit'] = questionnaire_data['time_submit']
                    row['time_submit_parsed'] = find_date_string(row['time_submit'])

                    serialization = questionnaire_data['serialization']
                    info = serialization['info']
                    questionnaire_index = info['index']
                    questionnaire_attempt = (worker_id, task_name, batch_name, unit_id, info['try'], questionnaire_index)
                    if questionnaire_attempt in seen_questionnaire_attempts:
                        continue
                    # An older save must not reintroduce answers removed from the latest one.
                    seen_questionnaire_attempts.add(questionnaire_attempt)

                    conversational = modality == 'conversational'
                    questionnaire = questionnaires[questionnaire_index] if 0 <= questionnaire_index < len(questionnaires) else None
                    if not questionnaire:
                        if batch_name not in batch_questionnaires:
                            batch_questionnaires[batch_name] = load_batch_questionnaires(batch_name)
                        questionnaire = batch_questionnaires[batch_name].get(questionnaire_index)
                        if not questionnaire:
                            missing_questionnaire = (task_name, batch_name, questionnaire_index)
                            if missing_questionnaire not in missing_questionnaires:
                                console.print(
                                    f"Missing questionnaire configuration for {task_name}/{batch_name} "
                                    f"(questionnaire {questionnaire_index + 1}). Skipping its saved answers.",
                                    style="yellow", markup=False,
                                )
                                missing_questionnaires.add(missing_questionnaire)
                            continue

                        add_questionnaire_columns(df_quest, [questionnaire])
                        if modality is None:
                            if batch_name not in batch_modalities:
                                settings = read_questionnaire_export_config(batch_name, filename_task_settings_config)
                                batch_modalities[batch_name] = settings.get('modality') if isinstance(settings, dict) else None
                            conversational = batch_modalities[batch_name] == 'conversational'

                    # Older saves kept the questions only in the task configuration.
                    questions = serialization.get('questions', questionnaire['questions'])
                    current_answers = serialization.get('answers') or {}

                    row['action'] = info['action']
                    row['try_current'] = info['try']
                    for attribute, value in questionnaire.items():
                        if type(value) != list:
                            row[f"questionnaire_{attribute}"] = value
                    row["questionnaire_time_elapsed"] = saved_elapsed_seconds(serialization)
                    row["questionnaire_accesses"] = serialization["accesses"]

                    for question in questions:
                        if question.get('dropped'):
                            continue
                        question_row = parse_answers(row.copy(), questionnaire, question, current_answers, conversational=conversational)
                        if question_row is not None:
                            df_quest = pd.concat([df_quest, pd.DataFrame([question_row])], ignore_index=True)

    if df_quest.shape[0] > 0:
        df_quest = df_quest.sort_values(by=['worker_id', 'time_submit_parsed'])
        empty_cols = [col for col in df_quest.columns if col != 'paid' and df_quest[col].isnull().all()]
        df_quest = df_quest.drop(empty_cols, axis=1)
        df_quest["paid"] = df_quest["paid"].replace({0.0: False, 1.0: True}).astype("boolean")
        df_quest["try_current"] = df_quest["try_current"].astype(int)
        for column in ('questionnaire_allow_back', 'question_attribute_required'):
            if column in df_quest:
                # Missing values in older rows can make pandas store booleans as 0.0 or 1.0.
                df_quest[column] = df_quest[column].replace({0.0: False, 1.0: True}).astype('boolean')
        if 'question_attribute_freeText' in df_quest:
            df_quest["question_attribute_freeText"] = df_quest["question_attribute_freeText"].replace({0.0: False, 1.0: True})
            df_quest["question_attribute_freeText"] = df_quest["question_attribute_freeText"].astype(bool)
        if 'question_attribute_dropped' in df_quest:
            df_quest["question_attribute_dropped"] = df_quest["question_attribute_dropped"].replace({0.0: False, 1.0: True})
            df_quest["question_attribute_dropped"] = df_quest["question_attribute_dropped"].astype(bool)
        if 'question_attribute_showDetail' in df_quest:
            df_quest["question_attribute_showDetail"] = df_quest["question_attribute_showDetail"].replace({0.0: False, 1.0: True})
            df_quest["question_attribute_showDetail"] = df_quest["question_attribute_showDetail"].astype(bool)
    if seen_questionnaire_attempts:
        write_result_csv(df_quest, df_quest_path)
        console.print(f"Dataframe shape: {df_quest.shape}")
        console.print(f"Workers questionnaire dataframe serialized at path: [cyan on white]{models_dir / Path(df_quest_path).name}")
    else:
        console.print(f"Dataframe shape: {df_quest.shape}")
        console.print(f"Workers questionnaire dataframe [yellow]empty[/yellow], dataframe not serialized.")


console.rule(f"{step_index} - Building [cyan on white]workers_documents[/cyan on white] dataframe")
step_index = step_index + 1

df_docs = pd.DataFrame(columns=['batch_name'])


def load_elem_col_names(documents):
    columns = []

    for document in documents:
        current_attributes = document.keys()
        for current_attribute in current_attributes:
            if f"{current_attribute}" not in columns and current_attribute != "id" and current_attribute != "index" and current_attribute != "params":
                columns.append(current_attribute)
            if current_attribute == "id":
                columns.append(f"document_{current_attribute}")
        for current_attribute in current_attributes:
            if current_attribute == "params":
                for current_parameter, current_parameter_value in document[current_attribute].items():
                    if (current_parameter == "check_gold"):
                        for check_gold_parameter in current_parameter_value.keys():
                            if f"{current_parameter}_{check_gold_parameter}" not in columns:
                                columns.append(f"{current_parameter}_{check_gold_parameter}")
                    else:
                        if f"{current_parameter}" not in columns:
                            columns.append(f"{current_parameter}")

    columns.append("unit_ids")
    columns.append("worker_ids")

    return columns


if not df_acl.empty:

    for index, acl_record in tqdm(df_acl.iterrows(), total=df_acl.shape[0]):

        worker_id = acl_record['worker_id']
        worker_snapshot = find_snapshot_for_record(acl_record, include_empty=True)

        if worker_snapshot is not None:

            batch_name = worker_snapshot['task']['batch_name']
            documents = worker_snapshot['documents']

            column_names = load_elem_col_names(documents)

            for column in column_names:
                if column not in df_docs:
                    df_docs[column] = pd.Series(index=df_docs.index, dtype=object)

            if len(documents) > 0:

                for document in documents:

                    row = df_docs.loc[
                        (df_docs['batch_name'] == batch_name) & (df_docs['document_id'] == document['id'])
                    ]
                    unit_ids = [
                        hit['unit_id'] for hit in hits_by_batch.get(batch_name, [])
                        if any(element['id'] == document['id'] for element in hit['documents'])
                    ]
                    worker_ids = [worker_id] if acl_record['unit_id'] in unit_ids else []

                    if row.shape[0] <= 0:

                        row = {
                            'document_id': document['id']
                        }

                        for element_attribute, element_value in document.items():

                            if element_attribute == 'index':
                                pass
                            elif element_attribute == 'id':
                                row[f"document_{element_attribute}"] = element_value
                            elif element_attribute == 'params':
                                for parameter_name, parameter_value in element_value.items():
                                    if (parameter_name == "check_gold"):
                                        for check_gold_name, check_gold_value in parameter_value.items():
                                            row[f"{parameter_name}_{check_gold_name}"] = check_gold_value
                                    else:
                                        row[f"{parameter_name}"] = parameter_value
                            else:
                                row[element_attribute] = element_value

                        row['batch_name'] = batch_name
                        row['unit_ids'] = ':::'.join(unit_ids)
                        row['worker_ids'] = ':::'.join(worker_ids)

                        document_row = pd.DataFrame([row], columns=df_docs.columns, dtype=object)
                        df_docs = pd.concat([df_docs, document_row], ignore_index=True)

                    else:

                        saved_unit_ids = row['unit_ids'].iloc[0]
                        saved_worker_ids = row['worker_ids'].iloc[0]
                        all_unit_ids = (saved_unit_ids.split(":::") if saved_unit_ids else []) + unit_ids
                        all_worker_ids = (saved_worker_ids.split(":::") if saved_worker_ids else []) + worker_ids
                        df_docs.loc[row.index, 'unit_ids'] = ':::'.join(dict.fromkeys(all_unit_ids))
                        df_docs.loc[row.index, 'worker_ids'] = ':::'.join(all_worker_ids)

    if df_docs.shape[0] > 0:
        empty_cols = [col for col in df_docs.columns if df_docs[col].isnull().all()]
        df_docs = df_docs.drop(empty_cols, axis=1)
        write_result_csv(df_docs, df_docs_path)
        console.print(f"Dataframe shape: {df_docs.shape}")
        console.print(f"Documents dataframe serialized at path: [cyan on white]{models_dir / Path(df_docs_path).name}")
    else:
        console.print(f"Dataframe shape: {df_docs.shape}")
        console.print(f"Documents dataframe [yellow]empty[/yellow], dataframe not serialized.")


console.rule(f"{step_index} - Building [cyan on white]workers_answers[/cyan on white] dataframe")
step_index = step_index + 1


def drop_duplicate_export_rows(df, columns):
    # Use hashable keys for structured values when comparing rows.
    value_keys = {
        column: df[column].map(
            lambda value: (json.dumps(value, sort_keys=True),) if isinstance(value, (list, dict)) else value
        )
        for column in columns
        if df[column].dtype == object
    }
    return df.loc[~df.assign(**value_keys).duplicated()].copy()


def find_categorical_mapping(mappings, value, conversational):
    exact = next((mapping for mapping in mappings if mapping['value'] == value), None)
    if exact is not None or not conversational or type(value) not in (int, float):
        return exact
    if isinstance(value, float) and not np.isfinite(value):
        return None

    # The chat stores numeric choices even when the configuration uses strings.
    matches = []
    for mapping in mappings:
        configured_value = mapping['value']
        if not isinstance(configured_value, str):
            continue
        try:
            if float(configured_value) == value:
                matches.append(mapping)
        except ValueError:
            continue
    return matches[0] if len(matches) == 1 else None


def saved_pairwise_selection(answers, subdocuments):
    subdocument_count = len(subdocuments) if isinstance(subdocuments, list) else None
    raw_index = answers.get('pairwise_selected_index')
    try:
        index = int(raw_index)
    except (TypeError, ValueError, OverflowError):
        index = None

    if (index is not None and not isinstance(raw_index, bool)
            and (isinstance(raw_index, str) or index == raw_index)
            and index >= 0 and (subdocument_count is None or index < subdocument_count)):
        return index

    # Older saves stored a flag for each element. The form restores the first selected element.
    selected = []
    for key, value in answers.items():
        match = re.fullmatch(r'element_(\d+)_selected', key)
        if not match:
            continue
        index = int(match[1])
        if subdocument_count is not None and index >= subdocument_count:
            continue
        if isinstance(value, str):
            value = value.strip().lower() in {'true', '1', 'yes', 'y'}
        if value == 1:
            selected.append(index)
    return min(selected, default=None)


def load_data_col_names(dimensions, settings=None):
    columns = []

    # --- Global metadata (before pairwise flags & dimensions) ---
    columns += [
        "worker_id", "paid", "task_name", "batch_name", "unit_id",
        "try_last", "try_current", "action",
        "time_submit", "time_submit_parsed",
        "document_id", "document_index",
        "global_outcome", "global_form_validity", "gold_checks", "time_spent_check",
        # Pairwise flags (global, parsed once)
        "element_0_selected", "element_1_selected", "pairwise_selected_index", "pairwise_selected_label",
    ]

    # --- Dimension columns (all BEFORE any time_* fields) ---
    has_pa = bool(settings and settings.get("post_assessment"))
    pa_attrs = settings["post_assessment"]["attributes"] if has_pa else []
    pa_dims = settings["post_assessment"].get("dimensions", []) if has_pa else []

    for dimension in dimensions:
        name = dimension["name"]
        is_pairwise = bool(dimension.get("pairwise", False))

        if is_pairwise:
            # Pairwise values + labels (paired per element)
            columns.append(f"{name}_value_element_0")
            columns.append(f"{name}_label_element_0")
            columns.append(f"{name}_value_element_1")
            columns.append(f"{name}_label_element_1")

            # Keep unified mapping fields for parity (will be NaN at row-fill time)
            columns.append(f"{name}_description")
            columns.append(f"{name}_label")
            columns.append(f"{name}_index")

            # Post-assessment (element-wise): pair value/label per element
            if has_pa:
                for a in pa_attrs:
                    idx = a["index"]
                    if any(d.get("name") == name and idx in d.get("indexes", []) for d in pa_dims):
                        columns.append(f"{name}_value_post_{idx}_element_0")
                        columns.append(f"{name}_label_post_{idx}_element_0")
                        columns.append(f"{name}_value_post_{idx}_element_1")
                        columns.append(f"{name}_label_post_{idx}_element_1")

        else:
            # Pointwise unified value + label first (paired), then description/index
            columns.append(f"{name}_value")
            columns.append(f"{name}_label")
            columns.append(f"{name}_description")
            columns.append(f"{name}_index")

            # Post-assessment (unified): pair value/label
            if has_pa:
                for a in pa_attrs:
                    idx = a["index"]
                    if any(d.get("name") == name and idx in d.get("indexes", []) for d in pa_dims):
                        columns.append(f"{name}_value_post_{idx}")
                        columns.append(f"{name}_label_post_{idx}")

        # Optional common fields (kept after value/label blocks)
        if dimension.get("justification"):
            columns.append(f"{name}_justification")
            if is_pairwise:
                columns.extend((f"{name}_justification_element_0", f"{name}_justification_element_1"))
            if has_pa:
                for a in pa_attrs:
                    idx = a["index"]
                    if any(d.get("name") == name and idx in d.get("indexes", []) for d in pa_dims):
                        columns.append(f"{name}_justification_post_{idx}")

        if dimension.get("url"):
            columns.append(f"{name}_url")
            if has_pa:
                for a in pa_attrs:
                    idx = a["index"]
                    if any(d.get("name") == name and idx in d.get("indexes", []) for d in pa_dims):
                        columns.append(f"{name}_url_post_{idx}")

    # --- Time & remaining globals at the end ---
    columns += [
        "time_start", "time_end", "time_elapsed",
        "time_start_parsed", "time_end_parsed",
        "accesses",
        "countdown_time_start", "countdown_time_value", "countdown_end",
        "countdown_time_text", "countdown_time_expired", "countdown_time_started", "overtime",
    ]

    return columns


df_answ = pd.DataFrame()


def check_task_type(doc, typeslist):
    return typeslist != False if not typeslist else typeslist == True or (doc["params"]['task_type'].lower() in [x.lower() for x in typeslist])


if not df_acl.empty:

    for index, acl_record in tqdm(df_acl.iterrows(), total=df_acl.shape[0]):

        worker_id = acl_record['worker_id']
        worker_snapshot = find_snapshot_for_record(acl_record, include_empty=True)

        if worker_snapshot is not None:

            worker_paid = acl_record['paid']

            task = worker_snapshot['task']
            checks_by_try = {
                str(check['serialization']['info']['try']): check['serialization']['checks']
                for check in worker_snapshot['checks']
            }
            worker = worker_snapshot['worker']
            documents_answers = worker_snapshot['documents_answers']
            dimensions = worker_snapshot['dimensions']
            documents = worker_snapshot['documents']
            settings = None
            if 'settings' in task.keys():
                settings = task['settings']

            column_names = load_data_col_names(dimensions, settings)

            for column in column_names:
                if column not in df_answ:
                    df_answ[column] = np.nan

            if len(documents_answers) > 0:

                base_row = {'worker_id': worker_id, 'paid': worker_paid}

                for attribute, value in task.items():
                    if attribute == 'task_id':
                        base_row['task_name'] = value
                    if attribute != 'paid' and attribute in column_names:
                        base_row[attribute] = value

                conversational = (settings or {}).get('modality') == 'conversational'
                for document_data in documents_answers:
                    row = base_row.copy()
                    row['action'] = document_data['serialization']['info']['action']
                    row['try_current'] = document_data['serialization']['info']['try']
                    row['time_submit'] = document_data['time_submit']
                    row['time_submit_parsed'] = find_date_string(row['time_submit'])

                    check = checks_by_try.get(str(row['try_current']), {})
                    gold_checks = check.get("goldChecks")
                    row["global_outcome"] = check.get("globalOutcome")
                    row["global_form_validity"] = check.get("globalFormValidity")
                    row["gold_checks"] = all(gold_checks) if gold_checks is not None else None
                    row["time_spent_check"] = check.get("timeSpentCheck")
                    row["accesses"] = document_data['serialization']['accesses']
                    serialization = document_data.get("serialization", {})

                    # Process rows where we have any countdown info (new or old schema)
                    if (
                        serialization.get("countdown") is not None
                        or serialization.get("countdown_time_start") is not None
                        or serialization.get("countdown_time_value") is not None
                        or serialization.get("countdowns_times_start") is not None
                        or serialization.get("countdowns_times_left") is not None
                    ):
                        idx = serialization.get("info", {}).get("index")


                        def resolve_per_index(raw):
                            """
                            Helper: if `raw` is a list/tuple and idx is a valid integer,
                            return raw[idx], otherwise return raw as-is.
                            """
                            if isinstance(raw, (list, tuple)) and isinstance(idx, int) and 0 <= idx < len(raw):
                                return raw[idx]
                            return raw


                        # ----- countdown_time_start (configured duration in seconds) -----
                        # New schema: "countdown_time_start"
                        # Old schema: "countdowns_times_start" (scalar or list)
                        start_raw = serialization.get("countdown_time_start",
                                                      serialization.get("countdowns_times_start"))
                        countdown_time_start = resolve_per_index(start_raw)

                        # ----- countdown_time_value (seconds left at this event) -----
                        # New schema: "countdown_time_value"
                        # Old schema: "countdowns_times_left" (scalar or list) or fallback: "countdown"
                        value_raw = serialization.get(
                            "countdown_time_value",
                            serialization.get(
                                "countdowns_times_left",
                                serialization.get("countdown")
                            )
                        )
                        countdown_time_value = resolve_per_index(value_raw)

                        # ----- countdown_time_text (human-readable, e.g. "01:58") -----
                        # New schema: "countdown_time_text"
                        # Old schema: "countdown_text" (if it ever existed)
                        countdown_time_text = serialization.get(
                            "countdown_time_text",
                            serialization.get("countdown_text")
                        )

                        # ----- countdown_time_started (epoch seconds when timer started) -----
                        # New schema: "countdown_time_started" or "countdown_started_timestamp"
                        # Old schema only had a bool "countdowns_started" → no reliable timestamp → NaN
                        started_raw = serialization.get(
                            "countdown_time_started",
                            serialization.get("countdown_started_timestamp")
                        )
                        countdown_time_started = resolve_per_index(started_raw)

                        # ----- countdown_time_expired (epoch seconds when timer hit 0) -----
                        # New schema: "countdown_time_expired" or "countdown_expired_timestamp"
                        # Old schema sometimes used -1 as sentinel for "never expired".
                        expired_raw = serialization.get(
                            "countdown_time_expired",
                            serialization.get("countdown_expired_timestamp")
                        )
                        expired_resolved = resolve_per_index(expired_raw)

                        if isinstance(expired_resolved, (int, float)) and expired_resolved < 0:
                            # Normalize negative sentinel (-1) to "no expiry"
                            countdown_time_expired = None
                        else:
                            countdown_time_expired = expired_resolved

                        # ----- overtime (seconds beyond the allowed duration) -----
                        overtime = serialization.get("overtime")

                        # ====== Assign to row with NaN fallbacks ======
                        row["countdown_time_start"] = countdown_time_start if countdown_time_start is not None else np.nan
                        row["countdown_time_value"] = countdown_time_value if countdown_time_value is not None else np.nan
                        row["countdown_time_text"] = countdown_time_text if countdown_time_text is not None else np.nan

                        # Old runs: these will just be NaN (no timestamps stored back then)
                        row["countdown_time_started"] = countdown_time_started if countdown_time_started is not None else np.nan
                        row["countdown_time_expired"] = countdown_time_expired if countdown_time_expired is not None else np.nan

                        row["overtime"] = overtime if overtime is not None else np.nan

                    current_answers = serialization.get('answers') or {}
                    post_answers = {**current_answers, **(serialization.get('additional_answers') or {})}

                    document = documents[serialization['info']['index']]
                    row['element_0_selected'] = current_answers.get('element_0_selected', np.nan)
                    row['element_1_selected'] = current_answers.get('element_1_selected', np.nan)
                    selected_index = saved_pairwise_selection(current_answers, document.get('subdocuments'))
                    if selected_index is not None:
                        row['pairwise_selected_index'] = selected_index
                        row['pairwise_selected_label'] = ('A', 'B')[selected_index] if selected_index < 2 else str(selected_index + 1)

                    # ---- Per-dimension parsing ----
                    for dimension in dimensions:
                        task_type_check = True
                        if 'task_type' in dimension.keys():
                            task_type_check = check_task_type(
                                document,
                                dimension['task_type']
                            )

                        if dimension['scale'] is not None and task_type_check:
                            base_value_key = f"{dimension['name']}_value"
                            has_e0 = f"{base_value_key}_element_0" in current_answers
                            has_e1 = f"{base_value_key}_element_1" in current_answers
                            is_pairwise_dim = has_e0 or has_e1

                            # ---------------- Pairwise ----------------
                            if is_pairwise_dim:
                                # element_0
                                v0 = current_answers.get(f"{base_value_key}_element_0", np.nan)
                                if isinstance(v0, str):
                                    v0 = re.sub('\n', '', v0.strip())
                                row[f"{dimension['name']}_value_element_0"] = v0
                                if dimension["scale"]["type"] == "categorical":
                                    lbl0 = np.nan
                                    for mapping in dimension["scale"]['mapping']:
                                        if mapping['value'] == v0:
                                            lbl0 = '-'.join(mapping['label'].lower().split(" "))
                                            break
                                    row[f"{dimension['name']}_label_element_0"] = lbl0
                                else:
                                    row[f"{dimension['name']}_label_element_0"] = np.nan

                                # element_1
                                v1 = current_answers.get(f"{base_value_key}_element_1", np.nan)
                                if isinstance(v1, str):
                                    v1 = re.sub('\n', '', v1.strip())
                                row[f"{dimension['name']}_value_element_1"] = v1
                                if dimension["scale"]["type"] == "categorical":
                                    lbl1 = np.nan
                                    for mapping in dimension["scale"]['mapping']:
                                        if mapping['value'] == v1:
                                            lbl1 = '-'.join(mapping['label'].lower().split(" "))
                                            break
                                    row[f"{dimension['name']}_label_element_1"] = lbl1
                                else:
                                    row[f"{dimension['name']}_label_element_1"] = np.nan

                                # Keep unified mapping fields (always NaN for pairwise)
                                row[f"{dimension['name']}_description"] = np.nan
                                row[f"{dimension['name']}_label"] = np.nan
                                row[f"{dimension['name']}_index"] = np.nan

                                # Post-assessment: per element
                                if settings and settings.get('post_assessment'):
                                    post_assessment_data = settings['post_assessment']['attributes']
                                    post_assessment_dimensions = settings['post_assessment']['dimensions']
                                    for assessment_data in post_assessment_data:
                                        post_assessment_index = assessment_data['index']
                                        for dimension_data in post_assessment_dimensions:
                                            if dimension_data['name'] == dimension['name'] and post_assessment_index in dimension_data['indexes']:
                                                key0p = f"{base_value_key}_post_{post_assessment_index + 1}_element_0"
                                                key1p = f"{base_value_key}_post_{post_assessment_index + 1}_element_1"
                                                v0p = post_answers.get(key0p, np.nan)
                                                v1p = post_answers.get(key1p, np.nan)
                                                if isinstance(v0p, str):
                                                    v0p = re.sub('\n', '', v0p.strip())
                                                if isinstance(v1p, str):
                                                    v1p = re.sub('\n', '', v1p.strip())

                                                row[f"{dimension['name']}_value_post_{post_assessment_index}_element_0"] = v0p
                                                if dimension["scale"]["type"] == "categorical":
                                                    lbl0p = np.nan
                                                    for mapping in dimension["scale"]['mapping']:
                                                        if mapping['value'] == v0p:
                                                            lbl0p = '-'.join(mapping['label'].lower().split(" "))
                                                            break
                                                    row[f"{dimension['name']}_label_post_{post_assessment_index}_element_0"] = lbl0p
                                                else:
                                                    row[f"{dimension['name']}_label_post_{post_assessment_index}_element_0"] = np.nan

                                                row[f"{dimension['name']}_value_post_{post_assessment_index}_element_1"] = v1p
                                                if dimension["scale"]["type"] == "categorical":
                                                    lbl1p = np.nan
                                                    for mapping in dimension["scale"]['mapping']:
                                                        if mapping['value'] == v1p:
                                                            lbl1p = '-'.join(mapping['label'].lower().split(" "))
                                                            break
                                                    row[f"{dimension['name']}_label_post_{post_assessment_index}_element_1"] = lbl1p
                                                else:
                                                    row[f"{dimension['name']}_label_post_{post_assessment_index}_element_1"] = np.nan

                            # ---------------- Pointwise ----------------
                            else:
                                value = np.nan
                                if f"{dimension['name']}_value" in current_answers:
                                    value = current_answers[f"{dimension['name']}_value"]
                                    if isinstance(value, str):
                                        value = re.sub('\n', '', value.strip())
                                row[f"{dimension['name']}_value"] = value
                                if dimension["scale"]["type"] == "categorical":
                                    row[f"{dimension['name']}_label"] = np.nan
                                    mapping = find_categorical_mapping(dimension["scale"]['mapping'], value, conversational)
                                    if mapping is not None:
                                        row[f"{dimension['name']}_label"] = '-'.join(mapping['label'].lower().split(" "))
                                        row[f"{dimension['name']}_index"] = mapping['index']
                                        row[f"{dimension['name']}_description"] = mapping.get('description') or np.nan
                                else:
                                    row[f"{dimension['name']}_label"] = np.nan
                                    row[f"{dimension['name']}_index"] = np.nan
                                    row[f"{dimension['name']}_description"] = np.nan

                                # Always present element columns (NaN for schema parity)
                                row[f"{dimension['name']}_value_element_0"] = np.nan
                                row[f"{dimension['name']}_label_element_0"] = np.nan
                                row[f"{dimension['name']}_value_element_1"] = np.nan
                                row[f"{dimension['name']}_label_element_1"] = np.nan

                                # Post-assessment: unified
                                if settings and settings.get('post_assessment'):
                                    post_assessment_data = settings['post_assessment']['attributes']
                                    post_assessment_dimensions = settings['post_assessment']['dimensions']
                                    for assessment_data in post_assessment_data:
                                        post_assessment_index = assessment_data['index']
                                        for dimension_data in post_assessment_dimensions:
                                            if dimension_data['name'] == dimension['name'] and post_assessment_index in dimension_data['indexes']:
                                                value_post = post_answers.get(f"{dimension['name']}_value_post_{post_assessment_index + 1}", np.nan)
                                                if isinstance(value_post, str):
                                                    value_post = re.sub('\n', '', value_post.strip())
                                                row[f"{dimension['name']}_value_post_{post_assessment_index}"] = value_post
                                                if dimension["scale"]["type"] == "categorical":
                                                    lblp = np.nan
                                                    for mapping in dimension["scale"]['mapping']:
                                                        if mapping['value'] == value_post:
                                                            lblp = '-'.join(mapping['label'].lower().split(" "))
                                                            break
                                                    row[f"{dimension['name']}_label_post_{post_assessment_index}"] = lblp
                                                else:
                                                    row[f"{dimension['name']}_label_post_{post_assessment_index}"] = np.nan

                        else:
                            # scale missing / excluded
                            row[f"{dimension['name']}_value"] = np.nan
                            row[f"{dimension['name']}_label"] = np.nan
                            row[f"{dimension['name']}_index"] = np.nan
                            row[f"{dimension['name']}_description"] = np.nan
                            row[f"{dimension['name']}_value_element_0"] = np.nan
                            row[f"{dimension['name']}_label_element_0"] = np.nan
                            row[f"{dimension['name']}_value_element_1"] = np.nan
                            row[f"{dimension['name']}_label_element_1"] = np.nan

                        # ---- Justification ----
                        justification_key = f"{dimension['name']}_justification"
                        if dimension['justification'] and task_type_check:
                            justification_keys = [justification_key]
                            if dimension.get('pairwise'):
                                element_prefix = f"{justification_key}_element_"
                                justification_keys.extend(
                                    key for key in current_answers
                                    if key.startswith(element_prefix) and key[len(element_prefix):].isdigit()
                                )
                            for key in justification_keys:
                                justification = current_answers.get(key, np.nan)
                                if isinstance(justification, str):
                                    justification = re.sub('\n', '', justification.strip())
                                row[key] = justification

                            if settings and settings.get('post_assessment'):
                                post_assessment_data = settings['post_assessment']['attributes']
                                post_assessment_dimensions = settings['post_assessment']['dimensions']
                                for assessment_data in post_assessment_data:
                                    post_assessment_index = assessment_data['index']
                                    for dimension_data in post_assessment_dimensions:
                                        if dimension_data['name'] == dimension['name'] and post_assessment_index in dimension_data['indexes']:
                                            justification_post = post_answers.get(f"{justification_key}_post_{post_assessment_index + 1}", np.nan)
                                            if isinstance(justification_post, str):
                                                justification_post = re.sub('\n', '', justification_post.strip())
                                            row[f"{justification_key}_post_{post_assessment_index}"] = justification_post
                        else:
                            row[justification_key] = np.nan

                        # ---- URL (unchanged) ----
                        if dimension['url'] and task_type_check:
                            row[f"{dimension['name']}_url"] = current_answers.get(f"{dimension['name']}_url", np.nan)
                            if settings and settings.get('post_assessment'):
                                post_assessment_data = settings['post_assessment']['attributes']
                                post_assessment_dimensions = settings['post_assessment']['dimensions']
                                for assessment_data in post_assessment_data:
                                    post_assessment_index = assessment_data['index']
                                    for dimension_data in post_assessment_dimensions:
                                        if dimension_data['name'] == dimension['name'] and post_assessment_index in dimension_data['indexes']:
                                            row[f"{dimension['name']}_url_post_{post_assessment_index}"] = post_answers.get(f"{dimension['name']}_url_post_{post_assessment_index + 1}", np.nan)
                        else:
                            row[f"{dimension['name']}_url"] = np.nan

                    # --- (4) Finally write the time_* fields AFTER all dimensions ---
                    row['time_start'] = document_data.get('time_start', np.nan)
                    row['time_end'] = document_data.get('time_end', np.nan)
                    row['time_elapsed'] = document_data.get('time_elapsed', np.nan)
                    row['time_start_parsed'] = document_data.get('time_start_parsed', np.nan)
                    row['time_end_parsed'] = document_data.get('time_end_parsed', np.nan)

                    if 'id' in document:
                        row['document_id'] = document['id']
                    if 'index' in document:
                        row['document_index'] = int(document['index'])

                    row["accesses"] = document_data['serialization']['accesses']

                    if not document_data['serialization']['timestamps_start']:
                        row["time_start"] = np.nan
                    else:
                        row["time_start"] = round(document_data['serialization']['timestamps_start'][0], 2)
                        row["time_start_parsed"] = find_date_string(datetime.fromtimestamp(float(row["time_start"]), timezone('GMT')).strftime('%c'))

                    if not document_data['serialization']['timestamps_end']:
                        row["time_end"] = np.nan
                    else:
                        row["time_end"] = round(document_data['serialization']['timestamps_end'][0], 2)
                        row["time_end_parsed"] = find_date_string(datetime.fromtimestamp(float(row["time_end"]), timezone('GMT')).strftime('%c'))

                    row["time_elapsed"] = saved_elapsed_seconds(serialization)

                    if 'time_submit' in row:
                        df_answ = pd.concat([df_answ, pd.DataFrame([row])], ignore_index=True)

    if df_answ.shape[0] > 0:
        df_answ = df_answ.sort_values(by=['worker_id', 'time_submit_parsed'])
        boolean_columns = ["paid", "global_outcome", "global_form_validity", "time_spent_check", "gold_checks"]
        empty_cols = [
            col for col in df_answ.columns
            if col not in boolean_columns and df_answ[col].apply(lambda value: not value if isinstance(value, list) else pd.isna(value)).all()
        ]
        if empty_cols:
            console.print(f"Dropping unused columns: [yellow]{', '.join(empty_cols)}")
        df_answ = df_answ.drop(columns=empty_cols)
        df_answ[boolean_columns] = df_answ[boolean_columns].replace({0.0: False, 1.0: True}).astype("boolean")
        df_answ["try_last"] = df_answ["try_last"].astype(int)
        df_answ["try_current"] = df_answ["try_current"].astype(int)
        df_answ["document_index"] = df_answ["document_index"].astype(int)
        if 'pairwise_selected_index' in df_answ:
            df_answ['pairwise_selected_index'] = df_answ['pairwise_selected_index'].astype('Int64')
        df_answ["accesses"] = df_answ["accesses"].astype(int)
        df_answ = drop_duplicate_export_rows(df_answ, df_answ.columns)
        write_result_csv(df_answ, df_data_path)
        console.print(f"Dataframe shape: {df_answ.shape}")
        console.print(f"Workers data dataframe serialized at path: [cyan on white]{models_dir / Path(df_data_path).name}")
    else:
        console.print(f"Dataframe shape: {df_answ.shape}")
        console.print(f"Workers data dataframe [yellow]empty[/yellow], dataframe not serialized.")


console.rule(f"{step_index} - Building [cyan on white]workers_notes[/cyan on white] dataframe")
step_index = step_index + 1


def load_notes_col_names():
    columns = []

    columns.append("worker_id")
    columns.append("paid")
    columns.append("task_name")
    columns.append("batch_name")
    columns.append("unit_id")
    columns.append("try_last")
    columns.append("try_current")
    columns.append("time_submit")
    columns.append("time_submit_parsed")

    columns.append("document_index")
    columns.append("attribute_index")

    columns.append("note_version")
    columns.append("note_deleted")
    columns.append("note_ignored")
    columns.append("note_option_color")
    columns.append("note_option_label")
    columns.append("note_container_id")
    columns.append("note_index_start")
    columns.append("note_index_end")
    columns.append("note_timestamp_created")
    columns.append("note_timestamp_created_parsed")
    columns.append("note_timestamp_deleted")
    columns.append("note_timestamp_deleted_parsed")
    columns.append("note_base_url")
    columns.append("note_text_current")
    columns.append("note_text_raw")
    columns.append("note_text_left")
    columns.append("note_text_right")
    columns.append("note_text_current_length")
    columns.append("note_text_raw_length")
    columns.append("note_text_left_length")
    columns.append("note_text_right_length")
    columns.append("note_offset")
    columns.append("note_existing_notes")

    return columns


df_notes = pd.DataFrame()

if not df_acl.empty:

    for index, acl_record in tqdm(df_acl.iterrows(), total=df_acl.shape[0]):

        worker_id = acl_record['worker_id']
        worker_snapshot = find_snapshot_for_record(acl_record, include_empty=True)

        if worker_snapshot is not None:

            worker_paid = acl_record['paid']

            task = worker_snapshot['task']
            documents = worker_snapshot['documents']
            documents_answers = worker_snapshot['documents_answers']

            column_names = load_notes_col_names()

            for column in column_names:
                if column not in df_notes:
                    df_notes[column] = np.nan

            if len(documents_answers) > 0:

                row = {}
                row['worker_id'] = worker_id
                row['paid'] = worker_paid

                for attribute, value in task.items():
                    if attribute != 'paid' and attribute in column_names:
                        row[attribute] = value

                for document_data in documents_answers:

                    row['try_current'] = document_data['serialization']['info']['try']
                    row['time_submit'] = document_data['time_submit']
                    row['time_submit_parsed'] = find_date_string(row['time_submit'])

                    current_notes = document_data['serialization']['notes']

                    if len(current_notes) > 0:

                        for note_current in current_notes:
                            row['document_index'] = note_current['document_index']
                            row['attribute_index'] = note_current['attribute_index']
                            row['note_version'] = int(note_current['version'])
                            row['note_deleted'] = note_current['deleted'] == True
                            row['note_ignored'] = note_current['ignored'] == True
                            row['note_option_color'] = note_current['color']
                            row['note_option_label'] = note_current['option']
                            row['note_container_id'] = note_current['container_id']
                            row['note_index_start'] = int(note_current['index_start'])
                            row['note_index_end'] = int(note_current['index_end'])
                            row['note_timestamp_created'] = note_current['timestamp_created']
                            date = find_date_string(note_current['timestamp_created'])
                            row['note_timestamp_created_parsed'] = date
                            if note_current['timestamp_deleted'] == 0:
                                row['note_timestamp_deleted'] = np.nan
                                row['note_timestamp_deleted_parsed'] = np.nan
                            else:
                                row['note_timestamp_deleted'] = note_current['timestamp_deleted']
                                date = find_date_string(note_current['timestamp_deleted'])
                                row['note_timestamp_deleted_parsed'] = date
                            row['note_base_url'] = note_current['base_uri']
                            row['note_text_current'] = note_current['current_text']
                            row['note_text_raw'] = note_current['raw_text']
                            row['note_text_left'] = note_current['text_left']
                            row['note_text_right'] = note_current['text_right']
                            row['note_text_current_length'] = len(note_current['current_text'])
                            row['note_text_raw_length'] = len(note_current['raw_text'])
                            row['note_text_left_length'] = len(note_current['text_left'])
                            row['note_text_right_length'] = len(note_current['text_right'])
                            note_serialization = json.loads(note_current['serialization'])
                            row['note_offset'] = int(note_serialization['offset'])

                            if 'time_submit' in row:
                                df_notes = pd.concat([df_notes, pd.DataFrame([row])], ignore_index=True)

    if df_notes.shape[0] > 0:
        df_notes = df_notes.sort_values(by=['worker_id', 'time_submit_parsed'])
        empty_cols = [col for col in df_notes.columns if col != 'paid' and df_notes[col].isnull().all()]
        if len(empty_cols) > 0:
            console.print(f"Dropping unused columns: [yellow]{', '.join(empty_cols)}")
        df_notes = df_notes.drop(empty_cols, axis=1)
        df_notes["paid"] = df_notes["paid"].replace({0.0: False, 1.0: True}).astype("boolean")
        df_notes["try_last"] = df_notes["try_last"].astype(int)
        df_notes["try_current"] = df_notes["try_current"].astype(int)
        df_notes["attribute_index"] = df_notes["attribute_index"].astype(int)
        df_notes["document_index"] = df_notes["document_index"].astype(int)
        df_notes["note_deleted"] = df_notes["document_index"].astype(bool)
        df_notes["note_ignored"] = df_notes["document_index"].astype(bool)
        df_notes["note_index_start"] = df_notes["note_index_start"].astype(int)
        df_notes["note_index_end"] = df_notes["note_index_end"].astype(int)
        df_notes["note_text_current_length"] = df_notes["note_text_current_length"].astype(int)
        df_notes["note_text_raw_length"] = df_notes["note_text_raw_length"].astype(int)
        df_notes["note_text_left_length"] = df_notes["note_text_left_length"].astype(int)
        df_notes["note_text_right_length"] = df_notes["note_text_right_length"].astype(int)
        df_notes = df_notes.drop_duplicates()
        write_result_csv(df_notes, df_notes_path)
        console.print(f"Dataframe shape: {df_notes.shape}")
        console.print(f"Workers data dataframe serialized at path: [cyan on white]{models_dir / Path(df_notes_path).name}")
    else:
        console.print(f"Dataframe shape: {df_notes.shape}")
        console.print(f"Workers data dataframe [yellow]empty[/yellow], dataframe not serialized.")


console.rule(f"{step_index} - Building [cyan on white]workers_dimensions_selection[/cyan on white] dataframe")
step_index = step_index + 1

df_dim_sel = pd.DataFrame(columns=[
    "worker_id",
    "paid",
    "task_name",
    "batch_name",
    "unit_id",
    'try_last',
    'try_current',
    'document_id',
    'document_index',
    'post_assessment',
    'dimension_index',
    'dimension_name',
    'timestamp_start',
    'timestamp_start_parsed',
    'selection_index',
    'selection_type',
    'selection_value',
    'selection_label',
    'selection_timestamp',
    'selection_timestamp_parsed',
    'selection_time_elapsed',
    'timestamp_end',
    'timestamp_end_parsed'
])
df_dim_sel['try_last'] = df_dim_sel['try_last'].astype(int)
df_dim_sel['try_current'] = df_dim_sel['try_current'].astype(int)


def find_dimension_selection_times(record, timestamp):
    starts = record.get('timestamps_start') or []
    ends = record.get('timestamps_end') or []
    for index in reversed(range(len(starts))):
        start = starts[index]
        end = ends[index] if index < len(ends) else None
        if start is not None and float(start) <= timestamp and (end is None or timestamp <= float(end)):
            return start, end
    return None


def collect_dimension_selections(documents_answers):
    document_records = [entry['serialization'] for entry in documents_answers]
    document_records.sort(key=lambda record: (int(record['info']['try']), int(record['info'].get('sequence', 0))))
    selections = {}
    for record in document_records:
        info = record['info']
        record_try = int(info['try'])
        document_index = int(info['index'])
        for selection in (record.get('dimensions_selected') or {}).get('data', []):
            key = json.dumps(selection, sort_keys=True)
            # Old snapshots can repeat a selection in later attempts.
            saved = selections.setdefault(key, {
                'selection': selection,
                'try_current': int(selection.get('try', record_try)),
                'times': None
            })
            if saved['try_current'] != record_try or int(selection['document']) != document_index:
                continue
            previous_times = saved['times']
            if previous_times is not None and previous_times[1] is not None:
                continue
            times = find_dimension_selection_times(record, float(selection['timestamp']))
            if times is not None and (previous_times is None or times[0] == previous_times[0]):
                saved['times'] = times

    return sorted(selections.values(), key=lambda event: float(event['selection']['timestamp']))


def parse_dimensions_selected(df, worker_id, worker_paid, task, documents, dimensions, documents_answers):
    rows = []
    previous_timestamps = {}

    for event in collect_dimension_selections(documents_answers):
        dimension_current = event['selection']
        document_index = int(dimension_current['document'])
        dimension_data = dimensions[dimension_current['dimension']]
        timestamp_start, timestamp_end = event['times'] or (None, None)
        timestamp_selection = float(dimension_current['timestamp'])
        time_elapsed = np.nan
        if timestamp_start is not None:
            scope = (event['try_current'], document_index, float(timestamp_start))
            previous_timestamp = previous_timestamps.get(scope, float(timestamp_start))
            time_elapsed = timestamp_selection - previous_timestamp
            previous_timestamps[scope] = timestamp_selection

        selection_type = np.nan
        selection_value = np.nan
        selection_label = np.nan
        if 'justification' in dimension_current.keys():
            selection_type = 'justification'
            selection_value = dimension_current['justification']
        if 'value' in dimension_current.keys():
            selection_value = dimension_current['value']
            if dimension_data['scale']:
                selection_type = dimension_data['scale']['type']
                if dimension_data['scale']['type'] == 'categorical':
                    choices = dimension_data['scale']['mapping']
                    if isinstance(selection_value, dict):
                        selection_label = [
                            option['label'] for index, option in enumerate(choices)
                            if selection_value.get(str(index), selection_value.get(index)) is True
                        ]
                    elif selection_value not in (None, '', '[object Object]'):
                        for option in choices:
                            try:
                                matches = int(option['value']) == int(selection_value)
                            except (TypeError, ValueError, OverflowError):
                                matches = str(option['value']) == str(selection_value)
                            if matches:
                                selection_label = option['label']

        row = {
            'worker_id': worker_id,
            'paid': worker_paid,
            'task_name': task['task_name'],
            'batch_name': task['batch_name'],
            'unit_id': task['unit_id'],
            'try_last': task['try_last'],
            'try_current': event['try_current'],
            'document_index': document_index,
            'post_assessment': int(dimension_current['post_assessment']) if 'post_assessment' in dimension_current.keys() else np.nan,
            'document_id': documents[document_index]['id'],
            'dimension_index': dimension_current['dimension'],
            'dimension_name': dimension_data['name'],
            'timestamp_start': timestamp_start,
            'timestamp_start_parsed': find_date_string(timestamp_start, seconds=True),
            'selection_index': dimension_current['index'],
            'selection_type': selection_type,
            'selection_value': selection_value,
            'selection_label': selection_label,
            'selection_timestamp': dimension_current['timestamp'],
            'selection_timestamp_parsed': find_date_string(dimension_current['timestamp'], seconds=True),
            'selection_time_elapsed': time_elapsed,
            'timestamp_end': timestamp_end,
            'timestamp_end_parsed': find_date_string(timestamp_end, seconds=True)
        }
        rows.append(row)

    return pd.concat([df, pd.DataFrame(rows)], ignore_index=True) if rows else df


if not df_acl.empty:

    for index, acl_record in tqdm(df_acl.iterrows(), total=df_acl.shape[0]):

        worker_id = acl_record['worker_id']
        worker_snapshot = find_snapshot_for_record(acl_record, include_empty=True)

        if worker_snapshot is not None:

            worker_paid = acl_record['paid']

            task = worker_snapshot['task']
            dimensions = worker_snapshot['dimensions']
            documents = worker_snapshot['documents']
            documents_answers = worker_snapshot['documents_answers']

            df_dim_sel = parse_dimensions_selected(
                df_dim_sel, worker_id, worker_paid, task, documents, dimensions, documents_answers
            )

    df_dim_sel = drop_duplicate_export_rows(df_dim_sel, df_dim_sel.columns)

    if df_dim_sel.shape[0] > 0:
        empty_cols = [col for col in df_dim_sel.columns if col != 'paid' and df_dim_sel[col].isnull().all()]
        if len(empty_cols) > 0:
            console.print(f"Dropping unused columns: [yellow]{', '.join(empty_cols)}")
        df_dim_sel = df_dim_sel.drop(empty_cols, axis=1)
        df_dim_sel["paid"] = df_dim_sel["paid"].replace({0.0: False, 1.0: True}).astype("boolean")
        df_dim_sel["try_last"] = df_dim_sel["try_last"].astype(int)
        df_dim_sel["try_current"] = df_dim_sel["try_current"].astype(int)
        df_dim_sel = drop_duplicate_export_rows(df_dim_sel, df_dim_sel.columns)
        df_dim_sel = df_dim_sel.sort_values(by=['worker_id', 'selection_timestamp_parsed'])
        write_result_csv(df_dim_sel, df_dim_path)
        console.print(f"Dataframe shape: {df_dim_sel.shape}")
        console.print(f"Dimension analysis dataframe serialized at path: [cyan on white]{models_dir / Path(df_dim_path).name}")
    else:
        console.print(f"Dataframe shape: {df_dim_sel.shape}")
        console.print(f"Dimension analysis dataframe [yellow]empty[/yellow], dataframe not serialized.")


console.rule(f"{step_index} - Building [cyan on white]workers_urls[/cyan on white] dataframe")
step_index = step_index + 1

df_urls = pd.DataFrame(columns=[
    "worker_id",
    "paid",
    "task_name",
    "batch_name",
    "unit_id",
    "try_last",
    "try_current",
    "document_index",
    "document_id",
    "dimension_index",
    "dimension_name",
    "query_index",
    "query_text",
    "query_text_encoded",
    "query_timestamp",
    "query_timestamp_parsed",
    "query_estimated_matches",
    "results_retrieved",
    "results_to_skip",
    "results_amount",
    "page_index",
    "page_size",
    "response_index",
    "response_url",
    "response_name",
    "response_snippet",
    "response_uuid",
    "index_selected",
    'response_visited'
])
df_urls['try_last'] = df_urls['try_last'].astype(float)
df_urls['try_current'] = df_urls['try_current'].astype(float)


def parse_responses(df, worker_id, worker_paid, task, info, queries, responses_retrieved, responses_selected):
    task_name = task['task_name']
    batch_name = task['batch_name']
    unit_id = task['unit_id']
    conversational = (task.get('settings') or {}).get('modality') == 'conversational'
    legacy_groups = {}
    for responses_retrieved_document in responses_retrieved:
        for response_retrieved in responses_retrieved_document.get("data", []):
            responses = response_retrieved.get('response')
            legacy_chat = isinstance(responses, dict) and 'decodedResponses' in responses
            if legacy_chat:
                # The old chat writer used the group position in place of the query index.
                group_key = (response_retrieved['document'], response_retrieved['dimension'], response_retrieved['query'])
                legacy_groups[group_key] = response_retrieved['timestamp']
                response_retrieved = {
                    **response_retrieved,
                    'estimated_matches': responses.get('estimatedMatches', np.nan),
                    'results_retrieved': responses.get('resultsRetrieved', np.nan),
                    'results_to_skip': responses.get('resultsToSkip', np.nan),
                    'results_amount': responses.get('resultsAmount', np.nan),
                    'page_index': responses.get('pageIndex', np.nan),
                    'page_size': responses.get('pageSize', np.nan)
                }
                responses = responses['decodedResponses']

            group_row = {
                "worker_id": worker_id,
                "paid": worker_paid,
                "task_name": task_name,
                "batch_name": batch_name,
                "unit_id": unit_id,
                "try_last": task['try_last'],
                "try_current": info['try'],
                "document_index": response_retrieved['document'],
                "document_id": documents[response_retrieved['document']]['id'],
                "dimension_index": response_retrieved['dimension'],
                "dimension_name": dimensions[response_retrieved['dimension']]['name'],
                "query_index": response_retrieved['query'],
                "query_estimated_matches": response_retrieved['estimated_matches'] if 'estimated_matches' in response_retrieved.keys() else np.nan,
                "results_retrieved": response_retrieved['results_retrieved'] if 'results_retrieved' in response_retrieved.keys() else np.nan,
                "results_to_skip": response_retrieved['results_to_skip'] if 'results_to_skip' in response_retrieved.keys() else np.nan,
                "results_amount": response_retrieved['results_amount'] if 'results_amount' in response_retrieved.keys() else np.nan,
                "page_index": response_retrieved['page_index'] if 'page_index' in response_retrieved.keys() else np.nan,
                "page_size": response_retrieved['page_size'] if 'page_size' in response_retrieved.keys() else np.nan
            }
            if isinstance(queries, list):
                document_index = int(response_retrieved['document'])
                document_queries = queries[document_index] if 0 <= document_index < len(queries) else {}
            else:
                document_queries = queries
            query_data = [
                query for query in (document_queries or {}).get("data", [])
                if query.get('document', group_row['document_index']) == group_row['document_index']
                and query.get('dimension', group_row['dimension_index']) == group_row['dimension_index']
            ]
            if legacy_chat:
                # Only restore the text if one search could have produced this group.
                candidates = [
                    query for query in query_data
                    if float(query['timestamp']) <= float(response_retrieved['timestamp'])
                ]
                matching_query = candidates[0] if len(candidates) == 1 else {}
            else:
                matching_query = next((query for query in reversed(query_data) if query['index'] == response_retrieved['query']), {})
            query_text = matching_query.get('text')
            if isinstance(query_text, dict):
                group_row['query_text'] = query_text.get('text')
                group_row['query_text_encoded'] = query_text.get('encoded')
            else:
                group_row['query_text'] = query_text
                group_row['query_text_encoded'] = matching_query.get('textEncoded')

            group_row['query_timestamp'] = response_retrieved['timestamp']
            group_row['query_timestamp_parsed'] = find_date_string(datetime.fromtimestamp(float(response_retrieved['timestamp']), timezone('GMT')).strftime('%c'))

            responses = responses or []
            offset = pd.to_numeric(group_row['results_to_skip'], errors='coerce')
            if not np.isfinite(offset):
                offset = 0
            elif offset:
                # The full list includes results from earlier pages.
                retrieved = pd.to_numeric(group_row['results_retrieved'], errors='coerce')
                total = pd.to_numeric(group_row['results_amount'], errors='coerce')
                accumulated = len(responses) == total and len(responses) > retrieved
                if accumulated or (len(responses) != retrieved and (conversational or legacy_chat)):
                    offset = 0

            for response_index, response in enumerate(responses, start=int(offset)):
                row = {
                    **group_row,
                    "response_index": response_index,
                    "response_url": response["url"],
                    "response_name": response["name"],
                    "response_snippet": response["snippet"],
                    "response_visited": response.get("visited"),
                    "index_selected": -1
                }

                parameters = response.get('parameters')
                if parameters:
                    for parameter, value in parameters.items():
                        col_name = f"param_{parameter}"

                        # Ensure base column exists
                        if col_name not in df.columns:
                            df[col_name] = None

                        # Always store raw value
                        row[col_name] = value

                        # --------- Special cases ----------

                        # 1) date_last_crawled → parsed date
                        if "date_last_crawled" in parameter:
                            parsed_col_name = f"{col_name}_parsed"
                            if parsed_col_name not in df.columns:
                                df[parsed_col_name] = None

                            parsed_date = None

                            # Only try to parse if non-empty string
                            if isinstance(value, str) and value.strip():
                                dt = None
                                try:
                                    # Canonical ISO with microseconds
                                    dt = datetime.strptime(value, "%Y-%m-%dT%H:%M:%S.%fZ")
                                except ValueError:
                                    # Old Bing-style with 7 fractional digits (…0000000Z)
                                    try:
                                        truncated = value[:-4] + value[-1]
                                        dt = datetime.strptime(truncated, "%Y-%m-%dT%H:%M:%S.%fZ")
                                    except Exception:
                                        dt = None

                                if dt is not None:
                                    parsed_date = ' '.join(
                                        find_date_string(str(dt)).split(' ')[:2]
                                    )

                            row[parsed_col_name] = parsed_date

                        # 2) Booleans → ints (useful for modeling / counts)
                        if parameter == "is_navigational":
                            int_col = f"{col_name}_int"
                            if int_col not in df.columns:
                                df[int_col] = np.nan
                            if isinstance(value, bool):
                                row[int_col] = int(value)

                        if parameter == "is_family_friendly":
                            int_col = f"{col_name}_int"
                            if int_col not in df.columns:
                                df[int_col] = np.nan
                            if isinstance(value, bool):
                                row[int_col] = int(value)

                        # 3) page_language → normalized language code (e.g., "en-US" → "en")
                        if parameter == "page_language":
                            norm_col = f"{col_name}_norm"
                            if norm_col not in df.columns:
                                df[norm_col] = None
                            if isinstance(value, str) and value.strip():
                                row[norm_col] = value.split('-')[0].lower()

                        # 4) identifier → domain (if it looks like a URL)
                        if parameter == "identifier" and isinstance(value, str) and value.startswith("http"):
                            domain_col = "param_domain"
                            if domain_col not in df.columns:
                                df[domain_col] = None
                            try:
                                parsed = urlparse(value)
                                if parsed.netloc:
                                    row[domain_col] = parsed.netloc.lower()
                            except Exception:
                                # leave as NaN if parsing fails
                                pass

                row_check = df.loc[
                    (df["worker_id"] == row["worker_id"]) &
                    (df["task_name"] == task_name) &
                    (df["batch_name"] == batch_name) &
                    (df["unit_id"] == unit_id) &
                    (df["try_last"] == task['try_last']) &
                    (df["try_current"] == row["try_current"]) &
                    (df["document_index"] == row["document_index"]) &
                    (df["dimension_index"] == row["dimension_index"]) &
                    (df["query_index"] == row["query_index"]) &
                    (df["query_timestamp"] == row["query_timestamp"]) &
                    (df["response_index"] == response_index)
                    ]
                if len(row_check) == 0:
                    first_result = df.empty
                    df.loc[len(df)] = row
                    if first_result:
                        # Keep optional parameters nullable after pandas infers the first row.
                        for column in df.filter(regex="^param_"):
                            df[column] = df[column].astype(object)

    for responses_selected_document in responses_selected:
        for response_index, response_selected in enumerate(responses_selected_document.get("data", [])):
            query_index = response_selected["query"]
            if legacy_groups:
                # Old selections stored the number of groups already received.
                query_index -= 1
                group_key = (response_selected["document"], response_selected["dimension"], query_index)
                if group_key not in legacy_groups:
                    continue

            row = df.loc[
                (df["worker_id"] == worker_id) &
                (df["task_name"] == task_name) &
                (df["batch_name"] == batch_name) &
                (df["unit_id"] == unit_id) &
                (df["try_last"] == task['try_last']) &
                (df["try_current"] == info['try']) &
                (df["document_index"] == response_selected["document"]) &
                (df["dimension_index"] == response_selected["dimension"]) &
                (df["query_index"] == query_index) &
                (df["response_url"] == response_selected["response"]['url']) &
                (df["response_name"] == response_selected["response"]['name']) &
                (df["response_snippet"] == response_selected["response"]['snippet'])
                ]
            if legacy_groups:
                row = row.loc[row["query_timestamp"] == legacy_groups[group_key]]
            else:
                selection_time = pd.to_numeric(response_selected.get('timestamp'), errors='coerce')
                if np.isfinite(selection_time):
                    group_times = pd.to_numeric(row["query_timestamp"], errors='coerce')
                    latest = group_times[group_times <= selection_time].max()
                    row = row.loc[group_times == latest]

            if len(row) == 1:
                df.at[row.index[0], 'index_selected'] = response_index

    return df


if not df_acl.empty:

    for index, acl_record in tqdm(df_acl.iterrows(), total=df_acl.shape[0]):

        worker_id = acl_record['worker_id']
        worker_snapshot = find_snapshot_for_record(acl_record, include_empty=True)

        if worker_snapshot is not None:

            worker_paid = acl_record['paid']

            task = worker_snapshot['task']
            dimensions = worker_snapshot['dimensions']
            documents = worker_snapshot['documents']
            questionnaires_answers = worker_snapshot['questionnaires_answers']
            documents_answers = worker_snapshot['documents_answers']

            if len(documents_answers) > 0:

                for document_data in documents_answers:
                    serialization = document_data['serialization']
                    info = serialization['info']
                    queries = serialization.get('queries')
                    responses_retrieved = [serialization.get('responses_retrieved') or {}]
                    responses_selected = [serialization.get('responses_selected') or {}]

                    df_urls = parse_responses(df_urls, worker_id, worker_paid, task, info, queries, responses_retrieved, responses_selected)

    df_urls = drop_duplicate_export_rows(df_urls, df_urls.filter(regex="^param_").columns)

    unique_urls = pd.unique(df_urls["response_url"].dropna())
    console.print(f"Generating UUIDs for {len(unique_urls)} unique URLs")

    response_uuid_by_url = {}
    saved_urls_path = models_dir / Path(df_url_path).name
    if saved_urls_path.is_file():
        saved_urls = pd.read_csv(saved_urls_path)
        if {'response_url', 'response_uuid'}.issubset(saved_urls.columns):
            saved_urls = saved_urls.dropna(subset=['response_url', 'response_uuid'])
            response_uuid_by_url = saved_urls.set_index('response_url')['response_uuid'].to_dict()
    for url in unique_urls:
        if url not in response_uuid_by_url:
            response_uuid_by_url[url] = str(uuid.uuid4())
    df_urls["response_uuid"] = df_urls["response_url"].map(response_uuid_by_url).astype("string")

    if df_urls.shape[0] > 0:
        empty_cols = [col for col in df_urls.columns if col != 'paid' and df_urls[col].isnull().all()]
        if len(empty_cols) > 0:
            console.print(f"Dropping unused columns: [yellow]{', '.join(empty_cols)}")
        df_urls = df_urls.drop(empty_cols, axis=1)
        df_urls["paid"] = df_urls["paid"].replace({0.0: False, 1.0: True}).astype("boolean")
        df_urls["try_last"] = df_urls["try_last"].astype(int)
        df_urls["try_current"] = df_urls["try_current"].astype(int)
        df_urls = drop_duplicate_export_rows(df_urls, df_urls.filter(regex="^param_").columns)
        df_urls = df_urls.sort_values(by=['worker_id', 'query_timestamp_parsed'])
        write_result_csv(df_urls, df_url_path)
        console.print(f"Dataframe shape: {df_urls.shape}")
        console.print(f"Worker urls dataframe serialized at path: [cyan on white]{models_dir / Path(df_url_path).name}")
    else:
        console.print(f"Dataframe shape: {df_urls.shape}")
        console.print(f"Worker urls dataframe [yellow]empty[/yellow], dataframe not serialized.")


console.rule(f"{step_index} - Building [cyan on white]workers_logs[/cyan on white] Dataframe")
step_index = step_index + 1

column_names = [
    "worker_id",
    "paid",
    "task_name",
    "batch_name",
    "unit_id",
    "task_started",
    "sequence",
    "type",
    "time_server",
    "time_client",
    "time_server_parsed",
    "time_client_parsed",
    "event_id",
    "write_attempt",
    "last_processed_time"
]
counter = 0
exported_events = set()

if not df_acl.empty:
    assignment_columns = ['worker_id', 'task_name', 'batch_name', 'unit_id']
    paid_by_assignment = df_acl.set_index(assignment_columns)['paid'].to_dict()
    identifier_types = dict.fromkeys([*assignment_columns, 'event_id'], 'string')

    for index, acl_record in tqdm(df_acl.iterrows(), total=df_acl.shape[0]):

        worker_id = acl_record['worker_id']
        worker_snapshot = find_snapshot_for_record(acl_record, include_empty=True)

        if worker_snapshot is not None:

            worker_paid = acl_record['paid']
            logs = worker_snapshot['logs']

            df_logs_part_path = f"{df_log_partial_folder_path}{worker_file_stems[worker_id]}.csv"
            df_logs_part = pd.DataFrame(columns=column_names)
            if os.path.exists(df_logs_part_path):
                df_logs_part = pd.read_csv(
                    df_logs_part_path, dtype=identifier_types, keep_default_na=False, na_values=['']
                )
                for column in ['event_id', 'write_attempt', 'last_processed_time']:
                    if column not in df_logs_part.columns:
                        df_logs_part[column] = None

            existing_snapshot_records = df_logs_part.loc[
                (df_logs_part['worker_id'] == acl_record['worker_id']) &
                (df_logs_part['task_name'] == acl_record['task_name']) &
                (df_logs_part['batch_name'] == acl_record['batch_name']) &
                (df_logs_part['unit_id'] == acl_record['unit_id'])
                ]

            if logs:

                task_started = True

                for data_log in logs:
                    event_id = data_log.get('event_id')
                    if event_id:
                        # The same worker and batch log query can appear in several snapshots.
                        event = (worker_id, data_log['task'], data_log['batch'], event_id)
                        if event in exported_events:
                            continue
                        exported_events.add(event)
                    elif not existing_snapshot_records.empty:
                        continue

                    unit_id = data_log['unit_id']
                    assignment = (worker_id, data_log['task'], data_log['batch'], unit_id)
                    paid = worker_paid if unit_id is None else paid_by_assignment.get(assignment, pd.NA)
                    row = {
                        'worker_id': worker_id,
                        'paid': paid,
                        'task_name': data_log['task'],
                        'batch_name': data_log['batch'],
                        'unit_id': unit_id,
                        'task_started': task_started,
                        'sequence': data_log['sequence'],
                        'time_server': data_log['time_server'],
                        'time_server_parsed': find_date_string(datetime.fromtimestamp(float(data_log['time_server']) / 1000, timezone('GMT')).strftime('%c')),
                        'time_client': data_log['time_client'],
                        'time_client_parsed': find_date_string(datetime.fromtimestamp(float(data_log['time_client']) / 1000, timezone('GMT')).strftime('%c')),
                        'type': data_log['type'],
                        'event_id': data_log.get('event_id'),
                        'write_attempt': data_log.get('write_attempt'),
                        'last_processed_time': data_log.get('last_processed_time'),
                    }

                    log_details = data_log['details']

                    if log_details:
                        if data_log['type'] == 'keySequence':
                            if 'log_section' not in df_logs_part.columns:
                                df_logs_part['log_section'] = np.nan
                            if 'log_key_sequence_index' not in df_logs_part.columns:
                                df_logs_part['log_key_sequence_index'] = np.nan
                            if 'log_key_sequence_timestamp' not in df_logs_part.columns:
                                df_logs_part['log_key_sequence_timestamp'] = np.nan
                            if 'log_key_sequence_key' not in df_logs_part.columns:
                                df_logs_part['log_key_sequence_key'] = np.nan
                            if 'log_sentence' not in df_logs_part.columns:
                                df_logs_part['log_sentence'] = np.nan
                            row['log_section'] = log_details['section']
                            row['log_sentence'] = log_details['sentence']
                            for index, key_sequence in enumerate(log_details['keySequence']):
                                row['log_key_sequence_index'] = index
                                row['log_key_sequence_timestamp'] = key_sequence['timeStamp']
                                row['log_key_sequence_key'] = key_sequence['key'] if 'key' in key_sequence else np.nan
                                df_logs_part.loc[len(df_logs_part)] = row
                            if log_details['keySequence']:
                                continue
                        elif data_log['type'] == 'movements':
                            for attribute, value in log_details.items():
                                attribute_parsed = re.sub(r'(?<!^)(?=[A-Z])', '_', attribute).lower()
                                attribute_parsed = f"log_{attribute_parsed}"
                                if type(value) != dict and type(value) != list:
                                    if attribute_parsed not in df_logs_part.columns:
                                        df_logs_part[attribute_parsed] = np.nan
                                    row[attribute_parsed] = value
                            for movement_data in log_details['points']:
                                for attribute, value in movement_data.items():
                                    attribute_parsed = re.sub(r'(?<!^)(?=[A-Z])', '_', attribute).lower()
                                    if type(value) == dict:
                                        for attribute_sub, value_sub in value.items():
                                            attribute_sub_parsed = re.sub(r'(?<!^)(?=[A-Z])', '_', attribute_sub).lower()
                                            attribute_sub_parsed = f"log_point_{attribute_parsed}_{attribute_sub_parsed}"
                                            if attribute_sub_parsed not in df_logs_part.columns:
                                                df_logs_part[attribute_sub_parsed] = np.nan
                                            row[attribute_sub_parsed] = value_sub
                                    else:
                                        attribute_parsed = re.sub(r'(?<!^)(?=[A-Z])', '_', attribute).lower()
                                        attribute_parsed = f"log_point_{attribute_parsed}"
                                        if attribute_parsed not in df_logs_part.columns:
                                            df_logs_part[attribute_parsed] = np.nan
                                        row[attribute_parsed] = value
                                df_logs_part.loc[len(df_logs_part)] = row
                            if log_details['points']:
                                continue
                        elif data_log['type'] == 'click':
                            for attribute, value in log_details.items():
                                attribute_parsed = re.sub(r'(?<!^)(?=[A-Z])', '_', attribute).lower()
                                attribute_parsed = f"log_{attribute_parsed}"
                                if type(value) != dict and type(value) != list:
                                    if attribute_parsed not in df_logs_part.columns:
                                        df_logs_part[attribute_parsed] = np.nan
                                    row[attribute_parsed] = value
                            for attribute, value in log_details['target'].items():
                                attribute_parsed = re.sub(r'(?<!^)(?=[A-Z])', '_', attribute).lower()
                                attribute_parsed = f"log_target_{attribute_parsed}"
                                if attribute_parsed not in df_logs_part.columns:
                                    df_logs_part[attribute_parsed] = np.nan
                                row[attribute_parsed] = value
                        elif data_log['type'] == 'queryResults':
                            if 'log_section' not in df_logs_part.columns:
                                df_logs_part['log_section'] = np.nan
                            if 'log_url_amount' not in df_logs_part.columns:
                                df_logs_part['log_url_amount'] = np.nan
                            row['log_section'] = log_details['section']
                            if 'urlAmount' in log_details:
                                row['log_url_amount'] = log_details['urlAmount']
                            else:
                                row['log_url_amount'] = len(log_details['urlArray'])
                        elif data_log['type'] == 'copy' or data_log['type'] == 'cut':
                            for attribute, value in log_details.items():
                                attribute_parsed = f"log_{re.sub(r'(?<!^)(?=[A-Z])', '_', attribute).lower()}"
                                if attribute_parsed not in df_logs_part.columns:
                                    df_logs_part[attribute_parsed] = np.nan
                                if attribute_parsed == 'target':
                                    row[attribute_parsed] = value.replace("\n", '')
                        elif data_log['type'] == 'context':
                            for detail_kind, detail_val in log_details.items():
                                detail_kind_parsed = f"log_{re.sub(r'(?<!^)(?=[A-Z])', '_', detail_kind).lower()}"
                                if detail_kind_parsed not in df_logs_part.columns:
                                    df_logs_part[detail_kind_parsed] = np.nan
                                if type(detail_val) == str:
                                    detail_val.replace('\n', '')
                                row[detail_kind_parsed] = detail_val
                        elif data_log['type'] == 'init' or \
                            data_log['type'] == 'window_blur' or \
                            data_log['type'] == 'window_focus' or \
                            data_log['type'] == 'resize' or \
                            data_log['type'] == 'button' or \
                            data_log['type'] == 'unload' or \
                            data_log['type'] == 'shortcut' or \
                            data_log['type'] == 'radioChange' or \
                            data_log['type'] == 'scroll':
                            for attribute, value in log_details.items():
                                attribute_parsed = f"log_{re.sub(r'(?<!^)(?=[A-Z])', '_', attribute).lower()}"
                                if attribute_parsed not in df_logs_part.columns:
                                    df_logs_part[attribute_parsed] = np.nan
                                row[attribute_parsed] = value
                        elif data_log['type'] == 'selection':
                            for attribute, value in log_details.items():
                                attribute_parsed = f"log_{re.sub(r'(?<!^)(?=[A-Z])', '_', attribute).lower()}"
                                if attribute_parsed not in df_logs_part.columns:
                                    df_logs_part[attribute_parsed] = np.nan
                                if attribute_parsed == 'selected':
                                    row[attribute_parsed] = value.replace("\n", '')
                        elif data_log['type'] == 'paste' or data_log['type'] == 'text':
                            for attribute, value in log_details.items():
                                attribute_parsed = f"log_{re.sub(r'(?<!^)(?=[A-Z])', '_', attribute).lower()}"
                                if attribute_parsed not in df_logs_part.columns:
                                    df_logs_part[attribute_parsed] = np.nan
                                if attribute_parsed == 'text':
                                    row[attribute_parsed] = value.replace("\n", '')
                        elif data_log['type'] == 'query':
                            if 'log_section' not in df_logs_part.columns:
                                df_logs_part['log_section'] = np.nan
                            if 'log_query' not in df_logs_part.columns:
                                df_logs_part['log_query'] = np.nan
                            row['log_section'] = log_details['section']
                            row['log_query_text'] = log_details['query']['text']
                            row['log_query_text_encoded'] = log_details['query']['encoded']
                        elif data_log['type'] == 'linkVisited':
                            if 'log_section' not in df_logs_part.columns:
                                df_logs_part['log_section'] = np.nan
                            row['log_section'] = log_details['section']
                        else:
                            raise ValueError(
                                f"Unsupported worker log type {data_log['type']!r} in "
                                f"{worker_snapshot.get('source_log') or '<unknown table>'} "
                                f"for batch {acl_record['batch_name']!r}, event {event_id!r}."
                            )
                    df_logs_part.loc[len(df_logs_part)] = row

            if len(df_logs_part) > 0:
                os.makedirs(df_log_partial_folder_path, exist_ok=True)
                df_logs_part.to_csv(df_logs_part_path, index=False)

    dataframes_partial = []
    df_partials_paths = glob(f"{df_log_partial_folder_path}/*")

    console.print(f"Merging together {len(df_partials_paths)} partial log dataframes")

    for df_partial_path in tqdm(df_partials_paths):
        partial_df = pd.read_csv(df_partial_path, dtype=identifier_types, keep_default_na=False, na_values=[''])
        if partial_df.shape[0] > 0:
            dataframes_partial.append(partial_df)
    if len(dataframes_partial) > 0:
        dataframe = pd.concat(dataframes_partial, ignore_index=True)
        for column in ['event_id', 'write_attempt', 'last_processed_time']:
            if column not in dataframe.columns:
                dataframe[column] = None
        for column in ['write_attempt', 'last_processed_time']:
            dataframe[column] = pd.to_numeric(dataframe[column]).astype('Int64')
        empty_cols = [col for col in dataframe.columns if col not in ['paid', 'event_id', 'write_attempt', 'last_processed_time'] and dataframe[col].isnull().all()]
        if len(empty_cols) > 0:
            console.print(f"Dropping unused columns: [yellow]{', '.join(empty_cols)}")
        dataframe = dataframe.drop(empty_cols, axis=1)
        # Sequence numbers are local to a page load; use client time across reloads.
        for column in ['time_client', 'sequence', 'time_server']:
            dataframe[column] = pd.to_numeric(dataframe[column])
        dataframe = dataframe.sort_values(by=['worker_id', 'time_client', 'sequence', 'time_server'], ascending=True, kind='stable')
        write_result_csv(dataframe, df_log_path)
        shutil.make_archive(str(export_models_dir / 'Logs-Partial'), 'zip', df_log_partial_folder_path)
        console.print(f"Log data found: [green]{len(dataframe)}")
        console.print(f"Dataframe shape: {dataframe.shape}")
        console.print(f"Log data file serialized at path: [cyan on white]{models_dir / Path(df_log_path).name}")
    else:
        console.print(f"Log dataframe [yellow]empty[/yellow], dataframe not serialized.")


if enable_crawling:

    console.rule(f"{step_index} - Crawling Search Results")
    step_index = step_index + 1

    if os.path.exists(df_url_path):

        df_url = pd.read_csv(df_url_path)
        df_url = df_url.drop_duplicates(subset='response_url')
        unique_urls_amount = len(df_url)
        console.print(f"Unique URLs: [green]{len(df_url)}")

        saved_crawl_path = models_dir / Path(df_crawl_path).name
        if saved_crawl_path.is_file():
            df_crawl = pd.read_csv(saved_crawl_path)
            df_crawl = df_crawl[df_crawl['response_uuid'].isin(df_url['response_uuid'])].reset_index(drop=True)
            if 'response_error_code' not in df_crawl:
                df_crawl['response_error_code'] = np.nan
            console.print(f"Crawling dataframe [yellow]already detected[/yellow], loading in memory")
            df_crawl_correct = df_crawl[df_crawl["response_error_code"].isnull()]
            console.print(f"Pages correctly crawled: [green]{len(df_crawl_correct)}/{unique_urls_amount}[/green] [cyan]({(len(df_crawl_correct) / unique_urls_amount) * 100}%)")
            url_crawled = list(df_crawl_correct['response_url'].values)
            df_url = df_url[~df_url['response_url'].isin(url_crawled)]
        else:
            df_crawl = pd.DataFrame(columns=[
                'response_uuid',
                'response_url',
                'response_timestamp',
                'response_timestamp_parsed',
                "response_error_code",
                'response_source_path',
                'response_metadata_path'
            ])

        PARALLEL_REQUESTS = 100
        tasks = []
        errors = []
        results = []


        async def gather_with_concurrency(n):
            conn = aiohttp.TCPConnector(limit_per_host=100, limit=0, ttl_dns_cache=300)
            semaphore = asyncio.Semaphore(n)
            session = aiohttp.ClientSession(connector=conn)

            def build_response_dict(url, type, uuid, data, body=None):
                return {
                    'url': url,
                    'type': type,
                    'uuid': uuid,
                    'data': data,
                    'body': body
                }

            # heres the logic for the generator
            async def get(row_url):
                response_url = row_url['response_url']
                response_uuid = row_url['response_uuid']
                async with semaphore:
                    headers = {
                        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/102.0.5005.61/63 Safari/537.36 Edg/100.0.1185.39',
                        'Accept-Encoding': 'gzip'
                    }
                    try:
                        async with session.get(response_url, headers=headers, raise_for_status=True, timeout=30) as resp:
                            if 'octet-stream' in resp.content_type or 'application/pdf' in resp.content_type or 'application/vnd.openxmlformats-officedocument.presentationml.presentation' in resp.content_type:
                                return build_response_dict(response_url, 'data', response_uuid, resp, await resp.read())
                            elif 'text/html' in resp.content_type or 'text/plain' or 'json' in resp.content_type:
                                return build_response_dict(response_url, 'data', response_uuid, resp, await resp.text())
                            else:
                                print(response_url)
                                print(resp.content_type)
                                print(resp.content_disposition)
                                assert False
                    except asyncio.TimeoutError as error:
                        error_code = 'timeout_error'
                        return build_response_dict(response_url, 'error', response_uuid, error, error_code)
                    except ClientPayloadError as error:
                        error_code = 'client_payload_error'
                        return build_response_dict(response_url, 'error', response_uuid, error, error_code)
                    except ClientConnectorError as error:
                        error_code = 'client_connector_error'
                        return build_response_dict(response_url, 'error', response_uuid, error, error_code)
                    except ServerDisconnectedError as error:
                        error_code = 'server_disconnected_error'
                        return build_response_dict(response_url, 'error', response_uuid, error, error_code)
                    except TooManyRedirects as error:
                        error_code = 'too_many_redirects_error'
                        return build_response_dict(response_url, 'error', response_uuid, error, error_code)
                    except ClientOSError as error:
                        error_code = 'client_os_error'
                        return build_response_dict(response_url, 'error', response_uuid, error, error_code)
                    except ClientResponseError as error:
                        error_code = 'client_os_error'
                        return build_response_dict(response_url, 'error', response_uuid, error, error_code)
                    except UnicodeDecodeError as error:
                        error_code = 'unicode_decode_error'
                        return build_response_dict(response_url, 'error', response_uuid, error, error_code)
                    except UnicodeError as error:
                        error_code = 'unicode_error'
                        return build_response_dict(response_url, 'error', response_uuid, error, error_code)

            console.print("Generating asynchronous requests")
            for index, row_url in tqdm(df_url.iterrows(), total=df_url.shape[0]):
                tasks.append(asyncio.create_task(get(row_url)))

            console.print("Processing asynchronous requests")
            for request_current in tqdm(asyncio.as_completed(tasks), total=len(tasks)):
                result = await request_current
                result_url = result['url']
                result_type = result['type']
                result_uuid = result['uuid']
                result_data = result['data']
                result_body = result['body']
                result_metadata_path = f"{crawling_path_metadata}{result_uuid}_metadata.json"
                timestamp_now = datetime.now().timestamp()
                row = {
                    'response_uuid': result_uuid,
                    'response_url': result_url,
                    'response_timestamp': timestamp_now,
                    'response_timestamp_parsed': find_date_string(datetime.fromtimestamp(timestamp_now).strftime('%c')),
                    "response_error_code": None,
                    'response_source_path': None,
                    'response_metadata_path': None,
                }
                if result_type == 'error':
                    errors.append(result)
                    row['response_error_code'] = result_body
                    if hasattr(result_data, 'status'):
                        row['response_status_code'] = result_data.status
                    with open(result_metadata_path, 'w', encoding="utf-8") as f:
                        json.dump({
                            'attributes': row,
                            'data': str(result_data)
                        }, f, ensure_ascii=False, indent=4)
                else:
                    results.append(result)
                    row['response_status_code'] = result_data.status
                    try:
                        row['response_encoding'] = result_data.get_encoding().lower() if result_data.get_encoding() else None
                    except RuntimeError:
                        row['response_encoding'] = None
                    row['response_content_length'] = result_data.content_length
                    row['response_content_type'] = result_data.content_length
                    headers = flatten(result_data.headers)
                    if 'Content-Type' in headers.keys():
                        result_source_path = None
                        row['response_content_type'] = headers['Content-Type']
                        if 'text/html' in row['response_content_type']:
                            result_source_path = f"{crawling_path_source}{result_uuid}_source.html"
                            with open(result_source_path, 'w', encoding=row['response_encoding']) as f:
                                f.write(result_body)
                        elif 'application/pdf' in row['response_content_type']:
                            result_source_path = f"{crawling_path_source}{result_uuid}_source.pdf"
                            with open(result_source_path, 'wb') as f:
                                f.write(result_body)
                        elif 'text/plain' in row['response_content_type']:
                            result_source_path = f"{crawling_path_source}{result_uuid}_source.txt"
                            with open(result_source_path, 'w', encoding=row['response_encoding']) as f:
                                f.write(result_body)
                        elif 'json' in row['response_content_type']:
                            response_content_decoded = result_body
                            result_source_path = f"{crawling_path_source}{result_uuid}_source.json"
                            with open(result_source_path, 'w', encoding=row['response_encoding']) as f:
                                f.write(response_content_decoded)
                        elif 'application/vnd.openxmlformats-officedocument.presentationml.presentation' in row['response_content_type']:
                            result_source_path = f"{crawling_path_source}{result_uuid}_source.pptx"
                            with open(result_source_path, 'wb') as f:
                                f.write(result_body)
                        elif 'application/octet-stream' in row['response_content_type']:
                            if 'Content-Disposition' in headers.keys():
                                row['response_content_disposition'] = headers['Content-Disposition']
                                content_disposition_split = row['response_content_disposition'].split(';')
                                content_disposition_type = content_disposition_split[0]
                                if content_disposition_type == 'attachment' and len(content_disposition_split) > 1:
                                    content_disposition_attachment_filename = content_disposition_split[1].split("=")[1]
                                    suffix = Path(content_disposition_attachment_filename).suffixes
                                    result_source_path = f"{crawling_path_source}{result_uuid}_source{suffix}"
                                    with open(result_source_path, 'wb') as f:
                                        f.write(result_body)
                            else:
                                suffix = Path(result_url).suffix
                                result_source_path = f"{crawling_path_source}{result_uuid}_source{suffix}"
                                with open(result_source_path, 'wb') as f:
                                    f.write(result_body)
                    row['response_source_path'] = result_source_path
                    with open(result_metadata_path, 'w', encoding="utf-8") as f:
                        headers_lower = dict((camel_to_snake(k), v) for k, v in headers.items())
                        headers_lower_fix = {}
                        for attribute_fix, value_fix in headers_lower.items():
                            if type(value_fix) == str:
                                headers_lower_fix[attribute_fix] = value_fix.replace('\udc94', '')
                            else:
                                headers_lower_fix[attribute_fix] = value_fix
                        try:
                            json.dump({
                                'attributes': row,
                                'data': headers_lower_fix
                            }, f, ensure_ascii=False, indent=4)
                        except UnicodeEncodeError:
                            print(f"Unicode Encode error detected for page: {result_url}")
                row['response_metadata_path'] = result_metadata_path
                df_crawl.loc[len(df_crawl)] = row
                if len(df_crawl) % 1000 == 0:
                    df_crawl.to_csv(df_crawl_path, index=False)

            await session.close()


        if not df_url.empty:
            asyncio.run(gather_with_concurrency(PARALLEL_REQUESTS))

        if df_crawl.shape[0] > 0:
            df_crawl_correct = df_crawl[df_crawl["response_error_code"].isnull()]
            df_crawl_incorrect = df_crawl[df_crawl["response_error_code"] != np.nan]
            empty_cols = [col for col in df_crawl.columns if df_crawl[col].isnull().all()]
            if len(empty_cols) > 0:
                console.print(f"Dropping unused columns: [yellow]{', '.join(empty_cols)}")
            df_crawl = df_crawl.drop(empty_cols, axis=1)
            df_crawl = df_crawl.drop_duplicates()
            write_result_csv(df_crawl, df_crawl_path)
            console.print(f"Pages correctly crawled: [green]{len(df_crawl_correct)}/{unique_urls_amount}[/green] [cyan]({(len(df_crawl_correct) / unique_urls_amount) * 100}%)")
            console.print(f"Dataframe shape: {df_crawl.shape}")
            console.print(f"Worker crawling dataframe serialized at path: [cyan on white]{models_dir / Path(df_crawl_path).name}")
        else:
            console.print(f"Dataframe shape: {df_crawl.shape}")
            console.print(f"Worker crawling dataframe [yellow]empty[/yellow], dataframe not serialized.")

    else:
        console.print(f"Crawling [yellow]was not performed[/yellow]; there are no URLs retrieved from the results.")

else:
    console.print(f"Worker URLs crawling [yellow]not enabled[/yellow], skipping")


def publish_results(files):
    backup_dir = Path(mkdtemp(prefix='.download-previous-', dir=result_root))
    replaced = []
    try:
        for destination, staged in files.items():
            if destination.is_dir():
                raise IsADirectoryError(destination)
            had_previous = destination.exists() or destination.is_symlink()
            if not had_previous and (staged is None or not staged.exists()):
                continue
            backup = backup_dir / destination.parent.name / destination.name
            replaced.append((destination, backup, had_previous))
            if had_previous:
                backup.parent.mkdir(exist_ok=True)
                destination.replace(backup)
            if staged is not None and staged.is_file():
                staged.replace(destination)
    except BaseException:
        failed_destination = destination
        console.print(f"Could not publish result: {failed_destination}", style="red", markup=False)
        try:
            for destination, backup, had_previous in reversed(replaced):
                if backup.exists() or backup.is_symlink():
                    backup.replace(destination)
                elif not had_previous:
                    destination.unlink(missing_ok=True)
        except OSError:
            console.print(f"[red]Could not restore all previous results. Backup: {backup_dir}[/red]")
        else:
            console.print("Previous results restored.", style="yellow")
            shutil.rmtree(backup_dir)
        raise
    shutil.rmtree(backup_dir)


# Merge refreshed batches into the saved snapshots once the CSVs are ready.
files_to_publish = {path: None for path in worker_files_to_move}
snapshots_with_data = 0
snapshots_without_data = 0
for staged_snapshot in export_data_dir.glob('*.json'):
    saved_snapshot = data_dir / staged_snapshot.name
    previous_snapshot = previous_worker_snapshots.get(staged_snapshot.name)
    other_batches = []
    if previous_snapshot is not None:
        for snapshot in read_json(previous_snapshot):
            if snapshot.get('source_data') not in selected_data_tables:
                snapshot['source_path'] = saved_snapshot.relative_to(DATA_DIR).as_posix()
                other_batches.append(snapshot)
    refreshed = read_json(staged_snapshot)
    with_data = sum(int(snapshot['data_items']) > 0 for snapshot in refreshed)
    snapshots_with_data += with_data
    snapshots_without_data += len(refreshed) - with_data
    write_worker_snapshot(staged_snapshot, other_batches + refreshed)
    files_to_publish[saved_snapshot] = staged_snapshot
for staged_resource in export_resources_dir.iterdir():
    files_to_publish[resources_dir / staged_resource.name] = staged_resource

# Remove old result files that have no rows in this selection.
result_csv_paths = (
    df_acl_path, df_ip_path, df_uag_path, df_docs_path, df_log_path, df_quest_path,
    df_comm_path, df_data_path, df_notes_path, df_dim_path, df_url_path, df_crawl_path, df_mturk_data_path,
)
result_files = {Path(path) for path in result_csv_paths}
result_files.add(export_models_dir / 'Logs-Partial.zip')
result_files.update(path for path in export_models_dir.iterdir() if path.is_file())
for staged_result in sorted(result_files):
    files_to_publish[models_dir / staged_result.name] = staged_result

publish_results(files_to_publish)
export_workspace.cleanup()
download_lock.close()
console.rule(f"{step_index} - Download Summary")
console.print(f"Processed batches: {', '.join(task_batch_names)}", markup=False)
if missing_data_tables:
    console.print(
        f"Reused saved snapshots where available for missing Data tables: {', '.join(sorted(missing_data_tables))}",
        markup=False,
    )
console.print(
    f"Snapshots published for the selected batches: {snapshots_with_data + snapshots_without_data} "
    f"({snapshots_with_data} with data, {snapshots_without_data} without data)."
)
for destination, staged in sorted(files_to_publish.items()):
    if staged in result_csv_rows:
        console.print(f"CSV written: {destination} | Rows: {result_csv_rows[staged]}", markup=False)
for path in reused_reports:
    console.print(f"Report reused: {path}", markup=False)
console.print(f"Results saved at path: [cyan on white]{result_root}")
