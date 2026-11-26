"""Synthetic financial outcomes, independent of either SQL backend."""

from copy import deepcopy
from datetime import date

import pytest

from household_finance.forecast import ForecastError, build_overview


DAY = date(2030, 11, 21)
OBSERVED = "2030-11-21T12:00:00+01:00"


def record(kind, key, **values):
    return {
        "record_type": kind, "record_id": key, "source_record_id": key,
        "source": "synthetic", "source_user_alias": "demo-member",
        "observed_at": OBSERVED, "evidence_kind": "bank_ui", "currency": "SEK",
        **values,
    }


def balance(amount=1_000_000, **values):
    return record("balance", "balance-1", balance_type="booked", amount_minor=amount, **values)


def invoice(key="invoice-1", amount=300_000, **values):
    return record(
        "invoice", key, counterparty="Syntetiska bolaget", amount_minor=amount,
        reference="00012345", invoice_state="open", payment_state="not_scheduled",
        invoice_due_date="2030-11-25", funds_required_by="2030-11-24", **values,
    )


def payment(key="payment-1", amount=300_000, **values):
    defaults = {
        "amount_minor": amount, "counterparty": "Syntetiska bolaget",
        "direction": "out", "payment_state": "scheduled",
        "funds_required_by": "2030-11-24", "linked_invoice_id": "invoice-1",
    }
    defaults.update(values)
    return record("payment", key, **defaults)


def transaction(amount=300_000, **values):
    defaults = {
        "amount_minor": amount, "counterparty": "Syntetiska bolaget",
        "direction": "out", "payment_state": "booked",
        "booked_date": "2030-11-20", "effective_at": "2030-11-20T10:00:00+01:00",
        "linked_invoice_id": "invoice-1", "linked_payment_id": "payment-1",
    }
    defaults.update(values)
    return record("booked_transaction", "transaction-1", **defaults)


def collections():
    return [
        {"view_type": view, "observed_at": OBSERVED, "source": "synthetic",
         "source_user_alias": "demo-member", "scope": {}, "coverage": {"state": "complete"}}
        for view in (
            "balances", "invoices", "payments", "booked_transactions",
            "direct_debits", "direct_debit_mandates", "reservations", "recurring_rules",
        )
    ]


def overview(rows, **values):
    return build_overview(rows, collections(), as_of=DAY, **values)


def codes(result):
    return {w["code"] for w in result["warnings"]}


def test_unapproved_invoice_is_a_real_planning_need():
    result = overview([balance(), invoice()])
    assert result["invoices"][0]["status"] == "action_required"
    assert result["invoices"][0]["reference"] == "00012345"
    assert result["end_balance_minor"] == 700_000
    assert result["scenarios"]["registered"]["end_balance_minor"] == 1_000_000


def test_new_invoices_without_status_have_one_truthful_warning_each_and_keep_their_costs():
    bills = []
    for index, amount in enumerate((10101, 20202, 30303), 1):
        bill = invoice(f"invented-unconfirmed-{index}", amount)
        bill.update(invoice_state="unknown", payment_state="unknown", needs_review=True,
                    warnings=["UNKNOWN_STATUS"], counterparty=f"Fiktiv Statusrad {index}")
        bills.append(bill)
    result = overview([balance(), *bills])
    assert result["end_balance_minor"] == 1_000_000 - 60606
    assert result["provisional"] is True
    assert all(row["status"] == "status_unknown" and row["label"] == "Betalningsstatus saknas"
               and row["action_required"] is True for row in result["invoices"])
    assert all(row["warnings"] == ["PAYMENT_STATUS_UNCONFIRMED"] for row in result["invoices"])
    assert len(result["warnings"]) == 3
    assert not ({"UNKNOWN_STATUS", "MATCH_REVIEW_REQUIRED", "INVOICE_NOT_PROVEN_PAID"} & codes(result))


@pytest.mark.parametrize("extra", [
    {"warnings": ["UNKNOWN_STATUS", "OBSERVATION_CONFLICT"]},
    {"match_state": "needs_review"},
    {"source_record_id": None, "warnings": ["UNKNOWN_STATUS", "MISSING_STABLE_ID"]},
])
def test_real_identity_or_observation_problems_are_not_softened_to_missing_status(extra):
    bill = invoice()
    bill.update(invoice_state="unknown", payment_state="unknown", needs_review=True,
                warnings=["UNKNOWN_STATUS"])
    bill.update(extra)
    result = overview([balance(), bill])
    assert result["invoices"][0]["status"] == "needs_review"
    assert result["invoices"][0]["action_required"] is True
    assert "MATCH_REVIEW_REQUIRED" in codes(result)
    assert result["end_balance_minor"] == 700_000


