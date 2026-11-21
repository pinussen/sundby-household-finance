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
