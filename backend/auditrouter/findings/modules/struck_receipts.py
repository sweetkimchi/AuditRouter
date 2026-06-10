from __future__ import annotations

import re
from decimal import Decimal

from ...evidence.figures import ledger_step
from ...money import fmt, parse_amount
from ..base import FindingModule, FindingResult

# The payer's own ledger notes admitting receipt disallowances, e.g.
# "Lodging reduced $1,150 (2 receipts disallowed as illegible)".
_REDUCED_RE = re.compile(r"reduced\s+\$([\d,]+(?:\.\d{2})?)", re.I)
_STRUCK_KEYWORDS = re.compile(r"disallow|illegible|struck|lined.through|stricken", re.I)


class StruckReceiptsModule(FindingModule):
    """Receipt-backed amounts the payer cut and admitted cutting in its own
    ledger notes. The invoice was 'paid in full' against the reduced figure,
    so the cut never shows up as per-invoice unpaid — it is a floor adjustment
    proven by the payer's own register."""
    key = "struck_receipts"

    def evaluate(self, ctx, ledger_by_invoice, duplicate_of) -> FindingResult:
        total = Decimal("0")
        rows, chain = [], []
        for number, entries in sorted(ledger_by_invoice.items()):
            for e in entries:
                note = " ".join(str(v) for v in (e.raw_row or {}).values())
                m = _REDUCED_RE.search(note)
                if not m or not _STRUCK_KEYWORDS.search(note):
                    continue
                amount = parse_amount(m.group(1))
                if amount is None or amount <= 0:
                    continue
                total += amount
                rows.append({
                    "invoice": number, "amount": fmt(amount),
                    "payer_note": note[:200].strip(),
                    "figure": f"fig.recon.{number}.paid",
                })
                chain.append(ledger_step(e))
        return FindingResult(
            value=fmt(total), rows=rows, chain=chain[:20],
            floor_adj=fmt(total),  # high-confidence: the payer's own note admits the cut
        )
