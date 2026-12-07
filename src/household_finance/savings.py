"""Reviewed household quotes. Estimates are never posted to budget or spending."""
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import BigInteger, Column, Integer, String, Table, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from .models import Base

Amount = Annotated[int, Field(ge=0, le=9_000_000_000_000_000)]
Status = Literal["new", "review", "planned", "implemented", "rejected", "paused"]


class Quote(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=120)
    source: str = Field(min_length=1, max_length=200)
    current_minor: Amount
    offered_minor: Amount
    fee_minor: Amount = 0
    delay_months: int = Field(ge=0, le=120)


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    revision: int = Field(ge=1)
    status: Status
    reason: str = Field(default="", max_length=300)

    @model_validator(mode="after")
    def rejection_reason(self):
        if self.status == "rejected" and not self.reason:
            raise ValueError("REASON_REQUIRED")
        return self


proposals = Table(
    "savings_proposals", Base.metadata,
    Column("id", String(36), primary_key=True),
    Column("title", String(120), nullable=False), Column("source", String(200), nullable=False),
    Column("current_minor", BigInteger, nullable=False), Column("offered_minor", BigInteger, nullable=False),
    Column("fee_minor", BigInteger, nullable=False), Column("delay_months", Integer, nullable=False),
    Column("status", String(12), nullable=False), Column("reason", String(300), nullable=False),
    Column("revision", Integer, nullable=False),
)


def estimate(quote):
    delta = quote["current_minor"] - quote["offered_minor"]
    active = max(0, 12 - quote["delay_months"])
    return {"monthly_minor": delta, "annual_run_rate_minor": 12 * delta,
            "first_year_minor": active * delta - (quote["fee_minor"] if active else 0)}


def list_proposals(database):
    with database.session() as db:
        return [{**row, **estimate(row)} for row in db.execute(
            select(proposals).order_by(proposals.c.title, proposals.c.id)).mappings()]


def register(database, key: UUID, quote: Quote):
    fields = quote.model_dump()
    with database.session() as db:
        insert = sqlite_insert if db.bind.dialect.name == "sqlite" else pg_insert
        db.execute(insert(proposals).values(id=str(key), **fields, status="new", revision=1,
                                            reason="").on_conflict_do_nothing(index_elements=["id"]))
        row = db.execute(select(proposals).where(proposals.c.id == str(key))).mappings().one()
        return all(row[k] == v for k, v in fields.items())


def decide(database, key: UUID, decision: Decision):
    with database.session() as db:
        changed = db.execute(update(proposals).where(proposals.c.id == str(key),
            proposals.c.revision == decision.revision).values(status=decision.status,
            reason=decision.reason, revision=decision.revision + 1))
        return changed.rowcount == 1
