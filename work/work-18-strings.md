# work-18-strings：strings 文本模块首版

**状态** 实现完成，验收通过 · 2026-12-10

## 范围

- 新增 `strings` 内置模块，只交付不依赖可增长数组的文本接口。
- 模块识别、加载、类型签名、C 生成、运行库、补全、缓存身份和文档同步。
- 不修改 `src/runtime/objects.c`、`strings.c`、`async_loop.*`，不修改语言核心。

## 改动文件

- `stdlib/strings.xts`：导出函数和 `ParseIntResult` 类型，原生声明通过 `unsafe` 包装。
- `src/runtime/text.c`：UTF-16 文本查找、切片、空白裁剪和严格整数解析。
- `compiler/loader.xts`：`strings` 包识别、`resolveStringsModule`、依赖加载和内部库判定。
- `compiler/codegen.xts`：加载模块时启用入口字符串分配区，按需包含 `runtime/text.c`；分模块构建把唯一定义放在第一个单元。
- `compiler/driver_cache.xts`：缓存身份加入 `stringsModule`。
- `docs/spec.md`：新增 2.15 strings 标准模块。
- `examples/strings.xts`、`bootstrap/verify_strings.py`：示例与验收。

## 接口签名

```ts
indexOf(text: string, part: string): i32
startsWith(text: string, part: string): boolean
endsWith(text: string, part: string): boolean
includes(text: string, part: string): boolean
substring(text: string, start: i32, end: i32): string
trim(text: string): string
trimStart(text: string): string
trimEnd(text: string): string
parseInt(text: string): ParseIntResult
```

`ParseIntResult` 为 `{ ok: true; value: i32 } | { ok: false; code: u8 }`。错误码 1 表示没有数字，2 表示非法字符，3 表示超出 `i32` 范围。

## 语义

- 位置和长度按 UTF-16 码元计数。
- `indexOf` 找不到返回 `-1`，空 `part` 返回 `0`。
- `substring` 钳制边界，负值按 0，起始大于结束时间交换。
- `trim` 系列删除 ECMAScript 空白。
- `parseInt` 严格消费全部输入，不跳过空白，不接受前缀或尾随字符。

## 验收命令

```sh
./target/release/xtsc compiler/driver.xts --release --no-cache -o /private/tmp/xts-strings-3
python3 -B bootstrap/verify_strings.py --compiler /private/tmp/xts-strings-3
python3 -B bootstrap/verify_std.py --compiler /private/tmp/xts-strings-3
python3 -B bootstrap/verify_typecheck.py --compiler /private/tmp/xts-strings-3
python3 -B bootstrap/verify_codegen.py --compiler /private/tmp/xts-strings-3
```

参考编译器基线 SHA-256：`8567be951789be98d73f38a6d7886f753015a836bf92bfaf48b34b6a252b78b1`。

## 结果

使用 `/private/tmp/xts-strings-3`（由参考编译器从当前 `compiler/driver.xts` 构建，SHA-256 `1897fc05b336cbfb0497c4c09fd975265ae302fe4db600e7c37c8270ef117985`）。

- `verify_strings.py --compiler /private/tmp/xts-strings-3`：通过。覆盖 26 行输出、补全签名、整程序与 `--incremental` 构建、生成 C 只包含一次 `runtime/text.c`，以及未导入 `strings` 的程序不包含文本运行库。
- `verify_std.py --compiler /private/tmp/xts-strings-3`：通过，数学 API 与可空 `println` 的整程序和分模块构建一致。
- `verify_typecheck.py --compiler /private/tmp/xts-strings-3`：通过 120 例，对照参考编译器 `8567be95…`。
- `verify_codegen.py --compiler /private/tmp/xts-strings-3`：通过 74 例 C 生成对照。
- `verify_time.py --compiler /private/tmp/xts-strings-3`：失败于 `nm -gU` 导出符号从 6 个变成 7 个，新增符号为 GC 的 `_xts_gc`。与 strings 改动无关，已通知主线程处理。
- `target/release/xtsc` 验收前后 SHA-256 均为 `8567be951789be98d73f38a6d7886f753015a836bf92bfaf48b34b6a252b78b1`，mtime 均为 `1796887611`。

验收期间主线程并行修改了 `src/runtime/strings.c`、`objects.c` 并新增 `gc.c`。最终结果基于这些改动完成后的仓库状态。

## 已知限制

- 不提供 `split`，它依赖可增长数组。
- 不提供大小写转换、替换、正则、填充、编码解码和区域设置相关接口。
- `parseInt` 只支持十进制和 `i32`，不支持 `u32`、`usize`、`number` 或十六进制。
- 文本按 UTF-16 码元处理，不做 Unicode 归一化，也不把代理对视为单个字符。
