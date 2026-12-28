#!/bin/sh
# Link the generated C seed, then rebuild XTS twice on Linux.
set -eu

if [ "$#" -ne 1 ] || [ "$(uname -sm)" != "Linux x86_64" ]; then
    printf '%s\n' 'usage on Linux x86_64: sh bootstrap/linux/build.sh <bundle>' >&2
    exit 2
fi

host_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
bundle=$(CDPATH= cd -- "$1" && pwd)
cc=clang
if [ -x "$bundle/toolchain/bin/clang" ]; then cc="$bundle/toolchain/bin/clang"; fi
if [ -n "${XTSC_CC:-}" ]; then cc="$XTSC_CC"; fi
cc=$(command -v "$cc")

crypto=$("$cc" -print-file-name=libcrypto.so)
if [ ! -f "$crypto" ]; then crypto=$("$cc" -print-file-name=libcrypto.so.3); fi
if [ ! -f "$crypto" ]; then
    printf '%s\n' 'cannot locate the OpenSSL libcrypto shared library' >&2
    exit 1
fi

cd "$bundle"
mkdir -p stage2 stage3 target
"$cc" -std=c11 -D_GNU_SOURCE -O2 -Wall -Wextra -Werror -Wno-deprecated-declarations \
    -c "$host_dir/host.c" -o target/linux-host.o
"$cc" -std=c11 -D_GNU_SOURCE -O1 -ffp-contract=off -I sources/src \
    stage1/driver.c target/linux-host.o "$crypto" -pthread -lm -o stage1/xtsc

export LC_ALL=C TZ=UTC
previous=stage1
for stage in stage2 stage3; do
    printf 'Building %s\n' "$stage"
    "$previous/xtsc" sources/compiler/driver.xts --cc "$cc" --release --no-cache \
        --link target/linux-host.o --link "$crypto" -o "$stage/xtsc"
    previous=$stage
done
cmp stage2/xtsc stage3/xtsc
cmp stage2/xtsc.h stage3/xtsc.h
sha256sum stage2/xtsc stage3/xtsc
