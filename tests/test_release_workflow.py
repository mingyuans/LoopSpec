"""Tests for .github/workflows/release.yml.

Two things are checked here:

* the invariants that can be read off the file (permissions, pinned actions, no
  credential persistence, no expression interpolation in shell bodies) -- these
  are the constraints the security review signed off on, and a later edit that
  breaks one of them should fail the build rather than be noticed by chance;
* the shell logic of the release steps, run against fixtures, since it decides
  what gets published.
"""

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

WORKFLOW = Path(__file__).resolve().parent.parent / ".github" / "workflows" / "release.yml"
VERSION_STEP = "Resolve and validate version from tag"
# The two package versions a release can carry: X.Y.Z (tag vX.Y.Z) and X.Y.Zb0
# (tag vX.Y.Z-beta). Mirrors the workflow's tag check.
VERSION_RE = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+(b0)?$")
PUBLISH_STEP = "Publish release"
CHECKSUM_STEP = "Generate checksums"

PINNED_ACTIONS = {
    "actions/checkout": "3d3c42e5aac5ba805825da76410c181273ba90b1",
    "astral-sh/setup-uv": "c771a70e6277c0a99b617c7a806ffedaca235ff9",
    # GitHub's own artifact actions carry the platform builds to the release job.
    "actions/upload-artifact": "cf430e030ddbb5b0abf93d22962f4752f3646cd9",
    "actions/download-artifact": "9000827ccba6bdab643e8b6fd33ac0654aef8333",
}
PLATFORMS = ("linux-x64", "linux-arm64", "macos-arm64", "macos-x64")
# Steps that legitimately hold the token: everything else executes repository or
# third-party code and must not see it.
TOKEN_STEPS = {
    "Require the tagged commit to be on the default branch",
    "Require the release not to exist yet",
    PUBLISH_STEP,
}


@pytest.fixture(scope="module")
def workflow() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def steps(workflow: dict, job: str) -> list[dict]:
    return workflow["jobs"][job]["steps"]


def step_named(workflow: dict, job: str, name: str) -> dict:
    for step in steps(workflow, job):
        if step.get("name") == name:
            return step
    raise AssertionError(f"no step named {name!r} in job {job!r}")


def run_snippet(body: str, cwd: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    # `-e` matches how Actions invokes a `run:` body (`bash -e {0}`), so a step
    # that would abort in CI also aborts here.
    return subprocess.run(
        ["bash", "-e", "-c", body],
        cwd=cwd,
        capture_output=True,
        text=True,
        env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), **env},
        check=False,
    )


# --- file-level invariants -------------------------------------------------


def test_default_permissions_are_read_only(workflow: dict):
    assert workflow["permissions"] == {"contents": "read"}


def test_only_the_release_job_can_write(workflow: dict):
    assert "permissions" not in workflow["jobs"]["verify"]
    assert workflow["jobs"]["release"]["permissions"] == {"contents": "write"}


def test_release_job_runs_only_on_tags(workflow: dict):
    assert workflow["jobs"]["release"]["if"] == "startsWith(github.ref, 'refs/tags/v')"
    assert workflow["jobs"]["release"]["needs"] == ["verify", "build-binary"]


def test_both_trigger_paths_are_declared(workflow: dict):
    # PyYAML parses the bare key `on` as the boolean True.
    push = workflow[True]["push"]
    assert push["branches"] == ["main"]
    assert push["tags"] == ["v[0-9]+.[0-9]+.[0-9]+*"]


def test_actions_are_pinned_to_commit_shas(workflow: dict):
    used = [
        step["uses"] for job in workflow["jobs"] for step in steps(workflow, job) if "uses" in step
    ]
    assert used, "expected at least one action"
    for ref in used:
        action, _, sha = ref.partition("@")
        assert re.fullmatch(r"[0-9a-f]{40}", sha), f"{ref} is not pinned to a commit sha"
        assert PINNED_ACTIONS[action] == sha


