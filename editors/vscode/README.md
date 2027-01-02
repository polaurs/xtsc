# XTS for VS Code

This extension provides syntax highlighting, namespace member completion,
function, type and constant definition navigation, snippets, compiler diagnostics, lint warnings,
inferred-type inlay hints, document formatting, and build and run commands for XTS.

With Windows v121 and extension 0.1.97, [native-return](../../examples/native-return/main.xts)
shows a `copy string` result. Member completion preserves the contract and inferred
values have type `string`. To link the example host, run
`xtsc run examples/native-return/main.xts --release --link examples/native-return/host.c`
from the repository root.

With Windows v120 and extension 0.1.96, open [readonly-pointer.xts](../../examples/readonly-pointer.xts).
A `ReadonlyPtr<u8>` can observe changes made through the original `Ptr<u8>`.
Use **XTS: Run Current File** to see the alpha value change from 128 to 255. Replacing
`ptrOffset(pixel, 3)` in the write with `ptrOffset(view, 3)` gives a
`readonly_pointer_write` diagnostic. Offset inlay hints retain the qualifier.

With Windows v119, open [mutable-text.xts](../../examples/mutable-text.xts)
and run **XTS: Explain Allocations**. Both joins show `string-join -> local`.
The `conditional` label describes the slot's overflow behavior. Run
**XTS: Check No Alloc** to verify that the example fits inline, then
`xtsc run examples/mutable-text.xts --release --metrics` from the project
root to check the actual heap counters.

