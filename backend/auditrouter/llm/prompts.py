from __future__ import annotations

from ..presets import Preset


def match_system(preset: Preset, invoice_numbers: list[str]) -> str:
    """Stable system prompt for bulk matching. The invoice universe is the big,
    shared block — it gets a cache_control breakpoint (prompt caching)."""
    lines = "\n".join(invoice_numbers)
    line_types = ", ".join(f"{lt.label}" for lt in preset.line_types) or "any"
    return (
        f"You are a litigation-support analyst reconciling {preset.entities.vendor} "
        f"invoices against {preset.entities.payer} payments. Line types in this domain: {line_types}.\n"
        "Given one email (subject, body, attachment filenames), identify which invoice "
        "number(s) from the universe below the email concerns. Only return numbers that "
        "appear in the universe. Return an empty list if none apply.\n\n"
        f"INVOICE UNIVERSE ({len(invoice_numbers)} invoices):\n{lines}"
    )


def extraction_system(preset: Preset) -> str:
    return (
        f"You are auditing the billing chain for {preset.entities.vendor} invoices to "
        f"{preset.entities.payer}. You will see one invoice's full email thread with, for each "
        "message: a document_id, body text, and per-attachment metadata (attachment_id, "
        "filename, sheet names, headers per column letter, per-column sums).\n\n"
        "Produce the AUDIT CHAIN: the chronological versions of this invoice (v1=original, "
        "then each revision/rebuild/credit memo). For each slot, name the EXACT source: "
        "document_id, attachment_id, sheet, and either a column letter to sum or explicit "
        "cell references. If an amount only exists in email/PDF prose, give the verbatim "
        "quote and the amount as written. DO NOT compute totals yourself — the engine sums "
        "the cells you name with signed arithmetic (accounting parens are negatives; credit "
        "memos are negative slots)."
    )


def classify_system(preset: Preset) -> str:
    return (
        "Classify litigation evidence files for a billing dispute "
        f"({preset.entities.vendor} vs {preset.entities.payer}). Given a filename and a "
        "content excerpt, label it as exactly one of: original_invoice, audit, "
        "approved_final, credit_memo, supplement, receipt, timecard, other."
    )
