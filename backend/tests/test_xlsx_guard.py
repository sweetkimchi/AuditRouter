import pytest

from auditrouter.render.master_xlsx import build_master_xlsx, verify_hyperlinks


def _rows():
    return [
        {"invoice": "INV-1", "billed": "100.00", "paid": "90.00", "unpaid": "10.00",
         "approved": "100.00", "verification": "MATCH", "duplicate_of": None,
         "chain_len": 2, "figure_path": "/matters/m/evidence/fig.recon.INV-1.billed"},
        {"invoice": "INV-2", "billed": "50.00", "paid": "0.00", "unpaid": "50.00",
         "approved": None, "verification": "NO_FILE", "duplicate_of": "INV-1",
         "chain_len": 1, "figure_path": "/matters/m/evidence/fig.recon.INV-2.billed"},
    ]


def test_master_xlsx_builds_and_keeps_hyperlinks():
    data = build_master_xlsx("Test", "http://x", _rows(),
                             [{"invoice": "INV-2", "duplicate_of": "INV-1", "amount": "50.00",
                               "matched_lines": 3, "figure_path": "/p"}])
    verify_hyperlinks(data, 3)  # 2 recon rows + 1 dup row


def test_guard_raises_on_dropped_links():
    data = build_master_xlsx("Test", "http://x", _rows(), [])
    with pytest.raises(RuntimeError, match="hyperlink-preservation guard"):
        verify_hyperlinks(data, 99)


def test_duplicate_rows_excluded_from_grand_total():
    from io import BytesIO

    from openpyxl import load_workbook

    data = build_master_xlsx("Test", "http://x", _rows(), [])
    wb = load_workbook(BytesIO(data))
    ws = wb["Reconciliation"]
    grand = [r for r in ws.iter_rows(values_only=True) if r[0] and "GRAND TOTAL" in str(r[0])][0]
    assert grand[1] == 100.0  # INV-2 (duplicate) not double-counted
