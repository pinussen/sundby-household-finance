"""Portable import behavior against real SQLite and isolated PostgreSQL."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import UTC, date, datetime, timedelta
import json
from threading import Barrier

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from household_finance import import_service
from household_finance.forecast import build_overview
from household_finance.import_models import (
    CollectionObservation, CurrentRecord, ImportPreview, ImportReceipt,
    ImportRevision, RecordObservation,
)
from household_finance.import_schema import ImportError, parse_import
from household_finance.import_service import commit_import, load_account_data, preview_import
from household_finance.models import Account


def _account(database, alias="Synthetic import account"):
    with database.session() as session:
        account = Account(alias=alias)
        session.add(account)
    return account.id


def _invoice(**changes):
    return {
        "record_type": "invoice", "source_record_id": "synthetic-invoice-001",
        "observed_at": "2030-11-21T10:00:00+01:00", "evidence_kind": "manual",
        "counterparty": "Invented supplier <b>text only</b>", "reference": "00012345",
        "amount_minor": 300050, "currency": "SEK", "invoice_state": "open",
        "payment_state": "not_scheduled", "invoice_due_date": "2030-11-30", **changes,
    }


def _batch(records=None, *, batch_id="synthetic-batch-001", owner="member-a", view="invoices", observed=None):
    records = [_invoice()] if records is None else records
    observed = observed or "2030-11-21T10:00:00+01:00"
    return {
        "schema_version": "1", "batch_id": batch_id, "source": "synthetic_bank",
        "source_user_alias": owner, "captured_at": observed,
        "parser_version": "synthetic-tests-v1", "data_classification": "synthetic",
        "collections": [{
            "view_type": view, "observed_at": observed,
            "scope": {"source_account_alias": "Synthetic import account"},
            "coverage": {"state": "complete", "rows_observed": len(records),
                         "displayed_total": len(records), "pagination_state": "complete"},
            "records": records,
        }],
    }


def _import(database, account, batch, actor="member-a"):
    preview = preview_import(database, batch, account, actor)
    return commit_import(database, preview["preview_id"], actor)


def _count(database, model):
    with database.session() as session:
        return session.scalar(select(func.count()).select_from(model))


def test_preview_is_read_only_for_finances_until_explicit_commit(storage):
    database, _ = storage
    account = _account(database)
    preview = preview_import(database, _batch(), account, "member-a")
    assert preview["counts"]["new"] == 1
    assert preview["records"][0]["reference"] == "00012345"
    assert "<b>" in preview["records"][0]["counterparty"]
    assert _count(database, CurrentRecord) == 0
    result = commit_import(database, preview["preview_id"], "member-a")
    assert result["replayed"] is False
    assert result["revision"] == 1
    assert _count(database, CurrentRecord) == 1
    assert _count(database, RecordObservation) == 1
    assert _count(database, CollectionObservation) == 1


def test_same_batch_and_preview_are_idempotent(storage):
    database, _ = storage
    account = _account(database)
    first = preview_import(database, _batch(), account, "member-a")
    original = commit_import(database, first["preview_id"], "member-a")
    replay = commit_import(database, first["preview_id"], "member-a")
    second = preview_import(database, json.dumps(_batch()), account, "member-b")
    another = commit_import(database, second["preview_id"], "member-b")
    assert second["already_imported"] is True
    assert original["receipt_id"] == replay["receipt_id"] == another["receipt_id"]
    assert replay["replayed"] is another["replayed"] is True
    assert _count(database, ImportReceipt) == _count(database, RecordObservation) == 1


def test_reused_batch_id_with_changed_content_is_a_conflict(storage):
    database, _ = storage
    account = _account(database)
    _import(database, account, _batch())
    with pytest.raises(ImportError, match="^BATCH_CONFLICT$"):
        preview_import(database, _batch([_invoice(amount_minor=500000)]), account, "member-a")
    assert load_account_data(database, account)["records"][0]["amount_minor"] == 300050
    assert _count(database, ImportReceipt) == 1


def test_unknown_account_mapping_requires_explicit_confirmation(storage):
    database, _ = storage
    account = _account(database)
    payload = _batch()
    payload["collections"][0]["scope"]["source_account_alias"] = None
    with pytest.raises(ImportError, match="^ACCOUNT_MAPPING_CONFIRMATION_REQUIRED$"):
        preview_import(database, payload, account, "member-a")
    preview = preview_import(database, payload, account, "member-a", confirm_account_mapping=True)
    assert "ACCOUNT_MAPPING_CONFIRMED" in preview["warnings"]
    commit_import(database, preview["preview_id"], "member-a")


def test_confirmation_cannot_mix_multiple_account_scopes(storage):
    database, _ = storage
    account = _account(database)
    payload = _batch()
    another = deepcopy(payload["collections"][0])
    another["scope"]["source_account_alias"] = "Different synthetic account"
    another["records"][0]["source_record_id"] = "another-invoice"
    payload["collections"].append(another)
    with pytest.raises(ImportError, match="^MULTIPLE_ACCOUNT_SCOPES$"):
        preview_import(database, payload, account, "member-a", confirm_account_mapping=True)
    assert _count(database, CurrentRecord) == 0


def _scoped_payment_batch(scope, *, batch_id="synthetic-scope-first", source="synthetic_bank",
                          amount_minor=250000, observed="2030-11-21T10:00:00+01:00"):
    payment = {
        "record_type": "payment", "source_record_id": "synthetic-reused-payment-id",
        "observed_at": observed, "evidence_kind": "bank_ui",
        "amount_minor": amount_minor, "payment_state": "scheduled",
        "counterparty": "Invented scoped supplier", "expected_debit_date": "2030-11-25",
    }
    batch = _batch([payment], view="payments", batch_id=batch_id, observed=observed)
    batch["source"] = source
    batch["collections"][0]["scope"]["source_account_alias"] = scope
    return batch


def _confirmed_import(database, account, batch):
    preview = preview_import(database, batch, account, "member-a", confirm_account_mapping=True)
    return commit_import(database, preview["preview_id"], "member-a")


def test_later_source_account_cannot_overwrite_same_payment_id(storage):
    database, _ = storage
    account = _account(database, "Synthetic local bills plan")
    _confirmed_import(database, account, _scoped_payment_batch("Synthetic source account A"))
    conflicting = _scoped_payment_batch(
        "Synthetic source account B", batch_id="synthetic-scope-conflict",
        amount_minor=990000, observed="2030-11-22T10:00:00+01:00",
    )
    conflicting["source_user_alias"] = "member-b"
    with pytest.raises(ImportError, match="^SOURCE_ACCOUNT_SCOPE_CONFLICT$"):
        preview_import(database, conflicting, account, "member-b", confirm_account_mapping=True)
    loaded = load_account_data(database, account)
    assert loaded["revision"] == 1
    assert len(loaded["records"]) == 1
    assert loaded["records"][0]["amount_minor"] == 250000
    assert _count(database, ImportReceipt) == _count(database, ImportPreview) == 1
    assert _count(database, CollectionObservation) == _count(database, RecordObservation) == 1


def test_same_source_account_can_replay_and_update(storage):
    database, _ = storage
    account = _account(database, "Synthetic local bills plan")
    first = _scoped_payment_batch("Synthetic source account A")
    with pytest.raises(ImportError, match="^ACCOUNT_MAPPING_CONFIRMATION_REQUIRED$"):
        preview_import(database, first, account, "member-a")
    receipt = _confirmed_import(database, account, first)
    replay = _confirmed_import(database, account, first)
    assert replay["replayed"] is True
    assert replay["receipt_id"] == receipt["receipt_id"]
    updated = _scoped_payment_batch(
        "Synthetic source account A", batch_id="synthetic-scope-update",
        amount_minor=260000, observed="2030-11-22T10:00:00+01:00",
    )
    changed = _confirmed_import(database, account, updated)
    rows = load_account_data(database, account)["records"]
    assert changed["counts"]["updated"] == 1
    assert len(rows) == 1 and rows[0]["amount_minor"] == 260000


def test_null_personal_inbox_does_not_claim_or_conflict_with_source_account(storage):
    database, _ = storage
    account = _account(database, "Synthetic local bills plan")
    inbox = _batch(batch_id="synthetic-null-inbox")
    inbox["collections"][0]["scope"]["source_account_alias"] = None
    _confirmed_import(database, account, inbox)
    _confirmed_import(database, account, _scoped_payment_batch("Synthetic source account A"))
    other_inbox = _batch(batch_id="synthetic-other-null-inbox", owner="member-b")
    other_inbox["collections"][0]["scope"]["source_account_alias"] = None
    _confirmed_import(database, account, other_inbox)
    loaded = load_account_data(database, account)
    assert len(loaded["records"]) == 3
    assert sum(row["record_type"] == "invoice" for row in loaded["records"]) == 2
    assert loaded["revision"] == 3


def test_source_account_scope_is_separate_for_other_sources(storage):
    database, _ = storage
    account = _account(database, "Synthetic local bills plan")
    _confirmed_import(database, account, _scoped_payment_batch(
        "Synthetic source account A", source="synthetic_bank_a",
    ))
    _confirmed_import(database, account, _scoped_payment_batch(
        "Synthetic source account B", source="synthetic_bank_b", amount_minor=450000,
    ))
    rows = load_account_data(database, account)["records"]
    assert len(rows) == 2
    assert len({row["record_id"] for row in rows}) == 2
    assert {row["source"]: row["amount_minor"] for row in rows} == {
        "synthetic_bank_a": 250000, "synthetic_bank_b": 450000,
    }


def test_competing_initial_scope_preview_cannot_bypass_scope_lock(storage):
    database, _ = storage
    account = _account(database, "Synthetic local bills plan")
    first = _scoped_payment_batch("Synthetic source account A")
    conflicting = _scoped_payment_batch(
        "Synthetic source account B", batch_id="synthetic-competing-scope", amount_minor=990000,
    )
    previews = [preview_import(database, batch, account, "member-a", confirm_account_mapping=True)
                for batch in (first, conflicting)]
    commit_import(database, previews[0]["preview_id"], "member-a")
    with pytest.raises(ImportError, match="^PREVIEW_STALE$"):
        commit_import(database, previews[1]["preview_id"], "member-a")
    with pytest.raises(ImportError, match="^SOURCE_ACCOUNT_SCOPE_CONFLICT$"):
        preview_import(database, conflicting, account, "member-a", confirm_account_mapping=True)
    assert _count(database, CurrentRecord) == _count(database, ImportReceipt) == 1
    assert load_account_data(database, account)["records"][0]["amount_minor"] == 250000


def test_preview_is_bound_to_actor_and_expires(storage):
    database, _ = storage
    account = _account(database)
    preview = preview_import(database, _batch(), account, "member-a")
    with pytest.raises(ImportError, match="^PREVIEW_NOT_FOUND$"):
        commit_import(database, preview["preview_id"], "member-b")
    with database.session() as session:
        saved = session.get(ImportPreview, preview["preview_id"])
        saved.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    with pytest.raises(ImportError, match="^PREVIEW_EXPIRED$"):
        commit_import(database, preview["preview_id"], "member-a")
    assert _count(database, CurrentRecord) == 0


def test_new_observation_updates_same_record_and_retains_history(storage):
    database, _ = storage
    account = _account(database)
    _import(database, account, _batch())
    newer = "2030-11-22T10:00:00+01:00"
    _import(database, account, _batch(
        [_invoice(amount_minor=320000, observed_at=newer)], batch_id="batch-newer", observed=newer
    ))
    assert _count(database, CurrentRecord) == 1
    assert _count(database, RecordObservation) == 2
    assert load_account_data(database, account)["records"][0]["amount_minor"] == 320000


def test_older_observation_does_not_replace_newer_data_or_coverage(storage):
    database, _ = storage
    account = _account(database)
    _import(database, account, _batch())
    older = "2030-11-20T10:00:00+01:00"
    receipt = _import(database, account, _batch(
        [_invoice(amount_minor=200000, observed_at=older)], batch_id="batch-older", observed=older
    ))
    loaded = load_account_data(database, account)
    assert receipt["counts"]["older"] == 1
    assert loaded["records"][0]["amount_minor"] == 300050
    assert loaded["collections"][0]["observed_at"].startswith("2030-11-21")
    assert _count(database, RecordObservation) == 2


def test_equal_timestamp_disagreement_requires_review_without_overwrite(storage):
    database, _ = storage
    account = _account(database)
    _import(database, account, _batch())
    receipt = _import(database, account, _batch([_invoice(amount_minor=999999)], batch_id="conflicting"))
    row = load_account_data(database, account)["records"][0]
    assert receipt["counts"]["conflicts"] == 1
    assert row["amount_minor"] == 300050
    assert row["needs_review"] is True
    assert "OBSERVATION_CONFLICT" in row["warnings"]


def test_equal_timestamp_coverage_disagreement_cannot_become_complete(storage):
    database, _ = storage
    account = _account(database)
    partial = _batch([], batch_id="partial-empty")
    partial["collections"][0]["coverage"]["state"] = "partial"
    _import(database, account, partial)
    _import(database, account, _batch([], batch_id="complete-same-time"))
    collection = load_account_data(database, account)["collections"][0]
    assert collection["coverage"]["state"] == "unknown"
    assert "COLLECTION_OBSERVATION_CONFLICT" in collection["warnings"]


@pytest.mark.parametrize("state", ["complete", "partial", "failed"])
def test_missing_rows_never_delete_or_mark_paid(storage, state):
    database, _ = storage
    account = _account(database)
    _import(database, account, _batch())
    empty = _batch([], batch_id="empty-list", observed="2030-11-22T10:00:00+01:00")
    empty["collections"][0]["coverage"]["state"] = state
    _import(database, account, empty)
    row = load_account_data(database, account)["records"][0]
    assert row["invoice_state"] == "open"
    assert row["payment_state"] == "not_scheduled"
    assert _count(database, CurrentRecord) == 1


def test_shared_payment_identity_does_not_depend_on_observer(storage):
    database, _ = storage
    account = _account(database)
    payment = {
        "record_type": "payment", "source_record_id": "synthetic-shared-payment",
        "observed_at": "2030-11-21T10:00:00+01:00", "evidence_kind": "bank_ui",
        "amount_minor": 250000, "payment_state": "scheduled",
        "counterparty": "Invented supplier", "expected_debit_date": "2030-11-25",
    }
    _import(database, account, _batch([payment], view="payments"))
    receipt = _import(database, account, _batch(
        [payment], view="payments", batch_id="second-observer", owner="member-b"
    ))
    assert receipt["counts"]["unchanged"] == 1
    assert _count(database, CurrentRecord) == 1
    assert load_account_data(database, account)["records"][0]["needs_review"] is False


def test_personal_invoice_inboxes_and_missing_ids_are_not_merged(storage):
    database, _ = storage
    account = _account(database)
    _import(database, account, _batch())
    _import(database, account, _batch(batch_id="other-inbox", owner="member-b"))
    missing = _invoice(source_record_id=None)
    _import(database, account, _batch([missing], batch_id="missing-id-one"))
    _import(database, account, _batch([missing], batch_id="missing-id-two"))
    rows = load_account_data(database, account)["records"]
    assert len(rows) == 4
    assert sum(row["needs_review"] for row in rows) == 2


def test_stale_preview_needs_reconfirmation(storage):
    database, _ = storage
    account = _account(database)
    first = preview_import(database, _batch(), account, "member-a")
    second_payload = _batch([_invoice(source_record_id="synthetic-other")], batch_id="another-batch")
    second = preview_import(database, second_payload, account, "member-b")
    commit_import(database, first["preview_id"], "member-a")
    with pytest.raises(ImportError, match="^PREVIEW_STALE$"):
        commit_import(database, second["preview_id"], "member-b")
    assert _count(database, CurrentRecord) == 1
    assert _import(database, account, second_payload, actor="member-b")["revision"] == 2


def test_concurrent_same_batch_has_one_receipt_and_one_financial_effect(storage):
    database, _ = storage
    account = _account(database)
    previews = [preview_import(database, _batch(), account, actor) for actor in ("member-a", "member-b")]
    barrier = Barrier(2)

    def worker(pair):
        actor, preview = pair
        barrier.wait(timeout=5)
        try:
            return commit_import(database, preview["preview_id"], actor)
        except ImportError as error:
            assert error.code in {"IMPORT_RETRY_REQUIRED", "PREVIEW_STALE"}
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(worker, zip(("member-a", "member-b"), previews)))
    # Retrying after a competing commit has completed returns that same receipt.
    for index, result in enumerate(results):
        if result is None:
            results[index] = commit_import(database, previews[index]["preview_id"], ("member-a", "member-b")[index])
    assert results[0]["receipt_id"] == results[1]["receipt_id"]
    assert _count(database, ImportReceipt) == _count(database, CurrentRecord) == 1
    assert _count(database, RecordObservation) == 1


def test_failure_mid_commit_rolls_back_records_receipt_and_revision(storage, monkeypatch):
    database, _ = storage
    account = _account(database)
    preview = preview_import(database, _batch(), account, "member-a")

    def fail_observation(**_):
        raise IntegrityError("synthetic injected failure", {}, Exception("synthetic"))

    with monkeypatch.context() as patch:
        patch.setattr(import_service, "RecordObservation", fail_observation)
        with pytest.raises(ImportError, match="^IMPORT_RETRY_REQUIRED$"):
            commit_import(database, preview["preview_id"], "member-a")
    assert _count(database, ImportReceipt) == _count(database, CurrentRecord) == 0
    with database.session() as session:
        assert session.get(ImportRevision, 1).revision == 0
    assert commit_import(database, preview["preview_id"], "member-a")["revision"] == 1


def test_links_require_explicit_match_and_existing_target(storage):
    database, _ = storage
    account = _account(database)
    _import(database, account, _batch())
    payment = {
        "record_type": "payment", "source_record_id": "synthetic-payment",
        "observed_at": "2030-11-21T10:00:00+01:00", "evidence_kind": "bank_ui",
        "amount_minor": 250000, "payment_state": "scheduled",
        "linked_invoice": {"source_record_id": "synthetic-invoice-001"},
        "match_state": "linked",
    }
    _import(database, account, _batch([payment], batch_id="linked-payment", view="payments"))
    rows = load_account_data(database, account)["records"]
    invoice = next(row for row in rows if row["record_type"] == "invoice")
    order = next(row for row in rows if row["record_type"] == "payment")
    assert order["linked_invoice_id"] == invoice["record_id"]
    payment["source_record_id"] = "unresolved-payment"
    payment["linked_invoice"]["source_record_id"] = "missing-invoice"
    preview = preview_import(database, _batch([payment], batch_id="unresolved", view="payments"), account, "member-a")
    assert preview["records"][0]["linked_invoice_id"] is None
    assert "UNRESOLVED_LINK" in preview["warnings"]


def _account_with_linked_draft(database):
    account = _account(database)
    payment = {
        "record_type": "payment", "source_record_id": "synthetic-linked-draft",
        "observed_at": "2030-11-21T10:00:00+01:00", "evidence_kind": "bank_ui",
        "amount_minor": 300050, "payment_state": "draft", "bank_payment_date": "2030-11-30",
        "linked_invoice": {"source_record_id": "synthetic-invoice-001"}, "match_state": "linked",
    }
    balance = {
        "record_type": "balance", "source_record_id": "synthetic-booked-balance",
        "observed_at": payment["observed_at"], "effective_at": payment["observed_at"],
        "evidence_kind": "bank_ui", "balance_type": "booked", "amount_minor": 1000000,
    }
    batch = _batch()
    batch["collections"] += _batch([payment], view="payments")["collections"]
    batch["collections"] += _batch([balance], view="balances")["collections"]
    _import(database, account, batch)
    return account, payment


def _overview(database, account):
    loaded = load_account_data(database, account)
    return build_overview(loaded["records"], loaded["collections"], as_of=date(2030, 11, 22))


def _saved_payment(database, account):
    return next(row for row in load_account_data(database, account)["records"] if row["record_type"] == "payment")


@pytest.mark.parametrize("explicit_null", [False, True])
def test_reobservation_preserves_confirmed_link_and_forecast(storage, explicit_null):
    database, _ = storage
    account, payment = _account_with_linked_draft(database)
    before = _overview(database, account)
    original = _saved_payment(database, account)
    payment.pop("linked_invoice")
    payment.pop("match_state")
    if explicit_null:
        payment["linked_invoice"] = None
    newer = "2030-11-22T10:00:00+01:00"
    payment["observed_at"] = newer
    preview = preview_import(database, _batch(
        [payment], batch_id="newer-payment-without-link", view="payments", observed=newer,
    ), account, "member-a")
    planned = preview["records"][0]
    assert planned["linked_invoice_id"] == original["linked_invoice_id"]
    assert planned["linked_invoice"] == original["linked_invoice"]
    assert planned["needs_review"] is False
    commit_import(database, preview["preview_id"], "member-a")
    assert _saved_payment(database, account) == {k: v for k, v in planned.items() if k != "import_action"}
    after = _overview(database, account)
    assert before["end_balance_minor"] == after["end_balance_minor"] == 699950
    assert before["invoices"][0]["status"] == after["invoices"][0]["status"] == "draft"


@pytest.mark.parametrize("match_state,target", [
    ("needs_review", "synthetic-invoice-001"), ("linked", "synthetic-missing-invoice"),
])
def test_uncertain_link_replacement_stays_visible_on_later_omission(storage, match_state, target):
    database, _ = storage
    account, payment = _account_with_linked_draft(database)
    newer = "2030-11-22T10:00:00+01:00"
    payment.update(observed_at=newer, match_state=match_state, linked_invoice={"source_record_id": target})
    preview = preview_import(database, _batch(
        [payment], batch_id="uncertain-replacement", view="payments", observed=newer,
    ), account, "member-a")
    assert preview["records"][0]["needs_review"] is True
    assert preview["records"][0]["linked_invoice_id"] is None
    commit_import(database, preview["preview_id"], "member-a")
    assert _saved_payment(database, account)["needs_review"] is True
    payment.pop("linked_invoice")
    payment.pop("match_state")
    later = "2030-11-23T10:00:00+01:00"
    payment["observed_at"] = later
    _import(database, account, _batch(
        [payment], batch_id="later-without-link", view="payments", observed=later,
    ))
    saved = _saved_payment(database, account)
    assert saved["needs_review"] is True
    assert saved["linked_invoice_id"] is None
    assert saved["linked_invoice"]["source_record_id"] == target
    assert "LINK_REQUIRES_REVIEW" in saved["warnings"]


def test_explicit_link_clear_is_reviewed_and_old_observation_cannot_clear(storage):
    database, _ = storage
    account, payment = _account_with_linked_draft(database)
    original_link = _saved_payment(database, account)["linked_invoice_id"]
    payment.update(linked_invoice=None, match_state="unmatched", clear_links=["linked_invoice"])
    ambiguous = deepcopy(payment)
    ambiguous.pop("match_state")
    with pytest.raises(ImportError, match="^INVALID_IMPORT_SCHEMA$"):
        parse_import(_batch([ambiguous], view="payments"))
    for observed, batch_id, expected_action in (
        ("2030-11-20T10:00:00+01:00", "old-clear", "older"),
        ("2030-11-22T10:00:00+01:00", "explicit-clear", "updated"),
    ):
        payment["observed_at"] = observed
        preview = preview_import(database, _batch(
            [payment], batch_id=batch_id, view="payments", observed=observed,
        ), account, "member-a")
        assert preview["records"][0]["import_action"] == expected_action
        assert preview["records"][0]["linked_invoice_id"] is None
        assert "LINK_CLEARED" in preview["warnings"]
        commit_import(database, preview["preview_id"], "member-a")
        saved = _saved_payment(database, account)
        assert saved["linked_invoice_id"] == (original_link if expected_action == "older" else None)
    assert saved["linked_invoice"] is None
    assert saved["clear_links"] == ["linked_invoice"]
    assert saved["needs_review"] is False
    assert _overview(database, account)["end_balance_minor"] == 399900


@pytest.mark.parametrize("changes", [
    {"match_state": "linked"},
    {"match_state": "needs_review"},
    {"linked_invoice": {"source_record_id": "synthetic-invoice-001"}},
    {"clear_links": ["linked_invoice", "linked_invoice"]},
    {"clear_links": ["linked_payment"]},
    {"clear_links": ["not_a_relation"]},
])
def test_link_clear_rejects_ambiguous_or_invalid_decisions(changes):
    payment = {
        "record_type": "payment", "source_record_id": "synthetic-clear-validation",
        "observed_at": "2030-11-21T10:00:00+01:00", "evidence_kind": "manual",
        "amount_minor": 300050, "payment_state": "draft", "match_state": "unmatched",
        "clear_links": ["linked_invoice"], **changes,
    }
    with pytest.raises(ImportError, match="^INVALID_IMPORT_SCHEMA$"):
        parse_import(_batch([payment], view="payments"))


@pytest.mark.parametrize("mutation", [
    lambda p: p.update({"cookies": "SYNTHETIC_SECRET_MUST_NOT_APPEAR"}),
    lambda p: p["collections"][0]["records"][0].update({"amount_minor": 3000.50}),
    lambda p: p["collections"][0]["records"][0].update({"amount_minor": True}),
    lambda p: p["collections"][0]["records"][0].update({"reference": 12345}),
    lambda p: p["collections"][0]["records"][0].update({"observed_at": "2030-11-21T10:00:00"}),
    lambda p: p["collections"][0]["coverage"].update({"rows_observed": 99}),
    lambda p: p["collections"][0]["records"][0].update({"counterparty": "bad\x00text"}),
    lambda p: p["collections"][0]["records"][0].update({"source_record_id": "   "}),
])
def test_invalid_input_is_rejected_without_financial_writes_or_private_errors(storage, mutation):
    database, _ = storage
    account = _account(database)
    payload = _batch()
    mutation(payload)
    with pytest.raises(ImportError) as raised:
        preview_import(database, payload, account, "member-a")
    assert "SYNTHETIC_SECRET" not in str(raised.value)
    assert "Invented supplier" not in str(raised.value)
    assert _count(database, ImportPreview) == _count(database, CurrentRecord) == 0


def test_unknown_currency_and_unknown_amount_remain_visible(storage):
    database, _ = storage
    account = _account(database)
    _import(database, account, _batch([_invoice(currency="USD", amount_minor=None)]))
    row = load_account_data(database, account)["records"][0]
    assert row["currency"] == "USD"
    assert row["amount_minor"] is None
    assert "UNSUPPORTED_CURRENCY" in row["warnings"]
    assert "UNKNOWN_AMOUNT" in row["warnings"]


def test_synthetic_label_is_removed_when_private_data_arrives(storage):
    database, _ = storage
    account = _account(database)
    _import(database, account, _batch())
    assert load_account_data(database, account)["synthetic_only"] is True
    other = _batch([_invoice(source_record_id="private-classification-test")], batch_id="private-classification")
    # Content is still invented. This tests only the classification switch.
    other["data_classification"] = "private"
    _import(database, account, other)
    assert load_account_data(database, account)["synthetic_only"] is False


def test_duplicate_json_keys_and_non_json_numbers_are_rejected():
    with pytest.raises(ImportError, match="^DUPLICATE_JSON_KEY$"):
        parse_import('{"schema_version":"1","schema_version":"2"}')
    with pytest.raises(ImportError, match="^INVALID_JSON$"):
        parse_import('{"schema_version":"1","amount":NaN}')
