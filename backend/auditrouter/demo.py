"""python -m auditrouter.demo — full offline end-to-end run on the bundled
example corpus (example_file/: a fictional nurse-staffing dispute, Meridian
Healthcare Staffing vs. Westridge DHS) with the MockProvider — no API key
required. Ground truth lives in example_file/ground_truth/.
"""
from __future__ import annotations

import re
import sys

from .config import BACKEND_DIR, REPO_DIR
from .db import init_db, session_scope
from .models import ApiKey, Matter, Org, RouteDecision, Run
from .pipeline.orchestrator import execute_run, initial_stages
from .storage import storage
from .summary import build_recon_rows, build_summary

EXAMPLE_DIR = REPO_DIR / "example_file"
MAILBOX = EXAMPLE_DIR / "mailbox" / "meridian_inbox.mbox"
LEDGER = EXAMPLE_DIR / "ledger" / "WDHS_Warrant_Register_2021.xlsx"


def main() -> None:
    init_db()
    if not MAILBOX.exists():
        print(f"example corpus not found at {EXAMPLE_DIR} — see example_file/README.md")
        sys.exit(1)

    with session_scope() as db:
        org = db.query(Org).first()
        if org is None:
            org = Org(name="Dev Org")
            db.add(org)
            db.flush()
            db.add(ApiKey(org_id=org.id, token="dev", label="dev"))

        matter = Matter(org_id=org.id, name="Meridian v. WDHS (demo)", preset="nurse-staffing")
        db.add(matter)
        db.flush()
        matter_id = matter.id

        # 1) connect evidence — the mbox export, exactly as a user would upload it
        from .connectors.upload import upload_connector

        _, stats = upload_connector.ingest(
            db, matter_id, filename=MAILBOX.name, data=MAILBOX.read_bytes()
        )
        print(f"evidence connected: {stats['documents']} messages, {stats['attachments']} attachments")

        # 2) ledger + column mapping (what the wizard does)
        from .api.ledger import LedgerMapping, _read_table
        from .ids import new_id
        from .models import Ledger, LedgerEntry
        from .money import fmt, parse_amount

        data = LEDGER.read_bytes()
        columns, rows = _read_table(LEDGER.name, data)
        led = Ledger(matter_id=matter_id, filename=LEDGER.name,
                     raw_key=f"ledger/{new_id('raw')}/{LEDGER.name}", columns=columns)
        storage.put(matter_id, led.raw_key, data)
        db.add(led)
        db.flush()
        mapping = LedgerMapping(invoice_id="Invoice", amount_paid="Amount Paid",
                                paid_date="Paid Date")
        led.mapping = mapping.model_dump()
        col_index = {c: i for i, c in enumerate(columns)}
        imported = 0
        for i, row in enumerate(rows):
            number = row[col_index["Invoice"]].strip() if col_index["Invoice"] < len(row) else ""
            amount = parse_amount(row[col_index["Amount Paid"]]) if col_index["Amount Paid"] < len(row) else None
            if not number or not number.startswith("INV") or amount is None:
                continue
            db.add(LedgerEntry(
                matter_id=matter_id, ledger_id=led.id, invoice_number=number,
                amount_paid=fmt(amount),
                paid_date=(row[col_index["Paid Date"]] or None) if col_index["Paid Date"] < len(row) else None,
                third_party_amount=None,
                row_index=i, raw_row=dict(zip(columns, row)),
            ))
            imported += 1
        print(f"ledger mapped ({imported} rows)")

        # 3) invoice universe — discover from ledger + corpus
        from .models import Attachment, Document, Invoice
        from .presets import load_preset

        preset = load_preset("nurse-staffing")
        numbers = {e for (e,) in db.query(LedgerEntry.invoice_number).filter(
            LedgerEntry.matter_id == matter_id)}
        patterns = [re.compile(p) for p in preset.invoice_patterns]
        texts = []
        for doc in db.query(Document).filter(Document.matter_id == matter_id):
            texts += [doc.subject, doc.body_text]
        texts += [fn for (fn,) in db.query(Attachment.filename).filter(
            Attachment.matter_id == matter_id)]
        for text in texts:
            for p in patterns:
                for m in p.finditer(text or ""):
                    numbers.add(m.group(0).strip().upper())
        for n in sorted(numbers):
            db.add(Invoice(matter_id=matter_id, number=n))
        print(f"invoice universe: {len(numbers)} invoices")

        # 4) run the pipeline
        run = Run(matter_id=matter_id, stages=initial_stages())
        db.add(run)
        db.flush()
        run_id = run.id

    with session_scope() as db:
        execute_run(db, run_id)
        run = db.get(Run, run_id)
        print(f"\nrun status: {run.status}")
        for s in run.stages:
            print(f"  {s['status']:>9}  {s['label']}: {s['detail']}")
        if run.status != "succeeded":
            print(run.error)
            sys.exit(1)

        # routing log (the decision trail the run UI shows live)
        decisions = db.query(RouteDecision).filter(RouteDecision.run_id == run_id).all()
        by = {}
        for d in decisions:
            key = (d.importance, d.model)
            by[key] = by.get(key, 0) + 1
        print(f"\nrouting decisions: {len(decisions)} (provider: {decisions[0].provider if decisions else '-'})")
        for (importance, model), n in sorted(by.items()):
            print(f"  {n:>3}  {importance:<9} -> {model}")
        for d in decisions:
            if d.importance == "critical":
                print(f"  CRITICAL: {d.task} [{d.item}] — {d.reason}")

        matter = db.get(Matter, matter_id)
        summary = build_summary(db, matter)
        print(f"\nUNPAID — floor:        ${float(summary['headline']['floor_unpaid']['value']):>12,.2f}")
        print(f"UNPAID — verified:     ${float(summary['headline']['with_verification_unpaid']['value']):>12,.2f}")
        print(f"billed: ${float(summary['totals']['billed']['value']):,.2f}  "
              f"paid: ${float(summary['totals']['paid']['value']):,.2f}  "
              f"set aside: ${float(summary['totals']['duplicates_set_aside']['value']):,.2f}")
        print("\nreconciliation:")
        for r in build_recon_rows(db, matter):
            dup = f"  (duplicate of {r['duplicate_of']})" if r["duplicate_of"] else ""
            print(f"  {r['invoice']}: billed {r['billed']['value']:>9}  paid {r['paid']['value']:>9}  "
                  f"unpaid {r['unpaid']['value']:>9}  {r['verification']}{dup}")
        print("\nfindings:")
        for s in summary["sections"]:
            print(f"  {s['title']}: ${float(s['value']):,.2f} ({s['rows']} rows)")

        gt = EXAMPLE_DIR / "ground_truth" / "DISCREPANCIES.md"
        if gt.exists():
            print("\nground truth (example_file/ground_truth): floor $66,350.00 · "
                  "verified $72,430.00 · set aside $3,200.00")
        deliverables = storage.open_path(matter_id, "deliverables")
        print(f"\ndeliverables: {deliverables}")
        for p in sorted(deliverables.iterdir()):
            print(f"  {p.name} ({p.stat().st_size:,} bytes)")
        print(f"\nmatter id: {matter_id} — open http://127.0.0.1:3000/matters/{matter_id}/summary")


if __name__ == "__main__":
    main()
