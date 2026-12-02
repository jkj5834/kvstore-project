"""Black-box tests: run main.py as a subprocess and pipe commands in,
exactly like the Gradebot tester does."""

import subprocess
import sys
from pathlib import Path

MAIN = Path(__file__).resolve().parent.parent / "main.py"


def run_cli(commands: list[str], cwd: Path) -> list[str]:
    result = subprocess.run(
        [sys.executable, str(MAIN)],
        input="\n".join(commands) + "\n",
        capture_output=True,
        text=True,
        cwd=cwd,
        timeout=10,
    )
    assert result.stderr == ""
    return result.stdout.splitlines()


def test_creates_data_db(tmp_path):
    run_cli(["SET k v", "EXIT"], tmp_path)
    assert (tmp_path / "data.db").exists()


def test_set_get_roundtrip(tmp_path):
    assert run_cli(["SET k v", "GET k"], tmp_path) == ["OK", "v"]


def test_persists_across_processes(tmp_path):
    run_cli(["SET k persisted", "EXIT"], tmp_path)
    assert run_cli(["GET k"], tmp_path) == ["persisted"]


def test_quoted_and_empty_arguments(tmp_path):
    out = run_cli(['SET msg "hello world"', "GET msg", 'RANGE "" ""'], tmp_path)
    assert out == ["OK", "hello world", "msg", "END"]


def test_error_goes_to_stdout(tmp_path):
    out = run_cli(["NOTACOMMAND"], tmp_path)
    assert out[0].startswith("ERR")


def test_no_prompt_when_piped(tmp_path):
    out = run_cli(["SET k v"], tmp_path)
    assert out == ["OK"]
