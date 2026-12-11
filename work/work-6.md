# work-6 标准库 UTC 时间

**状态** 已完成，双路径与独立复核通过 · 2026-11-27

**目标** 为显式导入的 `std` 增加墙钟、单调时钟、睡眠和 UTC 日期换算，覆盖本机 macOS arm64，保持零分配调用路径。日期接口返回固定布局 `DateTime`，日历换算不依赖 C `tm` 或本地时区。

## 范围

| 文件 | 改动 |
| --- | --- |
| [`stdlib/std.xts`](../stdlib/std.xts) | 只在文件尾部追加时间声明与实现，不改数学函数。 |
| [`examples/time.xts`](../examples/time.xts) | 展示单调计时、睡眠和固定时间戳格式化。 |
| [`bootstrap/verify_time.py`](../bootstrap/verify_time.py) | 增加确定性 UTC 日期、纪元、闰日、时钟、睡眠和命名空间补全用例。独立测试入口避开 work-5 正在复核的数学验收，最终由集成人决定是否并入统一入口。 |
| [`README.md`](../README.md)、[`bootstrap/README.md`](../bootstrap/README.md)、[`docs/status.md`](../docs/status.md) | 补充已验收的时间 API 和 UTC 边界。 |

## 边界

- 时间 API 只处理 UTC。本地时区、时区数据库和格式化本地化不在本轮范围。
- `utcFromUnixSeconds` 和 `utcFromUnixMillis` 接受 1970 年以来的无符号秒或毫秒。`DateTime.year` 使用 `usize`，覆盖完整 `usize` 秒输入的年份范围。
- `unixMillis` 和 `monotonicNanos` 返回 `usize`。当前原生绑定是 macOS arm64，`sleepMillis` 在 `EINTR` 后重试，其他时钟或睡眠错误调用 `abort`。
- 不修改 `compiler/` 下的驱动、parser、类型检查和 C 生成，不触碰 work-1、work-2、work-3 的共享文件。
- `std.xts` 只在末尾追加，避免与 work-5 正在复核的数学函数冲突。

## 验收

1. 使用已验收构建包的 stage2 和 stage3 编译并运行时间用例。
2. 固定时间戳覆盖 Unix 纪元、普通日期、闰日、毫秒截断与进位。动态检查宿主墙钟范围、单调时钟量级和不减性以及睡眠下界。
3. `--check --json` 无诊断，编辑器补全能看到新增导出。
4. 两条自举链上结果一致，并记录产物摘要。

## 验收记录

- 先用 `concurrent-discovery/sources` 加时间段落建立隔离包 `target/self-host/time`，证明时间改动可以独立自举。随后 work-1 将同一时间段落与修正后的数学库合入 `target/self-host/work-1-std-math-utc`，固定 seed 恢复链为 `target/self-host/work-1-std-math-utc-recovery`。两个联合包的包内标准库摘要均为 `a5ec85e36ad0f2bbb092fa9ef88756c8dca42a5f5f7bfdcb7f3266b9586d8461`，与当前工作区一致。 [联合报告](../target/self-host/work-1-std-math-utc/report.json) · [恢复报告](../target/self-host/work-1-std-math-utc-recovery/report.json)
- 联合包源码树摘要为 `1dc918b393b33105c8acb471a3238486238a96f7c097e047a31b906973ecc7da4`，运行库与标准库摘要为 `441dabc5e8eaa7e002ddee69cc9fd7262384be2d007b3e5cb6accb5f545045fe`。四代 stage2/stage3 编译器 SHA-256 均为 `3d4be7811925ca076ab3ba6c03426bb3762cc319b87dbf0d332346642d4cbc38`。
- [时间验收](../bootstrap/verify_time.py) 在联合包和恢复包的四代编译器上全部通过。覆盖 Unix 纪元、Y2K、2000 年闰日前后、2100 年非闰世纪、2038、10^18 秒宽年份、`usize` 最大秒和毫秒、毫秒截断与跨日进位、宿主墙钟范围、单调时钟量级和不减性、至少 5 ms 睡眠及 `std.` 补全签名。
- 链接的 C 验收程序把墙钟秒注入为 `-1`，确认 `unixMillis` 以 `integer overflow` 退出。另一个 C 程序每 10 ms 发送一次 `SIGALRM` 并关闭 `SA_RESTART`，确认 `sleepMillis(100)` 至少中断一次后仍睡满 100 ms。时间包装动态库的未定义符号中没有 `malloc`、`calloc`、`realloc` 或 `free`。
- 包内 `examples/time.xts` 由两代编译器生成的原生程序输出一致，均为 `elapsed>=5ms: true`、`2023-11-14 22:13:20 weekday=2` 和 `wall-clock-ready: true`。示例可执行文件 SHA-256 为 `9d479a70e5d01dcddb662804ae06ccb4b6b0ba976abbd081621e70f7c72511f4`。
- 联合包的驱动、ABI、数学、UTC 和 13 项 VS Code 协议验收通过。work-4 独立复核了 Gregorian 算法、完整 `usize` 范围、纪元前墙钟、`EINTR` 和包内资源隔离，没有发现需要修改的标准库实现。

## 交接

当前不包含本地时区、时区数据库、日期解析、格式化和跨平台实现。`monotonicNanos` 的秒数乘 10^9 在连续运行约 584 年后会触发整数溢出，本机目标不把该物理上不可达的边界作为测试门禁。
