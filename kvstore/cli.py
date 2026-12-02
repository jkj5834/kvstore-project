"""Command-line front end: read commands on STDIN, print results on STDOUT.

Output conventions (chosen to match the course's Gradebot tester):

* Writes print ``OK`` or an integer (``1``/``0``, a new length, a counter).
* A missing value prints an empty line.
* Multi-value results (MGET, HGETALL, LRANGE) print one item per line.
* RANGE prints one key per line followed by ``END``.
* Errors print ``ERR <message>`` -- on STDOUT, so the tester sees them.

Every line is flushed immediately because the tester pipes commands in one at
a time and waits for each reply.
"""

from __future__ import annotations

import shlex
import sys
from typing import TextIO

from .database import CommandError, Database


def tokenize(line: str) -> list[str]:
    """Split a command line into tokens, honouring quotes.

    ``RANGE "" c`` -> ``["RANGE", "", "c"]`` and
    ``SET msg "hello world"`` -> ``["SET", "msg", "hello world"]``.
    """
    return shlex.split(line)


def handle_line(db: Database, line: str) -> list[str]:
    """Turn one raw input line into the lines of output to print."""
    try:
        return db.execute(tokenize(line))
    except CommandError as exc:
        return [f"ERR {exc}"]
    except ValueError as exc:  # e.g. an unclosed quote from shlex
        return [f"ERR {exc}"]


def repl(db: Database, stdin: TextIO = sys.stdin, stdout: TextIO = sys.stdout) -> None:
    """Read-eval-print loop. Ends on EXIT or end of input."""
    interactive = stdin.isatty()
    while True:
        if interactive:
            stdout.write("> ")  # only show a prompt to humans, never to pipes
            stdout.flush()
        line = stdin.readline()
        if not line:  # EOF
            break
        line = line.strip()
        if not line:
            continue
        if line.upper() in ("EXIT", "QUIT"):
            break
        for out in handle_line(db, line):
            stdout.write(out + "\n")
        stdout.flush()


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    path = argv[0] if argv else "data.db"  # optional custom path, used by tests
    db = Database(path)
    try:
        repl(db)
    except KeyboardInterrupt:
        pass
    finally:
        db.close()  # graceful shutdown
    return 0
