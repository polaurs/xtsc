import contextlib
import io
import unittest
from pathlib import Path
from unittest.mock import patch

import verify_typecheck


class TypecheckArgumentTests(unittest.TestCase):
    def test_explicit_bootstrap_and_reference_remain_separate(self):
        args = verify_typecheck.parse_arguments([
            "--bootstrap", "stage2/xtsc",
            "--reference", "target/release/xtsc",
        ])
        self.assertEqual(args.bootstrap, Path("stage2/xtsc"))
        self.assertEqual(args.reference, Path("target/release/xtsc"))

    def test_compiler_alias_selects_only_the_bootstrap(self):
        args = verify_typecheck.parse_arguments(["--compiler", "stage2/xtsc"])
        self.assertEqual(args.bootstrap, Path("stage2/xtsc"))
        self.assertEqual(args.reference, verify_typecheck.DEFAULT_COMPILER)

    def test_bootstrap_and_compiler_cannot_conflict(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                verify_typecheck.parse_arguments([
                    "--bootstrap", "one/xtsc",
                    "--compiler", "two/xtsc",
                ])

    @patch.object(verify_typecheck, "WINDOWS", True)
    @patch.object(Path, "resolve", side_effect=OSError)
    def test_rust_windows_paths_preserve_drive_and_unc_share(self, _resolve):
        normalize = verify_typecheck.normalize_path
        self.assertEqual(normalize(r"\\?\C:\work\main.xts"), r"C:\work\main.xts")
        self.assertEqual(normalize(r"\\?\UNC\server\share\file.xts"), r"\\server\share\file.xts")
        self.assertEqual(normalize("std:std.xts"), "std:std.xts")
        self.assertEqual(normalize(r"\\?\Volume{example}\file"), r"\\?\Volume{example}\file")

    def test_diagnostic_positions_use_utf8_bytes_and_unicode_columns(self):
        source = "// 中文\nfn run() {}\n".encode()
        self.assertEqual(verify_typecheck.byte_position(source, 0), (1, 1))
        self.assertEqual(verify_typecheck.byte_position(source, len("// 中文\n".encode())), (2, 1))
        self.assertEqual(verify_typecheck.byte_position(source, len("// 中文\nfun".encode())), (2, 4))


if __name__ == "__main__":
    unittest.main()
