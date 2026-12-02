# Simple Key-Value Store

**Name:** _your name_ · **EUID:** _your EUID_ · **Course:** CSCE 4350 — Project 1

A persistent, command-line key-value database written in Python with no
external dependencies. Every write is appended to `data.db`; on startup the
log is replayed to rebuild the in-memory index.

## Run

```bash
python3 main.py            # interactive (shows a "> " prompt)
printf 'SET a 1\nGET a\nEXIT\n' | python3 main.py   # piped / black-box
```

## Commands

| Group | Commands | Output |
|---|---|---|
| Basic | `SET k v`, `GET k`, `EXIT` | `OK`; the value, or a blank line if missing |
| Delete/exists | `DEL k [k ...]`, `EXISTS k [k ...]` | number of keys removed / found |
| Multi | `MSET k1 v1 k2 v2 ...`, `MGET k1 k2 ...` | `OK`; one line per key |
| Expiration | `EXPIRE k seconds`, `TTL k` | `1`/`0`; seconds left, `-1` no expiry, `-2` missing |
| Range | `RANGE start end` | matching keys (inclusive), then `END`. `""` = unbounded |
| Transactions | `BEGIN`, `COMMIT`, `ABORT` | `OK` |
| Hashes | `HSET h f v [f v ...]`, `HGET h f`, `HGETALL h` | fields added; value; field/value lines |
| Lists | `LPUSH k v`, `RPUSH k v`, `LRANGE k start stop`, `LPOP k`, `RPOP k` | new length; elements one per line |
| Counters | `INCR k`, `DECR k`, `INCRBY k n`, `DECRBY k n` | new value |
| Management | `FLUSHDB` | `OK` |

Errors print `ERR <message>`. Quote arguments containing spaces:
`SET msg "hello world"`.

## Design

```
main.py              entry point
kvstore/index.py     SortedIndex: sorted list + hand-written binary search (no dict/map)
kvstore/storage.py   AppendOnlyLog: JSON-lines writes with fsync, replay on startup
kvstore/database.py  command semantics, lazy TTL expiration, transactions
kvstore/cli.py       STDIN/STDOUT loop, quoting, output formatting
tests/               unit tests + black-box subprocess tests
```

- **Index.** Keys are kept in a sorted Python list and found by binary search,
  so lookups are O(log n) and `RANGE` is a contiguous slice. Setting an
  existing key replaces it in place ("last write wins").
- **Persistence.** Each write becomes one JSON line, e.g. `["SET","a","1"]`,
  appended and `fsync`'d before the command replies. Records are
  deterministic: `EXPIRE` is stored as an absolute deadline (`EXPIREAT`) and
  `INCR` as `INCRBY`, so replay always rebuilds the same state.
- **Crash recovery.** Multi-record writes (MSET, COMMIT) are wrapped in
  `["BEGIN"] … ["COMMIT"]`. On replay a block without its `COMMIT` is
  discarded, and a torn final line is skipped.
- **TTL.** Expiration is lazy: an expired key is removed (and the removal
  logged) the next time it is accessed.
- **Transactions.** `BEGIN` snapshots the index and buffers writes;
  `COMMIT` writes the buffer to disk as one block; `ABORT` restores the
  snapshot.

## Development

```bash
pip install ruff pytest
ruff check . && ruff format --check .   # lint + formatting
pytest -v                               # tests
```

GitHub Actions (`.github/workflows/ci.yml`) runs the same checks on every push.

## Gradebot

![Gradebot results](gradebot_screenshot.png)
