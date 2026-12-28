#!/bin/sh
# Use the Clang packages unpacked next to this wrapper in toolchain/root.
set -eu
tools=$(CDPATH= cd -- "$(dirname -- "$0")/../root/usr" && pwd)
export LD_LIBRARY_PATH="$tools/lib/x86_64-linux-gnu"
exec "$tools/lib/llvm-19/bin/clang" -D_GNU_SOURCE -pthread \
    -isystem "$tools/include" -isystem "$tools/include/x86_64-linux-gnu" "$@"
