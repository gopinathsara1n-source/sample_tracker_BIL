"""All numbers shown on the dashboard are computed here (pure pandas, no Streamlit)."""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import config as C


def today_ist() -> pd.Timestamp:
    return pd.Timestamp.now(tz=C.TZ).tz_localize(None).normalize()


def enrich(df: pd.DataFrame, today: pd.Timestamp | None = None) -> pd.DataFrame:
    """Adds columns that depend on 'today' (WIP age) or on dates (months, buckets)."""
    today = today if today is not None else today_ist()
    d = df.copy()
    od = d["order_date"]
    age = (today - od).dt.days.astype("float64")
    is_wip = d["status"].eq("WIP") & od.notna()
    d["age_days"] = age.where(is_wip)
    bucket = pd.Series(np.nan, index=d.index, dtype="object")
    for lo, hi, label in C.AGE_BUCKETS:
        bucket[is_wip & (age >= lo) & (age <= hi)] = label
    d["age_bucket"] = bucket
    d["order_month"] = od.dt.to_period("M").dt.to_timestamp()
    d["completion_month"] = d["completion_date"].dt.to_period("M").dt.to_timestamp()
    return d


def scope(df: pd.DataFrame, exclude_attention: bool = False) -> pd.DataFrame:
    d = df[df["counted"]]
    if exclude_attention:
        d = d[d["data_quality"] == "OK"]
    return d


def _span_months(s: pd.Series) -> int:
    s = s.dropna()
    if s.empty:
        return 0
    return (s.max().year - s.min().year) * 12 + s.max().month - s.min().month + 1


def kpis(d: pd.DataFrame, thr: int = C.WIP_ALERT_DAYS) -> dict:
    completed = d[d["status"] == "Completed"]
    wip = d[d["status"] == "WIP"]
    lead = completed["lead_days"].dropna()
    om, cm = _span_months(d["order_month"]), _span_months(completed["completion_month"])
    placed_dated = int(d["order_month"].notna().sum())
    deliv_dated = int(completed["completion_month"].notna().sum())
    return {
        "total": int(len(d)),
        "delivered": int(len(completed)),
        "wip": int(len(wip)),
        "wip_over": int((wip["age_days"] > thr).sum()),
        "avg_lead_completed": float(lead.mean()) if len(lead) else np.nan,
        "median_lead_completed": float(lead.median()) if len(lead) else np.nan,
        "avg_age_wip": float(wip["age_days"].mean()) if wip["age_days"].notna().any() else np.nan,
        "monthly_avg_ordered": placed_dated / om if om else np.nan,
        "monthly_avg_delivered": deliv_dated / cm if cm else np.nan,
        "on_time_pct": float((lead <= thr).mean() * 100) if len(lead) else np.nan,
        "delivered_pct": float(len(completed) / len(d) * 100) if len(d) else np.nan,
        "order_qty": float(d["order_qty_dcm"].sum()),
        "delivered_qty": float(d["delivered_dcm"].sum()),
        "need_attention": int((d["data_quality"] != "OK").sum()),
    }


