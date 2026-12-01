"""Tests for install.sh.

The integrity check is the one control in the installer that must never fail
open, so it is exercised against fixtures rather than reviewed by eye. The
script's shell functions are loaded by stripping the trailing `main "$@"` call,
which is the only line with a side effect.
"""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

INSTALL_SH = Path(__file__).resolve().parent.parent / "install.sh"
WHEEL = "loopspec-0.1.0-py3-none-any.whl"
# sha256 of b"wheel bytes\n", so the fixtures have a checksum that can pass.
WHEEL_BODY = "wheel bytes\n"
WHEEL_SHA = "d0995fbab28019f357bfaa8021396aa90224dafc0b6bda07afeeb2a83097fdd6"


@pytest.fixture(scope="module")
def sourceable(tmp_path_factory) -> Path:
    """install.sh with its final `main "$@"` line removed, so it can be sourced."""
    lines = INSTALL_SH.read_text(encoding="utf-8").splitlines(keepends=True)
    kept = [line for line in lines if line.strip() != 'main "$@"']
    assert len(kept) == len(lines) - 1, 'expected exactly one `main "$@"` call'
    path = tmp_path_factory.mktemp("lib") / "install_lib.sh"
    path.write_text("".join(kept), encoding="utf-8")
    return path


def call(sourceable: Path, workdir: Path, snippet: str) -> subprocess.CompletedProcess[str]:
    script = f'. "{sourceable}"\n{snippet}\n'
    return subprocess.run(
        ["sh", "-c", script],
        cwd=workdir,
        capture_output=True,
        text=True,
        check=False,
    )


def extract(sourceable: Path, workdir: Path, checksums: str) -> subprocess.CompletedProcess[str]:
    (workdir / "checksums.txt").write_text(checksums, encoding="utf-8")
    return call(
        sourceable,
        workdir,
        f'extract_checksum_line checksums.txt "{WHEEL}" wheel.sha256',
    )


def test_exact_entry_is_extracted(sourceable: Path, tmp_path: Path):
    result = extract(
        sourceable,
        tmp_path,
        f"{WHEEL_SHA}  {WHEEL}\ndeadbeef  loopspec-0.1.0.tar.gz\n",
    )
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "wheel.sha256").read_text().strip() == f"{WHEEL_SHA}  {WHEEL}"


def test_missing_entry_fails(sourceable: Path, tmp_path: Path):
    result = extract(sourceable, tmp_path, "deadbeef  loopspec-0.1.0.tar.gz\n")
    assert result.returncode != 0
    assert "no checksum entry" in result.stderr


def test_empty_checksums_file_fails(sourceable: Path, tmp_path: Path):
    result = extract(sourceable, tmp_path, "")
    assert result.returncode != 0
    assert "no checksum entry" in result.stderr


def test_html_error_page_fails(sourceable: Path, tmp_path: Path):
    result = extract(sourceable, tmp_path, "<html><body>404: Not Found</body></html>\n")
    assert result.returncode != 0
    assert "no checksum entry" in result.stderr


def test_duplicate_entries_fail(sourceable: Path, tmp_path: Path):
    result = extract(
        sourceable,
        tmp_path,
        f"{WHEEL_SHA}  {WHEEL}\ncafebabe  {WHEEL}\n",
    )
    assert result.returncode != 0
    assert "ambiguous" in result.stderr


def test_similar_version_is_not_matched(sourceable: Path, tmp_path: Path):
    """0.1.0 must not match 0.1.0.post1 -- the comparison is exact, not substring."""
    result = extract(
        sourceable,
        tmp_path,
        f"{WHEEL_SHA}  loopspec-0.1.0.post1-py3-none-any.whl\n",
    )
    assert result.returncode != 0
    assert "no checksum entry" in result.stderr


def test_binary_mode_marker_is_tolerated(sourceable: Path, tmp_path: Path):
    """`sha256sum -b` writes `*name`; the marker is not part of the filename."""
    result = extract(sourceable, tmp_path, f"{WHEEL_SHA} *{WHEEL}\n")
    assert result.returncode == 0, result.stderr


