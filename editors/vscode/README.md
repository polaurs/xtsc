# XTS for VS Code

This extension provides syntax highlighting, namespace member completion,
function definition navigation, snippets, compiler diagnostics, lint warnings,
inferred-type inlay hints, document formatting, and build and run commands for XTS.

XTS uses `.xts` for implementations, native declarations, and generated
interfaces such as `math.d.xts`. The extension registers `.xts` as `XTS` with
the language identifier `static-ts`.

Edit `.ts` files in VS Code's TypeScript language mode, including when you
build them with `ts2xts`. For example, a `.ts` file containing an ordinary
class can be run with `ts2xts run path/to/file.ts`. The converter emits `.xts`
files that you can open in XTS mode. Native reference classes are supported by
the self-hosted compiler. Type `class` and enter a field type such as `string` or a named record such as `Point`. The snippet mirrors the type into the constructor parameter. In v22, completion inside a method follows record fields from `this.`, including nested paths such as `this.pose.position.` and records from named imports.

Import `* as json from "json"` with the v20 self-hosted compiler to complete `json.stringify`, `json.parse`, `json.get`, `json.at`, and `json.keyAt`. The extension also resolves a namespace alias such as `codec.` in an unsaved buffer.

## Syntax support and limitations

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

Use `type-generic` to declare a generic record and `import-result` to import
`Option<T>` and `Result<T, E>`. The grammar highlights declaration parameters.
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

局部变量、具名参数和局部别名的点补全会读取对应类的字段和方法。从 `collect` 导入 `Map` 后，输入 `map` 可选择键和值类型，`map-i32` 可插入整数集合。输入 `scores.` 可查看当前实例的具体签名，例如 `get(key: string): boolean | null`。导入 `Set` 后可用 `set` 片段创建集合，点补全显示 `add`、`has`、`delete` 和 `size`。旧模块名 `collections` 不再解析。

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

The current Rust workspace build supports low-latency checks with this command.

```sh
xtsc check-server
```

The server writes `XTS-CHECK-SERVER 2` and then handles newline-delimited
requests. A request is `<check|lint> <id> <hex-path>`, where `hex-path` is the
UTF-8 filesystem path encoded as hexadecimal. A response is
`<id> <byte-length>`, a newline, exactly that many bytes of the existing check
or lint JSON, and a trailing newline. The client verifies the handshake,
request id, byte length and JSON before applying a result. The protocol is
implemented by the current Rust workspace build. The frozen recovery seed lacks this protocol. A configured
self-hosted `stage2/xtsc` that does not implement it is probed once per compiler
identity and then uses the compatible one-shot commands.

The server keeps parsed modules for the lifetime of the VS Code window. The
AST cache compares the canonical path, exact source text and module index.
Function-body checks are reused only when the module interface summary and the
exact function source are unchanged. Interface changes include imports,
exports, type declarations and layouts, overload signatures, receivers,
native symbols. Source edits, dependency edits and module
graph changes therefore invalidate the affected results. A compiler rebuild
changes the executable fingerprint and starts a fresh server.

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

Use `import-task` to import the task module and type `task.` to see
`spawn(worker, ...args): Task<T>`. The `task-spawn` snippet submits a named
function with scalar arguments and awaits the inferred handle. An async
worker can use scalar locals and `await os.sleep(...)`, which lets the pool
run other work during the wait. The caller can continue before awaiting the handle.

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

In an `.xts` file, type `std.` after `import * as std from "std";` to see
`print` and `println`. The same trigger works with namespace aliases for `std`
and relative modules. Each exported function has one entry with its signatures.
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
| `staticTs.checkServer` | `true` | Reuse `xtsc check-server` for checks and lint. Falls back to one process per request when unsupported. Checks with non-empty `extraArgs` also use one process. |
| `staticTs.inlayHints` | `true` | Show inferred local-variable types from check hints. |
| `staticTs.extraArgs` | `[]` | Extra compiler arguments for checks, builds and runs. Completion also uses the configured `--std` path. |

The extension contributes itself as the default formatter for the
`static-ts` language, so **Format Document** and **Option+Shift+F** select
the XTS formatter without a separate `editor.defaultFormatter` setting.

The default selects the installed `xtsc` from `PATH`. When it is unavailable,
the extension looks for a workspace build in `target/release` and then
`target/debug`. An explicit `staticTs.compilerPath` takes precedence.
The self-hosted bundle supplies its own standard library and runtime. Checks
run from the workspace folder.

## Commands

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
