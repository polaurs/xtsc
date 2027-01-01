"""Check versioned command installation without touching the user's PATH."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

import install


class InstallTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="xtsc install ")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.bundle = self.root / "fixture"
        self.prefix = self.root / "prefix"
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.command = self.bin / install.EXE
        compiler = self.bundle / "stage2" / install.EXE
        compiler.parent.mkdir(parents=True)
        compiler.write_bytes(b"fixture")
        compiler.chmod(0o755)
        self.report = {"artifacts": {"stage2": {install.EXE: install.file_digest(compiler)}},
                       "sourceTreeSha256": "ab" * 32}
        (self.bundle / "report.json").write_text(json.dumps(self.report), encoding="utf-8")
        marker = self.bundle / install.RESOURCE_MARKER
        marker.parent.mkdir()
        marker.touch()

    def test_rejects_a_file_or_directory_in_place_of_a_command(self):
        self.command.write_bytes(b"mine")
        with self.assertRaisesRegex(ValueError, "non-symlink"):
            install.install(self.bundle, self.prefix, self.bin, "xtsc")
        self.assertEqual(self.command.read_bytes(), b"mine")
        with self.assertRaisesRegex(ValueError, "single command name"):
            install.install(self.bundle, self.prefix, self.bin, "../other")
        self.assertFalse(self.prefix.exists())

    def test_digest_mismatch_does_not_create_an_installation(self):
        (self.bundle / "stage2" / install.EXE).write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "digest"):
            install.install(self.bundle, self.prefix, self.bin, "xtsc")
        self.assertFalse(self.command.exists())
        self.assertFalse(self.prefix.exists())

    @unittest.skipUnless(install.os.name == "nt", "Windows directory sharing")
    @patch("install.time.sleep")
    def test_retry_temporary_lock_without_overwriting_a_version(self, sleep):
        staging = Mock()
        locked = PermissionError("directory busy")
        locked.winerror = 5
        staging.rename.side_effect = [locked, None]
        dest = self.root / "other"
        install.publish_version(staging, dest)
        self.assertEqual(staging.rename.call_count, 2)
        sleep.assert_called_once()
        dest.mkdir()
        staging.rename.side_effect = locked
        with self.assertRaises(PermissionError):
            install.publish_version(staging, dest)
        self.assertEqual(staging.rename.call_count, 3)

    @patch("install.subprocess.run")
    def test_package_check_requires_lock_only_for_bundles_with_packages(self, run):
        good = subprocess.CompletedProcess([], 0, '{"version":1,"success":true}', "")
        bad = subprocess.CompletedProcess([], 1, "", "unknown package")
        run.return_value = good
        install.check_resources(self.command, self.bundle)
        self.assertEqual(run.call_count, 2)
        demo = self.bundle / "sources/examples/packages/demo/main.xts"
        demo.parent.mkdir(parents=True)
        demo.touch()
        run.side_effect = [good, good, bad]
        with self.assertRaisesRegex(ValueError, "unknown package"):
            install.check_resources(self.command, self.bundle)
        self.assertEqual(run.call_args.args[0],
                         [str(self.command), str(demo), "--check", "--json", "--locked"])

    @patch("install.subprocess.run")
    def test_check_before_activation_and_idempotent_reinstall(self, run):
        old = self.root / "old"
        old.write_bytes(b"previous")
        try:
            self.command.symlink_to(old)
        except PermissionError as error:
            self.skipTest(f"requires permission to create temporary symlinks: {error}")

        good = subprocess.CompletedProcess([], 0, '{"version":1,"success":true}', "")
        bad = subprocess.CompletedProcess([], 1, "", "missing library")
        run.side_effect = [good, bad]
        with self.assertRaisesRegex(ValueError, "map.xts"):
            install.install(self.bundle, self.prefix, self.bin, "xtsc")
        self.assertEqual(self.command.resolve(), old)
        run.side_effect = None
        run.return_value = good
        for _ in range(2):
            version, command, digest = install.install(self.bundle, self.prefix, self.bin, "xtsc")
            self.assertEqual(command, self.command)
            self.assertEqual(command.resolve(), self.prefix / "versions" / version / "stage2" / install.EXE)
            self.assertEqual(digest, install.file_digest(command))
        self.assertFalse(list(self.bin.glob(".xtsc-install-*")))


if __name__ == "__main__":
    unittest.main()
