import os
import tempfile
import time

import pandas as pd
import streamlit as st

from core import auth
from core import cleaning as cl
from core import config as C
from core import report as rpt
from core import storage as S
from core import ui

st.title("Update data")

users = ui.secret_dict("auth", "users")
if not users:
    st.error("No admin accounts are configured. Add an `[auth.users]` section to `.streamlit/secrets.toml` "
             "(see README, step 2) and restart the app.")
    st.stop()

ss = st.session_state

# ------------------------------------------------------------------ sign in
if not ss.get("admin_user"):
    wait = ss.get("locked_until", 0) - time.time()
    if wait > 0:
        st.error(f"Too many failed attempts. Try again in {int(wait // 60) + 1} min.")
        st.stop()
    with st.form("login"):
        u = st.text_input("Username")
        p = st.text_input("Password", type="password")
        go = st.form_submit_button("Sign in")
    if go:
        if auth.check_login(u, p, users):
            ss["admin_user"], ss["fails"] = u.strip(), 0
            st.rerun()
        else:
            ss["fails"] = ss.get("fails", 0) + 1
            if ss["fails"] >= 5:
                ss["locked_until"], ss["fails"] = time.time() + 300, 0
            st.error("Wrong username or password.")
    st.stop()

user = ss["admin_user"]
c1, c2 = st.columns([4, 1])
c1.caption(f"Signed in as **{user}**")
if c2.button("Sign out"):
    for key in ("admin_user", "pending"):
        ss.pop(key, None)
    st.rerun()

store = ui.get_store()
backend = store.b
if isinstance(backend, S.LocalBackend):
    st.warning("Storage is a **local folder**. This is fine for testing, but on Streamlit Cloud it is erased on every "
               "restart. Configure the `[github]` secrets (README, step 3) for permanent storage.", icon="⚠️")
else:
    st.caption(f"Storage: {backend.label} ({backend.repo})")

# ------------------------------------------------------------------ live version
try:
    cur_df, cur_meta = store.load_current()
except Exception as e:
    cur_df, cur_meta = None, None
    st.error(f"Could not read the live data: {e}")

st.subheader("Live version")
if cur_meta:
    r = cur_meta.get("report", {})
    st.write(f"Published **{cur_meta.get('published_at', '?')}** by **{cur_meta.get('published_by', '?')}** "
             f"| {cur_meta.get('counted_rows', '?')} samples | {r.get('need_attention_rows', '?')} rows need attention"
             + (f" | note: {cur_meta['note']}" if cur_meta.get("note") else ""))
else:
    st.info("Nothing published yet.")

# ------------------------------------------------------------------ upload + validate
st.subheader("1. Upload the updated workbook")
up = st.file_uploader("Excel workbook (.xlsb, .xlsx, .xlsm)", type=["xlsb", "xlsx", "xlsm"], key="uploader")
if up is not None and st.button("Validate file", type="primary"):
    suffix = os.path.splitext(up.name)[1].lower()
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(up.getvalue())
        path = tmp.name
    try:
        with st.spinner("Reading and validating the workbook (can take up to a minute)..."):
            ss["pending"] = {"result": cl.process_workbook(path), "name": up.name}
    except cl.PipelineError as e:
        ss.pop("pending", None)
        st.error(f"This file cannot be used: {e}")
    except Exception as e:  # last-resort safety net: never crash the admin page
        ss.pop("pending", None)
        st.error(f"Unexpected problem while reading the file: {e}")
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass

pend = ss.get("pending")
if pend:
    res, rep = pend["result"], pend["result"].report
    st.subheader("2. Check the result")
    ui.kpi_row([
        ("Samples counted", f"{rep['counted_rows']:,}"),
        ("Completed", f"{rep['completed']:,}"),
        ("WIP", f"{rep['wip']:,}"),
        ("Rows need attention", f"{rep['need_attention_rows']:,}", f"{rep['need_attention_pct'] * 100:.1f}% of kept rows"),
        ("Details-sheet issues", f"{rep['dispatch_issue_rows']:,}"),
    ])
    st.caption(f"Sheets used: **{rep['orders_sheet']}** (orders) and **{rep['details_sheet']}** (dispatch). "
               f"Left out: {rep['blank_rows_dropped']:,} blank rows and "
               f"{sum(rep['excluded_type_rows'].values()):,} rows of type {', '.join(rep['excluded_type_rows']) or '-'}.")
    if rep["reason_counts"]:
        ui.show_df(pd.DataFrame({"Issue": list(rep["reason_counts"]), "Rows": list(rep["reason_counts"].values())}))
    st.download_button("Download fix list (Excel)", rpt.build_excel_report(res),
                       file_name=f"fix_list_{pd.Timestamp.today():%Y%m%d}.xlsx",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

    # safety gate: protect the live version from a broken upload
    warnings = []
    if rep["counted_rows"] == 0:
        warnings.append("No sample rows were found.")
    if rep["need_attention_pct"] > C.ATTENTION_RATE_LIMIT:
        warnings.append(f"{rep['need_attention_pct'] * 100:.1f}% of rows need attention (limit {C.ATTENTION_RATE_LIMIT * 100:.0f}%).")
    prev = (cur_meta or {}).get("counted_rows")
    if prev and rep["counted_rows"] < prev * (1 - C.ROW_DROP_LIMIT):
        warnings.append(f"Counted samples dropped from {prev:,} to {rep['counted_rows']:,} "
                        f"(more than {C.ROW_DROP_LIMIT * 100:.0f}% fewer than the live version).")
    override = True
    if warnings:
        st.warning("**This upload looks unusual:**\n\n" + "\n".join(f"- {w}" for w in warnings), icon="⚠️")
        override = st.checkbox("I have checked this and want to publish anyway", key="override")

    st.subheader("3. Publish")
    note = st.text_input("Note (optional)", key="pub_note", placeholder="e.g. Daily update 05-Dec")
    if st.button("Publish to everyone", type="primary", disabled=not override):
        try:
            with st.spinner("Publishing (the previous version is archived first)..."):
                m = store.publish(res.df, rep, user, note or pend["name"])
            ui.clear_data_cache()
            ss.pop("pending", None)
            st.success(f"Published. Version {m['id']} is now live for everyone.")
        except Exception as e:
            st.error(f"Publishing failed - the live version was not changed: {e}")

# ------------------------------------------------------------------ versions
st.divider()
st.subheader("Version history and restore")
try:
    versions = store.list_versions()
except Exception as e:
    versions = []
    st.error(f"Could not list versions: {e}")
if not versions:
    st.caption("No earlier versions yet. The previous live version is archived automatically on every publish.")
else:
    vt = pd.DataFrame([{
        "Version": v["id"], "Published": v.get("published_at", ""), "By": v.get("published_by", ""),
        "Note": v.get("note", ""), "Samples": v.get("counted_rows", ""),
        "Need attention": v.get("report", {}).get("need_attention_rows", ""),
    } for v in versions])
    ui.show_df(vt)
    pick = st.selectbox("Restore this version", vt["Version"].tolist(), key="restore_pick")
    sure = st.checkbox("Replace the live data with this version (the current one is archived first)", key="restore_ok")
    if st.button("Restore", disabled=not sure):
        try:
            store.restore(pick, user)
            ui.clear_data_cache()
            st.success(f"Version {pick} is live again.")
        except Exception as e:
            st.error(f"Restore failed - the live version was not changed: {e}")
