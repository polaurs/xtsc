#!/usr/bin/env python3
"""Build the XTS lexer and compare tokens, values, spans and errors to a reference compiler."""
import argparse
import json
import os
import random
import re
import subprocess
import tempfile
from pathlib import Path

from bootstrap import ROOT, atomic_write, file_digest, run


def cases(root=ROOT):
    fixed = [
        "", " \t\n\r\f", "fn main(): i32 { return 0; }",
        "{}()[];,:.= => + - * / % ! < > <= >= == != === !== && || ++ -- & | ^ ~ << >>",
        "value?: string | null", "_name $name a0", "0 1_234 0.5 1. 12e+3 1e-3 1e309 1e-9999 18446744073709551616",
        "1e", "1e+", "1__e-", "1.e", "1._2", "1e_2", "1e_+2",
        "'中😀' 0 00__0_ 1__23_ 9_007_199_254_740_990 9_007_199_254_740_991 "
        "9_007_199_254_740_992 9007199254740993 9007199254740994",
        "900719925474099_1e-5 9007199254740992e-200 1_.0 0.9_9E+0_1",
        "9007199254740992e+",
        "// 中文😀\n/* Ω\r\n日本語 */ let name = '中文😀';",
        "'\\n\\r\\t\\0\\\\\\\"\\\''", "'raw\0text'", "'\x7f\x85'",
        "'unterminated", "'newline\n'", "'\\", "'\\u1234'", "'\\😀'",
        "/* unterminated", "// trailing comment", "@", "&", "|", "中文", "\v", "\x00",
        " " * 4096, "//" + " " * 4093 + "😀\nfn main() {}",
        "'" + "中😀" * 4096 + "'", "name " * 16384,
        "`` `plain` `中😀 ${1 + 2}`",
        "`outer${`inner${f({x: '}'}) /* } */}`}tail`",
        "`first\r\nsecond\rthird\n\\\r\nfourth`",
        r"`\` \${escaped} \$`",
        "`", "`${a", "`${a}", "`unfinished\\", r"`bad\q`",
        "`${" * 128 + "0" + "}`" * 128,
        "`${" * 129 + "0" + "}`" * 129,
    ]
    fixed.extend(["0xAf_01 0X0 0B1010 0b1_1", "+= -= *= /= %= &= |= ^= <<= >>="])
    for index, text in enumerate(fixed):
        yield f"fixed-{index}", text
    randomizer = random.Random(0x545352)
    alphabet = "abcXYZ_0123.eE+-/*'\"`\\\n\r\t {}[]()!<>=&|;?%$@中😀\0"
    for index in range(256):
        yield f"random-{index}", "".join(randomizer.choice(alphabet) for _ in range(randomizer.randrange(0, 160)))
    for source in sorted((root / "examples").glob("*.xts")):
        yield source.name, source.read_text()
    for source in sorted((root / "compiler").glob("*.xts")):
        yield "compiler-" + source.name, source.read_text()
    for source in sorted((root / "stdlib").glob("*.xts")):
        yield "stdlib-" + source.name, source.read_text()


def decode_tokens(output):
    result = json.loads(output)
    for token in result["tokens"]:
        if token["kind"] == "Number" and type(token["value"]) in (int, float):
            # Both lexers store binary64 even when JSON uses an integer spelling.
            token["value"] = float(token["value"])
    return result


def reference_tokens(result, data):
    """Join adjacent seed tokens for the integer and assignment syntax added in v117."""
    tokens = result["tokens"]
    merged = []
    for token in tokens:
        if merged and token["start"] == merged[-1]["end"]:
            previous = merged[-1]
            raw = data[previous["start"]:token["end"]]
            if previous["kind"] == "Number" and token["kind"] == "Identifier" and raw[:2].lower() in (b"0x", b"0b"):
                base = 16 if raw[1:2].lower() == b"x" else 2
                # The random corpus includes a leading separator after 0X.
                if raw[2:3] == b"_":
                    at = previous["start"] + 2
                    digit = "hexadecimal digit (0-9, a-f or A-F)" if base == 16 else "binary digit (0 or 1)"
                    error = dict(start=at, end=at, line=previous["line"], column=previous["column"] + 2,
                                 message="expected a " + digit)
                    return dict(version=1, success=False, tokens=[], diagnostics=[error])
                previous.update(value=float(int(raw[2:], base)), end=token["end"])
                continue
            if token["kind"] in ("Assign", "LessEqual", "GreaterEqual") and re.fullmatch(rb"(?:[+\-*/%&|^]|<<|>>)=", raw):
                previous.update(kind="CompoundAssign", value=raw.decode("ascii"), end=token["end"])
                continue
        merged.append(token)
    return dict(result, tokens=merged)


