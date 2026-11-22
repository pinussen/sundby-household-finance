"""Edge draft HTTP boundaries, using wholly invented rows and isolated DBs."""

from copy import deepcopy
from datetime import UTC, datetime, timedelta
import json
import logging
from pathlib import Path
import shutil
import subprocess
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from household_finance.auth import set_password
from household_finance.import_service import load_account_data
from household_finance.models import Account
from household_finance.web import create_app


ORIGIN = "https://finance.example.invalid"
ENV = {"HOUSEHOLD_FINANCE_PUBLIC_ORIGIN": ORIGIN}
PASSWORD = "Entirely-invented-sync-test-password"
MARKER = "SYNTHETIC_EDGE_PRIVATE_MARKER"
CAPABILITIES = "/api/extension-sync/capabilities"
DRAFTS = "/api/extension-sync/drafts"
UPLOAD = "/api/extension-sync/observations"


def login(client, username="member-a"):
    response = client.post(
        "/api/login", json={"username": username, "password": PASSWORD},
        headers={"origin": ORIGIN, "x-household-request": "1"},
    )
    assert response.status_code == 200, response.json()
    return {"origin": ORIGIN, "x-household-request": "1",
            "x-csrf-token": response.json()["csrf"]}


@pytest.fixture
def sync_panel(storage):
    database, settings = storage
    for name in ("member-a", "member-b"):
        set_password(settings, name, PASSWORD, environ=ENV)
    with database.session() as session:
        account = Account(alias="Invented Edge plan")
        session.add(account)
    app = create_app(settings, database=database, environ=ENV)
    with TestClient(app, base_url=ORIGIN) as client, TestClient(app, base_url=ORIGIN) as sender:
        yield client, sender, app, database, account.id


def capability_payload(account_id, **changes):
    return {"account_id": account_id, "source": "seb", "source_user_alias": "invented-inbox-a",
            "source_account_alias": None, "view_type": "invoices", **changes}


def issue(client, headers, account_id, **changes):
    response = client.post(CAPABILITIES, json=capability_payload(account_id, **changes), headers=headers)
    assert response.status_code == 201, response.json()
    value = response.json()
    assert set(value) == {"capability", "token"}
    assert value["token"].startswith("hf_sync_")
    return value


def observation(count=1):
    # The exact read-probe field names, decimal-string amounts, unknown status,
    # missing bank identities and partial coverage cross the real HTTP boundary.
    observed_at = (datetime.now(UTC) - timedelta(seconds=1)).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    return {
        "schema_version": "sundby-seb-read-v1", "source": "seb",
        "parser_version": "seb-dom-probe-v1", "observed_at": observed_at,
        "view_type": "unclassified",
        "coverage": {"state": "partial", "rows_observed": count,
                     "displayed_total": None, "pagination_state": "unknown"},
        "records": [{"row_index": index, "counterparty": f"{MARKER}-{index}",
                     "amount_minor": "123450", "currency": "SEK", "displayed_date": None,
                     "date_kind": "unknown", "status_original": "Invented unverified status",
                     "payment_state": "unknown", "source_record_id": None}
                    for index in range(1, count + 1)],
        "warnings": ["PARTIAL_COLLECTION"],
        "diagnostics": {"layout": "table", "recognized_rows": count, "rejected_rows": 0,
                        "has_iframes": False, "truncated": False},
    }


def submission(count=1):
    return {"upload_id": str(uuid4()), "observation": observation(count)}


def send(sender, token, payload, **kwargs):
    return sender.post(UPLOAD, json=payload,
                       headers={"authorization": f"Bearer {token}",
                                "origin": "chrome-extension://abcdefghijklmnopabcdefghijklmnop", **kwargs})


