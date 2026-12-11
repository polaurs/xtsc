# work-system-io 公开系统文件 I/O

**状态** v17 已集成 · 2026-11-30

## 范围与基线

- 首版候选为 `target/self-host/work-6-io-candidate`，恢复包为 `target/self-host/work-6-io-recovery`，源码快照为 `target/self-host/work-6-io-sources`。
- 两包的 `sourceTreeSha256` 均为 `8dc57edbd1b69f6cd6bfb144766fae0db04a2949cef6afe765741e7b8fbc74b6`，`runtimeSha256` 均为 `3d645e469a437d976275a8826a24e6bbe96594593975fe93d590c25a77f4ca61`。
- 四份 stage2/stage3 二进制 SHA-256 均为 `2f8bb5c9cfd60bc8103dd697a01c6bab62b8a3ffbe90c10f615db66ba01f9255`。
- work-6 首版聚合报告 `target/self-host/work-6-io-candidate.json` 为 23/23 通过，SHA-256 为 `16188538d1696eedd19b342ce332e575e93ad1d86195002dfce654b2d3cc970f`；该报告已被下方 v14 工作区集成报告取代。
- 开工时 `stdlib/std.xts` 的 SHA-256 为 `db2519c7606244fb86ff531cac811e764fe7af9ba4b0cb0c296412bbf4925662`。
- 当前 `stdlib/std.xts` 的 SHA-256 为 `4eb1780daa3b2917aceda6f5a48182baadf46ee02b259982ad76eca4938d917b`。
- `stdlib/std.xts` 相对候选包基线只追加了文件 I/O 段，基线内容逐字节保持不变，既有模板占位符未改写。
- `compiler/format.xts` 未修改，SHA-256 仍为 `0268d0cbdff01e3ee85cf2094a3034553f869882f4d22fca04b5fe045c9ebd2e`。
- 未修改共享 Rust 编译器源码。为运行 reference 对照，用当前源码在临时目录构建了 release `xtsc`，未替换仓库内既有构建产物。
- 未初始化 Git，也未提交。

## 涉及文件

- `stdlib/std.xts`：追加公开文件 API、libc 声明、错误映射和资源管理。
- `examples/io.xts`：写入、取大小并校验结果的最小示例。
- `bootstrap/verify_io.py`：stage2/stage3 双阶段及 Rust reference 验收，兼容 XTS 与 Rust 两套 ABI 切片命名。
- `work/system-io.md`：本记录。`work/work-14.md` 未被占用，因此使用独立文件避免和其他纵切冲突。

## API

```ts
readFileInto(path: Slice<u8>, destination: MutSlice<u8>): FileReadResult
writeFile(path: Slice<u8>, data: Slice<u8>): FileWriteResult
fileSize(path: Slice<u8>): FileSizeResult
```

`readFileInto` 只写调用方提供的 `MutSlice<u8>`，最多写入 `destination.length` 字节。成功结果包含 `bytesRead` 和 `truncated`。当目标已填满且文件仍有至少一个字节时，`truncated` 为 `true`。空目标读取非空文件也属于截断。

`writeFile` 成功时返回 `bytesWritten`，其值等于输入数据长度。写入在目标目录内的私有 `.xts-io.XXXXXX` 暂存目录中创建 `publish.XXXXXX` 文件，在完整写入、`fflush`、权限恢复、文件 `fsync` 和 `fclose` 成功后，先用目录描述符固定父目录和暂存目录，再用 `renameat` 原子发布。失败路径保留旧目标，并按下方安全边界尽力清理自有暂存项。

`fileSize` 只接受普通文件，并返回其当前字节数。

`readFileInto` 和 `fileSize` 以 `open(O_NONBLOCK|O_CLOEXEC)` 打开路径一次，再对同一描述符执行 `fstat` 并核对 `S_ISREG`。首版先用 `stat` 验类型再按路径 `fopen`，独立复核用故障注入复现了竞态：`stat` 返回后把目标原子替换为 FIFO，`fopen` 会阻塞超过测试超时。现在描述符要么指向已验证的普通文件，要么在 `fstat` 后立即关闭并返回码 4，不再存在按路径二次解析的窗口。

