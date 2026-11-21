"""Allowlisted, versioned JSON input. No bank sessions or arbitrary fields."""

from __future__ import annotations

import json
import re
from datetime import UTC, date, datetime
from typing import Annotated, Literal, Union

from pydantic import (
    AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field, StrictBool, StrictInt,
    StringConstraints, ValidationError, model_validator,
)


MAX_IMPORT_BYTES = 2 * 1024 * 1024
MAX_RECORDS = 2000
MAX_COLLECTIONS = 64


class ImportError(ValueError):
    """Public errors contain only a stable code, never rejected input."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def _timestamp(value):
    if not isinstance(value, str) or "T" not in value:
        raise ValueError("AMBIGUOUS_DATE")
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None or result.utcoffset() is None:
        raise ValueError("AMBIGUOUS_DATE")
    return result.astimezone(UTC)


def _date(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError("AMBIGUOUS_DATE")
    return date.fromisoformat(value)


def _deadline(value):
    return _timestamp(value) if isinstance(value, str) and "T" in value else _date(value)


Timestamp = Annotated[datetime, BeforeValidator(_timestamp)]
BankDate = Annotated[date, BeforeValidator(_date)]
Deadline = Annotated[datetime | date, BeforeValidator(_deadline)]
def _nonblank(value: str) -> str:
    if not value.strip():
        raise ValueError("EMPTY_IDENTIFIER")
    return value


Identifier = Annotated[str, StringConstraints(strict=True, min_length=1, max_length=160), AfterValidator(_nonblank)]
Label = Annotated[str, StringConstraints(strict=True, min_length=1, max_length=200)]
OptionalText = Annotated[str, StringConstraints(strict=True, max_length=300)]
Currency = Annotated[str, StringConstraints(strict=True, pattern=r"^[A-Z]{3}$")]
Amount = Annotated[StrictInt, Field(ge=0, le=2**63 - 1)]
SignedAmount = Annotated[StrictInt, Field(ge=-(2**63), le=2**63 - 1)]
Evidence = Literal["bank_ui", "statement_import", "issuer_document", "manual", "estimate"]
PaymentState = Literal[
    "not_scheduled", "draft", "scheduled", "booked", "failed", "cancelled", "unknown"
]
MatchState = Literal["linked", "unmatched", "needs_review"]
LinkName = Literal["linked_invoice", "linked_payment", "recurring_rule", "linked_mandate"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class Link(StrictModel):
    source_record_id: Identifier
    source_user_alias: Identifier | None = None
    source: Identifier | None = None


class RecordBase(StrictModel):
    source_record_id: Identifier | None = None
    observed_at: Timestamp
    evidence_kind: Evidence
    status_original: OptionalText | None = None
    counterparty: Label | None = None
    reference: Identifier | None = None
    currency: Currency = "SEK"
    invoice_due_date: BankDate | None = None
    bank_payment_date: BankDate | None = None
    expected_debit_date: BankDate | None = None
    bank_debit_at: Timestamp | None = None
    funds_required_by: Deadline | None = None
    derived_rule: OptionalText | None = None
    derived_from: list[Identifier] = Field(default_factory=list, max_length=10)
    assumptions: list[OptionalText] = Field(default_factory=list, max_length=10)
    match_state: MatchState = "unmatched"
    clear_links: list[LinkName] = Field(default_factory=list, max_length=4)

    @model_validator(mode="after")
    def check_link_clearing(self):
        if self.clear_links and (
            self.match_state != "unmatched"
            or "match_state" not in self.model_fields_set
            or len(self.clear_links) != len(set(self.clear_links))
            or any(
                name not in type(self).model_fields or getattr(self, name) is not None
                for name in self.clear_links
            )
        ):
            raise ValueError("INVALID_LINK_CLEAR")
        return self


class BalanceRecord(RecordBase):
    record_type: Literal["balance"]
    balance_type: Literal["booked", "available", "unknown"]
    amount_minor: SignedAmount | None
    effective_at: Timestamp | None = None
    reservations_included: StrictBool | None = None


class InvoiceRecord(RecordBase):
    record_type: Literal["invoice"]
    amount_minor: Amount | None
    invoice_state: Literal["open", "handled", "cancelled", "unknown"]
    payment_state: PaymentState = "not_scheduled"


class PaymentRecord(RecordBase):
    record_type: Literal["payment"]
    amount_minor: Amount | None
    direction: Literal["in", "out"] = "out"
    payment_state: PaymentState
    linked_invoice: Link | None = None


class BookedTransactionRecord(RecordBase):
    record_type: Literal["booked_transaction"]
    amount_minor: Amount | None
    direction: Literal["in", "out"]
    payment_state: Literal["booked"] = "booked"
    booked_date: BankDate | None = None
    effective_at: Timestamp | None = None
    linked_invoice: Link | None = None
    linked_payment: Link | None = None


class MandateRecord(RecordBase):
    record_type: Literal["direct_debit_mandate"]
    mandate_state: Literal["active", "cancelled", "unknown"]


class DirectDebitRecord(RecordBase):
    record_type: Literal["direct_debit"]
    amount_minor: Amount | None
    direction: Literal["in", "out"] = "out"
    payment_state: PaymentState = "scheduled"
    period: Annotated[str, StringConstraints(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")] | None = None
    recurring_rule: Link | None = None
    linked_mandate: Link | None = None
    linked_payment: Link | None = None


class RecurringRuleRecord(RecordBase):
    record_type: Literal["recurring_rule"]
    amount_minor: Amount | None
    amount_upper_minor: Amount | None = None
    direction: Literal["in", "out"]
    frequency: Literal["monthly"]
    day_of_month: Annotated[StrictInt, Field(ge=1, le=31)]
    start_date: BankDate
    end_date: BankDate | None = None
    linked_mandate: Link | None = None

    @model_validator(mode="after")
    def check_interval(self):
        if self.end_date is not None and self.end_date < self.start_date:
            raise ValueError("INVALID_INTERVAL")
        if (
            self.amount_minor is not None and self.amount_upper_minor is not None
            and self.amount_upper_minor < self.amount_minor
        ):
            raise ValueError("INVALID_AMOUNT")
        return self


class ReservationRecord(RecordBase):
    record_type: Literal["reservation"]
    amount_minor: Amount | None
    direction: Literal["in", "out"] = "out"
    reservation_state: Literal["active", "released", "booked"]
    linked_payment: Link | None = None
    linked_invoice: Link | None = None


Record = Annotated[
    Union[
        BalanceRecord, InvoiceRecord, PaymentRecord, BookedTransactionRecord,
        MandateRecord, DirectDebitRecord, RecurringRuleRecord, ReservationRecord,
    ],
    Field(discriminator="record_type"),
]

VIEW_RECORD_TYPES = {
    "balances": "balance", "invoices": "invoice", "payments": "payment",
    "booked_transactions": "booked_transaction",
    "direct_debit_mandates": "direct_debit_mandate", "direct_debits": "direct_debit",
    "recurring_rules": "recurring_rule", "reservations": "reservation",
}


class Scope(StrictModel):
    source_account_alias: Identifier | None = None
    status_filter: OptionalText | None = None
    date_from: BankDate | None = None
    date_to: BankDate | None = None

    @model_validator(mode="after")
    def check_interval(self):
        if self.date_from and self.date_to and self.date_to < self.date_from:
            raise ValueError("INVALID_INTERVAL")
        return self


class Coverage(StrictModel):
    state: Literal["complete", "partial", "unknown", "failed"]
    rows_observed: Annotated[StrictInt, Field(ge=0, le=MAX_RECORDS)]
    displayed_total: Annotated[StrictInt, Field(ge=0)] | None = None
    pagination_state: Literal["complete", "partial", "unknown"]
    reason: OptionalText | None = None


class Collection(StrictModel):
    view_type: Literal[
        "balances", "invoices", "payments", "booked_transactions",
        "direct_debit_mandates", "direct_debits", "recurring_rules", "reservations",
    ]
    observed_at: Timestamp
    scope: Scope
    coverage: Coverage
    records: list[Record] = Field(max_length=MAX_RECORDS)
    warnings: list[Annotated[str, StringConstraints(pattern=r"^[A-Z][A-Z0-9_]{0,79}$")]] = Field(
        default_factory=list, max_length=30
    )

    @model_validator(mode="after")
    def check_coverage(self):
        if len(self.records) != self.coverage.rows_observed:
            raise ValueError("INVALID_COVERAGE")
        if self.coverage.state == "complete" and (
            self.coverage.displayed_total != len(self.records)
            or self.coverage.pagination_state != "complete"
        ):
            raise ValueError("INVALID_COVERAGE")
        if self.coverage.displayed_total is not None and self.coverage.displayed_total < len(self.records):
            raise ValueError("INVALID_COVERAGE")
        if self.coverage.state == "failed" and self.records:
            raise ValueError("INVALID_COVERAGE")
        if any(record.record_type != VIEW_RECORD_TYPES[self.view_type] for record in self.records):
            raise ValueError("RECORD_VIEW_MISMATCH")
        return self


class ImportBatch(StrictModel):
    schema_version: Literal["1"]
    batch_id: Annotated[str, StringConstraints(min_length=1, max_length=128)]
    source: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    source_user_alias: Identifier
    captured_at: Timestamp
    parser_version: Identifier
    data_classification: Literal["synthetic", "private"]
    collections: list[Collection] = Field(min_length=1, max_length=MAX_COLLECTIONS)

    @model_validator(mode="after")
    def check_size_and_time(self):
        if sum(len(collection.records) for collection in self.collections) > MAX_RECORDS:
            raise ValueError("TOO_MANY_RECORDS")
        if any(
            collection.observed_at > self.captured_at
            or any(record.observed_at > self.captured_at for record in collection.records)
            for collection in self.collections
        ):
            raise ValueError("OBSERVED_AFTER_CAPTURE")
        return self


def canonical_json(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ImportError("DUPLICATE_JSON_KEY")
        result[key] = value
    return result


def _check_json_strings(value):
    # PostgreSQL JSON cannot contain NUL; reject it before storing previews so
    # the same file is accepted or rejected on both supported engines.
    if isinstance(value, str) and "\x00" in value:
        raise ImportError("INVALID_IMPORT_SCHEMA")
    if isinstance(value, dict):
        for key, child in value.items():
            if not isinstance(key, str):
                raise ImportError("INVALID_IMPORT_SCHEMA")
            _check_json_strings(key)
            _check_json_strings(child)
    elif isinstance(value, list):
        for child in value:
            _check_json_strings(child)


def parse_import(payload: dict | bytes | str) -> ImportBatch:
    """Parse the same strict contract for CLI and HTTP without leaking errors."""
    try:
        if isinstance(payload, bytes):
            if len(payload) > MAX_IMPORT_BYTES:
                raise ImportError("IMPORT_TOO_LARGE")
            payload = payload.decode("utf-8")
        if isinstance(payload, str):
            if len(payload.encode("utf-8")) > MAX_IMPORT_BYTES:
                raise ImportError("IMPORT_TOO_LARGE")
            payload = json.loads(
                payload, object_pairs_hook=_unique_object,
                parse_constant=lambda _: (_ for _ in ()).throw(ImportError("INVALID_JSON")),
            )
        if not isinstance(payload, dict):
            raise ImportError("INVALID_IMPORT_SCHEMA")
        _check_json_strings(payload)
        if payload.get("schema_version") != "1":
            raise ImportError("UNSUPPORTED_SCHEMA")
        if len(canonical_json(payload).encode("utf-8")) > MAX_IMPORT_BYTES:
            raise ImportError("IMPORT_TOO_LARGE")
        return ImportBatch.model_validate(payload)
    except ImportError:
        raise
    except ValidationError as error:
        fields = {
            part for detail in error.errors(include_input=False, include_context=False, include_url=False)
            for part in detail["loc"] if isinstance(part, str)
        }
        if fields & {"amount_minor", "amount_upper_minor"}:
            code = "INVALID_AMOUNT"
        elif fields & {
            "observed_at", "captured_at", "invoice_due_date", "bank_payment_date",
            "expected_debit_date", "bank_debit_at", "funds_required_by", "booked_date",
            "effective_at", "start_date", "end_date", "date_from", "date_to",
        }:
            code = "AMBIGUOUS_DATE"
        else:
            code = "INVALID_IMPORT_SCHEMA"
        raise ImportError(code) from None
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise ImportError("INVALID_JSON") from None
