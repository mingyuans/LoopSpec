#!/bin/sh
# Install or update the LoopSpec CLI.
#
#   curl -fsSL https://raw.githubusercontent.com/mingyuans/LoopSpec/main/install.sh | sh
#
# The same command does both: an existing install is overwritten with the target
# version. Set LOOPSPEC_VERSION=1.0.3 to pin a version instead of taking the
# latest release.
#
# By default it installs a standalone build (Python and dependencies included), so
# neither uv nor Python has to be installed:
#   ~/.local/share/loopspec/<version>/loopspec/loopspec   the program
#   ~/.local/bin/loopspec                                 a link to it
# Platforms without a standalone build (and releases that predate them) fall back to
# the Python wheel, installed with uv or pipx. Environment variables:
#   LOOPSPEC_VERSION         pin a stable version
#   LOOPSPEC_INSTALL_METHOD  auto (default) | binary | python
#   LOOPSPEC_INSTALL_DIR     where versions are unpacked (default ~/.local/share/loopspec)
#   LOOPSPEC_BIN_DIR         where the `loopspec` link goes (default ~/.local/bin)
#
# Stable releases (X.Y.Z) only. Betas are opt-in through the installed CLI:
#   loopspec update --beta
#
# Every download is verified against the release's checksums.txt before anything
# is installed, and there is deliberately no way to skip that. Nothing here needs
# sudo and nothing is written outside the install and bin directories above (or your
# uv/pipx tool directory for the wheel).
#
# Everything lives in functions and main is called on the last line, so a
# truncated download can never execute half an install.

set -eu

REPO="mingyuans/LoopSpec"
RELEASES="https://github.com/$REPO/releases"

# The latest release's checksums.txt, at a URL that never changes.
#
# Deliberately not api.github.com: unauthenticated calls there are capped at 60
# per hour per IP -- a budget shared by everyone behind the same NAT -- so this
# lookup used to fail with 403 for reasons that had nothing to do with this
# repository. github.com's own `releases/latest/download/<asset>` path carries
# no such cap, and needs no mutable `latest` tag for anyone to maintain.
#
# It also leaves the install depending on one host instead of two: the wheel
# already comes from github.com, so an API that is reachable when github.com is
# not could never have completed an install anyway.
LATEST_CHECKSUMS_URL="$RELEASES/latest/download/checksums.txt"

VERSION_PATTERN='^[0-9]\{1,\}\.[0-9]\{1,\}\.[0-9]\{1,\}\([._-]\{0,1\}\(a\|b\|rc\|alpha\|beta\|dev\|post\)[0-9]\{1,\}\)\{0,1\}$'

# What this script will install: a stable X.Y.Z, nothing else. VERSION_PATTERN
# above still decides what may be parsed out of checksums.txt; this decides what
# may be installed. A beta's tag (vX.Y.Z-beta) and package version (X.Y.Zb0)
# differ, and installing one has to be a deliberate `loopspec update --beta`.
STABLE_PATTERN='^[0-9]\{1,\}\.[0-9]\{1,\}\.[0-9]\{1,\}$'

INSTALL_METHOD="${LOOPSPEC_INSTALL_METHOD:-auto}"

log() {
	printf '%s\n' "$*"
}

die() {
	printf 'error: %s\n' "$*" >&2
	exit 1
}

# Only ever https, and never downgraded to http by a redirect.
fetch_to() {
	curl -fsSL --proto '=https' --tlsv1.2 -o "$2" "$1"
}

# The gate every externally-supplied version string has to pass before it is
# allowed anywhere near a URL, a filename or a command argument.
validate_version() {
	printf '%s' "$1" | grep -q "$VERSION_PATTERN" || die "not a valid version: '$1'"
}

# Applied after validate_version: the string is known to be a version, this
# only decides whether it is one we install.
require_stable() {
	printf '%s' "$1" | grep -q "$STABLE_PATTERN" ||
		die "install.sh installs stable releases only (X.Y.Z), not '$1'.
  To try a beta run: loopspec update --beta"
}

# checksums.txt lines are "<sha256>  loopspec-<version>-py3-none-any.whl", so
# the file that verifies the download also names the version of it. Lenient
# extraction, strict validation: whatever comes out still has to satisfy
# validate_version before it reaches a URL or a filename.
extract_version_from_checksums() {
	sed -n 's/.*[[:space:]]\**loopspec-\(.*\)-py3-none-any\.whl$/\1/p' "$1" |
		head -n 1
}

