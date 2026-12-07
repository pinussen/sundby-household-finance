"""Invented DOM through the actual JS wire format, HTTP and shared forecast."""

import json
from pathlib import Path
import shutil
import subprocess
from uuid import uuid4

import pytest

from household_finance.import_service import load_account_data
from test_sync_web import DRAFTS, issue, login, send, sync_panel


@pytest.mark.parametrize("key_mode", ["separate", "replace_with_shared"])
def test_upcoming_reader_http_and_forecast_link_without_double_counting(sync_panel, key_mode):
    extension = Path(__file__).resolve().parents[1] / "extensions" / "edge"
    node = shutil.which("node")
    if node is None or not (extension / "node_modules" / "jsdom").is_dir():
        pytest.skip("Install the extension's Node/jsdom dependencies for the cross-runtime test")

    # These strings are a wholly invented document, never a bank-page capture.
    # The URL provides a parsing context only; JSDOM performs no navigation.
    process = subprocess.run(
        [node, "--input-type=module", "-e", r"""
        import assert from 'node:assert/strict';
        import { readFile } from 'node:fs/promises';
        import { randomUUID } from 'node:crypto';
        import { JSDOM } from 'jsdom';
        import { validateReadResult } from './capture.js';
        import { prepareUpload } from './panel-sync.js';
        const reader = await readFile('./reader.js', 'utf8');
        function capture(html, path) {
          const dom = new JSDOM('<!doctype html><html><body>' + html + '</body></html>', {
            url: 'https://apps.seb.se' + path, runScripts: 'outside-only',
          });
          try {
            const read = JSON.parse(JSON.stringify(dom.window.eval(reader)));
            assert.equal(read.ok, true, JSON.stringify(read));
            assert.equal(validateReadResult(read).ok, true);
            return JSON.parse(prepareUpload(read.observation, randomUUID()));
          } finally { dom.window.close(); }
        }
        const invoices = '<table><thead><tr><th>Mottagare</th><th>Betaldatum</th><th>Belopp</th>'
          + '</tr></thead><tbody><tr><td>Exempel Norrsken El</td><td>2037-06-11</td><td>807,42</td></tr>'
          + '<tr><td>Exempel Provbladet</td><td>2037-06-12</td><td>321,09</td></tr></tbody></table>';
        const upcoming = '<main><h1>Kommande transaktioner</h1>'
          + '<div role="tablist"><button role="tab" id="domestic-tab" aria-selected="true" aria-controls="domestic-panel">Inrikes</button>'
          + '<button role="tab" id="foreign-tab" aria-selected="false" aria-controls="foreign-panel">Utrikes</button></div>'
          + '<section role="tabpanel" id="domestic-panel" aria-labelledby="domestic-tab">'
          + '<h2>SYNTHETIC_ACCOUNT_PRIVATE_MARKER</h2><p>SYNTHETIC_BALANCE_PRIVATE_MARKER</p>'
          + '<table><thead><tr><th>Datum</th><th>Text/mottagare</th><th>Belopp</th><th>Saldo</th><th>Mer</th></tr></thead><tbody>'
          + '<tr><td>2037-06-11</td><td>Exempel Norrsken El</td><td>−807,42</td><td>SYNTHETIC_RUNNING_BALANCE</td><td><button>Mer</button></td></tr>'
          + '<tr><td>2037-06-13</td><td>Exempel Kontotjänst</td><td>-27,85</td><td>SYNTHETIC_RUNNING_BALANCE</td><td><button>Mer</button></td></tr>'
          + '<tr><td>2037-06-14</td><td>Exempel Lånekostnad</td><td>−2 035,06</td><td>SYNTHETIC_RUNNING_BALANCE</td><td><button>Mer</button></td></tr>'
          + '<tr><td>2037-06-15</td><td>Exempel Inkomst</td><td>+4 444,44</td><td>SYNTHETIC_RUNNING_BALANCE</td><td><button>Mer</button></td></tr>'
          + '</tbody></table></section><section role="tabpanel" id="foreign-panel" hidden></section></main>';
        const detail = '<main><h2>Transaktioner</h2><table><thead><tr>'
          + ['Datum','Kontotext','Insättning','Uttag','Saldo'].map(x=>'<th>'+x+'</th>').join('')
          + '</tr></thead><tbody><tr><td colspan="5">Kommande transaktioner (3)</td></tr>'
          + [['2037-06-11','EXEMPEL NORRSKEN EL','-807,42'],['2037-06-13','Exempel Kontotjänst','-27,85'],
             ['2037-06-14','Exempel Lånekostnad','-2 035,06']].map(([date,name,amount])=>
               '<tr><td>'+date+'</td><td>'+name+'</td><td>0</td><td>'+amount+'</td><td>SYNTHETIC_BALANCE</td></tr>').join('')
          + '<tr><td colspan="5">Historik</td></tr></tbody></table></main>';
        const result = {
          invoices: capture(invoices, '/cps/payments/payment-initiation/'),
          payments: capture(upcoming, '/synthetic-upcoming-fixture'),
          repeat: capture(detail, '/synthetic-account-fixture'),
        };
        assert.equal(result.invoices.observation.schema_version, 'sundby-seb-read-v2');
        assert.equal(result.payments.observation.schema_version, 'sundby-seb-read-v3');
        assert.equal(result.payments.observation.records.length, 3);
        assert.equal(result.repeat.observation.evidence_scope,"seb_account_upcoming");
        assert.ok(result.payments.observation.warnings.includes('INCOMING_OR_ZERO_IGNORED'));
        assert.ok(!JSON.stringify(result).includes('SYNTHETIC_'));
        process.stdout.write(JSON.stringify(result));
        """],
        cwd=extension, text=True, capture_output=True, timeout=30,
    )
    assert process.returncode == 0, process.stderr
    payloads = json.loads(process.stdout)
    client, sender, _, database, account_id = sync_panel
    headers = login(client)
    issued = issue(client, headers, account_id)
    invoice_key = issued["token"]
    invoice_result = send(sender, invoice_key, payloads["invoices"])
    assert invoice_result.status_code == 201, invoice_result.json()
    assert invoice_result.json()["summary"] == dict(new=2, updated=0, unchanged=0, needs_review=0)

    wrong_key = send(sender, invoice_key, payloads["payments"])
    assert wrong_key.status_code == 400
    assert wrong_key.json() == {"error": "SYNC_VIEW_MISMATCH"}
    assert len(load_account_data(database, account_id)["records"]) == 2

    if key_mode == "replace_with_shared":
        base = "/api/extension-sync/capabilities"
        replacement = client.post(f"{base}/{issued['capability']['id']}/replace", headers=headers, json={
            "name": "Invented shared browser", "source_account_alias": "invented-upcoming-account",
        })
        assert replacement.status_code == 201, replacement.json()
        shared = replacement.json()
        recovered = client.post(f"{base}/{shared['capability']['id']}/reveal", headers=headers, json={})
        assert recovered.status_code == 200
        payment_key = recovered.json()["token"]
        assert payment_key == shared["token"] != invoice_key
        assert recovered.headers["cache-control"] == "no-store"
        assert send(sender, invoice_key, payloads["invoices"]).status_code == 401
        invoice_repeat = {**payloads["invoices"], "upload_id": str(uuid4())}
        same_invoices = send(sender, payment_key, invoice_repeat)
        assert same_invoices.status_code == 201, same_invoices.json()
        assert same_invoices.json()["summary"] == dict(new=0, updated=0, unchanged=2, needs_review=0)
        assert len(load_account_data(database, account_id)["records"]) == 2
    else:
        payment_key = issue(client, headers, account_id, view_type="payments",
                            source_account_alias="invented-upcoming-account")["token"]
    result = send(sender, payment_key, payloads["payments"])
    assert result.status_code == 201, result.json()
    assert result.json()["summary"] == dict(new=3, updated=0, unchanged=0, needs_review=0)
    exact = send(sender, payment_key, payloads["payments"])
    assert exact.status_code == 200 and exact.json()["replayed"] is True
    repeated = send(sender, payment_key, payloads["repeat"])
    assert repeated.status_code == 201, repeated.json()
    assert repeated.json()["summary"] == dict(new=0, updated=0, unchanged=3, needs_review=0)
    assert client.get(DRAFTS).json()["drafts"] == []

    data = load_account_data(database, account_id)
    assert len(data["records"]) == 5
    payments = [row for row in data["records"] if row["record_type"] == "payment"]
    assert len(payments) == 3
    assert sum(bool(row.get("linked_invoice_id")) for row in payments) == 1
    assert all(row["payment_state"] == "scheduled" and row["direction"] == "out" for row in payments)
    overview = client.get("/api/overview", params={
        "account_id": account_id, "as_of": "2037-06-01", "days": 30,
    })
    assert overview.status_code == 200, overview.json()
    shown = overview.json()
    matched = next(row for row in shown["invoices"] if row["counterparty"] == "Exempel Norrsken El")
    assert matched["status"] == "scheduled"
    assert matched["label"] == "Inlagd för betalning"
    assert matched["action_required"] is False
    assert shown["payment_schedule"]["total_outgoing_minor"] == "287033"
    assert shown["unassigned"]["payment_schedule"]["total_outgoing_minor"] == "32109"
    assert int(shown["payment_schedule"]["total_outgoing_minor"])+int(shown["unassigned"]["payment_schedule"]["total_outgoing_minor"]) == 319142
    assert [i["counterparty"] for i in shown["unassigned"]["invoices"]] == ["Exempel Provbladet"]
