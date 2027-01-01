import base64
import hashlib
import json
import math
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from email.utils import formatdate, parsedate_to_datetime
from functools import cache
from ipaddress import ip_address
from secrets import token_hex

import boto3
from boto3.dynamodb.types import TypeDeserializer, TypeSerializer
from botocore.exceptions import ClientError


ROUTE = 'POST /worker/{batch}'
SHARED_ROUTE = 'POST /worker-shared/{batch}'
COMPLETION_GRACE_SECONDS = 60
TOKEN = re.compile(r'[a-f0-9]{64}')
MUTABLE_ACL = ('paid', 'in_progress', 'try_current', 'try_left', 'position_current', 'status_code')
serialize = TypeSerializer().serialize
deserialize = TypeDeserializer().deserialize


@cache
def aws_client(service):
    return boto3.client(service)


class WorkerError(Exception):
    def __init__(self, status, code):
        self.status = status
        self.code = code


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def attributes(item):
    return {name: serialize(value) for name, value in item.items()}


def read_item(item):
    return {name: deserialize(value) for name, value in item.items()}


def filter_documents(payload, settings, saved=False):
    if 'worker_document_fields' not in settings:
        return
    fields = settings['worker_document_fields']
    if (not isinstance(fields, list) or 'id' not in fields
            or not all(isinstance(name, str) and name for name in fields)):
        raise WorkerError(400, 'invalid_configuration')

    def selected(document):
        return {name: value for name, value in document.items() if name in fields}

    if 'documents' in payload:
        payload['documents'] = [selected(document) for document in payload['documents']]
    for gold in (payload.get('checks') or {}).get('goldConfiguration') or []:
        if isinstance(gold, dict) and isinstance(gold.get('document'), dict):
            gold['document'] = selected(gold['document'])

    # The initial snapshot stores the Angular task settings.
    if saved:
        settings = (payload.get('task') or {}).get('settings') or {}
    if 'subdocuments' not in fields and 'statements' not in fields:
        for key in ('attributes', 'attributesMain'):
            if isinstance(settings.get(key), list):
                settings[key] = [attribute for attribute in settings[key] if attribute.get('name') in fields]


def acl_key(acl):
    return {name: acl[name] for name in ('identifier', 'ip_address')}


def date_string(timestamp):
    return formatdate(timestamp, usegmt=True)


def timestamp(value):
    try:
        return parsedate_to_datetime(value).timestamp()
    except (AttributeError, TypeError, ValueError, OverflowError):
        return 0


def put(table, item, condition='attribute_not_exists(#key)', names=None, values=None):
    command = {
        'TableName': table, 'Item': attributes(item), 'ConditionExpression': condition,
        'ExpressionAttributeNames': names or {'#key': next(iter(item))}
    }
    if values:
        command['ExpressionAttributeValues'] = attributes(values)
    return {'Put': command}


def match_acl(acl):
    fields = ('unit_id', 'time_arrival', 'time_expiration', 'access_counter', *MUTABLE_ACL)
    names = {f'#f{index}': field for index, field in enumerate(fields)}
    values = {f':f{index}': acl[field] for index, field in enumerate(fields)}
    return ' AND '.join(f'#f{index} = :f{index}' for index in range(len(fields))), names, values