def reviewed(draft, *, amount=None):
    kind = "invoice" if draft["view_type"] == "invoices" else "payment"
    records = []
    for row in draft["observation"]["records"]:
        record = {
            "record_type": kind, "counterparty": row["counterparty"],
            "amount_minor": amount if amount is not None else row["amount_minor"],
            "currency": row["currency"], "status_original": row["status_original"],
            "payment_state": "unknown",
        }
        if kind == "invoice":
            record.update(invoice_state="unknown", invoice_due_date=row["displayed_date"])
        else:
            record.update(direction="out", bank_payment_date=row["displayed_date"])
        records.append({"client_id": f"row-{row['row_index']}", "decision": "new",
                        "existing_record_id": None, "linked_invoice_id": None,
                        "linked_payment_id": None, "record": record})
    return {"observed_at": draft["captured_at"], "observation_confirmed": True,
            "review_confirmed": True, "confirm_account_mapping": True, "records": records}


def receive(client, sender, token, payload):
    response = send(sender, token, payload)
    assert response.status_code == 201, response.json()
    result = response.json()
    assert set(result) == {"draft_id", "status", "replayed"}
    assert result["replayed"] is False
    url = f"{DRAFTS}/{result['draft_id']}"
    response = client.get(url)
    assert response.status_code == 200, response.json()
    return url, response.json()["draft"]


def test_sync_http_upload_review_commit_and_idempotent_retry(sync_panel, caplog):
    client, sender, _, database, account_id = sync_panel
    headers = login(client)
    issued = issue(client, headers, account_id)
    token = issued["token"]
    payload = submission()
    with caplog.at_level(logging.DEBUG):
        url, draft = receive(client, sender, token, payload)
        assert load_account_data(database, account_id)["records"] == []
        duplicate = send(sender, token, payload)
        assert duplicate.status_code == 200, duplicate.json()
        assert duplicate.json()["draft_id"] == draft["id"]
        assert duplicate.json()["replayed"] is True
        assert len(client.get(DRAFTS).json()["drafts"]) == 1

        preview = client.post(url + "/preview", json=reviewed(draft), headers=headers)
        assert preview.status_code == 200, preview.json()
        planned = preview.json()
        assert planned["counts"]["records"] == 1
        assert planned["collections"][0]["coverage"]["state"] == "partial"
        assert planned["records"][0]["payment_state"] == "unknown"
        assert planned["records"][0]["source_user_alias"] == "invented-inbox-a"
        preview_id = planned["preview_id"]
        assert load_account_data(database, account_id)["records"] == []

        bypass = client.post("/api/import/commit", json={"preview_id": preview_id}, headers=headers)
        assert bypass.status_code == 400
        assert load_account_data(database, account_id)["records"] == []

        first = client.post(url + "/commit", json={"preview_id": preview_id}, headers=headers)
        assert first.status_code == 200, first.json()
        assert first.json()["replayed"] is False
        retry = client.post(url + "/commit", json={"preview_id": preview_id}, headers=headers)
        assert retry.status_code == 200, retry.json()
        assert retry.json()["replayed"] is True
        assert retry.json()["receipt_id"] == first.json()["receipt_id"]
        upload_retry = send(sender, token, payload)
        assert upload_retry.status_code == 200
        assert upload_retry.json()["draft_id"] == draft["id"]
        assert upload_retry.json()["replayed"] is True
        assert set(upload_retry.json()) == {"draft_id", "status", "replayed"}
    rows = load_account_data(database, account_id)["records"]
    assert len(rows) == 1 and rows[0]["amount_minor"] == 123450
    assert rows[0]["source"] == "seb" and rows[0]["payment_state"] == "unknown"
    assert rows[0]["source_record_id"]
    assert MARKER not in caplog.text and token not in caplog.text