def compare(compiler, lexer, directory, root=ROOT):
    count = 0
    for name, text in cases(root):
        source = directory / "input.xts"
        data = text.encode("utf8")
        source.write_bytes(data)
        reference = subprocess.run([str(compiler), "--lex", "--json", str(source)], capture_output=True)
        actual = subprocess.run([str(lexer), str(source)], capture_output=True)
        if reference.returncode not in (0, 1) or actual.returncode not in (0, 1):
            raise ValueError(f"{name}: unexpected exit {reference.returncode}/{actual.returncode}: {actual.stderr}")
        legacy = decode_tokens(reference.stdout)
        if reference.returncode != int(not legacy["success"]):
            raise ValueError(f"{name}: inconsistent reference status")
        expected = reference_tokens(legacy, data)
        received = decode_tokens(actual.stdout)
        if actual.returncode != int(not expected["success"]) or expected != received:
            print(f"Input {name}: {text!r}")
            print("ref ", reference.stdout[:2000])
            print("xts ", actual.stdout[:2000])
            raise ValueError(f"lexer mismatch for {name}")
        count += 1
    source = directory / "invalid.xts"
    for data in (b"\xff", b"\xc0\x80", b"\xed\xa0\x80", b"\xf4\x90\x80\x80", b"\xe4\xb8",
                 b" " * 4095 + b"\xf0\x9f\x98"):
        source.write_bytes(data)
        result = subprocess.run([str(lexer), str(source)], capture_output=True)
        if result.returncode != 2 or b"UTF-8" not in result.stdout:
            raise ValueError("invalid UTF-8 was not rejected")
    result = subprocess.run([str(lexer), str(directory / "missing.xts")], capture_output=True)
    if result.returncode != 2:
        raise ValueError("missing input was not rejected")
    return count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group()
    inputs.add_argument("--compiler", type=Path, default=ROOT / "target/release/xtsc")
    inputs.add_argument("--bundle", type=Path, help="compare both stages using their frozen sources and --reference")
    parser.add_argument("--reference", type=Path, help="compiler used for lexical comparison; defaults to --compiler")
    parser.add_argument("--output", type=Path, default=ROOT / "bootstrap/results/lexer.json")
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()
    if args.bundle:
        from self_host import bundle_compilers
        from verify_parser import build_tool

        if not args.reference:
            parser.error("--bundle requires a Rust compiler with --lex via --reference")
        reference = args.reference.resolve(strict=True)
        root = args.bundle.resolve() / "sources"
        stages = {}
        for compiler in bundle_compilers(root.parent):
            with tempfile.TemporaryDirectory(prefix="xts lexer ") as temporary:
                directory = Path(temporary)
                lexer = directory / "lexer.exe"
                build_tool(compiler, root / "compiler/lexer.xts", lexer, args.sanitize, root)
                count = compare(reference, lexer, directory, root)
                stages[compiler.parent.name] = dict(compilerSha256=file_digest(compiler), cases=count)
                print(f"{compiler.parent.name}: {count} lexer cases, UTF-8 and I/O errors, sanitizers={args.sanitize}")
        report = dict(stages=stages, referenceSha256=file_digest(reference), sanitizers=args.sanitize, success=True)
        atomic_write(args.output, (json.dumps(report, indent=2) + "\n").encode())
        return
    compiler = args.compiler.resolve()
    reference = (args.reference or args.compiler).resolve()
    with tempfile.TemporaryDirectory(prefix="xts-lexer-verify-") as temporary:
        directory = Path(temporary)
        lexer = directory / "xts-lexer"
        generated = directory / "lexer.c"
        run([str(compiler), str(ROOT / "compiler/lexer.xts"), "--emit=c", "--no-cache", "-o", str(generated)])
        command = [
            os.environ.get("XTSC_CC", "clang"), "-std=c11", "-O2", "-fno-fast-math",
            "-ffp-contract=off", "-I", str(ROOT / "src"), str(generated), "-lm", "-o", str(lexer),
        ]
        if args.sanitize:
            command.extend(["-fsanitize=address,undefined", "-fno-omit-frame-pointer", "-g"])
        run(command)
        count = compare(reference, lexer, directory)
        # Verify that a deterministic allocation failure reaches the caller.
        if not args.sanitize:
            hook = directory / "oom.c"
            hook.write_text('#include <stddef.h>\n#include <stdlib.h>\nvoid *xts_test_realloc(void *p, size_t n) { (void)p; (void)n; return NULL; }\n')
            injected = directory / "oom-lexer.c"
            injected.write_text(generated.read_text().replace('XTS_ASM_LABEL("realloc")', 'XTS_ASM_LABEL("xts_test_realloc")'))
            oom = directory / "oom-lexer"
            run(command[:7] + [str(injected), str(hook), "-lm", "-o", str(oom)])
            source = directory / "oom.xts"
            source.write_text("fn main() {}")
            result = subprocess.run([str(oom), str(source)], capture_output=True)
            if result.returncode != 70:
                raise ValueError("allocation failure was not propagated")
        report = {"version": 1, "compilerSha256": file_digest(compiler), "referenceSha256": file_digest(reference), "lexerSourceSha256": file_digest(ROOT / "compiler/lexer.xts"), "generatedCSha256": file_digest(generated), "cases": count, "sanitizers": args.sanitize, "success": True}
        atomic_write(args.output, (json.dumps(report, indent=2) + "\n").encode())
    print(f"Verified {count} lexer cases, UTF-8 errors and I/O errors; sanitizers={args.sanitize}")


if __name__ == "__main__":
    main()
