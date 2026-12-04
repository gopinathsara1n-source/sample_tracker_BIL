import pandas as pd
import plotly.express as px
import streamlit as st

from core import config as C
from core import metrics as M
from core import ui

d_all, meta = ui.get_data()
d = ui.scoped(d_all)
thr = ui.threshold()
ui.header("Sample Tracker - Overview", meta)

if d.empty:
    st.warning("No rows to show with the current settings.")
    st.stop()

k = M.kpis(d, thr)

# ---------------------------------------------------------------- key metrics
ui.kpi_row([
    ("Total samples", f"{k['total']:,}"),
    ("Delivered", f"{k['delivered']:,}", f"{ui.fnum(k['delivered_pct'])}% of all samples"),
    ("In WIP", f"{k['wip']:,}"),
    ("Avg lead days (completed)", ui.fnum(k["avg_lead_completed"]), "Order date to first dispatch date"),
    ("Avg age of WIP (days)", ui.fnum(k["avg_age_wip"]), "Order date to today, WIP orders only"),
])
ui.kpi_row([
    ("Monthly avg ordered", ui.fnum(k["monthly_avg_ordered"], 0), "Samples placed per month over the months covered"),
    ("Monthly avg delivered", ui.fnum(k["monthly_avg_delivered"], 0), "Samples first-dispatched per month"),
    (f"On time (<= {thr} days)", ui.fnum(k["on_time_pct"], 1, "%"), "Share of completed samples with lead days within the threshold"),
    ("Median lead days", ui.fnum(k["median_lead_completed"])),
    ("Rows needing attention", f"{k['need_attention']:,}", "See the data-quality section at the bottom"),
])

# ---------------------------------------------------------------- critical WIP
crit_all = M.critical_wip(d, thr)
st.divider()
if len(crit_all):
    pct = len(crit_all) / max(k["wip"], 1) * 100
    st.error(f"**{len(crit_all):,} samples have been in WIP for more than {thr} days** "
             f"({pct:.0f}% of all WIP). Oldest: {int(crit_all['age_days'].max())} days.", icon="🚨")
else:
    st.success(f"No sample has been in WIP for more than {thr} days.", icon="✅")

st.subheader("Critical - needs attention")
f1, f2, f3 = st.columns(3)
dh_sel = f1.multiselect("DH", sorted(crit_all["dh"].unique()), key="c_dh")
cu_sel = f2.multiselect("Customer", sorted(crit_all["customer"].unique()), key="c_cu")
su_sel = f3.multiselect("Supplier", sorted(crit_all["supplier"].unique()), key="c_su")
f4, f5, f6 = st.columns(3)
ty_sel = f4.multiselect("Type", sorted(crit_all["type"].unique()), key="c_ty")
ab_sel = f5.multiselect("Age bucket", [b for b in C.AGE_BUCKET_ORDER if b in set(crit_all["age_bucket"])], key="c_ab")
q = f6.text_input("Search PO / article / colour", key="c_q").strip().upper()

crit = crit_all
for col, sel in (("dh", dh_sel), ("customer", cu_sel), ("supplier", su_sel), ("type", ty_sel), ("age_bucket", ab_sel)):
    if sel:
        crit = crit[crit[col].isin(sel)]
if q:
    crit = crit[crit["po_no"].str.contains(q, regex=False) | crit["article"].str.contains(q, regex=False)
                | crit["colour"].str.contains(q, regex=False)]

st.caption(f"Showing {len(crit):,} of {len(crit_all):,} critical samples")
tab_t, tab_c = st.tabs(["Table", "Charts"])
with tab_t:
    show = ui.pretty_rows(crit)[["po_no", "colour", "article", "type", "dh", "customer", "supplier",
                                 "order_date", "age_days", "age_bucket", "order_qty_dcm", "data_quality"]]
    show = show.rename(columns={"po_no": "PO", "colour": "Colour", "article": "Article", "type": "Type", "dh": "DH",
                                "customer": "Customer", "supplier": "Supplier", "order_date": "Order date",
                                "age_days": "Days in WIP", "age_bucket": "Age bucket",
                                "order_qty_dcm": "Order qty (DCM)", "data_quality": "Data quality"})
    ui.show_df(show, height=480)
    ui.download_csv(show, f"critical_wip_{pd.Timestamp.today():%Y%m%d}.csv")
with tab_c:
    if crit.empty:
        st.info("Nothing to chart for this filter.")
    else:
        c1, c2 = st.columns(2)
        with c1:
            b = crit["age_bucket"].value_counts().reindex(C.AGE_BUCKET_ORDER).dropna().rename_axis("Age bucket").reset_index(name="Samples")
            ui.show_chart(px.bar(b, x="Age bucket", y="Samples", color="Age bucket", color_discrete_map=ui.AGE_COLORS,
                                 title="Critical samples by age", text_auto=True).update_layout(showlegend=False))
        with c2:
            s = crit["dh"].value_counts().rename_axis("DH").reset_index(name="Samples")
            ui.show_chart(px.bar(s, x="DH", y="Samples", title="Critical samples by DH", text_auto=True,
                                 color_discrete_sequence=[ui.COLORS["WIP"]]))
        c3, c4 = st.columns(2)
        with c3:
            s = crit["supplier"].value_counts().head(10).rename_axis("Supplier").reset_index(name="Samples")
            ui.show_chart(px.bar(s, x="Samples", y="Supplier", orientation="h", title="Top 10 suppliers (critical)",
                                 color_discrete_sequence=[ui.COLORS["WIP"]]).update_yaxes(autorange="reversed"))
        with c4:
            s = crit["customer"].value_counts().head(10).rename_axis("Customer").reset_index(name="Samples")
            ui.show_chart(px.bar(s, x="Samples", y="Customer", orientation="h", title="Top 10 customers (critical)",
                                 color_discrete_sequence=[ui.COLORS["WIP"]]).update_yaxes(autorange="reversed"))

# ---------------------------------------------------------------- monthly glance
st.divider()
st.subheader("Orders placed vs delivered by month")
flow = M.monthly_flow(d)
flow_m = flow.melt("month", ["Placed", "Delivered"], var_name="Measure", value_name="Samples")
ui.show_chart(px.bar(flow_m, x="month", y="Samples", color="Measure", barmode="group",
                     color_discrete_map=ui.COLORS).update_xaxes(dtick="M1", tickformat="%b %Y", title=None))

# ---------------------------------------------------------------- data quality
st.divider()
bad = d_all[d_all["data_quality"] != "OK"].copy()
with st.expander(f"Data quality: {len(bad):,} rows need attention (fix in the source Excel, then re-upload)"):
    if bad.empty:
        st.success("All rows passed validation.")
    else:
        bad["issue"] = bad["attention_reason"].str.split("; ")
        cats = (bad.explode("issue")["issue"].str.split(":").str[0].str.split(" \\(").str[0]
                .value_counts().rename_axis("Issue").reset_index(name="Rows"))
        c1, c2 = st.columns([1, 2])
        with c1:
            ui.show_df(cats)
        with c2:
            pick = st.selectbox("Show rows with issue", ["All"] + cats["Issue"].tolist(), key="dq_pick")
            tbl = bad if pick == "All" else bad[bad["attention_reason"].str.contains(pick, regex=False)]
            tbl = ui.pretty_rows(tbl.sort_values("source_row"))[
                ["source_row", "po_no", "colour", "type", "dh", "customer", "supplier", "order_date", "status",
                 "attention_reason"]].rename(columns={"source_row": "Excel row"})
            ui.show_df(tbl, height=320)
            ui.download_csv(tbl, "rows_needing_attention.csv")
