# work-18 gate：门禁分层与并行

**状态** 已完成 · 2026-12-10 · 基线 v58 r2

## 改动

`bootstrap/verify_candidate.py` 新增两个参数：

- `--quick`：只运行内环 8 项，覆盖编译器核心（stage2 的 `lexer`、`parser`、`binder`、`loader`）、类型检查（`stage2_typecheck`）、标准库冒烟（`std`）、编辑器协议（`editor`）和包资源检查（`bundle_resources`）。快速门禁仍校验三份包的来源、两条引导链和冻结材料，只运行候选的 stage2。
- `--jobs N`：并行度，默认 4；`--jobs 1` 退回串行。报告新增 `mode`、`jobs` 和 `wallSeconds`。

并行只改变调度。套件命令、断言、360 秒超时、结果顺序和报告结构保持不变；`run_suites` 按 `suite_commands` 的顺序重新组装结果，便于与串行报告逐项比较。

`bootstrap/README.md` 的“发布候选本机验收”增加“快速门禁与并行”用法，命令入口从 v56/v59 快照中的 `verify_candidate_parallel.py` 改回主脚本。

## 端口与共享状态策略

- 所有监听使用回环端口 0，由系统分配。`verify_net.py`、`verify_ipv6.py` 的端口冲突用例先建立自己的监听器，再把分配到的端口交给被测程序；`verify_udp.py`、`verify_udp_ipv6.py` 的对端同样绑定端口 0。仓库内没有固定端口。
- 每个套件在自己的 `TemporaryDirectory` 中生成源码、构建和运行；`verify_driver.py` 的缓存目录也位于套件临时目录内。编译器默认不启用共享构建缓存，只有 driver 套件通过 `XTSC_CACHE_DIR` 使用套件内缓存。
- 编辑器测试通过 stdio 启动参考检查服务，不占用 TCP 端口。

## 实测

候选为 v59 r2（`work-3-v59-ok-if-r2-candidate`），上一版为 v58 r2，恢复包为 `work-3-v59-ok-if-r2-recovery`，参考编译器为 `target/release/xtsc`，Clang 为 `/opt/homebrew/opt/llvm/bin/clang`。

| 门禁 | 结果 | 套件阶段墙钟 | 进程总耗时 |
| --- | --- | ---: | ---: |
| 快速，并行 4 worker | 8/8 | 44.0 秒 | 50.7 秒 |
| 快速，串行 | 8/8 | 72.9 秒 | 78.2 秒 |
| 完整，并行 4 worker | 39/39 | 253.4 秒 | 4 分 19 秒 |

同一候选的 v59 r2 串行验收报告套件耗时合计 1009.8 秒，完整门禁并行墙钟约为其 1/4。快速门禁并行比串行快约 40%。

## 验证方式

1. 快速门禁分别以 `--jobs 4` 和 `--jobs 1` 运行同一候选，比较报告中的 `(name, success, exitCode)`，8 项逐项一致，顺序一致。
2. 完整门禁以 4 个 worker 运行，与 v59 r2 的串行验收报告比较 39 项的 `(name, success, exitCode)` 和顺序，全部一致。当前 `bootstrap/verify_*.py` 与 v59 r2 冻结验收脚本逐文件一致，差异只有本次修改的 `verify_candidate.py`。
3. 沙箱内首次完整运行 31 项通过，`net`、`ipv6`、`udp`、`udp_ipv6`、`async_tcp`、`async_server`、`http_health` 和 `http_fetch` 因沙箱禁止绑定 `127.0.0.1` 失败；在沙箱外重跑后 39/39 通过。快速门禁不含网络套件，可在沙箱内完成。

报告：

- `target/self-host/work-18-gate-quick-v59.json`
- `target/self-host/work-18-gate-quick-v59-serial.json`
- `target/self-host/work-18-gate-full-v59-host.json`

## 已知限制

- 并行墙钟受机器负载影响。`driver` 在并行下从约 80 秒升到 121 秒，仍低于 360 秒超时；`stage2_codegen` 和 `stage3_codegen` 仍是最长路径。
- 快速门禁不覆盖 stage3、C 生成、网络、异步和完整标准库，只作为内环检查，发布前仍需完整门禁。
- v58 r2 候选不包含 v59 的布尔判别联合和可省略括号 `if` 语法，无法通过当前脚本，因此实测使用 v59 r2。v58 r2 的失败来自脚本与候选版本不匹配，与并行无关。
- 并行度可按机器核数调整，低核机器可用 `--jobs 2` 降低争用。
