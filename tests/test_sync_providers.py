"""Provider reads and mailbox/bank relationships use wholly invented records."""

from copy import deepcopy
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select, text

from household_finance import sync_service
from household_finance.forecast import build_overview
from household_finance.import_models import CurrentRecord, ImportPreview, RecordObservation
from household_finance.import_service import commit_import, load_account_data, preview_import
from household_finance.migrations import upgrade_database
from household_finance.sync_models import SyncDraft, SyncMatch, UploadCapability
from household_finance.sync_schema import SyncError, UploadInput, parse_input
from household_finance.sync_service import (
    commit_draft, draft_candidates, get_draft, preview_draft,
    replace_capability, reveal_capability,
)
from test_sync_automatic import payload, upload
from test_sync_managed_keys import _downgrade
from test_sync_service import ACTOR, _account, _count, _issue, _payload, _review
from test_sync_upcoming import upcoming


def provider(source="kivra", view="invoices", rows=1, *, later=0, **changes):
    value = payload(rows, later=later)
    observation = value["observation"]
    observation.update(schema_version="sundby-provider-read-v1", parser_version="provider-dom-probe-v1",
                       source=source, view_type=view, evidence_scope=f"{source}_{view}")
    for row in observation["records"]:
        row.update({"currency": "SEK", "date_kind": "invoice_due_date" if view == "invoices" else "bank_payment_date",
                    "status_original": None if view == "invoices" else "Schemalagd",
                    "payment_state": "unknown" if view == "invoices" else "scheduled", **changes})
    return value


def bank_invoice(source="seb", *, later=0, **changes):
    return payload(later=later, **changes) if source == "seb" else provider(source, later=later, **changes)


def bank_payment(source="seb", *, later=1, **changes):
    value = upcoming(later=later) if source == "seb" else provider(source, "payments", later=later)
    for row in value["observation"]["records"]:
        row.update({"currency": "SEK", **changes})
    return value


def key(database, source, account, view="invoices", **changes):
    return _issue(database, account, source=source, view_type=view,
                  source_account_alias="invented-provider-account" if view in {"both", "payments"} else None,
                  **changes)


def review(job):
    value = _review(job)
    for line, row in zip(value["records"], job["observation"]["records"], strict=True):
        line["record"]["payment_state"] = row["payment_state"]
        if row["displayed_date"] and row["date_kind"] != "unknown":
            line["record"][row["date_kind"]] = row["displayed_date"]
    return value


def overview(database, account):
    data = load_account_data(database, account)
    return data, build_overview(data["records"], data["collections"], as_of=date(2034, 7, 16))


@pytest.mark.parametrize("source,view", [("kivra", "invoices"), ("nordea", "invoices"), ("nordea", "payments")])
def test_source_bound_reads_repeat_without_copies_and_replace_without_losing_identity(storage, source, view):
    database, _ = storage
    account = _account(database)
    issued = key(database, source, account, "both" if source == "nordea" else "invoices")
    first = upload(database, issued, provider(source, view))
    assert set(first) == {"draft_id", "status", "replayed", "summary"}
    assert first["summary"] == dict(new=1, updated=0, unchanged=0, needs_review=0)
    assert upload(database, issued, provider(source, view, later=1))["summary"]["unchanged"] == 1
    if source == "kivra":
        with pytest.raises(SyncError, match="^SYNC_SCOPE_CHANGE_DENIED$"):
            replace_capability(database, issued["capability"]["id"], {
                "source_account_alias": "invented-changed-mailbox-scope",
            }, ACTOR)
    replacement = replace_capability(database, issued["capability"]["id"], {}, ACTOR)
    assert replacement["capability"]["source"] == source
    assert replacement["capability"]["view_type"] == ("invoices" if source == "kivra" else "both")
    assert reveal_capability(database, replacement["capability"]["id"], ACTOR) == replacement
    assert upload(database, replacement, provider(source, view, later=2))["summary"]["unchanged"] == 1
    assert _count(database, CurrentRecord) == _count(database, SyncMatch) == 1
    if source == "kivra":
        assert replacement["capability"]["source_account_alias"] is None
        record = load_account_data(database, account)["records"][0]
        assert record["evidence_kind"] == "issuer_document"
    with pytest.raises(SyncError, match="^SYNC_AUTH_REQUIRED$"):
        upload(database, issued, provider(source, view))


