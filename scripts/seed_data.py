"""Load a workbook straight into the local data/ folder (handy for first run / testing).

    python scripts/seed_data.py "path/to/sample file analysis.xlsb"
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import cleaning, storage  # noqa: E402

if len(sys.argv) < 2:
    raise SystemExit(__doc__)
res = cleaning.process_workbook(sys.argv[1])
meta = storage.Store(storage.LocalBackend("data")).publish(res.df, res.report, "seed", "initial load")
r = res.report
print(f"Published {meta['id']}: {r['counted_rows']} samples ({r['completed']} completed, {r['wip']} WIP), "
      f"{r['need_attention_rows']} rows need attention.")
