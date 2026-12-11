# process API 审计

**状态** 审计完成，发现三个阻断项 · 快照 `223a0347fe0f957f5a9da3ab8d9a0a14ad3001da6ecbc33e8af7f06b1c00bc7f` · 2026-11-30

## 阻断项

1. **stdout 已关闭时捕获失效。** `pipe()` 可把 read 端分配到 fd 1，随后 `addclose(1)` 会关闭刚被 `dup2(write, 1)` 建立的目标 stdout。关闭 stdout 后捕获 `/bin/sh -c "printf abc"` 返回 `status=1 bytes=0 truncated=false`。
2. **捕获 pipe 未设置 close-on-exec。** 并发线程在捕获窗口启动的子进程会继承 pipe 写端；实测一个捕获在直接子进程退出后仍被无关的 `/bin/sleep 3` 拖住约 3 秒。
3. **后台后代持有 stdout 时，等待条件不是直接子进程退出。** `runCommandCapture` 先读到 EOF 再 `waitpid`；`/bin/sh -c 'sleep 2 &'` 直接执行约 0.03 秒，捕获约 2.07 秒返回，daemon 永久持有 stdout 时可无限阻塞。

## 契约风险

- 只重定向 stdout，stderr 继承。调用方把 stderr 设为管道并等捕获返回后再排空，会因 128 KiB 回压死锁。
- `bytesRead` 表示写入调用方缓冲的字节数，不是从 pipe 排空的全部字节。
- README 的错误码 7 说明遗漏 read failure。

## 已通过

- argv 总长 512 接受、513 返回 6；16 个参数接受、17 个返回 6。
- 不存在、无执行权限和一般 spawn 失败的错误码映射正确。
- 强制 action 失败与 128/500 次重复调用没有 FD 泄漏。
- `waitpid` 的 `EINTR` 重试、普通退出和信号退出解码正确。
- 零容量与大 stdout 输出不会因 pipe 满而死锁。
- `verify_process.py --allow-unsupported-reference` 在 stage2、stage3 和 reference 通过，但不覆盖上述三类阻断场景。

## 修复方向

- 用 `fcntl` 将 pipe 端点重定位到 `>= 3`，并设置 `FD_CLOEXEC`；若目标平台提供 `pipe2(O_CLOEXEC)` 则优先使用。
- 明确 `runCommandCapture` 的返回条件。若保持“直接子进程退出”，需要把读取与 `waitpid(WNOHANG)` 联合；若改为“所有 stdout 写端关闭”，必须改文档并给出超时/daemon 的边界。
- stderr 捕获需要独立容量或明确要求调用方持续排空。

## 探针

- `/private/tmp/xts-process-audit/closed_stdout.xts`
- `/private/tmp/posix_fd_audit/concurrent_harness`
- `/private/tmp/posix_fd_audit/xts_capture_background`
- `/private/tmp/xts-process-audit/stderr_wait_probe.py`
