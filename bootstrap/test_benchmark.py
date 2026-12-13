import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import benchmark


class BenchmarkTests(unittest.TestCase):
    def test_native_measurements_distinguish_no_cache_and_verified_hits(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            program = directory / "program"
            calls = []

            def sample(command, cwd, env):
                calls.append(command)
                if "--check" in command:
                    return (2, 100), SimpleNamespace(stdout='{"success":true}', stderr="")
                program.write_bytes(b"program")
                trace = ""
                if "--cache-dir" in command:
                    cache = command[command.index("--cache-dir") + 1]
                    mode = "hit" if sum(cache in call for call in calls) > 1 else "miss"
                    trace = f"xtsc: C/ABI cache {mode}\nxtsc: object cache {mode}\n"
                return (5, 200), SimpleNamespace(stdout="", stderr=trace)

            def workload(cache):
                return benchmark.native_workload(
                    ["xtsc", "main.xts"], ["xtsc", "main.xts", "--check"], [str(program)],
                    "ok", directory, 2, directory, {}, measure_cache=cache)

            with patch.object(benchmark, "native_sample", side_effect=sample), \
                    patch.object(benchmark, "run", return_value=SimpleNamespace(stdout="ok")):
                plain = workload(False)
                self.assertEqual(plain["buildNoCache"]["samplesMs"], [5, 5])
                self.assertEqual(plain["check"]["compilerPeakWorkingSetBytes"], 100)
                self.assertEqual(plain["buildNoCache"]["compilerPeakWorkingSetBytes"], 200)
                self.assertNotIn("buildWarmCache", plain)
                self.assertNotIn("buildColdCache", plain)
                self.assertTrue(all("--cache-dir" not in call for call in calls))
                cached = workload(True)
                self.assertEqual(cached["buildWarmCache"]["count"], 2)
                self.assertEqual(cached["buildColdCache"]["count"], 2)
                self.assertEqual(cached["verifiedCacheHits"], {"emission": 2, "object": 2})
                self.assertEqual(plain["artifactSha256"], cached["artifactSha256"])

    def test_windows_does_not_time_an_incremental_fallback_as_a_hit(self):
        with patch.object(benchmark, "WINDOWS", True):
            with self.assertRaisesRegex(ValueError, "whole-program"):
                benchmark.benchmark_bundle(Path("unused"), 1, Path("unused"), incremental=True)

    def test_split_timings_require_all_phases_and_convert_to_milliseconds(self):
        trace = "xtsc: split us: preprocess=1200 snapshot=14 toolchain=90000 objects=0 link=42"
        phases = {"preprocess": 1.2, "snapshot": 0.014, "toolchain": 90, "objects": 0, "link": 0.042}
        self.assertEqual(benchmark.parse_split_timings(trace), (phases, None))
        for name in ("lld-archive", "clang"):
            self.assertEqual(benchmark.parse_split_timings(trace + " linker=" + name), (phases, name))
        for invalid in (trace.split(" link=")[0], trace + " extra", trace.replace("14", "-1"),
                        trace + " linker=unknown", ""):
            with self.assertRaisesRegex(ValueError, "invalid split timing"):
                benchmark.parse_split_timings(invalid)

    def test_failed_check_json_cannot_contribute_a_fast_sample(self):
        error = SimpleNamespace(stdout='{"success":false}', stderr="")
        with patch.object(benchmark, "native_sample", return_value=((1, None), error)):
            with self.assertRaisesRegex(ValueError, "unexpected check result"):
                benchmark.check_sample(["xtsc", "main.xts"], None, None)

    def test_checkpoint_does_not_overwrite_native_artifacts(self):
        def fake_run(command, **options):
            if "-o" in command:
                artifact = Path(command[command.index("-o") + 1])
                artifact.write_bytes(b"native")
                return SimpleNamespace(stdout="built")
            artifact = Path(command[0])
            if artifact.name.startswith("program-"):
                self.assertEqual(artifact.read_bytes(), b"native")
                lines = int(artifact.name.removeprefix("program-"))
                return SimpleNamespace(stdout=str(lines // 50 - 4) * 50)
            return SimpleNamespace(stdout="checked")

        with tempfile.TemporaryDirectory() as temporary:
            report_path = Path(temporary) / "report.json"
            entry = {"binary": "seeds/seed-v0/xtsc", "binarySha256": "test", "toolchain": {}}
            with patch.object(benchmark, "run", side_effect=fake_run), patch.object(benchmark, "benchmark_cache", return_value={}):
                report = benchmark.benchmark(entry, 1, False, report_path)
            self.assertEqual(report["workloads"]["build10000"]["artifactBytes"], 6)
            self.assertEqual(report["workloads"]["build100000"]["artifactBytes"], 6)
            self.assertEqual(json.loads(report_path.read_text())["workloads"]["build100000"]["artifactBytes"], 6)

    def test_hot_cache_requires_a_confirmed_hit(self):
        with patch.object(benchmark, "run", return_value=SimpleNamespace(stdout="built")):
            with self.assertRaisesRegex(ValueError, "did not hit"):
                benchmark.measured(["compiler"], require_cache_hit=True)
        with patch.object(benchmark, "run", return_value=SimpleNamespace(stdout="built (cached)")):
            self.assertGreaterEqual(benchmark.measured(["compiler"], require_cache_hit=True), 0)


if __name__ == "__main__":
    unittest.main()
