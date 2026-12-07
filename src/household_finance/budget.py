"""Shared monthly category targets and actual classified spending in SEK."""
from collections import defaultdict

from sqlalchemy import BigInteger, Column, Date, String, Table, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from .models import Base
from .spending import EXPENSE_TYPES, monthly_details


targets = Table(
    "budget_targets", Base.metadata,
    Column("category", String(100), primary_key=True),
    Column("effective_month", Date, primary_key=True),
    Column("amount_minor", BigInteger, nullable=False),
)


def set_target(database, month, category, amount_minor):
    with database.session() as session:
        insert = sqlite_insert if session.bind.dialect.name == "sqlite" else pg_insert
        statement = insert(targets).values(category=category, effective_month=month, amount_minor=amount_minor)
        session.execute(statement.on_conflict_do_update(
            index_elements=[targets.c.category, targets.c.effective_month],
            set_={"amount_minor": statement.excluded.amount_minor},
        ))


def monthly_budget(database, month):
    details = monthly_details(database, month.year, month.month)
    actual = defaultdict(int)
    unknown = 0
    for row in details["rows"]:
        if row["currency"] != "SEK":
            continue
        if row["event_type"] in EXPENSE_TYPES:
            actual[row["category"] or "Oklassificerat"] -= row["amount_minor"]
        elif row["event_type"] == "unknown":
            unknown += 1
    with database.session() as session:
        applicable = session.execute(select(targets).where(
            targets.c.effective_month <= month).order_by(targets.c.effective_month.desc()))
        limits = {}
        for row in applicable:
            limits.setdefault(row.category, row.amount_minor)
    categories = sorted(actual.keys() | limits.keys(), key=str.casefold)
    return {
        "categories": sorted(set(details["categories"]) | set(categories), key=str.casefold),
        "unknown_count": unknown,
        "rows": [{"category": category, "target_minor": limits.get(category),
                  "actual_minor": actual[category],
                  "remaining_minor": limits[category] - actual[category] if category in limits else None}
                 for category in categories],
    }