@pytest.mark.parametrize("payment_evidence", [None, "scheduled", "booked"])
def test_broken_link_is_not_softened_by_unknown_status_or_a_different_payment(payment_evidence):
    bill = invoice()
    bill.update(invoice_state="unknown", payment_state="unknown", needs_review=True,
                warnings=["UNKNOWN_STATUS"], linked_payment_id="invented-missing-payment")
    rows = [balance(), bill]
    if payment_evidence == "scheduled":
        rows.append(payment())
    elif payment_evidence == "booked":
        rows.append(transaction(linked_payment_id=None))
    result = overview(rows)
    shown = result["invoices"][0]
    assert shown["status"] == "needs_review"
    assert shown["action_required"] is True
    assert "LINK_TARGET_MISSING" in shown["warnings"]
    assert bill["linked_payment_id"] == "invented-missing-payment"
    # Known payments still determine cash needs; only the misleading badge
    # and resolution of this separate relationship conflict are prevented.
    assert result["end_balance_minor"] == (1_000_000 if payment_evidence == "booked" else 700_000)


@pytest.mark.parametrize("target_values", [{"currency": "EUR"}, {"direction": "in"}])
def test_invalid_link_currency_or_direction_is_not_just_missing_payment_status(target_values):
    bill = invoice()
    bill.update(invoice_state="unknown", payment_state="unknown", needs_review=True,
                warnings=["UNKNOWN_STATUS"], linked_payment_id="invented-wrong-target")
    target = payment("invented-wrong-target", linked_invoice_id=None, **target_values)
    result = overview([balance(), bill, target])
    shown = result["invoices"][0]
    assert shown["status"] == "needs_review"
    assert shown["action_required"] is True
    assert "LINK_CURRENCY_OR_DIRECTION_MISMATCH" in shown["warnings"]
    assert shown["remaining_minor"] == 300_000


@pytest.mark.parametrize("state,warning,status", [
    ("unknown", "PAYMENT_STATUS_UNCONFIRMED", "status_unknown"),
    ("handled", "INVOICE_NOT_PROVEN_PAID", "needs_review"),
])
def test_missing_invoice_status_is_not_described_as_an_observed_handled_invoice(state, warning, status):
    bill = invoice()
    bill.update(invoice_state=state, payment_state="unknown", needs_review=True, warnings=["UNKNOWN_STATUS"])
    result = overview([balance(), bill])
    shown = result["invoices"][0]
    assert shown["status"] == status
    assert shown["warnings"] == [warning]
    assert shown["action_required"] is True
    assert result["end_balance_minor"] == 700_000


def test_missing_amount_or_date_still_requires_review_beyond_the_status_label():
    amount = invoice("invented-missing-amount", None)
    amount.update(invoice_state="unknown", payment_state="unknown", needs_review=True,
                  warnings=["UNKNOWN_STATUS", "UNKNOWN_AMOUNT"])
    day = invoice("invented-missing-date")
    day.update(invoice_state="unknown", payment_state="unknown", needs_review=True,
               warnings=["UNKNOWN_STATUS"], invoice_due_date=None, funds_required_by=None)
    result = overview([balance(), amount, day])
    assert all(row["status"] == "needs_review" and row["action_required"] for row in result["invoices"])
    assert {"AMOUNT_UNKNOWN", "DATE_UNKNOWN", "PAYMENT_STATUS_UNCONFIRMED"} <= codes(result)
    assert result["provisional"] is True


@pytest.mark.parametrize("state,label", [("scheduled", "Signerad"), ("booked", "Betald")])
def test_invoice_status_label_is_visible_without_inventing_a_payment(state, label):
    bill = invoice()
    bill.update(payment_state=state, status_original=label)
    result = overview([balance(), bill])
    shown = result["invoices"][0]
    assert shown["status_original"] == label
    assert shown["payment_state_observed"] == state
    assert shown["evidence_kind"] == "bank_ui"
    assert shown["status"] == "needs_review"
    assert shown["remaining_minor"] == 300_000
    assert result["end_balance_minor"] == 700_000
    assert "PAYMENT_EVIDENCE_MISSING" in shown["warnings"]
    # The automatic import also records its unknown invoice lifecycle. That
    # must not add generic unknown/matching warnings on top of this precise one.
    bill.update(invoice_state="unknown", needs_review=True, warnings=["UNKNOWN_STATUS"])
    imported = overview([balance(), bill])["invoices"][0]
    assert imported["status"] == "needs_review"
    assert imported["warnings"] == ["PAYMENT_EVIDENCE_MISSING"]