def test_checkout_never_persists_credentials(workflow: dict):
    checkouts = [
        step
        for job in workflow["jobs"]
        for step in steps(workflow, job)
        if step.get("uses", "").startswith("actions/checkout@")
    ]
    assert len(checkouts) == 3  # verify, build-binary, release
    for step in checkouts:
        assert step["with"]["persist-credentials"] is False


def test_token_is_scoped_to_the_steps_that_call_gh(workflow: dict):
    assert "env" not in workflow, "the token must not be workflow-level"
    for job in workflow["jobs"]:
        assert "env" not in workflow["jobs"][job], f"the token must not be {job}-level"
    with_token = {
        step.get("name")
        for job in workflow["jobs"]
        for step in steps(workflow, job)
        if "env" in step and "GH_TOKEN" in step["env"]
    }
    assert with_token == TOKEN_STEPS


def test_build_step_has_no_token(workflow: dict):
    """`uv build` runs the build backend, which is third-party code."""
    for job in workflow["jobs"]:
        for step in steps(workflow, job):
            if "uv build" in (step.get("run") or "") or step.get("run") == "make build":
                assert "env" not in step or "GH_TOKEN" not in step["env"]


def test_no_expression_interpolation_inside_run_bodies(workflow: dict):
    """`${{ }}` expands before the shell runs, so an interpolated ref name would
    execute before any validation could reject it."""
    for job in workflow["jobs"]:
        for step in steps(workflow, job):
            body = step.get("run") or ""
            assert "${{" not in body, f"{job}/{step.get('name')} interpolates into its script"


def test_no_third_party_publish_or_artifact_actions(workflow: dict):
    used = [
        step["uses"] for job in workflow["jobs"] for step in steps(workflow, job) if "uses" in step
    ]
    actions = {ref.partition("@")[0] for ref in used}
    assert actions == set(PINNED_ACTIONS)


def test_publisher_and_installer_agree_on_asset_names(workflow: dict):
    """The filenames are the contract between the workflow and install.sh.

    They are built independently on each side, so drift here would only show up
    as a failed download after a release had already gone out.
    """
    install_sh = (WORKFLOW.parent.parent.parent / "install.sh").read_text(encoding="utf-8")
    publish = step_named(workflow, "release", PUBLISH_STEP)["run"]
    # Same template, different variable names for the version on each side.
    assert 'wheel_name="loopspec-$version-py3-none-any.whl"' in install_sh
    assert 'wheel="dist/loopspec-$VERSION-py3-none-any.whl"' in publish
    assert 'sdist="dist/loopspec-$VERSION.tar.gz"' in publish
    assert "checksums.txt" in install_sh and "checksums.txt" in publish


def test_built_artifacts_match_the_contract():
    """What hatchling actually produces, not what we assume it produces.

    Nothing in the tree declares the version any more, so the wheel's own name is
    the reference: what matters is that the sdist agrees with it and that both are
    named the way `install.sh` and the publish step expect.
    """
    repo = WORKFLOW.parent.parent.parent
    dist = repo / "dist"
    if not dist.is_dir():
        pytest.skip("no dist/ -- run `make build` first")
    names = {path.name for path in dist.iterdir()}
    wheels = [
        match.group(1)
        for match in (re.fullmatch(r"loopspec-(.+)-py3-none-any\.whl", name) for name in names)
        if match
    ]
    assert wheels, f"no loopspec wheel in dist/: {sorted(names)}"
    for version in wheels:
        assert VERSION_RE.match(version), f"wheel version {version!r} is not a valid version"
        assert f"loopspec-{version}.tar.gz" in names, "the sdist does not match the wheel"


def test_the_version_is_never_asserted_against_a_declaration(workflow: dict):
    """The tag is the only source. A step that cross-checked it against a value in
    the tree would mean that value exists again, which is what this design removed.
    """
    bodies = "\n".join(
        step.get("run") or "" for job in workflow["jobs"] for step in steps(workflow, job)
    )
    assert "check_version" not in bodies
    assert not (WORKFLOW.parent.parent.parent / "scripts" / "check_version.py").exists()


