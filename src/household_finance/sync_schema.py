"""Narrow extension observation input, never a financial import or bank session."""

from __future__ import annotations

from datetime import date, datetime
import json
import re
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    AfterValidator, BaseModel, ConfigDict, Field, StrictBool, StrictInt,
    StringConstraints, ValidationError, field_validator, model_validator,
)

from .import_schema import ImportError, _check_json_strings, _unique_object, canonical_json


MAX_SYNC_BYTES = 256 * 1024
MAX_SYNC_ROWS = 200

UPCOMING_SCOPE = "seb_upcoming_domestic"
UPCOMING_PROVENANCE = (
    "Status evidence: SEB Kommande transaktioner / Inrikes showed a pending outgoing account transaction."
)
UPCOMING_REASON = (
    "SEB Kommande transaktioner / Inrikes: visible pending outgoing rows only; "
    "other rows may be missing and absence never proves settlement."
)
UPCOMING_EVIDENCE = {
    UPCOMING_SCOPE: (UPCOMING_REASON, UPCOMING_PROVENANCE),
    "seb_account_upcoming": (
        "SEB account: visible debits in the upcoming group only; absence never proves settlement.",
        "Status evidence: SEB account transactions showed a dated withdrawal in the upcoming group.",
    ),
}
PROVIDER_SCHEMA = "sundby-provider-read-v1"
PROVIDER_PARSER = "provider-dom-probe-v1"
PROVIDER_SCOPES = {
    "nordea_invoices": ("nordea", "invoices"),
    "nordea_payments": ("nordea", "payments"),
    "kivra_invoices": ("kivra", "invoices"),
}

STATUS_LABELS = {
    "not_scheduled": {"ej inlagd för betalning"},
    "draft": {"ej signerad", "osignerad", "väntar på signering", "att signera"},
    "scheduled": {"signerad", "signerad – väntar", "signerad - väntar", "godkänd för betalning"},
    "booked": {"bokförd", "betald", "genomförd", "utförd"},
    "failed": {"misslyckad", "avvisad", "kunde inte genomföras"},
    "cancelled": {"avbruten", "makulerad", "annullerad"},
}


def status_from_label(value):
    normal = " ".join((value or "").split()).lower()
    return next((state for state, labels in STATUS_LABELS.items() if normal in labels), "unknown")


def provider_status_from_label(value):
    normal = " ".join((value or "").split()).lower()
    return {
        "schemalagd": "scheduled", "kommande": "scheduled", "inlagd för betalning": "scheduled",
        "osignerade": "draft", "förberedd – ej signerad": "draft", "förberedd - ej signerad": "draft",
        "avvisade": "failed",
    }.get(normal, status_from_label(value))


class SyncError(ValueError):
    """Public errors contain a fixed code and status, never rejected values."""

    def __init__(self, code: str, status: int = 400):
        self.code, self.status = code, status
        super().__init__(code)


def _clean_text(value):
    if not value.strip() or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", value):
        raise ValueError("INVALID_TEXT")
    return value


def _uuid(value):
    if not isinstance(value, str) or str(UUID(value)) != value:
        raise ValueError("INVALID_IDENTIFIER")
    return value


UUIDText = Annotated[str, StringConstraints(min_length=36, max_length=36), AfterValidator(_uuid)]
Alias = Annotated[str, StringConstraints(min_length=1, max_length=160), AfterValidator(_clean_text)]
CapabilityName = Annotated[str, StringConstraints(min_length=1, max_length=80), AfterValidator(_clean_text)]
Payee = Annotated[str, StringConstraints(min_length=1, max_length=200), AfterValidator(_clean_text)]
OriginalStatus = Annotated[str, StringConstraints(min_length=1, max_length=300), AfterValidator(_clean_text)]
WarningCode = Annotated[str, StringConstraints(pattern=r"^[A-Z][A-Z0-9_]{0,79}$")]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class CapabilityInput(_Strict):
    account_id: UUIDText
    source: Literal["seb", "nordea", "kivra"]
    source_user_alias: Alias
    source_account_alias: Alias | None = None
    invoice_source_account_alias: Alias | None = None
    view_type: Literal["invoices", "payments", "both"]
    name: CapabilityName | None = None

    @model_validator(mode="after")
    def require_source_account(self):
        if self.source == "kivra" and self.view_type != "invoices":
            raise ValueError("SOURCE_VIEW_UNSUPPORTED")
        if self.view_type in {"payments", "both"} and self.source_account_alias is None:
            raise ValueError("SOURCE_ACCOUNT_REQUIRED")
        if self.view_type != "both" and self.invoice_source_account_alias is not None:
            raise ValueError("INVOICE_SCOPE_UNEXPECTED")
        if self.view_type == "both" and self.invoice_source_account_alias not in {None, self.source_account_alias}:
            raise ValueError("SOURCE_ACCOUNT_SCOPE_CONFLICT")
        return self


