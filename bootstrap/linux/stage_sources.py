#!/usr/bin/env python3
"""Prepare the Linux x86_64 host modules from an XTS source snapshot."""

import argparse
from pathlib import Path
import shutil


HERE = Path(__file__).resolve().parent


def replace(path, pairs):
    original = path.read_text(encoding="utf8")
    for old, new in pairs:
        if old not in original:
            raise ValueError(f"{path}: missing Linux overlay input {old!r}")
        original = original.replace(old, new)
    path.write_text(original, encoding="utf8")


def stage(source, destination):
    destination.mkdir()
    for folder in ("compiler", "stdlib", "examples", "src"):
        shutil.copytree(source / folder, destination / folder)
    compiler = destination / "compiler"
    for name in ("host.xts", "target.xts"):
        shutil.copyfile(HERE / name, compiler / name)
    replace(compiler / "driver_posix.xts", [
        ('// Darwin arm64 process and filesystem bindings', '// Linux x86_64 process and filesystem bindings'),
        ('from "_NSGetEnviron"', 'from "xts_linux_environ"'),
        ('from "__error"', 'from "xts_linux_errno"'),
        ('from "pthread_sigmask"', 'from "xts_linux_publish_mask"'),
        ('arguments: Ptr<Ptr<u8>>, environment: Ptr<Ptr<u8>>): i32;',
         'arguments: Ptr<Ptr<u8>>, environment: Ptr<Ptr<u8>>): i32 from "xts_linux_spawn";'),
        ('posix_spawn_file_actions_init(actions: Ptr<Ptr<u8>>): i32;',
         'posix_spawn_file_actions_init(actions: Ptr<Ptr<u8>>): i32 from "xts_linux_actions_init";'),
        ('posix_spawn_file_actions_destroy(actions: Ptr<Ptr<u8>>): i32;',
         'posix_spawn_file_actions_destroy(actions: Ptr<Ptr<u8>>): i32 from "xts_linux_actions_destroy";'),
        ('posix_spawn_file_actions_adddup2(actions: Ptr<Ptr<u8>>, source: i32, target: i32): i32;',
         'posix_spawn_file_actions_adddup2(actions: Ptr<Ptr<u8>>, source: i32, target: i32): i32 from "xts_linux_actions_dup2";'),
        ('posix_spawn_file_actions_addclose(actions: Ptr<Ptr<u8>>, descriptor: i32): i32;',
         'posix_spawn_file_actions_addclose(actions: Ptr<Ptr<u8>>, descriptor: i32): i32 from "xts_linux_actions_close";'),
        ('posix_spawn_file_actions_addinherit_np(actions: Ptr<Ptr<u8>>, descriptor: i32): i32;',
         'posix_spawn_file_actions_addinherit_np(actions: Ptr<Ptr<u8>>, descriptor: i32): i32 from "xts_linux_actions_inherit";'),
        ('getrlimit(8,', 'getrlimit(7,'),
        ("Darwin's AT_FDCWD is -2.", "Linux AT_FDCWD is -100."),
        ('linkat(-2, source, -2,', 'linkat(-100, source, -100,'),
    ])
    replace(compiler / "driver_cache.xts", [
        ('length: usize, options: u32): i32;', 'length: usize, options: u32): i32 from "xts_linux_no_file_identity";'),
        ('operation: u32, result: Ptr<u8>, length: usize): i32;',
         'operation: u32, result: Ptr<u8>, length: usize): i32 from "xts_linux_no_code_identity";'),
        ('// CommonCrypto CC_SHA256_CTX on Darwin has 26 uint32_t words.', '// Storage for the host SHA-256 context.'),
        ('calloc(26, 4)', 'calloc(32, 4)'),
        ('"CC_SHA256_Init"', '"xts_linux_sha_init"'),
        ('"CC_SHA256_Update"', '"xts_linux_sha_update"'),
        ('"CC_SHA256_Final"', '"xts_linux_sha_final"'),
    ])
    replace(compiler / "format_io.xts", [
        ('declare fn stat(path: Ptr<u8>, metadata: Ptr<u8>): i32;',
         'declare fn fileMode(path: Ptr<u8>): i32 from "xts_linux_file_mode";'),
        ('    let metadata = calloc(256, 1);\n    if (ptrIsNull(metadata) || stat(path, metadata) != 0) {\n      free(metadata);\n',
         '    const permissions = fileMode(path);\n    if (permissions < 0) {\n'),
        ('    // Darwin arm64 struct stat places mode_t immediately after dev_t.\n'
         '    // Read the low mode bits while treating nlink_t as the upper half of u32.\n'
         '    const mode = ptrRead(ptrOffset(metadata, 4) as Ptr<u32>) % 4096;\n'
         '    free(metadata);', '    const mode = permissions as u32;'),
    ])
    replace(compiler / "driver_build.xts", [
        ('clangFlag(argv, "-dynamiclib")', 'clangFlag(argv, "-shared")'),
        ('        clangFlag(argv, "-install_name"); ownClangArg(argv, installName(options.output));\n', ''),
    ])
    replace(compiler / "driver.xts", [
        ('    else if (result.incremental && (result.check || result.completion.length != 0 || result.definition.length != 0\n'
         '        || (result.kind != 0 && result.kind != 3))) {\n'
         '      result.error = "--incremental requires an executable or dynamic library build";\n    }',
         '    else if (result.incremental) { result.error = "--incremental is unavailable on this Linux build"; }'),
        ('if (!options.noCache && options.cacheDir.length == 0) { options.cacheDir = environment("XTSC_CACHE_DIR"); }',
         'options.cacheDir = emptyBytes();'),
        ('if (isWindows() && sources.length != 0 && options.compiler.length == 0)',
         'if (sources.length != 0 && options.compiler.length == 0)'),
        ('"../toolchain/bin/clang.exe"', '"../toolchain/bin/clang"'),
        ('appendAscii(base, ".dylib")', 'appendAscii(base, ".so")'),
        ('fn build(graph: Graph, options: Options): i32 {\n  unsafe(() => {',
         'fn build(graph: Graph, options: Options): i32 {\n  unsafe(() => {\n'
         '    if (graph.fsModule != 0 || graph.jwtModule != 0 || graph.profModule != 0 || options.metrics) {\n'
         '      return report(options.input, "unsupported_linux_runtime", "the Linux build does not yet support fs, jwt or runtime profiling");\n'
         '    }'),
    ])
    replace(destination / "stdlib/time.xts", [('readClock(6)', 'readClock(1)')])
    (destination / ".xtsc-bundle-resources-v1").touch()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    stage(args.source, args.destination)
