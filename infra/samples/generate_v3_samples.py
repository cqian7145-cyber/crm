"""Generate realistic B2B V3.0 sample fixtures:
- infra/samples/sample_catalog_2026.pdf (SP-400 & SP-600 specs, packaging, CE/UL/RoHS certifications)
- infra/samples/sample_tiered_pricing_2026.xlsx (multi-sheet tiered MOQ 100/500/1000 FOB & EXW pricing with merged cells)
- infra/samples/sample_expired_pricing_2024.xlsx (expired 2024 quote sheet for expired-quote guard tests)
"""

from __future__ import annotations

from pathlib import Path

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from fpdf import FPDF

SAMPLES_DIR = Path(__file__).resolve().parent


def generate_catalog_pdf(output_path: Path) -> Path:
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)

    # Page 1: Cover & SP-400 Commercial Solar Panel
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(0, 10, "SUNDIRECT EXPORT - 2026 B2B Commercial Solar Catalog", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 10)
    pdf.multi_cell(
        0,
        6,
        "Factory Direct Wholesale Specifications, Packaging & Compliance Certifications (CE / UL / RoHS / TUV). "
        "All wholesale shipments depart Shenzhen / Ningbo Port (FOB / EXW). Standard warranty: 25-year linear power output, 12-year product warranty.",
    )
    pdf.ln(4)

    pdf.set_font("Helvetica", "B", 13)
    pdf.cell(0, 8, "1. SKU SP-400 - 400W N-Type TOPCon Commercial Solar Panel", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 10)
    pdf.multi_cell(
        0,
        6,
        "- Model / SKU: SP-400\n"
        "- Rated Max Power (Pmax): 400W | Module Efficiency: 21.8%\n"
        "- Dimensions: 1722 x 1134 x 30 mm | Net Weight: 21.5 kg per panel\n"
        "- Packaging Info: 36 pcs / pallet, pallet gross weight 805 kg, 26 pallets (936 pcs) per 40HQ container\n"
        "- Certifications: CE, UL 61730, RoHS, IEC 61215, TUV Rheinland\n"
        "- Standard Lead Time: 12-15 business days for FOB Shenzhen orders; OEM private-label junction box supported at MOQ 500+ pcs.",
    )
    pdf.ln(4)

    # Page 2: SP-600 & Quality Compliance
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 13)
    pdf.cell(0, 8, "2. SKU SP-600 - 600W Bifacial Dual-Glass Utility Solar Panel", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 10)
    pdf.multi_cell(
        0,
        6,
        "- Model / SKU: SP-600\n"
        "- Rated Max Power (Pmax): 600W (Bifacial gain up to +25%) | Module Efficiency: 22.6%\n"
        "- Dimensions: 2278 x 1134 x 30 mm | Net Weight: 28.4 kg per panel\n"
        "- Packaging Info: 31 pcs / pallet, pallet gross weight 915 kg, 20 pallets (620 pcs) per 40HQ container\n"
        "- Certifications: CE, UL 61730, RoHS, TUV, ISO9001\n"
        "- Standard Lead Time: 15-20 business days for FOB Shenzhen / EXW Dongguan orders.",
    )
    pdf.ln(4)

    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 8, "3. Compliance & Sample Policy", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 10)
    pdf.multi_cell(
        0,
        6,
        "- Compliance Certificates (CE, UL 61730, RoHS) are provided in PDF with every commercial invoice and packing list.\n"
        "- Paid evaluation samples ship via DHL/FedEx air freight within 3-5 business days; sample fee is 100% credited on first container order.\n"
        "- Note: Ocean DDP freight rates fluctuate weekly by destination port and must be quoted manually by logistics before confirming.",
    )

    pdf.output(str(output_path))
    return output_path


