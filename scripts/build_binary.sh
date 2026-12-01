#!/bin/sh
# Build the standalone (PyInstaller onedir) release asset for THIS platform:
#
#   LOOPSPEC_BUILD_VERSION=1.2.0 sh scripts/build_binary.sh
#
# prints the path of dist/loopspec-<version>-<platform>.tar.gz. The version is
# required (an untagged tree must never produce a releasable-looking asset) and
# dist/loopspec-<version>-py3-none-any.whl must already exist (`make build`): the
# binary is built from exactly that wheel, so it carries the released code, the
# bundled builtin/ resources and the package metadata `loopspec version` reads.
# It is then smoke-tested from a clean environment before it is allowed out.

set -eu

die() {
	printf 'error: %s\n' "$*" >&2
	exit 1
}

version=${LOOPSPEC_BUILD_VERSION:-}
[ -n "$version" ] || die "LOOPSPEC_BUILD_VERSION is required (the version the tag publishes)"
printf '%s' "$version" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+(b0)?$' ||
	die "not a release version: '$version'"

root=$(cd "$(dirname "$0")/.." && pwd)
wheel="$root/dist/loopspec-$version-py3-none-any.whl"
[ -f "$wheel" ] || die "missing $wheel -- run 'make build' with LOOPSPEC_BUILD_VERSION=$version first"

platform=$(cd "$root" && uv run --no-project --with "$wheel" python -c \
	'from loopspec.binary_install import platform_tag; print(platform_tag() or "")')
[ -n "$platform" ] || die "no standalone build is defined for this platform"

work="$root/build/binary"
rm -rf "$work"
mkdir -p "$work"
uv venv --quiet "$work/venv"
uv pip install --quiet --python "$work/venv/bin/python" "$wheel" 'pyinstaller>=6.10,<7'

"$work/venv/bin/pyinstaller" --noconfirm --clean --onedir --name loopspec \
	--collect-data loopspec --collect-submodules loopspec --copy-metadata loopspec \
	--distpath "$work/dist" --workpath "$work/pyinstaller" --specpath "$work" \
	"$root/scripts/binary_entry.py" >"$work/pyinstaller.log" 2>&1 ||
	{ tail -n 40 "$work/pyinstaller.log" >&2; die "PyInstaller failed"; }

sh "$root/scripts/smoke_binary.sh" "$work/dist/loopspec/loopspec" "$version"

asset="$root/dist/loopspec-$version-$platform.tar.gz"
tar -czf "$asset" -C "$work/dist" loopspec
printf '%s\n' "$asset"