class Participation:
    def __init__(self, db, s3, table, bucket, batch):
        self.db = db
        self.s3 = s3
        self.table = table
        self.bucket = bucket
        self.batch = batch
        self.acl = batch['acl']
        self.data = batch['data']
        self.now = int(time.time())

    def get(self, table, key):
        response = self.db.get_item(TableName=table, Key=attributes(key), ConsistentRead=True)
        return read_item(response['Item']) if 'Item' in response else None

    def transact(self, operations):
        try:
            self.db.transact_write_items(TransactItems=operations)
            return True
        except self.db.exceptions.TransactionCanceledException as error:
            if any(reason.get('Code') in ('ConditionalCheckFailed', 'TransactionConflict')
                   for reason in error.response.get('CancellationReasons', [])):
                return False
            raise

    def config(self, filename, prefix=None):
        key = f"{prefix or self.batch['prefix']}Task/{filename}"
        with self.s3.get_object(Bucket=self.bucket, Key=key)['Body'] as body:
            return json.load(body)

    def previous_participation(self, batch_name, ip):
        parts = batch_name.rstrip('/').split('/')
        if len(parts) != 2 or not all(re.fullmatch(r'[a-zA-Z0-9_.-]+', part) for part in parts):
            return False
        table = f'Crowd_Frame-{parts[0]}_{parts[1]}_ACL'
        try:
            description = self.db.describe_table(TableName=table)['Table']
        except self.db.exceptions.ResourceNotFoundException:
            return False
        if any(index['IndexName'] == 'ip_address-index' and index['IndexStatus'] == 'ACTIVE'
               for index in description.get('GlobalSecondaryIndexes', [])):
            pages = self.db.get_paginator('query').paginate(
                TableName=table, IndexName='ip_address-index', Select='COUNT',
                KeyConditionExpression='ip_address = :ip', ExpressionAttributeValues=attributes({':ip': ip})
            )
        else:
            pages = self.db.get_paginator('scan').paginate(
                TableName=table, Select='COUNT',
                FilterExpression='#ip = :ip OR #ip.#string = :ip OR '
                                 '((attribute_not_exists(#ip) OR attribute_type(#ip, :null_type)) '
                                 'AND (#legacy = :ip OR #legacy.#string = :ip))',
                ExpressionAttributeNames={'#ip': 'ip_address', '#legacy': 'ipAddress', '#string': 'S'},
                ExpressionAttributeValues=attributes({':ip': ip, ':null_type': 'NULL'})
            )
        return any(page['Count'] > 0 for page in pages)

    def eligible(self, settings, identifier, ip, seen=False):
        def matches(batches, list_name):
            return any(self.previous_participation(batch_name, ip)
                       or identifier in self.config('workers.json', f"{batch_name.rstrip('/')}/").get(list_name, [])
                       for batch_name in batches)

        blacklisted = matches(settings.get('blacklist_batches', []), 'blacklist')
        whitelisted = blacklisted and matches(settings.get('whitelist_batches', []), 'whitelist')
        if settings.get('block') and seen:
            return '500'
        if identifier in settings.get('blacklist', []):
            return '501'
        if blacklisted and not whitelisted and identifier not in settings.get('whitelist', []):
            return '503'
        return None

    def admission_key(self):
        return {'key': 'ADMISSION#' + self.batch['key'].removeprefix('BATCH#')}

    def admissions_paused(self):
        if not self.batch.get('shared_workers'):
            return False
        return (self.get(self.table, self.admission_key()) or {}).get('paused') is True

    def start(self, key, client, params, ip, user_agent):
        if (not isinstance(params, dict) or len(params) > 100
                or any(not isinstance(value, str) or len(name) > 120 or len(value) > 4096
                       for name, value in params.items())):
            raise WorkerError(400, 'invalid')
        identifier = params.get('identifier') or token_hex(7).upper()
        if len(identifier.encode()) > 256 or any(ord(character) < 32 for character in identifier):
            raise WorkerError(400, 'invalid')
        owner = f"WORKER#{self.batch['key']}#{digest(identifier)}"
        if self.get(self.table, {'key': owner}):
            raise WorkerError(409, 'personal_link')

        if self.admissions_paused():
            return {'state': 'blocked', 'status': '403'}

        settings = self.config('task.json')
        duration = float(settings['time_assessment']) * 3600
        allowed = int(settings['allowed_tries'])
        if not math.isfinite(duration) or duration <= 0 or allowed < 1:
            raise RuntimeError('Invalid task settings')
        workers = self.config('workers.json')
        hits = self.config('hits.json')
        entries = [read_item(item) for page in self.db.get_paginator('scan').paginate(
            TableName=self.acl, ConsistentRead=True
        ) for item in page['Items']]
        status = self.eligible(workers, identifier, ip, any(row['ip_address'] == ip for row in entries))
        if status:
            return {'state': 'blocked', 'status': status}

        # Prefer a free unit. Reclaim an expired unit only after checking all its ACL rows.
        units = {hit['unit_id']: [] for hit in hits}
        for row in entries:
            if row.get('unit_id') in units:
                units[row['unit_id']].append(row)
        occupied = {unit: [row for row in rows if row.get('in_progress') == 'true' and row.get('paid') != 'true']
                    for unit, rows in units.items()}
        completed = {unit for unit, rows in units.items() if any(row.get('paid') == 'true' for row in rows)}
        available = [hit for hit in hits if hit['unit_id'] not in completed]
        hit = next((hit for hit in available if not occupied[hit['unit_id']]), None)
        expired = []
        if hit is None:
            candidates = [(occupied[hit['unit_id']], hit) for hit in available
                          if all(timestamp(row['time_expiration']) <= self.now for row in occupied[hit['unit_id']])]
            if candidates:
                expired, hit = min(candidates, key=lambda candidate: min(
                    timestamp(row['time_arrival']) for row in candidate[0]
                ))

        arrived = date_string(self.now)
        deadline = int(self.now + duration)
        deadlines = [timestamp(row['time_expiration']) for rows in occupied.values() for row in rows]
        nearest = date_string(min((value for value in deadlines if value > self.now), default=deadline))
        acl = {**params, 'identifier': identifier, 'ip_address': ip, 'ip_source': 'api_gateway',
               'user_agent': user_agent, 'user_agent_source': 'api_gateway',
               'task_name': self.batch['task'], 'batch_name': self.batch['batch'],
               'platform': params.get('platform', 'custom'),
               'folder': f"{self.batch['prefix']}Data/{identifier}/", 'access_counter': '1',
               'generated': str(not params.get('identifier')).lower(), 'paid': 'false',
               'in_progress': 'true', 'position_current': '0', 'try_current': '1', 'try_left': str(allowed),
               'time_arrival': arrived, 'time_expiration': date_string(deadline),
               'time_expiration_nearest': nearest,
               'time_expired': 'false', 'time_update': arrived}
        for field in ('unit_id', 'token_input', 'token_output', 'time_completion', 'time_removal', 'identifiers_provided'):
            acl.pop(field, None)
        new_acl = 'attribute_not_exists(#unit)'
        if hit is None:
            status = '401' if available else '402'
            acl.update(status_code=status, in_progress='false')
            command = put(self.acl, acl, new_acl, {'#unit': 'unit_id'})
            self.transact([command])
            return {'state': 'blocked', 'status': status, 'time_expiration_nearest': nearest}

        acl.update({field: hit[field] for field in ('unit_id', 'token_input', 'token_output')})
        acl['status_code'] = '202'
        session = {'key': key, 'batch_key': self.batch['key'], **acl_key(acl), 'unit_id': hit['unit_id'],
                   'arrived': arrived, 'deadline': deadline, 'allowed': allowed, 'client': client,
                   'revision': 0, 'sequence': 0}
        revision = self.batch['revision']
        operations = [
            put(self.table, {**self.batch, 'revision': revision + 1}, '#revision = :expected',
                {'#revision': 'revision'}, {':expected': revision}),
            put(self.table, {'key': owner}),
            put(self.table, session),
            put(self.acl, acl, new_acl, {'#unit': 'unit_id'})
        ]
        if self.batch.get('shared_workers'):
            operations.append({'ConditionCheck': {
                'TableName': self.table, 'Key': attributes(self.admission_key()),
                'ConditionExpression': 'attribute_not_exists(paused) OR paused = :open',
                'ExpressionAttributeValues': attributes({':open': False})
            }})
        for row in expired:
            condition, names, values = match_acl(row)
            operations.append(put(self.acl, {**row, 'in_progress': 'false', 'time_expired': 'true',
                                             'time_removal': arrived, 'status_code': '400'},
                                  condition, names, values))
        if not self.transact(operations):
            if self.admissions_paused():
                return {'state': 'blocked', 'status': '403'}
            raise WorkerError(409, 'retry_request')
        return self.view(session, acl)

    def load(self, key, *, completion=False):
        session = self.get(self.table, {'key': key})
        if not session:
            return None, None
        if session['batch_key'] != self.batch['key']:
            raise WorkerError(404, 'invalid_link')
        grace = COMPLETION_GRACE_SECONDS if completion else 0
        if self.now >= session['deadline'] + grace:
            raise WorkerError(410, 'expired')
        acl = self.get(self.acl, acl_key(session))
        if not acl or acl.get('unit_id') != session['unit_id'] or acl.get('time_arrival') != session['arrived']:
            raise WorkerError(404, 'invalid_link')
        deadline = min(session['deadline'], timestamp(acl['time_expiration']))
        if self.now >= deadline:
            # Finish and the request for the completion code can straddle the deadline.
            if (self.now >= deadline + grace or acl['paid'] != 'true' or acl['in_progress'] != 'false'
                    or not timestamp(session['arrived']) <= timestamp(acl.get('time_completion')) < deadline):
                raise WorkerError(410, 'expired')
        return session, acl

    def view(self, session, acl):
        if acl['paid'] == 'true':
            state = 'paid'
        elif acl['status_code'] == '300':
            state = 'retry'
        else:
            state = 'active' if acl['in_progress'] == 'true' else 'failed'
        worker_acl = dict(acl)
        worker_acl.pop('token_output', None)
        return {'state': state, 'acl': worker_acl, 'allowed': int(session['allowed']), 'sequence': int(session['sequence'])}

    def completion_token(self, session, acl):
        if acl['paid'] != 'true' or acl['in_progress'] != 'false' or not acl.get('time_completion'):
            raise WorkerError(409, 'stale')
        result = {'token_output': acl['token_output']}
        scope = self.batch['key'].removeprefix('BATCH#')
        prolific = self.get(self.table, {'key': f'PROLIFIC#{scope}'})
        if prolific:
            self.verify_prolific_completion(session, acl)
            result['prolific_completion_code'] = prolific['code']
        return result

    def verify_prolific_completion(self, session, acl):
        required_documents = set(range(len(self.assigned_hit(session)['documents'])))
        saved_documents = set()
        finishes = set()
        passed_checks = set()
        after = None
        while True:
            page = self.records(session, after, for_worker=False)
            for record in page['records']:
                element = record.get('element')
                action = record.get('action')
                if element == 'document' and action in ('Back', 'Next', 'Finish'):
                    saved_documents.add(int(record['index']))
                if record['try'] != acl['try_current']:
                    continue
                sequence = int(record['sequence_number'])
                if element in ('document', 'questionnaire') and action == 'Finish':
                    finishes.add(sequence)
                elif element == 'checks':
                    checks = json.loads(record['data']).get('checks') or {}
                    gold = checks.get('goldChecks')
                    if (checks.get('globalOutcome') is True and checks.get('globalFormValidity') is True
                            and checks.get('timeSpentCheck') is True
                            and isinstance(gold, list) and all(check is True for check in gold)):
                        passed_checks.add(sequence)
            after = page['after']
            if after is None:
                break
        # A retry can reuse a response saved in an earlier attempt.
        if not required_documents.issubset(saved_documents) or not any(
                sequence + 1 in passed_checks for sequence in finishes):
            raise WorkerError(409, 'stale')

    def assigned_hit(self, session):
        for hit in self.config('hits.json'):
            if hit['unit_id'] == session['unit_id']:
                return {key: value for key, value in hit.items() if key != 'token_output'}
        raise WorkerError(404, 'invalid_link')

    def setup(self, session, acl):
        if self.view(session, acl)['state'] not in ('active', 'retry'):
            raise WorkerError(409, 'stale')
        filenames = ('task.json', 'instructions_general.json', 'search_engine.json',
                     'questionnaires.json', 'instructions_evaluation.json', 'dimensions.json')
        # Fetch the worker configuration together with the assigned HIT.
        with ThreadPoolExecutor(max_workers=7) as executor:
            hit = executor.submit(self.assigned_hit, session)
            settings, general, search, questionnaires, evaluation, dimensions = executor.map(self.config, filenames)
            assigned = hit.result()
            filter_documents(assigned, settings)
            return {'hit': assigned, 'task_settings': settings, 'general_instructions': general,
                    'search_engine_settings': search, 'questionnaires': questionnaires,
                    'evaluation_instructions': evaluation, 'dimensions': dimensions}

    def change(self, session, acl, changes, *, client=None, sequence=None, records=()):
        next_session = {**session, 'revision': session['revision'] + 1}
        if client is not None:
            next_session['client'] = client
        if sequence is not None:
            next_session['sequence'] = sequence
        condition, names, values = match_acl(acl)
        next_acl = {**acl, **changes, 'time_update': date_string(self.now)}
        operations = [
            put(self.table, next_session, '#revision = :expected', {'#revision': 'revision'},
                {':expected': session['revision']}),
            put(self.acl, next_acl, condition, names, values),
            *records
        ]
        if not self.transact(operations):
            raise WorkerError(409, 'retry_request')
        return self.view(next_session, next_acl)

    def open(self, session, acl, client):
        if acl['paid'] != 'true' and acl['in_progress'] == 'true':
            status = self.eligible(self.config('workers.json'), acl['identifier'], acl['ip_address'])
            if status:
                return {'state': 'blocked', 'status': status}
        if session['client'] == client:
            return self.view(session, acl)
        return self.change(session, acl, {'access_counter': str(int(acl['access_counter']) + 1)}, client=client)

    def prefix(self, session):
        return f"{session['identifier']}-{session['ip_address']}-{session['unit_id']}-"

    def records(self, session, after, *, for_worker=True):
        prefix = self.prefix(session)
        arguments = {}
        if after is not None:
            if not isinstance(after, str) or not after.startswith(prefix):
                raise WorkerError(400, 'invalid')
            arguments['ExclusiveStartKey'] = attributes({'identifier': session['identifier'], 'sequence': after})
        page = self.db.query(
            TableName=self.data, ConsistentRead=True, Limit=32,
            KeyConditionExpression='#identifier = :identifier AND begins_with(#sequence, :prefix)',
            ExpressionAttributeNames={'#identifier': 'identifier', '#sequence': 'sequence'},
            ExpressionAttributeValues=attributes({':identifier': session['identifier'], ':prefix': prefix}),
            **arguments
        )
        records = [read_item(item) for item in page['Items']]
        settings = None
        for record in records:
            if for_worker and record.get('element') in ('data', 'checks'):
                # Apply the current policy even to snapshots saved before the restriction.
                if settings is None:
                    settings = self.config('task.json')
                data = json.loads(record['data'])
                filter_documents(data, settings, saved=True)
                for fields in (data.get('task'), (data.get('worker') or {}).get('paramsFetched')):
                    if isinstance(fields, dict):
                        fields.pop('token_output', None)
                record['data'] = json.dumps(data, ensure_ascii=False, separators=(',', ':'))
        return {'records': records,
                'after': page.get('LastEvaluatedKey', {}).get('sequence', {}).get('S')}

    def save(self, session, acl, request):
        operation = request['operation']
        attempt = int(acl['try_current'])
        sequence = int(session['sequence'])
        position = int(acl['position_current'])
        state = self.view(session, acl)['state']
        if request.get('attempt') != attempt:
            raise WorkerError(409, 'stale')
        if operation == 'retry':
            if state != 'retry' or attempt >= session['allowed']:
                raise WorkerError(409, 'stale')
            return self.change(session, acl, {'try_current': str(attempt + 1),
                                             'try_left': str(session['allowed'] - attempt),
                                             'status_code': '202'})

        records = request.get('records')
        if not isinstance(records, list) or not 1 <= len(records) <= 2:
            raise WorkerError(400, 'invalid')
        if operation == 'comment':
            if state != 'paid' or len(records) != 1:
                raise WorkerError(409, 'stale')
            elements = ('comment',)
        elif state != 'active':
            raise WorkerError(409, 'stale')
        else:
            elements = ('data', 'questionnaire', 'document', 'checks')
        if operation == 'snapshot' and (len(records) != 1 or request.get('position') != position
                                        or request.get('sequence') != sequence):
            return self.view(session, acl)

        changes = {}
        if operation == 'save':
            next_position = request.get('position', position)
            if type(next_position) is not int or not 0 <= next_position <= 100_000:
                raise WorkerError(400, 'invalid')
            changes['position_current'] = str(next_position)
            if 'successful' in request:
                successful = request['successful']
                if type(successful) is not bool:
                    raise WorkerError(400, 'invalid')
                left = int(session['allowed']) - attempt
                changes.update(time_completion=date_string(self.now), paid=str(successful).lower(),
                               in_progress=str(not successful and left > 0).lower(),
                               try_left=str(left) if not successful else acl['try_left'],
                               status_code='200' if successful else '300' if left > 0 else '301')
        operations = []
        for record in records:
            info = record.get('info') if isinstance(record, dict) else None
            if not isinstance(info, dict) or info.get('element') not in elements:
                raise WorkerError(400, 'invalid')
            if operation == 'snapshot' and (info['element'] != 'document' or info.get('action') != 'Update'):
                raise WorkerError(400, 'invalid')
            if info['element'] == 'data' and (sequence != 0 or len(records) != 1 or 'successful' in request):
                raise WorkerError(409, 'stale')
            info.update({'try': attempt, 'sequence': sequence})
            # Keep the ACL/Data format used by the dashboard and the downloader.
            data = json.dumps(record, ensure_ascii=False, separators=(',', ':'))
            if len(data.encode()) > 395_000:
                raise WorkerError(413, 'too_large')
            item = {'identifier': session['identifier'], 'sequence': f'{self.prefix(session)}{attempt}-{sequence}',
                    'time': date_string(self.now), 'data': data,
                    'try': str(attempt), 'sequence_number': str(sequence), 'element': info['element']}
            item.update({field: str(info[field]) for field in ('action', 'index', 'access') if field in info})
            operations.append(put(self.data, item, 'attribute_not_exists(#identifier) OR #action = :snapshot',
                                  {'#identifier': 'identifier', '#action': 'action'}, {':snapshot': 'Update'}))
            sequence += int(operation != 'snapshot')
        return self.change(session, acl, changes, sequence=sequence, records=operations)


