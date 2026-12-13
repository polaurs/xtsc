import copy
import hashlib
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import bootstrap


class SeedTests(unittest.TestCase):
    def test_archives_are_deterministic_and_sensitive_to_source_changes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "Cargo.toml").write_text("[package]\nname='example'\n")
            (root / "Cargo.lock").write_text("version=4\n")
            (root / "src").mkdir()
            (root / "src/main.rs").write_text("fn main() {}\n")
            first, files = bootstrap.source_archive(root)
            self.assertEqual(first, bootstrap.source_archive(root)[0])
            (root / "src/main.rs").write_text("fn main() { println!(\"changed\"); }\n")
            changed, changed_files = bootstrap.source_archive(root)
            self.assertNotEqual(first, changed)
            self.assertNotEqual(files["src/main.rs"], changed_files["src/main.rs"])

    def test_corruption_and_toolchain_changes_are_rejected(self):
        real_root = bootstrap.BOOTSTRAP
        locked = bootstrap.read_lock()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            entry = copy.deepcopy(locked["seeds"]["seed-v0"])
            for key in ("binary", "source"):
                path = root / entry[key]
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes((real_root / entry[key]).read_bytes())
                path.chmod(0o755)
            lock = root / "seed.lock"
            lock.write_text(json.dumps({"version": 1, "seeds": {"seed-v0": entry}}))
            with patch.object(bootstrap, "BOOTSTRAP", root), patch.object(bootstrap, "LOCK", lock):
                bootstrap.verify("seed-v0", check_tools=False)
                binary = root / entry["binary"]
                original_binary = binary.read_bytes()
                binary.unlink()
                bootstrap.verify("seed-v0", check_tools=False, check_binary=False)
                with self.assertRaises(FileNotFoundError):
                    bootstrap.verify("seed-v0", check_tools=False)
                binary.write_bytes(original_binary)
                binary.chmod(0o755)
                with patch.object(bootstrap, "toolchain", return_value={}):
                    with self.assertRaisesRegex(ValueError, "toolchain identity mismatch"):
                        bootstrap.verify("seed-v0")
                for key in ("binary", "source"):
                    path = root / entry[key]
                    original = path.read_bytes()
                    path.write_bytes(original[:-1] + bytes([original[-1] ^ 1]))
                    with self.assertRaisesRegex(ValueError, "digest mismatch"):
                        bootstrap.verify("seed-v0", check_tools=False)
                    path.write_bytes(original)

    def test_paths_cannot_escape_bootstrap(self):
        with self.assertRaisesRegex(ValueError, "escapes"):
            bootstrap.checked_path("../../outside")

    def test_macho_identity_masks_only_uuid_and_signature(self):
        entry = bootstrap.read_lock()["seeds"]["seed-v0"]
        data = bootstrap.checked_path(entry["binary"]).read_bytes()
        uuid, signature, size = bootstrap.macho_identity_ranges(data)
        canonical = bootstrap.macho_without_link_identity(data)
        self.assertEqual(data[uuid:uuid + 16], hashlib.sha256(canonical).digest()[:16])
        self.assertEqual(canonical, bootstrap.macho_without_link_identity(canonical))
        identity_change = bytearray(data)
        identity_change[uuid] ^= 1
        identity_change[signature + size - 1] ^= 1
        self.assertEqual(canonical, bootstrap.macho_without_link_identity(identity_change))
        payload_change = data.replace(b"content-addressed build cache", b"Content-addressed build cache", 1)
        self.assertNotEqual(canonical, bootstrap.macho_without_link_identity(payload_change))

    @unittest.skipUnless(sys.platform == "darwin", "requires macOS codesign and executing the Mach-O seed")
    def test_uuid_normalization_is_idempotent_and_preserves_content_changes(self):
        entry = bootstrap.read_lock()["seeds"]["seed-v0"]
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "xtsc"
            shutil.copy2(bootstrap.checked_path(entry["binary"]), path)
            before = bootstrap.file_digest(path)
            bootstrap.normalize_binary(path)
            self.assertEqual(before, bootstrap.file_digest(path))
            contents = path.read_bytes()
            needle = b"content-addressed build cache"
            self.assertIn(needle, contents)
            path.write_bytes(contents.replace(needle, b"Content-addressed build cache", 1))
            bootstrap.normalize_binary(path)
            self.assertNotEqual(before, bootstrap.file_digest(path))


if __name__ == "__main__":
    unittest.main()
