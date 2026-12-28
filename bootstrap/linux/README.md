# Linux x86_64 原生验证

devbox-k3s 使用 veLinux x86_64、glibc 2.36 和 Clang 19.1.7。当前 Linux 移植以 macOS v95-r1 的冻结源码和编译器为引导输入。编译器和工具链位于远端用户目录。

## 在 devbox-k3s 使用

```sh
ssh devbox-k3s 'XTS_TASK_WORKERS=1 ~/.local/bin/xtsc run ~/static_ts/current/sources/examples/task-tcp.xts --release'
ssh devbox-k3s 'cd ~/static_ts/current && python3 -B bootstrap/linux/verify.py .'
```

第一条输出 `pong`。专项在临时目录执行，TCP 和 HTTP 使用由系统分配的回环端口。TCP 探针只开一条工作线程，先等到读超时返回状态码 7，再提交一项读取和一项同步任务。对端收到同步任务的输出后才发送字节，读取任务应恢复并读到 42。

## 重建

在 macOS 用通过验收的 v95-r1 生成引导 C。Linux 暂用源码适配层替换宿主绑定，复用编译器主体和标准库。将当前仓库的 GC 栈范围实现加入冻结快照。

```sh
base=target/self-host/work-2-v95-r1-candidate
bundle=target/linux-x86_64
mkdir -p "$bundle/stage1"
python3 -B bootstrap/linux/stage_sources.py "$base/sources" "$bundle/sources"
cp src/runtime/gc.c "$bundle/sources/src/runtime/"
"$base/stage2/xtsc" "$bundle/sources/compiler/driver.xts" --emit=c --no-cache \
  -o "$bundle/stage1/driver.c"
```

把目录内的 `sources/` 和 `stage1/` 连同仓库的 `bootstrap/linux/` 复制到 Linux。同一目录内可用 `toolchain/bin/clang` 指向项目 Clang，也可用 `XTSC_CC` 指定系统 Clang。系统需要 OpenSSL 开发头与 libcrypto。devbox-k3s 使用从 APT 解包至用户目录的工具链。`clang-local.sh` 通过与脚本同级目录的 `../root/usr` 定位 LLVM 和开发头。

```sh
sh bootstrap/linux/build.sh .
python3 -B bootstrap/linux/verify.py .
```

引导脚本用生成的 C 链接 stage1，再由 Linux 上的 stage1 和 stage2 依次构建 stage2 和 stage3，并比较二进制与生成头。使用包内编译器时，按可执行文件位置查找 `sources/`，可在其他工作目录调用。共享库仍走 `--emit=dylib`，Linux 输出 ELF `.so`。

这个环境目前用于整程序构建。分模块缓存、正式 Linux 恢复种子及跨平台完整回归仍待接入。`fs`、JWT 与运行时 profiling 在 Linux 构建时报明确诊断。HTTP 客户端和 Darwin 进程绑定尚待适配。
