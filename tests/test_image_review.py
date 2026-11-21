"""Synthetic screenshot reviews exercise the actual import path on both engines."""

from copy import deepcopy
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
import json
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from household_finance.forecast import build_overview
from household_finance.image_review import (
    candidates, commit_image_review, image_batch_id, image_receipt, preview_image_review,
)
from household_finance.import_models import (
    CurrentRecord, ImportPreview, ImportReceipt, RecordObservation,
)
from household_finance.import_schema import MAX_IMPORT_BYTES, ImportError
from household_finance.import_service import commit_import, load_account_data, preview_import
from household_finance.models import Account


OBSERVED = "2030-11-21T11:00:00+00:00"
CAPTURED = "2030-11-24T12:00:00+00:00"
ACTOR = "synthetic-panel-member"
SOURCE_ACCOUNT = "Synthetic source account"


def _account(database, alias="Synthetic local plan"):
    with database.session() as session:
        account = Account(alias=alias)
        session.add(account)
    return account.id


def _job(account, image="synthetic-image-one", **changes):
    return {
        "id": uuid4().hex, "actor": ACTOR, "account_id": account,
        "bank": "seb", "source_user_alias": "member-a",
        "source_account_alias": SOURCE_ACCOUNT, "view_type": "invoices",
        "image_digest": sha256(image.encode()).hexdigest(), "captured_at": CAPTURED,
        "expires_at": (datetime.now(UTC) + timedelta(minutes=30)).isoformat(),
        **changes,
    }


def _invoice(**changes):
    return {
        "record_type": "invoice", "counterparty": "Invented supplier <b>text</b>",
        "amount_minor": "300050", "currency": "SEK", "reference": "00012345",
        "invoice_due_date": "2030-11-25", "invoice_state": "open",
        "payment_state": "not_scheduled", "status_original": "Synthetic new invoice",
        **changes,
    }


def _payment(**changes):
    return {
        "record_type": "payment", "counterparty": "Invented supplier <b>text</b>",
        "amount_minor": "300050", "currency": "SEK", "reference": "00012345",
        "direction": "out", "payment_state": "scheduled",
        "bank_payment_date": "2030-11-25", "funds_required_by": "2030-11-24",
        **changes,
    }


def _line(record=None, **changes):
    return {
        "client_id": "row-1", "decision": "new", "existing_record_id": None,
        "linked_invoice_id": None, "linked_payment_id": None,
        "record": _invoice() if record is None else record, **changes,
    }


def _review(rows=None, **changes):
    return {
        "observed_at": OBSERVED, "observation_confirmed": True,
        "review_confirmed": True, "confirm_account_mapping": True,
        "records": [_line()] if rows is None else rows, **changes,
    }


def _preview(database, job, payload=None, actor=ACTOR):
    result = preview_image_review(database, job, _review() if payload is None else payload, actor)
    job["preview_id"] = result["preview_id"]
    return result


def _import(database, job, payload=None, actor=ACTOR):
    result = _preview(database, job, payload, actor)
    receipt = commit_image_review(database, job, result["preview_id"], actor)
    return result, receipt


def _count(database, model):
    with database.session() as session:
        return session.scalar(select(func.count()).select_from(model))


def _overview(database, account):
    loaded = load_account_data(database, account)
    return build_overview(loaded["records"], loaded["collections"], as_of=date(2030, 11, 21))


def _normal_payload():
    row = _invoice()
    row.update(amount_minor=300050, source_record_id="synthetic-normal-invoice",
               observed_at=OBSERVED, evidence_kind="manual")
    return {
        "schema_version": "1", "batch_id": "synthetic-normal-batch", "source": "seb",
        "source_user_alias": "member-a", "captured_at": CAPTURED,
        "parser_version": "synthetic-normal-v1", "data_classification": "synthetic",
        "collections": [{
            "view_type": "invoices", "observed_at": OBSERVED,
            "scope": {"source_account_alias": SOURCE_ACCOUNT},
            "coverage": {"state": "partial", "rows_observed": 1, "pagination_state": "unknown"},
            "records": [row],
        }],
    }


