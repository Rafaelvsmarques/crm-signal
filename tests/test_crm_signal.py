import csv
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from crm_signal import ROOT, FIELDS, ValidationError, aggregate, create_report, read_leads, to_utc

SNAPSHOT = to_utc("2026-12-18T12:00:00Z")
HEADER = ",".join(FIELDS)+"\n"


class ReportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dataset = read_leads(ROOT/"data"/"leads.csv")
        cls.report = create_report(cls.dataset, SNAPSHOT)

    def test_dedup_ground_truth(self):
        self.assertEqual(self.dataset.rows, 14)
        self.assertEqual(self.dataset.duplicate_rows, 2)
        self.assertEqual(len(self.dataset.leads), 12)
        self.assertEqual(self.report["future_leads_excluded"], 1)

    def test_funnel_ground_truth(self):
        m = self.report["overall"]
        self.assertEqual((m["created"], m["reached_qualified"], m["reached_demo"], m["won"], m["lost"], m["active"]), (11, 8, 6, 3, 3, 5))
        self.assertEqual(m["created_to_won_pct"], 27.27)
        self.assertEqual(m["closed_win_rate_pct"], 50)
        self.assertEqual(m["created_to_qualified_pct"], 72.73)
        self.assertEqual(m["qualified_to_demo_pct"], 75)
        self.assertEqual(m["demo_to_won_pct"], 50)

    def test_current_stage_partition(self):
        m = self.report["overall"]
        self.assertEqual(m["current_stages"], {"new": 2, "qualified": 1, "demo": 2, "won": 3, "lost": 3})
        self.assertEqual(sum(m["current_stages"].values()), m["created"])

    def test_cohort_ground_truth(self):
        a, b = [self.report["by_creation_month_utc"][m] for m in ("2026-11", "2026-12")]
        self.assertEqual((a["created"], a["won"], a["created_to_won_pct"]), (5, 2, 40))
        self.assertEqual((b["created"], b["won"], b["created_to_won_pct"]), (6, 1, 16.67))
        self.assertEqual(a["reached_demo"]+b["reached_demo"], 6)

    def test_future_resolution_excluded(self):
        before = self.report["overall"]
        after = create_report(self.dataset, to_utc("2026-12-21T12:00:00Z"))["overall"]
        self.assertEqual((before["won"], after["won"]), (3, 4))
        self.assertEqual(after["created"], 12)

    def test_aggregate_only(self):
        self.assertNotIn("L-001", json.dumps(self.report))
        self.assertNotIn("lead_id", json.dumps(self.report))
        self.assertEqual(sum(row["created"] for row in self.report["by_source"].values()), 11)

    def test_empty_denominators(self):
        m = aggregate([], SNAPSHOT)
        self.assertIsNone(m["created_to_won_pct"])
        self.assertIsNone(m["closed_win_rate_pct"])

    def test_timezones_normalize(self):
        self.assertEqual(to_utc("2026-12-18T09:00:00-03:00"), SNAPSHOT)


