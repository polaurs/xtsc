import copy
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import bootstrap
import self_host
import windows_seed
from verify_candidate import verify_build_history
from verify_windows_recovery import verify_recovery


class WindowsSeedTests(unittest.TestCase):
    def test_locked_archive_and_golden_inputs_are_complete(self):
        entry = bootstrap.verify(windows_seed.NAME, check_tools=False, check_binary=self_host.WINDOWS)
        self.assertEqual(bootstrap.file_digest(bootstrap.checked_path(entry["binary"])), entry["binarySha256"])
        self.assertEqual(entry["toolchain"]["target"], "x86_64-pc-windows-msvc")
        self.assertEqual(entry["llvmMingw"]["archiveSha256"], self_host.LLVM_MINGW_SHA256)
        self.assertEqual(entry["llvmMingw"]["native"]["architecture"], "x86_64")
        self.assertIn("<bin>/x86_64-w64-windows-gnu.cfg", entry["llvmMingw"]["native"]["clang"])
        for files, directory in (("goldenInputs", bootstrap.CORPUS / "windows"),
                                 ("goldens", bootstrap.BOOTSTRAP / "goldens" / windows_seed.NAME)):
            self.assertEqual(entry[files], {p.name: bootstrap.file_digest(p) for p in directory.iterdir() if p.is_file()})
        with self.assertRaisesRegex(ValueError, "already pinned"):
            bootstrap.new_seed(windows_seed.NAME)

    def test_rebuild_refuses_mismatched_build_tools_or_binary_before_publication(self):
        entry = bootstrap.read_lock()["seeds"][windows_seed.NAME]
        with patch.object(windows_seed, "build_tools", return_value=dict(entry["toolchain"], linkerSha256="other")):
            with self.assertRaisesRegex(ValueError, "build tools or flags"):
                windows_seed.verify_build_tools(entry)
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "recovered.exe"
            output.write_bytes(b"keep")
            wrong = Path(tmp) / "wrong.exe"
            wrong.write_bytes(b"not the locked binary")
            with patch.object(windows_seed, "compile_seed", return_value=wrong), \
                    patch.object(bootstrap, "goldens") as goldens:
                with self.assertRaisesRegex(ValueError, "differs from the pinned binary"):
                    windows_seed.rebuild(windows_seed.NAME, entry, output)
                goldens.assert_not_called()
            self.assertEqual(output.read_bytes(), b"keep")

    def test_installed_toolchain_digest_covers_headers_and_extra_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            compiler = root / "bin/clang.exe"
            compiler.parent.mkdir()
            compiler.write_bytes(b"fake")
            header = root / "include/sdk.h"
            header.parent.mkdir()
            header.write_bytes(b"v1")
            entry = {"llvmMingw": {"treeSha256": windows_seed.tree_digest(root)}}
            with patch.object(windows_seed.shutil, "which", return_value=str(compiler)):
                self.assertEqual(windows_seed.installed_clang(entry, {"PATH": ""}), compiler.resolve())
                header.write_bytes(b"v2")
                with self.assertRaisesRegex(ValueError, "tree differs"):
                    windows_seed.installed_clang(entry, {"PATH": ""})
                header.write_bytes(b"v1")
                compiler.with_name("clang.cfg").write_text("override")
                with self.assertRaisesRegex(ValueError, "tree differs"):
                    windows_seed.installed_clang(entry, {"PATH": ""})

    def test_history_requires_separate_windows_stage1_link(self):
        first = "seed emits stage1 C"
        steps = [(first, 0, "--no-cache"), ("link stage1", 0, "-static")]
        for stage in ("stage2", "stage3"):
            steps += [(f"build {stage}", 0, "--no-cache"), (f"emit {stage} C", 0, "--no-cache"),
                      (f"check with {stage}", 0, "--json"), (f"reject invalid source with {stage}", 1, "--json"),
                      (f"run std example with {stage}", 0, "--no-cache"),
                      (f"run slice example with {stage}", 42, "--no-cache"),
                      (f"run record composition example with {stage}", 0, "--no-cache")]
        history = [{"step": step, "exitCode": code, "args": [flag], "stderrSha256": bootstrap.digest(b"")}
                   for step, code, flag in steps]
        verify_build_history({"steps": history}, "recovery", first)
        history[1]["args"] = []
        with self.assertRaisesRegex(ValueError, "invalid step for link stage1"):
            verify_build_history({"steps": history}, "recovery", first)

    @unittest.skipUnless(self_host.WINDOWS, "Windows native host environment")
    def test_isolated_path_preserves_windows_machine_identity(self):
        import subprocess
        import sys
        from verify_windows_recovery import isolated_environment
        with tempfile.TemporaryDirectory() as tmp:
            env = isolated_environment(Path(tmp))
            self.assertEqual(Path(env["PATH"]), Path(os.environ["SystemRoot"]) / "System32")
            host = subprocess.check_output([sys.executable, "-E", "-s", "-c", "import platform;print(platform.machine())"],
                                           cwd=tmp, env=env)
            self.assertEqual(host.strip(), b"AMD64")

    def test_do_not_replace_existing_recovery_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            marker = directory / "keep"
            marker.write_bytes(b"old")
            with self.assertRaisesRegex(ValueError, "already exists"):
                verify_recovery(None, None, directory, False)
            self.assertEqual(marker.read_bytes(), b"old")

    @unittest.skipUnless(self_host.WINDOWS, "Windows bootstrap selection")
    def test_bad_lock_or_toolchain_does_not_start_cargo_or_publish(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(self_host, "workspace_seed") as workspace, \
                patch.object(self_host, "native_toolchain") as probe:
            root = Path(tmp)
            output = root / "output"
            archive = root / "bad.zip"
            archive.write_bytes(b"wrong")
            with self.assertRaisesRegex(ValueError, "official"):
                self_host.build_bundle(output, self_host.DEFAULT_SEED, None, llvm_mingw=archive)
            entry = copy.deepcopy(bootstrap.read_lock()["seeds"][windows_seed.NAME])
            entry["binarySha256"] = "0" * 64
            lock = root / "seed.lock"
            lock.write_text(json.dumps({"version": 1, "seeds": {windows_seed.NAME: entry}}))
            with patch.object(bootstrap, "LOCK", lock), self.assertRaisesRegex(ValueError, "binary digest mismatch"):
                self_host.build_bundle(output, self_host.DEFAULT_SEED, None)
            workspace.assert_not_called()
            probe.assert_not_called()
            self.assertFalse(output.exists())
            self.assertFalse(list(root.glob(".xts-self-host-*")))

    @unittest.skipUnless(self_host.WINDOWS, "Windows native toolchain probe")
    def test_clang_identity_survives_different_directory_case(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp) / "Toolchain/bin"
            directory.mkdir(parents=True)
            cc = directory / "clang.exe"
            for name in ("clang.exe", "clang-23.exe", "ld.lld.exe"):
                (directory / name).write_bytes(b"test")
            reported = directory.as_posix().swapcase()
            version = f"clang version 23.1.7\nInstalledDir: {reported}\nConfiguration file: {reported}/target.cfg"
            with patch.object(self_host.subprocess, "run") as probe:
                probe.side_effect = [self_host.subprocess.CompletedProcess([], 0, stdout=out)
                                     for out in ("x86_64-w64-windows-gnu", version, "LLD 23")]
                _, actual = self_host.native_toolchain({"PATH": ""}, cc)
            self.assertEqual(actual["clang"], version.replace(reported, "<bin>"))

    @unittest.skipUnless(self_host.WINDOWS, "Windows Rust seed execution")
    def test_windows_goldens_ignore_only_the_temporary_root(self):
        entry = bootstrap.verify(windows_seed.NAME, check_tools=False)
        with tempfile.TemporaryDirectory(prefix="golden 中文 ") as tmp, patch.object(tempfile, "tempdir", tmp):
            bootstrap.goldens(windows_seed.NAME, entry=entry)
            changed = copy.deepcopy(entry)
            changed["goldens"]["slice.c"] = "0" * 64
            with self.assertRaisesRegex(ValueError, "golden mismatch"):
                bootstrap.goldens(windows_seed.NAME, entry=changed)
            changed = copy.deepcopy(entry)
            changed["goldenInputs"]["inference.xts"] = "0" * 64
            with self.assertRaisesRegex(ValueError, "corpus digest mismatch"):
                bootstrap.goldens(windows_seed.NAME, entry=changed)


if __name__ == "__main__":
    unittest.main()