@pytest.mark.parametrize("bank", ["seb", "nordea"])
def test_review_preview_commits_only_confirmed_fields_and_exact_image_replays(storage, bank):
    database, _ = storage
    account = _account(database)
    job = _job(account, bank=bank)
    assert image_receipt(database, bank, "member-a", account, job["image_digest"]) is None
    preview = _preview(database, job, json.dumps(_review()).encode())
    assert preview["counts"]["new"] == 1
    assert _count(database, CurrentRecord) == 0
    row = preview["records"][0]
    assert row["source"] == bank
    assert row["source_user_alias"] == "member-a"
    assert row["source_record_id"].startswith("local-image-v1:")
    assert row["reference"] == "00012345" and row["amount_minor"] == 300050
    assert row["counterparty"] == "Invented supplier <b>text</b>"
    assert row["evidence_kind"] == "bank_ui" and row["data_classification"] == "private"
    assert row["assumptions"] and "not a bank-issued" in row["assumptions"][0]
    assert preview["collections"][0]["coverage"]["state"] == "partial"
    assert preview["collections"][0]["coverage"]["rows_observed"] == 1
    assert "PARTIAL_SCREENSHOT" in preview["warnings"]
    receipt = commit_image_review(database, job, preview["preview_id"], ACTOR)
    assert receipt["replayed"] is False
    with database.session() as session:
        assert session.get(ImportPreview, preview["preview_id"]).payload["parser_version"] == "image-review-v1"
    replay = commit_image_review(database, None, preview["preview_id"], ACTOR)
    exact = image_receipt(database, bank, "member-a", account, job["image_digest"])
    assert exact == replay and replay["receipt_id"] == receipt["receipt_id"]
    assert replay["replayed"] is True
    assert image_receipt(database, bank, "member-b", account, job["image_digest"]) is None
    assert _count(database, CurrentRecord) == _count(database, ImportReceipt) == 1
    assert _count(database, RecordObservation) == 1


def test_changed_picture_reuses_explicit_identity_and_old_picture_cannot_rewrite(storage):
    database, _ = storage
    account = _account(database)
    original, _ = _import(database, _job(account))
    row = original["records"][0]
    change = _review([_line(_invoice(amount_minor="320000"), decision="existing",
                           existing_record_id=row["record_id"])],
                     observed_at="2030-11-22T11:00:00+00:00")
    updated, receipt = _import(database, _job(account, "different-synthetic-picture"), change)
    assert updated["records"][0]["source_record_id"] == row["source_record_id"]
    assert receipt["counts"]["updated"] == 1
    change["observed_at"] = "2030-11-20T11:00:00+00:00"
    change["records"][0]["record"]["amount_minor"] = "100000"
    _, old = _import(database, _job(account, "old-synthetic-picture"), change)
    assert old["counts"]["older"] == 1
    rows = load_account_data(database, account)["records"]
    assert len(rows) == 1 and rows[0]["amount_minor"] == 320000
    assert _count(database, RecordObservation) == 3


def test_two_explicit_new_similar_payments_remain_separate(storage):
    database, _ = storage
    account = _account(database)
    job = _job(account, view_type="payments")
    rows = [_line(_payment(), client_id=f"row-{n}") for n in (1, 2)]
    preview, receipt = _import(database, job, _review(rows))
    assert receipt["counts"]["new"] == 2
    assert len({r["source_record_id"] for r in preview["records"]}) == 2
    assert _count(database, CurrentRecord) == 2
    assert _overview(database, account)["payment_schedule"]["total_outgoing_minor"] == 600100


