# v8 候选构建与门禁

**状态** 指定冻结树的 21 项门禁全部通过；当前工作树在构建后继续变化，需新候选 · 2026-11-30

## 冻结核对

在 `2026-11-30 12:09:38 CST` 重新计算冻结输入，三项都与指定值一致：

```text
sourceFiles                       40
sourceTreeSha256                  6557c65248f94b44054cf75cdcdb1478288fec7cc9d8a54e4f9e6b8bb6e5f383
compiler/typecheck.xts            0bc16e3af0feaa5149a0297f4ea0c1700f496ce3b18a527316b3c847d5767c60
bootstrap/verify_interface.py     18b5963c07a55a76131e4c1ea10872dcb9445adb1332c4e956ef2f4c31553ed8
```

构建前 `work-3-v8-candidate`、`work-3-v8-recovery` 和 `work-3-v8-report.json` 均不存在，因此没有覆盖已有工件。

## 构建结果

| 项目 | 值 |
| --- | --- |
| 候选 | `target/self-host/work-3-v8-candidate` |
| 固定 seed 恢复包 | `target/self-host/work-3-v8-recovery` |
| 候选来源 | `target/self-host/work-9-candidate` stage2，摘要 `a98e43ff…3d8219` |
| 恢复来源 | `seed-v2-selfhost`，摘要 `bda5a645…f1d23d` |
| 源码文件 | 40 |
| `sourceTreeSha256` | `6557c65248f94b44054cf75cdcdb1478288fec7cc9d8a54e4f9e6b8bb6e5f383` |
| `runtimeSha256` | `34cb3f658eae136720dab8c701c7b6ebf924716643d5d74bcf4725c4eb1cf4c8` |
| 候选 stage1/stage2/stage3 | 均为 `93f71d50420b5c79cf1740fe05823db45d5d024e2a1cd184d50a5ba2abc4401f` |
| 恢复包 stage1 | `8415f6fa4c271a20c6c914fb3099c0715211a2bef2c96bbaef56ada7aebb5e5b` |
| 恢复包 stage2/stage3 | 均为 `93f71d50420b5c79cf1740fe05823db45d5d024e2a1cd184d50a5ba2abc4401f` |

两个包的 `sources` 逐字节一致，40 个源码摘要均为冻结清单。构建完成后重新计算工作树摘要，仍为 `6557c652…f383`，说明构建期间冻结输入没有变化。

候选包内源码与 `work-4-final-v8-candidate/sources` 逐字节相同，说明两套独立执行得到同一冻结输入和编译器产物。

构建报告 SHA-256：

```text
candidate/report.json  d2f4e0ee022cc39c3d9a2078de41a1f28fabdafc020a070d07d1724e399aa61c
recovery/report.json   432e11c67439c385632d30a033cd47a2c5e21afdb51e1510043cedc0eceb20eb
```

## 21 项候选门禁

聚合报告：[`work-3-v8-report.json`](../target/self-host/work-3-v8-report.json)，SHA-256 为 `7fa7942d9125e658a864521e33e79886527c3b439e24571e60a3cf267937a2b5`。顶层 `success` 为 `true`，21 项全部通过。

| 门禁 | 结果 | 耗时 |
| --- | --- | --- |
| `bundle_resources` | 通过 | 10.958 s |
| `abi` | 通过 | 6.299 s |
| `determinism` | 通过 | 10.401 s |
| `driver` | 通过 | 82.379 s |
| `format` | 通过 | 1.555 s |
| `interface` | 通过 | 27.128 s |
| `std` | 通过 | 2.803 s |
| `time` | 通过 | 6.251 s |
| `stage2_binder` | 通过 | 3.344 s |
| `stage2_codegen` | 通过 | 70.770 s |
| `stage2_lexer` | 通过 | 11.285 s |
| `stage2_loader` | 通过 | 5.307 s |
| `stage2_parser` | 通过 | 3.422 s |
| `stage2_typecheck` | 通过 | 19.199 s |
| `stage3_binder` | 通过 | 3.658 s |
| `stage3_codegen` | 通过 | 63.587 s |
| `stage3_lexer` | 通过 | 10.198 s |
| `stage3_loader` | 通过 | 6.284 s |
| `stage3_parser` | 通过 | 4.134 s |
| `stage3_typecheck` | 通过 | 20.622 s |
| `editor` | 通过 | 3.625 s |

