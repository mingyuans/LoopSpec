#!/bin/sh
# Smoke-test a standalone launcher: sh scripts/smoke_binary.sh <launcher> <version>
#
# Runs with a PATH that holds nothing but git, so a launcher that secretly depends on
# Python, uv or pipx fails here rather than on a user's machine.

set -eu

launcher=$1
expected=$2

die() {
	printf 'smoke test failed: %s\n' "$*" >&2
	exit 1
}

[ -x "$launcher" ] || die "$launcher is not executable"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT INT TERM
mkdir "$tmp/home" "$tmp/bin"
ln -s "$(command -v git)" "$tmp/bin/git"
run() {
	env -i HOME="$tmp/home" PATH="$tmp/bin" "$launcher" "$@"
}

[ "$(run version)" = "$expected" ] || die "version is not $expected"
run version --json | grep -q "\"$expected\"" || die "version --json does not report $expected"

git init -q "$tmp/project"
git -C "$tmp/project" config user.email smoke@example.invalid
git -C "$tmp/project" config user.name smoke
run init "$tmp/project/loopspec" --json >/dev/null || die "init failed"
run fragment list --home "$tmp/project/loopspec" --json | grep -q '"requirements"' ||
	die "the bundled fragments are missing"
run change new smoke --home "$tmp/project/loopspec" --json >/dev/null || die "change new failed"
printf 'smoke test passed: %s\n' "$expected"
