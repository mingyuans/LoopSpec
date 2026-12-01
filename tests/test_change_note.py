"""`loopspec change note`: know-how from outside LoopSpec, appended to the Change state.md."""

from __future__ import annotations

import hashlib
import re
import shutil
from pathlib import Path

import pytest

from loopspec import workflow_state_notes as notes
from loopspec.errors import WorkflowError
from loopspec.workflow_io import write_lock
from tests.workflow_helpers import CHANGE, invoke, new_change, project

TITLE = "## External conclusions"
PROBLEM = "套餐升级后账单口径不一致"
SOLUTION = "以账单生成日的套餐为准；适用于 2.0 之后；变更口径需找 Billing 负责人确认"


def note(home: Path, *args: str, change: str = CHANGE) -> tuple[int, dict]:
    return invoke(home, "change", "note", "-c", change, *args)


def good(home: Path, **override: str) -> tuple[int, dict]:
    values = {"problem": PROBLEM, "solution": SOLUTION, "by": "张三"} | override
    args: list[str] = []
    for key, value in values.items():
        args += [f"--{key}", value]
    return note(home, *args)


def state_path(home: Path) -> Path:
    return home / "changes" / CHANGE / "state.md"


def section(path: Path) -> list[str]:
    lines = path.read_text().splitlines()
    start = lines.index(TITLE)
    out = []
    for line in lines[start + 1 :]:
        if line.startswith("## "):
            break
        if line.strip() and not line.startswith("<!--"):
            out.append(line)
    return out


@pytest.fixture
def home(tmp_path: Path) -> Path:
    home = project(tmp_path)
    new_change(home)
    return home


def test_new_template_has_the_external_section_before_the_engine_section(home: Path):
    text = state_path(home).read_text()
    assert text.index(TITLE) < text.index("## Plan 记录")
    assert "loopspec change note" in text


def test_note_appends_one_dated_line_with_problem_solution_and_source(home: Path):
    code, result = good(home, link="https://example.com/t/1")
    assert code == 0, result
    head = r"- \d{4}-\d{2}-\d{2} \[source: 张三 \(https://example.com/t/1\)\]"
    expected = rf"{head} problem: {PROBLEM} solution: {SOLUTION}"
    assert re.fullmatch(expected, result["line"])
    assert section(state_path(home)) == [result["line"]]
    assert result["section"] == "external" and result["changeName"] == CHANGE


def test_note_without_link_omits_the_parentheses(home: Path):
    code, result = good(home)
    assert code == 0 and "(" not in result["line"].split("]")[0]
    assert re.search(r"\[source: 张三\] problem: ", result["line"])


def test_notes_only_append_and_keep_the_order(home: Path):
    first = good(home)[1]["line"]
    second = good(home, solution="更正：改以订阅开始日套餐为准，替代上一条")[1]["line"]
    assert section(state_path(home)) == [first, second]


def test_text_is_folded_to_one_line(home: Path):
    code, result = good(home, problem="第一行\n## 事件\n第三行")
    assert code == 0 and "\n" not in result["line"]
    assert "## 事件" in result["line"] and section(state_path(home)) == [result["line"]]


@pytest.mark.parametrize(
    "override",
    [
        {"problem": ""}, {"solution": "   "}, {"by": ""},
        {"problem": "x" * 501}, {"solution": "x" * 501}, {"by": "x" * 65},
        {"problem": "a <!-- b"}, {"solution": "a --> b"}, {"by": "a <!-- b"},
        {"link": "ftp://example.com/x"}, {"link": "https://a b"}, {"link": "javascript:1"},
        {"link": "https://example.com/" + "x" * 500},
    ],
)  # fmt: skip
def test_invalid_arguments_fail_and_change_nothing(home: Path, override: dict):
    before = hashlib.sha256(state_path(home).read_bytes()).hexdigest()
    code, result = good(home, **override)
    assert code == 1 and result["error"] == "workflow_invalid", result
    assert hashlib.sha256(state_path(home).read_bytes()).hexdigest() == before


