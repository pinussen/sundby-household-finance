"""Private draft lifecycle and reviewed imports on both isolated SQL engines."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from importlib.resources import as_file, files
import json
import logging
from threading import Barrier
import traceback
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import func, inspect, select, text

from household_finance.database import create_database
from household_finance.import_models import (
    CurrentRecord, ImportPreview, ImportReceipt, ImportRevision, RecordObservation,
)
from household_finance.import_service import commit_import, load_account_data, preview_import
from household_finance.migrations import upgrade_database
from household_finance.models import Account
from household_finance import sync_service
from household_finance.sync_models import SyncDraft, UploadCapability
from household_finance.sync_schema import MAX_SYNC_BYTES, SyncError
from household_finance.sync_service import (
    commit_draft, discard_draft, draft_candidates, get_draft, issue_capability,
    list_capabilities, list_drafts, preview_draft, purge_expired, receive_observation,
    revoke_capability,
)


ACTOR = "synthetic-member-a"
MARKER = "ENTIRELY-INVENTED-PRIVATE-OBSERVATION"


def _account(database, alias="Invented extension plan"):
    with database.session() as session:
        account = Account(alias=alias)
        session.add(account)
    return account.id


def _issue(database, account=None, actor=ACTOR, **changes):
    return issue_capability(database, {
        "account_id": account or _account(database), "source": "seb",
        "source_user_alias": "invented-inbox-a", "source_account_alias": None,
        "view_type": "invoices", **changes,
    }, actor)


def _payload(count=1):
    observed = (datetime.now(UTC) - timedelta(seconds=1)).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    return {"upload_id": str(uuid4()), "observation": {
        "schema_version": "sundby-seb-read-v1", "source": "seb",
        "parser_version": "seb-dom-probe-v1", "observed_at": observed,
        "view_type": "unclassified",
        "coverage": {"state": "partial", "rows_observed": count,
                     "displayed_total": None, "pagination_state": "unknown"},
        "records": [{"row_index": number, "counterparty": MARKER,
                     "amount_minor": "300050", "currency": None,
                     "displayed_date": "2030-11-25", "date_kind": "unknown",
                     "status_original": "Synthetic unverified label", "payment_state": "unknown",
                     "source_record_id": None} for number in range(1, count + 1)],
        "warnings": ["CURRENCY_UNKNOWN", "UNKNOWN_DATE_KIND"],
        "diagnostics": {"layout": "table", "recognized_rows": count, "rejected_rows": 0,
                        "has_iframes": False, "truncated": False},
    }}


def _receive(database, issued, payload=None):
    payload = _payload() if payload is None else payload
    uploaded = receive_observation(database, issued["token"], payload)
    return uploaded, payload


def _review(job, **changes):
    kind = "invoice" if job["view_type"] == "invoices" else "payment"
    return {
        "observed_at": job["captured_at"], "observation_confirmed": True,
        "review_confirmed": True, "confirm_account_mapping": True,
        "records": [{
            "client_id": f"row-{row['row_index']}", "decision": "new",
            "existing_record_id": None, "linked_invoice_id": None, "linked_payment_id": None,
            "record": {"record_type": kind, "counterparty": row["counterparty"],
                       "amount_minor": row["amount_minor"], "currency": "SEK",
                       "status_original": row["status_original"], "payment_state": "unknown",
                       **({"invoice_state": "unknown"} if kind == "invoice" else {"direction": "out"})},
        } for row in job["observation"]["records"]], **changes,
    }


def _preview(database, draft_id, payload=None, actor=ACTOR):
    job = get_draft(database, draft_id, actor)
    return preview_draft(database, draft_id, _review(job) if payload is None else payload, actor)


def _count(database, model):
    with database.session() as session:
        return session.scalar(select(func.count()).select_from(model))


def test_upgrade_from_0002_preserves_finances_and_enables_scoped_upload(storage):
    database, _ = storage
    # The storage fixture is a new isolated database. Remove only the empty
    # 0003 tables to recreate the schema used by an existing 0.4.1 installation.
    with as_file(files("household_finance").joinpath("alembic")) as path:
        config = Config()
        config.set_main_option("script_location", str(path).replace("%", "%%"))
        with database.engine.begin() as connection:
            config.attributes["connection"] = connection
            command.downgrade(config, "0002_import_observations")
    assert "sync_drafts" not in inspect(database.engine).get_table_names()
    with database.session() as session:
        assert session.scalar(text("SELECT version_num FROM alembic_version")) == "0002_import_observations"

    account_id = _account(database, "Invented plan before extension migration")
    observed_at = "2030-11-21T10:00:00+00:00"
    batch = {
        "schema_version": "1", "batch_id": "invented-before-sync-migration",
        "source": "seb", "source_user_alias": "invented-inbox-a",
        "captured_at": observed_at, "parser_version": "synthetic-upgrade-test-v1",
        "data_classification": "synthetic",
        "collections": [{
            "view_type": "invoices", "observed_at": observed_at,
            "scope": {"source_account_alias": None},
            "coverage": {"state": "partial", "rows_observed": 1,
                         "displayed_total": None, "pagination_state": "unknown"},
            "records": [{
                "record_type": "invoice", "source_record_id": "invented-existing-invoice",
                "observed_at": observed_at, "evidence_kind": "manual",
                "counterparty": "Invented supplier before migration", "amount_minor": 300050,
                "currency": "SEK", "invoice_state": "open", "payment_state": "not_scheduled",
                "invoice_due_date": "2030-11-25",
            }],
        }],
    }
    preview = preview_import(database, batch, account_id, ACTOR, confirm_account_mapping=True)
    receipt = commit_import(database, preview["preview_id"], ACTOR)
    before = load_account_data(database, account_id)

    # This is the same public migration path used by household-finance db-upgrade.
    upgrade_database(database)
    assert load_account_data(database, account_id) == before
    with database.session() as session:
        assert session.scalar(text("SELECT version_num FROM alembic_version")) == "0003_extension_sync"
        assert session.get(Account, account_id).alias == "Invented plan before extension migration"
        assert session.get(ImportRevision, 1).revision == receipt["revision"] == 1
        assert session.get(ImportReceipt, receipt["receipt_id"]).counts == receipt["counts"]
        assert session.get(ImportPreview, preview["preview_id"]).payload["batch_id"] == batch["batch_id"]
    assert _count(database, CurrentRecord) == _count(database, RecordObservation) == 1

    issued = _issue(database, account_id)
    uploaded, payload = _receive(database, issued)
    draft = get_draft(database, uploaded["draft_id"], ACTOR)
    assert uploaded["status"] == "needs_review" and uploaded["replayed"] is False
    assert draft["account_id"] == account_id
    assert draft["observation"] == payload["observation"]
    assert _count(database, UploadCapability) == _count(database, SyncDraft) == 1
    assert _count(database, ImportReceipt) == 1
    assert load_account_data(database, account_id) == before


def test_capability_is_scoped_hashed_only_and_survives_reopening(storage):
    database, settings = storage
    issued = _issue(database)
    capability = issued["capability"]
    assert {"sync_state", "upload_capabilities", "sync_drafts"} <= set(inspect(database.engine).get_table_names())
    assert len(issued["token"]) == 51
    assert set(list_capabilities(database, ACTOR)[0]) == set(capability)
    assert "token_hash" not in json.dumps(capability)
    with database.session() as session:
        stored = session.get(UploadCapability, capability["id"])
        assert stored.token_hash == sha256(issued["token"].encode()).hexdigest()
        assert issued["token"] not in repr(stored.__dict__)
        assert stored.expires_at - stored.created_at == timedelta(days=90)
    other = create_database(settings)
    try:
        uploaded, _ = _receive(other, issued)
        job = get_draft(other, uploaded["draft_id"], ACTOR)
        assert job["account_id"] == capability["account_id"]
        assert job["source_user_alias"] == capability["source_user_alias"]
        assert job["observation"]["records"][0]["currency"] is None
        assert datetime.fromisoformat(job["expires_at"]) - datetime.fromisoformat(job["received_at"]) == timedelta(days=7)
        assert _count(other, CurrentRecord) == _count(other, ImportReceipt) == 0
        assert len(list_drafts(other, ACTOR)) == 1
    finally:
        other.close()


def test_exact_upload_retries_are_durable_and_changed_content_conflicts(storage):
    database, settings = storage
    issued = _issue(database)
    first, payload = _receive(database, issued)
    assert set(first) == {"draft_id", "status", "replayed"}
    assert first["status"] == "needs_review" and first["replayed"] is False
    other = create_database(settings)
    try:
        replay = receive_observation(other, issued["token"], json.dumps(payload).encode())
        assert replay == {**first, "replayed": True}
    finally:
        other.close()
    changed = deepcopy(payload)
    changed["observation"]["records"][0]["amount_minor"] = "900000"
    with pytest.raises(SyncError, match="^SYNC_UPLOAD_CONFLICT$"):
        receive_observation(database, issued["token"], changed)
    assert _count(database, SyncDraft) == 1
    with database.session() as session:
        assert session.get(ImportRevision, 1).revision == 0


def test_owner_and_selected_scope_cannot_be_supplied_or_crossed_by_upload(storage):
    database, _ = storage
    account = _account(database)
    issued = _issue(database, account)
    uploaded, payload = _receive(database, issued)
    draft_id = uploaded["draft_id"]
    for mutation in ({"actor": "other-person"}, {"account_id": account}, {"view_type": "payments"}):
        with pytest.raises(SyncError, match="^SYNC_INVALID_INPUT$"):
            receive_observation(database, issued["token"], {**payload, **mutation})
    assert list_drafts(database, "synthetic-member-b") == []
    assert list_capabilities(database, "synthetic-member-b") == []
    assert list_drafts(database, ACTOR, str(uuid4())) == []
    for operation in (
        lambda: get_draft(database, draft_id, "synthetic-member-b"),
        lambda: preview_draft(database, draft_id, {}, "synthetic-member-b"),
        lambda: commit_draft(database, draft_id, str(uuid4()), "synthetic-member-b"),
        lambda: discard_draft(database, draft_id, "synthetic-member-b"),
        lambda: draft_candidates(database, draft_id, "synthetic-member-b", "invoice"),
        lambda: revoke_capability(database, issued["capability"]["id"], "synthetic-member-b"),
    ):
        with pytest.raises(SyncError) as caught:
            operation()
        assert caught.value.status == 404
    with pytest.raises(SyncError, match="^SYNC_INVALID_INPUT$"):
        _issue(database, account, view_type="payments")


def test_revocation_prevents_uploads_but_preserves_existing_owner_review(storage):
    database, _ = storage
    issued = _issue(database)
    uploaded, payload = _receive(database, issued)
    revoke_capability(database, issued["capability"]["id"], ACTOR)
    assert revoke_capability(database, issued["capability"]["id"], ACTOR) == {"ok": True}
    for value in (payload, _payload()):
        with pytest.raises(SyncError, match="^SYNC_AUTH_REQUIRED$"):
            receive_observation(database, issued["token"], value)
    preview = _preview(database, uploaded["draft_id"])
    result = commit_draft(database, uploaded["draft_id"], preview["preview_id"], ACTOR)
    assert result["counts"]["new"] == 1


def test_review_uses_partial_dom_evidence_explicit_ids_and_normal_import(storage):
    database, _ = storage
    issued = _issue(database)
    uploaded, payload = _receive(database, issued, _payload(2))
    draft_id = uploaded["draft_id"]
    preview = _preview(database, draft_id)
    assert preview["counts"]["new"] == 2
    assert _count(database, CurrentRecord) == 0
    assert "PARTIAL_EXTENSION_OBSERVATION" in preview["warnings"]
    assert "PARTIAL_SCREENSHOT" not in preview["warnings"]
    assert preview["collections"][0]["coverage"]["state"] == "partial"
    records = preview["records"]
    assert len({row["source_record_id"] for row in records}) == 2
    for row in records:
        assert row["source_record_id"].startswith("local-extension-v1:")
        assert row["payment_state"] == row["invoice_state"] == "unknown"
        assert row["invoice_due_date"] is None and row["bank_payment_date"] is None
        assert row["needs_review"] is True
        assert row["evidence_kind"] == "bank_ui" and row["data_classification"] == "private"
        assert "not a bank-issued identifier" in row["assumptions"][0]
    receipt = commit_draft(database, draft_id, preview["preview_id"], ACTOR)
    assert receipt["replayed"] is False
    assert commit_draft(database, draft_id, preview["preview_id"], ACTOR) == {**receipt, "replayed": True}
    assert receive_observation(database, issued["token"], payload) == {
        "draft_id": draft_id, "status": "committed", "replayed": True,
    }
    assert list_drafts(database, ACTOR) == []
    with database.session() as session:
        draft = session.get(SyncDraft, draft_id)
        assert draft.observation is None and draft.receipt_id == receipt["receipt_id"]
        assert session.get(ImportPreview, preview["preview_id"]).payload["parser_version"] == "extension-review-v1"
    assert _count(database, CurrentRecord) == _count(database, RecordObservation) == 2
    assert _count(database, ImportReceipt) == 1


@pytest.mark.parametrize("change", [
    {"observation_confirmed": False}, {"review_confirmed": False},
    {"confirm_account_mapping": False},
])
def test_review_confirmation_is_required_and_failed_changes_invalidate_old_preview(storage, change):
    database, _ = storage
    issued = _issue(database)
    uploaded, _ = _receive(database, issued)
    draft_id = uploaded["draft_id"]
    old = _preview(database, draft_id)
    payload = _review(get_draft(database, draft_id, ACTOR), **change)
    with pytest.raises(SyncError, match="^SYNC_REVIEW_REQUIRED$"):
        preview_draft(database, draft_id, payload, ACTOR)
    with pytest.raises(SyncError, match="^SYNC_PREVIEW_MISMATCH$"):
        commit_draft(database, draft_id, old["preview_id"], ACTOR)
    assert get_draft(database, draft_id, ACTOR)["preview_id"] is None
    assert _count(database, ImportPreview) == _count(database, CurrentRecord) == 0


def test_unknown_currency_cannot_be_implicitly_confirmed_and_new_identity_is_required(storage):
    database, _ = storage
    issued = _issue(database)
    uploaded, _ = _receive(database, issued)
    draft_id = uploaded["draft_id"]
    review = _review(get_draft(database, draft_id, ACTOR))
    review["records"][0]["record"]["currency"] = None
    with pytest.raises(SyncError):
        preview_draft(database, draft_id, review, ACTOR)
    review["records"][0]["record"].pop("currency")
    with pytest.raises(SyncError, match="^SYNC_REVIEW_INVALID$"):
        preview_draft(database, draft_id, review, ACTOR)
    review["records"][0]["record"]["currency"] = "SEK"
    review["records"][0].pop("decision")
    with pytest.raises(SyncError, match="^SYNC_REVIEW_INVALID$"):
        preview_draft(database, draft_id, review, ACTOR)
    assert _count(database, CurrentRecord) == _count(database, ImportPreview) == 0


def test_changed_capture_updates_only_explicit_existing_identity(storage):
    database, _ = storage
    issued = _issue(database)
    first, _ = _receive(database, issued)
    preview = _preview(database, first["draft_id"])
    record_id = preview["records"][0]["record_id"]
    commit_draft(database, first["draft_id"], preview["preview_id"], ACTOR)
    second_payload = _payload()
    # Explicitly later observation, still within the bounded capture clock skew.
    second_payload["observation"]["observed_at"] = datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    second, _ = _receive(database, issued, second_payload)
    draft_id = second["draft_id"]
    candidates = draft_candidates(database, draft_id, ACTOR, "invoice")
    assert [row["id"] for row in candidates] == [record_id]
    review = _review(get_draft(database, draft_id, ACTOR))
    review["records"][0].update(decision="existing", existing_record_id=record_id)
    review["records"][0]["record"]["amount_minor"] = "320000"
    update = preview_draft(database, draft_id, review, ACTOR)
    assert update["counts"]["updated"] == 1 and update["counts"]["new"] == 0
    commit_draft(database, draft_id, update["preview_id"], ACTOR)
    assert len(load_account_data(database, issued["capability"]["account_id"])["records"]) == 1
    another_owner = _issue(database, issued["capability"]["account_id"], source_user_alias="invented-inbox-b")
    third, _ = _receive(database, another_owner)
    assert draft_candidates(database, third["draft_id"], ACTOR, "invoice") == []
    wrong = _review(get_draft(database, third["draft_id"], ACTOR))
    wrong["records"][0].update(decision="existing", existing_record_id=record_id)
    with pytest.raises(SyncError, match="^SYNC_MATCH_INVALID$"):
        preview_draft(database, third["draft_id"], wrong, ACTOR)


def test_full_capture_retains_all_two_hundred_explicit_match_candidates(storage):
    database, _ = storage
    issued = _issue(database)
    first, _ = _receive(database, issued, _payload(200))
    preview = _preview(database, first["draft_id"])
    commit_draft(database, first["draft_id"], preview["preview_id"], ACTOR)
    next_draft, _ = _receive(database, issued)
    candidates = draft_candidates(database, next_draft["draft_id"], ACTOR, "invoice")
    assert len(candidates) == 200
    assert {row["id"] for row in candidates} == {row["record_id"] for row in preview["records"]}


def test_latest_preview_expiry_discard_and_tombstone_retries(storage):
    database, _ = storage
    issued = _issue(database)
    uploaded, payload = _receive(database, issued)
    draft_id = uploaded["draft_id"]
    first = _preview(database, draft_id)
    second = _preview(database, draft_id)
    with pytest.raises(SyncError, match="^SYNC_PREVIEW_MISMATCH$"):
        commit_draft(database, draft_id, first["preview_id"], ACTOR)
    discard_draft(database, draft_id, ACTOR)
    with pytest.raises(SyncError):
        commit_draft(database, draft_id, second["preview_id"], ACTOR)
    assert receive_observation(database, issued["token"], payload)["status"] == "discarded"
    with database.session() as session:
        draft = session.get(SyncDraft, draft_id)
        assert draft.observation is None and draft.preview_id is None
    expired, expired_payload = _receive(database, issued)
    expire_preview = _preview(database, expired["draft_id"])
    with database.session() as session:
        session.get(SyncDraft, expired["draft_id"]).expires_at = datetime.now(UTC) - timedelta(seconds=1)
    with pytest.raises(SyncError, match="^SYNC_DRAFT_EXPIRED$"):
        commit_draft(database, expired["draft_id"], expire_preview["preview_id"], ACTOR)
    assert purge_expired(database) == 1
    assert receive_observation(database, issued["token"], expired_payload)["status"] == "expired"
    assert _count(database, ImportPreview) == _count(database, CurrentRecord) == 0
    with database.session() as session:
        assert session.get(SyncDraft, expired["draft_id"]).observation is None


def test_capability_expiry_and_bounded_replay_history_cleanup(storage, monkeypatch):
    database, _ = storage
    issued = _issue(database)
    uploaded, payload = _receive(database, issued)
    future = datetime.now(UTC) + timedelta(days=98)
    monkeypatch.setattr(sync_service, "_now", lambda: future)
    with pytest.raises(SyncError, match="^SYNC_AUTH_REQUIRED$"):
        receive_observation(database, issued["token"], payload)
    assert purge_expired(database) == 1
    assert _count(database, SyncDraft) == _count(database, UploadCapability) == 0
    assert _count(database, CurrentRecord) == 0


def test_capacity_and_invalid_input_rate_limits_are_enforced(storage, monkeypatch):
    database, _ = storage
    account = _account(database)
    issued = [_issue(database, account) for _ in range(5)]
    with pytest.raises(SyncError, match="^SYNC_CAPABILITY_LIMIT$"):
        _issue(database, account)
    monkeypatch.setattr(sync_service, "MAX_PENDING_DRAFTS", 2)
    _receive(database, issued[0])
    _receive(database, issued[1])
    with pytest.raises(SyncError, match="^SYNC_DRAFT_LIMIT$"):
        _receive(database, issued[2])
    assert _count(database, SyncDraft) == 2
    monkeypatch.setattr(sync_service, "MAX_UPLOADS_PER_WINDOW", 2)
    for _ in range(2):
        with pytest.raises(SyncError, match="^SYNC_INVALID_INPUT$"):
            receive_observation(database, issued[3]["token"], {"invented_unknown": MARKER})
    with pytest.raises(SyncError, match="^SYNC_TRY_LATER$"):
        receive_observation(database, issued[3]["token"], _payload())
    monkeypatch.setattr(sync_service, "_now", lambda: datetime.now(UTC) + timedelta(minutes=2))
    with pytest.raises(SyncError, match="^SYNC_INVALID_INPUT$"):
        receive_observation(database, issued[3]["token"], {})


def test_retained_history_capacity_is_bounded_even_after_cancellation(storage, monkeypatch):
    database, _ = storage
    issued = _issue(database)
    monkeypatch.setattr(sync_service, "MAX_RETAINED_DRAFTS", 2)
    for _ in range(2):
        draft, _ = _receive(database, issued)
        discard_draft(database, draft["draft_id"], ACTOR)
    assert list_drafts(database, ACTOR) == []
    with pytest.raises(SyncError, match="^SYNC_HISTORY_LIMIT$"):
        _receive(database, issued)
    assert _count(database, SyncDraft) == 2


def test_concurrent_identical_uploads_produce_one_durable_draft(storage):
    database, _ = storage
    issued = _issue(database)
    payload = _payload()
    barrier = Barrier(2)

    def upload():
        barrier.wait(timeout=10)
        return receive_observation(database, issued["token"], payload)

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: upload(), range(2)))
    assert len({result["draft_id"] for result in results}) == 1
    assert sorted(result["replayed"] for result in results) == [False, True]
    assert _count(database, SyncDraft) == 1


def test_commit_and_cancel_serialize_without_partial_financial_change(storage):
    database, _ = storage
    issued = _issue(database)
    uploaded, _ = _receive(database, issued)
    draft_id = uploaded["draft_id"]
    preview = _preview(database, draft_id)
    barrier = Barrier(2)

    def run(operation):
        barrier.wait(timeout=10)
        try:
            return operation()
        except SyncError as error:
            return error.code

    with ThreadPoolExecutor(max_workers=2) as executor:
        operations = [
            lambda: commit_draft(database, draft_id, preview["preview_id"], ACTOR),
            lambda: discard_draft(database, draft_id, ACTOR),
        ]
        results = list(executor.map(run, operations))
    with database.session() as session:
        draft = session.get(SyncDraft, draft_id)
        committed = draft.status == "committed"
        assert draft.status in {"committed", "discarded"}
        assert draft.observation is None
    assert _count(database, CurrentRecord) == _count(database, ImportReceipt) == int(committed)
    assert sum(isinstance(result, dict) for result in results) == 1


def test_failed_commit_rolls_back_both_financial_import_and_draft_state(storage, monkeypatch):
    database, _ = storage
    issued = _issue(database)
    uploaded, _ = _receive(database, issued)
    draft_id = uploaded["draft_id"]
    preview = _preview(database, draft_id)
    original = sync_service._commit_in_session

    def interrupted(session, preview_id, actor):
        original(session, preview_id, actor)
        session.flush()
        raise RuntimeError("Invented interruption after financial writes")

    monkeypatch.setattr(sync_service, "_commit_in_session", interrupted)
    with pytest.raises(RuntimeError, match="^Invented interruption"):
        commit_draft(database, draft_id, preview["preview_id"], ACTOR)
    job = get_draft(database, draft_id, ACTOR)
    assert job["status"] == "needs_review" and job["preview_id"] == preview["preview_id"]
    assert _count(database, CurrentRecord) == _count(database, ImportReceipt) == 0
    with database.session() as session:
        assert session.get(ImportRevision, 1).revision == 0
    monkeypatch.setattr(sync_service, "_commit_in_session", original)
    assert commit_draft(database, draft_id, preview["preview_id"], ACTOR)["counts"]["new"] == 1


def test_tokens_observations_and_invalid_values_never_appear_in_errors_or_logs(storage, caplog):
    database, _ = storage
    caplog.set_level(logging.DEBUG, logger="sqlalchemy.engine")
    issued = _issue(database)
    uploaded, payload = _receive(database, issued)
    get_draft(database, uploaded["draft_id"], ACTOR)
    malformed = deepcopy(payload)
    malformed["observation"]["records"][0]["amount_minor"] = MARKER
    with pytest.raises(SyncError) as caught:
        receive_observation(database, issued["token"], malformed)
    public_traceback = "".join(traceback.format_exception(caught.value))
    for secret in (MARKER, issued["token"]):
        assert secret not in caplog.text
        assert secret not in public_traceback
    assert str(caught.value) == "SYNC_INVALID_INPUT"


@pytest.mark.parametrize("change", [
    lambda value: value.update(extra="not allowed"),
    lambda value: value["observation"].update(url="https://invented.example.invalid"),
    lambda value: value["observation"]["coverage"].update(state="complete"),
    lambda value: value["observation"]["records"][0].update(payment_state="booked"),
    lambda value: value["observation"]["records"][0].update(source_record_id="invented-bank-id"),
    lambda value: value["observation"]["records"][0].update(amount_minor=300050),
    lambda value: value["observation"]["records"][0].update(amount_minor=str(2**63)),
    lambda value: value["observation"]["records"][0].update(row_index=True),
    lambda value: value["observation"]["records"][0].update(counterparty="bad\x00value"),
    lambda value: value["observation"]["diagnostics"].update(recognized_rows=2),
])
def test_observation_schema_rejects_untrusted_expansion(storage, change):
    database, _ = storage
    issued = _issue(database)
    payload = _payload()
    change(payload)
    with pytest.raises(SyncError, match="^SYNC_INVALID_INPUT$"):
        receive_observation(database, issued["token"], payload)
    assert _count(database, SyncDraft) == _count(database, CurrentRecord) == 0


def test_byte_limit_duplicate_keys_and_row_limit_fail_before_storage(storage):
    database, _ = storage
    issued = _issue(database)
    with pytest.raises(SyncError, match="^SYNC_TOO_LARGE$"):
        receive_observation(database, issued["token"], b" " * (MAX_SYNC_BYTES + 1))
    with pytest.raises(SyncError, match="^SYNC_INVALID_INPUT$"):
        receive_observation(database, issued["token"], b'{"upload_id":"x","upload_id":"y"}')
    with pytest.raises(SyncError, match="^SYNC_INVALID_INPUT$"):
        receive_observation(database, issued["token"], _payload(201))
    assert _count(database, SyncDraft) == 0
