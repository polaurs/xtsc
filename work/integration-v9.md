# v9 最终集成与独立复核

**状态** 已完成 · 2026-11-30

v9 是字段级 `readonly`、`interface extends` 和当前自举源码的最终本机集成快照。它替代 v7 和 v8，修复了后两者的构造器只读字段自增绕过、公开声明丢失 `readonly`、判别联合中的 interface C ABI 漏检，以及只读联合成员诊断代码不一致。

## 构建身份

| 项目 | 正向包 | 固定 seed 恢复包 |
| --- | --- | --- |
| 路径 | `target/self-host/work-4-final-v9-candidate` | `target/self-host/work-4-final-v9-recovery` |
| `sourceTreeSha256` | `38577001229565949bc9617f79d5eda8dab78bf7deef7aafdccaf22bf52a2bfb` | 同值 |
| `runtimeSha256` | `34cb3f658eae136720dab8c701c7b6ebf924716643d5d74bcf4725c4eb1cf4c8` | 同值 |
| stage1 | `bda261617c105e7888653d270d9131bc29fb56fd2bb8d961670f25a8ac9767e6` | `fb84a13cdb5f99b55ee226f9e0a464a98bdc9fc9cbafa69fc11ac898e6a1006d` |
| stage2/stage3 | 均为 `bda261617c105e7888653d270d9131bc29fb56fd2bb8d961670f25a8ac9767e6` | 均为同值 |

两个包各有 40 个源码文件，逐字节一致。报告的完整文件清单已重新对当前工作树核对，差异为 0。另从 `work-9-candidate` stage2 与固定 seed 独立重建了 `work-3-v9-*`，源码和四份 stage2/stage3 与 `work-4-final-v9-*` 相同。

```text
work-4-final-v9-candidate/report.json  db6fa3e0bea989729e5f6e154918911a77ea83d6243b55fb5b7c91f189d96fd1
work-4-final-v9-recovery/report.json   7ca91fb31646edb17512df9dd4bdffb29e767864be2d879922b770d06b0b3287
work-4-final-v9-candidate.json         5eeebd586afa753b79f31c72959482952c5facc7f31ae20a6a48033516c86e12
work-3-v9-report.json                  b1624e670e9f191db95e1b32d7251507b0759278ed83f933559c1c873a803ec5
```

## 完整门禁

`bootstrap/verify_candidate.py` 的 21 项全部通过：

| 类别 | 通过项 |
| --- | --- |
| bundle | `bundle_resources`、`abi`、`determinism`、`driver`、`format`、`interface`、`std`、`time` |
| stage2 | `binder`、`codegen`、`lexer`、`loader`、`parser`、`typecheck` |
| stage3 | 同一组六项 |
| editor | 22 项 Node 协议测试，无跳过 |

接口套件使用 `bootstrap/verify_interface.py` 摘要 `f528a38f81d72e71d057c358958678568017d3d1d88c2af00d0739ebfb6cd315`，包含构造器 `++/--`、只读联合成员、`.d.xts` 往返、联合内 interface 的 C ABI 拒绝、缺失方法 witness 和钻石继承方法去重。

## 独立复核

独立复核从包内源码重建两套 bundle，并在四份 stage2/stage3 上运行：

- 162 项 readonly 与结构接口断言全部通过。
- 构造器内 `this.id++` 和 `this.id--` 返回 `readonly_field_assignment`，范围为 `3:40..3:47`。
- 只读联合标签、payload、payload 自增和自减返回 `readonly_field_assignment`；非只读联合仍返回 `invalid_assignment`。
- imported native 声明在未调用时也会校验，合法原生函数可跨模块调用，普通函数不会被误当 `declare function`。
- 多基钻石按 `root`、`left`、`right`、`top` 布局；跨四模块增量构建成功。
- `--emit=decl`、`--emit=header`、`-c`、普通 dylib 和增量 dylib 均拒绝公开 interface ABI，且不生成产物。

复现入口为 `/private/tmp/xts-v9-audit/run_matrix.py` 和同目录的 bundle、diagnostics、codegen-native、interface 审计脚本。

## 工具和编辑器

- 绑定 v9 的 VS Code 协议测试为 22/22，无跳过。
- TypeScript `readonly` 记录、判别联合和 interface 定向用例通过。
- TypeScript 全量套件绑定 v9 stage2 后为 106/106，包含闭包分配清理、回调和 TDZ 回归。
- `static-ts-vscode-0.1.10.vsix` 的 SHA-256 为 `7b9568da92e31e9d0dd91b25361c50df0c72a53af038e8b92af2a17da118e2b5`。
- 扩展未发布 Marketplace，未运行真实 Extension Development Host UI 验收。