def test_linked_payment_and_booking_settle_one_invoice_without_double_cost(storage):
    database, _ = storage
    account = _account(database)
    bill, _ = _import(database, _job(account))
    invoice_id = bill["records"][0]["record_id"]
    order, _ = _import(database, _job(account, "synthetic-payment", view_type="payments"),
                       _review([_line(_payment(), linked_invoice_id=invoice_id)]))
    payment_id = order["records"][0]["record_id"]
    before = _overview(database, account)
    assert before["invoices"][0]["status"] == "scheduled"
    assert before["payment_schedule"]["total_outgoing_minor"] == 300050
    booking = {
        "record_type": "booked_transaction", "amount_minor": "300050", "currency": "SEK",
        "direction": "out", "payment_state": "booked", "booked_date": "2030-11-20",
        "effective_at": "2030-11-20T11:00:00+00:00",
    }
    _import(database, _job(account, "synthetic-booking", view_type="booked_transactions"),
            _review([_line(booking, linked_invoice_id=invoice_id, linked_payment_id=payment_id)]))
    after = _overview(database, account)
    assert after["invoices"][0]["status"] == "booked"
    assert after["invoices"][0]["remaining_minor"] == 0
    assert after["payment_schedule"]["total_outgoing_minor"] == 0
    assert _count(database, CurrentRecord) == 3


def test_existing_link_survives_later_image_omission(storage):
    database, _ = storage
    account = _account(database)
    bill, _ = _import(database, _job(account))
    invoice_id = bill["records"][0]["record_id"]
    order, _ = _import(database, _job(account, "synthetic-linked-payment", view_type="payments"),
                       _review([_line(_payment(), linked_invoice_id=invoice_id)]))
    payment = order["records"][0]
    update, _ = _import(database, _job(account, "synthetic-payment-again", view_type="payments"),
                       _review([_line(_payment(), decision="existing", existing_record_id=payment["record_id"])],
                               observed_at="2030-11-22T11:00:00+00:00"))
    assert update["records"][0]["linked_invoice_id"] == invoice_id
    assert update["records"][0]["match_state"] == "linked"
    assert _overview(database, account)["payment_schedule"]["total_outgoing_minor"] == 300050
    assert _count(database, CurrentRecord) == 2


@pytest.mark.parametrize("confirmation", ["observation_confirmed", "review_confirmed", "confirm_account_mapping"])
def test_required_confirmations_prevent_any_preview(storage, confirmation):
    database, _ = storage
    job = _job(_account(database))
    payload = _review(**{confirmation: False})
    with pytest.raises(ImportError, match="^IMAGE_REVIEW_REQUIRED$"):
        preview_image_review(database, job, payload, ACTOR)
    payload.pop(confirmation)
    with pytest.raises(ImportError, match="^IMAGE_REVIEW_INVALID$"):
        preview_image_review(database, job, payload, ACTOR)
    assert _count(database, ImportPreview) == _count(database, CurrentRecord) == 0


def test_observation_time_and_noninvoice_account_scope_are_required(storage):
    database, _ = storage
    account = _account(database)
    job = _job(account)
    for timestamp, error in (("2030-11-21T11:00:00", "IMAGE_REVIEW_INVALID"),
                             ("2030-11-25T11:00:00Z", "IMAGE_OBSERVATION_AFTER_CAPTURE")):
        with pytest.raises(ImportError, match=f"^{error}$"):
            preview_image_review(database, job, _review(observed_at=timestamp), ACTOR)
    payment_job = _job(account, view_type="payments", source_account_alias=None)
    with pytest.raises(ImportError, match="^IMAGE_SOURCE_ACCOUNT_REQUIRED$"):
        preview_image_review(database, payment_job, _review([_line(_payment())]), ACTOR)
    assert _count(database, ImportPreview) == 0
    job["source_account_alias"] = None
    assert _preview(database, job)["counts"]["new"] == 1


