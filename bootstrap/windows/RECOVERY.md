# XTS Windows x64 离线恢复

在 Windows 10 或 11 x64 上将整个恢复包解压到一个较短的可写路径。打开 PowerShell，进入包含本文件的目录。需要 Python 3.9 或更高版本，脚本仅使用标准库。

## 从固定 seed 恢复

```powershell
py -3 bootstrap/bootstrap.py verify seed-windows-x64-v1-r2
py -3 bootstrap/self_host.py --llvm-mingw llvm-mingw-20261202-ucrt-x86_64.zip --output .\recovered
& .\recovered\stage2\xtsc.exe run .\examples\main.xts
```

示例应输出 `sum=15`。恢复不需要 Cargo、rustc、外部 Clang 或之前的 XTS 编译器。编译器和构建脚本会校验种子、基准输出和工具链。通过阶段一致性检查后才创建结果目录，输出路径必须尚不存在。保留整个 `recovered` 目录，构建记录在 `recovered\report.json`。

## 复验和下一次构建

```powershell
py -3 bootstrap/verify_windows.py --bundle .\recovered --compare-cache
py -3 bootstrap/self_host.py --from-stage .\recovered --output .\next
```

第二条命令复用已验证的 stage2 和工具链。如果需要能独立搬移的下一版，加上 `--llvm-mingw llvm-mingw-20261202-ucrt-x86_64.zip`。

## 从 Rust 源码重建 seed

仅在需要审计 Rust 来源或恢复缺失的 seed 时执行。需要本机已安装锁定的 Rust 1.91.1（x86_64-pc-windows-msvc）、Cargo、MSVC 和 Windows SDK。命令在空 Cargo 目录中离线编译，逐字节核对 SHA-256 和基准后才写出结果。

```powershell
py -3 bootstrap/bootstrap.py rebuild seed-windows-x64-v1-r2 --output .\rebuilt-xtsc.exe
```

如果原 seed 已经丢失，把已核验的结果放回 `bootstrap\seeds\seed-windows-x64-v1-r2\xtsc.exe`，再执行上面的恢复步骤。遇到摘要不匹配时请从可信副本重新取得对应文件，保留原有锁文件。