class CapabilityReplacement(_Strict):
    name: CapabilityName | None = None
    source_account_alias: Alias | None = None


class RevealInput(_Strict):
    pass


class ObservationRow(_Strict):
    row_index: Annotated[StrictInt, Field(ge=1, le=MAX_SYNC_ROWS)]
    counterparty: Payee | None
    amount_minor: str | None
    currency: Literal["SEK", "EUR", "USD", "GBP", "NOK", "DKK"] | None
    displayed_date: str | None
    date_kind: Literal["invoice_due_date", "bank_payment_date", "unknown"]
    status_original: OriginalStatus | None
    payment_state: Literal["not_scheduled", "draft", "scheduled", "booked", "failed", "cancelled", "unknown"]
    source_record_id: None
    reference: Alias | None = None

    @field_validator("amount_minor")
    @classmethod
    def exact_amount(cls, value):
        if value is not None and (
            not re.fullmatch(r"(?:0|[1-9][0-9]{0,18})", value)
            or int(value) > 2**63 - 1
        ):
            raise ValueError("INVALID_AMOUNT")
        return value

    @field_validator("displayed_date")
    @classmethod
    def exact_date(cls, value):
        if value is not None:
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
                raise ValueError("INVALID_DATE")
            date.fromisoformat(value)
        return value

    @model_validator(mode="after")
    def no_missing_date_kind(self):
        if self.displayed_date is None and self.date_kind != "unknown":
            raise ValueError("INVALID_DATE_KIND")
        return self


class ObservationCoverage(_Strict):
    state: Literal["partial"]
    rows_observed: Annotated[StrictInt, Field(ge=1, le=MAX_SYNC_ROWS)]
    displayed_total: None
    pagination_state: Literal["unknown"]


class ObservationDiagnostics(_Strict):
    layout: Literal["table", "roles", "action_rows", "mixed", "details"]
    recognized_rows: Annotated[StrictInt, Field(ge=1, le=MAX_SYNC_ROWS)]
    rejected_rows: Annotated[StrictInt, Field(ge=0, le=100000)]
    has_iframes: StrictBool
    truncated: StrictBool


