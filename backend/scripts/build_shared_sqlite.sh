#!/usr/bin/env bash
set -euo pipefail

: "${IVIF_REMOTE_ROOT:?Set IVIF_REMOTE_ROOT to the authorized NAS project directory}"
root="$(realpath -e -- "$IVIF_REMOTE_ROOT")"
case "$root/" in
  /nas/lailihao103/projects/IVIF-Evaluation-System-Stage6/*) ;;
  *) echo "SQLite runtime must stay under the authorized NAS Stage6 project: $root" >&2; exit 2 ;;
esac

version="3.55.0"
archive="sqlite-autoconf-3550000.tar.gz"
sha3="21ba795069fe2197759d1622c281c299e1953c6640c327bc5604e2b0a8367a27"
environment="$root/.environment"
source_root="$environment/sources"
build_root="$environment/build/sqlite-$version"
library_root="$environment/portable-py310/lib/ivif-runtime"
python="$environment/portable-py310/bin/python3.10"
mkdir -p "$source_root" "$environment/tmp" "$build_root" "$library_root"
export TMPDIR="$environment/tmp" TEMP="$environment/tmp" TMP="$environment/tmp" SQLITE_TMPDIR="$environment/tmp"
export PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1
unset HTTP_PROXY HTTPS_PROXY ALL_PROXY http_proxy https_proxy all_proxy

source_file="$source_root/$archive"
if [[ ! -s "$source_file" ]]; then
  curl --fail --location --retry 3 --connect-timeout 15 --max-time 300 \
    "https://www.sqlite.org/2026/$archive" -o "$source_file.tmp"
  mv "$source_file.tmp" "$source_file"
fi
python3 - "$source_file" "$sha3" <<'PY'
import hashlib
import pathlib
import sys
path, expected = pathlib.Path(sys.argv[1]), sys.argv[2]
actual = hashlib.sha3_256(path.read_bytes()).hexdigest()
if actual != expected:
    raise SystemExit(f"Official SQLite source SHA3-256 mismatch: {actual}")
PY

if [[ -s "$library_root/libsqlite3.so.0" ]]; then
  actual="$(LD_LIBRARY_PATH="$library_root" "$python" -B -c 'import sqlite3; print(sqlite3.sqlite_version)')"
  [[ "$actual" == "$version" ]] || { echo "Unexpected shared SQLite version: $actual" >&2; exit 3; }
  exit 0
fi

[[ "$(getconf GNU_LIBC_VERSION)" == "glibc 2.28" ]] || {
  echo "Build this shared SQLite library on the oldest-glibc node 10354." >&2; exit 3;
}
build_real="$(realpath -m -- "$build_root")"
[[ "$build_real" == "$environment/build/sqlite-$version" ]] || {
  echo "Refusing to build SQLite outside the designated NAS source directory: $build_real" >&2; exit 2;
}
if [[ -f "$build_root/Makefile" ]]; then
  make -C "$build_root" distclean
fi
tar -xzf "$source_file" -C "$build_root" --strip-components=1
cd "$build_root"
./configure --disable-static --enable-shared --enable-threadsafe
make -j"${IVIF_BUILD_JOBS:-4}"
library="$build_root/libsqlite3.so"
[[ -s "$library" ]] || { echo "SQLite build did not produce its shared library." >&2; exit 4; }
cp -Lf "$library" "$library_root/libsqlite3.so.0"
ln -sfn libsqlite3.so.0 "$library_root/libsqlite3.so"
actual="$(LD_LIBRARY_PATH="$library_root" "$python" -B -c 'import sqlite3; print(sqlite3.sqlite_version)')"
[[ "$actual" == "$version" ]] || { echo "Shared SQLite verification failed: $actual" >&2; exit 5; }
printf 'SQLite %s installed under NAS runtime library directory %s\n' "$actual" "$library_root"
