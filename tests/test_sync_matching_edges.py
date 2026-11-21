"""Independent identity/recurrence checks using wholly invented observations."""

from copy import deepcopy
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from household_finance.import_service import commit_import, load_account_data, preview_import
from household_finance.models import Account
from household_finance.sync_service import issue_capability, receive_observation


ACTOR = "invented-match-reviewer"
PERSON = "invented-person-one"


def _stamp(seconds=60):
    return (datetime.now(UTC) - timedelta(seconds=seconds)).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _plan(database):
    with database.session() as session:
        plan = Account(alias="Invented matching plan " + uuid4().hex)
        session.add(plan)
    return plan.id


def _key(database, plan, **changes):
    return issue_capability(database, {
        "account_id": plan, "source": "seb", "source_user_alias": PERSON,
        "source_account_alias": None, "view_type": "invoices", **changes,
    }, ACTOR)["token"]


def _row(**changes):
    return {
        "row_index": 1, "counterparty": "Fiktiva Ängsverkstaden AB", "amount_minor": "73125",
        "currency": "SEK", "displayed_date": "2037-04-12", "date_kind": "bank_payment_date",
        "status_original": None, "payment_state": "unknown", "source_record_id": None,
        "reference": None, **changes,
    }


def _upload(database, token, rows=None, observed_at=None):
    records = [dict(row, row_index=index) for index, row in enumerate(rows or [_row()], 1)]
    return receive_observation(database, token, {
        "upload_id": str(uuid4()), "observation": {
            "schema_version": "sundby-seb-read-v2", "source": "seb", "parser_version": "seb-dom-probe-v2",
            "observed_at": observed_at or _stamp(), "view_type": "unclassified",
            "coverage": {"state": "partial", "rows_observed": len(records), "displayed_total": None,
                         "pagination_state": "unknown"},
            "records": records, "warnings": ["PARTIAL_COVERAGE"],
            "diagnostics": {"layout": "table", "recognized_rows": len(records), "rejected_rows": 0,
                            "has_iframes": False, "truncated": False},
        },
    })


def _records(database, plan):
    return load_account_data(database, plan)["records"]


def _seed_previous_extension_invoice(database, plan, *, incoming_payment=False):
    stamp = _stamp(3600)
    batch = {
        "schema_version": "1", "batch_id": "invented-reviewed-" + uuid4().hex,
        "source": "seb", "source_user_alias": PERSON, "captured_at": stamp,
        # Match the old extension review's private-runtime metadata. Every value
        # here is still independently invented; no real runtime data is read.
        "parser_version": "extension-review-v1", "data_classification": "private",
        "collections": [{
            "view_type": "payments" if incoming_payment else "invoices", "observed_at": stamp,
            "scope": {"source_account_alias": "invented-outgoing-account" if incoming_payment else None},
            "coverage": {"state": "partial", "rows_observed": 1, "displayed_total": None, "pagination_state": "unknown"},
            "records": [{
                "source_record_id": "local-extension-v1:" + uuid4().hex,
                "observed_at": stamp, "evidence_kind": "manual", "counterparty": "Fiktiva Ängsverkstaden AB",
                "amount_minor": 73125, "currency": "SEK",
                **({"record_type": "payment", "direction": "in", "payment_state": "scheduled", "bank_payment_date": "2037-04-12"}
                   if incoming_payment else {"record_type": "invoice", "invoice_due_date": "2037-04-12",
                                             "invoice_state": "open", "payment_state": "not_scheduled"}),
            }],
        }],
    }
    preview = preview_import(database, batch, plan, ACTOR, confirm_account_mapping=True)
    commit_import(database, preview["preview_id"], ACTOR)
    return _records(database, plan)[0]["record_id"]


def test_previous_manual_extension_record_is_found_despite_date_column_kind(storage):
    database, _ = storage
    plan = _plan(database)
    existing_id = _seed_previous_extension_invoice(database, plan)
    token = _key(database, plan)
    _upload(database, token, [_row(counterparty="  FIKTIVA   ÄNGSVERKSTADEN AB ")])
    records = _records(database, plan)
    assert len(records) == 1
    assert records[0]["record_id"] == existing_id
    assert records[0]["amount_minor"] == 73125


def test_replacement_keys_repeat_same_person_but_different_inboxes_do_not_merge(storage):
    database, _ = storage
    plan = _plan(database)
    _upload(database, _key(database, plan))
    first_ids = {record["record_id"] for record in _records(database, plan)}
    assert len(first_ids) == 1
    _upload(database, _key(database, plan))
    assert {record["record_id"] for record in _records(database, plan)} == first_ids
    _upload(database, _key(database, plan, source_user_alias="invented-person-two"))
    records = _records(database, plan)
    assert len(records) == 2
    assert {record["source_user_alias"] for record in records} == {PERSON, "invented-person-two"}


def test_exact_twins_remain_distinct_after_partial_repeat_and_reordering(storage):
    database, _ = storage
    plan = _plan(database)
    token = _key(database, plan)
    row = _row()
    _upload(database, token, [row, deepcopy(row), _row(counterparty="Fiktiv Tredje Leverantör AB")])
    before_ids = {record["record_id"] for record in _records(database, plan)}
    assert len(before_ids) == 3
    _upload(database, token, [_row(counterparty="Fiktiv Tredje Leverantör AB"), row, deepcopy(row)])
    _upload(database, token, [row])
    assert {record["record_id"] for record in _records(database, plan)} == before_ids


