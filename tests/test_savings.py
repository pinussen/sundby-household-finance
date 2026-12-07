from uuid import uuid4
from household_finance.savings import estimate
from test_web import login, panel


def test_quote_is_idempotent_and_decisions_versioned(panel):
    client, *_ = panel
    path = "/api/savings/" + str(uuid4())
    quote = dict(title="Invented offer", source="Synthetic quote 2030-01", current_minor=10000,
                 offered_minor=6000, fee_minor=3000, delay_months=2)
    assert client.get("/api/savings").status_code == 401
    headers = login(client)
    assert client.put(path, json=quote).status_code == 403
    for _ in range(2):
        assert client.put(path, json=quote, headers=headers).status_code == 200
    assert client.put(path, json={**quote, "fee_minor":1}, headers=headers).status_code == 409
    row, = client.get("/api/savings").json()
    assert [row[k] for k in ("monthly_minor", "first_year_minor", "annual_run_rate_minor")] == ["4000","37000","48000"]
    decision = {"revision":1, "status":"rejected", "reason":" "}
    assert client.post(path+"/decision", json=decision, headers=headers).status_code == 400
    decision["reason"] = "Synthetic exclusion"
    assert client.post(path+"/decision", json=decision, headers=headers).status_code == 200
    assert client.post(path+"/decision", json=decision, headers=headers).status_code == 409
    client.put(path, json=quote, headers=headers)
    row, = client.get("/api/savings").json()
    assert (row["status"], row["reason"], row["revision"]) == ("rejected", decision["reason"], 2)


def test_delayed_fee_and_negative_outcome():
    quote = dict(current_minor=5000, offered_minor=5500, fee_minor=3000, delay_months=12)
    assert estimate(quote)["first_year_minor"] == 0
    assert estimate({**quote, "delay_months":11})["first_year_minor"] == -3500