@pytest.mark.parametrize("key_source,read_source", [("seb", "kivra"), ("seb", "nordea"), ("nordea", "seb"), ("kivra", "nordea")])
def test_wrong_source_key_is_rejected_before_records_drafts_or_memory(storage, key_source, read_source):
    database, _ = storage
    issued = key(database, key_source, _account(database))
    value = payload() if read_source == "seb" else provider(read_source)
    with pytest.raises(SyncError, match="^SYNC_SOURCE_MISMATCH$"):
        upload(database, issued, value)
    assert _count(database, CurrentRecord) == _count(database, SyncDraft) == _count(database, SyncMatch) == 0
    assert sync_service.list_capabilities(database, ACTOR)[0]["last_used_at"] is None


def test_new_explicit_views_do_not_use_an_incorrect_scoped_key(storage):
    database, _ = storage
    account = _account(database)
    invoices = key(database, "nordea", account)
    payments = key(database, "nordea", account, "payments")
    for issued, view in [(invoices, "payments"), (payments, "invoices")]:
        with pytest.raises(SyncError, match="^SYNC_VIEW_MISMATCH$"):
            upload(database, issued, provider("nordea", view))
    for view in ["payments", "both"]:
        with pytest.raises(SyncError, match="^SYNC_INVALID_INPUT$"):
            key(database, "kivra", account, view)
    assert _count(database, CurrentRecord) == _count(database, SyncDraft) == 0


@pytest.mark.parametrize("source", ["kivra", "nordea"])
def test_invoice_labels_cannot_manufacture_payment_status(storage, source):
    database, _ = storage
    account = _account(database)
    issued = key(database, source, account)
    value = provider(source, rows=3)
    for index, (row, label) in enumerate(zip(value["observation"]["records"], ["Betald", "Hanterad", "Obetald"], strict=True)):
        row.update(counterparty=f"Invented provider label {index}", status_original=label)
    assert upload(database, issued, value)["summary"]["new"] == 3
    data, panel = overview(database, account)
    assert {row["payment_state"] for row in data["records"]} == {"unknown"}
    assert {row["invoice_state"] for row in data["records"]} == {"unknown"}
    assert {row["status"] for row in panel["invoices"]} == {"status_unknown"}
    changed = provider(source, payment_state="booked", status_original="Betald")
    with pytest.raises(SyncError, match="^SYNC_INVALID_INPUT$"):
        upload(database, issued, changed)


@pytest.mark.parametrize("label,state", [
    (None, "scheduled"), ("Kommande?", "scheduled"), ("Obetald", "not_scheduled"),
    ("Hanterad", "booked"), ("Betald", "scheduled"), ("Schemalagd", "unknown"),
    ("Inte betald", "unknown"), ("Signerad kanske", "scheduled"),
])
def test_provider_payment_requires_an_explicit_exact_supported_label(label, state):
    value = provider("nordea", "payments", status_original=label, payment_state=state)
    with pytest.raises(SyncError, match="^SYNC_INVALID_INPUT$"):
        parse_input(value, UploadInput)


@pytest.mark.parametrize("change", [
    {"source": "seb"}, {"source": "kivra"}, {"evidence_scope": "seb_upcoming_domestic"},
    {"view_type": "invoices"}, {"parser_version": "seb-dom-probe-v2"},
])
def test_provider_schema_cannot_be_relabelled_as_another_source_or_view(change):
    value = provider("nordea", "payments")
    value["observation"].update(change)
    with pytest.raises(SyncError, match="^SYNC_INVALID_INPUT$"):
        parse_input(value, UploadInput)


def test_detail_layout_is_new_schema_only_and_legacy_rules_stay_intact():
    value = provider()
    value["observation"]["diagnostics"]["layout"] = "details"
    parse_input(value, UploadInput)
    for version in ["v1", "v2"]:
        legacy = _payload() if version == "v1" else payload()
        legacy["observation"]["diagnostics"]["layout"] = "details"
        with pytest.raises(SyncError, match="^SYNC_INVALID_INPUT$"):
            parse_input(legacy, UploadInput)
    for field in ["counterparty", "amount_minor", "displayed_date", "status_original"]:
        invalid = provider("nordea", "payments", **{field: None})
        with pytest.raises(SyncError, match="^SYNC_INVALID_INPUT$"):
            parse_input(invalid, UploadInput)


