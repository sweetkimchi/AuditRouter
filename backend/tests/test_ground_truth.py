"""Ground-truth parity: run the bundled example corpus (example_file/) through
the full API and assert the engine reproduces the answer key in
example_file/ground_truth/ — headline, per-invoice rows, findings, and the
routing decision log.
"""
import csv
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

HEADERS = {"X-API-Key": "dev"}
EXAMPLE = Path(__file__).resolve().parent.parent.parent / "example_file"

pytestmark = pytest.mark.skipif(not EXAMPLE.exists(), reason="example_file corpus not present")


@pytest.fixture(scope="module")
def client(db_session):
    from auditrouter.devsetup import main as devsetup
    from auditrouter.main import app

    devsetup()
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="module")
def matter_id(client):
    r = client.post("/api/matters", json={"name": "Ground truth", "preset": "nurse-staffing"},
                    headers=HEADERS)
    mid = r.json()["id"]

    mbox = EXAMPLE / "mailbox" / "meridian_inbox.mbox"
    r = client.post(
        f"/api/matters/{mid}/evidence/upload",
        files={"file": (mbox.name, mbox.read_bytes(), "application/mbox")},
        headers=HEADERS,
    )
    assert r.status_code == 200, r.text
    assert r.json()["documents"] == 34

    ledger = EXAMPLE / "ledger" / "WDHS_Warrant_Register_2021.xlsx"
    r = client.post(
        f"/api/matters/{mid}/ledger/upload",
        files={"file": (ledger.name, ledger.read_bytes(), "application/octet-stream")},
        headers=HEADERS,
    )
    body = r.json()
    r = client.post(
        f"/api/matters/{mid}/ledger/{body['ledger_id']}/mapping",
        json={"invoice_id": "Invoice", "amount_paid": "Amount Paid", "paid_date": "Paid Date"},
        headers=HEADERS,
    )
    assert r.status_code == 200, r.text
    # 10 invoice rows + footer rows skipped with warnings, never silently
    assert r.json()["entries_imported"] >= 10

    r = client.post(f"/api/matters/{mid}/invoices", json={"discover": True}, headers=HEADERS)
    assert r.json()["invoices"] == 10

    r = client.post(f"/api/matters/{mid}/runs", json={}, headers=HEADERS)
    assert r.status_code == 200
    deadline = time.time() + 300
    while time.time() < deadline:
        run = client.get(f"/api/matters/{mid}/runs/latest", headers=HEADERS).json()
        if run["status"] in ("succeeded", "failed"):
            break
        time.sleep(0.5)
    assert run["status"] == "succeeded", run.get("error")
    return mid


def test_headline_matches_ground_truth(client, matter_id):
    summary = client.get(f"/api/matters/{matter_id}/summary", headers=HEADERS).json()
    assert summary["headline"]["floor_unpaid"]["value"] == "66350.00"
    assert summary["headline"]["with_verification_unpaid"]["value"] == "72430.00"
    assert summary["totals"]["duplicates_set_aside"]["value"] == "3200.00"
    assert summary["totals"]["paid"]["value"] == "500840.00"


def test_per_invoice_rows_match_reconciliation_key(client, matter_id):
    key_rows = {}
    with open(EXAMPLE / "ground_truth" / "reconciliation_key.csv") as f:
        for row in csv.DictReader(f):
            key_rows[row["invoice_id"]] = row
    rows = {r["invoice"]: r for r in
            client.get(f"/api/matters/{matter_id}/reconciliation", headers=HEADERS).json()["rows"]}
    assert set(rows) == set(key_rows)
    for number, expected in key_rows.items():
        got = rows[number]
        assert float(got["paid"]["value"]) == float(expected["paid_amount"]), number
        # 0431 is the disputed rebuild: the engine carries the accepted rebuilt
        # total and surfaces the removed $6,080 as a finding instead
        if number != "INV-2021-0431":
            assert float(got["billed"]["value"]) == float(expected["billed_total"]), number


def test_planted_findings_detected(client, matter_id):
    findings = {f["module"]: f for f in
                client.get(f"/api/matters/{matter_id}/findings", headers=HEADERS).json()}
    assert findings["third_party_kept"]["value"] == "12000.00"      # FEMA withheld
    assert findings["removed_between_rebuilds"]["value"] == "6080.00"
    assert findings["struck_receipts"]["value"] == "1150.00"
    assert findings["dedup"]["value"] == "3200.00"                   # noted duplicate line


def test_wow_exhibit_provenance(client, matter_id):
    """INV-2021-0447: approved then never paid — the figure must chain to the
    approval email quoting $48,200."""
    fig = client.get(
        f"/api/matters/{matter_id}/figures/fig.recon.INV-2021-0447.billed", headers=HEADERS
    ).json()
    assert fig["value"] == "48200.00"
    quotes = [s.get("quote") or "" for s in fig["chain"]]
    assert any("48,200" in q for q in quotes)


def test_routing_log(client, matter_id):
    run = client.get(f"/api/matters/{matter_id}/runs/latest", headers=HEADERS).json()
    assert run["routing"]["decisions"] > 0
    log = client.get(
        f"/api/matters/{matter_id}/runs/{run['id']}/routing", headers=HEADERS
    ).json()
    assert log["decisions"] and log["by_model"] and log["by_importance"]
    # bulk matching routed to the fast tier, extraction to the top tier
    assert log["by_importance"].get("bulk", 0) >= 30
    by_task = {d["task"] for d in log["decisions"]}
    assert {"match", "extract", "classify"} <= by_task
    # the scanned invoice + screenshots must be escalated to the critical tier
    critical = [d for d in log["decisions"] if d["importance"] == "critical"]
    assert any("0447" in d["item"] for d in critical)
    assert all(d["reason"] for d in log["decisions"])
    # the pre-run plan is part of the estimate
    assert any(p["task"] == "extract_scanned" and p["importance"] == "critical"
               for p in run["estimate"]["routing_plan"])
