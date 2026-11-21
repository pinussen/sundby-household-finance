"""Behavior shared by SQLite and PostgreSQL, using only invented values."""

import logging
import traceback
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import func, inspect, select, text

from household_finance.database import DatabaseError, create_database
from household_finance.migrations import upgrade_database
from household_finance.models import Account, BalanceSnapshot


OBSERVED_AT = datetime(2030, 10, 27, 2, 30, tzinfo=ZoneInfo("Europe/Stockholm"), fold=1)
ACCOUNT_ID = "00000000-0000-4000-8000-000000000001"


def _account(database, alias="Påhittat räkningskonto"):
    with database.session() as session:
        account = Account(id=ACCOUNT_ID, alias=alias)
        session.add(account)
    return account.id


def _snapshot(account_id, **changes):
    values = {
        "account_id": account_id,
        "balance_type": "booked",
        "amount_minor": 300_050,
        "observed_at": OBSERVED_AT,
    }
    values.update(changes)
    return BalanceSnapshot(**values)


def test_migrations_create_schema_and_are_safe_to_repeat(storage):
    database, _ = storage
    expected = {"accounts", "balance_snapshots", "alembic_version"}
    assert expected <= set(inspect(database.engine).get_table_names())
    account_id = _account(database)
    upgrade_database(database)
    with database.session() as session:
        assert session.get(Account, account_id).alias == "Påhittat räkningskonto"
        assert session.scalar(text("SELECT version_num FROM alembic_version"))


@pytest.mark.parametrize("amount_minor", [300_050, -123_450, 2**60 + 37])
def test_exact_money_and_utc_instant_survive_reopening(storage, amount_minor):
    database, settings = storage
    account_id = _account(database)
    with database.session() as session:
        snapshot = _snapshot(account_id, amount_minor=amount_minor)
        session.add(snapshot)
    snapshot_id = snapshot.id
    database.close()

    reopened = create_database(settings)
    try:
        with reopened.session() as session:
            row = session.get(BalanceSnapshot, snapshot_id)
            assert row.account_id == ACCOUNT_ID
            assert type(row.amount_minor) is int
            assert row.amount_minor == amount_minor
            assert row.observed_at == OBSERVED_AT.astimezone(UTC)
            assert row.observed_at.tzinfo is UTC
            assert row.created_at.tzinfo is UTC
            assert row.effective_at is None
            assert row.currency == "SEK"
            assert row.account.alias == "Påhittat räkningskonto"
    finally:
        reopened.close()


def test_available_balance_and_effective_time_remain_separate(storage):
    database, _ = storage
    account_id = _account(database)
    effective = datetime(2030, 10, 26, 23, 0, tzinfo=UTC)
    with database.session() as session:
        session.add(_snapshot(account_id, amount_minor=100_000))
        session.add(_snapshot(account_id, balance_type="available", amount_minor=90_000,
                              effective_at=effective))
    with database.session() as session:
        rows = {row.balance_type: row for row in session.scalars(select(BalanceSnapshot))}
        assert rows["booked"].amount_minor == 100_000
        assert rows["available"].amount_minor == 90_000
        assert rows["available"].effective_at == effective
        assert rows["available"].observed_at == OBSERVED_AT.astimezone(UTC)


def test_error_after_flush_rolls_back_the_whole_operation(storage):
    database, _ = storage
    with pytest.raises(RuntimeError, match="synthetic failure"):
        with database.session() as session:
            session.add(Account(alias="Synthetic rollback example"))
            session.flush()
            raise RuntimeError("synthetic failure")
    with database.session() as session:
        assert session.scalar(select(func.count()).select_from(Account)) == 0


def test_invalid_foreign_key_is_rejected_after_a_new_connection(storage):
    database, _ = storage
    database.close()
    with pytest.raises(DatabaseError, match="^DATABASE_OPERATION_FAILED$"):
        with database.session() as session:
            session.add(_snapshot(ACCOUNT_ID))
    with database.session() as session:
        assert session.scalar(select(func.count()).select_from(BalanceSnapshot)) == 0


def test_account_with_a_balance_cannot_be_deleted(storage):
    database, _ = storage
    account_id = _account(database)
    with database.session() as session:
        session.add(_snapshot(account_id))
    with pytest.raises(DatabaseError):
        with database.session() as session:
            session.delete(session.get(Account, account_id))
    with database.session() as session:
        assert session.get(Account, account_id) is not None
        assert session.scalar(select(func.count()).select_from(BalanceSnapshot)) == 1


@pytest.mark.parametrize("invalid_amount", [True, 3000.50, "300050", 2**63, -(2**63)-1])
def test_invalid_money_cannot_be_silently_coerced(storage, invalid_amount):
    database, _ = storage
    account_id = _account(database)
    with pytest.raises(DatabaseError):
        with database.session() as session:
            session.add(_snapshot(account_id, amount_minor=invalid_amount))
    with database.session() as session:
        assert session.scalar(select(func.count()).select_from(BalanceSnapshot)) == 0


def test_timestamp_without_timezone_is_rejected(storage):
    database, _ = storage
    account_id = _account(database)
    with pytest.raises(DatabaseError):
        with database.session() as session:
            session.add(_snapshot(account_id, observed_at=datetime(2030, 11, 2, 12, 0)))


@pytest.mark.parametrize("change", [{"currency": "USD"}, {"balance_type": "surprise"}])
def test_schema_constraints_reject_unsupported_values(storage, change):
    database, _ = storage
    account_id = _account(database)
    with pytest.raises(DatabaseError):
        with database.session() as session:
            session.add(_snapshot(account_id, **change))


def test_database_errors_and_sql_logs_do_not_disclose_row_values(storage, caplog):
    database, _ = storage
    private_marker = "SYNTHETIC-PRIVATE-ROW-DO-NOT-LOG"
    _account(database, alias=private_marker)
    caplog.set_level(logging.DEBUG, logger="sqlalchemy.engine")
    with pytest.raises(DatabaseError) as caught:
        with database.session() as session:
            session.add(Account(alias=private_marker))
    public_traceback = "".join(traceback.format_exception(caught.value))
    assert str(caught.value) == "DATABASE_OPERATION_FAILED"
    assert private_marker not in public_traceback
    assert private_marker not in caplog.text


@pytest.mark.parametrize("change", [
    {"alias": ""}, {"alias": "   "}, {"alias": "x" * 101},
    {"bank": "x" * 33}, {"id": "x" * 37},
])
def test_text_constraints_match_across_backends(storage, change):
    database, _ = storage
    values = {"alias": "Synthetic account", **change}
    with pytest.raises(DatabaseError):
        with database.session() as session:
            session.add(Account(**values))
    with database.session() as session:
        assert session.scalar(select(func.count()).select_from(Account)) == 0


def test_connections_use_the_required_database_guards(storage):
    database, settings = storage
    if settings.backend != "postgresql":
        with database.session() as session:
            assert session.scalar(text("PRAGMA foreign_keys")) == 1
        return
    with database.session() as session:
        privileges = session.execute(text(
            "SELECT rolsuper, rolcreatedb, rolcreaterole FROM pg_roles WHERE rolname = current_user"
        )).one()
        assert tuple(privileges) == (False, False, False)
