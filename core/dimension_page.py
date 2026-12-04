"""One analysis page, reused for DH / Customer / Supplier."""
from __future__ import annotations

import pandas as pd
import plotly.express as px
import streamlit as st

from . import config as C
from . import metrics as M
from . import ui

LABELS = {"dh": "DH", "customer": "Customer", "supplier": "Supplier"}


def render(dim: str, breakdowns: list[str]):
    label = LABELS[dim]
    d_all, meta = ui.get_data()
    base = ui.scoped(d_all)
    thr = ui.threshold()
    ui.header(f"{label}-wise analysis", meta)
    if base.empty:
        st.warning("No rows to show with the current settings.")
        st.stop()

    # ------------------------------------------------------------ filters
    with st.expander("Filters", expanded=True):
        c1, c2, c3, c4 = st.columns([2, 2, 2, 2])
        options = base[dim].value_counts().index.tolist()
        sel = c1.multiselect(label, options, key=f"{dim}_sel", placeholder=f"All ({len(options)})")
        types = c2.multiselect("Type", sorted(base["type"].unique()), key=f"{dim}_types", placeholder="All types")
        dates = base["order_date"].dropna()
        rng = None
        if not dates.empty:
            lo, hi = dates.min().date(), dates.max().date()
            rng = c3.date_input("Order date range", value=(lo, hi), min_value=lo, max_value=hi, key=f"{dim}_rng")
        basis_label = c4.radio("Monthly trend by", ["Completion month", "Order month"], horizontal=True,
                               key=f"{dim}_basis",
                               help="Completion month = when work was delivered. Order month = when the sample was "
                                    "placed (recent months then only include fast orders).")
    by = "completion_month" if basis_label == "Completion month" else "order_month"

    f = base
    if sel:
        f = f[f[dim].isin(sel)]
    if types:
        f = f[f["type"].isin(types)]
    if rng is not None and isinstance(rng, (tuple, list)) and len(rng) == 2 and (rng[0], rng[1]) != (lo, hi):
        f = f[(f["order_date"] >= pd.Timestamp(rng[0])) & (f["order_date"] <= pd.Timestamp(rng[1]))]
    if f.empty:
        st.warning("No samples match these filters.")
        st.stop()

    # ------------------------------------------------------------ key metrics
    k = M.kpis(f, thr)
    ui.kpi_row([
        ("Placed", f"{k['total']:,}"),
        ("Delivered", f"{k['delivered']:,}", f"{ui.fnum(k['delivered_pct'])}% of placed"),
        ("In WIP", f"{k['wip']:,}"),
        (f"WIP > {thr} days", f"{k['wip_over']:,}"),
        ("Avg lead days", ui.fnum(k["avg_lead_completed"]), "Completed samples: order date to first dispatch"),
    ])
    ui.kpi_row([
        (f"On time (<= {thr} d)", ui.fnum(k["on_time_pct"], 1, "%")),
        ("Median lead days", ui.fnum(k["median_lead_completed"])),
        ("Avg age of WIP", ui.fnum(k["avg_age_wip"]), "Days since order, WIP only"),
        ("Order qty (DCM)", ui.fnum(k["order_qty"], 0)),
        ("Delivered qty (DCM)", ui.fnum(k["delivered_qty"], 0)),
    ])
    st.caption(f"{f['order_date'].isna().sum():,} samples have no valid order date and are left out of the monthly charts.")

    summary = M.entity_summary(f, dim, thr)
    wipcol = f"WIP > {thr}d"
    t1, t2, t3, t4, t5 = st.tabs(["Summary", "Monthly trend", "Breakdown", "WIP ageing", "Table"])

    # ------------------------------------------------------------ summary
    with t1:
        a, b = st.columns(2)
        topn = a.slider(f"Show top N {label.lower()}s (by samples placed)", 3, 40, min(15, max(3, len(summary))), key=f"{dim}_topn")
        min_n = b.number_input("Min. delivered samples for the lead-day chart", 1, 500, 3, key=f"{dim}_minn")
        top = summary.head(topn)
        c1, c2 = st.columns(2)
        with c1:
            m = top.melt(dim, ["Delivered", "WIP"], var_name="Status", value_name="Samples")
            fig = px.bar(m, x="Samples", y=dim, color="Status", orientation="h", color_discrete_map=ui.COLORS,
                         title=f"Samples placed by {label.lower()}", barmode="stack")
            fig.update_yaxes(categoryorder="total ascending", title=None)
            ui.show_chart(fig, height=max(360, 26 * len(top) + 120))
        with c2:
            lead = summary[(summary["Delivered"] >= min_n)].dropna(subset=["Avg lead days"]).head(topn)
            if lead.empty:
                st.info("Not enough completed samples for this chart.")
            else:
                fig = px.bar(lead, x="Avg lead days", y=dim, orientation="h", text_auto=".1f",
                             title="Average lead days (completed)", color_discrete_sequence=[ui.COLORS["Placed"]])
                fig.add_vline(x=thr, line_dash="dash", line_color="#C62828", annotation_text=f"{thr} d")
                fig.update_yaxes(categoryorder="total ascending", title=None)
                ui.show_chart(fig, height=max(360, 26 * len(lead) + 120))

    # ------------------------------------------------------------ monthly trend
    with t2:
        overall = M.monthly_lead(f, by)
        c1, c2 = st.columns(2)
        with c1:
            if overall.empty:
                st.info("No completed samples with valid dates.")
            else:
                overall = overall.sort_values("month")
                overall["3-month average"] = overall["avg_lead"].rolling(3, min_periods=1).mean()
                fig = px.line(overall, x="month", y="avg_lead", markers=True, title=f"Average lead days by {basis_label.lower()}",
                              labels={"avg_lead": "Avg lead days", "month": ""})
                fig.add_scatter(x=overall["month"], y=overall["3-month average"], mode="lines", name="3-month avg",
                                line=dict(dash="dot"))
                fig.add_hline(y=thr, line_dash="dash", line_color="#C62828", annotation_text=f"{thr} d")
                fig.update_xaxes(dtick="M1", tickformat="%b %Y")
                ui.show_chart(fig)
        with c2:
            flow = M.monthly_flow(f).melt("month", ["Placed", "Delivered"], var_name="Measure", value_name="Samples")
            fig = px.bar(flow, x="month", y="Samples", color="Measure", barmode="group", color_discrete_map=ui.COLORS,
                         title="Placed vs delivered by month")
            fig.update_xaxes(dtick="M1", tickformat="%b %Y", title=None)
            ui.show_chart(fig)
        st.markdown(f"**Compare {label.lower()}s over time**")
        cmp_default = summary[dim].head(5).tolist()
        cmp_sel = st.multiselect(f"{label}s to compare", summary[dim].tolist(), default=cmp_default)
        if cmp_sel:
            ml = M.monthly_lead(f[f[dim].isin(cmp_sel)], by, dim)
            if ml.empty:
                st.info("No completed samples for this selection.")
            else:
                fig = px.line(ml.sort_values("month"), x="month", y="avg_lead", color=dim, markers=True,
                              title=f"Average lead days by {basis_label.lower()} per {label.lower()}",
                              labels={"avg_lead": "Avg lead days", "month": ""}, hover_data={"orders": True})
                fig.add_hline(y=thr, line_dash="dash", line_color="#C62828")
                fig.update_xaxes(dtick="M1", tickformat="%b %Y")
                ui.show_chart(fig, height=420)
                pv = ml.pivot_table(index=dim, columns="month", values="avg_lead").round(1)
                pv.columns = [c.strftime("%b %Y") for c in pv.columns]
                ui.show_df(pv.reset_index())

    # ------------------------------------------------------------ breakdown
    with t3:
        for b in breakdowns:
            bl = LABELS[b]
            sb = M.entity_summary(f, b, thr)
            st.markdown(f"#### {bl}-wise (within the current selection)")
            n = st.slider(f"Top N {bl.lower()}s", 3, 30, min(12, max(3, len(sb))), key=f"{dim}_{b}_n")
            tb = sb.head(n)
            c1, c2 = st.columns(2)
            with c1:
                m = tb.melt(b, ["Delivered", "WIP"], var_name="Status", value_name="Samples")
                fig = px.bar(m, x="Samples", y=b, color="Status", orientation="h", color_discrete_map=ui.COLORS,
                             title=f"Samples by {bl.lower()}")
                fig.update_yaxes(categoryorder="total ascending", title=None)
                ui.show_chart(fig, height=max(340, 26 * len(tb) + 120))
            with c2:
                lead = tb.dropna(subset=["Avg lead days"])
                fig = px.bar(lead, x="Avg lead days", y=b, orientation="h", text_auto=".1f",
                             title=f"Avg lead days by {bl.lower()}", color_discrete_sequence=[ui.COLORS["Placed"]])
                fig.update_yaxes(categoryorder="total ascending", title=None)
                ui.show_chart(fig, height=max(340, 26 * len(lead) + 120))
            ui.show_df(sb.round(1))

    # ------------------------------------------------------------ WIP ageing
    with t4:
        w = f[f["status"] == "WIP"]
        if w.empty:
            st.success("No WIP in this selection.")
        else:
            n = st.slider(f"Top N {label.lower()}s by WIP", 3, 40, min(15, max(3, w[dim].nunique())), key=f"{dim}_wn")
            order = w[dim].value_counts().head(n).index.tolist()
            g = w[w[dim].isin(order)].groupby([dim, "age_bucket"]).size().reset_index(name="Samples")
            fig = px.bar(g, x="Samples", y=dim, color="age_bucket", orientation="h", color_discrete_map=ui.AGE_COLORS,
                         category_orders={"age_bucket": C.AGE_BUCKET_ORDER}, title="WIP samples by age")
            fig.update_yaxes(categoryorder="total ascending", title=None)
            ui.show_chart(fig, height=max(360, 26 * len(order) + 120))
            crit = M.critical_wip(f, thr)
            st.markdown(f"**Critical samples (WIP > {thr} days): {len(crit):,}**")
            tbl = ui.pretty_rows(crit)[["po_no", "colour", "article", "type", "dh", "customer", "supplier",
                                        "order_date", "age_days", "age_bucket"]]
            ui.show_df(tbl, height=360)
            ui.download_csv(tbl, f"critical_wip_by_{dim}.csv")

    # ------------------------------------------------------------ table
    with t5:
        ui.show_df(summary.round(1), height=520)
        ui.download_csv(summary.round(2), f"{dim}_summary.csv")
