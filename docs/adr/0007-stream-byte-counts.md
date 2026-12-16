# ADR 0007 · 文件与流的接口、字节计数与借用范围

2026-12-15 · 部分落地。v81 已实现四个打开入口、文件方法和流方法、独立缓冲区与作用域清理。[当前文件 API](../spec.md#文件流)和[异步 TCP](../spec.md#212-异步-tcp-收发)以规格为准。下文直接返回成功载荷、借用切片、通用管道的示例描述目标接口。

## 文件句柄、流工厂与方法委托

### 决策 · 2026-12-15

文件保留按位置访问、查询元数据、截断和锁等文件系统能力的扩展空间。流只约定顺序传输。公开创建入口收敛为 `fs.open` 和下表三个工厂，`openStream` 保持为标准库私有实现。单一文件需要组合到传输管道时，使用 `file.stream`。后续通过静态的 `Readable`、`Writable` 和组合的 `ReadWritable` 契约支持文件、TCP 和 HTTP 的通用传输，包括 `reader.pipeTo(writer)`。传输完成不代替写入者提交文件。

落地按依赖分步推进。先让编译器清理文件资源，验证流工厂和文件委托，在错误传播机制定案前显式检查打开结果。后续再接入借用切片、完整管道和跨数据源组合。文件随机访问等扩展能力无需在首个版本全部实现。

`fs.open` 打开一次文件，返回持有底层句柄的 `File`。`file.stream` 借用该文件的顺序读写能力。`file.read(...)` 静态委托给 `file.stream.read(...)`，其余传输方法同理。两条路径共享文件位置、在途操作和错误状态。无需重新打开文件、创建第二个游标或引入语言级委托语法。

只需要顺序传输时，可直接用工厂取得拥有句柄的流。工厂与 `open` 共用打开逻辑，直接把唯一的关闭责任交给返回值。推荐拼写 `Writable`，与 `Readable` 配对。

| 文件入口 | 流入口 | 建议的行为 |
| --- | --- | --- |
| `fs.open(path, "r")` | `fs.createReadableStream(path)` | 读取已有文件，从位置 0 开始。 |
| `fs.open(path, "w")` | `fs.createWritableStream(path)` | 从空暂存文件开始写。持有者显式 `commit()` 才原子替换目标。未提交即关闭或离开作用域时放弃暂存。 |
| `fs.open(path, "rw")` | `fs.createReadWriteStream(path)` | 打开已有文件，不创建、不截断，读写共用一个位置。原地写入，已经写入的部分无法靠关闭回滚。 |

编译器沿局部绑定识别工厂和字面量模式，检查文件及流方法。只读文件不能写，只写文件不能读，只有暂存写入的所有者可以提交。借来的 `file.stream` 只负责传输，不能独立关闭或提交。动态模式在打开和操作时校验。

以下示例假设同步打开失败及异步传输失败都能向外传播，展示成功路径。若沿用 `Result`，须先检查打开结果的 `.ok`，再通过 `.value` 调用方法。`await` 只等待读取操作，不会穿透 `Result` 或自动等待异步打开。

```ts
// 假设文件内容是 abcdefgh，两次读取均读满。
const file = fs.open(path, "rw");
const first = await file.read(4);         // abcd
const next = await file.stream.read(4);   // efgh

const chunk = await fs.open(path, "r").read();
const reader = fs.createReadableStream(path);
const data = await reader.readAll();
const writer = fs.createWritableStream(output);
await writer.writeAll(data);
writer.commit();
```

- `await fs.open(path, "rw").read()` 的临时文件保留到传输结束，取得结果或处理失败后只清理一次。返回的独立 `Buffer` 可以继续使用。只读时优先用 `"r"`，无需写权限。
- 工厂可直接返回持有句柄的流。禁止把临时文件的 `.stream` 保存为逃逸借用。需要长期使用时绑定文件或使用工厂。详见[资源释放](0008-resource-lifetime-and-error.md)。
- 建议对 `await fs.createWritableStream(path).writeAll(data)` 这类无法再提交的临时写流给出编译诊断。一次写完整文件可用已有的 `fs.writeBytes`。
- `"rw"` 已采用原地写入。原地写入避免为局部更新复制整个文件，代价是部分失败时文件可能已改变。需要保留上一版的快照场景应使用 `"w"` 加显式提交。[运行库](../../src/runtime/fs_stream.c)分别记录打开权限和本次操作方向。

### v81 实际用法

```ts
const opened = fs.open(path, "r");
if (!opened.ok) { return 1; }
const chunk = await opened.file.read();
if (!chunk.ok) { return 2; }
const size = chunk.data.length;
```

[完整复制示例](../../examples/file.xts)按块读取独立缓冲区并显式提交写入。v81 仍用 `ChunkResult.bytesRead` 表示 `readInto` 的有效前缀。下述借用载荷和失败进度留待后续。

## 流的传输方法

传输方法默认异步，显式同步版本建议使用 `Sync` 后缀。打开、提交和关闭先沿用同步语义。下表只描述成功载荷，错误传播语法另议。

| 调用 | 成功结果 | 数据寿命与进度 |
| --- | --- | --- |
| `await stream.read(maxBytes?)` | `Buffer` | 至多读取一块，短读合法。数据独立于流，下次读取不会改写它。 |
| `await stream.readAll(maxBytes?)` | `Buffer` | 从当前位置读到 EOF，建议沿用 `fs.readBytes` 的 16 MiB 默认上限。超限报错，不把截断内容当作成功结果。 |
| `await stream.readInto(buffer)` | `Slice<u8>` | 借用调用者缓冲区的有效前缀，适合循环复用。 |
| `await stream.write(data)` | 含 `bytesWritten` 的写入结果 | 返回实际写入量。TCP 允许短写。 |
| `await stream.writeAll(data)` | 含 `bytesWritten` 的写入结果 | 写完整段才成功。失败时保留累计进度。暂存文件仍需单独提交。 |

## 读取结果直接给出有效数据

建议把 v80 的 `fs.readAsync(input, buffer)` 迁移为 `await input.readInto(buffer)`。若采用显式结果，读取返回 `Result<Slice<u8>, IoError>`。`IoError` 是暂名。调用方检查 `read.ok` 后取出 `const chunk = read.value`。失败时只有 `read.error`，没有可读数据。

第一版提案沿用 v80 的 `read.bytesRead`，每次读完都由调用者截取有效前缀。改由读取方构造切片后，长度和可访问范围始终一致。读到 3 字节时，切片只允许访问前 3 字节，调用者可以把它直接交给写入方。底层仍需记录传输计数，公开结果无需再存一份相同的值。

## 命名

| 表达式 | 单位 | 含义 |
| --- | --- | --- |
| `buffer.length` | 元素 | 当前数组或切片可访问的元素数。对 `u8` 即字节数。 |
| `chunk.length` | 字节 | 本次读到的有效字节数。这里的 `chunk` 是 `Slice<u8>`。 |
| `written.bytesWritten` | 字节 | 本次写操作实际完成的字节数。 |
| `view.length` | 元素 | 借用范围的元素数，等于 `end - start`。 |

沿用 `usize`。不增加 `len`、`read.length` 等别名。字符串的 `length` 按 UTF-16 码元计数，文件元数据的 `size` 表示文件大小。仅返回计数的底层接口仍可使用 `bytesRead`。写入可能只完成一部分，保留 `bytesWritten` 表示实际进度。

## 把范围交给数据

v80 的 `fs.writeAsync(s, buf, n)` 写前 n 字节，`net.writeAsync(s, buf, n)` 从下标 n 写到末尾。用 8 字节缓冲区读到 `abc` 后，传入 3 会让 TCP 发送剩余的 5 个字节。当前 [HTTP 回显](../../stdlib/http.xts#L853) 需要把有效数据移到数组末端。

写入接口接收有效切片。只有进一步选取子区间时才需要 `view(start, end)`。下例使用显式 `Result`，函数借用调用者持有的两个流。

```ts
let buffer: Array<u8, 65536>;
while (true) {
  const read = await input.readInto(buffer);
  if (!read.ok) { return false; }
  const chunk = read.value;
  if (chunk.length == 0) { return true; }

  const sent = await output.writeAll(chunk);
  if (!sent.ok) { return false; }
}
```

- 范围为左闭右开 `[start, end)`，要求 `start <= end <= buffer.length`。允许空范围。常量越界给编译诊断，动态越界按数组索引规则检查。已有 [bytes.slice](../../stdlib/bytes.xts#L54) 继续返回独立副本并裁剪边界。
- 流式写入的范围由视图决定。整段写入可直接传数组。迁移时删除文件流的长度参数和 TCP 的偏移参数，同步与异步接口一起迁移。带超时的旧调用须保留原截止时间语义。旧位置的整数不得静默改作超时，带超时的单次 TCP 写可改用显式选项记录 `{ timeoutMs: remaining }`。

## 读写结果

- 文件流拒绝 `read(0)` 和空目标缓冲区。正容量单次读取成功返回空数据表示 EOF，短读仍可继续读取。TCP 保留 `kind == "eof"`，成功分支可用相同的借用切片。UDP 空报文仍是有效数据。首轮不改 UDP 和现有整文件读取接口。
- TCP 的 `write` 允许短写，继续写时使用 `chunk.view(offset, chunk.length)`，每次只累加实际的 `bytesWritten`。文件流写入维持成功即写完整段，暂存写仍需提交。
- TCP 的 `writeAll` 由库循环处理短写。成功时 `bytesWritten == data.length`，空视图成功写入 0 字节。非空数据遇到零进度不得空转。失败结果同时包含 `code` 和累计 `bytesWritten`，调用者可据此判断已发送的前缀。若设置超时，所有重试共享一次截止时间。写入完成只表示本地传输层已接收这些字节。

## 编译器前置条件

v80 拒绝将切片放入判别联合，`Result<Slice<u8>, u8>` 实测报 `invalid_union_declaration`。现有[借用规则](../spec.md#23-内存借用和检查)也限制返回切片和跨挂起使用。仅修改标准库的结果类型无法实现本提案。

1. 先让检查器跟踪成功载荷和源数组的关系。读操作期间独占借用目标。成功后仅借用已写入的前缀，失败后释放独占借用。只传递指针和长度，不复制字节。
2. 首版把来源限定为当前协程帧里的具名字节数组。结果、取出的切片及其子视图都受同一借用约束。只要后面仍有读取，就拒绝提前覆写源数组或向同一数组发起下一次读。禁止把这些切片返回给调用方、捕获到闭包或转交其他任务。
3. 允许把有效切片直接交给受支持的异步写入。直到写入结束且所有别名都不再使用，才可复用缓冲区。异常退出时也须先等待底层操作停止访问内存。上例的下一轮循环可以安全地复用同一个数组。

## 验收

1. 8 字节数组预填 `........`，再读入 3 字节 `abc`。TCP 对端只收到 `abc`。覆盖空文件、整块、最后一块短读、非零起点、反向及越界范围。
2. 强制短写后分别验证成功、超时、对端关闭。对照实际接收序列和累计进度，检查无重复发送、无越界读取、无超时重置。
3. 普通 `await` 和单计算线程 `task.spawn` 使用同一套样例。核对两代编译器、分模块构建、HTTP 回显、VS Code 签名与迁移诊断。检查生成代码未为视图分配或复制有效载荷。
4. 先读满 8 字节，再读 3 字节，确认第二次 `buffer.length == 8`、`chunk.length == 3`，对端只收到有效前缀。拒绝先覆写再读取旧切片或其别名，允许消费完后再次读取。
5. 交替调用 `file.read` 和 `file.stream.read`，核对只有一次打开、一个共享位置和一次关闭。在途传输冲突也必须跨入口生效。检查优化后的生成代码，确认转发无需额外堆分配。
6. 覆盖临时文件读取成功、打开失败和挂起后失败。文件释放后仍能访问所读的 `Buffer`。拒绝逃逸的流借用、权限不符的读写和无法提交的临时写入。验证 `readAll` 从当前位置开始、恰好达到上限及超限失败。
7. 使用原地 `"rw"`，读取 `abcdefgh` 的前 4 字节后写入 `XY`，关闭后内容应为 `abcdXYgh`。分别验证文件不存在时不创建、仅打开不截断、暂存写入未提交时旧文件仍完好。
