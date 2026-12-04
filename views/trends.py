import numpy as np
import pandas as pd
import plotly.express as px
import streamlit as st

from core import config as C
from core import metrics as M
from core import ui

d_all, meta = ui.get_data()
d = ui.scoped(d_all)
thr = ui.threshold()
ui.header("Overall trends and key analysis", meta)
if d.empty:
    st.warning("No rows to show with the current settings.")
    st.stop()

k = M.kpis(d, thr)
ui.kpi_row([
    ("Total samples", f"{k['total']:,}"),
    ("Delivered", f"{k['delivered']:,}"),
    ("In WIP", f"{k['wip']:,}"),
    (f"WIP > {thr} d", f"{k['wip_over']:,}"),
    ("Avg lead days", ui.fnum(k["avg_lead_completed"])),
    (f"On time (<= {thr} d)", ui.fnum(k["on_time_pct"], 1, "%")),
])

# ------------------------------------------------------------ key findings (auto-generated)
st.subheader("Key findings")
findings = []
ml = M.monthly_lead(d, "completion_month")
if len(ml) >= 2:
    ml = ml.sort_values("month")
    last, prev = ml.iloc[-1], ml.iloc[-2]
    arrow = "up" if last["avg_lead"] > prev["avg_lead"] else "down"
    findings.append(f"Average lead days in {last['month']:%b %Y} were **{last['avg_lead']:.1f}**, {arrow} from "
                    f"{prev['avg_lead']:.1f} in {prev['month']:%b %Y}.")
    worst = ml.loc[ml["avg_lead"].idxmax()]
    findings.append(f"Slowest month so far: **{worst['month']:%b %Y}** ({worst['avg_lead']:.1f} days).")
for dim, label in (("dh", "DH"), ("supplier", "Supplier"), ("customer", "Customer")):
    s = M.entity_summary(d, dim, thr)
    big = s[s["Delivered"] >= 20].dropna(subset=["Avg lead days"])
    if not big.empty:
        slow, fast = big.loc[big["Avg lead days"].idxmax()], big.loc[big["Avg lead days"].idxmin()]
        findings.append(f"{label} with the longest average lead time (min. 20 deliveries): **{slow[dim]}** "
                        f"({slow['Avg lead days']:.1f} days); fastest: **{fast[dim]}** ({fast['Avg lead days']:.1f} days).")
    wcol = f"WIP > {thr}d"
    if wcol in s and s[wcol].sum():
        top = s.sort_values(wcol, ascending=False).iloc[0]
        findings.append(f"{label} with the most critical WIP: **{top[dim]}** ({int(top[wcol])} samples, "
                        f"{top[wcol] / s[wcol].sum() * 100:.0f}% of all critical WIP).")
old = int((d["age_days"] > 90).sum())
if old:
    findings.append(f"**{old:,}** WIP samples are older than 90 days. Many may be cancelled or closed orders that were never "
                    f"updated; review them in the Overview table.")
for f_ in findings:
    st.markdown(f"- {f_}")

st.divider()
# ------------------------------------------------------------ flow + backlog
c1, c2 = st.columns(2)
with c1:
    flow = M.monthly_flow(d).melt("month", ["Placed", "Delivered"], var_name="Measure", value_name="Samples")
    fig = px.bar(flow, x="month", y="Samples", color="Measure", barmode="group", color_discrete_map=ui.COLORS,
                 title="Samples placed vs delivered per month")
    fig.update_xaxes(dtick="M1", tickformat="%b %Y", title=None)
    ui.show_chart(fig)
with c2:
    bl = M.backlog_by_month(d)
    fig = px.area(bl, x="month", y="Open at month end", title="Open samples (WIP backlog) at month end",
                  color_discrete_sequence=[ui.COLORS["WIP"]])
    fig.update_xaxes(dtick="M1", tickformat="%b %Y", title=None)
    ui.show_chart(fig)