@pytest.mark.skipif(
    shutil.which("sha256sum") is None and shutil.which("shasum") is None,
    reason="needs sha256sum or shasum",
)
def test_verify_checksum_accepts_matching_wheel(sourceable: Path, tmp_path: Path):
    (tmp_path / WHEEL).write_text(WHEEL_BODY, encoding="utf-8")
    (tmp_path / "wheel.sha256").write_text(f"{WHEEL_SHA}  {WHEEL}\n", encoding="utf-8")
    result = call(sourceable, tmp_path, f'verify_checksum "{tmp_path}"')
    assert result.returncode == 0, result.stderr


@pytest.mark.skipif(
    shutil.which("sha256sum") is None and shutil.which("shasum") is None,
    reason="needs sha256sum or shasum",
)
def test_verify_checksum_rejects_tampered_wheel(sourceable: Path, tmp_path: Path):
    (tmp_path / WHEEL).write_text("tampered\n", encoding="utf-8")
    (tmp_path / "wheel.sha256").write_text(f"{WHEEL_SHA}  {WHEEL}\n", encoding="utf-8")
    result = call(sourceable, tmp_path, f'verify_checksum "{tmp_path}"')
    assert result.returncode != 0
    assert "checksum verification failed" in result.stderr


@pytest.mark.parametrize(
    "version",
    ["0.1.0", "1.2.3", "1.0.0rc1", "0.9.0.post1", "2.0.0b2"],
)
def test_valid_versions_accepted(sourceable: Path, tmp_path: Path, version: str):
    result = call(sourceable, tmp_path, f'validate_version "{version}"')
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    "version",
    [
        "0.1",
        "v0.1.0",
        "0.1.0-my-branch",
        "../../etc/passwd",
        "0.1.0; touch pwned",
        "0.1.0$(touch pwned)",
        "",
    ],
)
def test_invalid_versions_rejected(sourceable: Path, tmp_path: Path, version: str):
    result = call(sourceable, tmp_path, f"validate_version '{version}'")
    assert result.returncode != 0
    assert not (tmp_path / "pwned").exists()


# validate_version is the parse gate (what may come out of checksums.txt);
# require_stable is the install gate on top of it: X.Y.Z only.


@pytest.mark.parametrize("version", ["0.1.0", "1.2.0", "1.2.3", "10.20.30"])
def test_stable_versions_are_installable(sourceable: Path, tmp_path: Path, version: str):
    result = call(sourceable, tmp_path, f'require_stable "{version}"')
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    "version",
    ["1.1.4-beta", "1.1.4b0", "1.0.0rc1", "0.9.0.post1", "2.0.0b2", "2.0.0-dev1", "1.2", ""],
)
def test_non_stable_versions_are_not_installable(sourceable: Path, tmp_path: Path, version: str):
    result = call(sourceable, tmp_path, f"require_stable '{version}'")
    assert result.returncode != 0
    assert "stable releases only" in result.stderr
    assert "loopspec update --beta" in result.stderr


def code_lines() -> list[str]:
    """Executable lines only -- the prose in comments mentions what is avoided."""
    return [
        line
        for line in INSTALL_SH.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]


def test_script_has_no_privilege_escalation_or_eval():
    code = "\n".join(code_lines())
    for forbidden in ("sudo", "eval", "--ignore-missing"):
        assert forbidden not in code, f"install.sh must not use {forbidden}"


def test_script_offers_no_way_to_skip_verification():
    """The few environment variables the script reads choose a version, a method or a
    directory; none of them can switch the integrity check off."""
    pattern = r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-[^}]*)?\}"
    env_reads = set(re.findall(pattern, "\n".join(code_lines())))
    assert env_reads == {
        "LOOPSPEC_VERSION",
        "LOOPSPEC_INSTALL_METHOD",
        "LOOPSPEC_INSTALL_DIR",
        "LOOPSPEC_BIN_DIR",
    }, env_reads


