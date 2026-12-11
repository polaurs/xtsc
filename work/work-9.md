# work-9 标准库根识别与遮蔽收口

**状态** 已完成 · 2026-11-30

**目标** 关闭 `work-1-diagnostics-integration` 之后的标准库内容识别缺口：普通项目不在依赖加载前读取标准库，根模块是标准库副本时仍在全图加载后识别，并保留本地名称遮蔽类型的调用诊断。

## 涉及文件

| 文件 | 改动 |
| --- | --- |
| [`compiler/loader.xts`](../compiler/loader.xts) | 路径快速判定移到依赖加载前，内容兜底移到依赖加载后；只在没有实际导入 `std` 且文件大小匹配时读取并比较标准库副本。 |
| [`compiler/platform.xts`](../compiler/platform.xts) | 增加 `fseeko`、`ftello`，供文件大小预筛选使用。 |
| [`compiler/binder.xts`](../compiler/binder.xts) | 已存在的本地遮蔽修复纳入同一候选，避免类型符号遮蔽局部值。 |
| `bootstrap/verify_*.py` | 使用现有标准库副本、类型不可调用和 loader 用例验收，不放宽断言。 |

## 验收

1. 从 `/Users/bytedance/code/static_ts` 用 `target/release/xtsc` 构建并运行 loader、binder、typecheck 专项。
2. 标准库副本自检仍成功，且根路径直接指向标准库时仍走路径快速判定。
3. 普通项目不导入 `std` 时，内容兜底位于依赖图完成后；文件大小不匹配的标准库不读取正文。
4. 用上一版 stage2 和固定 seed 分别建立新候选与恢复包，四代编译器产物一致。
5. 运行受影响的包资源、驱动、ABI、格式、标准库、时间和编辑器协议回归；新候选完整门禁通过后再更新状态页。

## 结果

- 正向候选 [`work-9-candidate`](../target/self-host/work-9-candidate/report.json) 和固定 seed 恢复包 [`work-9-candidate-recovery`](../target/self-host/work-9-candidate-recovery/report.json) 的 sourceTree、runtime、stage2/stage3 摘要一致。
- `sourceTreeSha256` 为 `4aa2b7094ccec52e77f7843a55e05f45d57ad1411e43b78648a27357f0faa858`，stage2/stage3 均为 `a98e43ff29443e8b63f6374aa34f9f8b524d9132a3dc83a75fb84f51f39d8219`。
- 正式候选门禁 [`work-9-candidate-report.json`](../target/self-host/work-9-candidate-report.json) 为 21/21 通过，包含资源、ABI、确定性、驱动、格式、接口、标准库、时间、两代六个编译器专项和 19 项无跳过编辑器协议。
- `verify_loader.py` 新增不可读标准库副本探针。普通单文件项目在标准库正文不可读时仍成功，证明大小预筛选命中后不会读取正文。stage2、stage3 和 Rust 参考均通过 20/20 loader 用例，自举图为 6 modules、13 edges。

## 记录

- 2026-11-30：已把 loader 的内容兜底移出依赖加载前的路径，并加入标准库大小预筛选；平台层增加 POSIX `fseeko`/`ftello` 声明。定向 loader 和 Rust loader 单测已通过。
- 2026-11-30：双链候选、恢复包和 21 项候选门禁通过；补入不可读标准库正文的负向探针，Rust、stage2、stage3 三实现均通过。

## 已知限制

- 当前门禁范围为 macOS arm64，工具链为 Homebrew Clang 22.1.6 与 SDK 26B118。
- 普通项目仍会打开标准库以查询文件大小，但不会读取正文；根副本兜底仅在大小相同时读取并逐字节比较。
- 本记录不含并发工作区中的运算符空格格式器或 `interface extends` 实验，也未把那些未冻结切片带入 `work-9`。