@pytest.mark.parametrize("invoice_state", ["unknown", "handled"])
def test_actual_signed_order_covers_invoice_even_when_invoice_label_is_unknown(invoice_state):
    bill = invoice()
    bill["invoice_state"] = invoice_state
    bill.update(payment_state="unknown", needs_review=True, warnings=["UNKNOWN_STATUS"])
    result = overview([balance(), bill, payment()])
    shown = result["invoices"][0]
    assert shown["status"] == "scheduled"
    assert shown["action_required"] is False
    assert shown["remaining_minor"] == 300_000
    assert shown["unscheduled_minor"] == 0
    assert result["end_balance_minor"] == 700_000
    assert not ({"UNKNOWN_STATUS", "PAYMENT_STATUS_UNCONFIRMED", "MATCH_REVIEW_REQUIRED"} & codes(result))
    partial = overview([balance(), bill, payment(amount=250_000)])
    assert partial["invoices"][0]["status"] == "needs_review"
    assert partial["invoices"][0]["unscheduled_minor"] == 50_000
    # Uncertainty about identity or a conflicting observation is different
    # from the invoice simply omitting its own payment-status label.
    disputed = deepcopy(bill)
    disputed["warnings"].append("OBSERVATION_CONFLICT")
    assert overview([balance(), disputed, payment()])["invoices"][0]["status"] == "needs_review"
    for explicit_state in ("failed", "cancelled", "draft"):
        contradicted = deepcopy(bill)
        contradicted["payment_state"] = explicit_state
        result = overview([balance(), contradicted, payment()])
        assert result["invoices"][0]["status"] == "needs_review"
        assert result["invoices"][0]["action_required"] is True


@pytest.mark.parametrize("state,status", [("draft", "draft"), ("scheduled", "scheduled")])
def test_invoice_and_linked_order_are_never_counted_twice(state, status):
    result = overview([balance(), invoice(), payment(payment_state=state)])
    assert result["invoices"][0]["status"] == status
    assert result["end_balance_minor"] == 700_000


def test_booked_payment_and_new_balance_do_not_deduct_again():
    result = overview([balance(700_000), invoice(), payment(), transaction()])
    assert result["end_balance_minor"] == 700_000
    assert result["invoices"][0]["remaining_minor"] == 0
    assert result["invoices"][0]["status"] == "booked"
    assert "INVOICE_STILL_OPEN" in codes(result)


def test_partial_scheduled_payment_leaves_a_real_residual():
    result = overview([balance(), invoice(), payment(amount=250_000)])
    assert result["end_balance_minor"] == 700_000
    assert result["invoices"][0]["remaining_minor"] == 300_000
    assert result["invoices"][0]["unscheduled_minor"] == 50_000
    assert result["invoices"][0]["action_required"]


def test_partial_booked_payment_leaves_a_real_residual():
    result = overview([balance(750_000), invoice(), payment(amount=250_000), transaction(250_000)])
    assert result["end_balance_minor"] == 700_000
    assert result["invoices"][0]["remaining_minor"] == 50_000
    assert result["invoices"][0]["status"] == "action_required"


def test_new_transaction_after_old_balance_is_reconciled_once():
    old = balance()
    old["effective_at"] = "2030-11-19T12:00:00+01:00"
    result = overview([old, invoice(), payment(), transaction()])
    assert result["end_balance_minor"] == 700_000
    assert "BALANCE_RECONCILIATION_REQUIRED" in codes(result)


def test_ambiguous_booking_time_cannot_claim_a_reconciled_balance():
    booked = transaction(booked_date="2030-11-21", effective_at=None)
    booked["observed_at"] = "2030-11-21T13:00:00+01:00"
    result = overview([balance(), invoice(), payment(), booked])
    assert result["provisional"]
    assert "BALANCE_RECONCILIATION_REQUIRED" in codes(result)
    assert result["scenarios"]["cautious"]["end_balance_minor"] == 700_000
    assert result["invoices"][0]["status"] == "needs_review"


@pytest.mark.parametrize("state", ["handled", "unknown"])
def test_archiving_an_invoice_is_not_proof_of_payment(state):
    bill = invoice()
    bill["invoice_state"] = state
    result = overview([balance(), bill])
    assert result["end_balance_minor"] == 700_000
    assert result["invoices"][0]["status"] == "needs_review"