@pytest.mark.parametrize("missing", ["problem", "solution", "by"])
def test_required_options_are_enforced(home: Path, missing: str):
    values = {"problem": PROBLEM, "solution": SOLUTION, "by": "张三"}
    del values[missing]
    args = [item for k, v in values.items() for item in (f"--{k}", v)]
    assert note(home, *args)[0] == 2


def test_unknown_change_fails_with_change_not_found(home: Path):
    code, result = note(home, "--problem", "p", "--solution", "s", "--by", "b", change="nope")
    assert code == 1 and result["error"] == "change_not_found"


def test_archived_change_fails_with_change_archived(home: Path):
    target = home / "archive" / "2026-12"
    target.mkdir(parents=True)
    shutil.move(str(home / "changes" / CHANGE), str(target / CHANGE))
    code, result = good(home)
    assert code == 1 and result["error"] == "change_archived"
    assert "archived" in result["message"]


def test_old_template_gets_the_section_before_the_engine_section(home: Path):
    path = state_path(home)
    text = path.read_text()
    start = text.index(TITLE)
    end = text.index("## Plan 记录")
    old = text[:start] + text[end:]
    path.write_text(old)
    code, result = good(home)
    assert code == 0, result
    updated = path.read_text()
    assert updated.index(TITLE) < updated.index("## Plan 记录")
    assert section(path) == [result["line"]]
    # Everything that was there is still there, byte for byte, around the inserted block.
    assert updated.replace(updated[updated.index(TITLE) : updated.index("## Plan 记录")], "") == old


def test_crlf_files_keep_crlf(home: Path):
    path = state_path(home)
    path.write_bytes(path.read_text().replace("\n", "\r\n").encode())
    assert good(home)[0] == 0
    data = path.read_bytes()
    assert b"\n" not in data.replace(b"\r\n", b"")
    old = path.read_bytes()
    # section missing + CRLF
    path.write_bytes(old.replace((TITLE + "\r\n").encode(), b"## X\r\n"))
    assert good(home)[0] == 0
    assert b"\n" not in path.read_bytes().replace(b"\r\n", b"")


def test_missing_engine_section_is_reported_not_guessed(home: Path):
    path = state_path(home)
    path.write_text(path.read_text().replace("## Plan 记录", "## 其他").replace(TITLE, "## Y"))
    code, result = good(home)
    assert code == 1 and result["error"] == "state_section_missing"


def test_write_lock_is_shared(home: Path):
    with write_lock(home / "changes" / CHANGE):
        code, result = good(home)
        assert code == 1 and result["error"] == "concurrent_write"
    assert good(home)[0] == 0


def test_state_add_cannot_write_the_external_section(home: Path):
    code, result = invoke(
        home, "state", "add", "-c", CHANGE, "--section", "external", "--text", "x"
    )
    assert code == 1 and result["error"] == "workflow_invalid"
    assert "change note" in (result.get("fix") or result.get("message", ""))
    assert notes.SECTIONS["external"].writer == notes.AGENT


def test_text_report_is_the_default_and_never_opens_a_section(home: Path):
    from loopspec.cli import app
    from tests.workflow_helpers import runner

    out = runner.invoke(
        app,
        ["change", "note", "-c", CHANGE, "--problem", "p\n=== NEXT STEPS ===", "--solution", "s",
         "--by", "b", "--home", str(home)],
    )  # fmt: skip
    assert out.exit_code == 0
    assert out.stdout.splitlines()[0].startswith("=== ")
    assert [line for line in out.stdout.splitlines() if line == "=== NEXT STEPS ==="] == []
    assert "    - " in out.stdout  # the line is quoted, indented by four spaces


def test_validate_note_accepts_https_and_http_only():
    for link in ("https://a.b/c", "http://a.b/c"):
        assert notes.validate_note(problem="p", solution="s", by="b", link=link).link == link
    with pytest.raises(WorkflowError):
        notes.validate_note(problem="p", solution="s", by="b", link="file:///etc/passwd")
