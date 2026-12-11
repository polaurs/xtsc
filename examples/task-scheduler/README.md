# M:N 调度原型示例

从仓库根目录运行。需要 macOS arm64、本机 `xtsc`、Clang 和 Python 3。

```sh
python3 -B examples/task-scheduler/run.py
```

用 `--compiler <xtsc>` 可以指定自举编译器，用 `--runtime-dir <目录>` 可以指定包含调度器源码的冻结资源目录。脚本在临时目录生成 C ABI 头、编译 C 调度桥、链接 XTS 可执行程序，运行后回收所有产物。

程序分别用 1 个和 4 个 OS 工作线程调度同样的 24 个任务。每个任务执行三段 XTS 数值计算，第一段结束后让出，第二段结束后等待定时器。C 侧用 `pthread_equal` 统计实际换线程的任务数，最后两次运行都必须得到校验和 `773341`。四线程下的换线程数取决于该次调度。

任务阶段由 C 示例显式保存，原型通过 `unsafe` 和 C ABI 接线。语言级 `task.spawn` 与 `async/await` 的多线程降级待接入。
