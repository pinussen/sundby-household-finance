"""New provider DOM readers through the actual wire serializer, HTTP and forecast.

All financial data and HTML structures are independently invented. No signed-in
page or real household data is accessed by either runtime.
"""

import json
from pathlib import Path
import shutil
import subprocess
from uuid import uuid4

import pytest

from household_finance.import_service import load_account_data
from test_sync_web import DRAFTS, issue, login, send, sync_panel


@pytest.mark.parametrize("invoice_layout", ["table", "details"])
def test_provider_dom_http_and_forecast(sync_panel, invoice_layout):
    extension = Path(__file__).resolve().parents[1] / "extensions" / "edge"
    node = shutil.which("node")
    if node is None or not (extension / "node_modules" / "jsdom").is_dir():
        pytest.skip("Install extension Node/jsdom dependencies for the cross-runtime test")
    process = subprocess.run(
        [node, "--input-type=module", "-e", r"""
        import assert from 'node:assert/strict';
        import { readFile } from 'node:fs/promises';
        import { randomUUID } from 'node:crypto';
        import { JSDOM } from 'jsdom';
        import { validateReadResult } from './capture.js';
        import { prepareUpload } from './panel-sync.js';
        const script = await readFile('./provider-reader.js', 'utf8');
        function capture(html, origin) {
          const dom = new JSDOM('<!doctype html><html><body>' + html + '</body></html>', {
            url: origin + '/independently-invented-fixture', runScripts: 'outside-only',
          });
          try {
            const result = JSON.parse(JSON.stringify(dom.window.eval(script)));
            assert.equal(result.ok, true, JSON.stringify(result));
            assert.equal(validateReadResult(result).ok, true);
            return JSON.parse(prepareUpload(result.observation, randomUUID()));
          } finally { dom.window.close(); }
        }
        function table(heading, dateLabel, rows) {
          return '<main><h1>' + heading + '</h1><table><thead><tr><th>Mottagare</th><th>'
            + dateLabel + '</th><th>Belopp (SEK)</th><th>Status</th><th>OCR</th><th>Saldo</th></tr>'
            + '</thead><tbody>' + rows.map(row => '<tr>' + row.map(cell => '<td>' + cell + '</td>').join('')
              + '<td>SYNTHETIC_UNUSED_PRIVATE_MARKER</td></tr>').join('') + '</tbody></table></main>';
        }
        const kivraRow = ['Påhittad Klarbäck Service', '2036-10-07', '632,81', 'Hanterad', '000800301'];
        const nordeaRow = ['Påhittad Testkaj Nät', '2036-10-08', '421,27', 'Obetald', '000800302'];
        const detail = '<main><h1>Faktura</h1><dl><dt>Mottagare</dt><dd>Påhittad Klarbäck Service</dd>'
          + '<dt>Förfallodatum</dt><dd>2036-10-07</dd><dt>Belopp</dt><dd>632,81 SEK</dd>'
          + '<dt>Status</dt><dd>Hanterad</dd><dt>OCR</dt><dd>000800301</dd>'
          + '<dt>Kontoinnehavare</dt><dd>SYNTHETIC_UNUSED_PRIVATE_MARKER</dd></dl></main>';
        const kivra = process.argv[1] === 'details' ? detail : table('Fakturor', 'Förfallodatum', [kivraRow]);
        const nordea = table('Mottagna e-fakturor', 'Förfallodag', [nordeaRow]);
        const payments = table('Kommande uppdrag', 'Betalningsdatum',
          [kivraRow, nordeaRow].map(row => row.map((cell, index) => index === 3 ? 'Godkänd för betalning' : cell)));
        const payloads = {
          kivra: capture(kivra, 'https://inbox.kivra.com'),
          nordea: capture(nordea, 'https://netbank.nordea.se'),
          payments: capture(payments, 'https://netbank.nordea.se'),
          repeat: capture(payments, 'https://netbank.nordea.se'),
        };
        assert.ok(!JSON.stringify(payloads).includes('SYNTHETIC_UNUSED'));
        process.stdout.write(JSON.stringify(payloads));
        """, invoice_layout],
        cwd=extension, text=True, capture_output=True, timeout=30,
    )
    assert process.returncode == 0, process.stderr
    payloads = json.loads(process.stdout)
    client, sender, _, database, account_id = sync_panel
    headers = login(client)
    kivra_key = issue(client, headers, account_id, source="kivra")["token"]
    nordea_key = issue(client, headers, account_id, source="nordea", view_type="both",
                       source_account_alias="invented-nordea-account")["token"]
    wrong_source = send(sender, nordea_key, payloads["kivra"])
    assert wrong_source.status_code == 400
    assert wrong_source.json() == {"error": "SYNC_SOURCE_MISMATCH"}
    assert load_account_data(database, account_id)["records"] == []
    for source, key in (("kivra", kivra_key), ("nordea", nordea_key)):
        response = send(sender, key, payloads[source])
        assert response.status_code == 201, response.json()
        assert response.json()["summary"] == dict(new=1, updated=0, unchanged=0, needs_review=0)
    invoices = load_account_data(database, account_id)["records"]
    kivra_invoice = next(row for row in invoices if row["source"] == "kivra")
    assert kivra_invoice["payment_state"] == "unknown"
    assert kivra_invoice["evidence_kind"] == "issuer_document"
    assert kivra_invoice["status_original"] == "Hanterad"

    response = send(sender, nordea_key, payloads["payments"])
    assert response.status_code == 201, response.json()
    assert response.json()["summary"] == dict(new=2, updated=0, unchanged=0, needs_review=0)
    repeat = send(sender, nordea_key, payloads["repeat"])
    assert repeat.status_code == 201, repeat.json()
    assert repeat.json()["summary"] == dict(new=0, updated=0, unchanged=2, needs_review=0)
    repeated_invoice = send(sender, kivra_key, {**payloads["kivra"], "upload_id": str(uuid4())})
    assert repeated_invoice.status_code == 201, repeated_invoice.json()
    assert repeated_invoice.json()["summary"] == dict(new=0, updated=0, unchanged=1, needs_review=0)
    data = load_account_data(database, account_id)
    assert len(data["records"]) == 4
    payments = [row for row in data["records"] if row["record_type"] == "payment"]
    assert len(payments) == 2
    assert all(row["linked_invoice_id"] and row["payment_state"] == "scheduled" for row in payments)
    assert client.get(DRAFTS).json()["drafts"] == []
    overview = client.get("/api/overview", params={
        "account_id": account_id, "as_of": "2036-10-01", "days": 30,
    })
    assert overview.status_code == 200, overview.json()
    shown = overview.json()
    assert shown["payment_schedule"]["total_outgoing_minor"] == "105408"
    assert all(row["status"] == "scheduled" and row["action_required"] is False for row in shown["invoices"])