def test_sync_token_can_upload_only_and_cannot_bypass_cookie_csrf_or_owner(sync_panel):
    client, sender, app, database, account_id = sync_panel
    assert client.get(CAPABILITIES).status_code == 401
    assert client.post(CAPABILITIES, json=capability_payload(account_id)).status_code == 401
    headers = login(client)
    assert client.post(CAPABILITIES, json=capability_payload(account_id), headers={"origin": ORIGIN}).status_code == 403
    issued = issue(client, headers, account_id)
    token, payload = issued["token"], submission()
    assert send(client, token, payload).status_code == 401
    assert sender.post(UPLOAD, json=payload).status_code == 401
    assert sender.post(UPLOAD, json=payload, headers={"authorization": "Bearer invented-invalid-token"}).status_code == 401
    url, draft = receive(client, sender, token, payload)

    bearer = {"authorization": f"Bearer {token}"}
    for path in ("/api/accounts", CAPABILITIES, DRAFTS, url, url + "/candidates?record_type=invoice"):
        assert sender.get(path, headers=bearer).status_code == 401
    assert sender.post(url + "/preview", json=reviewed(draft), headers=bearer).status_code == 401
    assert sender.post(url + "/commit", json={"preview_id": str(uuid4())}, headers=bearer).status_code == 401
    assert sender.delete(url, headers=bearer).status_code == 401
    assert sender.delete(f"{CAPABILITIES}/{issued['capability']['id']}", headers=bearer).status_code == 401

    assert client.post(url + "/preview", json=reviewed(draft), headers={"origin": ORIGIN}).status_code == 403
    assert client.delete(url, headers={"origin": ORIGIN}).status_code == 403
    preview = client.post(url + "/preview", json=reviewed(draft), headers=headers).json()
    preview_id = preview["preview_id"]
    assert client.post(url + "/commit", json={"preview_id": preview_id}, headers={"origin": ORIGIN}).status_code == 403

    with TestClient(app, base_url=ORIGIN) as other:
        other_headers = login(other, "member-b")
        assert other.get(CAPABILITIES).json()["capabilities"] == []
        assert other.get(DRAFTS).json()["drafts"] == []
        for path in (url, url + "/candidates?record_type=invoice"):
            assert other.get(path).status_code == 404
        assert other.post(url + "/preview", json=reviewed(draft), headers=other_headers).status_code == 404
        assert other.post(url + "/commit", json={"preview_id": preview_id}, headers=other_headers).status_code == 404
        assert other.delete(url, headers=other_headers).status_code == 404
        assert other.delete(f"{CAPABILITIES}/{issued['capability']['id']}", headers=other_headers).status_code == 404
    assert load_account_data(database, account_id)["records"] == []


def test_sync_changed_retry_revocation_https_and_metadata_do_not_leak(sync_panel):
    client, sender, _, database, account_id = sync_panel
    headers = login(client)
    issued = issue(client, headers, account_id)
    token, payload = issued["token"], submission()
    url, draft = receive(client, sender, token, payload)
    listed = client.get(CAPABILITIES)
    assert listed.status_code == 200
    assert token not in listed.text and "token_hash" not in listed.text
    assert token not in client.get(url).text
    altered = deepcopy(payload)
    altered["observation"]["records"][0]["amount_minor"] = "123451"
    rejected = send(sender, token, altered)
    assert rejected.status_code == 409, rejected.json()
    assert MARKER not in rejected.text and token not in rejected.text
    assert client.get(url).json()["draft"]["observation"] == draft["observation"]
    assert len(client.get(DRAFTS).json()["drafts"]) == 1

    http = sender.post("http://finance.example.invalid" + UPLOAD, json=payload,
                       headers={"authorization": f"Bearer {token}"})
    assert http.status_code == 403
    revoked = client.delete(f"{CAPABILITIES}/{issued['capability']['id']}", headers=headers)
    assert revoked.status_code == 200, revoked.json()
    for attempt in (payload, submission()):
        denied = send(sender, token, attempt)
        assert denied.status_code == 401, denied.json()
        assert token not in denied.text and MARKER not in denied.text
    assert load_account_data(database, account_id)["records"] == []