以上实现没有在 XTS 层读取 `Slice.data`，也没有对切片值调用 `addressOf`。stage2/stage3 已实测支持直接读取 `Slice.length`、`Slice[index]` 和 `MutSlice[index]`，因此首版使用固定栈缓冲区和索引复制，不需要额外 C runtime helper。

## 路径与错误

路径是 UTF-8 字节切片，XTS 层逐字节复制到有 NUL 终止的栈缓冲区，不经过 UTF-16 string 或隐式 C 字符串转换。空路径、嵌入 NUL 和长度大于等于 1024 字节的路径在进入 libc 前被拒绝。

稳定错误码如下。

| 码 | 含义 | 来源 |
|---:|---|---|
| 1 | 无效路径 | 空路径、嵌入 NUL、`ENOTDIR`、`EINVAL` |
| 2 | 文件不存在 | `ENOENT` |
| 3 | 权限不足 | `EPERM`、`EACCES` |
| 4 | 不是普通文件 | 目录等非普通文件 |
| 5 | 路径过长 | XTS 的 1,024 字节拒绝边界（最大可接受 1,023 字节）、`ENAMETOOLONG` |
| 6 | 空间不足 | `ENOSPC`、`EDQUOT` |
| 7 | I/O 失败 | 其他读写、同步或重命名失败 |
| 8 | 关闭失败 | `fclose` 失败 |
| 9 | 已存在 | `EEXIST` |
| 10 | 目录非空 | `ENOTEMPTY` |
| 11 | 跨设备重命名 | `EXDEV` |
| 12 | 发布暂存项变化 | 创建后目录身份变化、`publish.*` 缺失、变为符号链接或不同 inode |

读取中途失败时，目标缓冲区可能包含失败前已复制的字节。内部固定缓冲区位于栈上，不引入隐式持久分配。

## 写入语义

- 新普通文件固定为 `0600`。`mkostempsat_np` 在私有暂存目录内创建新文件，调用方即使设置 `umask=0` 也不会被扩大权限。
- 已存在的普通文件只复制完整权限位，再用于替换文件。
- 权限复制不包含所有者或 group。原子替换后文件 owner 和 group 是调用进程的 effective uid 和 gid，ACL、扩展属性与时间戳也不保留。
- `renameat` 提供并发可见性上的原子发布，读者只能看到旧目标项或完整的新 inode。
- 目标文件已 `fsync`，但父目录未 `fsync`。因此这里不宣称系统崩溃后的持久性。
- 完整目标路径必须小于 1,024 字节，最大接受 1,023 字节。最终组件仍受宿主文件系统的名称长度限制。临时目录和临时文件名位于目标父目录内部，不再占用目标路径的 14 字节后缀预算。
- 发布前比较暂存目录和 `publish.*` 的 `(st_dev, st_ino, 类型)`。暂存文件另保留一个 guard 描述符，避免 `fclose` 后 inode 被释放和复用而误匹配。任何已发生变化的名字返回码 12，不覆盖旧目标。
- 父目录无 group/other 写权限或带 sticky 位时，清理才按名字尝试删除自有暂存项。group/other 可写且无 sticky 位的目录中，成功发布也可能留下空的 `.xts-io.*` 目录。清理属于 best-effort，`renameat` 已成功时不会因为后续清理失败而把发布报告为失败。
- 路径是指向普通文件的符号链接，或是悬空链接时，`writeFile` 替换链接本身为新普通文件，链接目标保持原内容。指向目录等非普通目标的链接返回码 4，链接和其目标都不被修改。
- 读取和取大小跟随符号链接，并要求最终目标是普通文件。

跨 UID 隔离的边界如下。新建的暂存目录以 `0700` 打开，另一个 UID 在目录打开后不能进入或替换其中的 `publish.*`。如果攻击者在创建到打开之间已经持有替代目录的描述符，当前创建后才取得路径的限制无法完全排除该替换，因此组/其他用户可写且无 sticky 位的父目录不提供无条件的跨 UID 隔离。同 euid 进程、root、可获得暂存目录 ACL 权限的主体可以在最终身份检查后替换源项，也可以竞争最终目标名。Darwin 没有 rename-from-fd，当前检查到 `renameat` 的窗口不能消除。`writeFile` 不提供最终名字的独占所有权、writer 串行化或发布后回滚。

