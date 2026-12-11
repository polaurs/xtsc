# work-11 interface extends 联合候选

**状态** v5 完整门禁中 · 2026-11-30

**目标** 将 `interface extends`、同名方法兼容修复、运算符空格格式器和 loader 大小预筛选合并为可恢复的统一候选，并完成 21 项门禁。

## 当前发现

- `work-3-interface-extends` 可用旧 stage2 引导，主包四项编译器产物一致。
- 该包中的 `compiler/platform.xts` 使用 `<< 32`。固定 `seed-v2-selfhost` 在当前源码上返回 parse error，恢复链不可用，因此该包不能作为发布候选。
- 已将文件长度高低字合并改为乘以 `4294967296`，保持结果相同并兼容固定 seed。
- 独立复核发现 `d72f040c…de32` 的纯空白行 lint 范围被压成同行单列。现已恢复最小一字节范围，并覆盖 LF、CRLF、EOF 空白；`fmt`/`lint` 的 OOM 也改为明确的 format/lint state 错误。

## v4 候选

- 正向包：[`work-11-interface-extends-v4`](../target/self-host/work-11-interface-extends-v4/report.json)
- 恢复包：[`work-11-interface-extends-v4-recovery`](../target/self-host/work-11-interface-extends-v4-recovery/report.json)
- 两包 source/runtime 摘要一致，`sourceTreeSha256` 为 `abe4be70c92ed55637c83d1528c3c65dd415d10fe47d7a1ae14647fb2f0f300d`。
- 四份 stage2/stage3 编译器：`930d5ba2fa0057474ee808aee2bc74acd3dfc55d1c7decaffb2e554b98ec7874`。
- 当前格式器：`0268d0cbdff01e3ee85cf2094a3034553f869882f4d22fca04b5fe045c9ebd2e`。
- 完整门禁执行期间，独立复核发现 129 层继承上限依赖声明顺序，已缓存的深基接口可绕过限制。v4 因此作废，只作为 v5 的来源快照。

## v5 候选

- 正向包：[`work-3-interface-extends-v4`](../target/self-host/work-3-interface-extends-v4/report.json)
- 恢复包：[`work-3-interface-extends-v4-recovery`](../target/self-host/work-3-interface-extends-v4-recovery/report.json)
- 该对包与已作废的 work-11 v4 相比，只增加 `compiler/check_types.xts` 与 `compiler/typecheck.xts` 的规范化 `interfaceDepth` 修复。
- 固定 seed 和上一版 stage2 均完成三阶段重建，`sourceTreeSha256` 为 `5cd00adf656598c900c253c94e48e54b7281bd127870b8373d884201bf46c0ce`，`runtimeSha256` 为 `34cb3f658eae136720dab8c701c7b6ebf924716643d5d74bcf4725c4eb1cf4c8`。
- 四份 stage2/stage3 编译器均为 `beedead092dff2b4021b66fb4178b00aea3dba1701829d9122238aa3b4883a19`。
- `verify_interface.py` 同时检查基接口先声明时的 128 条成功与 129 条失败边界。
- `verify_format.py` 新增 LF 文件末尾 tab 空白行坐标回归，正向包和恢复包的四代格式器均通过。

## 验收

1. 用旧 stage2 和固定 seed 分别重建正向、恢复包，stage1/stage2/stage3 摘要一致。
2. interface、parser、binder、loader、格式、资源、驱动、ABI、标准库、时间和编辑器协议通过。
3. `verify_candidate.py` 21/21 通过，报告目标为 `target/self-host/work-11-interface-extends-v5-candidate.json`。
4. 通过后再更新项目状态和协作记录。

