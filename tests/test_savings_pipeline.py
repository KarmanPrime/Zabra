#!/usr/bin/env python3
"""Savings pipeline wiring checks: Paths defaults and encode-complete order."""
import ast
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import zabra


class PathsSavingsTests(unittest.TestCase):
    def test_savings_path_defaults_next_to_events(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            paths = zabra.Paths(root / "config.json", {})
            self.assertEqual(paths.savings_path,
                             (root / "savings.json").resolve())
            self.assertEqual(paths.savings_path.parent, paths.events_path.parent)
            self.assertEqual(paths.savings_path.name, "savings.json")
            self.assertEqual(paths.events_path.name, "events.jsonl")

    def test_savings_path_honors_config_override(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            override = root / "elsewhere" / "custom-savings.json"
            paths = zabra.Paths(root / "config.json",
                                {"savings_path": str(override)})
            self.assertEqual(paths.savings_path, override.resolve())


def _is_add_saved_call(node):
    return (isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "add_saved"
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "savings")


def _is_kept_encode_event_call(node):
    return (isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "event"
            and len(node.args) >= 2
            and isinstance(node.args[1], ast.Constant)
            and node.args[1].value == "KEPT_ENCODE")


class RemovedBranchTests(unittest.TestCase):
    def test_add_saved_precedes_kept_encode_in_removed_branch(self):
        tree = ast.parse((ROOT / "zabra.py").read_text(encoding="utf-8"))
        pipeline = next(node for node in tree.body
                        if isinstance(node, ast.ClassDef)
                        and node.name == "Pipeline")
        process = next(node for node in pipeline.body
                       if isinstance(node, ast.FunctionDef)
                       and node.name == "process")
        removed_if = next((node for node in ast.walk(process)
                           if isinstance(node, ast.If)
                           and isinstance(node.test, ast.Name)
                           and node.test.id == "removed"), None)
        self.assertIsNotNone(removed_if)
        body_nodes = [node for stmt in removed_if.body
                      for node in ast.walk(stmt)]
        add_lines = [node.lineno for node in body_nodes
                     if _is_add_saved_call(node)]
        event_lines = [node.lineno for node in body_nodes
                       if _is_kept_encode_event_call(node)]
        self.assertEqual(len(add_lines), 1)
        self.assertEqual(len(event_lines), 1)
        self.assertLess(add_lines[0], event_lines[0])
        all_add_lines = [node.lineno for node in ast.walk(process)
                         if _is_add_saved_call(node)]
        self.assertEqual(all_add_lines, add_lines)


if __name__ == "__main__":
    unittest.main()
