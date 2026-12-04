"""
Fault-tolerant cleaning + validation for the sample tracker workbook.

Rules
-----
* A bad cell NEVER stops the run. Row-level problems become `attention_reason`.
* Problem rows stay in the output (data_quality = "NEED ATTENTION").
* Bad values are never converted into valid-looking ones: an unreadable date stays
  blank, a lead time that cannot be trusted stays blank.
* Only file-level problems (wrong sheet / required column missing) raise PipelineError;
  the admin page shows them as a message instead of publishing.
"""
from __future__ import annotations

import datetime as dt
import os
import re
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from . import config as C


class PipelineError(Exception):
    """File-level problem (cannot find sheet / required column)."""


# ----------------------------------------------------------------- primitives
def norm_col(c) -> str:
    return re.sub(r"\s+", " ", str(c).replace("\n", " ")).strip().lower()


def txt(v) -> str:
    """Any cell -> clean UPPER text. Never raises. 5.0 -> '5' (Excel numbers in text fields)."""
    try:
        if v is None:
            return ""
        if not isinstance(v, (list, tuple, dict)) and pd.isna(v):
            return ""
        if isinstance(v, (float, np.floating)) and float(v).is_integer():
            return str(int(v))
        if isinstance(v, (dt.datetime, pd.Timestamp)):
            return v.strftime("%d-%m-%Y")
        return re.sub(r"\s+", " ", str(v)).strip().upper()
    except Exception:
        return ""


def raw_text(v) -> str:
    """Original cell text for error messages."""
    try:
        if v is None or (not isinstance(v, str) and pd.isna(v)):
            return ""
        if isinstance(v, (dt.datetime, pd.Timestamp)):
            return v.strftime("%d-%m-%Y")
        return str(v).strip()
    except Exception:
        return ""


_BLANK_TOKENS = {"", "NAN", "NONE", "NA", "-", "--", "NULL"}
_DATE_FORMATS = ("%d.%m.%y", "%d.%m.%Y", "%d-%m-%Y", "%d-%m-%y", "%d/%m/%Y", "%d/%m/%y",
                 "%Y-%m-%d", "%Y-%m-%d %H:%M:%S", "%d-%b-%Y", "%d-%b-%y")


def _serial(x: float):
    if 20000 <= x <= 80000:  # Excel serial dates ~1954-2118
        return pd.Timestamp("1899-12-30") + pd.Timedelta(days=int(x)), "ok"
    return pd.NaT, "invalid"


def parse_date(v):
    """-> (Timestamp|NaT, 'ok'|'blank'|'invalid'). Never raises."""
    try:
        if v is None:
            return pd.NaT, "blank"
        if isinstance(v, str):
            s = v.strip()
            if s.upper() in _BLANK_TOKENS:
                return pd.NaT, "blank"
            for f in _DATE_FORMATS:
                try:
                    return pd.Timestamp(dt.datetime.strptime(s, f)), "ok"
                except ValueError:
                    pass
            if re.fullmatch(r"\d+(\.\d+)?", s):
                return _serial(float(s))
            return pd.NaT, "invalid"
        if isinstance(v, (pd.Timestamp, dt.datetime, dt.date, np.datetime64)):
            ts = pd.Timestamp(v)
            return (pd.NaT, "blank") if pd.isna(ts) else (ts.normalize(), "ok")
        if isinstance(v, (int, float, np.number)) and not isinstance(v, bool):
            if pd.isna(v):
                return pd.NaT, "blank"
            return _serial(float(v))
        return pd.NaT, "invalid"
    except Exception:
        return pd.NaT, "invalid"


def parse_date_series(s: pd.Series):
    cache, out, st = {}, [], []
    for v in s.tolist():
        k = (type(v).__name__, str(v))
        if k not in cache:
            cache[k] = parse_date(v)
        out.append(cache[k][0])
        st.append(cache[k][1])
    dates = pd.to_datetime(pd.Series(out, index=s.index), errors="coerce").astype("datetime64[ns]")
    return dates, pd.Series(st, index=s.index)


