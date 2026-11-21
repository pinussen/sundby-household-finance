"""Automatic imports, remaining review and migrations use invented data only."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import UTC, date, datetime, timedelta
from importlib.resources import as_file, files
from uuid import uuid4

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import func, select

from household_finance import sync_service
from household_finance.forecast import build_overview
from household_finance.import_models import CurrentRecord, ImportPreview, RecordObservation
from household_finance.import_service import load_account_data
from household_finance.migrations import upgrade_database
from household_finance.sync_models import SyncDraft, SyncMatch
from household_finance.sync_schema import SyncError
from test_sync_service import _account, _count, _issue, _payload, _preview, ACTOR


def payload(rows=1, *, later=0, **changes):
    value = _payload(rows)
    value['observation']['schema_version'] = 'sundby-seb-read-v2'
    value['observation']['parser_version'] = 'seb-dom-probe-v2'
    value['observation']['observed_at'] = (datetime.now(UTC) - timedelta(seconds=10) + timedelta(seconds=later)).isoformat(timespec='milliseconds').replace('+00:00', 'Z')
    for row in value['observation']['records']:
        row.update({'reference': None, 'displayed_date': '2034-07-17', 'date_kind': 'bank_payment_date',
                    'status_original': None, **changes})
    return value


def upload(database, issued, value):
    return sync_service.receive_observation(database, issued['token'], value)


def test_automatic_repeat_reordered_rows_currency_fallback_and_history(storage):
    database, _ = storage
    issued = _issue(database)
    first = payload(2)
    first['observation']['records'][1].update(counterparty='Invented second supplier', amount_minor='207005')
    result = upload(database, issued, first)
    assert result['status'] == 'committed'
    assert result['summary'] == dict(new=2, updated=0, unchanged=0, needs_review=0)
    assert _count(database, CurrentRecord) == _count(database, RecordObservation) == 2
    assert upload(database, issued, first) == {**result, 'replayed': True}
    second = deepcopy(first)
    second['upload_id'] = str(uuid4())
    second['observation']['observed_at'] = payload(later=2)['observation']['observed_at']
    second['observation']['records'].reverse()
    for index, row in enumerate(second['observation']['records'], 1):
        row['row_index'] = index
    again = upload(database, issued, second)
    assert again['summary'] == dict(new=0, updated=0, unchanged=2, needs_review=0)
    assert _count(database, CurrentRecord) == _count(database, RecordObservation) == 2
    result_data = load_account_data(database, issued['capability']['account_id'])
    assert all(record['currency'] == 'SEK' for record in result_data['records'])
    assert 'PLAN_CURRENCY_ASSUMED' in result_data['collections'][0]['warnings']
    assert sync_service.list_drafts(database, ACTOR) == []


def test_mixed_rows_only_remaining_review_and_manual_identity_is_remembered(storage):
    database, _ = storage
    issued = _issue(database)
    first = payload()
    upload(database, issued, first)
    mixed = payload(2, later=1)
    mixed['observation']['records'][0]['counterparty'] = 'Invented new supplier'
    mixed['observation']['records'][1]['amount_minor'] = '333333'
    received = upload(database, issued, mixed)
    assert received['summary'] == dict(new=1, updated=0, unchanged=0, needs_review=1)
    job = sync_service.get_draft(database, received['draft_id'], ACTOR)
    assert job['currency'] == 'SEK'
    assert [row['row_index'] for row in job['observation']['records']] == [2]
    assert job['review_reasons'] == {'2': 'CHANGED_FIELDS'}
    preview = _preview(database, received['draft_id'])
    sync_service.commit_draft(database, received['draft_id'], preview['preview_id'], ACTOR)
    retry = upload(database, issued, mixed)
    assert retry['summary'] == dict(new=2, updated=0, unchanged=0, needs_review=0)
    assert retry['status'] == 'committed'
    next_read = deepcopy(mixed)
    next_read['upload_id'] = str(uuid4())
    next_read['observation']['observed_at'] = payload(later=2)['observation']['observed_at']
    next_result = upload(database, issued, next_read)
    assert next_result['summary']['new'] == 0
    assert next_result['summary']['needs_review'] == 0
    assert _count(database, CurrentRecord) == 3


def test_foreign_currency_and_missing_identity_remain_reviewable(storage):
    database, _ = storage
    issued = _issue(database)
    value = payload(2)
    value['observation']['records'][0]['currency'] = 'EUR'
    value['observation']['records'][1]['counterparty'] = None
    result = upload(database, issued, value)
    assert result['summary']['needs_review'] == 2
    job = sync_service.get_draft(database, result['draft_id'], ACTOR)
    assert job['review_reasons'] == {'1': 'UNSUPPORTED_CURRENCY', '2': 'MISSING_FIELDS'}
    assert job['observation']['records'][0]['currency'] == 'EUR'
    assert _count(database, CurrentRecord) == 0


def test_v2_status_must_match_exact_allowlisted_text(storage):
    database, _ = storage
    issued = _issue(database)
    for label, state in [('Ej betald', 'booked'), ('Behandlad', 'booked'), ('Signerat kanske', 'scheduled')]:
        value = payload(status_original=label, payment_state=state)
        with pytest.raises(SyncError, match='SYNC_INVALID_INPUT'):
            upload(database, issued, value)
    valid = payload(status_original='Godkänd för betalning', payment_state='scheduled')
    upload(database, issued, valid)
    record = load_account_data(database, issued['capability']['account_id'])['records'][0]
    assert record['payment_state'] == 'scheduled'
    assert record['status_original'] == 'Godkänd för betalning'


def test_two_competing_references_cannot_claim_one_legacy_blank_reference(storage):
    database, _ = storage
    issued = _issue(database)
    first = payload()
    upload(database, issued, first)
    value = payload(2, later=1)
    value['observation']['records'][0]['reference'] = '000471001'
    value['observation']['records'][1]['reference'] = '000471019'
    result = upload(database, issued, value)
    assert result['summary'] == dict(new=0, updated=0, unchanged=0, needs_review=2)
    assert _count(database, CurrentRecord) == 1


def test_old_key_and_old_receipt_contract_survive_0004_upgrade(storage):
    database, _ = storage
    issued = _issue(database)
    with as_file(files('household_finance').joinpath('alembic')) as path:
        config = Config()
        config.set_main_option('script_location', str(path).replace('%', '%%'))
        with database.engine.begin() as connection:
            config.attributes['connection'] = connection
            command.downgrade(config, '0003_extension_sync')
    upgrade_database(database)
    legacy = _payload()
    legacy['observation']['records'][0].update(displayed_date='2034-07-17', date_kind='bank_payment_date')
    result = upload(database, issued, legacy)
    assert set(result) == {'draft_id', 'status', 'replayed'}
    assert result['status'] == 'committed'
    modern = payload(later=2)
    result2 = upload(database, issued, modern)
    assert result2['summary']['new'] == 0
    assert _count(database, CurrentRecord) == 1


def test_parallel_new_upload_ids_share_one_financial_identity(storage):
    database, _ = storage
    issued = _issue(database)
    values = [payload(), payload(later=1)]
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda value: upload(database, issued, value), values))
    assert sum(item['summary']['new'] for item in results) == 1
    assert sum(item['summary']['unchanged'] for item in results) == 1
    assert _count(database, CurrentRecord) == 1
    assert _count(database, SyncMatch) == 1


def test_failure_rolls_back_financial_rows_draft_and_matching_memory(storage, monkeypatch):
    database, _ = storage
    issued = _issue(database)
    from household_finance import sync_auto
    original = sync_auto._remember
    def fail(*args, **kwargs):
        original(*args, **kwargs)
        raise SyncError('SYNTHETIC_IMPORT_FAILURE')
    monkeypatch.setattr(sync_auto, '_remember', fail)
    with pytest.raises(SyncError, match='SYNTHETIC_IMPORT_FAILURE'):
        upload(database, issued, payload())
    assert _count(database, CurrentRecord) == _count(database, SyncDraft) == _count(database, SyncMatch) == 0


def test_unique_actual_payment_links_invoice_and_second_payment_needs_review(storage):
    database, _ = storage
    account = _account(database)
    invoices = _issue(database, account)
    upload(database, invoices, payload())
    payments = _issue(database, account, view_type='payments', source_account_alias='invented-debit-account')
    paid = payload(later=1, status_original='Signerad', payment_state='scheduled')
    received = upload(database, payments, paid)
    assert received['summary']['new'] == 1
    records = load_account_data(database, account)['records']
    invoice = next(row for row in records if row['record_type'] == 'invoice')
    payment = next(row for row in records if row['record_type'] == 'payment')
    assert payment['linked_invoice_id'] == invoice['record_id']
    data = load_account_data(database, account)
    overview = build_overview(data['records'], data['collections'], as_of=date(2034, 7, 16))
    assert overview['invoices'][0]['status'] == 'scheduled'
    assert overview['invoices'][0]['action_required'] is False
    assert overview['payment_schedule']['total_outgoing_minor'] == invoice['amount_minor']
    duplicate_orders = payload(2, later=2, status_original='Signerad', payment_state='scheduled')
    second = upload(database, payments, duplicate_orders)
    assert second['summary']['needs_review'] == 2
    assert _count(database, CurrentRecord) == 2


def test_invoice_after_unlinked_payment_requires_review_without_second_cost(storage):
    database, _ = storage
    account = _account(database)
    payments = _issue(database, account, view_type='payments', source_account_alias='invented-debit-account')
    upload(database, payments, payload(status_original='Signerad', payment_state='scheduled'))
    invoices = _issue(database, account)
    result = upload(database, invoices, payload(later=1))
    assert result['summary'] == dict(new=0, updated=0, unchanged=0, needs_review=1)
    job = sync_service.get_draft(database, result['draft_id'], ACTOR)
    assert job['review_reasons'] == {'1': 'CROSS_VIEW_AMBIGUOUS'}
    records = load_account_data(database, account)['records']
    assert len(records) == 1 and records[0]['record_type'] == 'payment'