def test_failed_payment_retains_the_invoice_cost():
    result = overview([balance(), invoice(), payment(payment_state="failed")])
    assert result["end_balance_minor"] == 700_000
    assert result["invoices"][0]["status"] == "failed"


def test_passed_invoice_deadline_becomes_an_immediate_need():
    bill = invoice()
    bill["funds_required_by"] = "2030-11-18"
    result = overview([balance(300_000), bill])
    assert result["end_balance_minor"] == 0
    assert result["top_up"] == {"amount_minor": 200_000, "required_by": DAY.isoformat(), "immediate": True}
    assert "OVERDUE_EVENT" in codes(result)


def test_exact_direct_debit_replaces_only_its_explicitly_linked_month():
    rule = record(
        "recurring_rule", "electricity-rule", amount_minor=80_000,
        direction="out", frequency="monthly", day_of_month=24,
        start_date="2030-11-01", end_date="2031-01-31", evidence_kind="estimate",
        linked_mandate_id="electricity-mandate",
    )
    debit = record(
        "direct_debit", "electricity-november", amount_minor=95_000,
        direction="out", payment_state="scheduled", period="2030-11",
        recurring_rule_id="electricity-rule", linked_mandate_id="electricity-mandate",
        funds_required_by="2030-11-24",
    )
    mandate = record("direct_debit_mandate", "electricity-mandate", mandate_state="active")
    for days, expected in [(30, 905_000), (60, 825_000), (90, 745_000)]:
        result = overview([balance(), rule, debit, mandate], days=days)
        assert result["end_balance_minor"] == expected
        assert "DIRECT_DEBIT_AMOUNT_UNKNOWN" not in codes(result)


def test_mandate_without_notice_is_unknown_not_a_zero_cost():
    mandate = record("direct_debit_mandate", "mandate-only", mandate_state="active")
    result = overview([balance(), mandate])
    assert result["end_balance_minor"] == 1_000_000
    assert result["provisional"]
    assert any(item["code"] == "DIRECT_DEBIT_AMOUNT_UNKNOWN" for item in result["unknown_items"])
    assert not result["events"]


def test_payment_and_direct_debit_link_count_the_same_obligation_once():
    debit = record(
        "direct_debit", "electricity-november", amount_minor=95_000,
        direction="out", payment_state="scheduled", period="2030-11",
        linked_payment_id="payment-1", funds_required_by="2030-11-24",
    )
    pay = payment(amount=80_000, linked_invoice_id=None)
    result = overview([balance(), debit, pay])
    assert result["end_balance_minor"] == 905_000


def test_booked_and_available_balances_do_not_double_deduct_reservations():
    available = record(
        "balance", "available-1", balance_type="available", amount_minor=900_000,
        reservations_included=True,
    )
    reservation = record(
        "reservation", "held-1", amount_minor=100_000,
        direction="out", reservation_state="active", funds_required_by="2030-11-22",
    )
    result = overview([balance(), available, reservation, invoice(amount=200_000)])
    assert result["balance"]["available_minor"] == 900_000
    assert result["end_balance_minor"] == 700_000
    assert "BALANCE_DIFFERENCE_UNRECONCILED" not in codes(result)


def test_reservation_linked_to_payment_counts_once_and_keeps_invoice_action():
    reserve = record(
        "reservation", "held-1", amount_minor=100_000,
        reservation_state="active", direction="out", linked_payment_id="payment-1",
        funds_required_by="2030-11-24",
    )
    result = overview([balance(), invoice(), payment(amount=250_000), reserve])
    assert result["end_balance_minor"] == 700_000
    assert result["invoices"][0]["unscheduled_minor"] == 50_000


def test_available_only_explicitly_includes_a_linked_reservation():
    available = record(
        "balance", "available-1", balance_type="available", amount_minor=900_000,
        reservations_included=True,
    )
    reservation = record(
        "reservation", "held-1", amount_minor=100_000, reservation_state="active",
        direction="out", linked_invoice_id="invoice-1", funds_required_by="2030-11-24",
    )
    result = overview([available, reservation, invoice()])
    assert result["end_balance_minor"] == 700_000
    assert "AVAILABLE_BALANCE_ONLY" in codes(result)