def parse_number(s: pd.Series):
    """-> (float Series, status Series 'ok'|'blank'|'invalid'). Never raises."""
    vals, st = [], []
    for v in s.tolist():
        try:
            if v is None or (not isinstance(v, str) and pd.isna(v)):
                vals.append(np.nan); st.append("blank"); continue
            if isinstance(v, (int, float, np.number)) and not isinstance(v, bool):
                vals.append(float(v)); st.append("ok"); continue
            t = str(v).strip().replace(",", "")
            if t.upper() in _BLANK_TOKENS:
                vals.append(np.nan); st.append("blank"); continue
            vals.append(float(t)); st.append("ok")
        except Exception:
            vals.append(np.nan); st.append("invalid")
    return pd.Series(vals, index=s.index, dtype="float64"), pd.Series(st, index=s.index)


class Reasons:
    """Collects several problems per row without index-alignment surprises."""

    def __init__(self, n: int):
        self.r = [[] for _ in range(n)]

    def add(self, mask, msg):
        for i in np.flatnonzero(np.asarray(mask, dtype=bool)):
            self.r[i].append(msg if isinstance(msg, str) else msg(i))

    def text(self) -> pd.Series:
        return pd.Series(["; ".join(x) for x in self.r], dtype="object")


# ----------------------------------------------------------------- reading
def find_header(raw: pd.DataFrame, anchor: str, ctx: str) -> int:
    for i in range(min(15, len(raw))):
        cells = {norm_col(x) for x in raw.iloc[i].tolist() if not pd.isna(x)}
        if anchor in cells:
            return i
    raise PipelineError(f"{ctx}: header row containing '{anchor}' not found in the first 15 rows.")


def _select(body: pd.DataFrame, spec: dict, required: set, ctx: str) -> dict:
    cols, out, missing = list(body.columns), {}, []
    for key, name in spec.items():
        idx = [i for i, c in enumerate(cols) if c == name]
        if idx:
            out[key] = body.iloc[:, idx[0]].reset_index(drop=True)
        elif key in required:
            missing.append(name)
        else:
            out[key] = pd.Series([np.nan] * len(body), dtype="object")
    if missing:
        raise PipelineError(f"{ctx}: required column(s) not found: {missing}.")
    return out


def read_raw_sheets(path: str):
    ext = os.path.splitext(path)[1].lower()
    engine = "pyxlsb" if ext == ".xlsb" else "openpyxl"
    try:
        xl = pd.ExcelFile(path, engine=engine)
    except ImportError as e:
        raise PipelineError(f"A library needed to read {ext} files is missing: {e}") from e
    except Exception as e:
        raise PipelineError(f"Could not open the workbook: {e}") from e
    names = list(xl.sheet_names)
    details = next((n for n in names if n.strip().lower() == "details"), None)
    orders = next((n for n in names if re.fullmatch(
        r"\s*\d{1,2}\s*[-./]\s*\d{1,2}\s*[-./]\s*\d{2,4}\s*\(.*\)\s*", n)), None)
    if orders is None and len(names) > 1:
        orders = names[1]
    if details is None and len(names) > 2:
        details = names[2]
    if orders is None or details is None:
        raise PipelineError(f"Could not identify the orders / Details sheets. Sheets found: {names}")
    return xl.parse(orders, header=None), xl.parse(details, header=None), orders, details


# ----------------------------------------------------------------- orders sheet
ORDER_SPEC = {"po": "prpo/po no", "dated": "dated", "type": "type", "pur": "pur/ jw", "thick": "thickness",
              "dh": "dh", "customer": "customer", "article": "article", "colour": "colours",
              "supplier": "supplier", "qty": "order qty (dcm)", "blr": "blr net del. (dcm)",
              "delhi": "delhi net del. (dcm)"}
ORDER_REQUIRED = {"po", "dated", "type", "dh", "customer", "colour", "supplier", "qty", "blr", "delhi"}


