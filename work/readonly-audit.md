# 字段级 readonly 独立审计

**状态** 已完成，v9 双链和完整门禁通过 · 2026-11-30

## 结论

字段级 `readonly` 的解析、布局、跨模块字段解析和常规写入检查已覆盖。独立复查发现并修复一个构造器写入例外泄漏：

```ts
@value class Box {
  readonly id: u32;
  constructor(id: u32) { this.id = id; this.id++; }
}
```

修复前，`this.id++` 和 `this.id--` 在构造器内被接受。原因是 `compiler/typecheck.xts` 的 `inc_dec` 分支向 `writable()` 传入了 `allowConstructorWrite=true`，把只应适用于直接赋值的构造期例外也开放给自增和自减。

修复只改变该调用的最后一个参数：

```diff
-      const target = writable(context, syntax.target, 0, true, true);
+      const target = writable(context, syntax.target, 0, true, false);
```

直接 `this.field = value` 仍由构造器路径放行。`bootstrap/verify_interface.py` 新增 `constructor-increment.xts` 和 `constructor-decrement.xts`，两者都要求只产生一条 `readonly_field_assignment`。正例同时验证 `readonly: u32` 仍可作为普通可写字段名，`readonly readonly: u32` 为只读字段名。

## 修复前后证据

同一组临时输入分别交给修复前冻结的 `work-4-final-v7-candidate/stage2/xtsc` 和本次修复后构建的 stage1/stage2：

| 输入 | 修复前 v7 stage2 | 修复后 stage1/stage2 |
| --- | --- | --- |
| 构造器内 `this.id++` | 退出 0，无诊断 | 退出 1，`readonly_field_assignment`，`3:40..3:47` |
| 构造器内 `this.id--` | 退出 0，无诊断 | 退出 1，`readonly_field_assignment`，`3:40..3:47` |
| 构造器内直接 `this.id = id` | 退出 0 | 退出 0 |

## 验收结果

| 入口 | 结果 |
| --- | --- |
| `verify_parser.py --compiler <new stage1>` | 87 项通过，覆盖 19 个 compiler 模块。 |
| `verify_typecheck.py --bootstrap <new stage2> --reference target/release/xtsc` | 119 项与 Rust reference 一致，`compilerSources=19`。 |
| `verify_codegen.py --compiler <new stage2> --reference target/release/xtsc` | 85 项 C emitter 用例和迁移路径 C 输出一致。 |
| `verify_interface.py --compiler <new stage1>` | `Verified readonly fields`、`Verified structural interfaces with compiler`。 |
| `verify_interface.py --compiler <new stage2>` | 同上，第二代编译器通过。 |
| 自编译 | 修复后 stage1 生成 stage2，stage2 再生成 stage3；stage2/stage3 完全相同。 |
| VS Code 协议 | 绑定 v7 bundle 时 22/22 通过，无跳过；新增 readonly 语法与 snippet 断言。 |
| TypeScript 定向 | `read-only records, tagged unions, interface fields...` 1/1 通过，底层使用已包含当前 `readonly` 语法的 v7 stage2。 |
| VSIX | `static-ts-vscode-0.1.10.vsix` 的 zip 完整性、manifest 版本和 `.xts` 注册通过；在独立扩展目录安装后列表显示 `static-ts.static-ts-vscode@0.1.10`。VS Code CLI 仍为应用日志目录打印一条 EPERM，不影响安装。 |

编译器二进制：

```text
stage1  b86fbfced89fccfb2a2a6ae7f44a90635b83016ea013c07b85f37ce95a17d5e0
stage2  93f71d50420b5c79cf1740fe05823db45d5d024e2a1cd184d50a5ba2abc4401f
stage3  93f71d50420b5c79cf1740fe05823db45d5d024e2a1cd184d50a5ba2abc4401f
```

当前源码快照：

```text
sourceFiles                       40
sourceTreeSha256                  6557c65248f94b44054cf75cdcdb1478288fec7cc9d8a54e4f9e6b8bb6e5f383
runtimeSha256                     34cb3f658eae136720dab8c701c7b6ebf924716643d5d74bcf4725c4eb1cf4c8
compiler/typecheck.xts            0bc16e3af0feaa5149a0297f4ea0c1700f496ce3b18a527316b3c847d5767c60
compiler/parser.xts               895ca6aeec181b4b77a8f3fff815bc8f3c4df08be6464092bb49016573a6c089
bootstrap/verify_interface.py     18b5963c07a55a76131e4c1ea10872dcb9445adb1332c4e956ef2f4c31553ed8
```

这套 stage1/stage2/stage3 只用于验证修复，不是自举报告，也不提升为项目基线。

## 编辑器与文档

- `README.md` 删除了字段级 `readonly` 仍不受支持的旧表述，并说明记录字面量与值类构造器初始化、构造后写入拒绝和布局不变。
- `docs/status.md` 同步当前能力。
- VS Code grammar 使用上下文规则高亮 `readonly name: T`，不会把名为 `readonly` 的字段误当作修饰符；snippet 和协议测试已覆盖。
- VSIX 为 [`static-ts-vscode-0.1.10.vsix`](../dist/static-ts-vscode-0.1.10.vsix)，SHA-256 为 `7b9568da92e31e9d0dd91b25361c50df0c72a53af038e8b92af2a17da118e2b5`。未发布 Marketplace，未运行真实 Extension Development Host。

## 新源码与 v7 的关系

`work-4-final-v7-candidate` 在 11:57 冻结，不包含本次 `inc_dec` 修复，因此该包不能作为修复后源码的最终候选。当前 `compiler/typecheck.xts` 相对 v7 快照除本修复外，还包含另一处并行加入的属性访问 place 传播改动。后续候选必须重新冻结当前 40 文件源码并重跑 21 项聚合门禁。

TypeScript 全量套件在当前工作树另有并发扩展中的闭包、模块全局和引用检查失败，不能归因于本修复。只读记录/联合/interface 定向用例在带 bundle 资源的 v7 stage2 上通过；全量结果需由该功能的负责人收口。

## v9 最终收口

后续独立复核又发现 `.d.xts` 丢失 `readonly`、判别联合中的 interface 未按 C ABI 拒绝，以及只读联合成员写入返回通用诊断。共享源码修复后，最终 v9 的 40 文件源码树为 `38577001229565949bc9617f79d5eda8dab78bf7deef7aafdccaf22bf52a2bfb`，四份 stage2/stage3 为 `bda261617c105e7888653d270d9131bc29fb56fd2bb8d961670f25a8ac9767e6`。两份独立构建包的完整 21 项门禁均通过；扩展后的 162 项 readonly/interface 矩阵在四套编译器上全部通过。v9 stage2 上 TypeScript readonly 定向用例通过。 [最终证据](integration-v9.md)