# ------------------------------------------------------------ lead time
c1, c2 = st.columns(2)
with c1:
    if not ml.empty:
        ml = ml.sort_values("month").copy()
        ml["3-month avg"] = ml["avg_lead"].rolling(3, min_periods=1).mean()
        fig = px.line(ml, x="month", y="avg_lead", markers=True, title="Average lead days by completion month",
                      labels={"avg_lead": "Avg lead days", "month": ""})
        fig.add_scatter(x=ml["month"], y=ml["3-month avg"], mode="lines", name="3-month avg", line=dict(dash="dot"))
        fig.add_hline(y=thr, line_dash="dash", line_color="#C62828", annotation_text=f"{thr} d")
        fig.update_xaxes(dtick="M1", tickformat="%b %Y")
        ui.show_chart(fig)
with c2:
    lb = M.lead_buckets(d)
    fig = px.bar(lb, x="Lead days", y="Orders", text_auto=True, title="Lead-time distribution (completed samples)",
                 color_discrete_sequence=[ui.COLORS["Placed"]])
    ui.show_chart(fig)

c1, c2 = st.columns(2)
with c1:
    co = M.cohort_completion(d)
    fig = px.bar(co, x="month", y="Delivered %", text_auto=".0f", title="Delivered % by order month (cohort)",
                 color_discrete_sequence=[ui.COLORS["Completed"]])
    fig.update_xaxes(dtick="M1", tickformat="%b %Y", title=None)
    ui.show_chart(fig)
with c2:
    w = d[d["status"] == "WIP"]["age_bucket"].value_counts().reindex(C.AGE_BUCKET_ORDER).dropna() \
        .rename_axis("Age bucket").reset_index(name="Samples")
    fig = px.bar(w, x="Age bucket", y="Samples", color="Age bucket", color_discrete_map=ui.AGE_COLORS, text_auto=True,
                 title="WIP ageing").update_layout(showlegend=False)
    ui.show_chart(fig)

# ------------------------------------------------------------ type / division
c1, c2 = st.columns(2)
for col, dim, title in ((c1, "type", "Type"), (c2, "division", "Division")):
    with col:
        s = M.entity_summary(d, dim, thr).dropna(subset=["Avg lead days"])
        fig = px.bar(s, x=dim, y="Avg lead days", text_auto=".1f", title=f"Average lead days by {title.lower()}",
                     color_discrete_sequence=[ui.COLORS["Placed"]])
        fig.update_xaxes(title=None)
        ui.show_chart(fig, height=340)

# ------------------------------------------------------------ heatmap
st.subheader("DH x Supplier heatmap")
metric = st.radio("Measure", ["Average lead days", "Samples placed", f"WIP > {thr} days"], horizontal=True, key="hm_metric")
top_sup = d["supplier"].value_counts().head(12).index
x = d[d["supplier"].isin(top_sup)]
if metric == "Average lead days":
    pv = x[x["status"] == "Completed"].pivot_table(index="dh", columns="supplier", values="lead_days", aggfunc="mean")
    scale = "RdYlGn_r"
elif metric == "Samples placed":
    pv = x.pivot_table(index="dh", columns="supplier", values="po_no", aggfunc="count")
    scale = "Blues"
else:
    pv = x[(x["status"] == "WIP") & (x["age_days"] > thr)].pivot_table(index="dh", columns="supplier", values="po_no", aggfunc="count")
    scale = "Reds"
if pv.empty:
    st.info("No data for this view.")
else:
    ui.show_chart(px.imshow(pv.round(1), text_auto=".0f", aspect="auto", color_continuous_scale=scale,
                            labels=dict(color=metric)), height=420)

# ------------------------------------------------------------ top customers
st.subheader("Top customers")
cs = M.entity_summary(d, "customer", thr).head(15)
m = cs.melt("customer", ["Delivered", "WIP"], var_name="Status", value_name="Samples")
fig = px.bar(m, x="Samples", y="customer", color="Status", orientation="h", color_discrete_map=ui.COLORS,
             title="Top 15 customers by samples placed")
fig.update_yaxes(categoryorder="total ascending", title=None)
ui.show_chart(fig, height=480)