def clean_orders(raw: pd.DataFrame, today: pd.Timestamp):
    h = find_header(raw, "prpo/po no", "Orders sheet")
    body = raw.iloc[h + 1:].copy()
    body.columns = [norm_col(c) for c in raw.iloc[h].tolist()]
    src_rows = body.index.to_numpy() + 1                      # Excel row number
    c = _select(body, ORDER_SPEC, ORDER_REQUIRED, "Orders sheet")
    rows_read = len(body)

    df = pd.DataFrame({"source_row": src_rows})
    for k in ("po", "type", "pur", "thick", "dh", "customer", "article", "colour", "supplier"):
        df[k] = c[k].map(txt)
    df["dated_raw"] = c["dated"].map(raw_text)
    df["order_date"], df["date_stat"] = parse_date_series(c["dated"])
    for k in ("qty", "blr", "delhi"):
        df[k], df[k + "_stat"] = parse_number(c[k])
        df[k + "_raw"] = c[k].map(raw_text)

    blank = (df[["po", "type", "dh", "customer", "supplier", "colour", "article"]] == "").all(axis=1) \
        & (df["date_stat"] == "blank")
    blank_dropped = int(blank.sum())
    df = df[~blank]
    excl = df["type"].isin(C.EXCLUDED_TYPES)
    excluded_counts = {k: int(v) for k, v in df.loc[excl, "type"].value_counts().items()}
    df = df[~excl].reset_index(drop=True)
    n = len(df)
    R = Reasons(n)

    counted = df["type"].isin(C.SAMPLE_TYPES).to_numpy()
    t = df["type"].tolist()
    R.add(~counted & (df["type"] == "").to_numpy(), "TYPE is blank (row not counted in analysis)")
    R.add(~counted & (df["type"] != "").to_numpy(), lambda i: f"Unknown TYPE: '{t[i]}' (row not counted in analysis)")

    # --- dates
    dstat, od = df["date_stat"].to_numpy(), df["order_date"]
    raw_d = df["dated_raw"].tolist()
    R.add(counted & (dstat == "blank"), "Order date missing")
    R.add(counted & (dstat == "invalid"), lambda i: f"Order date invalid: '{raw_d[i]}'")
    future = counted & (od > today).fillna(False).to_numpy()
    old = counted & (od < pd.Timestamp("2000-01-01")).fillna(False).to_numpy()
    R.add(future, lambda i: f"Order date in the future: {od.iloc[i]:%d-%m-%Y}")
    R.add(old, lambda i: f"Order date implausible: {od.iloc[i]:%d-%m-%Y}")
    df.loc[future | old, "order_date"] = pd.NaT                # never keep a value we do not trust

    # --- text fields
    for col, label in (("po", "PO number"), ("colour", "Colour"), ("dh", "DH"),
                       ("customer", "Customer"), ("supplier", "Supplier")):
        R.add(counted & (df[col] == "").to_numpy(), f"{label} missing")
        vals = df[col].tolist()
        R.add(counted & df[col].str.startswith("#").to_numpy(),
              lambda i, v=vals, l=label: f"Excel error value in {l}: {v[i]}")
    dh = df["dh"]
    unknown_dh = counted & (dh != "").to_numpy() & ~dh.isin(list(C.DIVISION_MAP.keys())).to_numpy()
    dhv = dh.tolist()
    R.add(unknown_dh, lambda i: f"Unknown DH code: '{dhv[i]}'")
    df["division"] = dh.map(C.DIVISION_MAP).fillna("UNMAPPED")

    # --- numbers
    for k, label in (("qty", "Order qty"), ("blr", "BLR delivered qty"), ("delhi", "Delhi delivered qty")):
        raw_v = df[k + "_raw"].tolist()
        R.add(counted & (df[k + "_stat"] == "invalid").to_numpy(),
              lambda i, r=raw_v, l=label: f"{l} not numeric: '{r[i]}'")
        R.add(counted & (df[k] < 0).fillna(False).to_numpy(), f"{label} is negative")
    R.add(counted & ((df["qty_stat"] == "blank") | (df["qty"] == 0)).to_numpy(), "Order qty missing or zero")

    # --- status (baseline rule: any delivery in BLR/Delhi => completed)
    bad_del = ((df["blr_stat"] == "invalid") | (df["delhi_stat"] == "invalid")).to_numpy()
    delivered = df["blr"].fillna(0) + df["delhi"].fillna(0)
    status = np.where(bad_del, "Unknown", np.where(delivered > 0, "Completed", "WIP"))

    df["match_key"] = df["po"] + "|" + df["colour"]
    keyed = counted & (df["po"] != "").to_numpy() & (df["colour"] != "").to_numpy()
    cnt = df["match_key"].where(keyed).map(df.loc[keyed, "match_key"].value_counts())
    dup = keyed & (cnt.fillna(0) > 1).to_numpy()
    cntv = cnt.fillna(0).astype(int).tolist()
    R.add(dup, lambda i: f"Duplicate order key: PO+colour appears {cntv[i]} times")

    out = pd.DataFrame({
        "source_row": df["source_row"], "po_no": df["po"], "type": df["type"], "pur_jw": df["pur"],
        "thickness": df["thick"], "dh": df["dh"], "division": df["division"], "customer": df["customer"],
        "article": df["article"], "colour": df["colour"], "supplier": df["supplier"],
        "order_date": df["order_date"], "order_qty_dcm": df["qty"], "blr_del_dcm": df["blr"],
        "delhi_del_dcm": df["delhi"], "delivered_dcm": delivered, "status": status,
        "match_key": df["match_key"], "counted": counted,
    })
    stats = {"orders_rows_read": rows_read, "blank_rows_dropped": blank_dropped,
             "excluded_type_rows": excluded_counts}
    return out, R, stats


