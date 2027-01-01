import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import self_host


class BundleTests(unittest.TestCase):
    @unittest.skipIf(self_host.WINDOWS, "macOS seed replay")
    def test_additional_toolchain_requires_exact_identity_and_original_seed(self):
        entry = self_host.verify("seed-v3-switch", check_tools=False)
        extra = entry["additionalNativeToolchains"][0]
        original = self_host.locked_seed("seed-v3-switch", entry["toolchain"], entry=entry)
        self.assertEqual(self_host.locked_seed("seed-v3-switch", extra, entry=entry), original)
        for field in extra:
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "native toolchain"):
                self_host.locked_seed("seed-v3-switch", {**extra, field: "changed"}, entry=entry)
        with self.assertRaisesRegex(ValueError, "compiler changed"):
            self_host.locked_seed("seed-v3-switch", extra, entry={**entry, "binarySha256": "changed"})

    def test_previous_stage_rejects_changed_artifacts_runtime_and_toolchain(self):
        with tempfile.TemporaryDirectory() as temporary:
            bundle = Path(temporary)
            source = bundle / "sources"
            self_host.source_manifest(self_host.ROOT, source)
            runtime = source / "src/runtime/format.c"
            original_runtime = runtime.read_bytes()
            for stage in ("stage2", "stage3"):
                directory = bundle / stage
                directory.mkdir()
                for name in self_host.REQUIRED_ARTIFACTS:
                    (directory / name).write_bytes(name.encode())
                (directory / self_host.EXE).chmod(0o755)
            files = self_host.source_manifest(source)
            identity = {"clang": "fixture"}
            seed = {"name": "seed-fixture"}
            report = {
                "version": 1,
                "toolchain": identity,
                "seed": seed,
                "sourceFiles": files,
                "sourceTreeSha256": self_host.digest(self_host.json_bytes(files)),
                "runtimeSha256": self_host.runtime_digest(files),
                "artifacts": self_host.verify_pair(bundle),
            }
            (bundle / "report.json").write_bytes(self_host.json_bytes(report))
            binary, origin, inherited_seed, keyword = self_host.previous_stage(bundle, identity)
            self.assertEqual(binary, self_host.EXE.encode())
            self.assertEqual(origin["sha256"], self_host.digest(binary))
            self.assertEqual(inherited_seed, seed)
            self.assertEqual(keyword, "function")

            report["resourceLayout"] = 1
            (bundle / "report.json").write_bytes(self_host.json_bytes(report))
            with self.assertRaisesRegex(ValueError, "resource layout marker"):
                self_host.previous_stage(bundle, identity)
            marker = bundle / self_host.RESOURCE_MARKER
            marker.mkdir()
            with self.assertRaisesRegex(ValueError, "resource layout marker"):
                self_host.previous_stage(bundle, identity)
            marker.rmdir()
            marker.touch()
            self.assertEqual(self_host.previous_stage(bundle, identity)[0], self_host.EXE.encode())

            with self.assertRaisesRegex(ValueError, "native toolchain"):
                self_host.previous_stage(bundle, {"clang": "changed"})
            runtime.write_bytes(original_runtime + b"\n")
            with self.assertRaisesRegex(ValueError, "runtime digest mismatch"):
                self_host.previous_stage(bundle, identity)
            runtime.write_bytes(original_runtime)

            for name in ("demo/xts.json", "demo/xts.lock", "geometry/xts.json"):
                path = source / "examples/packages" / name
                original = path.read_bytes()
                path.write_bytes(original + b"\n")
                with self.subTest(name=name), self.assertRaisesRegex(ValueError, "digest mismatch"):
                    self_host.previous_stage(bundle, identity)
                path.write_bytes(original)

            (bundle / "stage2" / self_host.EXE).write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "stage2/stage3 mismatch in xtsc"):
                self_host.previous_stage(bundle, identity)
            (bundle / "stage3" / self_host.EXE).write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "artifact digest mismatch"):
                self_host.previous_stage(bundle, identity)

    def test_existing_output_is_preserved_before_any_build(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "result"
            path.mkdir()
            marker = path / "current"
            marker.write_bytes(b"keep")
            with self.assertRaisesRegex(ValueError, "output directory already exists"):
                self_host.build_bundle(path, self_host.DEFAULT_SEED, None)
            self.assertEqual(marker.read_bytes(), b"keep")

    def test_upgrade_compares_two_builds_generated_by_the_new_emitter(self):
        def invoke(command, *, expected, source, **_options):
            if source.name == "stage1-input":
                self.assertIn(b"function main()", (source / self_host.ENTRY).read_bytes())
            else:
                self.assertTrue((source.parent / self_host.RESOURCE_MARKER).is_file())
            if "-o" in command:
                output = Path(command[command.index("-o") + 1])
                emitter = Path(command[0]).read_bytes()
                output.write_bytes(b"candidate" if emitter == b"old" else b"new")
                if output.name == self_host.EXE:
                    output.chmod(0o755)
                return b""
            if command[1] == "run":
                return {
                    "examples/main.xts": b"sum=15\n",
                    "examples/codegen.xts": b"",
                    "examples/composition.xts": b"3\n",
                }[command[2]]
            diagnostics = [{"code": "type_mismatch"}] if expected else []
            return self_host.json_bytes({"version": 1, "success": expected == 0, "diagnostics": diagnostics})

        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "output"
            source = Path(temporary) / "sources"
            self_host.source_manifest(self_host.ROOT, source)
            fixture = source / "examples/snapshot-fixture.xts"
            fixture.write_bytes(b"fn main(): i32 { return 0; }\n")
            old = (b"old", {"kind": "stage2"}, {"name": "fixture"}, "function")
            with patch.object(self_host, "native_toolchain", return_value=("clang", {})), \
                 patch.object(self_host, "previous_stage", return_value=old), \
                 patch.object(self_host, "invoke", side_effect=invoke):
                self_host.build_bundle(output, self_host.DEFAULT_SEED, Path("previous"), source_root=source)
            report = json.loads((output / "report.json").read_bytes())
            self.assertEqual(report["resourceLayout"], 1)
            self.assertEqual(report["functionKeyword"], "fn")
            self.assertEqual(report["sourceFiles"], self_host.source_manifest(source))
            self.assertEqual((output / "sources/examples/snapshot-fixture.xts").read_bytes(), fixture.read_bytes())
            self.assertEqual(report["stage1Sha256"], self_host.digest(b"candidate"))
            self.assertEqual(report["artifacts"]["stage2"][self_host.EXE], self_host.digest(b"new"))


if __name__ == "__main__":
    unittest.main()
