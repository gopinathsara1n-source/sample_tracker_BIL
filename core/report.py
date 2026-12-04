"""Excel 'fix list' that the admin downloads after validating an upload."""
from __future__ import annotations

import io

import pandas as pd


def build_excel_report(result) -> bytes:
    df, rep = result.df, result.report
    attention = df[df["data_quality"] != "OK"].sort_values("source_row")
    cols = ["source_row", "po_no", "colour", "type", "dh", "customer", "supplier", "order_date",
            "status", "attention_reason"]
    summary = pd.DataFrame({"item": [k for k, v in rep.items() if not isinstance(v, dict)],
                            "value": [str(v) for v in rep.values() if not isinstance(v, dict)]})
    reasons = pd.DataFrame({"issue": list(rep["reason_counts"].keys()),
                            "rows": list(rep["reason_counts"].values())})
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        summary.to_excel(xw, sheet_name="Summary", index=False)
        reasons.to_excel(xw, sheet_name="Issue counts", index=False)
        att = attention[cols].copy()
        att["order_date"] = att["order_date"].dt.strftime("%d-%m-%Y")
        att.rename(columns={"source_row": "excel_row_in_orders_sheet"}).to_excel(xw, sheet_name="Orders to fix", index=False)
        result.dispatch_issues.rename(columns={"source_row": "excel_row_in_details_sheet"}) \
            .to_excel(xw, sheet_name="Details sheet issues", index=False)
        for ws in xw.book.worksheets:
            for col in ws.columns:
                ws.column_dimensions[col[0].column_letter].width = min(
                    60, max(10, max(len(str(c.value or "")) for c in col[:200]) + 2))
    return buf.getvalue()