# Download checksums.txt and report the version it belongs to.
#
# Two ways in, differing only in where that file comes from:
#
#   pinned -- LOOPSPEC_VERSION is set, so the version is known up front and the
#             file is fetched from that release's immutable tag URL.
#   latest -- no version known, so the file is fetched from the constant
#             `releases/latest/download/` URL and the version is read out of it.
#
# The latest path costs one request rather than two, and the version and the
# checksum then come from the same file, so they cannot describe different
# releases. The wheel itself is downloaded from the versioned tag URL either
# way, which pins the bytes we verify to the bytes we install even if a new
# release lands mid-run.
resolve_release() {
	tmp=$1

	if [ -n "${LOOPSPEC_VERSION:-}" ]; then
		# X.Y.Z-beta is a beta's tag spelling, which the parse gate would only
		# call invalid; it gets the stable-only message and the pointer instead.
		case "$LOOPSPEC_VERSION" in
		*-beta) require_stable "$LOOPSPEC_VERSION" ;;
		esac
		validate_version "$LOOPSPEC_VERSION"
		require_stable "$LOOPSPEC_VERSION"
		url="$RELEASES/download/v$LOOPSPEC_VERSION/checksums.txt"
		fetch_to "$url" "$tmp/checksums.txt" ||
			die "could not download $url
  Check that release v$LOOPSPEC_VERSION exists."
		printf '%s' "$LOOPSPEC_VERSION"
		return
	fi

	fetch_to "$LATEST_CHECKSUMS_URL" "$tmp/checksums.txt" ||
		die "could not reach the latest release ($LATEST_CHECKSUMS_URL).
  If the network is fine, the repository may have no releases yet.
  Pin a version to skip this lookup:
    curl -fsSL <this script's url> | LOOPSPEC_VERSION=1.0.3 sh"

	version=$(extract_version_from_checksums "$tmp/checksums.txt")
	[ -n "$version" ] ||
		die "no wheel entry in checksums.txt from $LATEST_CHECKSUMS_URL"
	validate_version "$version"
	# Defensive: CI never marks a beta as latest, but if one ever is, this
	# refuses to install it rather than pushing a beta onto every new user.
	require_stable "$version"
	printf '%s' "$version"
}

# Locate the wheel's line in checksums.txt by exact basename match.
#
# A substring match would let 0.1.0 hit 0.1.0.post1, and "no line found" must
# count as a verification failure rather than a pass -- hence the explicit
# "exactly one line" assertion. --ignore-missing is not an option: macOS shasum
# does not have it, and implementations disagree on what "zero files checked"
# means.
extract_checksum_line() {
	checksums_file=$1
	entry_name=$2
	output=$3

	awk -v want="$entry_name" '
		{
			name = $2
			sub(/^\*/, "", name)       # sha256sum binary-mode marker
			if (name == want) print
		}
	' "$checksums_file" >"$output"

	matches=$(wc -l <"$output" | tr -d ' ')
	if [ "$matches" -eq 0 ]; then
		die "no checksum entry for $entry_name in checksums.txt -- refusing to install unverified"
	fi
	if [ "$matches" -gt 1 ]; then
		die "$matches checksum entries for $entry_name -- ambiguous, refusing to install"
	fi
}

verify_checksum() {
	workdir=$1
	sumfile=${2:-wheel.sha256}
	if command -v sha256sum >/dev/null 2>&1; then
		(cd "$workdir" && sha256sum -c "$sumfile" >/dev/null) ||
			die "checksum verification failed -- the downloaded wheel does not match the release"
	elif command -v shasum >/dev/null 2>&1; then
		(cd "$workdir" && shasum -a 256 -c "$sumfile" >/dev/null) ||
			die "checksum verification failed -- the downloaded wheel does not match the release"
	else
		die "no sha256 tool found (need sha256sum or shasum) -- refusing to install unverified"
	fi
}

# The platform suffix of the standalone asset (linux-x64, linux-arm64, macos-arm64,
# macos-x64), or a failure when this machine has no standalone build. The Linux
# builds link against glibc, so musl systems (Alpine) are reported as unsupported.
detect_platform() {
	os=$(uname -s 2>/dev/null || true)
	arch=$(uname -m 2>/dev/null || true)
	case "$os" in
	Linux)
		os=linux
		if [ -e /lib/ld-musl-x86_64.so.1 ] || [ -e /lib/ld-musl-aarch64.so.1 ]; then
			return 1
		fi
		;;
	Darwin) os=macos ;;
	*) return 1 ;;
	esac
	case "$arch" in
	x86_64 | amd64) arch=x64 ;;
	aarch64 | arm64) arch=arm64 ;;
	*) return 1 ;;
	esac
	printf '%s-%s' "$os" "$arch"
}

# Whether checksums.txt lists exactly this asset (releases that predate the
# standalone builds do not).
has_checksum_entry() {
	awk -v want="$2" '
		{
			name = $2
			sub(/^\*/, "", name)
			if (name == want) found = 1
		}
		END { exit !found }
	' "$1"
}

