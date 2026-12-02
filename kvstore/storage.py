"""Append-only log storage.

Every write is recorded as one line of JSON (a list such as
``["SET", "name", "James"]``) appended to ``data.db``. We never modify or
delete earlier lines. On startup the log is read top to bottom and every
record is re-applied ("replayed") to rebuild the in-memory index.

Transactions are written as a block::

    ["BEGIN"]
    ["SET", "a", "1"]
    ["COMMIT"]

During replay, records inside a block are only applied once the matching
COMMIT line is seen. If the program crashed half-way through writing a block,
there is no COMMIT, so the partial block is ignored -- that is how the
append-only design recovers cleanly after a crash.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterator

Record = list  # e.g. ["SET", "key", "value"]


class AppendOnlyLog:
    def __init__(self, path: str) -> None:
        self.path = path
        # Open in append mode: the OS guarantees writes land at the end of
        # the file, so existing records are never overwritten. Opening also
        # creates the file if it does not exist yet.
        self._fh = open(path, "a", encoding="utf-8")

    def append(self, records: list[Record]) -> None:
        """Durably append one or more records.

        All records are written in a single call and then flushed and
        fsync'd, so they are on disk before we report success to the user.
        """
        if not records:
            return
        payload = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records)
        self._fh.write(payload)
        self._fh.flush()
        os.fsync(self._fh.fileno())

    def replay(self) -> Iterator[Record]:
        """Yield committed records from the log, in the order they were written."""
        pending: list[Record] | None = None  # non-None while inside BEGIN..COMMIT
        with open(self.path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    # A torn/partial line from a crash mid-write: skip it.
                    continue
                if not isinstance(record, list) or not record:
                    continue

                op = record[0]
                if op == "BEGIN":
                    pending = []
                elif op == "COMMIT":
                    if pending is not None:
                        yield from pending
                    pending = None
                elif pending is not None:
                    pending.append(record)
                else:
                    yield record
        # Anything still in `pending` here was never committed: drop it.

    def close(self) -> None:
        self._fh.close()