def reply(status, body):
    return {'statusCode': status, 'headers': {'Content-Type': 'application/json', 'Cache-Control': 'no-store'},
            'body': json.dumps(body, default=str)}


def handler(event, _context):
    try:
        scope = (event.get('pathParameters') or {}).get('batch', '')
        context = event['requestContext']
        route = event.get('routeKey')
        if route not in (ROUTE, SHARED_ROUTE) or not re.fullmatch(r'[a-f0-9]{32}', scope):
            raise WorkerError(404, 'invalid_link')
        table = os.environ['RESUME_TABLE']
        db = aws_client('dynamodb')
        batch = db.get_item(TableName=table, Key=attributes({'key': f'BATCH#{scope}'}), ConsistentRead=True)
        principal = context.get('authorizer', {}).get('iam', {}).get('userArn', '')
        if not batch.get('Item'):
            raise WorkerError(404, 'invalid_link')
        batch = read_item(batch['Item'])
        shared = batch.get('shared_workers') is True
        if shared != (route == SHARED_ROUTE) or not principal.startswith(batch['principal']):
            raise WorkerError(403, 'forbidden')
        body = event.get('body') or ''
        if event.get('isBase64Encoded'):
            body = base64.b64decode(body, validate=True).decode()
        if len(body.encode()) > 800_000:
            raise WorkerError(413, 'too_large')
        request = json.loads(body)
        if (not isinstance(request, dict) or not isinstance(request.get('code'), str)
                or not TOKEN.fullmatch(request['code']) or not isinstance(request.get('client'), str)
                or not TOKEN.fullmatch(request['client'])):
            raise WorkerError(400, 'invalid')
        key = f"LINK#{digest(request['code'])}"
        client = request['client']
        participation = Participation(db, aws_client('s3'), table, os.environ['TASK_BUCKET'], batch)
        operation = request.get('operation')
        session, acl = participation.load(key, completion=operation == 'completion_token')
        if session is None:
            if operation != 'start':
                raise WorkerError(404, 'invalid_link')
            ip = str(ip_address(context['http']['sourceIp']))
            result = participation.start(key, client, request.get('params', {}), ip,
                                         context['http'].get('userAgent', '')[:4096])
        elif operation in ('start', 'open'):
            result = participation.open(session, acl, client)
        elif client != session['client']:
            raise WorkerError(409, 'stale')
        elif operation == 'completion_token':
            result = participation.completion_token(session, acl)
        elif operation == 'setup' and shared:
            result = participation.setup(session, acl)
        elif operation == 'hit':
            result = participation.assigned_hit(session)
            filter_documents(result, participation.config('task.json'))
        elif operation == 'records':
            result = participation.records(session, request.get('after'))
        elif operation in ('save', 'snapshot', 'comment', 'retry'):
            result = participation.save(session, acl, request)
        else:
            raise WorkerError(400, 'invalid')
        return reply(200, result)
    except WorkerError as error:
        return reply(error.status, {'error': error.code})
    except (ValueError, UnicodeError):
        return reply(400, {'error': 'invalid'})
    except ClientError as error:
        print(f"Worker storage error: {error.response['Error']['Code']}")
        return reply(503, {'error': 'unavailable'})