def test_the_build_reads_the_version_from_the_validated_tag(workflow: dict):
    """The export has to happen in the step that validates the tag: a later step
    could otherwise put an unvalidated value in front of the build backend."""
    assert "LOOPSPEC_BUILD_VERSION=%s\\n" in version_snippet(workflow)
    build_steps = [
        step
        for step in steps(workflow, "release")
        if (step.get("run") or "").strip() == "make build"
    ]
    assert len(build_steps) == 1, "expected exactly one build step in the release job"


def test_assets_are_not_globbed(workflow: dict):
    body = step_named(workflow, "release", PUBLISH_STEP)["run"]
    assert "dist/*" not in body
    assert 'gh release create "$TAG"' in body
    assert "--target" not in body, "the tag already exists; it must not be created"


def test_publish_marks_betas_as_prereleases_that_are_never_latest(workflow: dict):
    """install.sh and `loopspec update` resolve releases/latest/, so a beta that
    became latest would be installed by every user."""
    body = step_named(workflow, "release", PUBLISH_STEP)["run"]
    assert 'flags="--prerelease --latest=false"' in body
    assert 'flags="--latest"' in body
    assert "$flags" in body.partition("gh release create")[2]


# --- the release steps' shell logic ---------------------------------------


def version_snippet(workflow: dict) -> str:
    return step_named(workflow, "release", VERSION_STEP)["run"]


def resolve_tag(workflow: dict, tmp_path: Path, tag: str):
    env_file = tmp_path / "github_env"
    env_file.touch()
    result = run_snippet(
        version_snippet(workflow),
        tmp_path,
        {"GITHUB_REF_NAME": tag, "GITHUB_ENV": str(env_file)},
    )
    return result, env_file


@pytest.mark.parametrize(
    ("tag", "version", "prerelease"),
    [
        ("v0.1.0", "0.1.0", "false"),
        ("v1.2.3", "1.2.3", "false"),
        ("v1.2.0", "1.2.0", "false"),
        ("v10.20.30", "10.20.30", "false"),
        ("v1.1.4-beta", "1.1.4b0", "true"),
        ("v0.0.1-beta", "0.0.1b0", "true"),
    ],
)
def test_valid_tags_resolve_to_a_version(
    workflow: dict, tmp_path: Path, tag: str, version: str, prerelease: str
):
    result, env_file = resolve_tag(workflow, tmp_path, tag)
    assert result.returncode == 0, result.stderr
    written = dict(line.split("=", 1) for line in env_file.read_text().splitlines() if "=" in line)
    # LOOPSPEC_BUILD_VERSION is what the build backend reads, so the tag decides
    # the artifact filenames without anything in the tree declaring a version.
    # A beta's VERSION is the normalized X.Y.Zb0 hatchling names the files after.
    assert written == {
        "TAG": tag,
        "VERSION": version,
        "LOOPSPEC_BUILD_VERSION": version,
        "PRERELEASE": prerelease,
    }
    assert VERSION_RE.match(version)


@pytest.mark.parametrize(
    "tag",
    [
        "v0.2",
        "v0.2.0-my-branch",
        "v1.1.4-beta1",
        "v1.1.4b0",
        "v1.1.4-rc",
        "v1.0.0rc1",
        "v0.9.0.post1",
        "v1.1.4-alpha",
        "v1.1.4-beta-beta",
        "v-beta",
        "v1.2.0.0",
        "1.2.0",
        "1.2.0-beta",
        "vendor-snapshot",
        "v1.0.0$(touch pwned)",
        "v1.0.0; touch pwned",
        "v1.0.0-beta$(touch pwned)",
        "v../../etc/passwd",
        "v1.2.3\nPRERELEASE=false",
        "",
    ],
)
def test_invalid_tags_are_rejected_without_executing_anything(
    workflow: dict, tmp_path: Path, tag: str
):
    result, env_file = resolve_tag(workflow, tmp_path, tag)
    assert result.returncode != 0
    assert "does not name a valid version" in result.stdout + result.stderr
    assert "vX.Y.Z or vX.Y.Z-beta" in result.stdout + result.stderr
    assert env_file.read_text() == "", "a rejected tag must not reach later steps"
    assert not (tmp_path / "pwned").exists(), "the tag name was executed"


