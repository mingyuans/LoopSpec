"""Standalone (PyInstaller onedir) installs: platform mapping, safe extraction, layout, switch."""

from __future__ import annotations

import io
import os
import tarfile
from pathlib import Path

import pytest

from loopspec import binary_install as bi
from loopspec.errors import UpdateInstallFailedError


def tarball(members: list[tuple[str, bytes | None, dict]] | None = None) -> bytes:
    """A tar.gz shaped like the release asset: `loopspec/loopspec` plus `_internal/`."""
    members = members or [
        ("loopspec/loopspec", b"#!/bin/sh\necho launcher\n", {"mode": 0o755}),
        ("loopspec/_internal/lib.so", b"lib", {}),
    ]
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        for name, data, extra in members:
            info = tarfile.TarInfo(name)
            info.mode = extra.get("mode", 0o644)
            if "link" in extra:
                info.type = tarfile.SYMTYPE
                info.linkname = extra["link"]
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


@pytest.mark.parametrize(
    ("system", "machine", "expected"),
    [
        ("Linux", "x86_64", "linux-x64"),
        ("Linux", "amd64", "linux-x64"),
        ("Linux", "aarch64", "linux-arm64"),
        ("Linux", "arm64", "linux-arm64"),
        ("Darwin", "arm64", "macos-arm64"),
        ("Darwin", "x86_64", "macos-x64"),
        ("Windows", "AMD64", None),
        ("Linux", "riscv64", None),
        ("FreeBSD", "amd64", None),
    ],
)
def test_platform_tag(system: str, machine: str, expected: str | None):
    assert bi.platform_tag(system, machine) == expected


def test_asset_name_is_the_release_contract():
    assert bi.asset_name("1.2.0", "linux-x64") == "loopspec-1.2.0-linux-x64.tar.gz"
    assert bi.asset_name("1.2.0b0", "macos-arm64") == "loopspec-1.2.0b0-macos-arm64.tar.gz"


def test_install_extracts_to_a_version_dir_and_points_the_link_at_it(tmp_path: Path):
    layout = bi.BinaryLayout(tmp_path / "share", tmp_path / "bin" / "loopspec")
    bi.install(tarball(), "1.2.0", layout)
    launcher = layout.install_dir / "1.2.0" / "loopspec" / "loopspec"
    assert launcher.is_file() and os.access(launcher, os.X_OK)
    assert layout.link.is_symlink() and layout.link.resolve() == launcher.resolve()
    assert (
        layout.install_dir / "1.2.0" / "loopspec" / "_internal" / "lib.so"
    ).read_bytes() == b"lib"
    assert not [p for p in layout.install_dir.iterdir() if p.name.startswith(".")]


def test_reinstall_replaces_the_same_version_and_keeps_a_working_link(tmp_path: Path):
    layout = bi.BinaryLayout(tmp_path / "share", tmp_path / "bin" / "loopspec")
    bi.install(tarball(), "1.2.0", layout)
    new = tarball([("loopspec/loopspec", b"#!/bin/sh\necho second\n", {"mode": 0o755})])
    bi.install(new, "1.2.0", layout)
    assert b"second" in layout.link.read_bytes()


def test_the_link_switches_and_only_the_previous_version_is_kept(tmp_path: Path):
    layout = bi.BinaryLayout(tmp_path / "share", tmp_path / "bin" / "loopspec")
    for version in ("1.0.0", "1.1.0", "1.2.0"):
        bi.install(tarball(), version, layout)
    assert sorted(p.name for p in layout.install_dir.iterdir()) == ["1.1.0", "1.2.0"]
    assert "1.2.0" in str(layout.link.resolve())


def test_an_existing_regular_file_at_the_link_is_replaced(tmp_path: Path):
    layout = bi.BinaryLayout(tmp_path / "share", tmp_path / "bin" / "loopspec")
    layout.link.parent.mkdir(parents=True)
    layout.link.write_text("old")
    bi.install(tarball(), "1.2.0", layout)
    assert layout.link.is_symlink()


