"""scripts/build_binary.sh and scripts/smoke_binary.sh: the standalone asset's build and gate."""

from __future__ import annotations

import os
import shutil
import subprocess
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "scripts" / "build_binary.sh"
SMOKE = ROOT / "scripts" / "smoke_binary.sh"


def run(script: Path, *args: str, env: dict[str, str] | None = None, cwd: Path = ROOT):
    return subprocess.run(
        ["sh", str(script), *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
        env={"PATH": os.environ["PATH"], "HOME": os.environ.get("HOME", "/"), **(env or {})},
    )


def test_a_version_is_required():
    result = run(BUILD)
    assert result.returncode != 0 and "LOOPSPEC_BUILD_VERSION is required" in result.stderr


@pytest.mark.parametrize("version", ["0.0.0.dev0", "1.2", "1.2.3-beta", "1.2.3; id", "v1.2.3"])
def test_only_release_versions_are_accepted(version: str):
    result = run(BUILD, env={"LOOPSPEC_BUILD_VERSION": version})
    assert result.returncode != 0 and "not a release version" in result.stderr


def test_the_wheel_must_exist_first():
    result = run(BUILD, env={"LOOPSPEC_BUILD_VERSION": "123.45.67"})
    assert result.returncode != 0 and "make build" in result.stderr


def test_the_binary_is_built_from_the_released_wheel_with_its_data_and_metadata():
    text = BUILD.read_text(encoding="utf-8")
    assert "--onedir" in text
    assert "--collect-data loopspec" in text and "--copy-metadata loopspec" in text
    assert "pyinstaller>=6.10,<7" in text, "the build tool must be bounded"
    assert '"$wheel"' in text, "the binary must be built from dist/'s wheel"
    assert text.index("smoke_binary.sh") < text.index("tar -czf"), "smoke before packaging"


def test_make_build_binary_calls_the_script():
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    assert "build-binary:\n\tsh scripts/build_binary.sh" in makefile


def fake_launcher(tmp_path: Path, *, version: str, works: bool = True) -> Path:
    launcher = tmp_path / "loopspec"
    body = f'''#!/bin/sh
case "$1" in
version)
  if [ "${{2:-}}" = "--json" ]; then echo '{{"version": "{version}"}}'; else echo {version}; fi ;;
init|fragment|change) echo '"requirements"' ;;
esac
'''
    launcher.write_text(body if works else "#!/bin/sh\nexit 3\n")
    launcher.chmod(0o755)
    return launcher


def test_smoke_passes_for_a_launcher_that_behaves(tmp_path: Path):
    launcher = fake_launcher(tmp_path, version="1.2.3")
    result = run(SMOKE, str(launcher), "1.2.3")
    assert result.returncode == 0, result.stderr
    assert "smoke test passed" in result.stdout


def test_smoke_fails_on_a_wrong_version(tmp_path: Path):
    result = run(SMOKE, str(fake_launcher(tmp_path, version="9.9.9")), "1.2.3")
    assert result.returncode != 0 and "version is not 1.2.3" in result.stderr


def test_smoke_fails_on_a_launcher_that_does_not_run(tmp_path: Path):
    result = run(SMOKE, str(fake_launcher(tmp_path, version="1.2.3", works=False)), "1.2.3")
    assert result.returncode != 0


def test_smoke_runs_without_python_on_the_path(tmp_path: Path):
    """The launcher must see a PATH that holds nothing but git."""
    launcher = tmp_path / "loopspec"
    launcher.write_text(
        "#!/bin/sh\n"
        'if [ "$1" = version ]; then\n'
        '  if [ "${2:-}" = --json ]; then echo \'{"version": "1.2.3"}\'; else echo 1.2.3; fi\n'
        "  exit 0\nfi\n"
        'case ":$PATH:" in *python*) exit 9 ;; esac\n'
        'for t in python python3 uv pipx; do command -v "$t" >/dev/null 2>&1 && exit 9; done\n'
        "echo '\"requirements\"'\n"
    )
    launcher.chmod(0o755)
    result = run(SMOKE, str(launcher), "1.2.3")
    assert result.returncode == 0, result.stderr


@pytest.mark.skipif(
    not os.environ.get("LOOPSPEC_BINARY_BUILD"),
    reason="slow: builds a real PyInstaller bundle; set LOOPSPEC_BINARY_BUILD=1 to run it",
)
def test_a_real_build_produces_a_working_asset(tmp_path: Path):
    """The whole path on this machine: wheel, PyInstaller, smoke test, tar.gz."""
    if shutil.which("uv") is None:
        pytest.skip("uv is needed to build")
    version = "123.45.67"
    env = {"LOOPSPEC_BUILD_VERSION": version}
    dist = ROOT / "dist"
    made = subprocess.run(
        ["uv", "build", "--wheel", "--out-dir", str(dist)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, **env},
    )
    assert made.returncode == 0, made.stderr
    try:
        result = run(BUILD, env=env)
        assert result.returncode == 0, result.stderr
        asset = Path(result.stdout.strip().splitlines()[-1])
        assert asset.name.startswith(f"loopspec-{version}-") and asset.name.endswith(".tar.gz")
        with tarfile.open(asset) as tar:
            names = tar.getnames()
        assert "loopspec/loopspec" in names
        assert any(name.startswith("loopspec/_internal/") for name in names)
    finally:
        for leftover in dist.glob(f"loopspec-{version}*"):
            leftover.unlink()
        shutil.rmtree(ROOT / "build" / "binary", ignore_errors=True)


def test_smoke_shows_the_programs_own_error_when_a_step_fails(tmp_path: Path):
    """With --json the error goes to stdout; the smoke test must not swallow it."""
    launcher = tmp_path / "loopspec"
    launcher.write_text(
        "#!/bin/sh\n"
        'if [ "$1" = version ]; then\n'
        '  if [ "${2:-}" = --json ]; then echo \'{"version": "1.2.3"}\'; else echo 1.2.3; fi\n'
        "  exit 0\nfi\n"
        'echo \'{"error": "path_outside_project"}\'\nexit 1\n'
    )
    launcher.chmod(0o755)
    result = run(SMOKE, str(launcher), "1.2.3")
    assert result.returncode != 0
    assert "init failed" in result.stderr and "path_outside_project" in result.stderr