def generate_tiered_pricing_xlsx(output_path: Path) -> Path:
    wb = openpyxl.Workbook()

    header_fill = PatternFill(start_color="1F2937", end_color="1F2937", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)

    # Sheet 1: Single-row multi-tier columns (FOB Shenzhen 2026)
    ws_fob = wb.active
    ws_fob.title = "FOB_2026"
    ws_fob.append(["SUNDIRECT EXPORT — 2026 Wholesale Tiered Price List (FOB Shenzhen, USD)"])
    ws_fob.merge_cells("A1:I1")

    fob_headers = [
        "SKU",
        "Product Name",
        "Category",
        "MOQ 100-499 (FOB USD)",
        "500-999 (FOB USD)",
        "1000+ (FOB USD)",
        "Lead Time",
        "Packaging",
        "Certifications",
    ]
    ws_fob.append(fob_headers)
    for col_idx in range(1, len(fob_headers) + 1):
        cell = ws_fob.cell(row=2, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center")

    ws_fob.append([
        "SP-400",
        "400W N-Type TOPCon Commercial Solar Panel",
        "Commercial Solar",
        92.00,
        86.50,
        79.00,
        "12-15 days",
        "36 pcs/pallet, 805kg gross, 936 pcs/40HQ",
        "CE, UL-61730, RoHS, TUV",
    ])
    ws_fob.append([
        "SP-600",
        "600W Bifacial Dual-Glass Solar Panel",
        "Utility Solar",
        128.00,
        121.00,
        112.00,
        "15-20 days",
        "31 pcs/pallet, 915kg gross, 620 pcs/40HQ",
        "CE, UL-61730, RoHS, TUV",
    ])

    # Sheet 2: Multi-row tiers with merged SKU/Product Name cells (EXW Dongguan 2026)
    ws_exw = wb.create_sheet(title="EXW_2026")
    exw_headers = [
        "SKU",
        "Product Name",
        "Category",
        "MOQ Range",
        "Unit Price (USD)",
        "Incoterm",
        "Lead Time",
        "Packaging",
        "Certifications",
    ]
    ws_exw.append(exw_headers)
    for col_idx in range(1, len(exw_headers) + 1):
        cell = ws_exw.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font

    exw_rows = [
        ["SP-400", "400W N-Type TOPCon Commercial Solar Panel", "Commercial Solar", "100-499", 88.00, "EXW", "10-14 days", "36 pcs/pallet, 805kg", "CE, UL-61730, RoHS"],
        ["SP-400", "400W N-Type TOPCon Commercial Solar Panel", "Commercial Solar", "500-999", 82.50, "EXW", "10-14 days", "36 pcs/pallet, 805kg", "CE, UL-61730, RoHS"],
        ["SP-400", "400W N-Type TOPCon Commercial Solar Panel", "Commercial Solar", "1000+", 75.50, "EXW", "12-16 days", "36 pcs/pallet, 805kg", "CE, UL-61730, RoHS"],
    ]
    for r in exw_rows:
        ws_exw.append(r)
    # Merge SKU, Product Name, Category across rows 2..4 to verify merged-cell handling
    ws_exw.merge_cells("A2:A4")
    ws_exw.merge_cells("B2:B4")
    ws_exw.merge_cells("C2:C4")

    wb.save(output_path)
    return output_path


def generate_expired_pricing_xlsx(output_path: Path) -> Path:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "FOB_2024_LEGACY"
    ws.append([
        "SKU",
        "Product Name",
        "Category",
        "MOQ 100-499 (FOB USD)",
        "500+ (FOB USD)",
        "Lead Time",
        "Certifications",
    ])
    ws.append([
        "SP-900",
        "900W Legacy Commercial Inverter Pack (2024 Rate)",
        "Legacy Inverter",
        410.00,
        375.00,
        "20-25 days",
        "CE, RoHS",
    ])
    wb.save(output_path)
    return output_path


def main() -> None:
    SAMPLES_DIR.mkdir(parents=True, exist_ok=True)
    p1 = generate_catalog_pdf(SAMPLES_DIR / "sample_catalog_2026.pdf")
    p2 = generate_tiered_pricing_xlsx(SAMPLES_DIR / "sample_tiered_pricing_2026.xlsx")
    p3 = generate_expired_pricing_xlsx(SAMPLES_DIR / "sample_expired_pricing_2024.xlsx")
    print(f"Generated V3.0 sample files:\n - {p1}\n - {p2}\n - {p3}")


if __name__ == "__main__":
    main()
