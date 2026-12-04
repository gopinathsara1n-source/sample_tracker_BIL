"""Run with:  python -m unittest discover -s tests -v"""
import datetime as dt
import os
import sys
import tempfile
import unittest

import pandas as pd
from openpyxl import Workbook

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import cleaning as cl  # noqa: E402
from core import metrics as M  # noqa: E402
from core import report, storage  # noqa: E402

TODAY = pd.Timestamp("2026-12-04")
OH = ["Sl NO", "PRPO/PO NO", "Dated", "TYPE", "PUR/ JW", "THICKNESS", "DH", "CUSTOMER", "ARTICLE", "COLOURS",
      "SUPPLIER", "Order Qty (DCM)", "BLR Net Del. (DCM)", "Delhi Net Del. (DCM)"]
DH = ["Order Numbers", "Colour", "D.C Date", "Dis to Bangalore\nPcs", "Dis to Bangalore\nDcm",
      "Dis to Delhi \nPcs", "Dis to Delhi \nDCM"]


def order(po, date, typ="SAMPLE", dh="1S", cust="ACME", col="RED", sup="J&J", qty=100, blr=0, delhi=0):
    return [1, po, date, typ, "JW", "1MM", dh, cust, "ART", col, sup, qty, blr, delhi]


def build(path, orders, dispatch):
    wb = Workbook()
    wb.active.title = "Sheet2"
    ws = wb.create_sheet("29-11-26(26-27)")
    ws.append(OH)
    for r in orders:
        ws.append(r)
    wd = wb.create_sheet("Details")
    wd.append([None, None, None, "Receipt"])
    wd.append(DH)
    for r in dispatch:
        wd.append(r)
    wb.save(path)


class CleaningTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        p = os.path.join(cls.tmp, "t.xlsx")
        orders = [
            order("P1", dt.datetime(2026, 11, 1), blr=50),                    # completed, normal
            order("P2", dt.datetime(2026, 11, 1)),                            # WIP
            order("P3", "not a date"),                                        # invalid date
            order("P4", dt.datetime(2030, 1, 1)),                             # future date
            order("P5", dt.datetime(2026, 11, 2), qty="abc"),                 # bad number
            order("P6", dt.datetime(2026, 11, 2), dh="ZZ"),                   # unknown DH
            order("P7", dt.datetime(2026, 11, 2)), order("P7", dt.datetime(2026, 11, 2)),  # duplicate
            order("P8", dt.datetime(2026, 11, 3), typ=None),                  # blank type
            order("P9", dt.datetime(2026, 11, 3), blr=10),                    # completed, no dispatch
            order("P10", dt.datetime(2026, 11, 3), blr=10),                   # completed, bad dispatch date
            order("P11", dt.datetime(2026, 11, 3), dh=5.0),                   # numeric DH from Excel
            order("PX", dt.datetime(2026, 11, 3), typ="PRODUCTION"),          # out of scope
            [99] + [None] * 13,                                               # blank row (only a serial no.)
        ]
        disp = [["P1", "RED", "10.11.26", 5, None, None, None],
                ["P1", "RED", "05.11.26", 5, None, None, None],               # earliest should win
                ["P10", "RED", "31.02.26", 5, None, None, None],              # impossible date
                ["P2", "RED", "08.11.26", 3, None, None, None]]               # dispatched but orders says WIP
        build(p, orders, disp)
        cls.res = cl.process_workbook(p, today=TODAY)
        cls.df = cls.res.df.set_index("po_no", drop=False)

    def reason(self, po):
        return self.df.loc[po, "attention_reason"]

    def test_pipeline_survives_and_keeps_problem_rows(self):
        self.assertTrue({"P3", "P4", "P5", "P6", "P8"} <= set(self.df.index))

    def test_good_row_ok_and_first_dispatch_wins(self):
        r = self.df.loc["P1"]
        self.assertEqual(r["data_quality"], "OK")
        self.assertEqual(r["completion_date"], pd.Timestamp("2026-11-05"))
        self.assertEqual(r["lead_days"], 4)

    def test_invalid_date_not_converted(self):
        self.assertIn("Order date invalid", self.reason("P3"))
        self.assertTrue(pd.isna(self.df.loc["P3", "order_date"]))

    def test_future_date_blanked(self):
        self.assertIn("in the future", self.reason("P4"))
        self.assertTrue(pd.isna(self.df.loc["P4", "order_date"]))

    def test_bad_number(self):
        self.assertIn("Order qty not numeric", self.reason("P5"))

    def test_unknown_dh_and_numeric_dh(self):
        self.assertIn("Unknown DH code: 'ZZ'", self.reason("P6"))
        self.assertEqual(self.df.loc["P11", "dh"], "5")
        self.assertEqual(self.df.loc["P11", "division"], "5")

    def test_duplicates(self):
        self.assertIn("Duplicate order key", self.df.loc[["P7"], "attention_reason"].iloc[0])

    def test_blank_type_not_counted(self):
        self.assertFalse(self.df.loc["P8", "counted"])

    def test_completed_without_dispatch(self):
        self.assertIn("no dispatch found", self.reason("P9"))
        self.assertTrue(pd.isna(self.df.loc["P9", "lead_days"]))

    def test_bad_dispatch_date_reported(self):
        self.assertIn("missing/invalid in Details", self.reason("P10"))
        self.assertTrue(self.res.dispatch_issues["reason"].str.contains("D.C Date invalid").any())

    def test_dispatch_but_orders_says_wip(self):
        self.assertIn("orders sheet shows no delivery", self.reason("P2"))
        self.assertEqual(self.df.loc["P2", "status"], "WIP")

    def test_out_of_scope_and_blank_rows_dropped(self):
        self.assertNotIn("PX", self.df.index)
        self.assertEqual(self.res.report["blank_rows_dropped"], 1)
        self.assertEqual(self.res.report["excluded_type_rows"], {"PRODUCTION": 1})

    def test_missing_column_is_file_level_error(self):
        p = os.path.join(self.tmp, "bad.xlsx")
        wb = Workbook(); wb.active.title = "S"
        ws = wb.create_sheet("29-11-26(26-27)"); ws.append(["foo", "bar"])
        wb.create_sheet("Details").append(["x"])
        wb.save(p)
        with self.assertRaises(cl.PipelineError):
            cl.process_workbook(p, today=TODAY)