def test_unknown_balance_definition_is_not_a_booked_starting_point():
    unknown = balance()
    unknown["balance_type"] = "unknown"
    result = overview([unknown, invoice()])
    assert result["balance"]["amount_minor"] is None
    assert result["top_up"]["amount_minor"] is None
    assert result["daily_forecast"] == []


@pytest.mark.parametrize("days,estimated", [(30, 80_000), (60, 160_000), (90, 240_000)])
def test_payment_schedule_without_balance_keeps_gross_costs_and_estimates(days, estimated):
    rule = record(
        "recurring_rule", "estimated-cost", amount_minor=80_000,
        direction="out", frequency="monthly", day_of_month=24,
        start_date="2030-11-01", end_date="2031-01-31", evidence_kind="estimate",
    )
    income = payment("income", 900_000, linked_invoice_id=None, direction="in")
    result = overview([invoice(), payment(), rule, income], days=days)
    schedule = result["payment_schedule"]
    assert result["view_mode"] == "payments_only"
    assert result["balance"]["amount_minor"] is None
    assert result["lowest_balance_minor"] is result["end_balance_minor"] is None
    assert result["top_up"]["amount_minor"] is None
    assert result["daily_forecast"] == []
    assert all(scenario["top_up"]["amount_minor"] is None for scenario in result["scenarios"].values())
    assert len(schedule["daily"]) == days + 1
    assert schedule["total_outgoing_minor"] == 300_000 + estimated
    assert schedule["estimated_total_minor"] == estimated
    assert schedule["daily"][-1]["cumulative_outgoing_minor"] == 300_000 + estimated
    first_payment_day = next(row for row in schedule["daily"] if row["date"] == "2030-11-24")
    assert first_payment_day["outgoing_minor"] == 380_000
    assert first_payment_day["cumulative_outgoing_minor"] == 380_000
    assert first_payment_day["estimated_minor"] == 80_000
    assert "income" not in first_payment_day["event_ids"]
    assert schedule["provisional"] is True


def test_missing_balance_alone_is_an_intentional_payment_mode():
    views = [view for view in collections() if view["view_type"] != "balances"]
    result = build_overview([invoice()], views, as_of=DAY)
    assert "BOOKED_BALANCE_MISSING" in codes(result)
    assert result["payment_schedule"]["total_outgoing_minor"] == 300_000
    assert result["payment_schedule"]["provisional"] is False
    with_balance = overview([balance(), invoice()])
    assert with_balance["view_mode"] == "balance"
    assert with_balance["payment_schedule"] is None
    assert with_balance["end_balance_minor"] == 700_000


@pytest.mark.parametrize("paid,remaining,status", [
    (300_000, 0, "booked"), (250_000, 50_000, "action_required"),
])
def test_dated_bookings_settle_bills_without_needing_a_balance(paid, remaining, status):
    bill = invoice()
    if not remaining:
        bill["invoice_state"] = "handled"
    result = overview([bill, payment(amount=paid), transaction(paid)])
    assert result["invoices"][0]["status"] == status
    assert result["invoices"][0]["remaining_minor"] == remaining
    assert result["payment_schedule"]["total_outgoing_minor"] == remaining
    assert "BALANCE_RECONCILIATION_REQUIRED" not in codes(result)
    assert all(event["kind"] != "uncertain_booking" for event in result["events"])


def test_undated_or_disputed_booking_still_requires_review_without_balance():
    for booked in (
        transaction(booked_date=None, effective_at=None),
        transaction(needs_review=True),
    ):
        result = overview([invoice(), payment(), booked])
        assert result["invoices"][0]["status"] == "needs_review"
        assert result["payment_schedule"]["provisional"] is True
        assert result["unknown_items"]


def test_payment_schedule_does_not_count_a_linked_reservation_twice():
    reserve = record(
        "reservation", "held-1", amount_minor=100_000,
        reservation_state="active", direction="out", linked_payment_id="payment-1",
        funds_required_by="2030-11-24",
    )
    result = overview([invoice(), payment(amount=250_000), reserve])
    assert result["payment_schedule"]["total_outgoing_minor"] == 300_000
    # An old hold cannot resurrect the part that dated execution evidence paid.
    settled = overview([invoice(), payment(amount=250_000), reserve, transaction(250_000)])
    assert settled["payment_schedule"]["total_outgoing_minor"] == 50_000
    assert "RESERVATION_AMOUNT_MISMATCH" in codes(settled)