# The archive is untrusted even after its checksum matched, so it is inspected
# before anything is unpacked: every path stays below loopspec/, and only regular
# files, directories and symlinks are allowed.
check_archive() {
	archive=$1
	tar -tzf "$archive" 2>/dev/null | awk '
		{
			if (substr($0, 1, 1) == "/") bad = 1
			n = split($0, parts, "/")
			if (parts[1] != "loopspec") bad = 1
			for (i = 1; i <= n; i++) if (parts[i] == "..") bad = 1
		}
		END { exit bad }
	' || return 1
	tar -tvzf "$archive" 2>/dev/null | awk '
		{
			kind = substr($1, 1, 1)
			if (kind != "-" && kind != "d" && kind != "l") bad = 1
		}
		END { exit bad }
	'
}

# Every symlink in the unpacked tree must stay inside loopspec/: not absolute, and
# never climbing above the top directory.
check_symlinks() {
	stage=$1
	find "$stage" -type l | while IFS= read -r link; do
		printf '%s\t%s\n' "${link#"$stage"/}" "$(readlink "$link")"
	done | awk -F'\t' '
		{
			n = split($1, here, "/")
			depth = n - 1
			if (substr($2, 1, 1) == "/") bad = 1
			m = split($2, target, "/")
			for (i = 1; i <= m; i++) {
				if (target[i] == "..") {
					depth--
					if (depth < 1) bad = 1
				} else if (target[i] != "." && target[i] != "") {
					depth++
				}
			}
		}
		END { exit bad }
	'
}

# The version directory the bin link currently points into, empty if none.
current_version() {
	target=$(readlink "$2/loopspec" 2>/dev/null || true)
	case "$target" in
	"$1"/*)
		rest=${target#"$1"/}
		printf '%s' "${rest%%/*}"
		;;
	esac
}

# Unpack the verified tarball as <install_dir>/<version>, check that it runs on this
# machine, switch the bin link atomically and keep only the previous version.
# Returns 2 when the program cannot run here (for example an older glibc), so the
# caller can fall back; nothing is switched in that case.
install_binary() {
	tarball=$1
	version=$2
	install_dir="${LOOPSPEC_INSTALL_DIR:-$HOME/.local/share/loopspec}"
	bin_dir="${LOOPSPEC_BIN_DIR:-$HOME/.local/bin}"

	mkdir -p "$install_dir" "$bin_dir" || die "cannot create $install_dir and $bin_dir"
	check_archive "$tarball" || die "the archive has unexpected contents -- refusing to install"
	stage=$(mktemp -d "$install_dir/.$version.XXXXXX") ||
		die "cannot write to $install_dir (set LOOPSPEC_INSTALL_DIR to a writable directory)"
	tar -xzf "$tarball" -C "$stage" || {
		rm -rf "$stage"
		die "could not unpack $tarball"
	}
	check_symlinks "$stage" || {
		rm -rf "$stage"
		die "the archive has a symlink that leaves its directory -- refusing to install"
	}
	launcher_rel=loopspec/loopspec
	[ -x "$stage/$launcher_rel" ] || {
		rm -rf "$stage"
		die "the archive has no loopspec program"
	}
	if ! "$stage/$launcher_rel" version >/dev/null 2>&1; then
		rm -rf "$stage"
		return 2
	fi

	previous=$(current_version "$install_dir" "$bin_dir")
	dest="$install_dir/$version"
	if [ -e "$dest" ]; then
		mv "$dest" "$stage.old" || {
			rm -rf "$stage"
			die "could not replace $dest"
		}
	fi
	mv "$stage" "$dest" || {
		[ ! -e "$stage.old" ] || mv "$stage.old" "$dest"
		rm -rf "$stage"
		die "could not move the new version into place"
	}
	newlink="$bin_dir/.loopspec.new.$$"
	rm -f "$newlink"
	if ! ln -s "$dest/$launcher_rel" "$newlink" || ! mv -f "$newlink" "$bin_dir/loopspec"; then
		rm -f "$newlink"
		rm -rf "$dest"
		[ ! -e "$stage.old" ] || mv "$stage.old" "$dest"
		die "could not switch $bin_dir/loopspec to the new version"
	fi
	rm -rf "$stage.old"

	for entry in "$install_dir"/*; do
		name=${entry##*/}
		printf '%s' "$name" | grep -q '^[0-9]\{1,\}\.[0-9]\{1,\}\.[0-9]\{1,\}\(b0\)\{0,1\}$' || continue
		[ "$name" = "$version" ] || [ "$name" = "$previous" ] || rm -rf "$entry"
	done
}

