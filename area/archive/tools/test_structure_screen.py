"""Run with python area/tools/test_structure_screen.py -v, no ABC required."""
import csv
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import run_flow
import run_compare
import structure_screen as screen
from truth_study.initial import CACHE, TABLES, initial_aigs
from structural_inputs import verified_roots


class InitialAIGTests(unittest.TestCase):
    def test_all_live_and_cached(self):
        with (CACHE.parent / "metrics.csv").open(newline="") as f:
            expected = {(r["case"], r["variant"]): (int(r["A"]), int(r["L"]))
                        for r in csv.DictReader(f)}
        self.assertEqual(set(screen.BENCHES), set(screen.lib.bench_set("test")))
        self.assertEqual(len(expected), 21)
        for bench in screen.BENCHES:
            truth = TABLES / f"{bench}.truth"
            live = list(initial_aigs(bench, truth))
            self.assertEqual(live, list(initial_aigs(bench, truth, cached=True)), bench)
            for name, _, area, depth in live:
                self.assertEqual(expected.pop((bench, name)), (area, depth))
        self.assertFalse(expected)

    def test_changed_truth_fails_live_and_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "ex275.truth"
            raw = (TABLES / file.name).read_bytes()
            file.write_bytes(bytes([raw[0] ^ 1]) + raw[1:])
            for cached in (True, False):
                with self.assertRaisesRegex(ValueError, "bad rows"):
                    list(initial_aigs("ex275", file, cached))
            with self.assertRaises(ValueError):
                verified_roots(CACHE, "ex275", file)

    def test_flow_starts_and_external_roots(self):
        truth = TABLES / "ex281.truth"
        with tempfile.TemporaryDirectory() as tmp:
            case = Path(tmp)
            original = run_flow.structural_starts("ex281", truth, case, [], cec=False)
            self.assertEqual(len(original), 2)
            self.assertTrue(all(p.is_file() for p in original))
            run_flow.write_inputs(case / "round1", original)
            self.assertEqual(len(list((case / "round1/inputs").glob("*.aig"))), 2)
            with patch.object(run_flow, "measure", return_value=(30, 130, original[0])), \
                    patch.object(screen.lib, "check", return_value="ok") as check:
                roots = run_flow.structural_starts("ex281", truth, case / "cached",
                                                   original[:1], live=False)
                self.assertEqual(len(roots), 2)
                self.assertEqual(roots[0], original[0])
                self.assertEqual(check.call_count, 2)
            with patch.object(run_flow, "measure", return_value=(10, 100, original[0])):
                self.assertEqual(run_flow.structural_starts(
                    "ex281", truth, case / "dominated", original[:1], cec=False), original[:1])
            with patch.object(screen.lib, "check", return_value="FAIL"):
                with self.assertRaisesRegex(ValueError, "equivalence check"):
                    run_flow.structural_starts("ex281", truth, case / "bad", [])

    def test_no_legacy_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            case = Path(tmp)
            with self.assertRaises(RuntimeError):
                run_flow.structural_starts("ex201", None, case, [])
            self.assertEqual(run_flow.structural_starts("ex201", None, case, ["external"]),
                             ["external"])
            folder = case / "ex297"
            folder.mkdir()
            (folder / "prepare.json").write_text(json.dumps({"screen_methods": ["old"]}))
            with self.assertRaises(SystemExit):
                run_compare.guard_inputs(SimpleNamespace(out=case, bench=["ex297"]))


if __name__ == "__main__":
    unittest.main()