class Observation(_Strict):
    schema_version: Literal["sundby-seb-read-v1", "sundby-seb-read-v2", "sundby-seb-read-v3", "sundby-provider-read-v1"]
    source: Literal["seb", "nordea", "kivra"]
    parser_version: Literal["seb-dom-probe-v1", "seb-dom-probe-v2", "seb-dom-probe-v3", "provider-dom-probe-v1"]
    observed_at: str
    view_type: Literal["unclassified", "invoices", "payments"]
    evidence_scope: Literal["seb_upcoming_domestic", "seb_account_upcoming", "nordea_invoices", "nordea_payments", "kivra_invoices"] | None = None
    coverage: ObservationCoverage
    records: list[ObservationRow] = Field(min_length=1, max_length=MAX_SYNC_ROWS)
    warnings: list[WarningCode] = Field(max_length=30)
    diagnostics: ObservationDiagnostics

    @field_validator("observed_at")
    @classmethod
    def capture_timestamp(cls, value):
        # This is the exact Date.toISOString() representation emitted by Edge.
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z", value):
            raise ValueError("INVALID_TIMESTAMP")
        datetime.fromisoformat(value.replace("Z", "+00:00"))
        return value

    @model_validator(mode="after")
    def consistent_rows(self):
        count = len(self.records)
        if (
            self.coverage.rows_observed != count
            or self.diagnostics.recognized_rows != count
            or any(row.row_index != index for index, row in enumerate(self.records, 1))
        ):
            raise ValueError("INVALID_ROW_COUNTS")
        if self.schema_version == PROVIDER_SCHEMA:
            if (self.parser_version != PROVIDER_PARSER
                    or PROVIDER_SCOPES.get(self.evidence_scope) != (self.source, self.view_type)
                    or self.diagnostics.layout == "details" and self.source != "kivra"):
                raise ValueError("INVALID_VIEW_EVIDENCE")
            for row in self.records:
                if ("reference" not in row.model_fields_set or row.counterparty is None
                        or row.amount_minor is None or int(row.amount_minor) <= 0
                        or row.displayed_date is None or row.date_kind == "unknown"):
                    raise ValueError("INVALID_PROVIDER_ROW")
                if self.view_type == "invoices":
                    # A mailbox or invoice flag is not bank settlement evidence.
                    if row.payment_state != "unknown":
                        raise ValueError("INVALID_STATUS_EVIDENCE")
                elif (row.counterparty is None or row.amount_minor is None
                        or int(row.amount_minor) <= 0 or row.displayed_date is None
                        or row.date_kind != "bank_payment_date" or row.status_original is None
                        or row.payment_state == "unknown"
                        or row.payment_state != provider_status_from_label(row.status_original)):
                    raise ValueError("INVALID_STATUS_EVIDENCE")
            return self
        if self.source != "seb" or self.diagnostics.layout == "details":
            raise ValueError("INVALID_LEGACY_SOURCE")
        version = self.schema_version[-2:]
        if self.parser_version != "seb-dom-probe-" + version:
            raise ValueError("INVALID_PARSER_VERSION")
        if version == "v3":
            if self.view_type != "payments" or self.evidence_scope not in UPCOMING_EVIDENCE:
                raise ValueError("INVALID_VIEW_EVIDENCE")
        elif self.view_type != "unclassified" or "evidence_scope" in self.model_fields_set:
            raise ValueError("INVALID_LEGACY_VIEW")
        for row in self.records:
            if version == "v3":
                if ("reference" not in row.model_fields_set or row.counterparty is None
                        or row.amount_minor is None or int(row.amount_minor) <= 0
                        or row.displayed_date is None or row.date_kind != "bank_payment_date"
                        or row.payment_state != "scheduled" or row.status_original is not None):
                    raise ValueError("INVALID_UPCOMING_ROW")
            elif version == "v2":
                if "reference" not in row.model_fields_set or row.payment_state != status_from_label(row.status_original):
                    raise ValueError("INVALID_STATUS_EVIDENCE")
            elif "reference" in row.model_fields_set or row.payment_state != "unknown":
                raise ValueError("INVALID_LEGACY_ROW")
        return self


class UploadInput(_Strict):
    upload_id: UUIDText
    observation: Observation


def parse_input(payload, model, *, maximum=MAX_SYNC_BYTES):
    """Validate before storage; suppress input-bearing parser diagnostics."""
    try:
        if isinstance(payload, bytes):
            if len(payload) > maximum:
                raise SyncError("SYNC_TOO_LARGE", 413)
            payload = payload.decode("utf-8")
        if isinstance(payload, str):
            if len(payload.encode("utf-8")) > maximum:
                raise SyncError("SYNC_TOO_LARGE", 413)
            payload = json.loads(
                payload, object_pairs_hook=_unique_object,
                parse_constant=lambda _: (_ for _ in ()).throw(ValueError()),
            )
        if not isinstance(payload, dict):
            raise SyncError("SYNC_INVALID_INPUT")
        _check_json_strings(payload)
        if len(canonical_json(payload).encode("utf-8")) > maximum:
            raise SyncError("SYNC_TOO_LARGE", 413)
        return model.model_validate(payload)
    except SyncError:
        raise
    except (ImportError, ValidationError, ValueError, TypeError, UnicodeError, RecursionError, OverflowError):
        raise SyncError("SYNC_INVALID_INPUT") from None
