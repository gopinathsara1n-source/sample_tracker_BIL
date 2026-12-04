"""Central settings. Change business rules here, not in the pages."""

TZ = "Asia/Kolkata"            # used for "today" when computing WIP age
WIP_ALERT_DAYS = 12            # WIP older than this is "critical"
KEEP_VERSIONS = 10             # how many previous versions are kept for restore
ATTENTION_RATE_LIMIT = 0.10    # upload is held for review if > 10% rows NEED ATTENTION
ROW_DROP_LIMIT = 0.30          # ... or if counted rows fall > 30% vs the live version

SAMPLE_TYPES = {"SAMPLE", "COLLECTION", "DEVELOPMENT", "PD", "TRIAL"}
EXCLUDED_TYPES = {"PRODUCTION", "IMPORT"}          # out of scope (counted in the upload report)

DIVISION_MAP = {
    "1S": "1S", "SALE": "OTHER", "3": "3", "5": "5", "4": "4", "1K": "1K", "2P": "2P",
    "LA": "OTHER", "DEV": "OTHER", "SO": "OTHER", "PD": "OTHER", "PCI": "OTHER", "6": "OTHER",
    "IMPORT": "OTHER", "SF": "OTHER", "SS-22": "OTHER", "SS28": "OTHER", "MD": "OTHER", "ACC": "OTHER",
}

AGE_BUCKETS = [(0, 12, "0-12 days"), (13, 30, "13-30 days"), (31, 60, "31-60 days"),
               (61, 90, "61-90 days"), (91, 10**6, "90+ days")]
AGE_BUCKET_ORDER = [b[2] for b in AGE_BUCKETS]

# --- stored table schema (used by storage.py to round-trip the CSV) ---
TEXT_COLS = ["po_no", "type", "pur_jw", "thickness", "dh", "division", "customer", "article",
             "colour", "supplier", "status", "match_key", "data_quality", "attention_reason"]
DATE_COLS = ["order_date", "first_dispatch_date", "completion_date"]
NUM_COLS = ["source_row", "order_qty_dcm", "blr_del_dcm", "delhi_del_dcm", "delivered_dcm", "lead_days"]
BOOL_COLS = ["counted"]
ALL_COLS = TEXT_COLS + DATE_COLS + NUM_COLS + BOOL_COLS
