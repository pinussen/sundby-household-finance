import pytest
from sqlalchemy import select

from household_finance.spending import (
    FinancialAccount, SpendingTransaction, import_booked, monthly_spending,
    set_category_rule, set_manual_category,
)


def payload(*transactions, transport="fixture"):
    return {"version": 1, "transport": transport,
            "account": {"alias": "invented-card-01", "kind": "card", "currency": "SEK"},
            "transactions": list(transactions)}


def purchase(source="synthetic-purchase-001", amount="-123.45", **extra):
    return {"source_id": source, "booked_on": "2026-11-02", "merchant": "Example Market", "amount": amount, "currency": "SEK", "type": "purchase", **extra}


def test_import_retry_twins_transport_and_refund_and_bill_payment(storage):
    db, _ = storage
    entries = [purchase(), purchase("synthetic-purchase-002"),
               purchase("synthetic-refund-001", "12.30", type="refund"),
               purchase("synthetic-card-payment-001", "-135.75", type="card_payment")]
    assert import_booked(db, payload(*entries)) == {"inserted": 4, "updated": 0, "unchanged": 0}
    assert import_booked(db, payload(*entries)) == {"inserted": 0, "updated": 0, "unchanged": 4}
    assert import_booked(db, payload(*entries, transport="file")) == {"inserted": 0, "updated": 0, "unchanged": 4}
    spending = monthly_spending(db, 2026, 11)
    assert len(spending) == 3
    assert sum(row["amount_minor"] for row in spending) == -23460


def test_manual_category_survives_reimport_and_rule(storage):
    db, _ = storage
    set_category_rule(db, "Example Market", "Groceries")
    import_booked(db, payload(purchase()))
    with db.session() as session:
        tx = session.scalar(select(SpendingTransaction))
        assert tx.category == "Groceries"
        tx_id = tx.id
    set_manual_category(db, tx_id, "Household")
    import_booked(db, payload(purchase(transport="api")))
    with db.session() as session:
        tx = session.get(SpendingTransaction, tx_id)
        assert tx.category == "Household" and tx.manual_category == "Household"


def test_invalid_input_rolls_back_entire_batch_and_precision(storage):
    db, _ = storage
    good = purchase()
    bad = purchase("synthetic-bad-001", "1.001")
    with pytest.raises(ValueError):
        import_booked(db, payload(good, bad))
    with db.session() as session:
        assert session.scalar(select(SpendingTransaction)) is None
    assert import_booked(db, payload(purchase(amount="-0.01")))["inserted"] == 1
    with db.session() as session:
        assert session.scalar(select(SpendingTransaction)).amount_minor == -1


def test_duplicate_source_in_batch_rejected(storage):
    db, _ = storage
    with pytest.raises(ValueError):
        import_booked(db, payload(purchase(), purchase()))


def test_migration_preserves_existing_bill_data(storage):
    db, _ = storage
    from household_finance.models import Account
    with db.session() as session:
        session.add(Account(alias="synthetic-existing-plan", bank="manual", currency="SEK"))
    from household_finance.migrations import upgrade_database
    upgrade_database(db)
    with db.session() as session:
        assert session.scalar(select(Account).where(Account.alias == "synthetic-existing-plan")) is not None
        assert session.scalar(select(FinancialAccount)) is None
