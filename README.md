# XTS

XTS (`xtsc`) is a native TypeScript dialect for systems programming. The current implementation compiles a statically checked subset to C11, then uses Clang to produce native executables and libraries. Both implementations and native declarations use `.xts`.

The implementation is intentionally narrow while the safety, ABI and code-generation boundaries settle.

The XTS compiler can build itself on macOS arm64 and Windows x64. Both hosts can start from a pinned Rust seed or a verified stage2 for that host. See the [project status](docs/status.md) for verified builds and features, and the [roadmap](docs/roadmap.md) for TypeScript compatibility and release milestones.

## Current slice

- Compare two `string` values with `==`, `!=`, `===` or `!==` in the self-hosted compiler. All four compare UTF-16 code units, including embedded NULs. Run `xtsc run examples/string-equality.xts --no-alloc`. [Example](examples/string-equality.xts) · [Language rules](docs/spec.md#22-数值和字符串)
- Select imports, declarations and statements at compile time. Run `xtsc run examples/when.xts --feature trace` to enable a named flag, or combine it with `target.windows` and `build.debug` in a `when` condition. [Language rules](docs/spec.md#when-条件编译)
- Use `f32` for binary32 arithmetic and `import { math, window } from "std";` for graphics programs. Run `xtsc run examples/graphics-math.xts --no-alloc` for column-vector transforms, then `xtsc run examples/window.xts` on Windows x64. Click inside the native window to update its title or press Escape to close it. [Graphics guide](docs/graphics.md) · [Window example](examples/window.xts)
- Use `std.println(42)` and `std.json.parse("{}")` without imports, or group modules with `import { collect, json, res, strings } from "std";`. Use `collect.Map` and `res.Result` without reserving `Map`, `Result` or `result` in your code. Direct imports and namespace aliases remain available. [Example](examples/standard-library.xts) · [Names and compatibility](docs/spec.md#标准库入口与大小写)
- On macOS and Windows, use `path.join(os.cwd(), "config.json")` with `import { os, path } from "std";`. Both `os.arg(1)` and `os.env("XTS_CONFIG")` return `null` for missing values and preserve empty strings. [Configuration path example](examples/windows/config-path.xts) · [Path and process APIs](docs/spec.md#路径与进程信息)
- Use `bytes.Buffer` to copy, slice and concatenate byte sequences. On macOS and Windows, `fs.readText(path)` and `fs.writeText(path, text)` handle UTF-8 files with string paths. Run `xtsc run examples/windows/config-path.xts -- --check editors/vscode/package.json` to validate a JSON file. [Bytes example](examples/bytes.xts) · [UTF-8 and file APIs](docs/spec.md#字节缓冲区与文本文件)
- Inspect file types, sizes and modification times with `std.fs.stat(path)`. Run `xtsc run examples/fs-stat.xts -- examples` to list entries. [Example](examples/fs-stat.xts) · [Metadata](docs/spec.md#文件元数据)
- Named record types, nested fields, value copying, field-level `readonly`, type imports and generated record declarations for the C and XTS ABIs.
- Native reference classes support constructors, direct methods, strings, numbers, booleans and inline records with numeric or boolean leaves. Run `xtsc run examples/player-position.xts` to see a coordinate copied by value and a player shared through two references. [Inline record example](examples/player-position.xts) · [String field example](examples/Player.xts)
- Native `v_object` supports shared identity, mutable own properties, `Object.hasOwn`, and checked extraction from `v_value`. Run `xtsc run examples/v-object.xts`. [Dynamic object semantics](docs/spec.md#216-原生动态对象)
- Native `Map<K, V>` with integer or UTF-16 string keys and eight scalar value types including `f32`. `get` returns the stored value or `null`. Run `xtsc run examples/typed-map.xts`. [Typed Map example](examples/typed-map.xts)
- Native `Set<K>` with the same five key types as Map. Supports `add`, `has`, `delete`, and a read-only `size`. [Set example](examples/set.xts)
- With no `Set<u8>.forEach` in the emitted program, byte sets use a 32-byte inline membership bitmap. A [local byte counter](examples/byte-set.xts) can run with `xtsc run examples/byte-set.xts --release --no-alloc`. Returning a set can still allocate its object. Visiting a byte set selects ordered storage for all byte sets in that program.
- Both collections support synchronous `forEach` in insertion order. Map callbacks receive the value and key. Set callbacks receive the element. Inserting or deleting a key during traversal triggers a runtime error. [Traversal example](examples/collection-order.xts)
- In synchronous functions, local Map and Set instances can share immutable aliases. When all uses stay local and use supported collection methods or `size`, the original binding releases the table on scope exit. [Collection lifetime example](examples/scoped-collections.xts)
- Explicit JSON serialization and parsing. `json.stringify(oc)` encodes declared fields and `json.parse(text)` returns a tagged result. A `Map<string, V>` becomes a JSON object in insertion order. See the [class round trip](examples/json.xts) and [ordered map example](examples/map-json.xts).
- Structural interfaces with single or multiple `extends` bases, canonical field projection and field contracts.
- Discriminated unions with string-literal tags, native value layout, branch narrowing for immutable bindings and exhaustive `switch`.
- Checked exact `as` numeric conversions, unsafe pointer conversions, process arguments and target `sizeOf`. `u8`, `u32` and `i32` convert to `number` without loss. `usize` converts to `number` only through `2^53`. Integer-to-integer and `number`-to-integer casts check the target range. Implicit numeric widening is not added.
- Nullable values (`T | null`), trailing optional parameters (`value?: T`) and null guards. Use `expr!` when a missing value must stop the program. `std.println(null)` writes `null` and a newline. [Optional parameter example](examples/nullable.xts) · [Map lookup and assertion](examples/non-null.xts)
- Functions, `const`, `let`, assignment, `if`, exhaustive union `switch`, `while`, `for`, unlabeled `break` and `continue`, `return`, `++` and `--`.
- Local type inference from initializers for `let` and `const`, including strings, arrays, calls and indexed values.
- Native declarations and implementations in the same `.xts` module. Calls to native declarations require `unsafe`.
- `xtsc --check --json` for editor diagnostics and inferred-type hints without running C generation or Clang.
- `xtsc fmt` for deterministic structural formatting and `xtsc lint --json` for formatter-owned style warnings.
- `xtsc init [directory]` creates a runnable template project with `main.xts`, `README.md` and `.gitignore`.
- `boolean`, `number`, `u8`, `u32`, `i32`, `usize` and `string` literals.
- Fixed `Array<T, N>` locals, read-only `Slice<T>` parameters and `MutSlice<T>` parameters for caller-owned writable buffers. The self-hosted compiler enforces exclusive lexical reborrows of mutable slices.
- Checked integer arithmetic, checked indexing and compile-time rejection of constant out-of-range indices.
- `number` keeps binary64 operations with floating-point contraction disabled.
- UTF-16 strings, primitive `toString()`, concatenation and interpolated template literals.
- Native function declarations use `fn`. C interoperability uses `declare fn` and exported `.o` files with generated headers.
- Native shared libraries with C ABI entry points on macOS (`.dylib`) and Windows (`.dll`).
- Explicit `unsafe(() => { ... })` blocks for raw pointer and native operations.
- Typed `Ptr<T>` reads and writes, volatile access, pointer offsets and null checks.
- A conservatively gated `asm("nop")` form; templates with operands or register clobbers remain future work.
- Left-to-right evaluation of binary expressions, call arguments, indexed assignment and increment targets, and pointer writes.
- Exported-slice and string ABI precondition checks for null data, length overflow and alignment.
- Bundled `std` file operations for caller-buffered reads, atomic writes, regular-file size, directory listing, single-directory creation, file removal, empty-directory removal and same-filesystem rename.
- Development and release optimization profiles (`-O0` and `-O2`).
- Content-addressed build caches. The Rust seed enables its cache by default, and the self-hosted compiler enables caching with `--cache-dir` or `XTSC_CACHE_DIR`.

The project status tracks pending work on ECMAScript object semantics, user-declared generics, operand-bearing assembly, dynamic loading, static archives, and the npm compatibility process.

## Usage

### Linux x86_64 on devbox-k3s

The native v95-r1 build is available through SSH. Run the single-worker TCP example with the installed compiler. [Build and verification steps](bootstrap/linux/README.md)

```sh
ssh devbox-k3s 'XTS_TASK_WORKERS=1 ~/.local/bin/xtsc run ~/static_ts/current/sources/examples/task-tcp.xts --release'
```

### Windows x64

For a portable build, use x64 Windows 10 or 11, Python 3.9+ and the [LLVM-MinGW x64 UCRT archive](https://github.com/mstorsjo/llvm-mingw/releases/download/20261202/llvm-mingw-20261202-ucrt-x86_64.zip). The bootstrap script checks the pinned Windows seed, its golden outputs and the archive digest, then includes Clang in the output. Start with a fresh output directory. [Offline recovery](bootstrap/README.md#windows-离线恢复) works without an installed Rust toolchain or a previous XTS compiler.

```powershell
py -3 bootstrap/bootstrap.py verify seed-windows-x64-v1-r2
py -3 bootstrap/self_host.py --llvm-mingw "$HOME\Downloads\llvm-mingw-20261202-ucrt-x86_64.zip" --output dist/xtsc-windows-x64
py -3 bootstrap/verify_windows.py --bundle dist/xtsc-windows-x64
py -3 bootstrap/verify_check_server.py --bundle dist/xtsc-windows-x64
```

To install the verified build for your user, run `py -3 bootstrap/install.py --bundle dist/xtsc-windows-x64`. It creates a versioned copy and a command symlink at `$HOME\.local\bin\xtsc.exe`. The account needs permission to create symbolic links. The installer leaves PATH unchanged. Windows v121 pairs with [VS Code extension 0.1.97](editors/vscode/README.md).

On [Windows v116.2-r1](bootstrap/README.md#windows-v1162), use `--incremental --cache-dir .xts-cache` to reuse XTS module objects, C objects from packages and `--link`, and the last matching executable. The compiler still preprocesses C inputs every time. With the bundled toolchain, it can skip linking after verifying the ordered inputs and library contents. It leaves an identical executable in place and repairs a missing or modified one. Use `--verbose` to inspect hits and `--no-cache` for a clean comparison.

With an existing portable build, keep the directory intact. Run these commands from the repository in PowerShell.

```powershell
$xtsc = ".\dist\xtsc-windows-x64\stage2\xtsc.exe"
& $xtsc run examples/main.xts
& $xtsc run examples/standard-library.xts
& $xtsc run examples/net-async-connect.xts
& $xtsc run examples/map-json.xts --incremental --cache-dir .\target\xtsc-cache --verbose
& $xtsc examples/main.xts --release -o .\dist\hello.exe
& .\dist\hello.exe
& $xtsc examples/api.xts --emit=obj -o .\dist\api.obj
& $xtsc examples/api.xts --emit=dll -o .\dist\api.dll
```

On Windows x64 with the v108 compiler, run the [D3D11 triangle](docs/graphics.md#d3d11-首帧) from the repository root. Press Space to pause or resume and Escape to close. Add `--feature warp --feature smoke` for a hidden software-rendered check that exits automatically. The [game CPU benchmarks](docs/performance-v108-1.md) compare XTS, C++, Godot C# and GDScript separately from rendering.

```powershell
& $xtsc run examples/d3d11/main.xts --release --link examples/d3d11/bridge.c
```

The Windows compiler defaults to whole-program compilation. Use `--incremental` to compile executables and DLLs by module. Add `--cache-dir` to reuse unchanged modules. The [portable Windows build](bootstrap/README.md#windows-分模块构建) links cached executables directly with LLD when the bundled toolchain matches and there are no extra link inputs. The compiler looks for Clang in the order `--cc`, `XTSC_CC`, bundled LLVM-MinGW, then `PATH`. The portable build needs no system-wide Clang installation. See [Windows bootstrap and runtime coverage](bootstrap/README.md#windows-x64) for details.

### Native string results

[Windows v121](bootstrap/README.md#windows-v121) accepts
`declare fn caption(index: i32): copy string from "sample_caption"`.
Inside `unsafe` the call yields a normal XTS `string`. The host returns an
`xts_string` view by value and keeps it readable through the immediate copy.
The host retains ownership. [Lifetime rules](docs/spec.md#原生字符串返回)

```powershell
xtsc run examples/native-return/main.xts --release --link examples/native-return/host.c
```

[Two saved values](examples/native-return/main.xts) print `Tab 1` and `Tab 2`
even though the [host](examples/native-return/host.c) reuses one buffer.

### Read-only native pointers

[Windows v120](bootstrap/README.md#windows-v120) preserves read-only access
in XTS, generated C and C++ headers, and exported XTS declarations.
A host can return pixels and accept a read-only buffer with these signatures.

```ts
declare fn picture(): ReadonlyPtr<u8> from "host_picture";
declare fn capture(pixels: ReadonlyPtr<void>): boolean from "host_capture";
```

A `Ptr<T>` can be passed to a `ReadonlyPtr<T>` parameter. Offset operations
preserve access. Raw reads and offsets require `unsafe`. A read-only view
can observe later updates by the owner and relies on that owner for its
lifetime. [Run the example](examples/readonly-pointer.xts) with
`xtsc run examples/readonly-pointer.xts --release --no-alloc`. It prints 128
and 255. See [nested pointers and opaque addresses](docs/spec.md#只读原生指针).

### Updating a local string

[Windows v119](bootstrap/README.md#windows-v119) can keep short results of
`s = s + n` and `s += n` inline when all uses of the local are safe. A saved
alias still observes its original value. Run the [example](examples/mutable-text.xts)
with `xtsc run examples/mutable-text.xts --release --no-alloc`. To inspect which
uses require managed storage, run `xtsc examples/mutable-text.xts --explain-alloc`.
See [storage and bounds](docs/spec.md#可变局部字符串).

### Native import headers

[Windows v118](bootstrap/README.md#windows-v118) generates C and C++ prototypes for
the native functions an XTS program calls. Select a host by its link-name prefix
or omit the prefix to include the entire active application and package graph.

```powershell
xtsc examples/native-borrow/main.xts --emit=import-header --import-prefix read_ -o host.imports.h
```

Include `host.imports.h` in the host implementation. A `/* borrow */` argument is
readable only during the call. The string length counts UTF-16 code units.
Use `--emit=header` for the XTS functions a native caller can invoke.
See the [working example and ABI rules](docs/spec.md#原生导入头文件).

### Layout expressions

[Windows v117](bootstrap/README.md#windows-v117) adds compound assignment,
conditional expressions, hexadecimal and binary integers, and multiline
string constants without interpolation. Try `xtsc run examples/expressions.xts --release --no-alloc`.

```ts
const Cover: u8 = 0b0001;
const Title: u8 = 0b0010;

fn remaining(width: i32, flags: u8): i32 {
  let room = width;
  room -= (flags & Cover) != 0 ? 48 : 0;
  room -= (flags & Title) != 0 ? 96 : 0;
  return room > 0 ? room : 0;
}
```

A compound assignment reads the target once before evaluating its right side.
Both arms of a conditional must type-check. Only the selected arm runs.
[Example](examples/expressions.xts) · [Rules and limits](docs/spec.md#复合赋值条件表达式和整数进制)

### Module constants

The Windows v116 compiler supports private and exported scalar constants.
An imported constant can determine a fixed array length at compile time.

```typescript
// views.xts
export const ViewCount: usize = 9;
```

```typescript
// main.xts
import * as views from "./views";

fn main(): void {
  let windows: Array<i32, views.ViewCount>;
  std.println(windows.length);
}
```

Run [the complete example](examples/module-constants.xts) with
`xtsc run examples/module-constants.xts --release --no-alloc`.
See [constant expressions and array bounds](docs/spec.md#模块常量与定长数组)
for initialization, imports and diagnostics.

### Record arrays and static tables

A nonempty literal gives `Array<Entry>` its fixed length. A table at module
scope holds one read-only copy, shared by imports. Pass it to a synchronous
XTS function as a `Slice<Entry>`.

```typescript
type Entry = { title: string; page: i32; };
const rows: Array<Entry> = [
  { title: "Library", page: 2 },
  { title: "Playback", page: 3 },
];

fn pageAt(items: Slice<Entry>, i: usize): i32 { return items[i].page; }

fn main(): void {
  let ids: Array<i32 | null, rows.length>;
  ids[0] = pageAt(rows, 1);
  std.println(ids[1] == null);
}
```

Use a mutable array for value records that contain numbers or booleans.
Records containing strings require a `const` array of static elements.
Run the [window and canvas slot example](examples/record-arrays.xts) with
`xtsc run examples/record-arrays.xts --release --no-alloc`.

### Borrowing text in native code

Use `borrow` only when a native reader finishes using the string before it
returns. The reader must copy any text it needs to keep. Mark each parameter
independently and call the function inside `unsafe`.

```ts
declare fn readLen(borrow text: string): usize from "read_len";

export fn label(text: string): usize {
  unsafe(() => { return readLen(text); });
}
```

The [example](examples/native-borrow/main.xts) passes 10,000 short dynamic
strings through this wrapper. The [C reader](examples/native-borrow/reader.c)
returns the UTF-16 length. The program prints `48890` with zero XTS heap
bytes allocated. Native allocations remain outside the compiler's guarantee.

```powershell
xtsc run examples/native-borrow/main.xts --release --metrics --link examples/native-borrow/reader.c
```

### Local XTS packages

The [Windows v116 bootstrap build](bootstrap/README.md#windows-v116) resolves local packages from `xts.json`. The [example application](examples/packages/demo/main.xts) imports `geometry/point` from a sibling library and prints `42`. From the repository root, run

```powershell
$xtsc = (Resolve-Path .\dist\xtsc-windows-x64-v116\stage2\xtsc.exe).Path
& $xtsc deps examples/packages/demo/main.xts --json
& $xtsc run examples/packages/demo/main.xts --release --incremental --locked
```

In your own project, use `xtsc add ../geometry`, then `xtsc lock`. Use `xtsc lock --check` in CI to verify all direct and transitive paths and versions. Local sources remain editable. Use `xtsc remove geometry` to remove the declaration. See the [package guide](docs/packages.md) for public entry points, target-specific native inputs and the XFrame example.

### macOS arm64

On macOS arm64 with the [bootstrap toolchain](bootstrap/README.md#离线自编与复用-stage2), build a local bundle in a fresh directory on first setup. If you already have a verified bundle, point `xtsc` at its `stage2/xtsc`.

```sh
python3 bootstrap/self_host.py --output target/self-host/first
xtsc=./target/self-host/first/stage2/xtsc
"$xtsc" run examples/main.xts
"$xtsc" examples/main.xts -o /tmp/hello --release
/tmp/hello
"$xtsc" examples/api.xts --emit=obj -o /tmp/api.o --release
"$xtsc" examples/api.xts --emit=dylib -o /tmp/api.dylib --release
"$xtsc" examples/api.xts --emit=decl -o /tmp/api.d.xts
"$xtsc" examples/main.xts --emit=c -o /tmp/main.c
"$xtsc" --check --json examples/main.xts
"$xtsc" fmt examples/main.xts
"$xtsc" fmt --check examples/main.xts
"$xtsc" lint --json examples/main.xts
```

The CLI uses `clang` by default. Set `XTSC_CC` or pass `--cc <path>` to select another C11 compiler.

`xtsc run main.xts --release -- arg1 "arg with spaces"` compiles or restores a native executable using the build cache, then runs it in the current directory with inherited terminal streams. Arguments after `--` and the program's exit code are passed through. The temporary executable is cleaned up when `xtsc` finishes. Use the regular build command to keep a binary, header or generated C file.

The default native build uses Clang `-O0`. `--release` selects `-O2`. To time a program without including compilation, build it once and time the executable.

Browse the [example index](examples/README.md) for runnable XTS programs and the [15 TypeScript compatibility examples](examples/typescript-compatibility/README.md) for a repeatable comparison with `tsc` and Node.js.

## Install a verified bundle on macOS

To install a complete verified self-host bundle, run the following commands.

```sh
python3 bootstrap/install.py --bundle target/self-host/work-1-http-chunked-candidate
xtsc --check --json examples/main.xts
```

The installer verifies the bundle resource marker and the stage2 digest recorded in `report.json`, copies the whole bundle into `~/.local/share/xtsc/versions/`, switches `~/.local/share/xtsc/current`, and links `~/.local/bin/xtsc` to its stage2 compiler. It then checks the installed compiler against the installed resource snapshot. Keep the complete version directory because the compiler resolves its bundled standard library and runtime relative to that location.

Use `--prefix` or `--bin-dir` to select different installation and command directories. Ensure the selected command directory is on `PATH`.

## Convert and run TypeScript

Install the adapter and its pinned TypeScript dependency into the user-wide command directory.

```sh
node tools/typescript/install.cjs
xtsc run --source=ts examples/typescript-compatibility/convert/hello.ts
xtsc --source=ts examples/typescript-compatibility/convert/hello.ts -o /tmp/hello
xtsc --source=ts examples/typescript-compatibility/convert/hello.ts --check --json
```

The default source mode is XTS. With `--source=ts`, `xtsc` locates `ts2xts` on PATH and passes its own executable path to the adapter. TypeScript inputs use `function`, and the adapter emits XTS declarations with `fn`. It runs the TypeScript module's top-level statements, so call `main()` explicitly when the module defines one. Use `--out-dir` to retain the generated XTS.

The TypeScript adapter uses the TypeScript 6.0.3 Compiler API to check a supported `.ts` subset, infer function returns, resolve relative imports and re-exports, and generate a `.xts` entry with module symbols renamed. Generic functions and closures support callbacks, shared mutable captures and nested recursion. Arrays preserve shared identity, holes, undefined values and length changes, with `map`, `filter`, `forEach`, `reduce`, `push`, `pop`, `join` and `for-of`. Ordinary classes support constructors, primitive instance fields, direct methods and shared identity. Module initialization preserves ESM dependency order and CommonJS require positions, with live exported bindings and default-expression snapshots. Primitive `console.log` calls use `std.println`.

```sh
node tools/typescript/cli.cjs run examples/typescript-compatibility/convert/hello.ts \
  --compiler target/self-host/work-1-v33-source-fn-candidate/stage2/xtsc
node tools/typescript/cli.cjs run examples/typescript-compatibility/convert/generics.ts \
  --compiler target/self-host/work-1-v33-source-fn-candidate/stage2/xtsc
node tools/typescript/cli.cjs run examples/typescript-compatibility/convert/closures.ts
node tools/typescript/cli.cjs run examples/typescript-compatibility/convert/arrays.ts
node tools/typescript/cli.cjs run --project examples/typescript-compatibility/convert/project
node tools/typescript/cli.cjs run examples/typescript-compatibility/convert/module-state/main.ts
node tools/typescript/cli.cjs convert examples/typescript-compatibility/convert/main.ts \
  --out-dir target/typescript-main
```

The adapter loads TypeScript from its local dependency or the installed `tsc`. It requires Node.js 22 or newer and TypeScript 6.0.3. It discovers the nearest `tsconfig.json` or uses `--project`, including JSONC, inherited configuration and module path aliases. Install the dependency with `npm install --prefix tools/typescript` when needed. Array and dynamic-value programs include a C helper linked automatically by `run`. Arrays and closure environments remain allocated until the native entry finishes and are then released together. Shared-object mutation, heterogeneous arrays, generic containers, async functions, npm compatibility and multi-project references are pending. See the [adapter guide](tools/typescript/README.md) for supported operations, entry behavior and regression commands.

The [overload example](examples/typescript-compatibility/convert/overloads.ts) exercises static calls to TypeScript overload signatures. The [upstream package probes](examples/typescript-compatibility/packages/README.md) compare two pinned inputs with Node.

## Files and inference

XTS source files use `.xts`. An import such as `./foo` tries `foo.xts` and then `foo/index.xts`. For an explicit path, use the full filename including `.xts`.

A single `.xts` module can mix function bodies with explicit native declarations. A declaration without a body uses `declare fn`.

```ts
declare fn abs(value: i32): i32;

export fn absoluteExample(): i32 {
  unsafe(() => { return abs(-42); });
}
```

The optional `from "symbol"` clause maps a declaration to its linker symbol. A declaration without `from` uses its function name. A native declaration can be marked `export` for use by other XTS modules. Native calls require `unsafe` whether the declaration is local or imported.

For binary distribution, `xtsc math.xts --emit=decl` generates `math.d.xts` from exported implementations with ABI-compatible signatures. Import it explicitly with `from "./math.d.xts"` and link the corresponding native artifact. The generated declarations map source-level names to native symbols. Use `-o api/math.xts` to put the interface in a different directory and import it as `./api/math`. C consumers use the generated `.h` file. Package identity, versions and link inputs belong in a separate manifest once package support is available.

`let` and `const` declarations infer their type from the initializer when the annotation is omitted:

```ts
let total = score(20, 22); // u32, from the function result
let values = [1, 2, 3];    // Array<number, 3>
let first = values[0];     // number, from the element type
```

Explicit annotations remain available and are checked against the initializer. Function parameters and return types are still explicit, matching Rust's ordinary function requirements. This is local, one-way inference from an already checked expression. It is not whole-program Hindley-Milner inference, and a local initialized from an unconstrained numeric literal has type `number`; use a fixed-width annotation when integer semantics are required.

## Formatting and linting

`xtsc fmt <file>` validates the module with the XTS lexer and parser before writing the source. It applies brace-based block indentation with two spaces per level, aligns leading closing braces, and normalizes inline spacing around operators, commas, colons, optional markers, arrows and braces. It uses LF line endings, collapses runs of blank lines, removes trailing whitespace outside protected text, and ends a non-empty file with one newline. Each shift operator stays together, and nested generic angle brackets retain their original spacing. A changed file is written to a same-directory temporary file, flushed, assigned its original permission bits, and atomically renamed into place.

Lines occupied by template literal text or block comments keep their characters, internal blank lines, and trailing whitespace while all line endings are normalized to LF. An invalid source file is diagnosed without being rewritten. `xtsc fmt --check` exits with 1 when the file would change and does not write it. `xtsc fmt --stdin` reads an unsaved editor buffer and writes the canonical text to stdout.

`xtsc lint <file>` reports formatter-owned style warnings.

- `lint/indentation`
- `lint/operator-spacing`
- `lint/punctuation-spacing`
- `lint/trailing-whitespace`
- `lint/blank-line`
- `lint/final-newline`
- `lint/line-ending`

The command exits with 1 when it reports a warning. `xtsc lint --json` uses the same versioned envelope as `xtsc --check --json` and adds `severity` and `code` to each diagnostic:

```json
{
  "version": 1,
  "success": false,
  "diagnostics": [
    {
      "path": "/project/main.xts",
      "line": 2,
      "column": 1,
      "endLine": 2,
      "endColumn": 14,
      "severity": "warning",
      "code": "lint/indentation",
      "message": "use two spaces per block indentation level"
    }
  ],
  "hints": []
}
```

The formatter keeps tokens on their original lines and edits structural whitespace and inline gaps. Use `xtsc --check` for syntax, type and ABI diagnostics. Both the Rust CLI and the self-hosted XTS compiler provide `fmt` and `lint`. Syntax error wording can vary between the two compilers.

## Creating a project

`xtsc init` initializes the current empty directory, and `xtsc init <directory>` creates or initializes the named directory. It writes `main.xts`, `README.md` and `.gitignore` with exclusive file creation. Existing non-empty directories and existing files are rejected without modification. Run the generated project with `xtsc run main.xts`.

## Record composition

Fixed-layout records use object literals for construction. Assignment copies their fields, including nested records. Ordinary functions can take and return the resulting values. See [record copying](examples/value-copy.xts) and [nested components](examples/composition.xts).

## Interfaces and structural composition

The self-hosted XTS compiler supports this syntax. Point the VS Code extension's `staticTs.compilerPath` at the current bundle's stage2 compiler for interface diagnostics. [Current bundle](docs/status.md#当前自举包和复现)

```ts
import * as std from "std";

interface Measured { distance: u32; }
type Movement = { distance: u32; speed: u32; };

fn main(): void {
  const movement: Movement = { distance: 3, speed: 1 };
  const measured: Measured = movement;
  std.println(measured.distance);
}
```

An `interface` declares required fields and read-only method signatures. It may extend one or more interface bases with `extends Base` or `extends Left, Right`. The base list is flattened from left to right with a depth-first traversal. Inherited fields are appended before the next base, and the derived interface's own fields come last. A field reached through multiple inheritance paths is emitted once when its name and exact declared type match. Diamond inheritance therefore does not duplicate fields. Identical inherited method signatures are also deduplicated. Optional fields remain outside this slice.

```ts
interface Root { id: u32; }
interface Left extends Root { left: u32; }
interface Right extends Root { right: u32; }
interface Diamond extends Left, Right { top: u32; }
```

The canonical field order for `Diamond` is `id`, `left`, `right`, `top`. A derived interface cannot redeclare an inherited member. A non-interface base, a direct duplicate base, conflicting field or method declarations, an inheritance cycle and inheritance with more than 128 `extends` edges are rejected as `invalid_interface_base`, `duplicate_interface_base`, `interface_member_conflict`, `interface_inheritance_cycle` and `interface_inheritance_depth`. Every interface, including a base interface, needs at least one field after its own inheritance is resolved. Records satisfy field-only interfaces by field name and exact field type. A direct object literal can construct a fields-only interface. Interfaces can declare method signatures. Records supply fields only. Conversion copies the resolved fields into the interface's field layout, preserving evaluation order. Its fields are read-only through the interface view.

Method declarations form a compile-time witness. Calling a method through an interface value is rejected because this slice has no dynamic dispatch. An interface used as a value must contain at least one field after inheritance is resolved. Field-level `readonly` is supported in records, discriminated unions and interfaces. After literal initialization, assignment, increment, decrement or direct `addressOf` on a read-only field produces `readonly_field_assignment`; explicit `unsafe` pointer writes remain outside that static check. Optional fields and `this` parameters on interface methods are outside this slice. A nested interface field currently requires the exact same declared field type.

Pointer types do not gain structural conversions. `Ptr<Concrete>` does not become `Ptr<Interface>`. A value written through an existing `Ptr<Interface>` uses the usual field projection. XTS source modules can call interface signatures through hidden native symbols. Generated headers and `.d.xts` declarations omit these dependency helpers. Public C ABI signatures declared by the entry module reject interfaces, including inherited interfaces, and require concrete ABI-compatible types.

## Discriminated unions

```ts
type Expr =
  | { kind: "number"; value: number; }
  | { kind: "identifier"; name: string; };

fn describe(expr: Expr): string {
  if (expr.kind === "number") { return expr.value.toString(); }
  return expr.name;
}
```

Object literals use the expected union type and select a variant by its tag, as in `const expr: Expr = { kind: "number", value: 42 };`. A typed `const` or parameter supports payload access when the branch resolves to a single variant. For a `let` binding, copy the value to a `const` before checking its tag. Unions are copied by value and work across source imports. Signatures containing unions are limited to XTS source modules.

Windows v116 also supports integer and string selectors. The [value switch example](examples/value-switch.xts) matches string constants and dispatches on a function result. The selector runs once. Cases accept constants of the selector type and integer literals that fit its range. Equal labels are rejected after resolving aliases. Without a final `default`, unmatched values continue after the switch.

An exhaustive union `switch` reads the discriminant of an immutable local or parameter and narrows each case to its variant. The labels are matching string or boolean literals. Each case in either form has its own block and exits without falling through. `break` and `continue` target an enclosing loop. An async function can suspend inside a case and resume in that same block.

Omitting `default` requires every variant. A single `default` may appear last and narrows to the variants not listed by earlier cases. A default after all variants are covered is rejected. When every branch of an exhaustive switch exits, the switch itself guarantees function exit.

The stable diagnostics are `invalid_switch_selector`, `invalid_switch_case`, `duplicate_switch_case`, `non_exhaustive_switch`, `unreachable_switch_default` and `invalid_switch_default`. An unknown case string uses `unknown_union_tag`. Interface methods remain static witnesses and do not gain dynamic dispatch through `switch`.

```ts
fn render(expr: Expr): string {
  switch (expr.kind) {
    case "number": {
      return expr.value.toString();
    }
    case "identifier": {
      return expr.name;
    }
  }
}
```

## Native generics and return values

Declare named generic records and discriminated unions with `type Name<T>`. Give each use explicit type arguments. The compiler reuses each declaration and type argument combination and emits its concrete native layout.

Synchronous top-level functions can declare type parameters with `fn identity<T>(value: T): T`. Call `identity<i32>(42)` with explicit arguments or let the compiler infer them from typed values and callback signatures. The HTTP example uses this to type-check a decode and validation pipeline. [Typed HTTP example](examples/http-typed-pipeline.xts)

```ts
import { parseInt } from "strings";

fn describeNumber(text: string): string {
  if const result = parseInt(text); result.ok {
    return result.value.toString();
  } else {
    return `parse error ${result.error}`;
  }
}
```

`res.Option<T>` uses `some` with `value`, or `none`. Use `T | null` for ordinary absence and `Option<T>` when absence must be distinct from a present `null`. `res.Result<T, E>` represents a fallible operation, such as `strings.parseInt`. You can also use `std.res.Result` or `import { Result } from "res";`. The old `"result"` package path still resolves to the same module. The `ok` flag narrows the result to its value or error. An `if const` binding is visible in the condition and both branches. The HTTP router passes `Request<Slice<u8>>` to its synchronous callback. Application code can pass a decoded body to a helper typed as `Request<Body>`. [Runnable example](examples/generic-results.xts) · [Language spec](docs/spec.md#原生静态泛型与返回值)

## Function overloads

```ts
fn format(value: number): string { return `number=${value}`; }
fn format(value: string): string { return `text=${value}`; }
```

Overloads are separate functions with distinct parameter lists. The compiler first matches argument count, then selects a candidate whose matches are at least as good at each argument position and better at some position. Exact types rank ahead of implicit conversions. For ambiguous calls, use a typed binding or explicit conversion to identify the desired overload. Imports expose the overloads marked `export`.

Native declarations can share an XTS name by binding distinct signatures to separate native symbols. For multiple XTS implementations of a name, `--emit=decl` records each exported signature and its native symbol. Regenerate the declarations and native artifacts together when adding the first overload to a previously exported function.

## Strings

```ts
fn label(count: u32): string {
  const ratio = 0.1;
  const header = "count=" + count;
  return `${header}, ratio=${ratio.toString()}, ready=${true}`;
}
```

`string`, `boolean`, `number`, `f32`, `u8`, `u32`, `i32` and `usize` share the same decimal and boolean conversion rules for `.toString()`, `+` with a string operand and `${...}`. Template expressions are evaluated once, from left to right, and `.length` counts UTF-16 code units. Numeric `toString()` takes no radix argument.

The compiler can give a synchronous function caller-owned storage for a short-lived string result. For example, `render(i).length` can consume a template result across XTS modules without keeping a copy until program exit. Results up to 64 UTF-16 code units fit inline. Longer results use a separate allocation released at scope exit. A result saved in a closure or passed to a function that may keep it retains its original lifetime. The native C ABI still accepts strings as borrowed parameters only.

Run `xtsc run examples/string-return.xts --release --metrics` to check 500,000 calls. The program prints `22888890` on stdout. The report on stderr measures managed allocations separately from process RSS. [String returns](examples/string-return.xts) · [Local storage](examples/local-storage.xts) · [Ownership decisions](docs/adr/0009-static-ownership-and-string-returns.md)

A synchronous helper such as `fn measure(text: string): usize { return text.length; }` can borrow its argument. In the [string borrowing example](examples/string-borrow.xts), 50,000 calls to `measure(text)` print `488890`. Run `xtsc examples/string-borrow.xts --explain-alloc` to see the local result and the borrowed argument. Run `xtsc run examples/string-borrow.xts --release --metrics` to verify zero managed bytes for this input. A longer string may still allocate when it is created. [Borrow rules](docs/adr/0009-static-ownership-and-string-returns.md#v92-跨函数字符串借用)

## Standard library

The `net` module provides synchronous IPv4 and IPv6 TCP and UDP on macOS arm64 and Windows x64. Run `xtsc run examples/net-ipv6-loopback.xts` for a TCP exchange on `::1`, or `xtsc run examples/net-udp-ipv6-loopback.xts` to send a datagram and reply to its sender. [TCP API](docs/spec.md#28-原生-tcp-标准模块) · [UDP API](docs/spec.md#210-原生-udp-数据报)

The macOS arm64 and Windows x64 self-hosted compilers support `const result = await net.connectAsync(endpoint, 2000)` with IPv4 and IPv6 endpoints. The timeout is in milliseconds and can be omitted. Check `result.ok` and call `net.close(result.stream)` when done. Run `xtsc run examples/net-async-connect.xts` for a [loopback example](examples/net-async-connect.xts).

Established TCP streams support `await net.readAsync(stream, buffer)` and `await net.writeAsync(stream, buffer)` with local fixed byte arrays. Run `xtsc run examples/net-async-loopback.xts` to see a timer trigger while another task waits for the first TCP byte. [Async TCP API](docs/spec.md#212-异步-tcp-收发)

TCP servers can await `net.acceptAsync` in a loop, use `os.workers` to bound active connections and pass a timeout to `net.readAsync`. [Bounded TCP server](examples/net-async-server.xts) · [Server API](docs/spec.md#213-异步-tcp-服务端)

Use the official `http` router to register methods and paths and return text,
JSON, or an empty response. In an async function with an open listener:

```ts
const app = http.route(http.router(), "GET", "/hello", (req) => http.text("Hello"));
await http.serveRoutes(listener, 2, app);
```

Pass `"/items/:id"` to capture a final segment and read it with
`http.param(req.data, req.param)`. `http.bodyText(req.body)` returns an owned
string when the request body is valid UTF-8. `http.jsonResponse(json.stringify(value))` sends the encoded
value with `application/json`. Run `xtsc run examples/http-router-server.xts`
and use the printed port to try `/hello`, `/data`, or `/items/example`.
[Router example](examples/http-router-server.xts) · [Router contract](docs/spec.md#http-应用路由)

Use [http.headerView and http.queryView](examples/http-views.xts) or
`http.paramView(req, visit)` to inspect a field as a read-only byte slice
during a synchronous callback. Path parameters keep the original escapes
of the final nonempty segment. A unique
empty value calls the visitor once. Missing or duplicate fields return
`false` without calling it. Header values exclude surrounding spaces and
tabs. Query keys are decoded for matching, but values retain the original
bytes, including `+` and `%HH`. Use the text accessors below for decoded values.

For decimal fields, [read the integer directly](examples/http-numbers.xts).
`http.paramInt(req)`, `http.headerInt(req, name)` and `http.queryInt(req, name)`
return `Result<i32, u8>` without constructing an intermediate string.
Query values use form decoding, so `%2B7` parses as positive seven and
`+7` starts with a space. Error codes distinguish an empty value or lone
sign (1), a non-digit (2), overflow (3) and a missing, ambiguous or invalid
field range (4).

```xts
if const limit = http.queryInt(req, "limit"); limit.ok {
  std.println(limit.value);
}
```

Run `xtsc run examples/http-numbers.xts --no-gc --release --metrics` to
print `42`, `7` and `-3`. Both field examples pass `--no-gc` with a proven
visitor. The stricter `--no-alloc` check still rejects indirect calls.

The server reserves 4 KiB of stack space while preparing a response. Proven
local text and Buffer results can use it after their inline slots fill.
Overflow uses scoped storage. The server releases the arena before awaiting
the socket write. Retained data keeps its original lifetime.

`http.header(req, name)` and `http.query(req, name)` read a single text value
from a `Request<T>`. They return `null` for missing, duplicate, or invalid
values. The typed example calls a guard, validates `limit`, then decodes and
validates the body before invoking its handler. Run
`xtsc run examples/http-typed-pipeline.xts` and set `PORT` to the printed loopback port.

```sh
curl -i -H 'X-Api-Key: demo-key' --data-binary '42' \
  "http://127.0.0.1:$PORT/guarded-count?limit=50"
```

[Typed HTTP example](examples/http-typed-pipeline.xts) · [Request accessors](docs/spec.md#http-应用路由)

Use `jwt.verifyHs256(token, key, policy)` to verify a signed JWT and validate
its issuer, audience and timestamps before using its claims. The loopback
example protects `GET /private` with `Authorization: Bearer`. Run
`examples/http-jwt-server.xts` from a private working directory with a `jwt.key`
file containing exactly 64 UTF-8 bytes. Generate 32 random bytes and store
their 64 hex digits without a newline. Use those exact file bytes as the
issuer's HS256 key. Set `iss` to `xts-demo`, `aud` to `xts-http`, `exp` to a
future Unix timestamp in seconds, and `scope` to `items:read` for the example.
The verifier suite generates tokens with Python for an end-to-end check.
[JWT example](examples/http-jwt-server.xts) · [JWT contract](docs/spec.md#217-jwt-验证) · [Verifier](bootstrap/verify_jwt.py)

Run `xtsc run examples/http-health-server.xts` to start a small HTTP/1.1 server. Set `PORT` to the printed loopback port.

```sh
curl -i "http://127.0.0.1:$PORT/health"
curl "http://127.0.0.1:$PORT/hello"
curl --data-binary 'hello' "http://127.0.0.1:$PORT/echo"
curl --http1.1 -H 'Transfer-Encoding: chunked' --data-binary 'hello' "http://127.0.0.1:$PORT/echo"
```

Each connection can serve up to 16 requests in order. The echo route accepts up to 16 KiB of decoded body with `Content-Length` or chunked transfer encoding. [HTTP server example](examples/http-health-server.xts)

For larger uploads, use `await http.serveStream(listener, workers, maxBodyBytes, open)`.
The [upload example](examples/http-stream-server.xts) accepts up to 8 MiB.
Run the server, then set `PORT` to the printed port in another terminal.

```sh
xtsc run examples/http-stream-server.xts --release
curl --data-binary 'abc' "http://127.0.0.1:$PORT/upload"  # 3:294
```

`open` returns one synchronous consumer per request. Read each borrowed slice
during its `data` call. Use `bodyNext()` to continue or `bodyPause(ms)` to
delay delivery. Return `bodyRespond(response)` on `end` and release any
application resources on either `end` or `abort`. The two-second read budget
includes headers and pauses. Responses remain buffered up to 16 KiB.
[Streaming API and limits](docs/spec.md#流式-http-请求体)

`await http.createServer(listener, workers, handler)` runs a synchronous handler
after reading the request head. Use `await http.createServerWithBody(listener,
workers, handler)` to receive up to 16 KiB of decoded body in a read-only slice
valid for the handler call. `strings.decodeUtf8` copies that slice into an owned
string and reports invalid UTF-8 via `.ok`. Run `xtsc run examples/http-kv-server.xts`
and use `PUT` and `GET` on `/kv/<key>` to store and retrieve text for the current
process. [KV example](examples/http-kv-server.xts) · [HTTP APIs](docs/spec.md#http-服务端与客户端入口)

To save the KV state across process restarts, run from a directory dedicated to
one server process and pass `--snapshot` to the program:

```sh
xtsc run /path/to/static_ts/examples/http-kv-server.xts -- --snapshot
```

Each `PUT` copies the committed map, applies the update and encodes it with
`json.stringify`. The server switches to the new map once it has atomically
replaced `kv.json` in the working directory.
A failed save returns HTTP 500 and keeps the previous values in memory and on
disk. Restart from the same directory to load the saved JSON. A snapshot can
hold up to 64 keys and 256 KiB including the final newline. Writes are synchronous and
the process stops before listening if an existing snapshot cannot be restored.
[Snapshot implementation](examples/http-kv-snapshot.xts)

`await http.fetch(url)` issues an HTTP or HTTPS GET and returns the status and
UTF-8 body. Pass a second argument to set a timeout in milliseconds. Run
`xtsc run examples/http-fetch-async.xts` to see a timer and local HTTP peer run
while the client is waiting. [HTTP fetch example](examples/http-fetch-async.xts)

The compiler provides `std` by default. An explicit namespace import can still give it another name.

```ts
fn main(): void {
  std.print("ready=");
  std.println(true);
}
```

Named imports such as `import { print, println } from "std";` also work. `print(value)` writes UTF-8 without a trailing newline. `println(value)` appends a newline, and `println()` writes just the newline. Both functions accept `string`, `boolean`, `number`, `u8`, `u32`, `i32` and `usize` using the same formatting as `.toString()`. They format primitive values without allocating in the string arena. The compiler bundles `std` and includes its output code on import.

The standard library also exposes `abs`, `min`, `max`, `floor`, `ceil`, `round`, `trunc`, `sqrt`, `cbrt`, `pow`, `exp`, `log`, `log2`, `log10`, `sin`, `cos`, `tan`, `asin`, `acos`, `atan`, `atan2`, `hypot` and `fmod`. These functions use the host C math library and retain its NaN, infinity, domain and rounding behavior. `abs` has `number` and `i32` overloads. The `i32` overload traps on the minimum value instead of invoking undefined C behavior. Import the functions from `std` or call them through its namespace.

Import `time` for clocks, UTC conversion and formatting. `unixMillis()` reads the wall clock in milliseconds since the Unix epoch. `monotonicNanos()` returns nanoseconds from a monotonic clock for elapsed-time measurements. `utcFromUnixSeconds(seconds)` and `utcFromUnixMillis(milliseconds)` return the exported `DateTime` record with `year`, `month`, `day`, `hour`, `minute`, `second` and `weekday` fields. Weekday uses 0 for Sunday through 6 for Saturday.

`DateTime` is a type for annotations and record fields, not a callable constructor. Import it by name for a local annotation, and construct values through one of the UTC factories:

```ts
import * as time from "time";
import { DateTime } from "time";

const date: DateTime = time.utcFromUnixSeconds(1_700_000_000);
```

`unixSecondsFromUtc(year, month, day, hour, minute, second)` performs the reverse conversion for Proleptic Gregorian UTC fields. It returns `UnixSecondsResult` with `ok: true` and `seconds: usize` on success, or `ok: false` and a stable error code. Code 1 rejects years before 1970, code 2 rejects an invalid month, code 3 rejects an invalid day, code 4 rejects an invalid time and code 5 rejects a value beyond the `usize` second range. If several fields are invalid, the error code follows the order `1 > 5 > 2 > 3 > 4`. The function validates leap years and does not trap for invalid input.

```ts
import * as std from "std";
import * as time from "time";

const converted = time.unixSecondsFromUtc(2023, 11, 14, 22, 13, 20);
if converted.ok {
  std.println(`unix-seconds=${converted.seconds}`);
}
```

Standard library results with two outcomes expose a read-only `ok` discriminant. The checker narrows an immutable result in `if result.ok { ... }` and `if (result.ok) { ... }`. TCP reads and JSON lookups use `kind` to distinguish `eof` and `missing` from success and failure.

`utcIso(date)` formats `DateTime` fields as `YYYY-MM-DDTHH:mm:ssZ` with at least four year digits. ISO expanded years use a leading `+` above 9999, for example `+10000-01-02T03:04:05Z`. `formatUtc(date)` uses the readable `YYYY-MM-DD HH:mm:ss UTC` form. Readable output retains the complete decimal year without a sign. Formatting trusts the supplied record and does not revalidate fields from a hand-constructed `DateTime`.

Calendar conversion uses integer Gregorian arithmetic and accepts non-negative Unix timestamps. `DateTime.year` is `usize`, so conversion covers the full `usize` second range. It does not read the process time zone or C `tm`. `unixMillis()` returns `usize` and traps with `integer overflow` if the host wall clock is earlier than the Unix epoch. The current native clock binding uses `clock_gettime` on macOS arm64. Clock reads and calendar conversion require no allocation. ISO and readable formatting use the runtime string arena. The compiler emits only the reached `time` functions.

Import `os` to sleep or launch a process. `os.sleepMillis(milliseconds: usize)` blocks the current thread and retries with the remaining duration after `EINTR`. `await os.sleep(milliseconds)` suspends the current async task. Native clock and blocking sleep errors abort the process.

Import `task` to run work on the runtime's worker pool. Inside `async fn`, `const pending = task.spawn(worker, value)` submits a named XTS function and returns an inferred `Task<T>`. `await pending` reads its result while keeping the event loop available. An async worker can suspend on a timer or a TCP or file transfer. The pool can run another task on the same thread during the wait. Try `XTS_TASK_WORKERS=1 xtsc run examples/task-async.xts`. [Task API](docs/spec.md#提交并行计算任务)

Run `xtsc run examples/async-lifetime.xts` to see a task awaited twice. The [example](examples/async-lifetime.xts) prints `42`. The compiler can release the caller's handle after the last wait and reuse a coroutine frame field for two fixed byte arrays of the same type used in separate phases. I/O keeps its buffer alive until completion. Dropping a handle lets the worker finish normally.

Use `fs.open(path, "r")` and check `.ok` before taking `.file`. The file and its borrowed `.stream` share one cursor. Both support `await file.read()` for one owned chunk and `await file.readAll()` for the remaining bytes up to a default of 16 MiB. Check `.ok` before using `.data`. The compiler releases local file handles on scope exit, including early returns.

In [the file copy example](examples/file.xts), each `const chunk = await file.read()` takes ownership of the read buffer. It stays valid through `await writer.writeAll(chunk.data)` and is released at the end of the iteration. The same optimization applies to `readAll()` when the compiler can verify every use. If a reference escapes, the runtime keeps the longer lifetime.

Replace the former `fs.openRead` and `fs.openWrite` with `fs.createReadableStream` and `fs.createWritableStream`. These factories return an owning `.stream` on success. The `"w"` mode stages output until an explicit commit. The `"rw"` mode and `fs.createReadWriteStream` modify existing files in place without rollback.

For reusable storage, copy a file of any number of chunks with one 64 KiB buffer. Only the prefix reported by `bytesRead` belongs to the current chunk. A successful zero-byte read ends the stream. Publish a completed write with `fs.commit` or discard it with `fs.close`. On macOS, output directories writable by the group or others must have the sticky bit. Windows native verification is pending.

```sh
xtsc run examples/file.xts -- input.bin owned-copy.bin
xtsc run examples/fs-stream.xts -- input.bin sync-copy.bin
XTS_TASK_WORKERS=1 xtsc run examples/task-io.xts -- input.bin async-copy.bin
XTS_TASK_WORKERS=1 xtsc run examples/task-tcp.xts
```

Open streams before calling `task.spawn`. Bind and await tasks borrowing files in the same block before any exit. TCP waits use the event loop. File transfers use one separate thread per active entry, started on demand. Opening, committing and closing a file are synchronous. [Stream contract](docs/spec.md#文件流) · [File worker](examples/task-io.xts) · [TCP workers](examples/task-tcp.xts)

On macOS and Windows, `fs.readText(path, maxBytes)` accepts a string path and an optional byte limit, defaulting to 16 MiB. Check `ok` before reading `text`. `fs.writeText(path, text)` replaces the file and reports `bytesWritten` on success. Error 13 means invalid text encoding and error 14 means the file exceeds the read limit. Both APIs preserve the BOM, embedded NUL characters and line endings.

Run `xtsc run examples/callback-return.xts --release --metrics` to follow a [callback result](examples/callback-return.xts) through two different records. The example prints `5388890` and reports zero managed heap allocations for 500,000 iterations. The caller can supply storage for new text when it only reads the length. Stored results and existing strings keep their lifetimes. [Return rules](docs/spec.md#同步回调返回值) · [HTTP comparison](docs/adr/0009-static-ownership-and-string-returns.md#v89-跨同步调用的返回值存储)

A [borrowed callback](examples/borrowed-callback.xts) can use a stack environment through direct calls to synchronous XTS functions. The compiler checks each parameter independently. Returning or saving a callback still preserves its captures. Run `xtsc run examples/last-use.xts --release --metrics` to see a local Buffer released after the last statement using its alias. [Lifetime rules](docs/spec.md#同步回调借用) · [Benchmark results](docs/performance-v88.md)

Run `xtsc run examples/local-closure.xts --release --metrics` to check [local closures](examples/local-closure.xts). The example prints `124999750000` and reports zero object allocations over 500,000 iterations. XTS can keep the environment of a directly called arrow on the stack, including calls through immutable aliases. If a returned closure shares a captured variable with a local closure, both closures still share one stable binding. [Storage rules](docs/spec.md#29-原生函数值)

Run `xtsc run examples/record-return.xts --release --metrics` to try [record and Result returns](examples/record-return.xts). The example prints `10777780`. Both fields are used only to read their lengths, so their short strings stay in caller storage. Fields retained by another scope keep their original lifetime. [Scope and measurements](docs/adr/0009-static-ownership-and-string-returns.md#v86-记录与判别联合的返回字段)

Run `xtsc run examples/buffer-return.xts --release --metrics` to try [Buffer returns and borrowing](examples/buffer-return.xts). The example prints `6500000`. The compiler can store up to 128 bytes inline when it proves the result stays local. Larger results use storage released on scope exit. A function can borrow one argument and retain another. Aliases keep their usual meaning. [Ownership and limits](docs/adr/0009-static-ownership-and-string-returns.md#v85-跨函数-buffer-借用与返回)

On macOS and Windows, `fs.readBytes(path)` returns an owned `bytes.Buffer` in `data` when `ok` is true. The optional second argument limits the number of bytes read, with the same 16 MiB default as `readText`. Pass the buffer directly to `fs.writeBytes(path, data)` for an exact binary copy. [Copy a file](examples/windows/copy-bytes.xts) · [Binary file APIs](docs/spec.md#二进制文件)

On macOS and Windows, `fs.fileSize`, `fs.makeDirectory`, `fs.removeFile`, `fs.removeDirectory`, `fs.renamePath` and `fs.listDirectory` accept string paths or UTF-8 byte slices. Both paths in `renamePath` must use the same representation. Use `fs.listDirectory(path)` to get a `DirectoryResult` without `unsafe`. Check `listing.ok` before using `listing.names.size`, `listing.names.has(name)` or `listing.names.forEach(visitor)`. The optional `maxEntries` argument defaults to 65,536. Exceeding it returns code 14 and no partial set. [List a directory](examples/windows/list-directory.xts) · [File and directory example](examples/windows/file-ops.xts) · [Path overloads](docs/spec.md#文件与目录的字符串路径)

`fs.stat(path: string)` returns a read-only `StatResult`. Check `info.ok` before using `isFile`, `isDirectory`, `isLink`, `size` or `modifiedMs`. Other entry types have all three flags clear. Only regular files report a byte size. The timestamp is in whole Unix milliseconds. The final link is inspected without following it, including Windows reparse points. Parent components use host path resolution. Check each operation independently because entries can change after enumeration. [Platform verification](docs/status.md#当前自举包和复现)

On macOS the lower-level `fs` file and directory APIs use UTF-8 byte slices for paths. `fs.readFileInto(path, destination)` fills caller-owned `MutSlice<u8>` storage and returns `FileReadResult` with `bytesRead` and `truncated`. `fs.writeFile(path, data)` returns `FileWriteResult`; it stages a complete file in a private `.xts-io.*` directory, flushes it, restores the complete destination mode, fsyncs it, compares the staged entry with the opened inode and publishes it with one `renameat` call. A guard descriptor keeps that inode alive through the final check. A changed staging entry returns code 12 and leaves the old destination unchanged. Cleanup by name runs only when the parent has no group or other write permission, or has the sticky bit. `fs.fileSize(path)` returns `FileSizeResult`. Reads and size checks open the path once with `O_NONBLOCK|O_CLOEXEC` and verify that descriptor with `fstat`, so a FIFO, device or directory replacement returns code 4 instead of blocking. `fs.listDirectory(path, destination, capacity)` writes complete NUL-separated entry names into caller-owned storage and reports `bytesWritten`, `entryCount` and `truncated`. POSIX names cannot contain NUL, so entry names containing newlines remain recoverable without escaping or ambiguous collisions. `fs.makeDirectory` creates one directory. `fs.removeFile` pins the parent directory, accepts a file or symbolic link, and rejects directories with code 4. `fs.removeDirectory` removes only an empty directory, and `fs.renamePath` atomically replaces a destination on the same filesystem.

Errors use stable codes 1 through 8 for invalid paths, missing files, permissions, wrong node type, long paths, exhausted space, other I/O failures and close failures. Directory and mutation APIs add 9 for an existing target, 10 for a non-empty directory and 11 for a cross-device rename. File publication adds 12 when its staging directory or temporary entry changes unexpectedly. Paths must be shorter than 1,024 UTF-8 bytes, with a maximum accepted length of 1,023 bytes. The descriptor and staging details above apply to macOS arm64. Append, streaming and offset I/O, recursive deletion, metadata updates and parent-directory sync are still pending.

The 0700 staging directory prevents another UID from replacing its `publish.*` entry after the directory is opened. A destination parent that is writable by group or other users without the sticky bit does not provide unconditional cross-UID isolation, and its empty staging directory may remain after a successful publish. Same-euid processes, root and principals with effective ACL access to the staging directory are outside the identity-check boundary and can replace the source between the final check and `renameat`. Darwin has no rename-from-fd, so that window cannot be removed. Any writer with access to the destination name can also replace the published result.

Process APIs use a length-bounded, NUL-separated argument slice. `os.runCommand(tokens)` waits for the child and returns `ProcessResult`. `os.runCommandCapture(tokens, output, capacity)` redirects only stdout, copies up to the caller's capacity and continues draining the pipe so a large output cannot deadlock the child. An exit status is reported as 0 through 255, and signal termination as `128 + signal`. Empty tokens are ignored. The allocation-free wrapper accepts at most 16 non-empty arguments and 512 copied bytes including terminators. Codes 1, 2, 3, 6 and 7 report an invalid argument list, a missing program, permission denial, a resource limit and a spawn/pipe/wait failure. The child inherits stdin, stderr, environment and the current directory. This macOS arm64 slice does not invoke a shell and does not provide timeouts, process groups, signal forwarding or separate stderr capture.

## Explain allocations

```sh
xtsc examples/explain-alloc.xts --explain-alloc
xtsc examples/explain-alloc.xts --explain-alloc --json
xtsc run examples/explain-alloc.xts --metrics
```

Use the first command to inspect storage decisions without building or running the program. The [example](examples/explain-alloc.xts) returns a seven-character string. The call at line 8 uses managed storage because the compiler cannot prove that the use at line 9 stays local. The encoded Buffer has a local slot with 128 inline bytes. The last command runs the program, prints `7` and reports 14 managed bytes for the string on macOS arm64.

The report covers emitted user code, including functions that may never run. A conditional site may allocate depending on its input. An unknown call has no complete allocation summary. An empty report cannot establish that a program is allocation-free. For a saved file in VS Code, run **XTS: Explain Allocations** from the command palette and open the XTS output channel. [Report format](docs/spec.md#静态分配说明)

## Declare a no-GC contract

```xts
nogc fn increment(value: i32): i32 {
  return value + 1;
}

nogc fn apply(value: i32, visit: nogc (item: i32) => i32): i32 {
  return visit(value);
}
```

Ordinary checks and builds verify every concrete `nogc fn`, even in a library
without `main`. A callback parameter can require `nogc` even when its caller
passes an ordinary synchronous function. The compiler follows the selected
implementation across imports and unannotated `const` aliases. It validates
the body and checks the cost of creating captures separately.

```xts
fn step(n: i32): i32 { return n + 1; }

fn main(): void {
  const next = step;
  std.println(apply(41, next));
}
```

Here `apply` uses the contract above. The ordinary signature of `step` stays
visible in type hints and wins an exact ordinary overload. A plain function
annotation, a mutable alias or an unknown callback parameter cannot provide
evidence of a specific implementation. Use an explicit `nogc` type to carry
the guarantee through such a boundary. [Run the generic example](examples/nogc-inference.xts)
with `xtsc run examples/nogc-inference.xts --no-gc --release` to print `42`.

A synchronous helper may borrow and invoke its last required callback
without declaring a new effect. The compiler verifies each direct caller's
argument independently, including forwarding through inferred `const`
aliases. An explicit `nogc fn` must satisfy its promise for every permitted
argument. Declare its callback type as `nogc` if the body needs that guarantee.

Run [the example](examples/nogc-contract.xts) with
`xtsc run examples/nogc-contract.xts --no-gc --release` to print `42`.
The declaration allows scoped allocation. It does not disable the collector
for unrelated code or prove an indirect call safe under `--no-alloc`.
[Rules and limitations](docs/spec.md#nogc-函数与回调契约)

## Build without the tracing collector

```sh
xtsc examples/no-gc.xts --no-gc --check --json
xtsc run examples/no-gc.xts --no-gc --release --metrics
```

The [example](examples/no-gc.xts) borrows a string in a synchronous helper, waits for a timer and prints `7890`. Pass `--no-gc` on the build or run command to enforce the check and omit the tracing collector. The check alone writes no build artifacts and needs no C compiler.

Starting at `main`, the compiler follows direct calls and known immutable callback targets and rejects any reachable operation that may need managed storage or lacks a verified allocation contract. A `no_gc_violation` includes the failing location and a `callChain` of caller locations. In VS Code, run **XTS: Check No GC** on the saved entry and follow the links in Problems.

Scoped allocations are allowed. For example, a long string can use heap storage that the compiler releases at scope exit. Use `--metrics` to measure allocations. [Supported commands and limits](docs/spec.md#无追踪-gc-检查)

[Owned text](examples/owned-text.xts) shows how synchronous functions can return trimmed or sliced text directly into the caller's storage. In ordinary and `--no-gc` builds, a proven local result of `strings.substring`, `trim`, `trimStart`, `trimEnd` or `bytes.toUtf8` can grow beyond 64 UTF-16 units. Larger results allocate in the owner's scope and are released on scope exit. No new syntax is needed.

```sh
xtsc run examples/owned-text.xts --release --no-gc --metrics
xtsc examples/owned-text.xts --explain-alloc --json
```

The example prints two 65-unit strings. Its two outputs allocate 260 bytes in total and retain zero bytes in the XTS heap on exit. The same program fails `--no-alloc`.

## Build without dynamic allocation

```sh
xtsc examples/no-alloc.xts --no-alloc --check --json
xtsc run examples/no-alloc.xts --no-alloc --release --metrics
```

`--no-alloc` is the strict form of `--no-gc`: it rejects conditional, dynamic and unknown allocation sites in the call graph reachable from `main`. The [example](examples/no-alloc.xts) uses fixed arrays, scalar records, recursion, pure math, string queries and runtime counters; its `--metrics` output reports zero allocated bytes and zero managed heap usage. The compiler still omits the tracing collector when the check passes.

The strict check is deliberately conservative. A string join with an unknown length, a mutable or escaping binding still uses a conditional runtime path, so it is rejected. Map and Set creation, dynamic objects, closures that escape, tasks, timers, file and network buffers, JSON, unknown native functions and indirect calls need a proof that this version does not yet derive. Literal strings, `std.println` of scalar values, fixed-size arrays and verified allocation-free internal calls pass. [Runtime contracts and limits](docs/spec.md#无动态分配检查)

Starting with v95, local immutable string templates and joins with a static upper bound of 64 UTF-16 code units, bounded number formatting, fixed arrays of up to 128 bytes passed to `bytes.from`, bounded `bytes.fromUtf8`, `bytes.slice` and `bytes.concat` can also pass when the compiler proves the inline path. The [bounded example](examples/no-alloc-bounded.xts) prints `xitem-7`, `2`, `5`, `4` and reports zero allocated bytes with `--metrics`. Oversized values, unknown parameter lengths, escaping aliases and unverified operations remain rejected. [Bounded proof rules](docs/spec.md#有界内联证明)

In v97, `--no-alloc` can give `strings.substring`, `trim`, `trimStart` and `trimEnd` a local destination for inputs bounded by 64 UTF-16 code units. A local `bytes.toUtf8` result can use the same storage for inputs of at most 64 bytes. The decoder still rejects malformed UTF-8. These limits apply to the static proof only. Ordinary strings and buffers can be longer.

```sh
xtsc run examples/no-alloc-bounded.xts --release --no-alloc --metrics
```

## Runtime metrics

Run `xtsc run examples/prof.xts` for a [working example](examples/prof.xts). With v85 the example prints `buffer bytes = 3` and `allocated bytes = 0`. The three bytes fit in local storage, so they do not increase the managed heap counter.
Use `prof` to observe a live program. Import it from `"std"`, use
`import * as prof from "prof";`, or call `std.prof.memory()` directly.

```ts
import { prof } from "std";

fn main(): void {
  const memory = prof.memory();
  std.println(memory.rss);
  std.println(memory.objectAllocations);
  std.println(prof.gc().cycles);
  std.println(prof.resources().openFiles);
}
```

To measure an existing program without editing it, use either command below.
Both executables print one JSON record on stderr when `main` returns.
Arguments after `--`, stdout and the exit status are preserved.

```sh
xtsc run examples/main.xts --metrics
xtsc examples/file.xts --release --metrics -o copy
./copy input.bin output.bin 2>metrics.json
```

RSS and peak RSS cover the whole process. Managed heap counters and GC totals
belong to the calling thread. `objectAllocations` counts heap object allocation
requests since thread startup. It cannot tell how many objects are still live.
Delivered file buffers and local collection tables contribute to cumulative
allocation even after their current heap usage returns to zero.
Resource counts cover the active entry's file and socket tables. Sampling is
silent and never forces a GC. The compiler omits profiling when no `prof`
function is emitted and `--metrics` is absent. [Counter definitions](docs/spec.md#运行时统计-prof)

## VS Code

The zero-dependency extension in `editors/vscode` registers `.xts`, highlights native types and intrinsics, provides snippets, completes namespace functions after `.`, checks and lints files on save, shows inferred local types as inlay hints, and exposes a document formatting provider backed by `xtsc fmt --stdin`. The Rust workspace build and the current self-hosted drivers for macOS and Windows provide `xtsc check-server` for checks and lint. They reuse parsed modules and eligible function checks within one VS Code window. A compiler that does not support the protocol automatically falls back to one process per request. The extension contributes itself as the default `static-ts` formatter and adds Format and Lint buttons to the editor title bar. The editor's Run button saves the current file and runs `xtsc run` in the integrated terminal.

```sh
code --extensionDevelopmentPath="$PWD/editors/vscode"
./editors/vscode/package-vsix.sh
code --install-extension dist/static-ts-vscode-0.1.94.vsix
```

Set `staticTs.compilerPath` to the absolute path of the verified `stage2/xtsc`. When the compiler path is left as `xtsc`, the extension selects `xtsc` from `PATH`, then falls back to the workspace release or debug build. On Windows, point the extension at `stage2/xtsc.exe` in the [Windows bundle](bootstrap/README.md#windows-分模块构建). The XTS output channel shows the selected compiler and transport. Set `staticTs.checkServer` to `false` to force one process per check or lint. A packaged `.vsix` can be installed with `code --install-extension <file>.vsix`. Enable VS Code's standard `editor.formatOnSave` setting to format through the registered provider on each save.

## Bootstrap lexer

The first compiler module written in XTS is `compiler/lexer.xts`. It reads a UTF-8 source file and produces tokens, values, spans and lexical diagnostics as JSON. `compiler/buffer.xts` owns the byte-buffer growth logic. Native allocation and I/O use the libc declarations in `compiler/platform.xts`.

```sh
cargo build --release
python3 bootstrap/bootstrap.py verify seed-v0
python3 bootstrap/bootstrap.py verify seed-v1-lexer-r2
./target/release/xtsc compiler/lexer.xts --release --no-cache -o /tmp/xts-lexer
/tmp/xts-lexer examples/main.xts
python3 bootstrap/verify_lexer.py --output /tmp/xts-lexer-check.json
```

On macOS arm64, `python3 bootstrap/self_host.py --output target/self-host/first` builds and verifies two generations from the pinned seed. Run `python3 bootstrap/self_host.py --from-stage target/self-host/first --output target/self-host/next` to rebuild from a verified XTS stage2. Both commands run without Cargo or rustc. The XTS bootstrap driver builds executables, objects and dynamic libraries and emits C and ABI declarations. See [bootstrap/README.md](bootstrap/README.md) for the compiler bundles, ABI checks and remaining release gates.

The XTS parser in `compiler/parser.xts` uses the XTS lexer and emits JSON ASTs with source spans. It handles arithmetic, comparison and logical expressions, postfix chains and basic literals. Its `--module` mode parses functions with named type annotations and bodies containing bindings, branches, returns, assignments and expression statements. [Bootstrap commands](bootstrap/README.md)

## Unsafe and native operations

Use `unsafe` to take an address, cast a raw pointer or dereference it. A null check with `ptrIsNull` is safe.

```ts
import * as std from "std";

declare fn malloc(size: usize): Ptr<u8>;
declare fn free(pointer: Ptr<u8>): void;

fn main(): i32 {
  let value: u32 = 41;
  unsafe(() => {
    const pointer: Ptr<u32> = addressOf(value);
    ptrWrite(pointer, ptrRead(pointer) + 1);
    const bytes: Ptr<u8> = malloc(4);
    if (ptrIsNull(bytes)) {
      return 1;
    }
    ptrWriteVolatile(pointer, ptrReadVolatile(pointer));
    free(bytes);
    asm("nop");
  });
  std.println(value);
  return 0;
}
```

`addressOf`, pointer access, `ptrOffset`, `asm` and every native extern call require an unsafe block. `addressOf` accepts mutable locals or mutable array elements. `Ptr<T>` and `ReadonlyPtr<T>` support scalars, fixed-layout `string` slots, pointers and supported value records. `Ptr<void>` and `ReadonlyPtr<void>` carry opaque addresses. Pointer lifetime, null, alignment and provenance are trusted at this unsafe boundary. `ptrOffset` computes element offsets through `uintptr_t` and traps when the byte offset overflows. The current `asm` form accepts only empty, `nop` or `nop;` so unmodeled register clobbers cannot break generated code. C externs get an internal C identifier with the original link symbol, which avoids conflicting with system headers for names such as `malloc` and `free`.

Exported functions check every `Slice<T>`, `MutSlice<T>` and `string` argument before entering the function body. A non-empty value must have non-null storage, a length that cannot overflow the element-size multiplication, and suitable alignment. These failures trap with a source location. The C caller supplies valid storage and gives each `MutSlice<T>` argument exclusive access to its storage for the duration of the call.

## Build cache

The self-hosted XTS compiler uses opt-in C/ABI and object caches via `--cache-dir` or `XTSC_CACHE_DIR`. Linking always reads the current inputs. On [Windows x64](bootstrap/README.md#windows-分模块构建) and macOS arm64, add `--incremental` to reuse individual module objects. `--verbose` reports how many objects were reused and compiled. Each module tracks the function signatures and type layouts it uses. [XTS cache behavior and benchmarks](bootstrap/README.md#xts-驱动构建原生产物)

### Rust seed cache

Identical builds reuse a cached executable, object or `.dylib`, generated header and optional `--keep-c` source without running type checking, C generation or Clang. The key covers the path and contents of every loaded module, output kind, optimization profile, `--keep-c`, the current working directory, the `.dylib` install name, the final executable basename on macOS, the Unix process umask, the C compiler identifier and version, an allowlist of compiler-related environment variables, host OS and architecture, the full SHA-256 of the running `xtsc`, and the compiler executable identity. Compiler files up to 1 MiB are also content-hashed. Candidate Clang system and user configuration directories, including `CLANG_CONFIG_FILE_SYSTEM_DIR` and `CLANG_CONFIG_FILE_USER_DIR` overrides, are content-hashed as part of the compiler identity. The compiler version probe is cached by identity and an explicit `XTSC_TOOLCHAIN_FINGERPRINT` value, so repeated hits do not launch `clang --version`.

Caching is enabled by default. `XTSC_CACHE_DIR` or `--cache-dir <path>` selects its location; the default is a stable directory under the system temporary directory. Pass `--no-cache` to bypass it. Cache entries are staged and atomically published. Each manifest records the cache key, the size, SHA-256 and permission mode of the artifact, header and generated C source, plus a footer checksum and record count. A modified, truncated, permission-changed or misplaced entry is treated as a miss, discarded and rebuilt.

The manifest snapshots the recursive contents of every include search root named by `CPATH`, `C_INCLUDE_PATH`, `CPLUS_INCLUDE_PATH`, `OBJC_INCLUDE_PATH` and `OBJCPLUS_INCLUDE_PATH`, including roots that do not exist yet. Adding a shadow header at any depth, creating a previously missing root or retargeting a directory symlink invalidates the entry before Clang runs.

On a cache miss, `xtsc` runs `clang -M` first to discover the header dependency set and hash each file. The real build still uses `-MD -MF`. After compilation, the dependency set, header hashes, include directories and compiler configuration are checked again. If anything changed during the build, cache publication is skipped instead of binding an artifact to a different input version. Inputs or Clang configurations that use `__TIME__`, `__DATE__`, `__TIMESTAMP__` or `__BASE_FILE__` bypass cache publication because their preprocessed result can change without an input-file change. Both declared and canonical dependency paths are recorded. Make depfile escapes for spaces and literal `$$` are decoded, and tabs remain part of path names. A depfile with an unescaped CR or LF in a dependency path is rejected for caching. New cache roots are created with mode `0700` on Unix.

Cache restore and normal compilation validate every destination before copying or linking and stage the generated header, optional C source and primary artifact first. Publication backs up all previous destinations, then renames the staged files, and rolls every completed rename back if any step fails. The primary artifact is published last, so a failed build does not leave a new ABI header or C source paired with an old binary.

Builds with a non-empty `LIBRARY_PATH`, `COMPILER_PATH` or `CCC_OVERRIDE_OPTIONS` bypass the cache, because those mechanisms can inject arbitrary archive, object, response-file or configuration inputs that are not tracked. Primary output paths that collide with a generated `.h` or `--keep-c` `.c` sidecar are rejected before writing, including case-insensitive collisions on macOS and Windows.

The cache directory is an executable-content trust boundary. SHA-256 detects accidental corruption, not an attacker who can rewrite both artifacts and manifests. Do not point `--cache-dir` at a directory writable by untrusted users. A custom compiler wrapper is a trusted build input. When its behavior depends on external configuration, set `XTSC_TOOLCHAIN_FINGERPRINT` to a value that changes with that configuration. Compiler and SDK installations and ordinary input files must remain stable while a build runs. The pre/post snapshots reject observed concurrent changes, but they do not isolate the build from a hostile process that can repeatedly swap inputs.

A successful rebuild without exports removes a derived `<output>.h` only when it carries the xtsc marker or generated guard. User-owned headers with other contents are left untouched.

The Rust seed cache reuses complete builds. It still loads and hashes every module, and any source edit invalidates the whole program.

On the same one-file sample used below, nine cold misses measured a 424.6 ms median (`p95` 469.5 ms), nine `--no-cache` builds measured 205.4 ms (`p95` 232.0 ms), and twenty-one warm cache hits measured 39.9 ms (`p95` 49.7 ms). The preflight and complete input checks used for a race-safe fill add about 219 ms to a cold fill. The hit path is about 10.6x faster than a cold cached build but does not represent the 10,000-line acceptance workload.

## Performance baseline

`python3 bench/run.py` compares one exported `Slice<usize>` kernel against an equivalent C function linked with the same C harness. On macOS 27.2.1 arm64 with Homebrew Clang 22.1.6, the two most recent sets of five post-warmup runs at 20,000,000 repetitions measured XTS at 0.971x and 0.963x the C control. The tests covered 320,000,000 element additions; the generated object was 1,536 bytes and the resulting stripped executable was 33,928 bytes.

An assembly inspection of the same checked `sum` loop showed the slice length test hoisted into the loop condition. The loop retained the required integer-overflow check and had no separate per-element bounds branch. These are measurements of the current narrow slice, not a claim about every future kernel.

## Example

```ts
export fn sum(values: Slice<u32>): u32 {
  let total: u32 = 0;
  for (let index: usize = 0; index < values.length; index++) {
    total = total + values[index];
  }
  return total;
}
```

```ts
import * as std from "std";
import { sum } from "./core";

fn main(): i32 {
  const values: Array<u32, 5> = [1, 2, 3, 4, 5];
  const total: u32 = sum(values);
  std.println(total);
  return 0;
}
```

## Verification

```sh
cargo fmt --check
cargo test
cargo clippy --all-targets -- -D warnings
python3 bench/run.py
```

The current suite has 37 unit, 68 CLI, 15 record and 6 unsafe integration tests. It compiles and runs cross-module executables from `.xts`, verifies local type inference and JSON check hints, checks exhaustive union switches and their diagnostic positions, exercises idempotent formatting, empty files, comment boundaries, line endings, multibyte templates, operator spacing, atomic replacement and lint JSON, tests source and declaration extensions, links XTS consumers against generated ABI declarations for slices and records, verifies runtime bounds and overflow traps, checks left-to-right evaluation and single evaluation of indexed targets, exercises raw and volatile pointers, calls libc through aliased extern declarations, links an exported `.o` from C, checks exported-slice ABI rejection, verifies object output does not export host `main`, loads a generated `.dylib` through `dlopen`/`dlsym`, and covers cache hits, corruption, truncation, key binding, output-sidecar collisions, custom link inputs, complete umask permissions, working-directory changes, relative and system headers, new and nested shadow headers, tab and control-character dependency paths, Clang default configuration changes, volatile predefined macros, symlink retargeting, concurrent header changes, transactional multi-output rollback and concurrent fills.

The design scope and acceptance targets live in [docs/spec.md](docs/spec.md).

## License

XTS is source-available under the [MIT + No Claude License 1.0](LICENSE)
(`MITNC-1.0`, SPDX identifier `LicenseRef-MITNC-1.0`). It is not an
OSI-approved open-source license.
