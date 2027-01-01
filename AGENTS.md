# Windows 编译器交付

每轮编译器、标准库或运行库改动验收通过后，用 `py -3 -B bootstrap/install.py --bundle <本轮验收的完整目录>` 更新当前用户的全局 `xtsc`。保留旧版本目录。

从普通 PowerShell 的 PATH 调用 `xtsc`，核对实际命令的 SHA-256 与本轮 stage2 一致，运行 [本地包示例](bootstrap/README.md#windows-v1111)并复验受影响的项目。若安装或复验失败，明确说明仍在使用的版本和失败原因。
