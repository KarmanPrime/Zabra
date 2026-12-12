#!/usr/bin/env python3
"""Savings counter checks: GB formatting, backfill and increments."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import savings


def write_events(path, records):
    lines = []
    for record in records:
        if isinstance(record, str):
            lines.append(record)
        else:
            lines.append(json.dumps(record))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def kept_encode(size_src, size_dst, note=""):
    return {"event": "KEPT_ENCODE", "note": note,
            "size_src": size_src, "size_dst": size_dst}


class FormatGbTests(unittest.TestCase):
    def test_known_values(self):
        self.assertEqual(savings.SAVINGS_FILE_NAME, "savings.json")
        self.assertEqual(savings.format_gb(0), "0.0 GB")
        self.assertEqual(savings.format_gb(13312000000), "12.4 GB")
        self.assertEqual(
            savings.format_gb(int(1234.56 * 1024 ** 3)), "1,234.6 GB")

    def test_invalid_values(self):
        for value in (None, -1, -1024 ** 3, "12", [], {}):
            with self.subTest(value=value):
                self.assertEqual(savings.format_gb(value), "0.0 GB")


class LoadTotalTests(unittest.TestCase):
    def test_backfill_counts_only_saved_kept_encodes(self):
        with tempfile.TemporaryDirectory() as td:
            savings_path = Path(td) / savings.SAVINGS_FILE_NAME
            events_path = Path(td) / "events.jsonl"
            write_events(events_path, [
                kept_encode(1000, 400),
                kept_encode(500, 500),
                kept_encode(300, 900),
                kept_encode(10000, 1, note="original kept by setting"),
                {"event": "KEPT_SOURCE", "note": "",
                 "size_src": 10000, "size_dst": 1},
                {"event": "ENCODE_OK", "note": "",
                 "size_src": 10000, "size_dst": 1},
                "{broken",
                "",
                kept_encode("900", 100),
                kept_encode(2000, 500),
            ])
            self.assertEqual(savings.load_total(savings_path, events_path),
                             2100)
            self.assertEqual(
                json.loads(savings_path.read_text(encoding="utf-8")),
                {"version": 1, "total_bytes": 2100})

    def test_existing_savings_wins_over_events(self):
        with tempfile.TemporaryDirectory() as td:
            savings_path = Path(td) / savings.SAVINGS_FILE_NAME
            events_path = Path(td) / "events.jsonl"
            savings_path.write_text(
                json.dumps({"version": 1, "total_bytes": 777}),
                encoding="utf-8")
            write_events(events_path, [kept_encode(1000, 400),
                                       kept_encode(2000, 500)])
            self.assertEqual(savings.load_total(savings_path, events_path),
                             777)
            self.assertEqual(
                json.loads(savings_path.read_text(encoding="utf-8")),
                {"version": 1, "total_bytes": 777})

    def test_corrupt_savings_falls_back_to_backfill(self):
        with tempfile.TemporaryDirectory() as td:
            savings_path = Path(td) / savings.SAVINGS_FILE_NAME
            events_path = Path(td) / "events.jsonl"
            savings_path.write_text("{broken", encoding="utf-8")
            write_events(events_path, [kept_encode(1000, 400)])
            self.assertEqual(savings.load_total(savings_path, events_path),
                             600)
            self.assertEqual(
                json.loads(savings_path.read_text(encoding="utf-8")),
                {"version": 1, "total_bytes": 600})

    def test_missing_files_start_at_zero(self):
        with tempfile.TemporaryDirectory() as td:
            savings_path = Path(td) / savings.SAVINGS_FILE_NAME
            events_path = Path(td) / "events.jsonl"
            self.assertEqual(savings.load_total(savings_path, events_path),
                             0)
            self.assertEqual(
                json.loads(savings_path.read_text(encoding="utf-8")),
                {"version": 1, "total_bytes": 0})


class AddSavedTests(unittest.TestCase):
    def test_increments_and_persists(self):
        with tempfile.TemporaryDirectory() as td:
            savings_path = Path(td) / savings.SAVINGS_FILE_NAME
            events_path = Path(td) / "events.jsonl"
            savings_path.write_text(
                json.dumps({"version": 1, "total_bytes": 100}),
                encoding="utf-8")
            self.assertEqual(
                savings.add_saved(savings_path, events_path, 1000, 400),
                700)
            self.assertEqual(savings.load_total(savings_path, events_path),
                             700)

    def test_ignores_encode_not_smaller_than_source(self):
        with tempfile.TemporaryDirectory() as td:
            savings_path = Path(td) / savings.SAVINGS_FILE_NAME
            events_path = Path(td) / "events.jsonl"
            savings_path.write_text(
                json.dumps({"version": 1, "total_bytes": 100}),
                encoding="utf-8")
            self.assertEqual(
                savings.add_saved(savings_path, events_path, 400, 400),
                100)
            self.assertEqual(
                savings.add_saved(savings_path, events_path, 300, 400),
                100)
            self.assertEqual(savings.load_total(savings_path, events_path),
                             100)

    def test_missing_file_backfills_then_adds_once(self):
        with tempfile.TemporaryDirectory() as td:
            savings_path = Path(td) / savings.SAVINGS_FILE_NAME
            events_path = Path(td) / "events.jsonl"
            write_events(events_path, [kept_encode(1000, 400)])
            self.assertEqual(
                savings.add_saved(savings_path, events_path, 2000, 500),
                2100)
            self.assertEqual(savings.load_total(savings_path, events_path),
                             2100)
            self.assertEqual(
                json.loads(savings_path.read_text(encoding="utf-8")),
                {"version": 1, "total_bytes": 2100})


if __name__ == "__main__":
    unittest.main()