门禁累计耗时 `373.209` 秒。`interface` 在 stage2 和 stage3 均输出：

```text
Verified readonly fields
Verified structural interfaces with stage2
Verified readonly fields
Verified structural interfaces with stage3
```

这覆盖新增的构造器内只读字段 `++/--` 拒绝用例。两代 `codegen` 通过包含原生声明校验顺序修正的 85 项 C emitter 语料，stage2/stage3 输出一致。`editor` 为 21 项 Node 协议测试，全部通过且无跳过。

## TypeScript 定向与全量信息

用 v8 stage2 执行指定定向用例，1/1 通过：

```sh
env XTSC_TS_TEST_COMPILER=target/self-host/work-3-v8-candidate/stage2/xtsc \
  node --test --test-name-pattern='read-only records' \
  tools/typescript/test/convert.test.cjs
```

覆盖 `read-only records, tagged unions, interface fields and both type-only import forms`。

全量 TypeScript 套件作为信息项执行，97/98 通过、1 项失败。失败项为 `closure allocation cleanup passes ASan, UBSan and allocation accounting`：

```text
allocation check failed: live=0 peak=1
actual: null
expected: 0
```

该失败位于闭包分配清理用例，不是 readonly 定向路径，也不改变上面的 21 项聚合结论。全量 TS 套件仍应单独收口。

## 构建后的源码漂移

门禁结束后，当前 40 文件源码树变为：

```text
sourceTreeSha256                  38577001229565949bc9617f79d5eda8dab78bf7deef7aafdccaf22bf52a2bfb
compiler/c_abi.xts                60f1d4e335623ee1a4493786ca82ea90886bdfe5c4a3fdd58c1acaefa6c67d73
compiler/typecheck.xts            0c96a909da73b9de4cce859aacfac6ef032985b9b4c0f4443257066964a2b1ad
bootstrap/verify_interface.py     f528a38f81d72e71d057c358958678568017d3d1d88c2af00d0739ebfb6cd315
```

变化文件的时间为 `c_abi.xts` 12:10:48、`typecheck.xts` 12:11:33、`verify_interface.py` 12:11:38，发生在 v8 冻结和构建之后。变化内容涉及：

- 判别联合内的 interface 字段递归 C ABI 检查。
- 判别联合成员只读写入的专用诊断 `78`。
- 声明与头文件生成保留字段级 `readonly`。
- 相应的 `union-interface-abi` 与其他 readonly 回归。

用当前 `verify_interface.py` 直接验收 v8 candidate 时，在新用例 `union-interface-abi.xts` 失败。v8 返回旧的 `unsupported_c_export`，当前套件要求更精确的 `unsupported_c_interface_export`。这与随后修改的 `compiler/c_abi.xts` 一致，证明 v8 不能覆盖当前树的新语义。

## 结论

v8 对指定冻结树的构建可复现，双链和当前冻结验收套件的 21 项门禁全部通过。TypeScript readonly 定向用例通过。

但当前工作树在 v8 冻结后继续更新了 `compiler/c_abi.xts` 和 `compiler/typecheck.xts`，当前 `verify_interface.py` 也已新增对应断言。因此只能确认“v8 冻结候选可集成”，不能确认“当前工作树可集成”。正式基线切换前，需要从当前 `38577001…2bfb` 源码树重新构建下一候选并重跑 21 项门禁；本轮没有自行启动后续候选。
