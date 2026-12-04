# Sample Tracker

Streamlit dashboard for the sample orders / dispatch workbook.

| Page | What it shows |
|---|---|
| **Overview** | Key metrics, red alert for WIP older than the threshold (default 12 days), filterable critical table (DH / customer / supplier / type / age bucket / search), data-quality list |
| **DH analysis** | KPIs, placed vs delivered, avg lead days, monthly lead-day trend, customer and supplier breakdown, WIP ageing, table + CSV |
| **Customer analysis** | Same layout, broken down by DH and supplier |
| **Supplier analysis** | Same layout, broken down by DH and customer |
| **Overall trends** | Auto-generated key findings, placed vs delivered, open backlog, lead-time trend and distribution, cohort delivery %, DH x supplier heatmap |
| **Update data** | Password-protected upload, validation report, safety gate, publish, version history, restore |

## 1. Run it on your computer

```bash
pip install -r requirements.txt
python scripts/seed_data.py "path/to/sample file analysis.xlsb"   # optional: load data without the admin page
streamlit run app.py
```
The `data/` folder in this zip already holds your current file, so the pages work immediately.

## 2. Create the admin login

```bash
python make_password_hash.py          # prints:  admin = "pbkdf2_sha256$..."
```
Copy `.streamlit/secrets.toml.example` to `.streamlit/secrets.toml` and paste the line under `[auth.users]`.
Add more people the same way (one line each). After 5 wrong passwords a session is locked for 5 minutes.

## 3. Permanent, free storage on GitHub

Streamlit Cloud wipes local files on restart, so published data lives in GitHub.

1. Create a **private** repo for data only, e.g. `sample-tracker-data` (keep it separate from the code repo:
   every commit to the code repo restarts the app, and you do not want business data in the code repo).
2. GitHub > Settings > Developer settings > Fine-grained tokens: access to **only that repo**, permission
   **Contents: Read and write**.
3. Put `token`, `repo`, `branch`, `data_dir` in the `[github]` section of the secrets.

Each publish writes `data/current.csv.gz` (+ metadata) and archives the previous live file in `data/versions/`
(last 10 kept), so Git history is a second safety net.

## 4. Deploy (free)

1. Push this project (without `data/` and `secrets.toml`, already in `.gitignore`) to a GitHub repo (private is fine).
2. share.streamlit.io > New app > pick the repo, branch, main file `app.py`.
3. App settings > Secrets: paste your `secrets.toml` content.
4. Open the app > **Update data** > sign in > upload the workbook > Validate > Publish.

## 5. Daily workflow

1. Admin opens **Update data**, uploads the `.xlsb`, clicks **Validate file**.
2. Reads the summary and, if wanted, downloads the **fix list** (Excel with the exact Excel row numbers).
3. If the upload looks unusual (more than 10% of rows with problems, or 30% fewer samples than live) a warning appears and
   publishing needs an explicit confirmation.
4. **Publish**. Everybody sees the new data within 5 minutes (page cache). The old version is archived automatically.
5. A bad publish? **Version history > Restore**.

## How the data is cleaned (your baseline logic, made fault-tolerant)

* Sheets are found by name (`Details`, and the `dd-mm-yy(..)` orders sheet), header rows by their column names, columns
  by normalised names (line breaks / extra spaces ignored). A missing required column is reported as a clear message
  instead of a crash; nothing is published.
* **One bad cell never stops the run.** Every problem becomes text in `attention_reason`, the row stays in the output and
  `data_quality` = `NEED ATTENTION`. Bad values are never turned into valid-looking ones (an unreadable date stays blank,
  an untrustworthy lead time stays blank).
* Checks: invalid / missing / future / implausible dates, unknown or blank TYPE, unknown DH code (shown as `UNMAPPED`,
  not silently `OTHER`), missing PO / colour / customer / supplier, Excel error values (`#N/A`), non-numeric or negative
  quantities, duplicate PO+colour, delivered in the orders sheet but no usable dispatch, dispatch found but orders sheet shows
  no delivery, dispatch dated before the order, unreadable `D.C Date`.
* Samples = TYPE in SAMPLE, COLLECTION, DEVELOPMENT, PD, TRIAL. PRODUCTION and IMPORT are out of scope (counted in the upload
  report). Rows with an unknown / blank TYPE are listed for attention but **not counted**.
* Status: delivered quantity (BLR + Delhi) > 0 means **Completed**, otherwise **WIP** (unchanged from your code).
* Completion date = **first dispatch** date for the PO+colour in the Details sheet (the earliest valid `D.C Date`, not just the
  first row). Lead days = completion date - order date. WIP age = today - order date.
* Closed / cancelled orders are **not** removed from WIP (your decision for now).

## Metric definitions

* *Monthly avg ordered / delivered* = samples placed (by order month) or first-dispatched (by completion month) divided by
  the number of calendar months they cover.
* *On time* = completed samples with lead days <= the threshold.
* Month charts use **completion month** by default (switchable to order month); order-month trends look better for recent
  months because slow orders are not finished yet.
* The sidebar toggle *Exclude rows that need attention* removes problem rows from every KPI and chart.

## Project layout

```
app.py                  navigation + sidebar settings
views/                  one file per page
core/cleaning.py        validation + cleaning pipeline
core/metrics.py         every number / table behind the charts
core/storage.py         local + GitHub storage, versions, restore
core/auth.py            PBKDF2 password hashing
core/dimension_page.py  shared DH / customer / supplier page
tests/                  python -m unittest discover -s tests -v
```

## Good to know

* Reading the 90k-row Details sheet takes roughly 10-60 seconds during validation.
* Admin login is session based and meant for a small trusted team; use strong passwords. Viewing the dashboards needs no login.
* GitHub's API accepts files up to 100 MB; the cleaned data is ~0.1 MB (the raw workbook is not stored).
