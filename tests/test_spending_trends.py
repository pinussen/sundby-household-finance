from household_finance.spending import import_booked
from test_web import login, panel


def test_observed_trends_and_monthly_candidates(panel):
    client, _, db, *_ = panel
    route = "/api/spending-trends?month=2030-02&periods=6"
    assert client.get(route).status_code == 401
    login(client)
    rows = []
    for day, merchant, value, kind in [
        ("2029-12-01", "Invented Shop", "-40", "purchase"),
        ("2030-01-02", "invented   shop", "-40", "purchase"),
        ("2030-02-01", "INVENTED SHOP", "-50", "purchase"),
        ("2030-02-05", "Other", "10", "refund"),
        ("2030-02-05", "Other", "-40", "card_payment"),
        ("2030-02-05", "Other", "25", "unknown"),
    ]:
        rows.append(dict(source_id=str(len(rows)), booked_on=day, merchant=merchant, amount=value, type=kind))
    import_booked(db, {"version": 1, "account": {"alias":"invented", "kind":"card"}, "transactions": rows})
    result = client.get(route).json()
    assert [m["net_spending_minor"] for m in result["months"]] == [None]*3 + ["4000","4000","4000"]
    assert result["months"][-1]["unknown_count"] == 1
    candidate, = result["monthly_candidates"]
    assert (candidate["months"], candidate["latest_minor"], candidate["first_minor"]) == (3, "5000", "4000")
    assert len(set(candidate["transaction_ids"])) == 3
    assert not client.get(route + "&account_id=other").json()["monthly_candidates"]
    assert client.get("/api/spending-trends?month=2030-02&periods=100").status_code == 400
    assert client.get("/api/spending-trends?month=0001-01").status_code == 400


def test_known_zero_only_when_entire_period_is_covered(storage):
    from datetime import date, datetime, timezone
    from sqlalchemy import select
    from household_finance.spending import FinancialAccount, FinancialCoverage
    from household_finance.spending_trends import spending_trends
    db, _ = storage
    import_booked(db, {"version":1, "account":{"kind":"bank","alias":"invented-bank"},
        "transactions":[{"source_id":"one","merchant":"Invented","booked_on":"2030-03-02","type":"purchase","amount":"-20.01"}]})
    with db.session() as s:
        acct = s.scalar(select(FinancialAccount.id))
        for left, right, skipped in [(date(2030,1,1),date(2030,2,10),0),(date(2030,2,10),date(2030,4,1),0)]:
            s.add(FinancialCoverage(account_id=acct,start_on=left,end_on=right,accepted=1,skipped=skipped,
                                    observed_at=datetime(2030,4,1,tzinfo=timezone.utc)))
    report = spending_trends(db,date(2030,3,1),3)
    assert report["average_minor"] == 667
    assert [m["net_spending_minor"] for m in report["months"]] == [0,0,2001]
    import_booked(db, {"version":1, "account":{"kind":"card","alias":"other"}, "transactions":[]})
    assert spending_trends(db,date(2030,3,1),3)["average_minor"] is None
    assert spending_trends(db,date(2030,3,1),3,acct)["average_minor"] == 667