def test_main_is_called_on_the_last_line():
    """A truncated `curl | sh` must not execute a partial install."""
    lines = [line for line in INSTALL_SH.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert lines[-1] == 'main "$@"'


# --- version resolution -------------------------------------------------
#
# The installer used to read the version from api.github.com, which allows 60
# unauthenticated requests per hour per IP -- shared by everyone behind a NAT,
# so the lookup failed with 403 for reasons unrelated to this repository. It now
# reads `releases/latest/download/checksums.txt`, a constant github.com URL with
# no such cap, and takes the version from the wheel filename inside it.
#
# curl is stubbed rather than called: these assert which URLs the script asks
# for, which is exactly what a real request would hide.

CURL_STUB = """#!/bin/sh
# Record the full argument list, then honour `-o <path>` the way curl would.
printf '%s\\n' "$*" >>"$STUB_LOG"
out=""
prev=""
for arg in "$@"; do
\t[ "$prev" = "-o" ] && out=$arg
\tprev=$arg
done
[ "$STUB_EXIT" -eq 0 ] || exit "$STUB_EXIT"
[ -z "$out" ] || printf '%s' "$STUB_BODY" >"$out"
exit 0
"""

LATEST_CHECKSUMS = f"{WHEEL_SHA}  {WHEEL}\ndeadbeef  loopspec-0.1.0.tar.gz\n"


def resolve(
    sourceable: Path,
    workdir: Path,
    *,
    body: str = LATEST_CHECKSUMS,
    exit_code: int = 0,
    env: dict[str, str] | None = None,
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    """Run `resolve_release` with a stubbed curl; return the result and the URLs asked for."""
    bindir = workdir / "bin"
    bindir.mkdir()
    stub = bindir / "curl"
    stub.write_text(CURL_STUB, encoding="utf-8")
    stub.chmod(0o755)

    log = workdir / "curl.log"
    full_env = {
        "PATH": f"{bindir}:/usr/bin:/bin",
        "STUB_LOG": str(log),
        "STUB_BODY": body,
        "STUB_EXIT": str(exit_code),
        **(env or {}),
    }
    result = subprocess.run(
        ["sh", "-c", f'. "{sourceable}"\nresolve_release "{workdir}"\n'],
        cwd=workdir,
        capture_output=True,
        text=True,
        check=False,
        env=full_env,
    )
    calls = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
    return result, calls


def test_latest_version_comes_from_the_constant_checksums_url(sourceable: Path, tmp_path: Path):
    result, calls = resolve(sourceable, tmp_path)
    assert result.returncode == 0, result.stderr
    assert result.stdout == "0.1.0"
    assert len(calls) == 1
    assert "releases/latest/download/checksums.txt" in calls[0]


def test_version_resolution_never_touches_the_github_api(sourceable: Path, tmp_path: Path):
    """The 403 this replaced came from the API's 60-request hourly cap."""
    _, calls = resolve(sourceable, tmp_path)
    assert not any("api.github.com" in call for call in calls)
    assert "api.github.com" not in "\n".join(code_lines())


def test_pinned_version_reads_that_release_not_the_latest(sourceable: Path, tmp_path: Path):
    result, calls = resolve(sourceable, tmp_path, env={"LOOPSPEC_VERSION": "0.1.0"})
    assert result.returncode == 0, result.stderr
    assert result.stdout == "0.1.0"
    assert len(calls) == 1
    assert "releases/download/v0.1.0/checksums.txt" in calls[0]
    assert "latest" not in calls[0]


def test_pinned_version_is_validated_before_reaching_a_url(sourceable: Path, tmp_path: Path):
    result, calls = resolve(sourceable, tmp_path, env={"LOOPSPEC_VERSION": "0.1.0; rm -rf /"})
    assert result.returncode != 0
    assert "not a valid version" in result.stderr
    assert calls == [], "a rejected version must not produce a request"


@pytest.mark.parametrize("version", ["1.1.4-beta", "1.1.4b0", "1.0.0rc1"])
def test_pinned_beta_is_refused_before_any_request(sourceable: Path, tmp_path: Path, version: str):
    """install.sh installs stable releases only; betas go through the CLI."""
    result, calls = resolve(sourceable, tmp_path, env={"LOOPSPEC_VERSION": version})
    assert result.returncode != 0
    assert "stable releases only" in result.stderr
    assert "loopspec update --beta" in result.stderr
    assert calls == [], "a refused version must not produce a request"


def test_pinned_stable_version_is_accepted(sourceable: Path, tmp_path: Path):
    result, calls = resolve(sourceable, tmp_path, env={"LOOPSPEC_VERSION": "1.2.0"})
    assert result.returncode == 0, result.stderr
    assert result.stdout == "1.2.0"
    assert "releases/download/v1.2.0/checksums.txt" in calls[0]


def test_a_beta_marked_latest_is_not_installed(sourceable: Path, tmp_path: Path):
    """Defensive: CI never marks a beta as latest, but if latest ever points at
    one, the default path must refuse it rather than install it."""
    body = f"{WHEEL_SHA}  loopspec-1.1.4b0-py3-none-any.whl\ndeadbeef  loopspec-1.1.4b0.tar.gz\n"
    result, calls = resolve(sourceable, tmp_path, body=body)
    assert result.returncode != 0
    assert "stable releases only" in result.stderr
    assert len(calls) == 1, "only the latest checksums may be fetched"


def test_binary_mode_marker_does_not_hide_the_version(sourceable: Path, tmp_path: Path):
    result, _ = resolve(sourceable, tmp_path, body=f"{WHEEL_SHA} *{WHEEL}\n")
    assert result.returncode == 0, result.stderr
    assert result.stdout == "0.1.0"


def test_checksums_without_a_wheel_entry_fails(sourceable: Path, tmp_path: Path):
    result, _ = resolve(sourceable, tmp_path, body="deadbeef  loopspec-0.1.0.tar.gz\n")
    assert result.returncode != 0
    assert "no wheel entry" in result.stderr


def test_html_error_page_yields_no_version(sourceable: Path, tmp_path: Path):
    result, _ = resolve(sourceable, tmp_path, body="<html><body>Not Found</body></html>\n")
    assert result.returncode != 0
    assert "no wheel entry" in result.stderr


def test_malformed_version_in_checksums_is_rejected(sourceable: Path, tmp_path: Path):
    """A tampered filename must not become part of a download URL."""
    body = f"{WHEEL_SHA}  loopspec-1.0.3; rm -rf /-py3-none-any.whl\n"
    result, _ = resolve(sourceable, tmp_path, body=body)
    assert result.returncode != 0
    assert "not a valid version" in result.stderr


def test_unreachable_release_points_at_the_pin_escape_hatch(sourceable: Path, tmp_path: Path):
    result, _ = resolve(sourceable, tmp_path, exit_code=22)
    assert result.returncode != 0
    assert "LOOPSPEC_VERSION" in result.stderr


def test_wheel_is_downloaded_from_the_versioned_tag_url():
    """`latest/download` resolves the version; the wheel then comes from the
    immutable tag URL, so a release landing mid-run cannot swap the bytes."""
    code = "\n".join(code_lines())
    assert 'wheel_url="$RELEASES/download/v$version/$wheel_name"' in code


# --- standalone (onedir) install ------------------------------------------------------
#
# The same flow `main` runs, against a fake curl and a PATH that holds only the tools the
# script needs: no python, uv or pipx anywhere, which is the point of the feature.

import hashlib  # noqa: E402
import io  # noqa: E402
import os  # noqa: E402
import tarfile  # noqa: E402

TOOLS = (
    "awk basename cat chmod cp dirname env find grep gzip head ln mkdir mktemp mv printf "
    "readlink rm sed sh sha256sum tar tr uname wc"
).split()


def make_tarball(members: list[tuple[str, bytes | None, dict]]) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        for name, data, extra in members:
            info = tarfile.TarInfo(name)
            info.mode = extra.get("mode", 0o644)
            if "link" in extra:
                info.type, info.linkname = tarfile.SYMTYPE, extra["link"]
                tar.addfile(info)
            elif "type" in extra:
                info.type = extra["type"]
                tar.addfile(info)
            elif data is None:
                info.type = tarfile.DIRTYPE
                tar.addfile(info)
            else:
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def launcher(version: str, *, works: bool = True) -> bytes:
    body = f'echo "{version}"' if works else "exit 7"
    return f"#!/bin/sh\n{body}\n".encode()


GOOD_MEMBERS = "loopspec/loopspec"


class Release:
    """A fake release site: files by basename, served through a stub curl."""

    def __init__(self, root: Path, version: str = "1.2.0", platform: str = "linux-x64") -> None:
        self.root, self.version, self.platform = root, version, platform
        self.site = root / "site"
        self.site.mkdir()
        self.home = root / "home"
        self.home.mkdir()
        self.bindir = root / "bin"
        self.bindir.mkdir()
        for tool in TOOLS:
            found = shutil.which(tool)
            assert found, tool
            (self.bindir / tool).symlink_to(found)
        curl = self.bindir / "curl"
        curl.write_text(
            "#!/bin/sh\n"
            'out=""; url=""; prev=""\n'
            'for a in "$@"; do [ "$prev" = "-o" ] && out=$a; prev=$a;'
            ' case "$a" in https://*) url=$a;; esac; done\n'
            'printf "%s\\n" "$url" >>"$STUB_LOG"\n'
            'src="$SITE/${url##*/}"\n'
            '[ -f "$src" ] || exit 22\n'
            'cp "$src" "$out"\n'
        )
        curl.chmod(0o755)
        self.assets: dict[str, bytes] = {}

    def add(self, name: str, data: bytes, *, listed: bool = True) -> None:
        (self.site / name).write_bytes(data)
        self.assets[name] = data
        if listed:
            self.publish_checksums()

    def publish_checksums(self, extra: str = "") -> None:
        lines = [
            f"{hashlib.sha256(data).hexdigest()}  {name}" for name, data in self.assets.items()
        ]
        (self.site / "checksums.txt").write_text("\n".join(lines) + "\n" + extra)

    def add_standalone(self, members: list | None = None, *, works: bool = True) -> None:
        members = members or [(GOOD_MEMBERS, launcher(self.version, works=works), {"mode": 0o755})]
        self.add(f"loopspec-{self.version}-py3-none-any.whl", b"wheel")
        self.add(f"loopspec-{self.version}-{self.platform}.tar.gz", make_tarball(members))

    def run(self, **env: str) -> subprocess.CompletedProcess[str]:
        full_env = {
            "HOME": str(self.home),
            "PATH": str(self.bindir),
            "SITE": str(self.site),
            "STUB_LOG": str(self.root / "curl.log"),
            "STUB_UNAME_S": "Linux",
            **env,
        }
        return subprocess.run(
            [str(self.bindir / "sh"), str(INSTALL_SH)],
            cwd=self.root,
            capture_output=True,
            text=True,
            check=False,
            env=full_env,
        )

    @property
    def link(self) -> Path:
        return self.home / ".local" / "bin" / "loopspec"

    @property
    def share(self) -> Path:
        return self.home / ".local" / "share" / "loopspec"

    def requested(self) -> list[str]:
        log = self.root / "curl.log"
        return log.read_text().splitlines() if log.exists() else []


@pytest.fixture
def release(tmp_path: Path) -> Release:
    return Release(tmp_path)


def fake_uname(release: Release, system: str, machine: str) -> None:
    stub = release.bindir / "uname"
    stub.unlink()
    stub.write_text(f'#!/bin/sh\ncase "$1" in -s) echo {system};; -m) echo {machine};; esac\n')
    stub.chmod(0o755)


def test_installs_the_standalone_build_without_uv_pipx_or_python(release: Release):
    release.add_standalone()
    result = release.run()
    assert result.returncode == 0, result.stderr
    assert not any(
        shutil.which(tool, path=str(release.bindir)) for tool in ("uv", "pipx", "python3")
    )
    assert release.link.is_symlink()
    assert subprocess.run([str(release.link)], capture_output=True, text=True).stdout == "1.2.0\n"
    assert (release.share / "1.2.0" / "loopspec" / "loopspec").is_file()
    assert "Installed: 1.2.0" in result.stdout


def test_the_asset_comes_from_the_versioned_tag_url_and_the_wheel_is_not_fetched(
    release: Release,
):
    release.add_standalone()
    assert release.run().returncode == 0
    urls = release.requested()
    assert any(
        u.endswith("/releases/download/v1.2.0/loopspec-1.2.0-linux-x64.tar.gz") for u in urls
    )
    assert not any(u.endswith(".whl") for u in urls)


@pytest.mark.parametrize(
    ("system", "machine", "suffix"),
    [
        ("Linux", "x86_64", "linux-x64"),
        ("Linux", "aarch64", "linux-arm64"),
        ("Darwin", "arm64", "macos-arm64"),
        ("Darwin", "x86_64", "macos-x64"),
    ],
)
def test_the_platform_picks_the_asset(release: Release, system: str, machine: str, suffix: str):
    release.platform = suffix
    release.add_standalone()
    fake_uname(release, system, machine)
    assert release.run().returncode == 0
    assert any(u.endswith(f"-{suffix}.tar.gz") for u in release.requested())


@pytest.mark.parametrize(("system", "machine"), [("FreeBSD", "amd64"), ("Linux", "riscv64")])
def test_an_unsupported_platform_falls_back_and_then_needs_uv_or_pipx(
    release: Release, system: str, machine: str
):
    release.add_standalone()
    fake_uname(release, system, machine)
    result = release.run()
    assert result.returncode != 0
    assert "no standalone build" in result.stdout
    assert "need uv or pipx" in result.stderr
    assert not release.link.exists()


def test_a_release_without_the_asset_falls_back(release: Release):
    release.add("loopspec-1.2.0-py3-none-any.whl", b"wheel")
    result = release.run()
    assert "has no standalone build" in result.stdout
    assert "need uv or pipx" in result.stderr


def test_binary_method_is_strict(release: Release):
    release.add("loopspec-1.2.0-py3-none-any.whl", b"wheel")
    result = release.run(LOOPSPEC_INSTALL_METHOD="binary")
    assert result.returncode != 0 and "LOOPSPEC_INSTALL_METHOD=binary" in result.stderr
    assert "need uv or pipx" not in result.stderr


def test_python_method_skips_the_standalone_build(release: Release):
    release.add_standalone()
    result = release.run(LOOPSPEC_INSTALL_METHOD="python")
    assert "need uv or pipx" in result.stderr
    assert not any(u.endswith("linux-x64.tar.gz") for u in release.requested())


def test_an_unknown_method_is_rejected(release: Release):
    release.add_standalone()
    result = release.run(LOOPSPEC_INSTALL_METHOD="magic")
    assert result.returncode != 0 and "must be auto, binary or python" in result.stderr


def test_a_tampered_asset_is_refused_and_nothing_is_installed(release: Release):
    release.add_standalone()
    (release.site / "loopspec-1.2.0-linux-x64.tar.gz").write_bytes(b"swapped after checksums")
    result = release.run()
    assert result.returncode != 0 and "checksum verification failed" in result.stderr
    assert not release.link.exists() and not release.share.exists()


def test_a_missing_checksum_line_is_never_installed_unverified(release: Release):
    release.add_standalone()
    release.add("loopspec-1.2.0-linux-x64.tar.gz", b"x", listed=False)
    release.publish_checksums()
    # the line for it exists now; remove it to simulate a release that lacks it
    listed = (release.site / "checksums.txt").read_text().splitlines()
    (release.site / "checksums.txt").write_text(
        "\n".join(line for line in listed if "linux-x64" not in line) + "\n"
    )
    result = release.run(LOOPSPEC_INSTALL_METHOD="binary")
    assert result.returncode != 0 and not release.link.exists()


@pytest.mark.parametrize(
    "members",
    [
        [("/abs/loopspec", b"x", {})],
        [("loopspec/../evil", b"x", {})],
        [("other/loopspec", b"x", {"mode": 0o755})],
        [(GOOD_MEMBERS, b"#!/bin/sh\n", {"mode": 0o755}), ("loopspec/l", None, {"link": "/etc/x"})],
        [
            (GOOD_MEMBERS, b"#!/bin/sh\n", {"mode": 0o755}),
            ("loopspec/l", None, {"link": "../../x"}),
        ],
        [
            (GOOD_MEMBERS, b"#!/bin/sh\n", {"mode": 0o755}),
            ("loopspec/h", None, {"type": tarfile.LNKTYPE}),
        ],
        [
            (GOOD_MEMBERS, b"#!/bin/sh\n", {"mode": 0o755}),
            ("loopspec/c", None, {"type": tarfile.CHRTYPE}),
        ],
    ],
)
def test_unsafe_archives_are_refused_even_with_a_valid_checksum(release: Release, members: list):
    release.add_standalone(members)
    result = release.run()
    assert result.returncode != 0, result.stdout
    assert not release.link.exists()
    assert not (release.root / "evil").exists()


def test_a_symlink_inside_the_archive_is_fine(release: Release):
    members = [
        (GOOD_MEMBERS, launcher("1.2.0"), {"mode": 0o755}),
        ("loopspec/_internal/libx.so.1", b"x", {}),
        ("loopspec/_internal/libx.so", None, {"link": "libx.so.1"}),
        ("loopspec/_internal/up", None, {"link": "../loopspec"}),
    ]
    release.add_standalone(members)
    assert release.run().returncode == 0


def test_a_build_that_cannot_run_here_falls_back_without_switching(release: Release):
    release.add_standalone(works=False)
    result = release.run()
    assert "does not run on this machine" in result.stdout
    assert "need uv or pipx" in result.stderr
    assert not release.link.exists()
    assert not any(p.name == "1.2.0" for p in release.share.iterdir())


def test_the_link_switches_atomically_and_only_the_previous_version_is_kept(release: Release):
    for version in ("1.0.0", "1.1.0", "1.2.0"):
        release.version = version
        release.assets.clear()
        release.add_standalone()
        assert release.run().returncode == 0
    assert sorted(p.name for p in release.share.iterdir()) == ["1.1.0", "1.2.0"]
    assert "1.2.0" in os.readlink(release.link)
    assert not [p for p in release.link.parent.iterdir() if p.name.startswith(".")]


def test_reinstalling_the_same_version_works(release: Release):
    release.add_standalone()
    assert release.run().returncode == 0
    assert release.run().returncode == 0
    assert subprocess.run([str(release.link)], capture_output=True, text=True).stdout == "1.2.0\n"


def test_custom_directories_are_honoured(release: Release):
    release.add_standalone()
    share, bin_dir = release.root / "s", release.root / "b"
    result = release.run(LOOPSPEC_INSTALL_DIR=str(share), LOOPSPEC_BIN_DIR=str(bin_dir))
    assert result.returncode == 0, result.stderr
    assert (bin_dir / "loopspec").is_symlink() and (share / "1.2.0").is_dir()
    assert not release.link.exists()


def test_an_unwritable_install_dir_is_reported(release: Release):
    if os.geteuid() == 0:
        pytest.skip("root ignores directory permissions")
    release.add_standalone()
    locked = release.root / "locked"
    locked.mkdir()
    locked.chmod(0o500)
    try:
        result = release.run(LOOPSPEC_INSTALL_DIR=str(locked))
    finally:
        locked.chmod(0o700)
    assert result.returncode != 0 and "LOOPSPEC_INSTALL_DIR" in result.stderr + result.stdout


def test_a_path_without_the_bin_dir_gets_a_hint(release: Release):
    release.add_standalone()
    result = release.run()
    assert "is not on your PATH" in result.stdout and 'export PATH="' in result.stdout


def test_another_loopspec_first_on_path_is_flagged(release: Release):
    release.add_standalone()
    old = release.root / "old"
    old.mkdir()
    other = old / "loopspec"
    other.write_text("#!/bin/sh\necho old\n")
    other.chmod(0o755)
    result = release.run(PATH=f"{old}:{release.link.parent}:{release.bindir}")
    assert result.returncode == 0, result.stderr
    assert "comes first on your PATH" in result.stdout and "uv tool uninstall" in result.stdout


def test_a_checksum_failure_in_binary_mode_never_falls_back(release: Release):
    release.add_standalone()
    (release.site / "loopspec-1.2.0-linux-x64.tar.gz").write_bytes(b"bad")
    result = release.run(LOOPSPEC_INSTALL_METHOD="auto")
    assert result.returncode != 0 and "need uv or pipx" not in result.stderr
