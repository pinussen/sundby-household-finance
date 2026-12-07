"""SEB upcoming-view semantics from independently invented observations only."""

from copy import deepcopy
from datetime import date
from uuid import uuid4

import pytest

from household_finance.forecast import build_overview
from household_finance.import_models import CurrentRecord, RecordObservation
from household_finance.import_service import load_account_data
from household_finance import sync_service
from household_finance.sync_models import SyncDraft
from household_finance.sync_schema import (
    UPCOMING_PROVENANCE, UPCOMING_REASON, SyncError, UploadInput, parse_input,
)
from test_sync_automatic import payload, upload
from test_sync_service import ACTOR, _account, _count, _issue, _review
from test_sync_web import sync_panel, login, issue, send


def upcoming(rows=1, *, later=1, **changes):
    value = payload(rows, later=later, payment_state='scheduled', status_original=None, **changes)
    value['observation'].update(schema_version='sundby-seb-read-v3', parser_version='seb-dom-probe-v3',
                                view_type='payments', evidence_scope='seb_upcoming_domestic')
    return value


def _payments(database, account=None):
    return _issue(database, account, view_type='payments', source_account_alias='invented-outgoing-account')


@pytest.mark.parametrize("scope", ["seb_upcoming_domestic","seb_account_upcoming"])
def test_upcoming_links_invoice_and_keeps_unrelated_fees_and_loan_in_forecast(storage,scope):
    database, _ = storage
    account = _account(database)
    invoices = _issue(database, account)
    upload(database, invoices, payload())
    payments = _payments(database, account)
    value = upcoming(3)
    value["observation"]["evidence_scope"] = scope
    value['observation']['records'][1].update(counterparty='Invented account service fee', amount_minor='3900')
    value['observation']['records'][2].update(counterparty='Invented loan repayment', amount_minor='543210')
    result = upload(database, payments, value)
    assert result['status'] == 'committed'
    assert result['summary'] == dict(new=3, updated=0, unchanged=0, needs_review=0)
    data = load_account_data(database, account)
    invoice = next(row for row in data['records'] if row['record_type'] == 'invoice')
    orders = [row for row in data['records'] if row['record_type'] == 'payment']
    assert len(orders) == 3
    assert sum(row['linked_invoice_id'] == invoice['record_id'] for row in orders) == 1
    assert all(row['payment_state'] == 'scheduled' and row['direction'] == 'out' for row in orders)
    assert all(row['status_original'] is None and row['derived_rule'] is None for row in orders)
    from household_finance.sync_schema import UPCOMING_EVIDENCE
    reason, provenance = UPCOMING_EVIDENCE[scope]
    assert all(provenance in row['assumptions'] for row in orders)
    collection = next(row for row in data['collections'] if row['view_type'] == 'payments')
    assert collection['coverage']['reason'] == reason
    assert collection['coverage']['state'] == 'partial'
    overview = build_overview(data['records'], data['collections'], as_of=date(2034, 7, 16))
    assert overview['invoices'][0]['status'] == 'scheduled'
    assert overview['invoices'][0]['action_required'] is False
    assert overview['payment_schedule']['total_outgoing_minor'] == 847160
    assert len(overview['events']) == 3
    assert all(not event['estimated'] and 'registered' in event['scenarios'] for event in overview['events'])
    assert upload(database, payments, value) == {**result, 'replayed': True}
    again = deepcopy(value)
    again['upload_id'] = str(uuid4())
    again['observation']['observed_at'] = upcoming(later=3)['observation']['observed_at']
    again['observation']['evidence_scope'] = 'seb_upcoming_domestic'
    repeated = upload(database, payments, again)
    assert repeated['summary'] == dict(new=0, updated=0, unchanged=3, needs_review=0)
    assert _count(database, CurrentRecord) == _count(database, RecordObservation) == 4


def test_upcoming_cannot_use_invoice_key_or_omit_account_scope(storage):
    database, _ = storage
    invoices = _issue(database)
    with pytest.raises(SyncError) as error:
        upload(database, invoices, upcoming())
    assert error.value.code == 'SYNC_VIEW_MISMATCH' and error.value.status == 400
    assert _count(database, CurrentRecord) == _count(database, SyncDraft) == 0
    with pytest.raises(SyncError, match='SYNC_INVALID_INPUT'):
        _issue(database, invoices['capability']['account_id'], view_type='payments', source_account_alias=None)


@pytest.mark.parametrize('location,key,value', [
    ('observation', 'evidence_scope', None),
    ('observation', 'evidence_scope', 'invented_other_view'),
    ('observation', 'view_type', 'unclassified'),
    ('observation', 'parser_version', 'seb-dom-probe-v2'),
    ('observation', 'balances', []),
    ('row', 'counterparty', None),
    ('row', 'amount_minor', None),
    ('row', 'amount_minor', '0'),
    ('row', 'amount_minor', '-100'),
    ('row', 'displayed_date', None),
    ('row', 'date_kind', 'unknown'),
    ('row', 'date_kind', 'invoice_due_date'),
    ('row', 'payment_state', 'booked'),
    ('row', 'status_original', 'Signerad'),
    ('row', 'direction', 'in'),
    ('row', 'balance_minor', '100000'),
    ('row', 'source_record_id', 'invented-bank-id'),
])
def test_upcoming_format_rejects_claims_outside_identified_outgoing_view(location, key, value):
    observation = upcoming()
    target = observation['observation'] if location == 'observation' else observation['observation']['records'][0]
    target[key] = value
    with pytest.raises(SyncError, match='SYNC_INVALID_INPUT'):
        parse_input(observation, UploadInput)


