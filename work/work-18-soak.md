# work-18 soak：分配型 HTTP 长驻内存验收

**状态** 基线已记录 · 2026-12-10

## 文件

- `examples/http-alloc-server.xts`：分配型 HTTP 示例。`GET /health` 返回 200；`GET /alloc/<n>` 用请求编号拼出约 1 KiB 的新响应字符串，每个请求都产生新的字符串分配；其余路径返回 404，非 GET 返回 405。
- `bootstrap/verify_http_soak.py`：构建并启动示例，持续发送请求，定期采样 RSS，输出阶段 RSS、峰值和增长量。

## 命令

```sh
# 默认使用 PATH 中的 xtsc
python3 bootstrap/verify_http_soak.py --requests 20000 --concurrency 4 \
  --json /private/tmp/xts-http-soak.json

# 指定候选编译器包
python3 bootstrap/verify_http_soak.py \
  --compiler ~/.local/share/xtsc/versions/<candidate>/stage2/xtsc \
  --requests 20000 --concurrency 4
```

示例构建到 `/private/tmp/xts-http-soak-*`，默认运行结束后删除，`--keep` 保留。

## 参数

| 参数 | 默认值 | 说明 |
| --- | --- | --- |
| `--requests` | 20000 | 预热后的测量请求数 |
| `--concurrency` | 4 | 并发客户端线程数 |
| `--max-growth-mib` | 8.0 | 峰值相对基线的可接受增长 |
| `--warmup` | 500 | 基线采样前完成的请求数 |
| `--sample-interval` | 0.1 | 后台 RSS 采样间隔（秒） |
| `--compiler` | PATH 中的 `xtsc` | 构建示例的编译器 |
| `--json` | 无 | 写出 RSS 曲线和结果 |
| `--keep` | 关闭 | 保留构建目录 |

退出码 0 表示增长不超过阈值，1 表示超过阈值或请求失败。

## 口径

- 基线取预热请求完成后的 RSS。
- 增长取峰值减基线。峰值取阶段采样、后台采样的最大值与 `os.wait4` 返回的 `ru_maxrss` 中的较大者。
- 采样先尝试 `ps -o rss= -p PID`；被沙箱拒绝时改用 libproc `proc_pidinfo` 的 `pti_resident_size`，两者数据源相同。
- 当前沙箱拒绝 `/usr/bin/time -l`（`sysctl kern.clockrate`），`resource.getrusage(RUSAGE_CHILDREN)` 又会被同一次运行中的编译器子进程污染，因此单进程峰值使用 `os.wait4`。

## 当前基线

编译器为已安装的 `work-3-v59-ok-if-r2-candidate-fe79170e3d03/stage2/xtsc`，其 `sources/src/runtime` 中尚无 `gc.c`。

```sh
python3 bootstrap/verify_http_soak.py --requests 20000 --concurrency 4
```

| 阶段 | 请求数 | RSS (MiB) | 相对基线 (MiB) |
| --- | ---: | ---: | ---: |
| 基线（预热后） | 500 | 3.08 | 0.00 |
| 25% | 5500 | 16.16 | +13.08 |
| 50% | 10500 | 29.23 | +26.16 |
| 75% | 15500 | 42.30 | +39.22 |
| 100% | 20500 | 55.38 | +52.30 |
| 峰值（采样） | - | 55.38 | +52.30 |
| 峰值（内核） | - | 55.38 | +52.30 |

40000 次请求复核：基线 3.08 MiB，峰值 107.66 MiB，增长 104.58 MiB，曲线保持线性，约 2.7 KiB/请求。另一次 20000 次运行的末段 RSS 从 42.30 MiB 回落到 24.47 MiB，内核峰值仍为 44.05 MiB，判定使用峰值。

当前增长 52.30 MiB，超过 8.00 MiB 阈值，脚本返回 1。这是回收改造前的对照结果。

## 已知限制

- `target/release/xtsc` 是 Rust 参考编译器，不支持 `async fn`，无法构建本示例；v58 r2 包的编译器也不支持当前示例使用的 `listening.ok` 联合类型收窄。基线因此使用已安装的 v59 候选编译器。
- 沙箱禁止 `ps` 和监听回环端口，脚本需要在沙箱外运行。
- RSS 可能因 macOS 内存压缩回落，验收以峰值为准。
