"""Steps for `loopspec change note`."""

from __future__ import annotations

import hashlib
import shutil
from collections.abc import Callable
from pathlib import Path

from pytest_bdd import given, parsers, then, when

from tests.conftest import CliOutcome, LastCall
from tests.steps.common import outcome_of
from tests.workflow_helpers import CHANGE

RunCli = Callable[..., CliOutcome]
TITLE = "## External conclusions"


def state_file(home: Path) -> Path:
    return home / "changes" / CHANGE / "state.md"


def note_lines(home: Path) -> list[str]:
    lines = state_file(home).read_text().splitlines()
    start = lines.index(TITLE)
    out = []
    for line in lines[start + 1 :]:
        if line.startswith("## "):
            break
        if line.strip() and not line.startswith("<!--"):
            out.append(line)
    return out


def run_note(
    run_cli: RunCli, last_call: LastCall, file_fingerprints: dict[str, str], home: Path,
    *options: str, change: str = CHANGE,
) -> None:  # fmt: skip
    path = state_file(home)
    file_fingerprints["state"] = (
        hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else ""
    )
    last_call.outcome = run_cli("change", "note", "-c", change, *options)


@when(
    parsers.re(
        r'用户记录 know-how，问题为 "(?P<problem>[^"]*)"[，,] ?方案为 "(?P<solution>[^"]*)"'
        r'[，,] ?提供者为 "(?P<by>[^"]*)"'
    )
)
def record_note(run_cli, last_call, file_fingerprints, home, problem, solution, by) -> None:
    run_note(
        run_cli, last_call, file_fingerprints, home,
        *("--problem", problem, "--solution", solution, "--by", by),
    )  # fmt: skip


@when(parsers.parse('用户记录带链接 "{link}" 的 know-how'))
def record_note_with_link(run_cli, last_call, file_fingerprints, home, link: str) -> None:
    run_note(
        run_cli, last_call, file_fingerprints, home,
        *("--problem", "有链接的问题", "--solution", "有链接的方案"),
        *("--by", "李四", "--link", link),
    )  # fmt: skip


@when(parsers.parse('用户向不存在的 Change "{name}" 记录 know-how'))
def record_note_unknown_change(run_cli, last_call, file_fingerprints, home, name: str) -> None:
    run_note(
        run_cli, last_call, file_fingerprints, home,
        *("--problem", "p", "--solution", "s", "--by", "b"), change=name,
    )  # fmt: skip


@when("用户用 state add 写入外部结论小节")
def state_add_external(run_cli: RunCli, last_call: LastCall) -> None:
    last_call.outcome = run_cli(
        "state", "add", "-c", CHANGE, "--section", "external", "--text", "x"
    )


@given(parsers.parse('已记录一条 know-how，问题为 "{problem}"'))
def given_note(run_cli: RunCli, problem: str) -> None:
    outcome = run_cli(
        "change", "note", "-c", CHANGE, "--problem", problem, "--solution", "方案", "--by", "张三"
    )
    assert outcome.code == 0, outcome.data


@given("该 Change 已被移入归档目录")
def archive_the_change(home: Path) -> None:
    target = home / "archive" / "2026-12"
    target.mkdir(parents=True)
    shutil.move(str(home / "changes" / CHANGE), str(target / CHANGE))


@given("Change 状态是缺少外部结论小节的旧模板")
def old_template(home: Path) -> None:
    path = state_file(home)
    text = path.read_text()
    path.write_text(text[: text.index(TITLE)] + text[text.index("## Plan 记录") :])
    assert TITLE not in path.read_text()


@then(parsers.parse('外部结论中有一条记录包含 "{first}" 和 "{second}"'))
def note_contains(home: Path, first: str, second: str) -> None:
    assert any(first in line and second in line for line in note_lines(home))


@then(parsers.parse('该记录的来源标记为 "{tag}"'))
def note_source_tag(last_call: LastCall, tag: str) -> None:
    assert tag in outcome_of(last_call).data["line"]


@then("外部结论中两条记录都在且顺序不变")
def both_notes_in_order(home: Path) -> None:
    lines = note_lines(home)
    assert len(lines) == 2 and "第一版问题" in lines[0] and "更正：第一版问题" in lines[1]


@then("外部结论所在的状态文件没有变化")
def note_state_unchanged(home: Path, file_fingerprints: dict[str, str]) -> None:
    now = hashlib.sha256(state_file(home).read_bytes()).hexdigest()
    assert now == file_fingerprints["state"]


@then("外部结论小节位于 Plan 记录小节之前且含有这条记录")
def section_created_before_engine_section(home: Path) -> None:
    text = state_file(home).read_text()
    assert text.index(TITLE) < text.index("## Plan 记录")
    assert any("旧模板问题" in line for line in note_lines(home))