def test_candidates_and_matches_are_bound_to_bank_person_account_and_type(storage):
    database, _ = storage
    account = _account(database)
    other_account = _account(database, "Other synthetic plan")
    jobs = [
        _job(account), _job(account, "other-bank", bank="nordea"),
        _job(account, "other-person", source_user_alias="member-b"),
        _job(other_account, "other-account"), _job(account, "other-type", view_type="payments"),
    ]
    ids = []
    for job in jobs:
        review = _review([_line(_payment())]) if job["view_type"] == "payments" else _review()
        preview, _ = _import(database, job, review)
        ids.append(preview["records"][0]["record_id"])
    normal = _normal_payload()
    normal["collections"][0]["records"][0]["source_record_id"] = None
    preview = preview_import(database, normal, account, ACTOR, confirm_account_mapping=True)
    commit_import(database, preview["preview_id"], ACTOR)
    active = _job(account, "candidate-picture")
    assert [r["id"] for r in candidates(database, active, "invoice")] == [ids[0]]
    for record_id in ids[1:] + ["0" * 64]:
        with pytest.raises(ImportError, match="^IMAGE_MATCH_INVALID$"):
            _preview(database, active, _review([_line(decision="existing", existing_record_id=record_id)]))
    assert [r["id"] for r in candidates(database, _job(account, source_user_alias="member-b"), "payment")] == [ids[-1]]
    with pytest.raises(ImportError, match="^IMAGE_RECORD_TYPE_MISMATCH$"):
        _preview(database, active, _review([_line(_payment())]))
    with pytest.raises(ImportError, match="^IMAGE_VIEW_UNSUPPORTED$"):
        candidates(database, active, "reservation")


def test_link_cannot_cross_bank_account_or_target_type(storage):
    database, _ = storage
    account = _account(database)
    other_account = _account(database, "Other synthetic plan")
    wrong_targets = []
    for job, review in (
        (_job(account, "wrong-bank", bank="nordea"), _review()),
        (_job(other_account, "wrong-account"), _review()),
        (_job(account, "wrong-type", view_type="payments"), _review([_line(_payment())])),
    ):
        imported, _ = _import(database, job, review)
        wrong_targets.append(imported["records"][0]["record_id"])
    baseline = _count(database, ImportPreview)
    for record_id in wrong_targets + ["0" * 64]:
        with pytest.raises(ImportError, match="^IMAGE_LINK_INVALID$"):
            _preview(database, _job(account, "link-picture", view_type="payments"),
                     _review([_line(_payment(), linked_invoice_id=record_id)]))
    with pytest.raises(ImportError, match="^IMAGE_LINK_INVALID$"):
        _preview(database, _job(account, "unsupported-link"),
                 _review([_line(linked_payment_id=wrong_targets[-1])]))
    assert _count(database, ImportPreview) == baseline


def test_duplicate_match_or_client_id_is_rejected_without_saving(storage):
    database, _ = storage
    account = _account(database)
    imported, _ = _import(database, _job(account))
    record_id = imported["records"][0]["record_id"]
    baseline = _count(database, ImportPreview)
    for rows in (
        [_line(), _line()],
        [_line(client_id=f"row-{n}", decision="existing", existing_record_id=record_id) for n in (1, 2)],
    ):
        with pytest.raises(ImportError, match="^IMAGE_DUPLICATE_RECORD$"):
            _preview(database, _job(account, "duplicate-picture"), _review(rows))
    with pytest.raises(ImportError, match="^IMAGE_MATCH_INVALID$"):
        _preview(database, _job(account, "new-with-existing-id"), _review([_line(existing_record_id=record_id)]))
    assert _count(database, ImportPreview) == baseline
    assert _count(database, CurrentRecord) == 1