# ----------------------------------------------------------------- dispatch (Details) sheet
DISP_SPEC = {"order": "order numbers", "colour": "colour", "dcdate": "d.c date",
             "blr_pcs": "dis to bangalore pcs", "blr_dcm": "dis to bangalore dcm",
             "delhi_pcs": "dis to delhi pcs", "delhi_dcm": "dis to delhi dcm"}
DISP_REQUIRED = {"order", "colour", "dcdate", "blr_pcs", "delhi_pcs"}


def clean_dispatch(raw: pd.DataFrame, today: pd.Timestamp):
    h = find_header(raw, "order numbers", "Details sheet")
    body = raw.iloc[h + 1:].copy()
    body.columns = [norm_col(c) for c in raw.iloc[h].tolist()]
    src_rows = body.index.to_numpy() + 1
    c = _select(body, DISP_SPEC, DISP_REQUIRED, "Details sheet")
    rows_read = len(body)

    order = c["order"].map(txt)
    order = order.where(~order.isin(["NAN", "NONE"]), "")
    colour = c["colour"].map(txt)
    dts, dst = parse_date_series(c["dcdate"])
    nums = {k: parse_number(c[k]) for k in ("blr_pcs", "blr_dcm", "delhi_pcs", "delhi_dcm")}
    qty_stats = pd.concat([nums[k][1] for k in nums], axis=1)
    any_invalid = (qty_stats == "invalid").any(axis=1).to_numpy()
    delivered = pd.concat([nums[k][0].fillna(0) for k in nums], axis=1).gt(0).any(axis=1).to_numpy()
    blank_row = ((order == "") & (colour == "") & (dst == "blank")).to_numpy() \
        & (qty_stats == "blank").all(axis=1).to_numpy()

    keyok = ((order != "") & (colour != "")).to_numpy()
    d_blank, d_inv = (dst == "blank").to_numpy(), (dst == "invalid").to_numpy()
    d_future = (dts > today).fillna(False).to_numpy()
    d_old = (dts < pd.Timestamp("2000-01-01")).fillna(False).to_numpy()
    raw_dc = c["dcdate"].map(raw_text).tolist()

    R = Reasons(len(body))
    live = ~blank_row
    R.add(live & delivered & ~keyok, "Dispatch row has no order number / colour")
    R.add(live & delivered & d_blank, "D.C Date missing")
    R.add(live & delivered & d_inv, lambda i: f"D.C Date invalid: '{raw_dc[i]}'")
    R.add(live & delivered & (d_future | d_old), lambda i: f"D.C Date implausible: '{raw_dc[i]}'")
    R.add(live & any_invalid, "Dispatch quantity not numeric")

    reason = R.text()
    issues = pd.DataFrame({"source_row": src_rows, "order_no": order.to_numpy(), "colour": colour.to_numpy(),
                           "dc_date_raw": raw_dc, "reason": reason.to_numpy()})
    issues = issues[issues["reason"] != ""].reset_index(drop=True)

    date_ok = (dst == "ok").to_numpy() & ~d_future & ~d_old
    valid = live & delivered & keyok & date_ok
    keys = (order + "|" + colour)
    first = (pd.DataFrame({"key": keys[valid].to_numpy(), "d": dts[valid].to_numpy()})
             .groupby("key").agg(first_dispatch=("d", "min"), dispatch_rows=("d", "size")))
    bad_keys = set(keys[live & delivered & keyok & ~date_ok]) - set(first.index)
    stats = {"dispatch_rows_read": rows_read, "dispatch_delivered_rows": int((live & delivered).sum()),
             "dispatch_issue_rows": int(len(issues))}
    return first, bad_keys, issues, stats