def test_payment_schedule_keeps_overdue_and_unknown_costs_visible():
    overdue = invoice("overdue", 100_000)
    overdue["funds_required_by"] = "2030-11-18"
    unknown_amount = invoice("unknown-amount", None)
    unknown_date = invoice("unknown-date", 250_000)
    unknown_date["funds_required_by"] = unknown_date["invoice_due_date"] = None
    result = overview([overdue, unknown_amount, unknown_date])
    schedule = result["payment_schedule"]
    assert schedule["total_outgoing_minor"] == 100_000
    assert schedule["daily"][0]["outgoing_minor"] == 100_000
    assert schedule["daily"][0]["overdue_count"] == 1
    assert {"OVERDUE_EVENT", "AMOUNT_UNKNOWN", "DATE_UNKNOWN"} <= codes(result)
    assert {item["record_id"] for item in result["unknown_items"]} == {"unknown-amount", "unknown-date"}
    assert schedule["provisional"] is True


def test_prefunding_deadline_precedes_next_day_income():
    expense = payment(amount=700_000, linked_invoice_id=None,
                      funds_required_by="2030-11-24T23:45:00+01:00")
    income = payment("income", 500_000, linked_invoice_id=None, direction="in",
                     funds_required_by="2030-11-25")
    result = overview([balance(800_000), expense, income])
    assert result["lowest_balance_minor"] == 100_000
    assert result["end_balance_minor"] == 600_000
    assert result["top_up"] == {
        "amount_minor": 100_000, "required_by": "2030-11-24T23:45:00+01:00", "immediate": False,
    }


def test_same_day_unknown_order_uses_outgoing_first():
    expense = payment(amount=700_000, linked_invoice_id=None)
    income = payment("income", 500_000, linked_invoice_id=None, direction="in")
    result = overview([balance(800_000), expense, income])
    assert result["lowest_balance_minor"] == 100_000
    day = next(row for row in result["daily_forecast"] if row["date"] == "2030-11-24")
    assert day["minimum_minor"] == 100_000
    assert day["balance_minor"] == 600_000


def test_known_intraday_order_is_preserved():
    expense = payment(amount=700_000, linked_invoice_id=None,
                      funds_required_by="2030-11-24T18:00:00+01:00")
    income = payment("income", 500_000, linked_invoice_id=None, direction="in",
                     funds_required_by="2030-11-24T08:00:00+01:00")
    result = overview([balance(800_000), expense, income])
    assert result["lowest_balance_minor"] == 600_000
    assert result["top_up"]["amount_minor"] == 0


def test_distinct_real_orders_are_both_counted_and_flagged():
    result = overview([balance(), invoice(), payment(), payment("second-real-order")])
    assert result["end_balance_minor"] == 400_000
    assert "POSSIBLE_DOUBLE_PAYMENT" in codes(result)


def test_similar_invoices_without_safe_identity_are_not_merged():
    first = invoice()
    second = invoice("invoice-2")
    first["needs_review"] = second["needs_review"] = True
    result = overview([balance(), first, second])
    assert result["end_balance_minor"] == 400_000
    assert len(result["invoices"]) == 2
    assert result["provisional"]


def test_fresh_balance_does_not_hide_stale_invoice_coverage():
    views = collections()
    for view in views:
        if view["view_type"] == "invoices":
            view["observed_at"] = "2030-11-18T12:00:00+01:00"
        if view["view_type"] == "direct_debits":
            view["coverage"]["state"] = "partial"
    result = build_overview([balance(), invoice()], views, as_of=DAY)
    assert {"code": "STALE_COLLECTION", "view_type": "invoices"} in result["warnings"]
    assert {"code": "INCOMPLETE_COLLECTION", "view_type": "direct_debits"} in result["warnings"]
    assert len(result["last_observations"]) == len(views)


@pytest.mark.parametrize("state,flags,detail,code", [
    ("partial", ["PARTIAL_EXTENSION_OBSERVATION"], "unverified", "COLLECTION_COVERAGE_UNVERIFIED"),
    ("unknown", [], "unverified", "COLLECTION_COVERAGE_UNVERIFIED"),
    ("partial", [], "incomplete", "INCOMPLETE_COLLECTION"),
    ("failed", [], "failed", "COLLECTION_READ_FAILED"),
    ("complete", [], "complete", None),
])
def test_coverage_distinguishes_uncertified_totals_from_known_incomplete_or_failed_reads(state, flags, detail, code):
    views = collections()
    observed_rows = 0 if state == "failed" else 3
    for item in views:
        if item["view_type"] == "invoices":
            item["coverage"] = {
                "state": state, "rows_observed": observed_rows,
                "displayed_total": observed_rows if state == "complete" else None,
                "pagination_state": "complete" if state == "complete" else "unknown",
            }
            item["warnings"] = flags
    result = build_overview([balance(), invoice()], views, as_of=DAY)
    seen = next(item for item in result["last_observations"] if item["view_type"] == "invoices")
    assert seen["coverage"] == state
    assert seen["coverage_detail"] == detail
    assert seen["rows_observed"] == observed_rows
    invoice_warnings = {item["code"] for item in result["warnings"] if item.get("view_type") == "invoices"}
    assert invoice_warnings == ({code} if code else set())
    assert result["end_balance_minor"] == 700_000
    assert result["provisional"] is (state != "complete")