@pytest.mark.parametrize(
    "members",
    [
        [("/etc/evil", b"x", {})],
        [("loopspec/../../evil", b"x", {})],
        [("loopspec/loopspec", b"x", {}), ("loopspec/l", None, {"link": "/etc/passwd"})],
        [("loopspec/loopspec", b"x", {}), ("loopspec/l", None, {"link": "../../outside"})],
        [("loopspec/loopspec", b"x", {}), ("loopspec/h", None, {"type": tarfile.LNKTYPE})],
        [("loopspec/loopspec", b"x", {}), ("loopspec/d", None, {"type": tarfile.CHRTYPE})],
        [("other/loopspec", b"x", {"mode": 0o755})],
        [("loopspec/readme", b"x", {})],
    ],
)
def test_unsafe_or_wrong_shaped_archives_are_refused_and_leave_nothing(
    tmp_path: Path, members: list
):
    layout = bi.BinaryLayout(tmp_path / "share", tmp_path / "bin" / "loopspec")
    with pytest.raises(UpdateInstallFailedError):
        bi.install(tarball(members), "1.2.0", layout)
    assert not layout.link.exists() and not layout.link.is_symlink()
    assert not (tmp_path / "evil").exists() and not (tmp_path / "outside").exists()
    assert not layout.install_dir.exists() or not any(layout.install_dir.iterdir())


def test_a_symlink_inside_the_archive_is_allowed(tmp_path: Path):
    layout = bi.BinaryLayout(tmp_path / "share", tmp_path / "bin" / "loopspec")
    members = [
        ("loopspec/loopspec", b"#!/bin/sh\n", {"mode": 0o755}),
        ("loopspec/_internal/libx.so.1", b"x", {}),
        ("loopspec/_internal/libx.so", None, {"link": "libx.so.1"}),
    ]
    bi.install(tarball(members), "1.2.0", layout)
    assert (layout.install_dir / "1.2.0/loopspec/_internal/libx.so").read_bytes() == b"x"


def test_oversized_archives_are_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(bi, "MAX_UNPACKED_BYTES", 10)
    layout = bi.BinaryLayout(tmp_path / "share", tmp_path / "bin" / "loopspec")
    with pytest.raises(UpdateInstallFailedError):
        bi.install(tarball(), "1.2.0", layout)


def test_garbage_is_not_an_archive(tmp_path: Path):
    layout = bi.BinaryLayout(tmp_path / "share", tmp_path / "bin" / "loopspec")
    with pytest.raises(UpdateInstallFailedError):
        bi.install(b"not a tarball", "1.2.0", layout)


def test_a_failed_switch_keeps_the_old_install_working(tmp_path: Path, monkeypatch):
    layout = bi.BinaryLayout(tmp_path / "share", tmp_path / "bin" / "loopspec")
    bi.install(tarball(), "1.0.0", layout)
    before = layout.link.resolve()

    def boom(*args, **kwargs):
        raise OSError("disk says no")

    monkeypatch.setattr(bi.os, "replace", boom)
    with pytest.raises(UpdateInstallFailedError):
        bi.install(tarball(), "1.1.0", layout)
    assert layout.link.resolve() == before


def test_an_unwritable_install_dir_gets_an_actionable_error(tmp_path: Path):
    if os.geteuid() == 0:
        pytest.skip("root ignores directory permissions")
    share = tmp_path / "share"
    share.mkdir()
    share.chmod(0o500)
    layout = bi.BinaryLayout(share, tmp_path / "bin" / "loopspec")
    try:
        with pytest.raises(UpdateInstallFailedError) as excinfo:
            bi.install(tarball(), "1.2.0", layout)
    finally:
        share.chmod(0o700)
    assert str(share) in str(excinfo.value)


def test_detect_layout_from_a_frozen_executable(tmp_path: Path):
    layout = bi.BinaryLayout(tmp_path / "share", tmp_path / "bin" / "loopspec")
    bi.install(tarball(), "1.2.0", layout)
    exe = layout.install_dir / "1.2.0" / "loopspec" / "loopspec"
    found = bi.detect_layout(str(exe), which=lambda name: str(layout.link))
    assert found == bi.BinaryLayout(layout.install_dir.resolve(), layout.link)


def test_detect_layout_falls_back_to_the_default_link(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    exe = tmp_path / "share" / "1.2.0" / "loopspec" / "loopspec"
    exe.parent.mkdir(parents=True)
    exe.write_text("x")
    found = bi.detect_layout(str(exe), which=lambda name: None)
    assert found is not None
    assert found.link == tmp_path / "home" / ".local" / "bin" / "loopspec"


def test_detect_layout_refuses_an_executable_outside_the_layout(tmp_path: Path):
    exe = tmp_path / "loopspec"
    exe.write_text("x")
    assert bi.detect_layout(str(exe), which=lambda name: None) is None
