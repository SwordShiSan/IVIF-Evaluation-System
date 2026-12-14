#!/usr/bin/env bash
set -euo pipefail

: "${IVIF_REMOTE_ROOT:?Set IVIF_REMOTE_ROOT to the authorized NAS project directory}"
root="$(realpath -e -- "$IVIF_REMOTE_ROOT")"
case "$root/" in
  /nas/lailihao103/projects/IVIF-Evaluation-System-Stage6/*) ;;
  *) echo "Runtime must stay under the authorized NAS Stage6 project: $root" >&2; exit 2 ;;
esac

backend="$(realpath -e -- "${IVIF_BACKEND_SOURCE:-$root/deployment/current/backend}")"
case "$backend/" in
  "$root/deployment/"*) ;;
  *) echo "Backend source must remain under the NAS deployment directory: $backend" >&2; exit 2 ;;
esac

version="${IVIF_PYTHON_VERSION:-3.10.22}"
[[ "$version" == "3.10.22" ]] || { echo "This portable build is pinned to CPython 3.10.22" >&2; exit 2; }
environment="$root/.environment"
prefix="$environment/portable-py310"
source_root="$environment/sources"
build_root="$environment/build/cpython-$version"
deps_root="$environment/build-deps"
portable_site="$prefix/lib/python3.10/site-packages"
package_root="$prefix/lib/python3.10/ivif-packages"
sqlite_runtime="$prefix/lib/ivif-runtime"
export XDG_CACHE_HOME="$environment/cache" TORCH_HOME="$environment/cache/torch"
export HF_HOME="$environment/cache/huggingface" CLIP_CACHE_DIR="$environment/cache/clip"
export CUDA_CACHE_PATH="$environment/cache/cuda"
export MPLCONFIGDIR="$environment/matplotlib" YOLO_CONFIG_DIR="$environment/yolo"
mkdir -p "$environment/tmp" "$XDG_CACHE_HOME" "$TORCH_HOME" "$HF_HOME" "$CLIP_CACHE_DIR" \
  "$CUDA_CACHE_PATH" "$MPLCONFIGDIR" "$YOLO_CONFIG_DIR" "$source_root" "$build_root" "$prefix/lib" "$prefix/bin"
export TMPDIR="$environment/tmp" TEMP="$environment/tmp" TMP="$environment/tmp" SQLITE_TMPDIR="$environment/tmp"
unset HTTP_PROXY HTTPS_PROXY ALL_PROXY http_proxy https_proxy all_proxy
export PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1
export PYTHONPATH="$backend${PYTHONPATH:+:$PYTHONPATH}"

export LD_LIBRARY_PATH="$sqlite_runtime${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"

validate_runtime() {
  "$prefix/bin/python3.10" -B - <<'PY'
import importlib.metadata as metadata
import json
import platform
import sqlite3
import sys
import torch
from evaluation.gpu_inventory import cuda_device_inventory

assert sys.version_info[:3] == (3, 10, 22), sys.version
assert torch.__version__.startswith("2.7.1+cu126"), torch.__version__
assert sqlite3.sqlite_version == "3.55.0", sqlite3.sqlite_version
inventory = cuda_device_inventory()
devices, failed = inventory["healthy"], inventory["failed"]
for name, module in (("pyiqa", "pyiqa"), ("ultralytics", "ultralytics"), ("mmcv", "mmcv"),
                     ("waitress", "waitress"), ("supervisor", "supervisor"), ("openai-clip", "clip")):
    metadata.version(name)
    __import__(module)
print(json.dumps({"python": platform.python_version(), "torch": torch.__version__,
                  "sqlite": sqlite3.sqlite_version, "cuda_healthy": devices,
                  "cuda_failed": failed}, sort_keys=True))
PY
}

if [[ -x "$prefix/bin/python3.10" && -f "$package_root/.ivif-complete" \
      && -f "$portable_site/ivif-packages.pth" ]] \
   && grep -Fxq "$package_root" "$portable_site/ivif-packages.pth"; then
  IVIF_REMOTE_ROOT="$root" IVIF_BACKEND_SOURCE="$backend" bash "$backend/scripts/build_shared_sqlite.sh"
  validate_runtime
  exit 0
fi

[[ "$(getconf GNU_LIBC_VERSION)" == "glibc 2.28" ]] || {
  echo "Build this shared interpreter on 10354 (glibc 2.28) so it remains compatible with all nodes." >&2
  exit 3
}

source_tar="$source_root/Python-$version.tgz"
source_sha="9448b34d16f8e3db0964ac3ed9fb283197747543c2c021f283ffd2c8b7287357"
if [[ ! -s "$source_tar" ]]; then
  curl --fail --location --retry 3 --connect-timeout 15 --max-time 300 \
    "https://www.python.org/ftp/python/$version/Python-$version.tgz" -o "$source_tar.tmp"
  mv "$source_tar.tmp" "$source_tar"
fi
echo "$source_sha  $source_tar" | sha256sum --check --status || {
  echo "Official CPython source checksum mismatch: $source_tar" >&2; exit 4;
}

ffi_deb="$deps_root/packages/libffi-dev.deb"
bz2_deb="$deps_root/packages/libbz2-dev.deb"
mkdir -p "$deps_root/packages" "$deps_root/extracted/usr/include" "$deps_root/pkgconfig"
if [[ ! -s "$ffi_deb" ]]; then
  curl --fail --location --retry 2 \
    https://mirrors.tuna.tsinghua.edu.cn/ubuntu/pool/main/libf/libffi/libffi-dev_3.2.1-8_amd64.deb \
    -o "$ffi_deb"
fi
echo "ddf07b70dbef7858e3c0df764d3ee12bef12f1badcd947d4614d6567c7026969  $ffi_deb" | sha256sum --check --status || {
  echo "libffi-dev package checksum mismatch" >&2; exit 4;
}
if [[ ! -s "$bz2_deb" ]]; then
  curl --fail --location --retry 2 \
    https://mirrors.tuna.tsinghua.edu.cn/ubuntu/pool/main/b/bzip2/libbz2-dev_1.0.6-8.1ubuntu0.2_amd64.deb \
    -o "$bz2_deb"
fi
echo "88b417965e7a4424f1d06322b65af355c52c4065a0c2a33560ac014e3b323a63  $bz2_deb" | sha256sum --check --status || {
  echo "libbz2-dev package checksum mismatch" >&2; exit 4;
}
dpkg-deb -x "$ffi_deb" "$deps_root/extracted"
dpkg-deb -x "$bz2_deb" "$deps_root/extracted"

cat > "$deps_root/pkgconfig/libffi.pc" <<EOF
prefix=$deps_root/extracted/usr
libdir=\${prefix}/lib/x86_64-linux-gnu
includedir=\${prefix}/include/x86_64-linux-gnu
Name: libffi
Description: Foreign Function Interface library
Version: 3.2.1
Libs: -L\${libdir} -lffi
Cflags: -I\${includedir}
EOF

# Keep the runtime libraries from the oldest-glibc node beside CPython. Newer
# nodes can load these backward-compatible libraries from the shared NAS path.
for library in \
  /usr/lib/x86_64-linux-gnu/libssl.so.1.1 \
  /usr/lib/x86_64-linux-gnu/libcrypto.so.1.1 \
  /usr/lib/x86_64-linux-gnu/libffi.so.6 \
  /usr/lib/x86_64-linux-gnu/libsqlite3.so.0 \
  /lib/x86_64-linux-gnu/libbz2.so.1.0 \
  /lib/x86_64-linux-gnu/liblzma.so.5 \
  /lib/x86_64-linux-gnu/libz.so.1; do
  [[ -e "$library" ]] || { echo "Required runtime library is missing: $library" >&2; exit 5; }
  cp -Lf "$library" "$prefix/lib/$(basename "$library")"
done

build_real="$(realpath -m -- "$build_root")"
[[ "$build_real" == "$environment/build/cpython-$version" ]] || {
  echo "Refusing to build outside the designated NAS source directory: $build_real" >&2; exit 2;
}
if [[ -f "$build_root/Makefile" ]]; then
  make -C "$build_root" distclean
fi
tar -xzf "$source_tar" -C "$build_root" --strip-components=1
cd "$build_root"
export PKG_CONFIG_PATH="$deps_root/pkgconfig"
export CPPFLAGS="-I$deps_root/extracted/usr/include -I$deps_root/extracted/usr/include/x86_64-linux-gnu"
export LDFLAGS="-L$deps_root/extracted/usr/lib/x86_64-linux-gnu -L$prefix/lib -Wl,-rpath,$prefix/lib"
./configure --prefix="$prefix" --enable-shared --with-system-ffi \
  --with-openssl=/usr --with-openssl-rpath="$prefix/lib" --with-ensurepip=install
make -j"${IVIF_BUILD_JOBS:-4}"
make install
ln -sfn python3.10 "$prefix/bin/python3"
ln -sfn python3.10 "$prefix/bin/python"

legacy_site="$root/.environment/venv/lib/python3.10/site-packages"
[[ -d "$legacy_site" ]] || { echo "Existing shared model packages are missing: $legacy_site" >&2; exit 6; }
legacy_real="$(realpath -e -- "$legacy_site")"
case "$legacy_real/" in
  "$root/.environment/"*) ;;
  *) echo "Model package source escaped the project environment: $legacy_real" >&2; exit 6 ;;
esac
[[ ! -e "$package_root" ]] || { echo "Refusing to replace existing package tree: $package_root" >&2; exit 6; }
mkdir -p "$portable_site" "$package_root"
cp -al "$legacy_real/." "$package_root/"
find "$package_root" -mindepth 1 -maxdepth 1 -type f -name '*.pth' -delete
printf '%s\n' "$package_root" > "$portable_site/ivif-packages.pth"
touch "$package_root/.ivif-complete"

for entry in waitress-serve supervisord supervisorctl; do
  cat > "$prefix/bin/$entry" <<EOF
#!/usr/bin/env bash
set -euo pipefail
runtime_bin=\$(cd -- "\$(dirname -- "\$0")" && pwd)
exec "\$runtime_bin/python3.10" -c 'import sys; from importlib.metadata import entry_points; name=sys.argv.pop(1); ep=next(item for item in entry_points(group="console_scripts") if item.name == name); sys.argv[0]=name; ep.load()()' "$entry" "\$@"
EOF
  chmod 700 "$prefix/bin/$entry"
done

IVIF_REMOTE_ROOT="$root" IVIF_BACKEND_SOURCE="$backend" bash "$backend/scripts/build_shared_sqlite.sh"
validate_runtime