@pytest.mark.parametrize("change", [{"counterparty": None}, {"amount_minor": None},
                                  {"amount_minor": "0"}, {"displayed_date": None}, {"date_kind": "unknown"}])
def test_provider_invoices_require_positive_identifiable_dated_fields(change):
    for source in ["kivra", "nordea"]:
        with pytest.raises(SyncError, match="^SYNC_INVALID_INPUT$"):
            parse_input(provider(source, **change), UploadInput)


@pytest.mark.parametrize("bank", ["seb", "nordea"])
def test_unique_bank_payment_links_mailbox_invoice_and_counts_cost_once(storage, bank):
    database, _ = storage
    account = _account(database)
    invoices, payments = key(database, "kivra", account), key(database, bank, account, "payments")
    assert upload(database, invoices, provider())["summary"]["new"] == 1
    assert upload(database, payments, bank_payment(bank))["summary"]["new"] == 1
    data, panel = overview(database, account)
    invoice = next(row for row in data["records"] if row["record_type"] == "invoice")
    payment = next(row for row in data["records"] if row["record_type"] == "payment")
    assert payment["linked_invoice_id"] == invoice["record_id"]
    assert invoice["evidence_kind"] == "issuer_document"
    assert panel["invoices"][0]["status"] == "scheduled"
    assert panel["payment_schedule"]["total_outgoing_minor"] == invoice["amount_minor"]
    assert upload(database, invoices, provider(later=2))["summary"]["unchanged"] == 1
    assert upload(database, payments, bank_payment(bank, later=3))["summary"]["unchanged"] == 1
    assert len(load_account_data(database, account)["records"]) == 2


@pytest.mark.parametrize("bank", ["seb", "nordea"])
def test_invoice_after_bank_payment_can_be_reviewed_without_refreshing_bank_evidence(storage, bank):
    database, _ = storage
    account = _account(database)
    payments, invoices = key(database, bank, account, "payments"), key(database, "kivra", account)
    upload(database, payments, bank_payment(bank, later=0))
    original = load_account_data(database, account)["records"][0]
    uploaded = upload(database, invoices, provider(later=1))
    assert uploaded["summary"] == dict(new=0, updated=0, unchanged=0, needs_review=1)
    assert len(load_account_data(database, account)["records"]) == 1
    job = get_draft(database, uploaded["draft_id"], ACTOR)
    candidates = draft_candidates(database, job["id"], ACTOR, "payment")
    assert len(candidates) == 1 and candidates[0]["source"] == bank
    value = review(job)
    value["records"][0]["linked_payment_id"] = candidates[0]["id"]
    preview = preview_draft(database, job["id"], value, ACTOR)
    assert preview["linked_payments"] == 1 and preview["reused_identities"] == 0
    receipt = commit_draft(database, job["id"], preview["preview_id"], ACTOR)
    assert receipt["counts"]["relationships"] == 1
    data, panel = overview(database, account)
    payment = next(row for row in data["records"] if row["record_type"] == "payment")
    invoice = next(row for row in data["records"] if row["record_type"] == "invoice")
    assert payment["linked_invoice_id"] == invoice["record_id"]
    for name in ["observed_at", "payment_state", "status_original", "evidence_kind", "source", "source_record_id"]:
        assert payment[name] == original[name]
    assert panel["payment_schedule"]["total_outgoing_minor"] == invoice["amount_minor"]
    assert panel["invoices"][0]["status"] == "scheduled"
    assert _count(database, RecordObservation) == 3
    assert commit_draft(database, job["id"], preview["preview_id"], ACTOR)["replayed"] is True
    assert _count(database, RecordObservation) == 3
    assert upload(database, invoices, provider(later=2))["summary"]["unchanged"] == 1
    assert upload(database, payments, bank_payment(bank, later=3))["summary"]["unchanged"] == 1
    assert len(load_account_data(database, account)["records"]) == 2


