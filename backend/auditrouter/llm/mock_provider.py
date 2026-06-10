"""Deterministic offline provider. Heuristics good enough to run the bundled
demo corpora end-to-end without an API key — NOT a substitute for the real
models on messy real-world corpora.

It consumes the same thread-context format the extract stage feeds the real
provider, so swapping providers changes nothing else. `model` params are
accepted (routing decisions are logged regardless of provider) but unused.
"""
from __future__ import annotations

import re

from ..presets import Preset
from .types import ExtractionPlan, FileClassification, MatchResult, PlanSlot
from .provider import LLMProvider

_MSG_RE = re.compile(r"^=== MESSAGE (?P<doc>\S+) ===$", re.M)
_ATT_RE = re.compile(r"^--- ATTACHMENT (?P<att>\S+): (?P<name>.+?) ---$", re.M)
_SHEET_RE = re.compile(r"^SHEET (?P<sheet>[^:]+): headers=\{(?P<headers>[^}]*)\}", re.M)

# prose-quoted totals (invoice PDFs and email bodies). Each pattern's group(1)
# is the amount; the full match is the verbatim quote the engine verifies
# against the named source before trusting the amount.
_QUOTE_PATTERNS = [
    re.compile(r"TOTAL DUE:\s*\$([\d,]+(?:\.\d{2})?)"),
    re.compile(r"Original Invoice Total:\s*\$([\d,]+(?:\.\d{2})?)", re.I),
    re.compile(r"in the amount of \$([\d,]+(?:\.\d{2})?)", re.I),
]


def invoice_variants(number: str) -> list[str]:
    """Short references for a canonical invoice number: 'INV-2021-0447' is also
    written 'INV-0447' in mail bodies. Variants resolve to the canonical number,
    they are never separate invoices."""
    variants = [number]
    parts = number.split("-")
    if len(parts) >= 3:
        variants.append(f"{parts[0]}-{parts[-1]}")
    return variants


class MockProvider(LLMProvider):
    name = "mock"

    def match_document(
        self, preset: Preset, invoice_numbers: list[str], subject: str, body: str,
        attachment_names: list[str], model: str | None = None,
    ) -> MatchResult:
        haystack = f"{subject}\n{body}\n{' '.join(attachment_names)}".lower()
        hits = [
            n for n in invoice_numbers
            if any(v.lower() in haystack for v in invoice_variants(n))
        ]
        return MatchResult(invoice_numbers=hits, confidence=0.9 if hits else 0.0,
                           rationale="substring match (mock)")

    def plan_extraction(self, preset: Preset, invoice_number: str, thread_context: str,
                        model: str | None = None) -> ExtractionPlan:
        slots: list[PlanSlot] = []
        amount_names = {c.lower() for c in preset.grand_total.amount_columns}
        adj_names = {c.lower() for c in preset.grand_total.adjustment_columns}
        variants = [v.lower() for v in invoice_variants(invoice_number)]

        msg_spans = list(_MSG_RE.finditer(thread_context))
        for i, m in enumerate(msg_spans):
            start = m.end()
            end = msg_spans[i + 1].start() if i + 1 < len(msg_spans) else len(thread_context)
            block = thread_context[start:end]
            doc_id = m.group("doc")
            made_slot_this_msg = False

            att_spans = list(_ATT_RE.finditer(block))
            for j, am in enumerate(att_spans):
                att_id, name = am.group("att"), am.group("name")
                lname = name.lower()
                if not any(v in lname for v in variants):
                    continue
                att_start = am.end()
                att_end = att_spans[j + 1].start() if j + 1 < len(att_spans) else len(block)
                att_block = block[att_start:att_end]

                label = "Credit memo" if "credit" in lname else (
                    "Rebuilt invoice" if re.search(r"rebuilt|revised|v2|v3|\dr\.", lname) else (
                        "Approved final" if re.search(r"approved|final", lname) else "Original invoice"
                    )
                )

                if lname.endswith(".xlsx"):
                    for sm in _SHEET_RE.finditer(att_block):
                        sheet = sm.group("sheet").strip()
                        headers = {}
                        for pair in sm.group("headers").split(","):
                            if ":" in pair:
                                k, v = pair.split(":", 1)
                                headers[k.strip()] = v.strip()
                        cols = [
                            letter for letter, header in headers.items()
                            if header.lower() in amount_names | adj_names
                        ]
                        if cols:
                            slots.append(PlanSlot(
                                label=label, document_id=doc_id, attachment_id=att_id,
                                sheet=sheet, columns=sorted(cols),
                            ))
                            made_slot_this_msg = True
                            break  # one sheet per attachment is enough for the mock
                elif lname.endswith(".pdf"):
                    # invoice PDF with a text layer: quote its printed total;
                    # the engine verifies the quote text exists in the source
                    for pattern in _QUOTE_PATTERNS[:1]:
                        qm = pattern.search(att_block)
                        if qm:
                            slots.append(PlanSlot(
                                label=f"{label} (PDF total)", document_id=doc_id,
                                attachment_id=att_id,
                                quote=qm.group(0),
                                quoted_amount=qm.group(1).replace(",", ""),
                            ))
                            made_slot_this_msg = True
                            break

            if not made_slot_this_msg:
                # no usable attachment in this message — look for prose-quoted
                # amounts in the body (approval emails, sibling references)
                body_block = block.split("--- ATTACHMENT")[0]
                for pattern in _QUOTE_PATTERNS[1:]:
                    qm = pattern.search(body_block)
                    if qm:
                        slots.append(PlanSlot(
                            label="Amount quoted in email", document_id=doc_id,
                            quote=qm.group(0),
                            quoted_amount=qm.group(1).replace(",", ""),
                        ))
                        break

        return ExtractionPlan(slots=slots, notes="mock heuristic plan")

    def classify_file(self, preset: Preset, filename: str, excerpt: str,
                      model: str | None = None) -> FileClassification:
        n = filename.lower()
        rules = [
            (r"approved|final", "approved_final"),
            (r"credit", "credit_memo"),
            (r"supp", "supplement"),
            (r"receipt", "receipt"),
            (r"timecard|tdr", "timecard"),
            (r"audit", "audit"),
            (r"inv", "original_invoice"),
        ]
        for pattern, label in rules:
            if re.search(pattern, n):
                return FileClassification(label=label, confidence=0.7)
        return FileClassification(label="other", confidence=0.5)