@pytest.mark.parametrize("extra_flags,extra_coverage", [
    (["TRUNCATED"], {}),
    (["ROWS_REJECTED"], {}),
    (["IMPORT_REVIEW_PENDING"], {}),
    ([], {"pagination_state": "partial"}),
    ([], {"displayed_total": 4}),
])
def test_concrete_omissions_remain_incomplete_even_for_extension_observations(extra_flags, extra_coverage):
    views = collections()
    for item in views:
        if item["view_type"] == "invoices":
            item["coverage"] = {"state": "partial", "rows_observed": 3, "displayed_total": None,
                                "pagination_state": "unknown", **extra_coverage}
            item["warnings"] = ["PARTIAL_EXTENSION_OBSERVATION", *extra_flags]
    result = build_overview([balance(), invoice()], views, as_of=DAY)
    seen = next(item for item in result["last_observations"] if item["view_type"] == "invoices")
    assert seen["coverage_detail"] == "incomplete"
    assert "INCOMPLETE_COLLECTION" in codes(result)
    assert "COLLECTION_COVERAGE_UNVERIFIED" not in codes(result)
    assert result["provisional"] is True
    assert result["end_balance_minor"] == 700_000


def test_invalid_display_row_counts_are_not_forwarded_as_counts_or_private_text():
    for invalid in (True, -1, 3.5, "invented-non-count-marker"):
        views = collections()
        views[0]["coverage"]["rows_observed"] = invalid
        result = build_overview([balance(), invoice()], views, as_of=DAY)
        assert result["last_observations"][0]["rows_observed"] is None


@pytest.mark.parametrize("scope,expected_code", [
    ({"date_from": "2030-11-25", "date_to": "2030-12-31"}, "COVERAGE_STARTS_AFTER_PLAN"),
    ({"status_filter": "open"}, "FILTERED_COLLECTION"),
])
def test_complete_but_scoped_collection_keeps_forecast_provisional(scope, expected_code):
    views = collections()
    for view in views:
        if view["view_type"] == "invoices":
            view["scope"] = scope
    result = build_overview([balance(), invoice()], views, as_of=DAY)
    assert {"code": expected_code, "view_type": "invoices"} in result["warnings"]
    assert result["provisional"] is True
    assert result["end_balance_minor"] == 700_000


def test_unknown_amount_and_date_remain_visible():
    unknown_amount = invoice("unknown-amount", None)
    unknown_date = invoice("unknown-date")
    unknown_date["invoice_due_date"] = unknown_date["funds_required_by"] = None
    result = overview([balance(), unknown_amount, unknown_date])
    assert {"AMOUNT_UNKNOWN", "DATE_UNKNOWN"} <= codes(result)
    assert result["end_balance_minor"] == 1_000_000
    assert result["scenarios"]["cautious"]["end_balance_minor"] == 700_000
    assert result["invoices"][0]["amount_minor"] is None


def test_unsupported_currency_is_visible_and_not_silently_added_as_sek():
    bill = invoice()
    bill["currency"] = "EUR"
    result = overview([balance(), bill])
    assert result["end_balance_minor"] == 1_000_000
    assert result["invoices"][0]["currency"] == "EUR"
    assert "UNSUPPORTED_CURRENCY" in codes(result)


def test_wrong_currency_link_cannot_falsely_settle_a_sek_invoice():
    pay = payment()
    pay["currency"] = "EUR"
    booked = transaction(linked_invoice_id=None)
    result = overview([balance(700_000), invoice(), pay, booked])
    assert result["invoices"][0]["remaining_minor"] == 300_000
    assert result["invoices"][0]["status"] != "booked"
    assert result["end_balance_minor"] == 400_000
    assert "LINK_CURRENCY_OR_DIRECTION_MISMATCH" in codes(result)


