"""Full self-serve journey through the REST API with the MockProvider:
matter → evidence upload → ledger + mapping → invoice discovery → run →
summary/reconciliation/figures → export (dev-bypassed payment).
"""
import time

import pytest
from fastapi.testclient import TestClient

HEADERS = {"X-API-Key": "dev"}


@pytest.fixture(scope="module")
def client(corpus_dir, db_session):
    from auditrouter.devsetup import main as devsetup
    from auditrouter.main import app

    devsetup()
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="module")
def matter_id(client, corpus_dir):
    r = client.post("/api/matters", json={"name": "API e2e", "preset": "nurse-staffing"}, headers=HEADERS)
    assert r.status_code == 201, r.text
    mid = r.json()["id"]

    for path in sorted(corpus_dir.glob("*.eml")):
        r = client.post(
            f"/api/matters/{mid}/evidence/upload",
            files={"file": (path.name, path.read_bytes(), "message/rfc822")},
            headers=HEADERS,
        )
        assert r.status_code == 200, r.text

    ledger = corpus_dir / "warrant_register.csv"
    r = client.post(
        f"/api/matters/{mid}/ledger/upload",
        files={"file": (ledger.name, ledger.read_bytes(), "text/csv")},
        headers=HEADERS,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert "Invoice No" in body["columns"] and len(body["preview"]) == 4

    r = client.post(
        f"/api/matters/{mid}/ledger/{body['ledger_id']}/mapping",
        json={"invoice_id": "Invoice No", "amount_paid": "Warrant Amt",
              "paid_date": "Paid Date", "third_party_amount": "FEMA Amt"},
        headers=HEADERS,
    )
    assert r.status_code == 200 and r.json()["entries_imported"] == 4

    r = client.post(f"/api/matters/{mid}/invoices", json={"discover": True}, headers=HEADERS)
    assert r.status_code == 200 and r.json()["invoices"] == 6
    return mid


def _wait_for_run(client, mid, timeout=120):
    deadline = time.time() + timeout
    while time.time() < deadline:
        r = client.get(f"/api/matters/{mid}/runs/latest", headers=HEADERS)
        run = r.json()
        if run["status"] in ("succeeded", "failed"):
            return run
        time.sleep(0.5)
    raise TimeoutError("run did not finish")


def test_estimate_then_run(client, matter_id):
    r = client.post(f"/api/matters/{matter_id}/runs", json={"estimate_only": True}, headers=HEADERS)
    assert r.status_code == 200
    assert r.json()["estimate"]["documents"] == 10

    r = client.post(f"/api/matters/{matter_id}/runs", json={}, headers=HEADERS)
    assert r.status_code == 200
    run = _wait_for_run(client, matter_id)
    assert run["status"] == "succeeded", run.get("error")
    assert all(s["status"] == "succeeded" for s in run["stages"])
    assert run["coverage"]["unmatched_documents"] == 1


def test_summary_and_reconciliation(client, matter_id):
    summary = client.get(f"/api/matters/{matter_id}/summary", headers=HEADERS).json()
    assert summary["headline"]["floor_unpaid"]["value"] == "8000.00"
    assert summary["headline"]["with_verification_unpaid"]["value"] == "8750.00"
    assert summary["totals"]["duplicates_set_aside"]["value"] == "10000.00"
    assert any(m["module"] == "trapped_costs"
               for m in summary["coverage"]["modules_not_evaluated"])

    rows = {r["invoice"]: r for r in
            client.get(f"/api/matters/{matter_id}/reconciliation", headers=HEADERS).json()["rows"]}
    assert rows["INV-2021-1001"]["verification"] == "MATCH"
    assert rows["INV-2021-1001"]["unpaid"]["value"] == "500.00"
    assert rows["INV-2021-1002"]["verification"] == "DIFFER"
    assert rows["INV-2021-1003"]["duplicate_of"] == "INV-2021-1001"
    assert rows["INV-2021-1005"]["verification"] == "NO_FILE"


def test_figure_provenance_chain(client, matter_id):
    fig = client.get(
        f"/api/matters/{matter_id}/figures/fig.recon.INV-2021-1001.billed", headers=HEADERS
    ).json()
    assert fig["value"] == "9500.00"
    slots = [s for s in fig["chain"] if s["type"] == "slot"]
    assert slots and slots[-1]["cells"], "chain must name the exact summed cells"

    # drill all the way down: figure -> attachment grid with those cells
    att_id = slots[-1]["attachment_id"]
    grid = client.get(
        f"/api/matters/{matter_id}/attachments/{att_id}/grid",
        params={"sheet": slots[-1]["sheet"]}, headers=HEADERS,
    ).json()
    assert grid["sheet"] == slots[-1]["sheet"] and len(grid["grid"]) > 1

    # paid chain ends in the ledger
    fig = client.get(
        f"/api/matters/{matter_id}/figures/fig.recon.INV-2021-1006.paid", headers=HEADERS
    ).json()
    assert fig["chain"][0]["type"] == "ledger_row"
    ledger_grid = client.get(f"/api/matters/{matter_id}/ledger/grid", headers=HEADERS).json()
    assert ledger_grid["grid"][0][0] == "Invoice No"


def test_email_evidence_renders(client, matter_id):
    fig = client.get(
        f"/api/matters/{matter_id}/figures/fig.recon.INV-2021-1005.billed", headers=HEADERS
    ).json()
    email_steps = [s for s in fig["chain"] if s["type"] == "email"]
    assert email_steps and "Original Invoice Total" in (email_steps[0].get("quote") or "")
    doc = client.get(
        f"/api/matters/{matter_id}/documents/{email_steps[0]['document_id']}", headers=HEADERS
    ).json()
    assert "Original Invoice Total: $3,200.00" in doc["body_text"]


def test_export_with_dev_bypass(client, matter_id):
    r = client.post(f"/api/matters/{matter_id}/exports", headers=HEADERS)
    assert r.status_code == 200, r.text
    files = {f["name"] for f in r.json()["files"]}
    assert {"master.xlsx", "MASTER_SUMMARY.pdf"} <= files
    first = r.json()["files"][0]
    download = client.get(first["url"], headers=HEADERS)
    assert download.status_code == 200 and len(download.content) > 1000


def test_tenant_isolation(client, matter_id):
    r = client.get(f"/api/matters/{matter_id}", headers={"X-API-Key": "nope"})
    assert r.status_code == 401
    r = client.get("/api/matters/mat_doesnotexist", headers=HEADERS)
    assert r.status_code == 404
