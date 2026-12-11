"""Publish ts2xts links under a process-scoped POSIX lock."""

import fcntl
import os
import signal
import sys
import tempfile
from pathlib import Path


def replace_symlink(link, target):
    descriptor, temporary = tempfile.mkstemp(prefix=f".{link.name}.install-", dir=link.parent)
    os.close(descriptor)
    temporary = Path(temporary)
    temporary.unlink()
    try:
        temporary.symlink_to(target)
        os.replace(temporary, link)
    finally:
        temporary.unlink(missing_ok=True)


def publish(prefix, bin_directory, version):
    current = prefix / "current"
    command = bin_directory / "ts2xts"
    with (bin_directory / ".ts2xts.publish.lock").open("a") as command_lock, (prefix / ".publish.lock").open("a") as state_lock:
        fcntl.flock(command_lock, fcntl.LOCK_EX)
        fcntl.flock(state_lock, fcntl.LOCK_EX)
        try:
            os.readlink(current)
        except FileNotFoundError:
            pass
        try:
            previous_command = os.readlink(command)
        except FileNotFoundError:
            previous_command = None
        command_target = str(current / "cli.cjs")
        current_target = Path("versions") / version
        try:
            if previous_command != command_target:
                replace_symlink(command, command_target)
            replace_symlink(current, current_target)
        except OSError:
            if current.is_symlink() and os.readlink(current) == str(current_target) and command.is_symlink() and os.readlink(command) == command_target:
                return
            if command.is_symlink() and os.readlink(command) == command_target and previous_command != command_target:
                if previous_command is None:
                    command.unlink()
                else:
                    replace_symlink(command, previous_command)
            raise


def interrupted(signum, frame):
    raise InterruptedError("Installation publication interrupted")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGINT, interrupted)
    try:
        publish(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])
    except OSError as error:
        print(f"publish-ts2xts: {error}", file=sys.stderr)
        sys.exit(1)
