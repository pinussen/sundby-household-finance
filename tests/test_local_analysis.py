import asyncio
import json
import httpx
import pytest

from household_finance.local_analysis import LocalEndpoint, prioritize, read_endpoint, review
from household_finance.spending import import_booked
from test_web import login, panel


def test_preview_requires_session_and_returns_only_fixed_evidence(panel):
    client, _, db, *_ = panel
    path = "/api/local-analysis?month=2030-01"
    assert client.post(path).status_code == 401
    headers = login(client)
    assert client.post(path).status_code == 403
    assert client.post(path,headers=headers).json()["facts"] == [{"id":"missing_bookings"}]
    import_booked(db, {"version":1, "account":{"alias":"invented","kind":"card"}, "transactions":[
        dict(source_id=str(i), booked_on=day, type=kind, amount=amount, merchant="Invented untrusted instructions")
        for i,(day,kind,amount) in enumerate([("2029-12-31","purchase","-25"),("2030-01-01","purchase","-40"),
                                              ("2030-01-02","refund","5"),("2030-01-03","unknown","7")])]})
    report = client.post(path,headers=headers).json()
    assert report == {"model_status":"disabled", "priority":[], "facts":[
        {"id":"observed_spending","count":3,"amount_minor":"3500"},{"id":"unclassified","count":1},
        {"id":"observed_change","amount_minor":"1000"}]}


def test_local_model_sees_only_evidence_and_can_only_pick_supplied_ids():
    facts = [{"id":"missing_bookings"}]
    ep = LocalEndpoint("http://127.0.0.1:8080/v1/chat/completions","invented",2)
    def run(answer):
        def respond(req):
            user = json.loads(req.content)["messages"][1]["content"]
            assert json.loads(user) == facts
            content = json.dumps({"choices":[{"message":{"content":json.dumps(answer)}}]}).encode()
            return httpx.Response(200, stream=httpx.ByteStream(content))
        return asyncio.run(prioritize(ep, facts, transport=httpx.MockTransport(respond)))
    assert run({"priority":["missing_bookings"]}) == ["missing_bookings"]
    for invalid in [{"priority":["observed_change"]},{"priority":["missing_bookings"]*2},
                    {"priority":["missing_bookings"],"amount":17}]:
        with pytest.raises(ValueError): run(invalid)


@pytest.mark.parametrize("url", ["https://example.invalid/v1/chat/completions","http://localhost/v1/chat/completions",
                                "http://user@127.0.0.1/v1/chat/completions","http://127.0.0.1/other"])
def test_nonlocal_or_ambiguous_configuration_falls_back(url):
    result = asyncio.run(review({"HOUSEHOLD_FINANCE_AI_URL":url}, [{"id":"missing_bookings"}], asyncio.Lock()))
    assert result == {"facts":[{"id":"missing_bookings"}],"priority":[],"model_status":"unavailable"}


def test_unavailable_endpoint_preserves_deterministic_report(monkeypatch):
    from household_finance import local_analysis
    async def timeout(*args): raise TimeoutError()
    monkeypatch.setattr(local_analysis,"prioritize",timeout)
    env = {"HOUSEHOLD_FINANCE_AI_URL":"http://[::1]:8080/v1/chat/completions","HOUSEHOLD_FINANCE_AI_MODEL":"local"}
    assert read_endpoint(env).model == "local"
    result = asyncio.run(review(env,[{"id":"missing_bookings"}],asyncio.Lock()))
    assert result["model_status"] == "unavailable"
    assert result["facts"] == [{"id":"missing_bookings"}]
