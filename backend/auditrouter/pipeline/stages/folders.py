"""Stage 5 — Per-invoice audit packet: MANIFEST (the chain, who/what/when, with
quoted evidence) + sources/ holding the raw bytes that fed each slot.
"""
from __future__ import annotations

import json

from ...models import Attachment, AuditSlot, Document, Invoice
from ...storage import storage
from ..orchestrator import StageContext


def run(ctx: StageContext) -> None:
    db = ctx.db
    invoices = db.query(Invoice).filter(Invoice.matter_id == ctx.matter.id).all()
    total = len(invoices) or 1
    for i, inv in enumerate(invoices, start=1):
        slots = (
            db.query(AuditSlot)
            .filter(AuditSlot.matter_id == ctx.matter.id, AuditSlot.invoice_id == inv.id)
            .order_by(AuditSlot.position)
            .all()
        )
        if not slots:
            continue
        manifest = {"invoice": inv.number, "chain": []}
        folder = f"invoices/{inv.number}"
        for slot in slots:
            entry = {
                "slot": f"v{slot.position}", "label": slot.label, "amount": slot.amount,
                "kind": slot.kind, "sheet": slot.sheet, "cells": slot.cells, "quote": slot.quote,
            }
            if slot.document_id:
                doc = db.get(Document, slot.document_id)
                if doc:
                    entry["email"] = {"subject": doc.subject, "from": doc.sender,
                                      "date": doc.date.isoformat() if doc.date else None}
                    storage.put(ctx.matter.id, f"{folder}/sources/{doc.id}.eml",
                                storage.get(ctx.matter.id, doc.raw_key))
            if slot.attachment_id:
                att = db.get(Attachment, slot.attachment_id)
                if att:
                    entry["file"] = att.filename
                    storage.put(ctx.matter.id, f"{folder}/sources/{att.filename}",
                                storage.get(ctx.matter.id, att.raw_key))
            manifest["chain"].append(entry)
        storage.put(ctx.matter.id, f"{folder}/MANIFEST.json",
                    json.dumps(manifest, indent=2).encode())
        if i % 5 == 0 or i == len(invoices):
            ctx.progress(i / total, f"{i}/{len(invoices)} folders")
    ctx.progress(1.0, f"{len(invoices)} folders built")