## 验收

实际运行命令如下。

```sh
env PATH=/opt/homebrew/opt/llvm/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin \
python3 -B bootstrap/verify_io.py \
  --bundle target/self-host/work-14-fs-candidate \
  --reference target/release/xtsc
```

结果为候选包 stage2、stage3 和 Rust reference 均通过，最终输出 `Verified system file I/O for stage2, stage3, reference`。reference 是仓库内 `target/release/xtsc`，已用当前内嵌 std 重建；脚本现在要求显式给出的 reference 必须存在且支持该 API，否则返回非零，`--allow-unsupported-reference` 才会降级为跳过。

每个 stage 覆盖了以下行为。

- 示例成功写出 6 字节二进制数据并读出大小 6。
- 空文件、精确容量、目标大于文件、短目标截断和零长度目标。
- 写入后读取往返、9,001 字节跨多个固定缓冲区块读取。
- 缺文件、目录、权限不足、空路径、嵌入 NUL、1,024 字节拒绝边界（最大可接受 1,023 字节）和 libc 长路径错误。
- 含空格路径和含非 ASCII UTF-8 字节的路径。
- 相对子目录、隐藏文件和重复斜杠路径均写入原始完整 basename。
- 只读 `Slice` 的写入由类型检查以 `invalid_assignment` 拒绝。
- 静态 FIFO 路径的 size 和 read 都在 15 秒内返回码 4，不再阻塞；同 FD 的 `fstat` 校验同时消除了 `stat` 后替换为 FIFO 的竞态窗口。
- 1,023 字节完整路径可成功原子写入，1,024 字节路径返回码 5，单独组件 256 字节返回码 5。
- 新文件在 `umask=0` 下仍为 `0600`，既有文件权限位保留。
- 有效符号链接和悬空符号链接均被替换为新普通文件，原链接目标不变。
- 文件大小受限触发写入失败后，旧内容和权限保持不变，自有临时文件和暂存目录被清理。
- `RLIMIT_NOFILE` 分别制造暂存目录打开和临时文件创建失败，均返回码 7，且不留自有暂存项。
- 300 次连续 size/read/write 调用后仍能成功，覆盖关闭和重开资源路径。
- 1 ms 周期信号注入下完成 8,000,000 字节写入和读取，信号计数大于零且内容哈希一致。
- 两个并发 writer 写入 2,000,000 字节时，采样只观察到原内容或任一完整新内容。
- 在 `publish.*` 出现后暂停 writer，分别替换为普通文件、符号链接或删除临时文件，均返回码 12，旧目标不变，替身内容不被删除。
- 暂存目录改名后分别放置空目录和符号链接诱饵，发布仍成功，诱饵不被误删。
- writer 暂停期间把目标替换为符号链接或以目录出现，分别完成普通文件发布或返回码 4，链接目标不变，暂存项被清理。
- writer 暂停期间重命名目标父目录并建立同名新目录，发布仍写入已固定的原父目录，新目录内容不变。
- group/other 可写且无 sticky 位父目录中的暂存目录改名后，不按名字删除诱饵，两个空目录由测试显式清理。
- 使用当前 workspace std 与候选包基线的 std 编译未引用文件 API 的 `examples/main.xts`，stage2/stage3 二进制均逐字节相同，未使用文件 API 的程序没有增加运行时体积。
- `examples/io.xts` 在 stage2/stage3 的 `fmt --check` 均通过。候选包原始 `stdlib/std.xts` 本身会触发 formatter，本次保持基线前缀不变并只追加，没有对共享 std 做全文件格式化。

额外运行了 `bootstrap/verify_std.py --compiler <stage2|stage3>`，两阶段原有 math/API 回归均通过。

旧 Rust reference `target/release/xtsc` 的 `--check --json` 报告 `std` 未导出 `FileReadResult`、`FileSizeResult` 和 `FileWriteResult`，因此不能作为 I/O 对照。本次用 `/private/tmp/xts-rust-io-target` 新建的 release 构建完成 reference 验收，三类诊断、写读往返、权限、符号链接、失败回滚和并发原子可见性均与两代自举编译器一致。

