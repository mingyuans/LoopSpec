"""Standalone installs: the PyInstaller onedir release assets `loopspec update` swaps in.

Layout, shared with install.sh::

    <install_dir>/<version>/loopspec/loopspec   the launcher (next to `_internal/`)
    <link>                                      a symlink to the current launcher

`install_dir` defaults to `~/.local/share/loopspec` and `link` to
`~/.local/bin/loopspec`. An update unpacks the new version beside the running one,
switches the link atomically and keeps only the previous version, so a failure at
any step leaves the install that was working untouched.

The archive is untrusted input even after its checksum matched (the checksum comes
from the same release), so it is unpacked member by member: only regular files,
directories and symlinks that stay inside the tree, with a count and size cap.
"""

from __future__ import annotations

import os
import posixpath
import re
import shutil
import tarfile
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .errors import UpdateInstallFailedError

TOP = "loopspec"
MAX_MEMBERS = 20_000
MAX_UNPACKED_BYTES = 600 * 1024 * 1024
_VERSION_DIR = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+(?:b0)?")

#: (sys.platform-style system, machine) -> the asset's platform suffix.
_SYSTEMS = {"linux": "linux", "darwin": "macos"}
_ARCHES = {"x86_64": "x64", "amd64": "x64", "aarch64": "arm64", "arm64": "arm64"}


def platform_tag(system: str | None = None, machine: str | None = None) -> str | None:
    """`linux-x64`, `linux-arm64`, `macos-arm64` or `macos-x64`; None if unsupported."""

    import platform

    os_name = _SYSTEMS.get((system or platform.system()).lower())
    arch = _ARCHES.get((machine or platform.machine()).lower())
    return f"{os_name}-{arch}" if os_name and arch else None


def asset_name(version: str, platform_suffix: str) -> str:
    """The release asset for one platform; install.sh builds the same name."""

    return f"loopspec-{version}-{platform_suffix}.tar.gz"


@dataclass(frozen=True)
class BinaryLayout:
    install_dir: Path
    link: Path


def _default_link() -> Path:
    return Path.home() / ".local" / "bin" / "loopspec"


def detect_layout(
    executable: str, which: Callable[[str], str | None] = shutil.which
) -> BinaryLayout | None:
    """The layout the running launcher was installed in; None if it is not one of ours."""

    exe = Path(executable).resolve()
    if exe.name != TOP or exe.parent.name != TOP or len(exe.parents) < 4:
        return None
    found = which("loopspec")
    if found:
        candidate = Path(found)
        try:
            if candidate.is_symlink() and candidate.resolve() == exe:
                return BinaryLayout(exe.parents[2], candidate)
        except OSError:
            pass
    return BinaryLayout(exe.parents[2], _default_link())


def _refuse(message: str, fix: str | None = None) -> UpdateInstallFailedError:
    return UpdateInstallFailedError(
        message, fix or "Nothing was changed. Retry, or re-run install.sh."
    )


def _inside(name: str) -> str:
    """Normalized member path, which must be `loopspec` or below it."""

    if name.startswith("/") or "\\" in name:
        raise _refuse(f"unsafe path in the archive: {name!r}")
    clean = posixpath.normpath(name)
    if clean != TOP and not clean.startswith(TOP + "/"):
        raise _refuse(f"unexpected path in the archive: {name!r}")
    return clean


def _unpack(payload: bytes, dest: Path) -> None:
    import io

    try:
        archive = tarfile.open(fileobj=io.BytesIO(payload), mode="r:gz")
    except (tarfile.TarError, OSError, EOFError) as exc:
        raise _refuse(f"the release archive is not a readable tar.gz: {exc}") from None
    total = 0
    with archive:
        members = archive.getmembers()
        if len(members) > MAX_MEMBERS:
            raise _refuse("the release archive has too many entries")
        for member in members:
            clean = _inside(member.name)
            total += max(member.size, 0)
            if total > MAX_UNPACKED_BYTES:
                raise _refuse("the release archive unpacks to more than the size limit")
            target = dest / clean
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
            elif member.isreg():
                target.parent.mkdir(parents=True, exist_ok=True)
                source = archive.extractfile(member)
                assert source is not None
                with source, open(target, "wb") as out:
                    shutil.copyfileobj(source, out)
                os.chmod(target, member.mode & 0o755 | 0o600)
            elif member.issym():
                link = member.linkname
                resolved = posixpath.normpath(posixpath.join(posixpath.dirname(clean), link))
                if link.startswith("/") or not (resolved == TOP or resolved.startswith(TOP + "/")):
                    raise _refuse(f"unsafe symlink in the archive: {member.name!r}")
                target.parent.mkdir(parents=True, exist_ok=True)
                os.symlink(link, target)
            else:
                raise _refuse(f"unsupported entry in the archive: {member.name!r}")
    launcher = dest / TOP / TOP
    if not launcher.is_file() or not os.access(launcher, os.X_OK):
        raise _refuse("the release archive has no loopspec launcher")


def _previous_version(layout: BinaryLayout) -> str | None:
    try:
        target = layout.link.resolve()
        relative = target.relative_to(layout.install_dir.resolve())
    except (OSError, ValueError):
        return None
    return relative.parts[0] if relative.parts else None


def install(payload: bytes, version: str, layout: BinaryLayout) -> None:
    """Unpack `payload` as `version`, switch the link, keep only the previous version."""

    previous = _previous_version(layout)
    dest = layout.install_dir / version
    stage: Path | None = None
    parked: Path | None = None
    created = False
    try:
        try:
            layout.install_dir.mkdir(parents=True, exist_ok=True)
            layout.link.parent.mkdir(parents=True, exist_ok=True)
            stage = Path(tempfile.mkdtemp(prefix=f".{version}.", dir=layout.install_dir))
        except OSError as exc:
            raise _refuse(
                f"cannot write to {layout.install_dir}: {exc.strerror or exc}",
                f"Make {layout.install_dir} writable, or set LOOPSPEC_INSTALL_DIR and re-run "
                "install.sh.",
            ) from None
        _unpack(payload, stage)
        if dest.exists():
            parked = Path(tempfile.mkdtemp(prefix=f".{version}.old.", dir=layout.install_dir))
            os.rename(dest, parked / "old")
        os.rename(stage, dest)
        stage, created = None, True
        launcher = dest / TOP / TOP
        fresh = layout.link.parent / f".loopspec.new.{os.getpid()}"
        try:
            fresh.unlink(missing_ok=True)
            os.symlink(launcher, fresh)
            os.replace(fresh, layout.link)
        except OSError as exc:
            fresh.unlink(missing_ok=True)
            raise _refuse(f"could not switch {layout.link}: {exc.strerror or exc}") from None
    except UpdateInstallFailedError:
        if created:
            shutil.rmtree(dest, ignore_errors=True)
            if parked is not None and (parked / "old").exists():
                os.rename(parked / "old", dest)
        raise
    finally:
        if stage is not None:
            shutil.rmtree(stage, ignore_errors=True)
        if parked is not None:
            shutil.rmtree(parked, ignore_errors=True)
    keep = {version, previous}
    for entry in layout.install_dir.iterdir():
        if _VERSION_DIR.fullmatch(entry.name) and entry.name not in keep:
            shutil.rmtree(entry, ignore_errors=True)
