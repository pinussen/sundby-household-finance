"""Synthetic reference case for consumption versus bank cash flow."""
from datetime import date

from household_finance.budget import monthly_budget
from household_finance.financial_history import history_report
from household_finance.spending import import_booked, monthly_spending


def test_card_refund_settlement_and_transfer_across_reports(storage):
    db, _ = storage

    def booking(kind, amount, day):
        return {
            "source_id": f"invented-{kind}-{day}",
            "booked_on": f"2030-11-{day:02d}",
            "type": kind,
            "merchant": "Invented shop",
            "amount": amount,
            "currency": "SEK",
        }

    batches = [
        ("card", "invented-card", "fixture", [
            booking("purchase", "-120.00", 3),
            booking("refund", "20.00", 4),
            booking("card_payment", "90.00", 15),
        ]),
        ("bank", "seb-bank-" + "a" * 32, "enable-banking", [
            booking("card_payment", "-90.00", 15),
            booking("transfer", "-40.00", 21),
        ]),
        ("bank", "nordea-bank-" + "b" * 32, "enable-banking", [
            booking("transfer", "40.00", 21),
        ]),
    ]

    for replay in (False, True):
        for kind, alias, transport, rows in batches:
            result = import_booked(db, {
                "version": 1,
                "transport": transport,
                "account": {"kind": kind, "alias": alias, "currency": "SEK"},
                "transactions": rows,
            })
            assert result == {
                "inserted": 0 if replay else len(rows),
                "updated": 0,
                "unchanged": len(rows) if replay else 0,
            }

        spending = monthly_spending(db, 2030, 11)
        assert sorted((row["event_type"], row["amount_minor"]) for row in spending) == [
            ("purchase", -12000), ("refund", 2000),
        ]
        budget = monthly_budget(db, date(2030, 11, 1))
        assert [row["actual_minor"] for row in budget["rows"]] == [10000]

        # The partial card payment affects cash this month. The two transfer
        # legs belong to different bank accounts and cancel for the household.
        history = history_report(db, date(2030, 11, 30), 30)
        month, = history["months"]
        assert month["transaction_count"] == 3
        assert month["outgoing_minor"] == 13000
        assert month["incoming_minor"] == 4000
        assert month["paired_out_minor"] == month["paired_in_minor"] == 4000
        assert history["paired_transfer_count"] == 1
        assert history["net_points"][-1]["amount_minor"] == -9000
