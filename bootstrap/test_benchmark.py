import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import benchmark


class BenchmarkTests(unittest.TestCase):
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