def test_upcoming_requires_scope_and_legacy_versions_cannot_add_it():
    value = upcoming()
    del value['observation']['evidence_scope']
    with pytest.raises(SyncError, match='SYNC_INVALID_INPUT'):
        parse_input(value, UploadInput)
    for version in ('v1', 'v2'):
        value = payload()
        value['observation'].update(schema_version='sundby-seb-read-' + version,
                                    parser_version='seb-dom-probe-' + version)
        if version == 'v1':
            del value['observation']['records'][0]['reference']
        assert parse_input(value, UploadInput).observation.view_type == 'unclassified'
        for scope in (None, 'seb_upcoming_domestic'):
            value['observation']['evidence_scope'] = scope
            with pytest.raises(SyncError, match='SYNC_INVALID_INPUT'):
                parse_input(value, UploadInput)
    explicit = upcoming(reference='000481510')
    assert parse_input(explicit, UploadInput).observation.records[0].reference == '000481510'


def test_name_difference_is_reviewed_and_explicit_link_is_remembered(storage):
    database, _ = storage
    account = _account(database)
    invoices = _issue(database, account)
    upload(database, invoices, payload(counterparty='Invented Supplier AB BG 100-0001'))
    invoice = load_account_data(database, account)['records'][0]
    payments = _payments(database, account)
    value = upcoming(counterparty='Invented Supplier AB')
    result = upload(database, payments, value)
    assert result['summary'] == dict(new=0, updated=0, unchanged=0, needs_review=1)
    assert _count(database, CurrentRecord) == 1
    draft = sync_service.get_draft(database, result['draft_id'], ACTOR)
    assert draft['review_reasons'] == {'1': 'CROSS_VIEW_AMBIGUOUS'}
    reviewed = _review(draft)
    reviewed['records'][0]['record'].update(payment_state='scheduled', bank_payment_date='2034-07-17')
    reviewed['records'][0]['linked_invoice_id'] = invoice['record_id']
    preview = sync_service.preview_draft(database, draft['id'], reviewed, ACTOR)
    assert UPCOMING_PROVENANCE in preview['records'][0]['assumptions']
    assert preview['collections'][0]['coverage']['reason'] == UPCOMING_REASON
    sync_service.commit_draft(database, draft['id'], preview['preview_id'], ACTOR)
    again = deepcopy(value)
    again['upload_id'] = str(uuid4())
    again['observation']['observed_at'] = upcoming(later=3)['observation']['observed_at']
    repeated = upload(database, payments, again)
    assert repeated['summary'] == dict(new=0, updated=0, unchanged=1, needs_review=0)
    data = load_account_data(database, account)
    assert len(data['records']) == 2
    order = next(row for row in data['records'] if row['record_type'] == 'payment')
    assert order['linked_invoice_id'] == invoice['record_id']
    assert UPCOMING_PROVENANCE in order['assumptions']
    overview = build_overview(data['records'], data['collections'], as_of=date(2034, 7, 16))
    assert overview['invoices'][0]['status'] == 'scheduled'
    assert overview['payment_schedule']['total_outgoing_minor'] == 300050


def test_upcoming_changes_unknown_payment_to_scheduled_and_retains_provenance(storage):
    database, _ = storage
    payments = _payments(database)
    upload(database, payments, payload())
    result = upload(database, payments, upcoming())
    assert result['summary'] == dict(new=0, updated=1, unchanged=0, needs_review=0)
    data = load_account_data(database, payments['capability']['account_id'])
    assert data['records'][0]['payment_state'] == 'scheduled'
    assert UPCOMING_PROVENANCE in data['records'][0]['assumptions']
    failed = payload(later=3, payment_state='failed', status_original='Avvisad')
    upload(database, payments, failed)
    after = load_account_data(database, payments['capability']['account_id'])['records'][0]
    assert after['payment_state'] == 'failed'
    assert UPCOMING_PROVENANCE in after['assumptions']


def test_identical_outgoing_rows_remain_separate_and_disappearance_does_not_settle(storage):
    database, _ = storage
    payments = _payments(database)
    result = upload(database, payments, upcoming(2))
    assert result['summary']['new'] == 2
    again = upload(database, payments, upcoming(2, later=2))
    assert again['summary']['unchanged'] == 2
    smaller = upload(database, payments, upcoming(1, later=3))
    assert smaller['summary']['unchanged'] == 1
    records = load_account_data(database, payments['capability']['account_id'])['records']
    assert len(records) == 2
    assert all(row['payment_state'] == 'scheduled' for row in records)


def test_upcoming_http_view_mismatch_and_scoped_success(sync_panel):
    client, sender, _, database, account = sync_panel
    headers = login(client)
    wrong = issue(client, headers, account)
    value = upcoming()
    rejected = send(sender, wrong['token'], value)
    assert rejected.status_code == 400
    assert rejected.json() == {'error': 'SYNC_VIEW_MISMATCH'}
    assert _count(database, CurrentRecord) == _count(database, SyncDraft) == 0
    right = issue(client, headers, account, view_type='payments', source_account_alias='invented-debit-account')
    accepted = send(sender, right['token'], value)
    assert accepted.status_code == 201, accepted.json()
    assert accepted.json()['status'] == 'committed'
    assert accepted.json()['summary'] == dict(new=1, updated=0, unchanged=0, needs_review=0)
    retry = send(sender, right['token'], value)
    assert retry.status_code == 200 and retry.json()['replayed'] is True
