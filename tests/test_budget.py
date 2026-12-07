from household_finance.spending import import_booked, set_category_rule
from test_web import login, panel


def test_budget_revisions_preserve_prior_month_and_exclude_transfers_and_card_bills(panel):
    client, _, db, *_ = panel
    assert client.get("/api/budget?month=2030-11").status_code == 401
    assert client.get("/api/financial-history/transactions").status_code == 401
    headers = login(client)
    set_category_rule(db, "Invented", "Mat")
    import_booked(db, {"version": 1, "transport": "provider-neutral",
        "account": {"alias": "invented-card", "kind": "card", "currency": "SEK"},
        "transactions": [
            {"source_id": kind, "merchant": "Invented shop", "booked_on": "2030-11-02",
             "amount": amount, "currency": "SEK", "type": kind}
            for kind, amount in [("purchase", "-100.00"), ("refund", "20.00"),
                                 ("card_payment", "-100.00"), ("transfer", "50.00"), ("unknown", "-5.00")]
        ]})
    target = {"month": "2030-11", "category": "Mat", "amount_minor": 20000}
    assert client.post("/api/budget/targets", json=target).status_code == 403
    for month, amount in [("2030-11", 20000), ("2030-12", 10000), ("2030-12", 15000)]:
        assert client.post("/api/budget/targets", headers=headers,
                           json={**target, "month": month, "amount_minor": amount}).status_code == 200
    november = client.get("/api/budget?month=2030-11").json()
    assert november["unknown_count"] == 1
    assert november["rows"] == [{"category": "Mat", "target_minor": "20000", "actual_minor": "8000",
                                 "remaining_minor": "12000"}]
    assert client.get("/api/budget?month=2031-01").json()["rows"][0]["target_minor"] == "15000"
    assert client.get("/api/budget?month=2030-10").json()["rows"] == []