def test_sync_latest_review_and_cancellation_enforced_by_server(sync_panel):
    client, sender, _, database, account_id = sync_panel
    headers = login(client)
    token = issue(client, headers, account_id)["token"]
    url, draft = receive(client, sender, token, submission())
    first = client.post(url + "/preview", json=reviewed(draft), headers=headers)
    second = client.post(url + "/preview", json=reviewed(draft, amount="234560"), headers=headers)
    assert first.status_code == second.status_code == 200
    rejected = client.post(url + "/commit", json={"preview_id": first.json()["preview_id"]}, headers=headers)
    assert rejected.status_code in {400, 409}
    assert client.delete(url, headers=headers).status_code == 200
    preview_id = second.json()["preview_id"]
    cancelled = client.post(url + "/commit", json={"preview_id": preview_id}, headers=headers)
    assert cancelled.status_code in {400, 404, 409}
    bypass = client.post("/api/import/commit", json={"preview_id": preview_id}, headers=headers)
    assert bypass.status_code == 400
    assert load_account_data(database, account_id)["records"] == []


def test_sync_upload_allowlist_size_and_schema_rejections_are_atomic_and_neutral(sync_panel):
    client, sender, _, database, account_id = sync_panel
    headers = login(client)
    token = issue(client, headers, account_id)["token"]
    payload = submission()
    invalid = []
    extra_scope = deepcopy(payload)
    extra_scope["account_id"] = MARKER
    invalid.append(extra_scope)
    extra_private_field = deepcopy(payload)
    extra_private_field["observation"]["records"][0]["bank_cookie"] = MARKER
    invalid.append(extra_private_field)
    invented_status = deepcopy(payload)
    invented_status["observation"]["records"][0]["payment_state"] = "booked"
    invalid.append(invented_status)
    invented_identity = deepcopy(payload)
    invented_identity["observation"]["records"][0]["source_record_id"] = MARKER
    invalid.append(invented_identity)
    floating_amount = deepcopy(payload)
    floating_amount["observation"]["records"][0]["amount_minor"] = 1234.5
    invalid.append(floating_amount)
    complete = deepcopy(payload)
    complete["observation"]["coverage"]["state"] = "complete"
    invalid.append(complete)
    for value in invalid:
        response = send(sender, token, value)
        assert response.status_code == 400, response.json()
        assert MARKER not in response.text and token not in response.text
    bearer = {"authorization": f"Bearer {token}", "content-type": "application/json"}
    duplicate_json_key = json.dumps(payload).replace('"upload_id":', '"upload_id": "invalid-duplicate", "upload_id":', 1)
    duplicate = sender.post(UPLOAD, content=duplicate_json_key, headers=bearer)
    assert duplicate.status_code == 400
    oversized = sender.post(UPLOAD, content=b" " * (256 * 1024 + 1), headers=bearer)
    assert oversized.status_code == 413
    wrong_type = sender.post(UPLOAD, content=b"{}", headers={"authorization": f"Bearer {token}", "content-type": "text/plain"})
    assert wrong_type.status_code == 415
    assert client.get(DRAFTS).json()["drafts"] == []
    assert load_account_data(database, account_id)["records"] == []


def test_sync_all_200_rows_reach_explicit_review_and_committed_payment_scope(sync_panel):
    client, sender, _, database, account_id = sync_panel
    headers = login(client)
    invalid_scope = client.post(CAPABILITIES, json=capability_payload(account_id, view_type="payments"), headers=headers)
    assert invalid_scope.status_code == 400
    issued = issue(client, headers, account_id, view_type="payments", source_account_alias="invented-source-account")
    url, draft = receive(client, sender, issued["token"], submission(200))
    assert len(draft["observation"]["records"]) == 200
    preview = client.post(url + "/preview", json=reviewed(draft), headers=headers)
    assert preview.status_code == 200, preview.json()
    assert preview.json()["counts"]["records"] == 200
    commit = client.post(url + "/commit", json={"preview_id": preview.json()["preview_id"]}, headers=headers)
    assert commit.status_code == 200, commit.json()
    saved = load_account_data(database, account_id)
    assert len(saved["records"]) == 200
    assert all(row["record_type"] == "payment" and row["payment_state"] == "unknown"
               and row["source_user_alias"] == "invented-inbox-a" for row in saved["records"])
    assert saved["collections"][0]["scope"]["source_account_alias"] == "invented-source-account"
    assert saved["collections"][0]["coverage"]["rows_observed"] == 200


