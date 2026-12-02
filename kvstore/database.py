"""Command semantics for the key-value store.

How a write flows through the system::

    user command  ->  validate  ->  build a log record  ->  _mutate(record)
                                                            |-> _apply(record)  (update memory)
                                                            '-> log.append(...) (persist to disk)

Replaying the log at startup calls the very same ``_apply`` function, so the
state rebuilt from disk is guaranteed to match what the user saw before the
restart. Records are always *deterministic*: e.g. ``EXPIRE k 10`` is logged as
an absolute deadline (``EXPIREAT``), and ``INCR`` as ``INCRBY k 1``.
"""

from __future__ import annotations

import copy
import math
import time
from collections.abc import Callable
from typing import Any

from .index import SortedIndex
from .storage import AppendOnlyLog

STRING, HASH, LIST = "string", "hash", "list"


class CommandError(Exception):
    """A user-facing error. The CLI prints it as ``ERR <message>``."""


class Entry:
    """One value in the database plus its type and optional expiry time."""

    __slots__ = ("kind", "value", "expires_at")

    def __init__(self, kind: str, value: Any, expires_at: float | None = None) -> None:
        self.kind = kind  # "string" | "hash" | "list"
        self.value = value  # str | SortedIndex | list[str]
        self.expires_at = expires_at  # Unix timestamp, or None for "never"


def _parse_int(text: str) -> int:
    try:
        return int(text)
    except ValueError:
        raise CommandError("value is not an integer or out of range") from None


