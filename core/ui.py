"""Shared Streamlit helpers (data loading, widgets, chart styling)."""
from __future__ import annotations

import numpy as np
import pandas as pd
import streamlit as st

from . import config as C
from . import metrics as M
from . import storage as S

COLORS = {"Completed": "#2E7D32", "Delivered": "#2E7D32", "WIP": "#E65100", "Placed": "#1565C0"}
AGE_COLORS = {"0-12 days": "#FFC107", "13-30 days": "#FB8C00", "31-60 days": "#F4511E",
              "61-90 days": "#C62828", "90+ days": "#6A1B1A"}


# ------------------------------------------------------------------ secrets / storage
def secret_dict(*path):
    try:
        node = st.secrets
        for p in path:
            node = node[p]
        return {k: node[k] for k in node} if hasattr(node, "keys") else node
    except Exception:
        return None


@st.cache_resource
def get_store() -> S.Store:
    gh = secret_dict("github")
    if gh and gh.get("token") and gh.get("repo"):
        return S.Store(S.GitHubBackend(gh["token"], gh["repo"], gh.get("branch", "main"), gh.get("data_dir", "data")))
    return S.Store(S.LocalBackend("data"))


@st.cache_data(ttl=300, show_spinner="Loading latest data...")
def _load():
    return get_store().load_current()


def clear_data_cache():
    _load.clear()


def get_data():
    """-> (enriched DataFrame with all kept rows, metadata). Stops the page if nothing is published."""
    try:
        df, meta = _load()
    except Exception as e:  # network / GitHub problems must not crash the page
        st.error(f"Could not load the data: {e}")
        st.stop()
    if df is None:
        st.info("No data has been published yet. Open the **Update data** page, sign in and upload the workbook.")
        st.stop()
    return M.enrich(df), meta


def threshold() -> int:
    return int(st.session_state.get("thr", C.WIP_ALERT_DAYS))


def scoped(d: pd.DataFrame) -> pd.DataFrame:
    return M.scope(d, bool(st.session_state.get("exclude_attention", False)))


# ------------------------------------------------------------------ widgets
def header(title: str, meta: dict):
    st.title(title)
    when = (meta or {}).get("published_at", "")
    try:
        when = pd.Timestamp(when).strftime("%d %b %Y, %H:%M")
    except Exception:
        pass
    st.caption(f"Data last updated: {when}  |  WIP age counted up to today  |  "
               f"{'excluding' if st.session_state.get('exclude_attention') else 'including'} rows that need attention")


def fnum(x, d=1, suffix=""):
    return "-" if x is None or (isinstance(x, float) and np.isnan(x)) else f"{x:,.{d}f}{suffix}"


def kpi_row(items):
    cols = st.columns(len(items))
    for col, (label, value, *help_) in zip(cols, items):
        col.metric(label, value, help=help_[0] if help_ else None)


def show_df(df, **kw):
    try:
        return st.dataframe(df, width="stretch", hide_index=True, **kw)
    except Exception:
        return st.dataframe(df, use_container_width=True, hide_index=True, **kw)


def show_chart(fig, height=380):
    fig.update_layout(height=height, margin=dict(l=10, r=10, t=50, b=10), template="plotly_white",
                      legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0))
    try:
        st.plotly_chart(fig, width="stretch")
    except Exception:
        st.plotly_chart(fig, use_container_width=True)


def download_csv(df: pd.DataFrame, name: str, label="Download CSV"):
    st.download_button(label, df.to_csv(index=False).encode("utf-8-sig"), file_name=name, mime="text/csv")


def pretty_rows(df: pd.DataFrame) -> pd.DataFrame:
    """Human-readable table for row-level data."""
    out = df.copy()
    for c in ("order_date", "completion_date", "first_dispatch_date"):
        if c in out:
            out[c] = out[c].dt.strftime("%d-%m-%Y")
    return out
