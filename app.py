import streamlit as st

from core import config as C

st.set_page_config(page_title="Sample Tracker", page_icon="🧵", layout="wide")

pages = [
    st.Page("views/overview.py", title="Overview", icon="📊", default=True),
    st.Page("views/dh.py", title="DH analysis", icon="🏷️"),
    st.Page("views/customer.py", title="Customer analysis", icon="👥"),
    st.Page("views/supplier.py", title="Supplier analysis", icon="🏭"),
    st.Page("views/trends.py", title="Overall trends", icon="📈"),
    st.Page("views/admin.py", title="Update data", icon="🔐"),
]
nav = st.navigation(pages)

with st.sidebar:
    st.divider()
    st.number_input("Critical WIP threshold (days)", min_value=1, max_value=365, value=C.WIP_ALERT_DAYS,
                    step=1, key="thr", help="WIP orders older than this are flagged as critical.")
    st.toggle("Exclude rows that need attention", key="exclude_attention",
              help="Hide rows with data problems from every chart and KPI (they are always listed on the Overview page).")

nav.run()