class Database:
    def __init__(self, path: str = "data.db", clock: Callable[[], float] = time.time) -> None:
        self._clock = clock
        self.index = SortedIndex()
        self.log = AppendOnlyLog(path)
        self._txn: list[list[Any]] | None = None  # buffered records while in BEGIN
        self._snapshot: SortedIndex | None = None  # state to restore on ABORT

        # Rebuild in-memory state from the append-only log.
        for record in self.log.replay():
            self._apply(record)

    def close(self) -> None:
        self.log.close()

    # ================================================================== #
    # Write path
    # ================================================================== #
    def _mutate(self, *records: list[Any]) -> Any:
        """Apply records to memory and persist them (or buffer if in a transaction).

        Several records passed together are written as one BEGIN/COMMIT block,
        so a multi-key command like MSET is all-or-nothing on disk.
        Returns the result of applying the last record.
        """
        result = None
        for record in records:
            result = self._apply(record)
        if self._txn is not None:
            self._txn.extend(records)
        elif len(records) == 1:
            self.log.append([records[0]])
        else:
            self.log.append([["BEGIN"], *records, ["COMMIT"]])
        return result

    def _apply(self, record: list[Any]) -> Any:
        """Apply one log record to the in-memory index. Used live and on replay."""
        op, args = record[0], record[1:]

        if op == "SET":
            key, value = args
            self.index.set(key, Entry(STRING, value))  # last write wins
            return None

        if op == "DEL":
            return self.index.delete(args[0])

        if op == "FLUSHDB":
            self.index.clear()
            return None

        if op == "EXPIREAT":
            key, deadline = args
            entry = self.index.get(key)
            if entry is not None:
                entry.expires_at = float(deadline)
            return None

        if op == "INCRBY":
            key, delta = args
            entry = self.index.get(key)
            if entry is None:
                entry = Entry(STRING, "0")
                self.index.set(key, entry)
            entry.value = str(int(entry.value) + int(delta))  # TTL is kept
            return int(entry.value)

        if op == "HSET":
            key, field, value = args
            entry = self.index.get(key)
            if entry is None:
                entry = Entry(HASH, SortedIndex())
                self.index.set(key, entry)
            return entry.value.set(field, value)  # True if the field is new

        if op in ("LPUSH", "RPUSH"):
            key, value = args
            entry = self.index.get(key)
            if entry is None:
                entry = Entry(LIST, [])
                self.index.set(key, entry)
            if op == "LPUSH":
                entry.value.insert(0, value)
            else:
                entry.value.append(value)
            return len(entry.value)

        if op in ("LPOP", "RPOP"):
            key = args[0]
            entry = self.index.get(key)
            if entry is None or not entry.value:
                return None
            value = entry.value.pop(0 if op == "LPOP" else -1)
            if not entry.value:  # an empty list stops existing, like Redis
                self.index.delete(key)
            return value

        raise ValueError(f"unknown log record: {record!r}")

    # ================================================================== #
    # Read helpers
    # ================================================================== #
    def _is_expired(self, entry: Entry) -> bool:
        return entry.expires_at is not None and self._clock() >= entry.expires_at

    def _live(self, key: str) -> Entry | None:
        """Return the entry for ``key`` unless it is missing or expired.

        Expiration is *lazy*: an expired key is only removed when someone
        touches it. The removal is logged as a DEL so that replaying the log
        later reproduces exactly the same state.
        """
        entry = self.index.get(key)
        if entry is None:
            return None
        if self._is_expired(entry):
            self._mutate(["DEL", key])
            return None
        return entry

    def _typed(self, key: str, kind: str) -> Entry | None:
        """Like ``_live`` but raises if the key holds the wrong type of value."""
        entry = self._live(key)
        if entry is not None and entry.kind != kind:
            raise CommandError("WRONGTYPE Operation against a key holding the wrong kind of value")
        return entry

    # ================================================================== #
    # Command dispatch
    # ================================================================== #
    def execute(self, tokens: list[str]) -> list[str]:
        """Run one command (already split into tokens) and return output lines."""
        if not tokens:
            return []
        name, args = tokens[0].upper(), tokens[1:]
        handler = getattr(self, f"cmd_{name.lower()}", None)
        if handler is None:
            raise CommandError(f"unknown command '{tokens[0]}'")
        return handler(args)

    @staticmethod
    def _arity(args: list[str], minimum: int, maximum: int | None = None) -> None:
        if len(args) < minimum or (maximum is not None and len(args) > maximum):
            raise CommandError("wrong number of arguments")

    # ------------------------------------------------------------------ #
    # Basic
    # ------------------------------------------------------------------ #
    def cmd_set(self, args: list[str]) -> list[str]:
        self._arity(args, 2)
        # Allow unquoted multi-word values: SET greeting hello world
        self._mutate(["SET", args[0], " ".join(args[1:])])
        return ["OK"]

    def cmd_get(self, args: list[str]) -> list[str]:
        self._arity(args, 1, 1)
        entry = self._typed(args[0], STRING)
        return [entry.value if entry else ""]  # blank line means "no such key"

    def cmd_del(self, args: list[str]) -> list[str]:
        self._arity(args, 1)
        removed = 0
        for key in args:
            if self._live(key) is not None:
                self._mutate(["DEL", key])
                removed += 1
        return [str(removed)]

    def cmd_exists(self, args: list[str]) -> list[str]:
        self._arity(args, 1)
        return [str(sum(1 for key in args if self._live(key) is not None))]

    # ------------------------------------------------------------------ #
    # Multi-ops
    # ------------------------------------------------------------------ #
    def cmd_mset(self, args: list[str]) -> list[str]:
        if not args or len(args) % 2:
            raise CommandError("wrong number of arguments")
        records = [["SET", args[i], args[i + 1]] for i in range(0, len(args), 2)]
        self._mutate(*records)
        return ["OK"]

    def cmd_mget(self, args: list[str]) -> list[str]:
        self._arity(args, 1)
        out = []
        for key in args:
            entry = self._live(key)
            out.append(entry.value if entry and entry.kind == STRING else "")
        return out

    # ------------------------------------------------------------------ #
    # Expiration
    # ------------------------------------------------------------------ #
    def cmd_expire(self, args: list[str]) -> list[str]:
        self._arity(args, 2, 2)
        seconds = _parse_int(args[1])
        if self._live(args[0]) is None:
            return ["0"]
        self._mutate(["EXPIREAT", args[0], self._clock() + seconds])
        return ["1"]

    def cmd_ttl(self, args: list[str]) -> list[str]:
        self._arity(args, 1, 1)
        entry = self._live(args[0])
        if entry is None:
            return ["-2"]  # key does not exist (or has expired)
        if entry.expires_at is None:
            return ["-1"]  # key exists but never expires
        return [str(math.ceil(entry.expires_at - self._clock()))]

    # ------------------------------------------------------------------ #
    # Range queries
    # ------------------------------------------------------------------ #
    def cmd_range(self, args: list[str]) -> list[str]:
        """RANGE <start> <end>: keys with start <= key <= end, then END.

        An empty string ("") for either bound means unbounded.
        """
        self._arity(args, 2, 2)
        start = args[0] or None
        end = args[1] or None
        out = []
        for key, _ in self.index.range(start, end):
            if self._live(key) is not None:
                out.append(key)
        out.append("END")
        return out

    # ------------------------------------------------------------------ #
    # Transactions
    # ------------------------------------------------------------------ #
    def cmd_begin(self, args: list[str]) -> list[str]:
        self._arity(args, 0, 0)
        if self._txn is not None:
            raise CommandError("transaction already in progress")
        self._snapshot = copy.deepcopy(self.index)
        self._txn = []
        return ["OK"]

    def cmd_commit(self, args: list[str]) -> list[str]:
        self._arity(args, 0, 0)
        if self._txn is None:
            raise CommandError("no transaction in progress")
        if self._txn:
            self.log.append([["BEGIN"], *self._txn, ["COMMIT"]])
        self._txn = None
        self._snapshot = None
        return ["OK"]

    def cmd_abort(self, args: list[str]) -> list[str]:
        self._arity(args, 0, 0)
        if self._txn is None or self._snapshot is None:
            raise CommandError("no transaction in progress")
        self.index = self._snapshot  # throw away everything since BEGIN
        self._txn = None
        self._snapshot = None
        return ["OK"]

    # ------------------------------------------------------------------ #
    # Hashes
    # ------------------------------------------------------------------ #
    def cmd_hset(self, args: list[str]) -> list[str]:
        if len(args) < 3 or len(args) % 2 == 0:
            raise CommandError("wrong number of arguments")
        key = args[0]
        self._typed(key, HASH)
        added = 0
        for i in range(1, len(args), 2):
            if self._mutate(["HSET", key, args[i], args[i + 1]]):
                added += 1
        return [str(added)]

    def cmd_hget(self, args: list[str]) -> list[str]:
        self._arity(args, 2, 2)
        entry = self._typed(args[0], HASH)
        value = entry.value.get(args[1]) if entry else None
        return [value if value is not None else ""]

    def cmd_hgetall(self, args: list[str]) -> list[str]:
        self._arity(args, 1, 1)
        entry = self._typed(args[0], HASH)
        out: list[str] = []
        if entry:
            for field, value in entry.value.items():
                out.extend([field, value])
        return out or [""]

    # ------------------------------------------------------------------ #
    # Lists
    # ------------------------------------------------------------------ #
    def _push(self, op: str, args: list[str]) -> list[str]:
        self._arity(args, 2)
        key = args[0]
        self._typed(key, LIST)
        length = 0
        for value in args[1:]:
            length = self._mutate([op, key, value])
        return [str(length)]

    def cmd_lpush(self, args: list[str]) -> list[str]:
        return self._push("LPUSH", args)

    def cmd_rpush(self, args: list[str]) -> list[str]:
        return self._push("RPUSH", args)

    def cmd_lrange(self, args: list[str]) -> list[str]:
        """LRANGE key start stop -- inclusive, negative indexes count from the end."""
        self._arity(args, 3, 3)
        entry = self._typed(args[0], LIST)
        start, stop = _parse_int(args[1]), _parse_int(args[2])
        items = entry.value if entry else []
        n = len(items)
        if start < 0:
            start = max(n + start, 0)
        if stop < 0:
            stop = n + stop
        stop = min(stop, n - 1)
        result = items[start : stop + 1] if start <= stop else []
        return result or [""]

    def _pop(self, op: str, args: list[str]) -> list[str]:
        self._arity(args, 1, 1)
        if self._typed(args[0], LIST) is None:
            return [""]
        return [self._mutate([op, args[0]])]

    def cmd_lpop(self, args: list[str]) -> list[str]:
        return self._pop("LPOP", args)

    def cmd_rpop(self, args: list[str]) -> list[str]:
        return self._pop("RPOP", args)

    # ------------------------------------------------------------------ #
    # Counters
    # ------------------------------------------------------------------ #
    def _incr(self, key: str, delta: int) -> list[str]:
        entry = self._typed(key, STRING)
        if entry is not None:
            _parse_int(entry.value)  # validate before writing anything
        return [str(self._mutate(["INCRBY", key, delta]))]

    def cmd_incr(self, args: list[str]) -> list[str]:
        self._arity(args, 1, 1)
        return self._incr(args[0], 1)

    def cmd_decr(self, args: list[str]) -> list[str]:
        self._arity(args, 1, 1)
        return self._incr(args[0], -1)

    def cmd_incrby(self, args: list[str]) -> list[str]:
        self._arity(args, 2, 2)
        return self._incr(args[0], _parse_int(args[1]))

    def cmd_decrby(self, args: list[str]) -> list[str]:
        self._arity(args, 2, 2)
        return self._incr(args[0], -_parse_int(args[1]))

    # ------------------------------------------------------------------ #
    # Management
    # ------------------------------------------------------------------ #
    def cmd_flushdb(self, args: list[str]) -> list[str]:
        self._arity(args, 0, 0)
        self._mutate(["FLUSHDB"])
        return ["OK"]