# Try the standalone build. Returns 0 when installed, 1 when none is available for
# this machine or release (auto mode then falls back to the wheel). With
# LOOPSPEC_INSTALL_METHOD=binary the same situations are errors. A failed download
# or checksum is always an error, never a reason to try another way in.
install_standalone() {
	tmp=$1
	version=$2

	if ! platform=$(detect_platform); then
		standalone_unavailable "there is no standalone build for $(uname -s) $(uname -m)"
		return 1
	fi
	asset="loopspec-$version-$platform.tar.gz"
	if ! has_checksum_entry "$tmp/checksums.txt" "$asset"; then
		standalone_unavailable "release v$version has no standalone build ($asset)"
		return 1
	fi
	log "Downloading $asset..."
	fetch_to "$RELEASES/download/v$version/$asset" "$tmp/$asset" ||
		die "could not download $RELEASES/download/v$version/$asset"
	extract_checksum_line "$tmp/checksums.txt" "$asset" "$tmp/asset.sha256"
	verify_checksum "$tmp" asset.sha256
	log "Checksum verified."

	status=0
	install_binary "$tmp/$asset" "$version" || status=$?
	case "$status" in
	0) return 0 ;;
	2)
		standalone_unavailable "the standalone build does not run on this machine"
		return 1
		;;
	*) exit "$status" ;;
	esac
}

standalone_unavailable() {
	if [ "$INSTALL_METHOD" = binary ]; then
		die "$1 (LOOPSPEC_INSTALL_METHOD=binary)"
	fi
	log "$1; installing the Python package with uv or pipx instead."
}

# Installs from the local, already-verified file: letting the installer fetch the
# URL itself would mean the bytes we checked are not the bytes we install.
install_wheel() {
	wheel_path=$1
	if command -v uv >/dev/null 2>&1; then
		log "Installing with uv..."
		uv tool install --force "$wheel_path"
	elif command -v pipx >/dev/null 2>&1; then
		log "Installing with pipx..."
		pipx install --force "$wheel_path"
	else
		die "need uv or pipx to install the Python package, found neither.
  Install uv:
    curl -LsSf https://astral.sh/uv/install.sh | sh
  ...then re-run this script."
	fi
}

# After a standalone install: say what was installed, and flag a PATH that does not
# reach it or an older loopspec (uv or pipx) that comes first.
report_standalone() {
	bin_dir="${LOOPSPEC_BIN_DIR:-$HOME/.local/bin}"
	log "Installed: $("$bin_dir/loopspec" version)"
	found=$(command -v loopspec 2>/dev/null || true)
	if [ -z "$found" ]; then
		log ""
		log "$bin_dir is not on your PATH yet. Add it, then restart your shell:"
		log "  export PATH=\"$bin_dir:\$PATH\""
	elif [ "$found" != "$bin_dir/loopspec" ]; then
		log ""
		log "Note: $found comes first on your PATH and is not this install."
		log "If it came from uv or pipx, remove it: uv tool uninstall loopspec / pipx uninstall loopspec"
	fi
}

report_result() {
	version=$1
	if command -v loopspec >/dev/null 2>&1; then
		log "Installed: $(loopspec version)"
		return 0
	fi
	# The package is installed; only this shell's PATH is stale, so this is a
	# warning rather than a failure.
	log "Installed loopspec $version, but it is not on your PATH yet."
	log ""
	log "  uv:   uv tool update-shell   (then restart your shell)"
	log "  pipx: pipx ensurepath        (then restart your shell)"
	log ""
	log "Or add the tool directory (usually ~/.local/bin) to PATH yourself."
	return 0
}

main() {
	command -v curl >/dev/null 2>&1 || die "curl is required"

	tmp=$(mktemp -d)
	trap 'rm -rf "$tmp"' EXIT INT TERM

	version=$(resolve_release "$tmp")
	wheel_name="loopspec-$version-py3-none-any.whl"
	wheel_url="$RELEASES/download/v$version/$wheel_name"

	case "$INSTALL_METHOD" in
	auto | binary | python) ;;
	*) die "LOOPSPEC_INSTALL_METHOD must be auto, binary or python, not '$INSTALL_METHOD'" ;;
	esac
	if [ "$INSTALL_METHOD" != python ] && install_standalone "$tmp" "$version"; then
		report_standalone
		return 0
	fi

	log "Downloading loopspec $version..."
	fetch_to "$wheel_url" "$tmp/$wheel_name" || die "could not download $wheel_url"

	extract_checksum_line "$tmp/checksums.txt" "$wheel_name" "$tmp/wheel.sha256"
	verify_checksum "$tmp"
	log "Checksum verified."

	install_wheel "$tmp/$wheel_name"
	report_result "$version"
}

main "$@"