class PrimitiveTests(unittest.TestCase):
    def test_parse_date_variants(self):
        self.assertEqual(cl.parse_date("21.04.26")[0], pd.Timestamp("2026-04-21"))
        self.assertEqual(cl.parse_date(46113.0)[0], pd.Timestamp("2026-04-01"))   # Excel serial (as pyxlsb returns)
        self.assertEqual(cl.parse_date(dt.datetime(2026, 4, 1))[1], "ok")
        self.assertEqual(cl.parse_date("")[1], "blank")
        self.assertEqual(cl.parse_date(float("nan"))[1], "blank")
        self.assertEqual(cl.parse_date("31.02.26")[1], "invalid")
        self.assertEqual(cl.parse_date(12.0)[1], "invalid")

    def test_parse_number(self):
        v, s = cl.parse_number(pd.Series(["1,200", "x", None, 5]))
        self.assertEqual(list(s), ["ok", "invalid", "blank", "ok"])
        self.assertEqual(v.iloc[0], 1200.0)


class MetricsAndStorageTests(unittest.TestCase):
    def test_metrics_and_roundtrip(self):
        tmp = tempfile.mkdtemp()
        p = os.path.join(tmp, "t.xlsx")
        build(p, [order("A", dt.datetime(2026, 11, 1), blr=5), order("B", dt.datetime(2026, 11, 1))],
              [["A", "RED", "10.11.26", 5, None, None, None]])
        res = cl.process_workbook(p, today=TODAY)
        d = M.scope(M.enrich(res.df, TODAY))
        k = M.kpis(d, 12)
        self.assertEqual((k["total"], k["delivered"], k["wip"], k["wip_over"]), (2, 1, 1, 1))
        self.assertEqual(k["avg_lead_completed"], 9)
        self.assertEqual(M.critical_wip(d, 12).iloc[0]["age_days"], 33)
        s = storage.Store(storage.LocalBackend(os.path.join(tmp, "data")))
        s.publish(res.df, res.report, "t")
        s.publish(res.df, res.report, "t2")
        df, meta = s.load_current()
        self.assertEqual(len(df), len(res.df))
        self.assertGreaterEqual(len(s.list_versions()), 1)
        self.assertTrue(len(report.build_excel_report(res)) > 1000)


if __name__ == "__main__":
    unittest.main()