@pytest.mark.parametrize("bank,mailbox_first", [("seb", True), ("seb", False), ("nordea", True), ("nordea", False)])
def test_duplicate_invoice_across_sources_reuses_explicit_identity_and_remembers_it(storage, bank, mailbox_first):
    database, _ = storage
    account = _account(database)
    bank_key, mailbox = key(database, bank, account), key(database, "kivra", account)
    first_key, second_key = (mailbox, bank_key) if mailbox_first else (bank_key, mailbox)
    first_value = provider() if mailbox_first else bank_invoice(bank)
    second_value = bank_invoice(bank, later=1) if mailbox_first else provider(later=1)
    upload(database, first_key, first_value)
    original = deepcopy(load_account_data(database, account)["records"][0])
    result = upload(database, second_key, second_value)
    assert result["summary"] == dict(new=0, updated=0, unchanged=0, needs_review=1)
    job = get_draft(database, result["draft_id"], ACTOR)
    assert job["review_reasons"] == {"1": "CROSS_SOURCE_DUPLICATE"}
    candidates = draft_candidates(database, job["id"], ACTOR, "invoice")
    assert [candidate["id"] for candidate in candidates] == [original["record_id"]]
    value = review(job)
    value["records"][0].update(decision="existing", existing_record_id=original["record_id"])
    preview = preview_draft(database, job["id"], value, ACTOR)
    assert preview["reused_identities"] == 1 and preview["counts"]["records"] == 0
    commit_draft(database, job["id"], preview["preview_id"], ACTOR)
    assert load_account_data(database, account)["records"] == [original]
    second_value["upload_id"] = str(uuid4())
    assert upload(database, second_key, second_value)["summary"]["unchanged"] == 1
    assert _count(database, CurrentRecord) == 1
    assert _count(database, SyncMatch) == 2


def test_ambiguous_foreign_invoices_require_review_and_one_explicit_link(storage):
    database, _ = storage
    account = _account(database)
    invoices, payments = key(database, "kivra", account), key(database, "nordea", account, "payments")
    assert upload(database, invoices, provider(rows=2))["summary"]["new"] == 2
    result = upload(database, payments, bank_payment("nordea"))
    assert result["summary"]["needs_review"] == 1 and _count(database, CurrentRecord) == 2
    job = get_draft(database, result["draft_id"], ACTOR)
    choices = draft_candidates(database, job["id"], ACTOR, "invoice")
    assert len(choices) == 2
    value = review(job)
    value["records"][0]["linked_invoice_id"] = choices[0]["id"]
    preview = preview_draft(database, job["id"], value, ACTOR)
    commit_draft(database, job["id"], preview["preview_id"], ACTOR)
    data, panel = overview(database, account)
    assert len(data["records"]) == 3
    assert panel["payment_schedule"]["total_outgoing_minor"] == 2 * choices[0]["amount_minor"]
    assert upload(database, payments, bank_payment("nordea", later=2))["summary"]["unchanged"] == 1


def test_a_second_bank_payment_cannot_claim_the_same_mailbox_invoice(storage):
    database, _ = storage
    account = _account(database)
    invoices = key(database, "kivra", account)
    first, second = key(database, "seb", account, "payments"), key(database, "nordea", account, "payments")
    upload(database, invoices, provider())
    upload(database, first, bank_payment())
    result = upload(database, second, bank_payment("nordea", later=2))
    assert result["summary"]["needs_review"] == 1 and _count(database, CurrentRecord) == 2
    job = get_draft(database, result["draft_id"], ACTOR)
    value = review(job)
    value["records"][0]["linked_invoice_id"] = draft_candidates(database, job["id"], ACTOR, "invoice")[0]["id"]
    with pytest.raises(SyncError, match="^SYNC_LINK_INVALID$"):
        preview_draft(database, job["id"], value, ACTOR)
    assert _count(database, CurrentRecord) == 2


