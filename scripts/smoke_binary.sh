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
# macOS temp dirs sit behind a symlink (/var -> /private/var); use the real path so
# the program and git agree on where the project is.
tmp=$(cd "$tmp" && pwd -P)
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
# Failures of the program are reported with its own output: with --json the error is
# on stdout, which would otherwise be thrown away.
step() {
	label=$1
	shift
	out=$(run "$@" 2>&1) || {
		printf '%s\n' "$out" >&2
		die "$label failed"
	}
	printf '%s' "$out"
}
step init init "$tmp/project/loopspec" --json >/dev/null
step "fragment list" fragment list --home "$tmp/project/loopspec" --json | grep -q '"requirements"' ||
	die "the bundled fragments are missing"
step "change new" change new smoke --home "$tmp/project/loopspec" --json >/dev/null
printf 'smoke test passed: %s\n' "$expected"
