# work-16：精确数值转换

**状态** 已完成 · 2026-11-30

## 目标

明确 `as` 的数值转换矩阵，并让 Rust 参考编译器与 XTS 自举编译器保持一致。核心约束是：

1. 所有允许的转换都必须能给出确定、可检查的结果。
2. 不能因 binary64 精度静默丢失高位的整数。
3. 不引入隐式数值扩宽，避免改变重载选择和局部推导规则。
4. 生成代码必须符合项目的 C11 `-pedantic-errors` 门禁。

## 转换矩阵

| 源类型 | 目标 | 规则 |
| --- | --- | --- |
| `u8`、`u32`、`i32` | `number` | 无损，binary64 精确表示完整源范围 |
| `usize` | `number` | 仅接受 `<= 2^53`，否则 trap；所有允许值精确 |
| 任意整数 | 任意整数 | 目标为有符号时检查 `i32` 范围；目标无符号时拒绝负数并检查目标上限 |
| `number` | 整数 | 必须有限、整数且位于目标范围 |
| `number` | `number` | 恒等转换 |
| 布尔、字符串 | 数值 | 拒绝 |
| 数值 | 原始指针 | 拒绝；指针之间仍要求显式 `unsafe` |

数值字面量继续使用已有上下文确定固定宽度。除此之外不增加隐式整数到 `number` 或 `number` 到整数转换。

## 实现

- [Rust 类型检查](../src/typecheck.rs)：`as` 接受任意数值到整数或 `number`，其他组合保持拒绝。
- [Rust C 生成](../src/codegen.rs)：统一调用 `xts_usize_to_number`、`xts_float_cast`、`xts_unsigned_cast` 和 `xts_signed_cast`，避免 GNU statement expression。
- [XTS 类型检查](../compiler/typecheck.xts)：同步允许目标 `number`，并更新错误文案。
- [XTS C 生成](../compiler/codegen.xts)：`usize` 到 `number` 改用运行库辅助函数。
- [标量运行库](../compiler/c_scalar.xts)：新增 `xts_usize_to_number`，以 `SIZE_MAX` 预处理器条件避免 32 位平台的无效比较。
- [回归](../tests/records.rs)：覆盖 `i32` 最小值、`u8/u32` 最大值、`usize` 的 `2^53` 边界、`usize` 的 `2^53 + 1` trap，以及 `number` 到各整数类型的边界成功和失败。

运行时错误统一为 `numeric conversion out of range`。

## 验收记录

- `cargo test --test records casts_integers_to_exact_numbers`：通过。
- `verify_typecheck.py --bootstrap /private/tmp/xtsc-cast-stage1 --reference target/debug/xtsc`：119 项检查器用例、19 个编译器源码模块通过。
- `verify_codegen.py --compiler /private/tmp/xtsc-cast-stage1 --reference target/debug/xtsc`：87 项通过，包含 `integer-to-number` 和 `usize-number-precision`。
- 同一脚本加 `--self-host`：stage2/stage3 C 发射一致，C 源 `1,694,101` 字节，两代二进制各 `396,712` 字节，87 项语料全部通过。
- 首次全量 C 语料暴露了新转换使用 GNU statement expression 的问题；改为运行库辅助函数后通过，生成的 C 可在 `-std=c11 -pedantic-errors` 下编译。
- `cargo test`：39 项单元、1 项常驻检查、68 项 CLI、16 项 records、6 项 unsafe，共 130 项通过。
- `cargo build --release` 通过。数值相关的 `cargo clippy --lib -D warnings` 和 `cargo clippy --test records -D warnings` 通过；`rustfmt --check src/codegen.rs tests/records.rs` 通过。

## 并发边界

本轮只修改数值转换相关的 Rust/XTS 后端、测试和文档。首次执行 `cargo test` 时，工作区正由 work-15 修改 `src/typecheck.rs`、`src/driver.rs` 和常驻检查协议，出现 `check_incremental` 暂时缺失及 `self.diagnostics` move 错误；共享源码稳定后全量 130 项通过。

work-15 当前在 `src/main.rs` 和 `tests/check_server.rs` 留有 3 个 Clippy warning，因此全仓 `cargo clippy --all-targets -- -D warnings` 尚未通过；这些文件不属于本轮改动范围，未做修改。