def test_equal_raw_payment_identifiers_in_two_banks_do_not_bypass_existing_link(storage):
    database, _ = storage
    account = _account(database)
    invoices = key(database, "kivra", account)
    upload(database, invoices, provider())
    invoice = load_account_data(database, account)["records"][0]
    for bank in ["seb", "nordea"]:
        record = {"record_type": "payment", "source_record_id": "invented-shared-bank-row-id",
                  "observed_at": provider()["observation"]["observed_at"], "evidence_kind": "bank_ui",
                  "counterparty": invoice["counterparty"], "amount_minor": invoice["amount_minor"],
                  "currency": "SEK", "bank_payment_date": "2034-07-17", "direction": "out",
                  "payment_state": "scheduled", "status_original": "Schemalagd"}
        if bank == "seb":
            record.update(match_state="linked", linked_invoice={
                "source_record_id": invoice["source_record_id"], "source": "kivra",
                "source_user_alias": "invented-inbox-a"})
        batch = {"schema_version": "1", "batch_id": f"invented-{bank}-shared-id", "source": bank,
                 "source_user_alias": "invented-inbox-a", "captured_at": record["observed_at"],
                 "parser_version": "invented-provider-link-fixture-v1", "data_classification": "private",
                 "collections": [{"view_type": "payments", "observed_at": record["observed_at"],
                     "scope": {"source_account_alias": "invented-provider-account"},
                     "coverage": {"state": "partial", "rows_observed": 1, "pagination_state": "unknown"},
                     "records": [record]}]}
        preview = preview_import(database, batch, account, ACTOR, confirm_account_mapping=True)
        commit_import(database, preview["preview_id"], ACTOR)
    nordea = key(database, "nordea", account, "payments")
    result = upload(database, nordea, bank_payment("nordea", later=3))
    assert result["summary"]["needs_review"] == 1
    records = load_account_data(database, account)["records"]
    assert len(records) == 3
    nordea_record = next(row for row in records if row["source"] == "nordea")
    assert nordea_record["linked_invoice_id"] is None


def test_reviewed_mailbox_alias_remains_matchable_from_other_bank_after_key_purge(storage, monkeypatch):
    database, _ = storage
    account = _account(database)
    old_bank, mailbox = key(database, "seb", account), key(database, "kivra", account)
    upload(database, old_bank, bank_invoice())
    invoice = deepcopy(load_account_data(database, account)["records"][0])
    result = upload(database, mailbox, provider(later=1))
    job = get_draft(database, result["draft_id"], ACTOR)
    value = review(job)
    value["records"][0].update(decision="existing", existing_record_id=invoice["record_id"])
    preview = preview_draft(database, job["id"], value, ACTOR)
    commit_draft(database, job["id"], preview["preview_id"], ACTOR)
    future = datetime.now(UTC) + timedelta(days=99)
    monkeypatch.setattr(sync_service, "_now", lambda: future)
    sync_service.purge_expired(database)
    assert sync_service.list_capabilities(database, ACTOR) == []
    with pytest.raises(RuntimeError, match="^PROVIDER_SOURCES_DOWNGRADE_UNSUPPORTED$"):
        _downgrade(database, "0005_managed_sync_keys")
    payments = key(database, "nordea", account, "payments")
    result = upload(database, payments, bank_payment("nordea", later=2))
    assert result["summary"]["new"] == 1 and result["summary"]["needs_review"] == 0
    data, panel = overview(database, account)
    payment = next(row for row in data["records"] if row["record_type"] == "payment")
    assert payment["linked_invoice_id"] == invoice["record_id"]
    assert panel["payment_schedule"]["total_outgoing_minor"] == invoice["amount_minor"]
    assert next(row for row in data["records"] if row["record_type"] == "invoice") == invoice


def test_foreign_candidates_do_not_cross_person_plan_or_bank_only_boundaries(storage):
    database, _ = storage
    account, other_plan = _account(database), _account(database, "Invented other provider plan")
    mailbox = key(database, "kivra", account)
    upload(database, mailbox, provider())
    different_person = key(database, "nordea", account, "payments", source_user_alias="invented-other-inbox")
    different_plan = key(database, "nordea", other_plan, "payments")
    for issued in [different_person, different_plan]:
        upload(database, issued, bank_payment("nordea"))
        record = next(row for row in load_account_data(database, issued["capability"]["account_id"])["records"]
                      if row["record_type"] == "payment")
        assert record["linked_invoice_id"] is None
    pending = provider(amount_minor="333333")
    result = upload(database, mailbox, pending)
    assert draft_candidates(database, result["draft_id"], ACTOR, "payment") == []


