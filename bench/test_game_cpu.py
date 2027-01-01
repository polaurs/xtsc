"""Fast protocol checks. No compiler, Godot or Windows runtime required."""
from array import array
from pathlib import Path
import struct
import unittest
from unittest.mock import patch

import game_cpu as bench


class GameCpuTests(unittest.TestCase):
    def test_reference_values_and_matrix_orientation(self):
        a = array("f", [1, 2, -3])
        b = array("f", [4, -2, 1])
        for kind, expected in [
            ("cross", (-4, -13, -10)),
            ("transform", (4.75, -0.75, -2.75)),
            ("move", (1.0625, 1.96875, -2.984375)),
            ("allocate", (1, 2, -3)),
        ]:
            with self.subTest(kind=kind):
                self.assertEqual(bench.oracle(kind, a, b), struct.pack("<3f", *expected))

    def test_inputs_and_sphere_contact(self):
        a, b = bench.inputs(10000)
        self.assertEqual(bench.oracle("collide", a, b)[:3], bytes([1, 1, 0]))
        self.assertEqual(len(a), 30000)
        self.assertEqual(len(b), 30000)
        self.assertNotEqual(a, b)
        for smaller, larger in zip((a, b), bench.inputs(100000)):
            self.assertEqual(smaller, larger[:len(smaller)])

    def test_release_identity_and_complete_samples_are_required(self):
        metadata = {"dotnet": "10.0.3"}
        header = b"template_release 4.7.2-stable (official)\n"
        data = header + b"dotnet 10.0.3\n100\n200\n"
        self.assertEqual(bench.timings("csharp", data, b"", 2, metadata), [100, 200])
        for invalid in [data[len(header):], data.replace(b"10.0.3", b"10.0.4"),
                        data.replace(b"100", b"0"), data + b"300\n", data[:-4]]:
            with self.assertRaises(ValueError):
                bench.timings("csharp", invalid, b"", 2, metadata)
        with self.assertRaises(ValueError):
            bench.timings("xts", b"100\n", b"error", 1, None)

    def test_warmups_are_excluded_and_positions_are_balanced(self):
        programs = {name: Path(name) for name in ("xts", "cpp", "gdscript", "csharp")}
        order = []

        def sample(cmd, root):
            name = cmd[0].name
            order.append(name)
            out = b"template_release 4.7.2-stable (official)\n" if name in ("gdscript", "csharp") else b""
            if name == "csharp":
                out += b"dotnet 10.0.3\n"
            first = 5 * (order.count(name) - 1) + 1
            out += b"999999999\n999999999\n"
            out += b"".join(b"%d\n" % (i * 1000000) for i in range(first, first + 5))
            return {"peakWorkingSetMiB": 3}, out, b""

        with patch.object(bench, "fixture", return_value={}), patch.object(bench, "measured", sample), \
                patch("builtins.print"):
            case = bench.run_case(Path("."), programs, "move", 10000, 8, 5, {"dotnet": "10.0.3"}, False)
        for index, name in enumerate(programs):
            self.assertCountEqual(order[index::4], list(programs) * 2)
            row = case["results"][name]
            self.assertEqual(row["medianMs"], 20.5)
            self.assertEqual(row["p95Ms"], 38)
            self.assertEqual(len(row["batches"]), 8)
            self.assertEqual(row["medianPeakWorkingSetMiB"], 3)


if __name__ == "__main__":
    unittest.main()
