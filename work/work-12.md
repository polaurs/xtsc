# work-12 字段级 readonly

**状态** 已完成，v9 双链、21 项门禁和独立复核通过 · 2026-11-30

## 目标

为命名记录、判别联合字段、`@value class` 和 interface 增加字段级 `readonly`。只读字段必须在声明时或值类构造器内完成初始化，构造结束后不能通过赋值、自增、自减或直接 `addressOf` 重绑定。该修饰符只限制字段本身，嵌套可变字段仍可修改。

## 语义

- `readonly` 是上下文关键字。`readonly: u32` 是名为 `readonly` 的可写字段，`readonly readonly: u32` 是名为 `readonly` 的只读字段。
- 记录字面量继续省略修饰符并初始化全部字段。构造器可在 `this.field = value` 中初始化本类只读字段。
- 构造完成后，自由函数、普通方法和只读方法写入只读字段均报 `readonly_field_assignment`。
- 只读字段的直接 `++`、`--` 和 `addressOf` 报同一诊断。`unsafe` 指针写入仍属于显式绕过静态检查的边界。
- 接口字段在接口视图上继续整体只读。显式 `readonly` 不改变字段顺序、继承去重、`sizeOf` 或 C ABI 布局。

## 文件范围

- `compiler/parser.xts`：字段 AST、声明解析、AST JSON。
- `compiler/typecheck.xts`：赋值与取址检查、稳定诊断。
- `bootstrap/verify_parser.py`：修饰符、同名歧义和错误语法。
- `bootstrap/verify_interface.py`：记录、联合、值类、接口、跨模块、构造器、嵌套和原生运行。
- `editors/vscode/`：`readonly` 着色、片段和说明。
- `tools/typescript/`：保留并验证 TypeScript `readonly` 字段。
- `docs/spec.md`、`docs/status.md`：只记录本纵切已验收行为。

## 验收

1. 用 `work-3-interface-extends-v4` stage2 构建修改后的编译器。
2. `verify_parser.py --compiler` 通过，并检查 `readonly` AST 标志。
3. `verify_interface.py --compiler` 通过，覆盖正反例、跨模块和原生执行。
4. TypeScript 转换测试确认记录和 interface 的 `readonly` 进入生成的 `.xts`。
5. 新编译器重编自身到 stage2/stage3 的定向 smoke 产物一致；其余受影响门禁通过。

## 记录

- 2026-11-30：认领纵向切片。先完成解析和类型检查，再补编辑器与转换工具。
- 2026-11-30：独立审计发现构造器中的 `this.field++` 和 `this.field--` 复用了直接赋值的构造期例外。`inc_dec` 现关闭该例外，并在接口套件加入两项精确回归；直接赋值、普通可写字段名 `readonly`、跨模块、嵌套和布局用例通过。详细证据见 [readonly-audit](readonly-audit.md)。
- 2026-11-30：修复源码冻结为 v8，正向包和固定 seed 恢复包的 `sourceTreeSha256` 均为 `6557c65248f94b44054cf75cdcdb1478288fec7cc9d8a54e4f9e6b8bb6e5f383`，四份 stage2/stage3 均为 `93f71d50420b5c79cf1740fe05823db45d5d024e2a1cd184d50a5ba2abc4401f`。完整 21 项门禁通过；v7 stage2 接受构造器内 `this.id++`，v8 返回 `readonly_field_assignment`，范围为 `3:40..3:47`。
- 2026-11-30：独立复核又修复了公开 `.d.xts` 丢失字段 `readonly`、判别联合中的 interface 未按 C ABI 拒绝，以及只读联合成员写入返回错误诊断代码。最终 v9 的 `sourceTreeSha256` 为 `38577001229565949bc9617f79d5eda8dab78bf7deef7aafdccaf22bf52a2bfb`，四份 stage2/stage3 为 `bda26161…67e6`。正向与恢复包、两份独立聚合报告均为 21/21；162 项 readonly/接口矩阵在四套编译器上通过。 [最终证据](integration-v9.md)