def entity_summary(d: pd.DataFrame, dim: str, thr: int = C.WIP_ALERT_DAYS) -> pd.DataFrame:
    if d.empty:
        return pd.DataFrame(columns=[dim, "Placed", "Delivered", "WIP", "WIP > thr", "Avg lead days",
                                     "Median lead days", "Avg WIP age", "On-time %", "Delivered %"])
    g = d.groupby(dim, dropna=False)
    comp = d[d["status"] == "Completed"]
    wip = d[d["status"] == "WIP"]
    out = pd.DataFrame({
        "Placed": g.size(),
        "Delivered": comp.groupby(dim).size(),
        "WIP": wip.groupby(dim).size(),
        "WIP > thr": wip[wip["age_days"] > thr].groupby(dim).size(),
        "Avg lead days": comp.groupby(dim)["lead_days"].mean(),
        "Median lead days": comp.groupby(dim)["lead_days"].median(),
        "Avg WIP age": wip.groupby(dim)["age_days"].mean(),
        "On-time %": comp.assign(_ok=comp["lead_days"] <= thr).loc[comp["lead_days"].notna()]
        .groupby(dim)["_ok"].mean() * 100,
        "Order qty (DCM)": g["order_qty_dcm"].sum(),
        "Delivered qty (DCM)": g["delivered_dcm"].sum(),
    })
    for c in ("Delivered", "WIP", "WIP > thr"):
        out[c] = out[c].fillna(0).astype(int)
    out["Delivered %"] = out["Delivered"] / out["Placed"] * 100
    out = out.reset_index().rename(columns={"WIP > thr": f"WIP > {thr}d"})
    return out.sort_values("Placed", ascending=False).reset_index(drop=True)


def monthly_lead(d: pd.DataFrame, by: str = "completion_month", dim: str | None = None) -> pd.DataFrame:
    c = d[(d["status"] == "Completed") & d["lead_days"].notna() & d[by].notna()]
    keys = [by] + ([dim] if dim else [])
    out = c.groupby(keys).agg(avg_lead=("lead_days", "mean"), orders=("lead_days", "size")).reset_index()
    return out.rename(columns={by: "month"})


def monthly_flow(d: pd.DataFrame) -> pd.DataFrame:
    placed = d.groupby("order_month").size().rename("Placed")
    delivered = d[d["status"] == "Completed"].groupby("completion_month").size().rename("Delivered")
    out = pd.concat([placed, delivered], axis=1).fillna(0).astype(int)
    out.index.name = "month"
    return out.reset_index().sort_values("month")


def backlog_by_month(d: pd.DataFrame, today: pd.Timestamp | None = None) -> pd.DataFrame:
    """Orders open (not yet completed) at each month end. Completed rows with no usable
    completion date are skipped so they do not look 'open forever'."""
    today = today if today is not None else today_ist()
    x = d[d["order_date"].notna() & ~((d["status"] == "Completed") & d["completion_date"].isna())
          & (d["status"] != "Unknown")]
    if x.empty:
        return pd.DataFrame(columns=["month", "Open at month end"])
    months = pd.period_range(x["order_date"].min(), today, freq="M")
    rows = []
    for m in months:
        end = min(m.to_timestamp(how="end").normalize(), today)
        placed = x["order_date"] <= end
        closed = x["completion_date"].notna() & (x["completion_date"] <= end)
        rows.append((m.to_timestamp(), int((placed & ~closed).sum())))
    return pd.DataFrame(rows, columns=["month", "Open at month end"])


def cohort_completion(d: pd.DataFrame) -> pd.DataFrame:
    g = d[d["order_month"].notna()].groupby("order_month")
    out = pd.DataFrame({"Placed": g.size(), "Delivered": g.apply(lambda x: int((x["status"] == "Completed").sum()))})
    out["Delivered %"] = out["Delivered"] / out["Placed"] * 100
    return out.reset_index().rename(columns={"order_month": "month"})


def lead_buckets(d: pd.DataFrame) -> pd.DataFrame:
    lead = d.loc[(d["status"] == "Completed") & d["lead_days"].notna(), "lead_days"]
    bins = [-1, 7, 12, 20, 30, 60, 10**6]
    labels = ["0-7", "8-12", "13-20", "21-30", "31-60", "60+"]
    cut = pd.cut(lead, bins=bins, labels=labels)
    return cut.value_counts().reindex(labels).rename_axis("Lead days").reset_index(name="Orders")


def critical_wip(d: pd.DataFrame, thr: int = C.WIP_ALERT_DAYS) -> pd.DataFrame:
    w = d[(d["status"] == "WIP") & (d["age_days"] > thr)]
    return w.sort_values("age_days", ascending=False)