def test_synthetic_dom_reader_client_and_panel_share_the_actual_wire_contract(sync_panel):
    """Exercise both runtimes without opening a bank page or making any network request."""
    extension = Path(__file__).resolve().parents[1] / "extensions" / "edge"
    node = shutil.which("node")
    if node is None or not (extension / "node_modules" / "jsdom").is_dir():
        pytest.skip("Install the extension's Node/jsdom test dependencies for cross-language verification")

    def javascript(source, payload=None):
        process = subprocess.run(
            [node, "--input-type=module", "-e", source], cwd=extension,
            input=json.dumps(payload) if payload is not None else None,
            text=True, capture_output=True, check=True, timeout=30,
        )
        return json.loads(process.stdout)

    # jsdom loads only this independently invented table. Its URL is a parser
    # context string, not a navigation, and external resource loading is absent.
    payloads = javascript(r"""
        import assert from 'node:assert/strict';
        import { readFile } from 'node:fs/promises';
        import { randomUUID } from 'node:crypto';
        import { JSDOM } from 'jsdom';
        import { validateReadResult } from './capture.js';
        import { prepareUpload } from './panel-sync.js';
        const html = '<!doctype html><html><body><table><thead><tr>'
          + '<th>Mottagare</th><th>Förfallodatum</th><th>Belopp</th><th>Status</th><th>OCR</th></tr></thead><tbody>'
          + '<tr><td>Påhittade Testlunden AB</td><td>2030-11-28</td><td>1 234,56</td><td>Signerad</td><td>00005021</td></tr>'
          + '<tr><td>Fiktiva Provfjärden AB</td><td>2030-11-29</td><td>10,01</td><td>Ej verifierad</td><td>00005022</td></tr>'
          + '</tbody></table></body></html>';
        const dom = new JSDOM(html, {
          url: 'https://apps.seb.se/cps/payments/payment-initiation/', runScripts: 'outside-only',
        });
        try {
          const reader = await readFile('./reader.js', 'utf8');
          function capture() {
            const read = JSON.parse(JSON.stringify(dom.window.eval(reader)));
            assert.equal(validateReadResult(read).ok, true);
            assert.equal(read.observation.schema_version, 'sundby-seb-read-v2');
            assert.equal(read.observation.records.length, 2);
            assert.equal(read.observation.records[0].amount_minor, '123456');
            assert.equal(read.observation.records[0].currency, null);
            assert.equal(read.observation.records[0].payment_state, 'scheduled');
            assert.equal(read.observation.records[0].reference, '00005021');
            assert.equal(read.observation.records[1].payment_state, 'unknown');
            return JSON.parse(prepareUpload(read.observation, randomUUID()));
          }
          process.stdout.write(JSON.stringify({first: capture(), next: capture()}));
        } finally { dom.window.close(); }
    """)
    client, sender, _, database, account_id = sync_panel
    headers = login(client)
    token = issue(client, headers, account_id)["token"]
    payload = payloads["first"]
    response = send(sender, token, payload)
    assert response.status_code == 201, response.json()
    assert response.json()["status"] == "committed"
    assert response.json()["summary"] == {"new": 2, "updated": 0, "unchanged": 0, "needs_review": 0}
    replay = send(sender, token, payload)
    assert replay.status_code == 200, replay.json()
    fresh = send(sender, token, payloads["next"])
    assert fresh.status_code == 201, fresh.json()
    assert fresh.json()["summary"] == {"new": 0, "updated": 0, "unchanged": 2, "needs_review": 0}
    assert fresh.json()["draft_id"] != response.json()["draft_id"]
    assert client.get(DRAFTS).json()["drafts"] == []

    validated = javascript(r"""
        import assert from 'node:assert/strict';
        import { createPanelSyncClient, prepareUpload } from './panel-sync.js';
        let raw = '';
        for await (const chunk of process.stdin) raw += chunk;
        const input = JSON.parse(raw);
        const unused = async () => { throw new Error('Unexpected settings mutation'); };
        const saved = {panelConnection: {origin: input.origin, token: input.token}};
        const api = {
          storage: { local: {
            setAccessLevel: async value => assert.deepEqual(value, {accessLevel: 'TRUSTED_CONTEXTS'}),
            get: async query => {
              const keys = typeof query === 'string' ? [query] : query;
              assert.ok(Array.isArray(keys));
              return Object.fromEntries(keys.filter(key => Object.hasOwn(saved, key))
                .map(key => [key, structuredClone(saved[key])]));
            },
            set: unused, remove: unused,
          }},
          permissions: { request: unused, remove: unused, contains: async value => {
            assert.deepEqual(value, {origins: ['https://finance.example.invalid/*']});
            return true;
          }},
        };
        let count = 0;
        const client = createPanelSyncClient({ api, fetchImpl: async (url, request) => {
          assert.equal(url, input.origin + '/api/extension-sync/observations');
          assert.equal(request.method, 'POST');
          assert.equal(request.credentials, 'omit');
          assert.equal(request.redirect, 'error');
          assert.equal(request.referrerPolicy, 'no-referrer');
          assert.equal(request.headers.Authorization, 'Bearer ' + input.token);
          const expected = input.payloads[count];
          assert.equal(request.body, prepareUpload(expected.observation, expected.upload_id));
          const reply = input.replies[count++];
          return new Response(JSON.stringify(reply.body), {
            status: reply.status, headers: {'content-type': 'application/json'},
          });
        }});
        assert.equal((await client.ready).connected, true);
        const first = await client.submit(input.payloads[0].observation, input.payloads[0].upload_id);
        const replay = await client.submit(input.payloads[1].observation, input.payloads[1].upload_id);
        const fresh = await client.submit(input.payloads[2].observation, input.payloads[2].upload_id);
        assert.equal(first.ok, true);
        assert.equal(replay.ok, true);
        assert.equal(fresh.ok, true);
        assert.equal(first.replayed, false);
        assert.equal(replay.replayed, true);
        assert.equal(fresh.replayed, false);
        assert.equal(first.draftId, replay.draftId);
        assert.notEqual(first.draftId, fresh.draftId);
        assert.deepEqual(first.summary, {new: 2, updated: 0, unchanged: 0, needs_review: 0});
        assert.deepEqual(fresh.summary, {new: 0, updated: 0, unchanged: 2, needs_review: 0});
        assert.equal(count, 3);
        process.stdout.write(JSON.stringify({first, replay, fresh}));
    """, {"origin": ORIGIN, "token": token, "payloads": [payload, payload, payloads["next"]], "replies": [
        {"status": response.status_code, "body": response.json()},
        {"status": replay.status_code, "body": replay.json()},
        {"status": fresh.status_code, "body": fresh.json()},
    ]})
    assert validated["first"]["reviewUrl"] == f"{ORIGIN}/"
    assert validated["fresh"]["reviewUrl"] == f"{ORIGIN}/"
    assert token not in json.dumps(validated)
    records = load_account_data(database, account_id)["records"]
    assert len(records) == 2
    assert sorted(row["amount_minor"] for row in records) == [1001, 123456]
    assert all(row["currency"] == "SEK" for row in records)
    by_reference = {row["reference"]: row for row in records}
    assert by_reference["00005021"]["payment_state"] == "scheduled"
    assert by_reference["00005022"]["payment_state"] == "unknown"