def test_preview_is_owned_bound_to_latest_review_and_uncommitted_job_cannot_disappear(storage):
    database, _ = storage
    account = _account(database)
    job = _job(account)
    with pytest.raises(ImportError, match="^IMAGE_JOB_NOT_FOUND$"):
        _preview(database, job, actor="other-member")
    first = _preview(database, job)
    with pytest.raises(ImportError, match="^PREVIEW_NOT_FOUND$"):
        commit_image_review(database, None, first["preview_id"], "other-member")
    with pytest.raises(ImportError, match="^IMAGE_JOB_EXPIRED$"):
        commit_image_review(database, None, first["preview_id"], ACTOR)
    second = _preview(database, job, _review([_line(_invoice(amount_minor="320000"))]))
    with pytest.raises(ImportError, match="^IMAGE_PREVIEW_MISMATCH$"):
        commit_image_review(database, job, first["preview_id"], ACTOR)
    unrelated = _job(account, "different-job", preview_id=second["preview_id"])
    with pytest.raises(ImportError, match="^IMAGE_PREVIEW_MISMATCH$"):
        commit_image_review(database, unrelated, second["preview_id"], ACTOR)
    assert _count(database, CurrentRecord) == 0
    receipt = commit_image_review(database, job, second["preview_id"], ACTOR)
    assert receipt["counts"]["new"] == 1
    assert load_account_data(database, account)["records"][0]["amount_minor"] == 320000
    with pytest.raises(ImportError, match="^BATCH_CONFLICT$"):
        commit_image_review(database, None, first["preview_id"], ACTOR)


def test_stale_preview_cannot_bypass_current_data_revision(storage):
    database, _ = storage
    account = _account(database)
    jobs = [_job(account, image) for image in ("revision-one", "revision-two")]
    previews = [_preview(database, job) for job in jobs]
    commit_image_review(database, jobs[0], previews[0]["preview_id"], ACTOR)
    with pytest.raises(ImportError, match="^PREVIEW_STALE$"):
        commit_image_review(database, jobs[1], previews[1]["preview_id"], ACTOR)
    assert _count(database, CurrentRecord) == 1
    fresh = _preview(database, jobs[1])
    commit_image_review(database, jobs[1], fresh["preview_id"], ACTOR)
    assert _count(database, CurrentRecord) == 2


def test_amount_precision_unknown_fields_and_negative_balance(storage):
    database, _ = storage
    account = _account(database)
    maximum = str(2**63 - 1)
    precise, _ = _import(database, _job(account), _review([_line(_invoice(amount_minor=maximum))]))
    assert precise["records"][0]["amount_minor"] == 2**63 - 1
    unknown, _ = _import(database, _job(account, "unknown-money"),
                         _review([_line(_invoice(amount_minor=None, invoice_state="unknown", currency="USD"))]))
    assert unknown["records"][0]["amount_minor"] is None
    assert {"UNKNOWN_AMOUNT", "UNKNOWN_STATUS", "UNSUPPORTED_CURRENCY"} <= set(unknown["warnings"])
    balance = {"record_type": "balance", "amount_minor": str(-(2**63)), "currency": "SEK", "balance_type": "booked"}
    negative, _ = _import(database, _job(account, "negative-balance", view_type="balances"), _review([_line(balance)]))
    assert negative["records"][0]["amount_minor"] == -(2**63)
    for value in ("-1", str(2**63)):
        with pytest.raises(ImportError, match="^INVALID_AMOUNT$"):
            _preview(database, _job(account, "invalid-invoice-money"), _review([_line(_invoice(amount_minor=value))]))


@pytest.mark.parametrize("value", [True, 300050, 3000.5, "3000.50", "1e3", str(2**63)])
def test_lossy_or_invalid_money_is_rejected(storage, value):
    database, _ = storage
    job = _job(_account(database))
    with pytest.raises(ImportError, match="^INVALID_AMOUNT$"):
        _preview(database, job, _review([_line(_invoice(amount_minor=value))]))
    assert _count(database, ImportPreview) == _count(database, CurrentRecord) == 0