With Windows v118 and extension 0.1.95, conflicting native declarations
highlight the second link name. Open the related location in Problems to
inspect the first declaration, including when it is in another module.
See the [native import header rules](../../docs/spec.md#原生导入头文件).

With Windows v117 and extension 0.1.94, hexadecimal and binary integers such
as `0xFF_80` and `0b10_01` are highlighted along with compound assignments
and conditional expressions. Format Document keeps `n?: i32` distinct from
`n == null ? 0 : n`. Module constants can contain multiline template text
without interpolation. A syntax error reported by both check and lint
appears once in Problems, with the compiler's specific error code.
Try [expressions.xts](../../examples/expressions.xts).

With v115, type `declare-borrow` to declare a native reader such as
`declare fn readLen(borrow text: string): usize from "read_len";`. Use this
only when the native code reads the text synchronously and keeps no alias.
Calls still require `unsafe`. Completion shows `borrow` on the declared
parameter. The allocation report describes argument storage separately from
the native implementation.

With v114, type `record-table` to insert a read-only table. The compiler infers
the length of `Array<Entry>` from its nonempty literal. Type `rows[i].` to see
the fields of the indexed record, or use Go to Definition on the field.
`record-slice` inserts an iteration over a read-only slice. `array-slots`
declares a fixed number of nullable slots, all initially empty.

With v113 or later, type `export-const` to declare a scalar constant such as
`export const ViewCount: usize = 9;`. In a consumer, import the module with
`import * as ui from "./ui";`. Typing `ui.` offers exported constants. Use
`array-const` to insert a fixed array and set its length to `ui.ViewCount`.
Go to Definition works in array lengths and ordinary expressions.

XTS uses `.xts` for implementations, native declarations, and generated
interfaces such as `math.d.xts`. The extension registers `.xts` as `XTS` with
the language identifier `static-ts`.

Edit `.ts` files in VS Code's TypeScript language mode, including when you
build them with `ts2xts`. For example, a `.ts` file containing an ordinary
class can be run with `ts2xts run path/to/file.ts`. The converter emits `.xts`
files that you can open in XTS mode. Native reference classes are supported by
the self-hosted compiler. Type `class` and enter a field type such as `string` or a named record such as `Point`. The snippet mirrors the type into the constructor parameter. In v22, completion inside a method follows record fields from `this.`, including nested paths such as `this.pose.position.` and records from named imports.

Import `* as json from "json"` with the v20 self-hosted compiler to complete `json.stringify`, `json.parse`, `json.get`, `json.at`, and `json.keyAt`. The extension also resolves a namespace alias such as `codec.` in an unsaved buffer.

## Compile-time selection and graphics

Use the Windows x64 v108 self-hosted compiler or a later compatible build.
The `when` and `when-feature` snippets select declarations and statement
blocks at compile time. Type `target.`, `build.` or `feature.` inside the
condition for predicate completion. Feature names are case sensitive.

```json
{
  "staticTs.features": ["trace", "gpu"],
  "staticTs.extraArgs": ["--release"]
}
```

These settings select the same branches as `xtsc run app.xts --feature trace
--feature gpu --release`. Diagnostics, type hints, definition locations and
namespace members follow the selection. After a successful check, the active
editor dims the bodies of unselected branches in the saved file. Editing the
file clears stale ranges. Formatting and lint examine both arms.

Use `vec3` and `mat4` to insert `std.math` expressions. The `window-loop`
snippet belongs in a function and uses `std.window` on Windows. It closes the
window on Escape or a system close request. Both libraries support direct
imports and `import { math, window } from "std";`. A visible window needs a
Windows desktop session.

## Syntax support and limitations

With the v100 self-hosted compiler, type `nogc-fn` to add a checked
synchronous function or `nogc-callback` to constrain a callback parameter.

```xts
nogc fn identity(value: i32): i32 { return value; }
nogc fn apply(visit: nogc (value: i32) => i32): i32 {
  return visit(42);
}
fn main(): void { std.println(apply(identity)); }
```

Ordinary checks validate declared contracts, including callbacks used inside
a `nogc` body. Use **XTS: Check No GC** to check the whole entry point.
A `nogc` function may still allocate scoped storage. Use **XTS: Check No
Alloc** when you also require a proof that the program cannot allocate.

Starting in v101, the compiler can also prove the contract when a callback
argument names an ordinary synchronous function or an inferred `const` alias.
For example, keep the `apply` definition above and try the following code.

```xts
fn step(value: i32): i32 { return value + 1; }
fn main(): void {
  const alias = step;
  std.println(apply(step));
  std.println(apply(alias));
}
```

Completions still show `step(value: i32): i32` and the alias keeps its ordinary
function type. If the implementation changes to require managed storage,
checking the caller reports `no_gc_violation` at the failing operation.
An explicit ordinary annotation such as
`const plain: (value: i32) => i32 = step;` drops the proof. Passing `plain`
to `apply` then fails the argument check. Keep an explicit `nogc fn` declaration
for a public guarantee that must hold even when nobody passes the function
as a callback.

The grammar recognizes `v_object`, `v_value`, and `undefined`. Use
`v-object` to insert a dynamic object and a checked property read.
The compiler reports `v_value` in inlay hints for dynamic property reads.

Use `if-bare` to insert `if condition { ... }`. The compiler also accepts
`if (condition)`. An unparenthesized header requires a block, including in
an `else if` chain. Format Document preserves the choice of header syntax.

Use `if-const` to evaluate an expression once and bind its result for the
condition and both branches. A semicolon separates the initializer from the
condition. For a `Result<T, E>`, the compiler narrows to `value` in the
`result.ok` branch and to `error` in the `else` branch. The binding ends with
the conditional.

```ts
if const result = strings.parseInt(text); result.ok {
  std.println(result.value);
} else {
  std.println(result.error);
}
```

The grammar and snippets recognize `interface` declarations, including
single-base and multi-base `extends`. An interface can declare fields and
read-only method signatures for structural composition. A base list is
flattened left to right with a depth-first field layout. Diamond fields with
identical types are deduplicated, and the derived interface's fields follow the
inherited fields. Statically known record values support
field reads through an interface type.

`readonly` is highlighted on class, record, union, and interface fields. A
readonly class field can be initialized once by its declaration initializer or
by a direct `this.field` assignment at the start of its constructor. The
compiler reports `readonly_field_assignment` on later assignment, increment,
decrement, or `addressOf`, including access through an instance alias. Record
and union fields use the same diagnostic after literal initialization. The
modifier preserves field order and layout.

Record literals support shorthand fields such as `{ head, body }`. The compiler
resolves each shorthand identifier in the enclosing scope. A named request
record can carry read-only slice fields across a synchronous call, as in
`item({ head, body })`. The editor uses the compiler to check the field types
and the call-scoped borrow.

Use `function-type` to name a synchronous function signature. A record can
hold a callback in a `readonly` field and invoke it through that field.

```ts
type Save = (key: string, value: string) => boolean;
type Store = { readonly save: Save; };

fn put(store: Store): boolean {
  return store.save("key", "value");
}
```

The existing type declaration and arrow scopes highlight this syntax. The
compiler checks callback arguments, field initialization, and assignments in
the editor.

Use `type-generic` to declare a generic record. Use `import-res` for
`res.Option<T>` and `res.Result<T, E>` or `import-result` for a named import
from `"res"`. The grammar highlights declaration parameters.
Diagnostics and inferred-type hints use the compiler's concrete instances,
such as `Result<Reading<i32>, InputError>`. HTTP route signatures display
`Request<Slice<u8>>` for handlers receiving raw request bytes.

Use `fn-generic` to insert a synchronous generic function. The grammar
highlights `fn identity<T>` and same-line explicit calls such as
`identity<i32>(value)`. Calls with an inferred type argument show the concrete
return type in inlay hints. Go to Definition opens the generic declaration.

Interface methods remain a static witness compiled into the contract check.
The compiler does not create a vtable or provide dynamic method dispatch, so
calling a method through an interface value is rejected. Interfaces, including
derived interfaces, are source-level contracts and cannot cross a public C ABI
boundary. Export a concrete record or an ABI-supported free function instead.

## Integer and string switch

With Windows v116, `switch-value` inserts an integer switch and `switch-string`
inserts a string switch. The [runnable example](../../examples/value-switch.xts)
uses a module constant as a case label and a function call as the selector.
The selector runs once. Labels must be same-type constants or fitting integer
literals. Matching uses the complete UTF-16 value, including embedded zeros.

Each case has its own block. A missing `default` leaves an unmatched path,
so a function returning a value may need a return after the switch. A final
`default` covers that path. In loops, `break` and `continue` affect the loop.
Case labels support completion and Go to Definition for imported constants.
The compiler reports `duplicate_switch_case` for equal values after alias
resolution and `invalid_switch_case` for dynamic or out-of-range labels.

## Discriminated-union switch

The grammar highlights `switch`, `case`, and `default` as switch control
keywords. The `switch` snippet starts with a selector on an immutable union
value's discriminant field, inserts a block-bodied case, and ends with a single
`default`. The `switch-case` snippet inserts another block-bodied case.

The selector must be the discriminant field of an immutable union local or
function parameter. Each case uses a string or boolean literal that matches
the discriminant type. Each case and default
body must be a block, and control exits that block without falling through.
`switch` has no break statement of its own. Without `default`, every variant
must have a case. A single `default` must be last, and it is rejected when all
variants were already covered. Cases narrow the selected union to their variant,
and a default narrows to the unlisted variants. An exhaustive switch is
guaranteed to exit when every branch exits.

Compiler diagnostics use the stable codes `invalid_switch_selector`,
`invalid_switch_case`, `duplicate_switch_case`, `non_exhaustive_switch`,
`unreachable_switch_default`, and `invalid_switch_default`. An unknown case
label uses `unknown_union_tag`. The extension publishes these code strings
exactly as returned by `xtsc`. Switch support does not add dynamic dispatch to
interface method calls.

输入 `map`、`map-i32` 或 `set` 片段可以直接创建 `std.collect.Map` 和 `std.collect.Set`。通过 `collect` 或 `std.collect` 构造的实例、具名参数和局部别名都能补全对应的方法和字段。例如 `scores.` 可以显示 `get(key: string): boolean | null`。

`map-foreach` 和 `set-foreach` 片段按插入顺序遍历集合。Map 回调先接收值，再接收键。Set 回调只接收元素。点补全会读取编译器随附的标准库，显示当前实例的回调类型。遍历时新增或删除键会触发运行时错误。

## Install

输入 `net-import` 可插入 `net` 导入。在 `net.` 后可查看监听、连接、收发和关闭的函数签名。仓库中的 `examples/net-loopback.xts` 演示了完整回环。

`import-time`、`import-os` 和 `import-fs` 可插入对应模块的导入。`time.` 补全时钟和 UTC 日期，`os.` 补全休眠和进程，`fs.` 补全文件和目录操作。

Build the dependency-free VSIX from the repository:

```sh
code --install-extension "$(editors/vscode/package-vsix.sh)"
```

For extension development, run `code --extensionDevelopmentPath="$PWD/editors/vscode"` from the repository root.

## Requirements

The compiler must support:

```sh
xtsc --check --json path/to/file.xts
```

It must write one JSON object to stdout. Diagnostics and hints use 1-based
line and column numbers, as shown below.

```json
{
  "version": 1,
  "success": false,
  "diagnostics": [
    {
      "path": "/project/src/main.xts",
      "line": 2,
      "column": 3,
      "endLine": 2,
      "endColumn": 8,
      "message": "expected a type"
    }
  ],
  "hints": [
    {
      "path": "/project/src/main.xts",
      "line": 2,
      "column": 8,
      "label": ": u32"
    }
  ]
}
```

The current Rust workspace build and both self-hosted check-server implementations
bundle support low-latency checks with this command.

```sh
xtsc check-server
```

The server writes `XTS-CHECK-SERVER 2` and then handles newline-delimited
requests. A request is `<check|lint> <id> <hex-path>`, where `hex-path` is the
UTF-8 filesystem path encoded as hexadecimal. A response is
`<id> <byte-length>`, a newline, exactly that many bytes of the existing check
or lint JSON, and a trailing newline. The client verifies the handshake,
request id, byte length, trailing newline and JSON before applying a result.
The timeout covers the full exchange, including the response body. A compiler
without this protocol, such as the frozen recovery seed or Windows P1 r2, is
probed once per compiler identity and then uses the compatible one-shot commands.

The server rereads dependencies on each check. Parsed modules require the same
canonical path, source bytes and module index. The self-hosted driver retains
the last successful graph and reuses its JSON when the entire graph matches.
After an edit it can reuse checks for unchanged ordinary functions with stable
declarations, positions and built-in type information. It conservatively
rechecks bodies in projects using generic specialization, collections or tasks.
A compiler rebuild changes the executable fingerprint and starts a fresh server.

Optional parameters appear as `value?: T` in signatures. A nullable return type appears as `T | null`. The `if-present` snippet inserts a null guard. The `non-null` snippet inserts a checked postfix assertion, such as `value!`. For a local optional class parameter, `value!.` completes members of the class.

## Arrow functions

The `arrow-callback` snippet inserts a `const callback = () => {}` binding.
An arrow can read or update an outer local and can be returned as a closure.
The grammar highlights `=>` in expressions and callback types. Namespace
completion displays function types in parameter and return positions.

## Async functions

Use the `async-main` snippet to insert an async entry point with an `os` import and
a timer. Use `async-fn` to define a helper with a `Promise<T>` result. Inside an
async function, `const value = await helper(...)` binds the result. Completion
displays `Promise<T>` in async function signatures, including
`sleep(milliseconds: u32): Promise<void>`. Formatting and diagnostics require an
`xtsc` build that accepts `async fn` and `await`. Select that build through `PATH` or
the `staticTs.compilerPath` setting.

Use `async-workers` inside an async function to start a fixed number of workers
with `os.workers`. Completion shows `net.acceptAsync` and both forms of
`net.readAsync`, including the one with a read timeout. Existing `await`
highlighting and formatting also apply inside `while` and `for` bodies.

With the async-connect compiler, use `net-connect-async` after importing
`net`. Completion offers `net.connectAsync(endpoint)` and
`net.connectAsync(endpoint, timeoutMs)` for both IPv4 and IPv6 endpoints.
Bind the awaited `StreamResult`, check `.ok`, and close the stream after use.
The snippet uses a 5,000 ms timeout. Omitting the timeout leaves the deadline
to the operating system.

Use `import-task` to import the task module and type `task.` to see
`spawn(worker, ...args): Task<T>`. The `task-spawn` snippet submits a named
function and awaits the inferred handle. With v80, async workers can take
an open `net.TcpStream` or `fs.FileStream` and await `readAsync`, `writeAsync`
or `os.sleep`. A worker uses a local fixed byte array for each transfer. The
pool can run other work during the wait. Keep the streams open until the
task completes.

With v81, use `fs.open(path, "r")` and check `result.ok` before accessing
`result.file`. Completion follows local aliases and the borrowed `file.stream`
view. File and stream methods share a cursor. Use `await file.read()` for
an owned chunk or `await file.readAll()` for up to 16 MiB by default.
For reusable arrays, `fs-read-stream` inserts a loop with `readInto`.
Only the first `chunk.bytesRead` bytes are valid.

`fs.createReadableStream`, `fs.createWritableStream` and
`fs.createReadWriteStream` return a checked result with an owning `.stream`.
Call `writer.commit()` to publish staged output. Leaving scope automatically
closes the handle and discards uncommitted output. The `rw` mode updates an
existing file in place. Open, commit and close remain synchronous.

## Go to Definition

Use Cmd+click on macOS, Ctrl+click on Windows and Linux, or Go to Definition on a
function name in a call or callback argument. With an `xtsc` that supports
navigation for function values, `createItem` in `http.route(app, "POST",
"/items/:id", createItem)` opens the handler declaration. Navigation uses the
exact overload selected by the compiler. The current editor buffer can be unsaved.
Save edited dependency files to make their current declarations available for
navigation.

## Member completion

Use the `import-http` snippet and type `http.` to complete `createServer`,
`createServerWithBody`, and `fetch`. Type `strings.` after importing `strings`
for both `decodeUtf8` overloads. Completion and Go to Definition use the
standard library modules shipped with the selected `xtsc`.
Use `http-fetch` inside an async function to insert a call to `await http.fetch(...)`.

With v103, type `http-stream` at module scope to insert a body consumer,
an opener and an async `serveUploads` function. Pass an existing TCP listener
to `await serveUploads(listener)`. The snippet sets two workers and a 1 MiB
request limit. Change those arguments to `std.http.serveStream` as needed.
Go to Definition opens the selected stream function in `http.xts`.

The opener receives the request header bytes and parsed head, then returns
a `BodyConsumer` for this request. Each synchronous callback receives a
`BodyEvent` and a read-only `Slice<u8>`. Consume or copy the bytes before
returning. Retaining the borrowed slice across callbacks is invalid.

| `event.kind` | Available fields | Consumer action |
| --- | --- | --- |
| `start` | None beyond the tag | Return `bodyNext()` to begin reading. |
| `data` | `event.offset` | Handle `chunk`, then continue or return `bodyPause(milliseconds)` to delay further reads. |
| `end` | `event.length` | Return `bodyRespond(response)` to finish. |
| `abort` | `event.length`, `event.status` | Clean up. The server ignores the return value. |

Responding early with `bodyRespond` during `start` or `data` triggers
`abort` and closes the connection. Use the `std.http.` prefix for these
actions or import the module as `http`.

With v99, complete `std.http.headerView` or `std.http.queryView` to inspect a
field without making a string. Go to Definition opens the declaration in
`http.xts`.

```ts
fn showSize(value: Slice<u8>): void { std.println(value.length); }

fn inspect(req: std.http.Request<Slice<u8>>): void {
  std.http.headerView(req, "X-Tag", showSize);
  std.http.queryView(req, "q", showSize);
}
```

The synchronous callback borrows a read-only slice for the duration of the
call. A unique empty value calls the visitor with a zero-length slice.
Missing or duplicate fields return `false` without calling it. Header names
ignore ASCII case and the view excludes surrounding spaces and tabs. Query
names are decoded for matching, while values keep their original encoding.
For `?q=a+b%20c`, the view contains seven bytes. Use `std.http.query` for the
decoded text `a b c`.

With v102, use `std.http.paramView(req, showSize)` to borrow the raw bytes
of a matched path parameter. All three view functions accept ordinary
callbacks. When checking a strict call, the compiler must prove the effect
of the actual visitor. An arbitrary function value can still fail this check.

Use `http-query-int` inside a request handler to insert a checked decimal
query lookup. Completion also offers `std.http.headerInt(req, "X-Limit")`
and `std.http.paramInt(req)` for a matched route parameter. Go to Definition
opens each declaration in `http.xts`.

```xts
fn showLimit(req: std.http.Request<i32>): void {
  const limit = std.http.queryInt(req, "limit");
  if (limit.ok) {
    std.println(limit.value);
  } else {
    std.println(limit.error);
  }
}
```

These functions return `Result<i32, u8>`. Error 1 means the value is empty
or contains just a sign, 2 indicates a non-digit, 3 means the value exceeds
the signed 32-bit range and 4 means no unique valid field range was found.
Query values are form-decoded byte by byte. For example, `?limit=%2B42`
decodes to `+42`, while a literal `+` decodes to a space. Path parameters
keep their original bytes, so `%34%32` in a path does not become `42`.

With the current self-hosted compiler, type `std.` without an import to list
functions and child modules. Try `std.json.pa` or use the `import-std-group`
snippet to insert `import { collect, json, res, strings } from "std";` and type
`json.pa`. Both forms navigate to the same function. Type `res.R` for
`Result<T, E>` and `new collect.M` for `Map<K, V>`. Go to Definition opens the
original type or class. If `res` is a local name, use `std.res.Result`.
Accepting a suggestion for a missing module, such as `strings.trim` or
`res.Result`, also adds the import. A simple leading group is extended in place. Explicit namespace
aliases and direct module imports still work. Module names use lowercase,
functions and fields use lower camel case, and types use Pascal case.
For example, `net.ipv6` returns `Ipv6Endpoint`. The Rust bootstrap subset
exposes only `fs`, `os` and `time` as child modules.

Use `import-prof` to import `prof` or `prof-memory` to print the managed heap
usage in bytes. Completing `prof.me` inserts the import when needed. The
`memory()`, `gc()` and `resources()` functions return read-only records.
Run `xtsc run examples/prof.xts --metrics` for a separate JSON report on stderr.

With v83, `xtsc run examples/string-return.xts --release --metrics` demonstrates
caller-owned text storage. The result of `render(i)` is still a `string`.
Go to Definition on that call navigates to the XTS function. The compiler
selects storage during code generation, without new annotations or settings.

With v90, [async-lifetime.xts](../../examples/async-lifetime.xts) shows two
waits on the same task. The handle has type `Task<u8>` and both reads infer
`u8`. Run `xtsc run examples/async-lifetime.xts --release` to see the result
`42`. Independent byte arrays in different phases can share frame storage.
The compiler keeps the original task result available through its last wait.

With v89, [callback-return.xts](../../examples/callback-return.xts) passes a
named function to `invoke` and wraps its result in a different record. Inlay hints
and completion retain the declared `Reply` and `body: string` types. Run
`xtsc run examples/callback-return.xts --release --metrics` to inspect the
500,000 calls. Stored or shared values may require longer-lived storage.

With v88, [borrowed-callback.xts](../../examples/borrowed-callback.xts)
passes a closure through two functions. Go to Definition on `forward` and
`twice` follows both declarations. [last-use.xts](../../examples/last-use.xts)
shows a Buffer alias and the heap counters before and after its final use.
Both examples use ordinary XTS types and require no lifetime annotations.

With v87, [local-closure.xts](../../examples/local-closure.xts) shows the inferred
type `: () => usize` for a local arrow. Storage is chosen by the compiler. Run
`xtsc run examples/local-closure.xts --release --metrics` to see the allocation
counts for 500,000 direct calls. Returning a closure can keep its captures alive.

With v86, [record-return.xts](../../examples/record-return.xts) uses an ordinary
record and a `Result<string, u8>` in the same loop. The compiler keeps these
public types in hints and definitions even when it can use local storage for
the returned fields. No additional annotation or setting is needed.

With v85, [buffer-return.xts](../../examples/buffer-return.xts) passes
`bytes.Buffer` through synchronous functions. Type hints and navigation retain
the original XTS signature. Run `xtsc run examples/buffer-return.xts --release --metrics`
to check the allocation counters for this example.

With v84, open [scoped-collections.xts](../../examples/scoped-collections.xts)
to see the inferred type and method completions for a local Map alias.
[file.xts](../../examples/file.xts) shows a read result passed directly to
`await writer.writeAll(chunk.data)`. Its backing bytes stay live through
the write and are released at the end of each loop iteration.

With a self-hosted compiler that ships `bytes.xts`, use `import-bytes` or
accept a suggestion for `bytes.fr` or a type annotation such as `bytes.Bu`.
The extension adds `bytes` to the import in either case. The `bytes-utf8`
snippet uses `std.bytes` directly.

```ts
import { bytes } from "std";

fn main(): void {
  const encoded = bytes.fromUtf8("配置");
  if (!encoded.ok) { return; }
  const buffer: bytes.Buffer = encoded.value;
  std.println(buffer.length);
  const decoded = bytes.toUtf8(buffer);
  if (decoded.ok) { std.println(decoded.text); }
}
```

Type `bytes.` to complete `from`, `fromUtf8`, `toUtf8`, `at`, `slice` and
`concat`. In a type annotation the choices are `Buffer`, `EncodeResult` and
`DecodeResult`. A buffer's `length` counts bytes. `at` returns `null` outside
the buffer. Go to Definition opens the declaration in `bytes.xts`.

On macOS and Windows, `fs-read-text` and `fs-write-text` insert UTF-8 file operations
with a check of the result's `ok` field. The write operation creates or
overwrites the selected file. Type `fs.readT` to see both `readText(path)`
and `readText(path, maxBytes)`. The default limit is 16 MiB. Go to Definition
opens the overload used at the call site. A successful read exposes `text`
and a successful write exposes `bytesWritten`. On failure inspect `code`,
including 13 for invalid encoding and 14 for exceeding the read limit.

For binary files, `fs-read-bytes` reads a `bytes.Buffer` from `read.data`
after `read.ok` is checked. `fs-write-bytes` writes an existing buffer.
On macOS and Windows, `fs.readBytes` offers the same optional byte limit as `fs.readText`.
Go to Definition selects the matching overload. `fs.writeBytes` replaces
the destination and reports `bytesWritten` on success.

On macOS and Windows, `fs.fileSize`, `makeDirectory`, `removeFile`, `removeDirectory`,
`renamePath` and `listDirectory` accept either string paths or UTF-8 byte
slices. Use the same path type for both arguments of `renamePath`.
With a string path, `fs.listDirectory(path)` returns a `DirectoryResult`.
After checking `listing.ok`, use `listing.names.forEach` or `listing.names.has`.
Pass a second argument to override the 65,536-entry limit. The three-argument
overloads still write to a caller-supplied buffer. Go to Definition follows
the overload chosen for the argument types and count.

The `fs-stat` snippet checks `std.fs.stat(path).ok` before reading file metadata.
The success branch exposes `isFile`, `isDirectory`, `isLink`, `size` in bytes for
regular files, and `modifiedMs` in Unix milliseconds. Go to Definition opens
`stat(path: string): StatResult` in the selected compiler's standard library.

With a self-hosted compiler that ships `path.xts`, use
`import-os-path` for a grouped import, or `import-path` for just `path`.

```ts
import { os, path } from "std";

fn main(): void {
  const file = path.join(os.cwd(), "配置", "app.json");
  std.println(file);
  std.println(os.env("XTS_CONFIG"));
}
```

Type `path.jo` to see the two- and three-argument forms of `join`. Accepting
the suggestion adds `path` to a simple leading `std` import if needed.
Go to Definition opens the selected overload. If a parameter or local
variable is named `path`, use `std.path.join`. The `path-join` and `os-env`
snippets use `std` directly and require no imports.

Type `os.` to see `cwd()`, `platform()`, `argCount()`, `arg(index)` and
`env(name)`. Argument zero is the executable. Missing arguments and unset
environment variables return `null`. Empty strings remain empty.

Inside a class constructor or instance method, type `this.` to complete
fields and methods declared on the enclosing class. A prefix such as `this.va`
filters the list. Completion for arbitrary instance expressions is pending.
Completion uses the current editor buffer, including unsaved changes, and reads
relative imports from disk. It requires an `xtsc` build with `--complete` support.

## Settings

| Setting | Default | Behavior |
| --- | --- | --- |
| `staticTs.compilerPath` | `xtsc` | Path to the compiler. `${workspaceFolder}` is expanded. |
| `staticTs.checkOnSave` | `true` | Run `xtsc --check --json` when an XTS document is saved. |
| `staticTs.lintOnSave` | `true` | Run `xtsc lint --json` when an XTS document is saved. |
| `staticTs.checkServer` | `true` | Reuse `xtsc check-server` for checks and lint. Falls back to one process per request when unsupported. Features and optimization flags are part of the server configuration. Other check arguments use one process per request. |
| `staticTs.inlayHints` | `true` | Show inferred local-variable types from check hints. |
| `staticTs.features` | `[]` | Named build features passed as repeated `--feature NAME` options. Use ASCII identifiers. |
| `staticTs.extraArgs` | `[]` | Extra arguments for checks, builds and runs. Editor queries also receive the selected profile, features and `--std` path. |

The extension contributes itself as the default formatter for the
`static-ts` language, so **Format Document** and **Option+Shift+F** select
the XTS formatter without a separate `editor.defaultFormatter` setting.

The default selects the installed `xtsc` from `PATH`. When it is unavailable,
the extension looks for a workspace build in `target/release` and then
`target/debug`. An explicit `staticTs.compilerPath` takes precedence.
The self-hosted bundle supplies its own standard library and runtime. Checks
run from the workspace folder.

## Commands

- `XTS: Check No GC` runs `xtsc --no-gc --check --json` on the saved executable entry with the configured standard library. Requires v93. The Problems view shows the failing site and links to callers from `main`. Run `XTS: Check Current File` to return to normal diagnostics. Automatic checks keep their default behavior. To enforce the contract when building an executable, pass `--no-gc` to the build or run command.
- `XTS: Check No Alloc` runs `xtsc --no-alloc --check --json` on the saved executable entry with the configured standard library. Requires v94 or newer. The check rejects conditional, dynamic and unknown allocations. Since v95 it can prove that bounded strings and buffers fit inline. The Problems view shows the failing site and links to callers from `main`. Run `XTS: Check Current File` to return to normal diagnostics. Automatic checks keep their default behavior. To enforce the contract when building an executable, pass `--no-alloc` to the build or run command.
- `XTS: Explain Allocations` runs `xtsc --explain-alloc` on the saved file and displays source locations, storage choices and release rules in XTS Output. It uses the configured compiler and `--std` path. It runs only on request and never launches the program. Requires v91 or newer. From v92, `string-borrow -> borrowed` means a checked synchronous parameter only reads the string during the call. This site covers argument passing. Check the producer separately (`string-result` or `string-join`) and run with `--metrics` for actual allocations.

- `XTS: Check Current File` runs an immediate JSON check.
- `XTS: Format Current File` runs VS Code's document formatting through `xtsc fmt --stdin`.
- `XTS: Lint Current File` runs an immediate JSON lint and publishes warnings in the Problems panel.
- `XTS: Build Current File` invokes `xtsc` and writes stdout, stderr, and exit
  information to the `XTS` output channel.
- `XTS: Run Current File` saves the active `.xts` file and starts `xtsc run` in
  the integrated terminal. The play button in the editor title runs the same command.
  The compiler must support `xtsc run`. The working directory is the workspace
  folder, or the user's home directory for a standalone file.

Diagnostics are cleared when a new check starts and when a check succeeds.
Lint warnings use a separate diagnostic collection and are replaced as a unit
when a newer lint finishes. A parse failure is published as an error. Formatting
stdin means the provider formats the current buffer, including unsaved edits. The compiler also normalizes inline punctuation such as `Map<i32, number>`, `value: i32`, and `fn main(): void {}`.
Each check reports its elapsed time, diagnostic count, hint count, selected
compiler source and whether it used the persistent server or a one-shot
process. Parsed check JSON is not copied to the `XTS` output channel, which
avoids appending hundreds of kilobytes for large module graphs. Lint reports
the same timing and transport information. Protocol or JSON failures retain the
complete stdout and stderr for diagnosis.
The Format and Lint commands appear in the editor title bar for `.xts` files.
The default formatter is selected for `static-ts`, so VS Code's standard
`editor.formatOnSave` setting can format without another formatter setting.
In an `.xts` editor on macOS, press **Option+Shift+F** to format the document.
If the window still has an older extension loaded after an update, run
**Developer: Reload Window** once to load the installed formatter.
Inlay hints are shown only when the document version still matches the checked
version. Existing diagnostic and hint paths are canonicalized so symlinked
workspace paths such as `/var/...` match compiler output such as
`/private/var/...`. A check or lint result is discarded when another request
replaces it or the document changes while the compiler is running.

The formatter currently owns brace indentation, line trivia, and inline binary
operator and assignment spacing. It preserves template text and block-comment
lines, keeps generic brackets and unary operators unchanged, and does not
reflow code. Run `xtsc --check --json` for syntax, type and ABI errors.

### Checking bounded text

With v97, save this entry and run `XTS: Check No Alloc`. The compiler can
use fixed local storage for `strings.trim`, `trimStart`, `trimEnd` and
`substring` with input bounded by 64 UTF-16 code units. For `bytes.toUtf8`,
the input limit for this proof is 64 **bytes**. Keep the result local
and immutable, and check `decoded.ok` before accessing its text.

```xts
import * as strings from "strings";
import * as bytes from "bytes";
fn main(): void {
  const trimmed = strings.trim(" XTS ");
  const prefix = strings.substring("上海", 0, 1);
  const data: Array<u8, 3> = [88, 84, 83];
  const buffer = bytes.from(data);
  const decoded = bytes.toUtf8(buffer);
  std.println(trimmed.length);
  std.println(prefix.length);
  if (decoded.ok) { std.println(decoded.text.length); }
}
```

If `strings.trim` receives a parameter with no proven length bound,
the same command reports `no_alloc_violation`. A short argument at one
call site alone does not prove that the parameter always fits. These
limits apply to the strict check. Ordinary builds still accept dynamic
input lengths.

### Checking dynamically sized text

With v98, try the following saved entry with **XTS: Check No GC**.
The compiler can forward the result of `strings.trim`, `trimStart`,
`trimEnd` or `substring` through a named synchronous function to a
local `const` in the caller.

```xts
import * as strings from "strings";
fn clean(input: string): string {
  return strings.trim(input);
}
fn main(): void {
  const text = clean("  abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789abcdef  ");
  std.println(text.length);
}
```

**XTS: Explain Allocations** reports `string-result -> caller` for the
forwarded result and `string-result -> local` for the receiving call.
Long results can allocate storage that the caller releases automatically.
**XTS: Check No Alloc** rejects this example because the parameter has
no proven upper bound. Run **XTS: Check No GC** again to clear that
diagnostic and check the lifetime guarantee.

## Example

`main.xts` can declare a native function and call it from an implementation.
Use `fn` for top-level functions and `declare fn` for native declarations.

```ts
import * as std from "std";

declare fn abs(value: i32): i32;

fn main(): i32 {
  unsafe(() => {
    const total = abs(-42);
    std.println(total);
  });
  return 0;
}
```

## Development

From this directory:

```sh
node --test test/*.test.js
```

No npm dependencies are required. The extension reads compiler results through
the JSON protocol above and is not published to the extension marketplace.