@pytest.mark.skipif(shutil.which("make") is None, reason="needs make")
@pytest.mark.parametrize("tag", ["v1.2.0", "v1.1.4-beta"])
def test_the_makefile_maps_tags_like_the_workflow(workflow: dict, tmp_path: Path, tag: str):
    """`make release-dry-run TAG=...` must build what CI would build for that tag.

    `make -n` prints the recipe without running it, so this reads the version the
    dry run would stamp without building anything.
    """
    result, env_file = resolve_tag(workflow, tmp_path, tag)
    assert result.returncode == 0, result.stderr
    written = dict(line.split("=", 1) for line in env_file.read_text().splitlines())

    made = subprocess.run(
        ["make", "-n", "-C", str(WORKFLOW.parent.parent.parent), "release-dry-run", f"TAG={tag}"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert made.returncode == 0, made.stderr
    stamped = re.findall(r'LOOPSPEC_BUILD_VERSION="([^"]*)" uv build', made.stdout)
    assert stamped == [written["VERSION"]], made.stdout


@pytest.mark.skipif(
    shutil.which("sha256sum") is None,
    reason="the step calls sha256sum, which the CI runner has but macOS does not",
)
def test_checksums_use_bare_filenames(workflow: dict, tmp_path: Path):
    """install.sh matches entries by basename, so a `dist/` prefix would break it."""
    dist = tmp_path / "dist"
    dist.mkdir()
    for name in asset_names("0.1.0"):
        (dist / name).write_text(f"{name}\n")
    result = run_snippet(
        step_named(workflow, "release", CHECKSUM_STEP)["run"],
        tmp_path,
        {"VERSION": "0.1.0"},
    )
    assert result.returncode == 0, result.stderr
    names = [line.split()[1] for line in (tmp_path / "checksums.txt").read_text().splitlines()]
    assert names == asset_names("0.1.0")


GH_STUB = """#!/bin/sh
printf '%s\\n' "$@" >"$GH_LOG"
"""


@pytest.mark.parametrize(
    ("prerelease", "expected"),
    [("true", ["--prerelease", "--latest=false"]), ("false", ["--latest"])],
)
def test_publish_passes_the_release_flags_to_gh(
    workflow: dict, tmp_path: Path, prerelease: str, expected: list[str]
):
    """The whole step, with `gh` stubbed to record its argv."""
    version = "1.1.4b0" if prerelease == "true" else "1.2.0"
    tag = "v1.1.4-beta" if prerelease == "true" else "v1.2.0"
    make_assets(tmp_path, version)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    stub = bindir / "gh"
    stub.write_text(GH_STUB, encoding="utf-8")
    stub.chmod(0o755)
    log = tmp_path / "gh.log"

    result = subprocess.run(
        ["bash", "-e", "-c", step_named(workflow, "release", PUBLISH_STEP)["run"]],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        env={
            "PATH": f"{bindir}:{os.environ.get('PATH', '/usr/bin:/bin')}",
            "GH_LOG": str(log),
            "TAG": tag,
            "VERSION": version,
            "PRERELEASE": prerelease,
        },
        check=False,
    )
    assert result.returncode == 0, result.stderr
    argv = log.read_text().splitlines()
    assert argv == [
        "release",
        "create",
        tag,
        f"dist/loopspec-{version}-py3-none-any.whl",
        f"dist/loopspec-{version}.tar.gz",
        *[f"dist/loopspec-{version}-{platform}.tar.gz" for platform in PLATFORMS],
        "checksums.txt",
        "--title",
        tag,
        "--generate-notes",
        *expected,
    ]


@pytest.mark.parametrize("prerelease", ["", "yes", "--latest"])
def test_publish_refuses_an_unknown_prerelease_value(
    workflow: dict, tmp_path: Path, prerelease: str
):
    """No default: falling back to --latest would publish a beta as latest."""
    make_assets(tmp_path, "0.1.0")
    result = run_snippet(
        publish_assets_snippet(workflow),
        tmp_path,
        {"VERSION": "0.1.0", "PRERELEASE": prerelease},
    )
    assert result.returncode != 0
    assert "PRERELEASE must be true or false" in result.stdout + result.stderr
    assert not (tmp_path / "published.txt").exists()


def asset_names(version: str) -> list[str]:
    return [
        f"loopspec-{version}-py3-none-any.whl",
        f"loopspec-{version}.tar.gz",
        *[f"loopspec-{version}-{platform}.tar.gz" for platform in PLATFORMS],
    ]


def make_assets(root: Path, version: str, *, skip: str | None = None) -> None:
    dist = root / "dist"
    dist.mkdir(exist_ok=True)
    for name in asset_names(version):
        if name != skip:
            (dist / name).touch()
    (root / "checksums.txt").touch()


def publish_assets_snippet(workflow: dict) -> str:
    """The publish step's asset checks, with the `gh` call replaced by an echo."""
    body = step_named(workflow, "release", PUBLISH_STEP)["run"]
    head, sep, _ = body.partition("gh release create")
    assert sep, "expected a `gh release create` call"
    return (
        head
        + 'printf "%s\\n" "$wheel" "$sdist" "$linux_x64" "$linux_arm64" "$macos_arm64" '
        + '"$macos_x64" checksums.txt >published.txt\n'
    )


def test_publish_accepts_exactly_the_contracted_assets(workflow: dict, tmp_path: Path):
    make_assets(tmp_path, "0.1.0")
    (tmp_path / "dist" / "unexpected-extra-file.txt").touch()

    result = run_snippet(
        publish_assets_snippet(workflow), tmp_path, {"VERSION": "0.1.0", "PRERELEASE": "false"}
    )
    assert result.returncode == 0, result.stderr
    published = (tmp_path / "published.txt").read_text().split()
    assert published == [
        *[f"dist/{name}" for name in asset_names("0.1.0")],
        "checksums.txt",
    ]
    assert not any("unexpected-extra-file" in p for p in published)


@pytest.mark.parametrize("missing", asset_names("0.1.0"))
def test_publish_fails_when_an_asset_is_missing(workflow: dict, tmp_path: Path, missing: str):
    """Also catches a build whose output does not match the tag's version, or a platform
    whose standalone build never arrived."""
    make_assets(tmp_path, "0.1.0", skip=missing)

    result = run_snippet(
        publish_assets_snippet(workflow), tmp_path, {"VERSION": "0.1.0", "PRERELEASE": "false"}
    )
    assert result.returncode != 0
    assert "missing release asset" in result.stdout + result.stderr
    assert not (tmp_path / "published.txt").exists()


# --- the standalone (onedir) builds --------------------------------------------------


def test_every_supported_platform_has_a_matrix_entry(workflow: dict):
    matrix = workflow["jobs"]["build-binary"]["strategy"]["matrix"]["include"]
    assert [entry["platform"] for entry in matrix] == list(PLATFORMS)
    assert workflow["jobs"]["build-binary"]["strategy"]["fail-fast"] is True
    # glibc: build Linux on the oldest runner image that is still offered.
    runners = {entry["platform"]: entry["runner"] for entry in matrix}
    assert runners["linux-x64"] == "ubuntu-22.04" and runners["linux-arm64"] == "ubuntu-22.04-arm"


def test_platform_names_match_what_the_code_detects():
    from loopspec.binary_install import platform_tag

    detected = {
        platform_tag(system, machine)
        for system, machine in [
            ("Linux", "x86_64"),
            ("Linux", "aarch64"),
            ("Darwin", "arm64"),
            ("Darwin", "x86_64"),
        ]
    }
    assert detected == set(PLATFORMS)


def test_binary_job_runs_only_on_tags_and_the_release_waits_for_it(workflow: dict):
    assert workflow["jobs"]["build-binary"]["if"] == "startsWith(github.ref, 'refs/tags/v')"
    assert workflow["jobs"]["build-binary"]["needs"] == "verify"
    assert workflow["jobs"]["release"]["needs"] == ["verify", "build-binary"]


def test_binary_job_has_no_write_permission_and_no_token(workflow: dict):
    job = workflow["jobs"]["build-binary"]
    assert "permissions" not in job, "the job inherits the read-only default"
    assert not any("GH_TOKEN" in step.get("env", {}) for step in job["steps"])


@pytest.mark.parametrize(("tag", "version"), [("v1.2.0", "1.2.0"), ("v1.1.4-beta", "1.1.4b0")])
def test_binary_job_stamps_the_validated_version(
    workflow: dict, tmp_path: Path, tag: str, version: str
):
    env_file = tmp_path / "env"
    env_file.touch()
    result = run_snippet(
        step_named(workflow, "build-binary", VERSION_STEP)["run"],
        tmp_path,
        {"GITHUB_REF_NAME": tag, "GITHUB_ENV": str(env_file)},
    )
    assert result.returncode == 0, result.stderr
    written = dict(line.split("=", 1) for line in env_file.read_text().splitlines())
    assert written["VERSION"] == version and written["LOOPSPEC_BUILD_VERSION"] == version


@pytest.mark.parametrize("tag", ["v1.2", "v1.2.3-rc", "v1.2.3$(id)", "main"])
def test_binary_job_rejects_invalid_tags(workflow: dict, tmp_path: Path, tag: str):
    env_file = tmp_path / "env"
    env_file.touch()
    result = run_snippet(
        step_named(workflow, "build-binary", VERSION_STEP)["run"],
        tmp_path,
        {"GITHUB_REF_NAME": tag, "GITHUB_ENV": str(env_file)},
    )
    assert result.returncode != 0 and env_file.read_text() == ""


def test_the_asset_name_check_and_upload_use_the_matrix_platform(workflow: dict):
    steps_ = steps(workflow, "build-binary")
    check = step_named(workflow, "build-binary", "Check the asset name")
    assert check["env"]["PLATFORM"] == "${{ matrix.platform }}"
    assert "${{" not in check["run"]
    upload = next(step for step in steps_ if step.get("uses", "").startswith("actions/upload"))
    assert upload["with"]["name"] == "binary-${{ matrix.platform }}"
    assert upload["with"]["if-no-files-found"] == "error"


def test_the_release_job_collects_every_platform_before_checksums(workflow: dict):
    names = [step.get("name") or step.get("uses", "") for step in steps(workflow, "release")]
    download = next(i for i, n in enumerate(names) if n.startswith("actions/download-artifact"))
    assert names.index("Build") < download < names.index(CHECKSUM_STEP)
    step = next(
        s for s in steps(workflow, "release") if s.get("uses", "").startswith("actions/download")
    )
    assert step["with"]["pattern"] == "binary-*" and step["with"]["merge-multiple"] is True


def test_every_push_builds_and_smoke_tests_the_standalone_asset(workflow: dict):
    step = step_named(workflow, "verify", "Build and smoke-test the standalone asset")
    assert step["env"]["LOOPSPEC_BUILD_VERSION"] == "0.0.0"
    assert "make build-binary" in step["run"]


def test_publisher_and_installer_agree_on_the_standalone_asset_names(workflow: dict):
    install_sh = (WORKFLOW.parent.parent.parent / "install.sh").read_text(encoding="utf-8")
    publish = step_named(workflow, "release", PUBLISH_STEP)["run"]
    assert 'asset="loopspec-$version-$platform.tar.gz"' in install_sh
    for platform in PLATFORMS:
        assert f'"dist/loopspec-$VERSION-{platform}.tar.gz"' in publish