def test_identical_twins_with_one_new_status_are_not_updated_arbitrarily(storage):
    database, _ = storage
    plan = _plan(database)
    token = _key(database, plan)
    _upload(database, token, [
        _row(status_original="Signerad", payment_state="scheduled"),
        _row(status_original="Ej signerad", payment_state="draft"),
    ], _stamp(120))
    before = {record["record_id"]: record["payment_state"] for record in _records(database, plan)}
    assert len(before) == 2
    uploaded = _upload(database, token, [_row(status_original="Betald", payment_state="booked")], _stamp(30))
    assert uploaded["status"] == "needs_review"
    assert {record["record_id"]: record["payment_state"] for record in _records(database, plan)} == before


def test_different_explicit_references_are_distinct_even_with_same_tuple(storage):
    database, _ = storage
    plan = _plan(database)
    token = _key(database, plan)
    _upload(database, token, [_row(reference="00047111")])
    _upload(database, token, [_row(reference="00047129")])
    records = _records(database, plan)
    assert len(records) == 2
    assert {record["reference"] for record in records} == {"00047111", "00047129"}


def test_remembering_legacy_blank_reference_does_not_capture_a_second_reference(storage):
    database, _ = storage
    plan = _plan(database)
    _seed_previous_extension_invoice(database, plan)
    token = _key(database, plan)
    _upload(database, token, [_row(reference="00047111")], _stamp(120))
    assert len(_records(database, plan)) == 1
    _upload(database, token, [_row(reference=None)], _stamp(100))
    _upload(database, token, [_row(reference="00047129")], _stamp(90))
    records = _records(database, plan)
    assert len(records) == 2
    identities = {record["record_id"] for record in records}
    # Keeping new match knowledge separately from a previously reviewed record
    # also satisfies this contract; its old status must not appear refreshed.
    _upload(database, token, [_row(reference="00047111")], _stamp(60))
    _upload(database, token, [_row(reference="00047129")], _stamp(30))
    assert {record["record_id"] for record in _records(database, plan)} == identities


def test_new_month_same_amount_is_new_and_repeated_ocr_is_not_unique_invoice_id(storage):
    database, _ = storage
    plan = _plan(database)
    token = _key(database, plan)
    _upload(database, token, [_row(reference="000622781")])
    _upload(database, token, [_row(reference="000622781", displayed_date="2037-05-12")])
    records = _records(database, plan)
    assert len(records) == 2
    assert sorted(record["amount_minor"] for record in records) == [73125, 73125]


def test_next_month_of_unlabeled_date_rows_does_not_become_permanent_review(storage):
    database, _ = storage
    plan = _plan(database)
    token = _key(database, plan)
    _upload(database, token, [_row(date_kind="unknown")])
    _upload(database, token, [_row(date_kind="unknown", displayed_date="2037-05-12")])
    assert len(_records(database, plan)) == 2


def test_outgoing_read_does_not_reuse_equal_incoming_payment_identity(storage):
    database, _ = storage
    plan = _plan(database)
    existing_id = _seed_previous_extension_invoice(database, plan, incoming_payment=True)
    token = _key(database, plan, view_type="payments", source_account_alias="invented-outgoing-account")
    _upload(database, token)
    records = _records(database, plan)
    assert len(records) == 2
    assert sorted(record["direction"] for record in records) == ["in", "out"]
    assert next(record for record in records if record["record_id"] == existing_id)["direction"] == "in"


def test_reference_allows_same_date_correction_but_weak_changed_amount_needs_review(storage):
    database, _ = storage
    plan = _plan(database)
    token = _key(database, plan)
    _upload(database, token, [_row(reference="INV-00087")], _stamp(120))
    previous_id = _records(database, plan)[0]["record_id"]
    _upload(database, token, [_row(reference="INV-00087", amount_minor="74125")], _stamp(90))
    records = _records(database, plan)
    assert len(records) == 1 and records[0]["record_id"] == previous_id and records[0]["amount_minor"] == 74125

    other_plan = _plan(database)
    weak = _key(database, other_plan)
    _upload(database, weak, [_row()], _stamp(120))
    result = _upload(database, weak, [_row(amount_minor="74125")], _stamp(90))
    assert result["status"] == "needs_review"
    records = _records(database, other_plan)
    assert len(records) == 1 and records[0]["amount_minor"] == 73125


def test_unknown_or_older_observation_does_not_erase_explicit_status(storage):
    database, _ = storage
    plan = _plan(database)
    token = _key(database, plan)
    _upload(database, token, [_row(status_original="Signerad", payment_state="scheduled")], _stamp(120))
    initial_id = _records(database, plan)[0]["record_id"]
    _upload(database, token, [_row()], _stamp(90))
    _upload(database, token, [_row(status_original="Ej signerad", payment_state="draft")], _stamp(180))
    records = _records(database, plan)
    assert len(records) == 1 and records[0]["record_id"] == initial_id
    assert records[0]["payment_state"] == "scheduled"
    assert records[0]["status_original"] == "Signerad"