def test_client_cannot_supply_unreviewed_identifiers_or_evidence(storage):
    database, _ = storage
    job = _job(_account(database))
    fields = {
        "source_record_id": "SYNTHETIC_SECRET_DO_NOT_ECHO", "evidence_kind": "manual",
        "observed_at": OBSERVED, "derived_rule": "invented", "derived_from": [],
        "assumptions": [], "match_state": "linked", "linked_invoice": {}, "clear_links": [],
        "unexpected": "SYNTHETIC_SECRET_DO_NOT_ECHO",
    }
    for name, value in fields.items():
        with pytest.raises(ImportError, match="^IMAGE_REVIEW_FIELD_FORBIDDEN$") as raised:
            _preview(database, job, _review([_line(_invoice(**{name: value}))]))
        assert "SYNTHETIC_SECRET" not in str(raised.value)
    with pytest.raises(ImportError, match="^IMAGE_REVIEW_INVALID$"):
        _preview(database, job, _review(cookies="SYNTHETIC_SECRET_DO_NOT_ECHO"))
    payload = _review()
    payload["records"][0].pop("decision")
    with pytest.raises(ImportError, match="^IMAGE_REVIEW_INVALID$"):
        _preview(database, job, payload)
    with pytest.raises(ImportError, match="^IMAGE_REVIEW_INVALID$"):
        _preview(database, job, _review([_line(client_id=f"row-{n}") for n in range(51)]))
    assert _count(database, ImportPreview) == 0


def test_strict_json_rejects_duplicate_keys_null_bytes_nonfinite_and_oversize(storage):
    database, _ = storage
    job = _job(_account(database))
    for payload, code in (
        ('{"observed_at":"one","observed_at":"two"}', "DUPLICATE_JSON_KEY"),
        ('{"value":NaN}', "INVALID_JSON"),
        ('{"value":"nul\\u0000text"}', "INVALID_IMPORT_SCHEMA"),
        (b"x" * (MAX_IMPORT_BYTES + 1), "IMPORT_TOO_LARGE"),
        (b"\xff", "INVALID_JSON"),
    ):
        with pytest.raises(ImportError, match=f"^{code}$"):
            _preview(database, job, payload)
    assert _count(database, ImportPreview) == _count(database, CurrentRecord) == 0
    assert _preview(database, job, json.dumps(_review()))["counts"]["new"] == 1


def test_expired_or_unbound_job_and_normal_json_preview_are_not_image_commit_authority(storage):
    database, _ = storage
    account = _account(database)
    job = _job(account)
    preview = _preview(database, job)
    expired = {**job, "expires_at": (datetime.now(UTC) - timedelta(seconds=1)).isoformat()}
    with pytest.raises(ImportError, match="^IMAGE_JOB_EXPIRED$"):
        commit_image_review(database, expired, preview["preview_id"], ACTOR)
    with pytest.raises(ImportError, match="^IMAGE_JOB_NOT_FOUND$"):
        preview_image_review(database, None, _review(), ACTOR)
    normal = preview_import(database, _normal_payload(), account, ACTOR, confirm_account_mapping=True)
    with pytest.raises(ImportError, match="^IMAGE_PREVIEW_MISMATCH$"):
        commit_image_review(database, None, normal["preview_id"], ACTOR)
    assert _count(database, CurrentRecord) == 0
    commit_import(database, normal["preview_id"], ACTOR)
    with pytest.raises(ImportError, match="^IMAGE_PREVIEW_MISMATCH$"):
        commit_image_review(database, None, normal["preview_id"], ACTOR)
    assert _count(database, CurrentRecord) == 1


def test_image_identity_is_stable_and_separates_each_scope():
    digest = sha256(b"wholly invented pixels").hexdigest()
    baseline = image_batch_id(digest, "seb", "member-a", "local-account-a")
    assert baseline == image_batch_id(digest, "seb", "member-a", "local-account-a")
    assert baseline.startswith("image-v1-") and len(baseline) <= 128
    identities = {
        baseline, image_batch_id(digest, "nordea", "member-a", "local-account-a"),
        image_batch_id(digest, "seb", "member-b", "local-account-a"),
        image_batch_id(digest, "seb", "member-a", "local-account-b"),
        image_batch_id(sha256(b"different invented pixels").hexdigest(), "seb", "member-a", "local-account-a"),
    }
    assert len(identities) == 5
    with pytest.raises(ImportError, match="^IMAGE_BANK_UNSUPPORTED$"):
        image_batch_id(digest, "unknown-bank", "member-a", "local-account-a")
    with pytest.raises(ImportError, match="^IMAGE_CONTEXT_INVALID$"):
        image_batch_id("bad-digest", "seb", "member-a", "local-account-a")