class InputTests(unittest.TestCase):
    def create(self, content):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        path = Path(d.name)/"input.csv"
        path.write_text(content, encoding="utf-8")
        return path

    def test_conflicting_duplicate_rejected(self):
        p = self.create(HEADER + "L-1,event,2026-11-01T00:00:00Z,,,,\nL-1,partner,2026-11-01T00:00:00Z,,,,\n")
        with self.assertRaisesRegex(ValidationError, "line 3.*conflicting duplicate"):
            read_leads(p)

    def test_normalized_duplicate(self):
        p = self.create(HEADER + "L-1,EVENT,2026-11-01T00:00:00Z,,,,\nL-1,event,2026-10-31T21:00:00-03:00,,,,\n")
        self.assertEqual(read_leads(p).duplicate_rows, 1)

    def test_no_sensitive_columns(self):
        p = self.create(HEADER.strip()+",email\n")
        with self.assertRaisesRegex(ValidationError, "exactly"):
            read_leads(p)

    def test_invalid_id(self):
        p = self.create(HEADER + "user@example.org,event,2026-11-01T00:00:00Z,,,,\n")
        with self.assertRaisesRegex(ValidationError, "synthetic ID"):
            read_leads(p)

    def test_invalid_source(self):
        p = self.create(HEADER + "L-1,unknown_private_tag,2026-11-01T00:00:00Z,,,,\n")
        with self.assertRaisesRegex(ValidationError, "unrecognized"):
            read_leads(p)

    def test_naive_timestamp_rejected(self):
        with self.assertRaisesRegex(ValidationError, "time zone"):
            to_utc("2026-12-18T12:00:00")

    def test_invalid_offset_rejected(self):
        for bad in ("2026-12-18T12:00:00+00:60", "2026-12-18T12:00:00-02:99"):
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                to_utc(bad)

    def test_out_of_order_rejected(self):
        p = self.create(HEADER + "L-1,event,2026-11-02T00:00:00Z,2026-11-01T00:00:00Z,,,\n")
        with self.assertRaisesRegex(ValidationError, "chronological"):
            read_leads(p)

    def test_skipped_milestone(self):
        p = self.create(HEADER + "L-1,event,2026-11-01T00:00:00Z,,2026-11-02T00:00:00Z,,\n")
        with self.assertRaisesRegex(ValidationError, "cannot skip"):
            read_leads(p)

    def test_inconsistent_terminal_outcome(self):
        p = self.create(HEADER + "L-1,event,2026-11-01T00:00:00Z,2026-11-02T00:00:00Z,2026-11-03T00:00:00Z,2026-11-04T00:00:00Z,2026-11-05T00:00:00Z\n")
        with self.assertRaisesRegex(ValidationError, "mutually exclusive"):
            read_leads(p)

    def test_cli_and_exports(self):
        with tempfile.TemporaryDirectory() as folder:
            json_path, csv_path = Path(folder)/"report.json", Path(folder)/"cohorts.csv"
            result = subprocess.run([sys.executable, str(ROOT/"crm_signal.py"), "--as-of", SNAPSHOT.isoformat(),
                                     "--format", "json", "--export-json", str(json_path),
                                     "--export-cohorts", str(csv_path)], capture_output=True, text=True, check=True)
            self.assertEqual(json.loads(result.stdout), json.loads(json_path.read_text()))
            with csv_path.open(newline="") as handle:
                self.assertEqual(list(csv.DictReader(handle))[0]["won"], "2")

    def test_cli_blocks_input_overwrite(self):
        p = self.create(HEADER)
        original = p.read_text()
        result = subprocess.run([sys.executable, str(ROOT/"crm_signal.py"), "--input", str(p),
                                 "--export-json", str(p)], capture_output=True)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(p.read_text(), original)

    def test_cli_blocks_hardlink_to_input_and_between_outputs(self):
        p = self.create(HEADER)
        initial = p.read_bytes()
        alias = p.with_name("alias.json")
        try:
            os.link(p, alias)
        except OSError as exc:
            self.skipTest(f"Filesystem does not support hardlinks: {exc}")
        cmd = [sys.executable, str(ROOT/"crm_signal.py"), "--input", str(p)]
        proc = subprocess.run(cmd + ["--export-json", str(alias)], capture_output=True, text=True)
        self.assertEqual((proc.returncode, p.read_bytes()), (2, initial))
        out = p.with_name("report.json")
        out.write_text("prior report")
        duplicate = out.with_name("cohorts.csv")
        os.link(out, duplicate)
        proc = subprocess.run(cmd + ["--export-json", str(out), "--export-cohorts", str(duplicate)], capture_output=True, text=True)
        self.assertEqual((proc.returncode, out.read_text()), (2, "prior report"))


if __name__ == "__main__":
    unittest.main()