def test_wrong_currency_payment_does_not_erase_a_direct_debit():
    pay = payment(amount=95_000, linked_invoice_id=None)
    pay["currency"] = "EUR"
    debit = record(
        "direct_debit", "debit", amount_minor=95_000,
        direction="out", payment_state="scheduled", linked_payment_id="payment-1",
        funds_required_by="2030-11-24",
    )
    result = overview([balance(), pay, debit])
    assert result["end_balance_minor"] == 905_000


def test_conflicting_invoice_links_are_reviewed_without_hiding_obligations():
    booked = transaction(linked_invoice_id="invoice-2")
    result = overview([balance(700_000), invoice(), invoice("invoice-2"), payment(), booked])
    assert result["end_balance_minor"] == 100_000
    assert all(row["remaining_minor"] == 300_000 for row in result["invoices"])
    assert "CONFLICTING_LINKS" in codes(result)


def test_ambiguous_payment_cannot_claim_to_cover_an_invoice():
    pay = payment(needs_review=True)
    result = overview([balance(), invoice(), pay])
    assert result["invoices"][0]["status"] == "needs_review"
    assert result["invoices"][0]["unscheduled_minor"] == 300_000
    assert result["end_balance_minor"] == 400_000


def test_ambiguous_transaction_is_not_proof_an_invoice_is_fully_paid():
    booked = transaction(needs_review=True)
    result = overview([balance(700_000), invoice(), booked])
    assert result["invoices"][0]["status"] == "needs_review"
    assert result["invoices"][0]["remaining_minor"] == 300_000
    assert result["end_balance_minor"] == 400_000


def test_conflicting_cancellation_does_not_remove_a_known_cost():
    bill = invoice(needs_review=True)
    bill["invoice_state"] = "cancelled"
    result = overview([balance(), bill])
    assert result["invoices"][0]["status"] == "needs_review"
    assert result["end_balance_minor"] == 700_000
    bill.update(payment_state="unknown", warnings=["UNKNOWN_STATUS"])
    still_unconfirmed = overview([balance(), bill])
    assert still_unconfirmed["invoices"][0]["status"] == "needs_review"
    assert still_unconfirmed["end_balance_minor"] == 700_000


def test_cautious_view_uses_upper_estimate_and_omits_uncertain_income():
    rule = record(
        "recurring_rule", "cost-rule", amount_minor=80_000, amount_upper_minor=100_000,
        direction="out", frequency="monthly", day_of_month=24,
        start_date="2030-11-01", end_date="2030-11-30", evidence_kind="estimate",
    )
    income = payment("income", 500_000, linked_invoice_id=None, direction="in")
    income["evidence_kind"] = "estimate"
    result = overview([balance(), rule, income])
    assert result["end_balance_minor"] == 1_420_000
    assert result["scenarios"]["cautious"]["end_balance_minor"] == 900_000


def test_input_is_not_mutated_and_strings_remain_plain_data():
    bill = invoice()
    bill["counterparty"] = '<img src="x" onerror="alert(1)">'
    rows = [balance(), bill]
    before = deepcopy(rows)
    result = overview(rows)
    assert rows == before
    assert result["invoices"][0]["counterparty"] == bill["counterparty"]


@pytest.mark.parametrize("options", [{"days": 31}, {"buffer_minor": -1}, {"buffer_minor": True}])
def test_invalid_forecast_options_fail_neutrally(options):
    with pytest.raises(ForecastError, match="^INVALID_FORECAST_OPTIONS$"):
        overview([balance()], **options)


def test_invoice_overview_keeps_observed_due_and_bank_payment_dates_distinct():
    bill = invoice()
    bill.update(invoice_due_date=None, bank_payment_date="2030-11-25")
    result = overview([balance(), bill, payment(bank_payment_date="2030-11-26")])
    shown = result["invoices"][0]
    assert shown["invoice_due_date"] is None
    assert shown["bank_payment_dates"] == ["2030-11-25", "2030-11-26"]
    bill.update(invoice_due_date="2030-11-28", bank_payment_date=None)
    shown = overview([balance(), bill, payment(bank_payment_date="2030-11-26")])["invoices"][0]
    assert shown["invoice_due_date"] == "2030-11-28"
    assert shown["bank_payment_dates"] == ["2030-11-26"]
    shown = overview([balance(), bill, payment(bank_payment_date="2030-11-26", payment_state="cancelled")])["invoices"][0]
    assert shown["bank_payment_dates"] == []