# ----------------------------------------------------------------- join + finalise
def attach_dispatch(out: pd.DataFrame, R: Reasons, first: pd.DataFrame, bad_keys: set, today: pd.Timestamp):
    if len(first):
        fd = pd.to_datetime(out["match_key"].map(first["first_dispatch"])).astype("datetime64[ns]")
    else:
        fd = pd.Series(pd.NaT, index=out.index, dtype="datetime64[ns]")
    has_fd = fd.notna().to_numpy()
    cnt = out["counted"].to_numpy()
    comp = (out["status"] == "Completed").to_numpy()
    wip = (out["status"] == "WIP").to_numpy()
    in_bad = out["match_key"].isin(bad_keys).to_numpy()
    od = out["order_date"]

    R.add(cnt & comp & ~has_fd & ~in_bad, "Delivered in orders sheet but no dispatch found in Details")
    R.add(cnt & comp & ~has_fd & in_bad, "Delivered in orders sheet but dispatch date missing/invalid in Details")
    fdv = fd.tolist()
    R.add(cnt & wip & has_fd,
          lambda i: f"Dispatch found in Details ({fdv[i]:%d-%m-%Y}) but orders sheet shows no delivery")
    before = cnt & comp & has_fd & (fd < od).fillna(False).to_numpy()
    R.add(before, lambda i: f"Dispatch date earlier than order date ({fdv[i]:%d-%m-%Y})")

    out["first_dispatch_date"] = fd
    out["completion_date"] = fd.where(comp & cnt)
    lead = (out["completion_date"] - od).dt.days.astype("float64")
    lead[(lead < 0) | out["completion_date"].isna() | od.isna()] = np.nan   # never keep an untrustworthy lead time
    out["lead_days"] = lead
    out["attention_reason"] = R.text()
    out["data_quality"] = np.where(out["attention_reason"] == "", "OK", "NEED ATTENTION")
    return out[C.ALL_COLS]


@dataclass
class Result:
    df: pd.DataFrame
    dispatch_issues: pd.DataFrame
    report: dict = field(default_factory=dict)


def process_workbook(path: str, today: pd.Timestamp | None = None) -> Result:
    today = today if today is not None else pd.Timestamp.now(tz=C.TZ).tz_localize(None).normalize()
    orders_raw, details_raw, s1, s2 = read_raw_sheets(path)
    out, R, st1 = clean_orders(orders_raw, today)
    first, bad_keys, issues, st2 = clean_dispatch(details_raw, today)
    df = attach_dispatch(out, R, first, bad_keys, today)

    counted = df[df["counted"]]
    cats = pd.Series([r.split(":")[0].split(" (")[0] for x in df["attention_reason"]
                      for r in x.split("; ") if r], dtype="object")
    report = {
        "processed_at": pd.Timestamp.now(tz=C.TZ).isoformat(timespec="seconds"),
        "orders_sheet": s1, "details_sheet": s2, **st1, **st2,
        "rows_kept": int(len(df)), "counted_rows": int(len(counted)),
        "not_counted_rows": int(len(df) - len(counted)),
        "completed": int((counted["status"] == "Completed").sum()),
        "wip": int((counted["status"] == "WIP").sum()),
        "unknown_status": int((counted["status"] == "Unknown").sum()),
        "need_attention_rows": int((df["data_quality"] != "OK").sum()),
        "need_attention_pct": round(float((df["data_quality"] != "OK").mean()), 4) if len(df) else 0.0,
        "reason_counts": {k: int(v) for k, v in cats.value_counts().items()},
    }
    return Result(df=df, dispatch_issues=issues, report=report)