def test_reverse_link_is_atomic_and_a_changed_bank_record_invalidates_preview(storage):
    database, _ = storage
    account = _account(database)
    payments, invoices = key(database, "nordea", account, "payments"), key(database, "kivra", account)
    upload(database, payments, bank_payment("nordea", later=0))
    result = upload(database, invoices, provider(later=1))
    job = get_draft(database, result["draft_id"], ACTOR)
    value = review(job)
    value["records"][0]["linked_payment_id"] = draft_candidates(database, job["id"], ACTOR, "payment")[0]["id"]
    preview = preview_draft(database, job["id"], value, ACTOR)
    upload(database, payments, bank_payment("nordea", later=2, status_original="Bokförd", payment_state="booked"))
    with pytest.raises(SyncError, match="^PREVIEW_STALE$"):
        commit_draft(database, job["id"], preview["preview_id"], ACTOR)
    data = load_account_data(database, account)
    assert len(data["records"]) == 1 and data["records"][0]["linked_invoice_id"] is None


def test_reverse_link_failure_rolls_back_invoice_and_matching_memory(storage, monkeypatch):
    database, _ = storage
    account = _account(database)
    payments, invoices = key(database, "nordea", account, "payments"), key(database, "kivra", account)
    upload(database, payments, bank_payment("nordea", later=0))
    result = upload(database, invoices, provider(later=1))
    job = get_draft(database, result["draft_id"], ACTOR)
    value = review(job)
    value["records"][0]["linked_payment_id"] = draft_candidates(database, job["id"], ACTOR, "payment")[0]["id"]
    preview = preview_draft(database, job["id"], value, ACTOR)
    original = sync_service._commit_reverse_links
    def fail(*args, **kwargs):
        original(*args, **kwargs)
        raise SyncError("SYNTHETIC_RELATION_FAILURE")
    monkeypatch.setattr(sync_service, "_commit_reverse_links", fail)
    with pytest.raises(SyncError, match="^SYNTHETIC_RELATION_FAILURE$"):
        commit_draft(database, job["id"], preview["preview_id"], ACTOR)
    assert _count(database, CurrentRecord) == _count(database, RecordObservation) == _count(database, SyncMatch) == 1
    assert load_account_data(database, account)["records"][0]["linked_invoice_id"] is None


def test_provider_migration_preserves_existing_keys_pending_previews_and_matches(storage):
    database, _ = storage
    account = _account(database)
    issued = key(database, "seb", account, "both")
    upload(database, issued, payload())
    result = upload(database, issued, _payload())
    job = get_draft(database, result["draft_id"], ACTOR)
    preview = preview_draft(database, job["id"], _review(job), ACTOR)
    before = load_account_data(database, account)
    _downgrade(database, "0005_managed_sync_keys")
    upgrade_database(database)
    assert load_account_data(database, account) == before
    assert reveal_capability(database, issued["capability"]["id"], ACTOR)["token"] == issued["token"]
    assert get_draft(database, job["id"], ACTOR)["preview_id"] == preview["preview_id"]
    assert upload(database, issued, payload(later=2))["summary"]["unchanged"] == 1
    with database.session() as session:
        assert session.scalar(text("SELECT version_num FROM alembic_version")) == "0010_learned_spending_rules"
        assert session.get(UploadCapability, issued["capability"]["id"]).source == "seb"
        assert session.get(ImportPreview, preview["preview_id"]) is not None
    if database.engine.dialect.name == "sqlite":
        with database.engine.connect() as connection:
            assert list(connection.execute(text("PRAGMA foreign_key_check"))) == []

@pytest.mark.parametrize("label,state", [("Kommande","scheduled"),("Osignerade","draft"),("Avvisade","failed"),
                                          ("Förberedd – ej signerad","draft"),("Inlagd för betalning","scheduled")])
def test_nordea_outgoing_labels_accepted_by_server(label, state):
    parse_input(provider("nordea", "payments", status_original=label, payment_state=state), UploadInput)
