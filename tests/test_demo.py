"""The bundled, wholly invented demo has the same checked result on both DBs."""

from datetime import date
from importlib.resources import files

import pytest

from household_finance.cli import _demo_init
from household_finance.forecast import build_overview
from household_finance.import_schema import ImportError as ImportFailure
from household_finance.import_service import (
    commit_import, load_account_data, preview_import,
)
from household_finance.models import Account


def test_bundled_demo_preview_commit_replay_and_forecast(storage):
    database, _ = storage
    with database.session() as session:
        account = Account(alias="demo-account", bank="synthetic")
        session.add(account)

    payload = files("household_finance").joinpath("demo/household-demo.json").read_bytes()
    actor = "synthetic-demo-reviewer"
    preview = preview_import(
        database, payload, account.id, actor, confirm_account_mapping=True
    )
    assert preview["counts"]["records"] == 15
    assert preview["counts"]["collections"] == 8
    assert load_account_data(database, account.id)["records"] == []

    receipt = commit_import(database, preview["preview_id"], actor)
    assert receipt["replayed"] is False
    original = load_account_data(database, account.id)
    assert len(original["records"]) == 15
    assert all(row["data_classification"] == "synthetic" for row in original["records"])

    another_preview = preview_import(
        database, payload, account.id, actor, confirm_account_mapping=True
    )
    repeated = commit_import(database, another_preview["preview_id"], actor)
    assert repeated["replayed"] is True
    assert repeated["receipt_id"] == receipt["receipt_id"]
    loaded = load_account_data(database, account.id)
    assert loaded["revision"] == original["revision"]
    assert loaded["records"] == original["records"]

    # 10,000 - (3,000 + 500 + 2,000 + 950 + 7,000) = -3,450.
    # A later 5,000 inflow gives 1,550. The already booked 500 is not
    # subtracted again, and November's 800 estimate is replaced by 950.
    for days, expected_end in [(30, 155_000), (60, 75_000), (90, -5_000)]:
        overview = build_overview(
            loaded["records"], loaded["collections"],
            as_of=date(2030, 11, 21), days=days, buffer_minor=200_000,
        )
        assert overview["balance"]["amount_minor"] == 1_000_000
        assert overview["lowest_balance_minor"] == -345_000
        assert overview["end_balance_minor"] == expected_end
        assert overview["top_up"]["amount_minor"] == 545_000
        assert overview["top_up"]["required_by"] == "2030-11-24"
        assert overview["provisional"] is True
        warnings = {warning["code"] for warning in overview["warnings"]}
        assert "INCOMPLETE_COLLECTION" in warnings
        assert "UNKNOWN_AMOUNT" in warnings

        by_reference = {row["reference"]: row for row in overview["invoices"]}
        assert by_reference["000123451"]["status"] == "action_required"
        assert by_reference["000123452"]["status"] == "draft"
        assert by_reference["000123453"]["status"] == "scheduled"
        assert by_reference["000123454"]["status"] == "booked"
        assert by_reference["000123455"]["status"] == "needs_review"


def test_demo_without_balance_can_later_add_balance(storage):
    database, _ = storage
    created = _demo_init(database, without_balance=True)
    assert created["view_mode"] == "payments_only"
    assert created["replayed"] is False
    repeated = _demo_init(database, without_balance=True)
    assert repeated["replayed"] is True
    assert repeated["account_id"] == created["account_id"]

    loaded = load_account_data(database, created["account_id"])
    for days, expected_total in [(30, 1_345_000), (60, 1_425_000), (90, 1_505_000)]:
        overview = build_overview(
            loaded["records"], loaded["collections"],
            as_of=date(2030, 11, 21), days=days, buffer_minor=200_000,
        )
        assert overview["view_mode"] == "payments_only"
        assert overview["balance"]["amount_minor"] is None
        assert overview["top_up"]["amount_minor"] is None
        assert overview["payment_schedule"]["total_outgoing_minor"] == expected_total
        assert overview["payment_schedule"]["provisional"] is True

    with_balance = _demo_init(database)
    assert with_balance["account_id"] == created["account_id"]
    loaded = load_account_data(database, created["account_id"])
    overview = build_overview(
        loaded["records"], loaded["collections"],
        as_of=date(2030, 11, 21), days=30, buffer_minor=200_000,
    )
    assert overview["view_mode"] == "balance"
    assert overview["payment_schedule"] is None
    assert overview["top_up"]["amount_minor"] == 545_000

    with pytest.raises(ImportFailure, match="DEMO_WITHOUT_BALANCE_REQUIRES_NEW_DATABASE"):
        _demo_init(database, without_balance=True)
