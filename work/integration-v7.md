# v7 候选构建与门禁

**状态** 构建有效，门禁 20/21；因冻结后源码更新而失效 · 2026-11-30

## 结论

`work-3-v7-candidate-b593` 和 `work-3-v7-recovery-b593` 从同一份 40 文件源码树成功完成两条自举链。stage2 与 stage3 逐字节一致，两个包的 `sources` 逐字节一致。

完整候选门禁的 21 项中有 20 项通过。唯一失败是 `interface`：门禁套件在运行前加入了 `constructor-increment.xts`，而 v7 编译器不包含随后修复的构造器内只读字段 `++/--` 检查，因此该输入被错误接受。该失败与已冻结的 v7 源码一致，不是 v7 双链或既有接口功能的回归。

冻结后当前工作树又修改了两个编译器和验收套件，所以 v7 不能作为当前源码的集成指针。

## 构建身份

| 项目 | 值 |
| --- | --- |
| 候选 | `target/self-host/work-3-v7-candidate-b593` |
| 固定 seed 恢复包 | `target/self-host/work-3-v7-recovery-b593` |
| 聚合报告 | `target/self-host/work-3-v7-report-b593.json` |
| 源码文件 | 40 |
| `sourceTreeSha256` | `28013574c772ed9c3a1074982ba58742a3faffc78d96eb6ede83442d095fe663` |
| `runtimeSha256` | `34cb3f658eae136720dab8c701c7b6ebf924716643d5d74bcf4725c4eb1cf4c8` |
| 候选 stage1/stage2/stage3 | 均为 `16d39852ee43e5c004c380fccb4e37d3741421f390ead9fa7bac7c18e51ae2ba` |
| 恢复包 stage1 | `aec69c1a6e0ad8622e7a519d97d20cc2ee57ff012de1cb96b5bd1edae1cc0878` |
| 恢复包 stage2/stage3 | 均为 `16d39852ee43e5c004c380fccb4e37d3741421f390ead9fa7bac7c18e51ae2ba` |

候选来自 `work-9-candidate` stage2，输入摘要为 `a98e43ff…8219`。恢复链来自固定 `seed-v2-selfhost`，输入摘要为 `bda5a645…d23d`。候选与恢复包的 `sources` 逐字节相同，40 个源码摘要都与冻结时的 `report.json` 一致。构建完成后重新计算工作树摘要，仍为 `28013574…e663`，说明构建期间冻结输入没有变化。

构建报告 SHA-256：

```text
candidate/report.json  4dde94bd0b29ca003157342f1e764a20348229c2220c0079c01037958b1e904e
recovery/report.json   5fc0fec2713a081f805ddfbac6eabba8d8270efbd23a3648b4f3345bf5df3532
```

## 21 项门禁

| 门禁 | 退出码 | 耗时 |
| --- | --- | --- |
| `bundle_resources` | 0 | 11.051 s |
| `abi` | 0 | 9.713 s |
| `determinism` | 0 | 14.621 s |
| `driver` | 0 | 121.380 s |
| `format` | 0 | 3.499 s |
| `interface` | 1 | 11.874 s |
| `std` | 0 | 3.318 s |
| `time` | 0 | 5.610 s |
| `stage2_binder` | 0 | 4.857 s |
| `stage2_codegen` | 0 | 74.778 s |
| `stage2_lexer` | 0 | 10.313 s |
| `stage2_loader` | 0 | 5.001 s |
| `stage2_parser` | 0 | 3.541 s |
| `stage2_typecheck` | 0 | 20.773 s |
| `stage3_binder` | 0 | 3.564 s |
| `stage3_codegen` | 0 | 73.273 s |
| `stage3_lexer` | 0 | 15.401 s |
| `stage3_loader` | 0 | 8.705 s |
| `stage3_parser` | 0 | 6.102 s |
| `stage3_typecheck` | 0 | 25.796 s |
| `editor` | 0 | 3.179 s |

门禁累计耗时 436.349 秒。`editor` 的 21 项 Node 协议测试全部通过，无跳过。

## 唯一失败

`verify_interface.py` 的 stage2 readonly 检查对以下类构造器里的自增预期返回诊断：

```ts
@value class Box {
  readonly id: u32;
  constructor(id: u32) { this.id = id; this.id++; }
}
```

v7 stage2 实际返回退出码 0、`success: true`，`diagnostics` 为空。该编译器冻结时还没有 readonly 审计在 `compiler/typecheck.xts` 中加入的 `inc_dec` 修复，因此 v7 的表现与自身源码一致。

聚合报告保存的验收套件摘要为 `verificationScriptSha256 = 91ab04a1…1121`，`verify_interface.py` 摘要为 `25333feb…bb0`。运行期间该脚本继续更新，当前摘要为 `18b5963c…3ed8`。当前脚本在 stage2 的第一项构造器自增负例处失败，尚未继续执行 stage2 的其余 readonly 与接口用例。

## 冻结后的源码差异

v7 冻结后当前工作树只改变两项候选源码：

| 文件 | v7 摘要 | 当前摘要 |
| --- | --- | --- |
| `compiler/codegen.xts` | `29218c67…6fb` | `f392fbfe…432` |
| `compiler/typecheck.xts` | `53ba2168…367` | `0bc16e3a…c60` |

当前 40 文件 `sourceTreeSha256` 为 `6557c65248f94b44054cf75cdcdb1478288fec7cc9d8a54e4f9e6b8bb6e5f383`。readonly 审计记录显示，修复后 stage2/stage3 均为 `93f71d50…4401f`；这仍不是完整双链构建报告，也不能替代基于当前源码重跑的 21 项聚合门禁。

## v7 结论

- 候选与固定 seed 恢复链构建成功，stage2/stage3 和包内源码一致。
- 除新增构造器自增用例外，其余 20 项门禁通过。
- v7 源码不包含后续 readonly 修复，不能晋级为最终集成基线。
- 下一候选必须从当前源码重新冻结，至少涵盖上述 `codegen.xts` 和 `typecheck.xts` 更新。
