import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone

from botocore.exceptions import ClientError

from domain.constants import EXEC_ACCOUNT_LOCK_SECONDS
from . import db, execution_config


def table():
    if not db.is_dynamo_enabled():
        raise ValueError('Durable DynamoDB storage is required for order execution')
    return db._get_table()


def clean(item):
    return db.dynamo_to_native({key: value for key, value in item.items() if key not in ('PK', 'SK')})


def key(user_id, suffix):
    return {'PK': f'AUTOMATION#{user_id}', 'SK': suffix}


def get(user_id, suffix):
    item = table().get_item(Key=key(user_id, suffix), ConsistentRead=True).get('Item')
    return clean(item) if item else None


def listing(user_id, prefix):
    query = {'KeyConditionExpression': 'PK = :pk AND begins_with(SK, :prefix)',
             'ExpressionAttributeValues': {':pk': f'AUTOMATION#{user_id}', ':prefix': prefix},
             'ConsistentRead': True}
    items = []
    while True:
        page = table().query(**query)
        items.extend(clean(item) for item in page.get('Items', []))
        if 'LastEvaluatedKey' not in page:
            return items
        query['ExclusiveStartKey'] = page['LastEvaluatedKey']


def scoped_get(user_id, suffix):
    item = get(user_id, suffix)
    if item is not None and not execution_config.matches_record(item):
        raise ValueError('Record belongs to a different broker account or environment')
    return item


def scoped_listing(user_id, prefix):
    return [item for item in listing(user_id, prefix) if execution_config.matches_record(item)]


def put_plan(user_id, plan, expected_version=None):
    item = {**key(user_id, f"PLAN#{plan['plan_id']}"), **plan,
            'version': (expected_version or 0) + 1, 'updated_at': datetime.now(timezone.utc).isoformat()}
    args = {'Item': db._convert_value(item)}
    if expected_version is None:
        args['ConditionExpression'] = 'attribute_not_exists(PK)'
    else:
        args.update(ConditionExpression='version = :v', ExpressionAttributeValues={':v': expected_version})
    table().put_item(**args)
    return clean(item)


def put_evaluation(user_id, evaluation, account_id):
    from .execution_diagnostics import require_writable
    require_writable()
    suffix = f"EVALUATION#{evaluation['plan_id']}#{evaluation['checked_at']}#{evaluation['evaluation_id']}"
    item = {**key(user_id, suffix), **evaluation, 'account_id': account_id}
    table().put_item(Item=db._convert_value(item), ConditionExpression='attribute_not_exists(PK)')


def plan_evaluations(user_id, plan_id, limit):
    prefix = f'EVALUATION#{plan_id}#'
    page = table().query(KeyConditionExpression='PK = :pk AND begins_with(SK, :prefix)',
                         ExpressionAttributeValues={':pk': f'AUTOMATION#{user_id}', ':prefix': prefix},
                         ConsistentRead=True, ScanIndexForward=False, Limit=limit)
    return [clean(item) for item in page.get('Items', []) if execution_config.matches_record(clean(item))]


def claim_attempt(user_id, request_id, decision):
    try:
        table().put_item(Item=db._convert_value({**key(user_id, f'ATTEMPT#{request_id}'), **decision}),
                         ConditionExpression='attribute_not_exists(PK)')
        return True
    except ClientError as exc:
        if exc.response['Error']['Code'] != 'ConditionalCheckFailedException':
            raise
        return False


def save_attempt(user_id, request_id, decision):
    table().put_item(Item=db._convert_value({**key(user_id, f'ATTEMPT#{request_id}'), **decision}),
                     ConditionExpression='attribute_exists(PK)')


def save_trade_snapshot(user_id, decision, trade, status, warning=None):
    values = {':trade': db._convert_value(trade), ':status': status, ':expected': decision['status'],
              ':trade_id': decision['trade_id']}
    update = 'SET broker_trade = :trade, #status = :status'
    if warning:
        values[':warning'] = warning
        update += ', status_warning = :warning'
    else:
        update += ' REMOVE status_warning'
        if decision['status'] == 'NEEDS_REVIEW' and status != 'NEEDS_REVIEW':
            update += ', execution_blocked'
    condition = 'attribute_exists(PK) AND #status = :expected AND trade_id = :trade_id'
    previous = (decision.get('broker_trade') or {}).get('refreshed_at')
    if previous:
        condition += ' AND broker_trade.refreshed_at = :previous'
        values[':previous'] = previous
    else:
        condition += ' AND attribute_not_exists(broker_trade.refreshed_at)'
    try:
        table().update_item(Key=key(user_id, f"ATTEMPT#{decision['request_id']}"),
                            UpdateExpression=update,
                            ConditionExpression=condition,
                            ExpressionAttributeNames={'#status': 'status'}, ExpressionAttributeValues=values)
        return True
    except ClientError as exc:
        if exc.response['Error']['Code'] != 'ConditionalCheckFailedException':
            raise
        return False


def save_management_warning(user_id, decision, warning):
    values = {':trade': decision['trade_id'], ':account': decision['account_id']}
    if warning:
        values.update({':warning': warning, ':checked': datetime.now(timezone.utc).isoformat()})
        update = 'SET management_warning = :warning, management_checked_at = :checked'
    else:
        update = 'REMOVE management_warning'
    table().update_item(Key=key(user_id, f"ATTEMPT#{decision['request_id']}"), UpdateExpression=update,
                        ConditionExpression='trade_id = :trade AND account_id = :account', ExpressionAttributeValues=values)


def claim_action(user_id, action):
    try:
        table().put_item(Item=db._convert_value({**key(user_id, f"ACTION#{action['action_id']}"), **action}),
                         ConditionExpression='attribute_not_exists(PK)')
        return True
    except ClientError as exc:
        if exc.response['Error']['Code'] != 'ConditionalCheckFailedException':
            raise
        return False


def update_action(user_id, action, expected='SUBMITTING'):
    table().put_item(Item=db._convert_value({**key(user_id, f"ACTION#{action['action_id']}"), **action}),
                     ConditionExpression='#state = :state', ExpressionAttributeNames={'#state': 'state'},
                     ExpressionAttributeValues={':state': expected})


@contextmanager
def account_lock(account_id):
    scope = (account_id if execution_config.environment() == 'live' else f'practice#{account_id}') \
        if execution_config.broker() == 'oanda' else f'capital#{account_id}'
    lock_key = {'PK': f'PRACTICE_ACCOUNT#{scope}', 'SK': 'LOCK'}
    token = uuid.uuid4().hex
    expires = int(time.time()) + EXEC_ACCOUNT_LOCK_SECONDS
    table().put_item(Item={**lock_key, 'token': token, 'expires_at': expires},
                     ConditionExpression='attribute_not_exists(PK) OR expires_at < :now',
                     ExpressionAttributeValues={':now': int(time.time())})

    def verify():
        lock = table().get_item(Key=lock_key, ConsistentRead=True).get('Item', {})
        if lock.get('token') != token or int(time.time()) >= expires:
            raise ValueError('Account execution lock expired; no order may be submitted')

    try:
        yield verify
    finally:
        try:
            table().delete_item(Key=lock_key, ConditionExpression='#token = :token',
                                ExpressionAttributeNames={'#token': 'token'},
                                ExpressionAttributeValues={':token': token})
        except ClientError as exc:
            if exc.response['Error']['Code'] != 'ConditionalCheckFailedException':
                raise