### v14 工作区集成

work-3 随后以同一源码树冻结 `work-3-v14-candidate` 和 `work-3-v14-recovery`，两包的 42 文件源码、`runtimeSha256` 与四份 stage2/stage3 均与上述 I/O 候选一致。工作区聚合报告 [`work-3-v14-final.json`](../target/self-host/work-3-v14-final.json) 为 23/23，报告 SHA-256 为 `d6c5fc0c2e6d4d0f206efc28f821267e46b9d905d2e6e8efa4fbbc0d0ff0e0b3`。仓库内 `target/debug/xtsc` 和 `target/release/xtsc` 已用当前内嵌 std 重建，`examples/io.xts --check` 与三编译器 I/O 对照均通过。

### v17 工作区集成

私有 `.xts-io.*` 暂存目录、完整权限位保留、原子发布身份检查和进程 API 已进入 v17。候选包为 [`work-3-v17-candidate`](../target/self-host/work-3-v17-candidate/report.json)，固定 `seed-v3-switch` 恢复包为 [`work-3-v17-recovery`](../target/self-host/work-3-v17-recovery/report.json)，两包各有 45 个相同源码文件。最终门禁 [`work-3-v17-final-v3.json`](../target/self-host/work-3-v17-final-v3.json) 为 25/25，报告 SHA-256 为 `718fc63d00b0e3d6dfb7518bec409c755f02cf63bcf3c50d4be76d00595ae27b`。`io` 和 `process` 都在 stage2、stage3 与 Rust reference 上通过；非沙箱独立复核另外确认 `4755`、`2755` 和跨组 owner/group/mode 保留。

## 平台与剩余限制

- 只在 `Darwin 27.2.0 arm64` 和 `macOS 27.2.1` 上验收。POSIX 只定义 API 模型，当前 `stat` 元数据布局是 macOS 专用实现，不宣称 Linux、其他 POSIX 系统或 Windows 可用。
- 路径长度必须小于 1,024 字节，最大可接受 1,023 字节；路径模型使用 `/`。不提供 Windows 路径、驱动器或宽字符支持。
- 目录枚举、建单层目录、删文件、删空目录和同盘重命名由 [work-14](work-14.md) 的独立 API 切片提供。仍不提供追加、流式、偏移读写、递归删除或文件元数据 API。
- 没有父目录同步，因此 `writeFile` 的成功只表示当前可见状态已原子发布并完成文件同步，不表示崩溃恢复后一定保留新名称。
- 原子覆盖会改变 inode。其他硬链接继续指向旧内容，原文件的 owner、group、ACL、扩展属性和时间戳不会保留；发布后的 owner 和 group 是调用进程的 effective uid 和 gid。
- group/other 可写且无 sticky 位的父目录不提供无条件跨 UID 隔离。同 euid、root 或可获得暂存目录 ACL 权限的主体不在身份检查的安全边界内。
- 仓库内 `target/release/xtsc` 已在 v14 集成时重建并含文件 API；发布时仍需把重建后的二进制、工具链身份和 I/O 门禁一起归档。

## 2026-11-30 独立复核更正

首版实现的常规 I/O、截断、EINTR、部分读写、原子发布和句柄清理通过 52 项边界测试与 26 项故障注入，但“保留既有权限位”的承诺不成立。首版在完整写入前调用 `fchmod`，Darwin 随后写入会清除 setuid/setgid，实测 `4755` 和 `2755` 都发布为 `0755`。当前源码已把 `ioFchmod` 移到 `fflush` 成功之后、最终 `fsync` 之前，并用 4755/2755 条件回归覆盖；沙箱会剥离特殊位时脚本明确打印 skipped，非沙箱验收完成前仍属待验收。

首版的 `verify_io.py` 也没有 fsync、fclose、rename 或 ftello 故障注入，不能仅凭 23 项聚合门禁证明这些路径。首版的 `stat` 后 `fopen` 普通文件检查存在 FIFO 替换竞态，当前文件系统切片已改为 `open` 后对 descriptor 执行 `fstat`。
