from datetime import date
from household_finance.status_summary import bill_counts,mini_history
from test_web import panel,login

def test_counts_keep_paid_window_and_exclude_non_invoices():
    def row(id,status,**kw):
        return {"record_id":id,"kind":"invoice","status":status,**kw}
    rows=[row("a","status_unknown",action_required=True,allocation={"kind":"unassigned"}),
        row("b","scheduled"),row("c","booked",booked_dates=["2030-11-02"]),
        row("old","booked",booked_dates=["2030-10-28"]),row("cancel","cancelled"),
        row("d","booked",evidence=[{"record_type":"payment","payment_state":"booked","date":"2030-11-05"}]),
        row("unknown-date","booked"),{"record_id":"e","kind":"payment","status":"scheduled"}]
    assert bill_counts([{"status_rows":rows},{"status_rows":[rows[0]]}],date(2030,11,30))=={
        "observed":1,"scheduled":1,"paid":2,"action":1,"unassigned":1}

def test_mini_history_never_mixes_partial_and_total():
    result=mini_history({"accounts":[{},{}],"total":[{"amount_minor":None}],
        "forecast":[{"amount_minor":None}],"forecast_subset":{"account_ids":["one"],
        "labels":["Invented account"],"points":[{"amount_minor":100}],"forecast":[{"amount_minor":90}]}})
    assert result["accounts"]==1 and result["total_accounts"]==2
    assert [p["amount_minor"] for p in result["points"]]==[100,90]

def test_status_endpoint_authenticated_and_assets(panel):
    client,*_=panel
    assert client.get("/api/status-summary").status_code==401
    login(client)
    r=client.get("/api/status-summary")
    assert r.status_code==200,r.text
    assert r.json()["counts"]["observed"]==0
    assert r.json()["banks"]==[]
    assert client.get("/assets/logo.svg").headers["content-type"].startswith("image/svg+xml")
