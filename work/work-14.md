# work-14 目录与文件系统变更 API

**状态** 已随 v17 集成 · 2026-11-30

## 结论

目录枚举、建单层目录、删文件、删空目录和同盘重命名已进入 `std`，最初随 v15 冻结，并继续进入当前 v17 集成包。v17 完整本机门禁为 25/25，其中 `fs` 是该切片新增的门禁项。

## API

```ts
listDirectory(path: Slice<u8>, destination: Ptr<u8>, capacity: usize): DirEntryListResult
makeDirectory(path: Slice<u8>): FsResult
removeFile(path: Slice<u8>): FsResult
removeDirectory(path: Slice<u8>): FsResult
renamePath(source: Slice<u8>, destination: Slice<u8>): FsResult
```

- `listDirectory` 用单个 `0x00` 分隔条目名，跳过 `.` 和 `..`，顺序为宿主目录顺序。POSIX 文件名不能包含 NUL，因此含换行或其他非 NUL 字节的名称都能无歧义恢复。条目要么完整写入，要么不写；`truncated` 表示至少还有一个条目放不下。
- `destination` 使用指针加容量。当前方言不能从固定数组安全构造 `MutSlice<T>`，因此这里把可写存储的生存期责任显式放在调用方的 `unsafe` 块中。
- 错误码在 1–8 基础上新增 9 已存在、10 目录非空、11 跨设备重命名。
- `removeFile` 接受普通文件和任意目标的符号链接，目录返回 4；`removeDirectory` 只删除空目录；`renamePath` 在同一文件系统内原子替换目标。

## 平台事实

Darwin arm64 的 `struct dirent` 布局用本机 C 探针确认：`d_namlen` 位于偏移 18（小端 `u16`），`d_name` 位于偏移 21，`sizeof` 为 1048。当前方言没有 `u16`，实现按两个 `u8` 组合读取名称长度。Linux 的 `dirent` 布局不同，未在本次范围。

## 本轮顺带修复

- **同 FD 类型校验**：`readFileInto` 和 `fileSize` 改为 `open(O_NONBLOCK|O_CLOEXEC)` 后对同一 descriptor 执行 `fstat`。原先 `stat` 后按路径 `fopen` 的窗口可被替换成 FIFO 并无限阻塞，独立复核已复现；新实现返回码 4。`verify_io.py` 增加静态 FIFO 用例。
- **临时名路径预算**：`writeFile` 的暂存名追加到目标目录前缀，目录前缀加 14 字节后缀超过 1,023 字节时在文件系统查询前返回码 5，并在验收中覆盖 1,009 字节目录前缀成功、1,010 字节失败的边界。
- **验收可靠性**：`verify_io.py`、`verify_fs.py` 和 `verify_candidate.py` 在 `__debug__ == False` 时直接失败，避免 `python -O` 跳过断言；显式给出的 reference 缺失或不支持 I/O 时返回非零，需 `--allow-unsupported-reference` 才降级。
- **跨切片符号冲突**：工作区后续 I/O 加固把 std 的 `openat` 声明改为 4 参数，与 `compiler/driver_cache.xts` 的 3 参数声明映射到同一 C 符号，导致自举生成的 C 冲突。`driver_cache.xts` 已统一为 4 参数并传模式 0（未设置 `O_CREAT`，语义不变）。该项晚于 v15，属于下一候选的前置修复。

## 验收

v15 冻结包：

- 源码树 `3bfb49eecc304ed49bc6335f309eb8b3c6dd184bf5a687bba83b38160a029556`，运行库 `ca1ba4d43efa5f99531aec3b04ffa1cb4f89957ae82d750809c62ebf4a42cf5c`。
- 四份 stage2/stage3 均为 `c0f4bbdcb44804605efbfaa6ebf799e8337883d5ecbb38439a52bf03ec2dfe57`。
- [`work-3-v15-final.json`](../target/self-host/work-3-v15-final.json) 为 24/24，包含 `fs`、`io`、`driver`、`interface`、两代编译器套件和编辑器协议。

`verify_fs.py` 在 stage2、stage3 和 Rust reference 上覆盖：空目录、多条目、中文名、截断与零容量、`.`/`..` 跳过、非目录、缺目录、权限拒绝、重复建目录、删非空目录、删文件、删符号链接、重命名覆盖、自身重命名、255 字节名称边界、空路径与超长路径，以及 300 次建删循环。`examples/fs.xts` 在三个工具上输出 `fs-ok`。

## 后续

- 基于 `openat`/`mkdtemp` 的暂存目录加固、完整权限位恢复、身份检查和发布信号事务已进入 v17，并在 `io` 与 `driver` 门禁中覆盖临时项替换、描述符限制、信号发布和清理路径。
- 递归删除、文件元数据（所有者、时间戳、ACL）、符号链接创建、目录遍历迭代器和父目录同步未实现。
- 目录 API 只在 macOS arm64 验收，不宣称 Linux 或 Windows 可用。
