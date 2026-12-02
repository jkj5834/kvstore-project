"""Unit tests for command semantics, persistence, TTL and transactions."""

import pytest

from kvstore.database import CommandError, Database


class FakeClock:
    """A controllable clock so TTL tests don't need to sleep."""

    def __init__(self, now: float = 1000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def db_path(tmp_path):
    return str(tmp_path / "data.db")


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def db(db_path, clock):
    database = Database(db_path, clock=clock)
    yield database
    database.close()


def run(db, line):
    return db.execute(line.split())


def reopen(db, db_path, clock):
    db.close()
    return Database(db_path, clock=clock)


def test_set_get_overwrite(db):
    assert run(db, "SET k v1") == ["OK"]
    assert run(db, "SET k v2") == ["OK"]
    assert run(db, "GET k") == ["v2"]


def test_get_missing_is_blank(db):
    assert run(db, "GET missing") == [""]


def test_persistence_after_restart(db, db_path, clock):
    run(db, "SET a 1")
    run(db, "SET a 2")
    run(db, "SET b 3")
    run(db, "DEL b")
    db = reopen(db, db_path, clock)
    assert run(db, "GET a") == ["2"]
    assert run(db, "GET b") == [""]
    db.close()


def test_del_exists(db):
    run(db, "SET k v")
    assert run(db, "EXISTS k") == ["1"]
    assert run(db, "DEL k") == ["1"]
    assert run(db, "EXISTS k") == ["0"]
    assert run(db, "DEL k") == ["0"]


def test_mset_mget(db):
    assert run(db, "MSET a 1 b 2") == ["OK"]
    assert run(db, "MGET b a z") == ["2", "1", ""]
    with pytest.raises(CommandError):
        run(db, "MSET a")


def test_ttl_lifecycle(db, clock):
    run(db, "SET k v")
    assert run(db, "TTL k") == ["-1"]
    assert run(db, "EXPIRE k 10") == ["1"]
    assert run(db, "TTL k") == ["10"]
    clock.now += 4
    assert run(db, "TTL k") == ["6"]
    clock.now += 6
    assert run(db, "GET k") == [""]
    assert run(db, "TTL k") == ["-2"]
    assert run(db, "EXPIRE missing 5") == ["0"]


def test_ttl_survives_restart(db, db_path, clock):
    run(db, "SET k v")
    run(db, "EXPIRE k 10")
    db = reopen(db, db_path, clock)
    assert run(db, "TTL k") == ["10"]
    clock.now += 11
    db = reopen(db, db_path, clock)
    assert run(db, "GET k") == [""]
    db.close()


def test_range(db):
    run(db, "MSET a 1 b 2 c 3 d 4 e 5")
    assert db.execute(["RANGE", "b", "d"]) == ["b", "c", "d", "END"]
    assert db.execute(["RANGE", "", "c"]) == ["a", "b", "c", "END"]
    assert db.execute(["RANGE", "d", ""]) == ["d", "e", "END"]


def test_transaction_abort(db):
    run(db, "BEGIN")
    run(db, "SET k v")
    assert run(db, "GET k") == ["v"]  # visible inside the transaction
    run(db, "ABORT")
    assert run(db, "GET k") == [""]


def test_transaction_commit_persists(db, db_path, clock):
    run(db, "BEGIN")
    run(db, "SET k v")
    run(db, "COMMIT")
    db = reopen(db, db_path, clock)
    assert run(db, "GET k") == ["v"]
    db.close()


def test_uncommitted_transaction_not_persisted(db, db_path, clock):
    run(db, "BEGIN")
    run(db, "SET k v")
    db = reopen(db, db_path, clock)  # "crash" before COMMIT
    assert run(db, "GET k") == [""]
    db.close()


def test_transaction_errors(db):
    with pytest.raises(CommandError):
        run(db, "COMMIT")
    with pytest.raises(CommandError):
        run(db, "ABORT")
    run(db, "BEGIN")
    with pytest.raises(CommandError):
        run(db, "BEGIN")


def test_hash_commands(db, db_path, clock):
    assert run(db, "HSET h f1 v1") == ["1"]
    assert run(db, "HSET h f2 v2") == ["1"]
    assert run(db, "HSET h f1 v9") == ["0"]
    assert run(db, "HGET h f1") == ["v9"]
    assert run(db, "HGET h nope") == [""]
    assert run(db, "HGETALL h") == ["f1", "v9", "f2", "v2"]
    db = reopen(db, db_path, clock)
    assert run(db, "HGETALL h") == ["f1", "v9", "f2", "v2"]
    db.close()


def test_list_commands(db, db_path, clock):
    run(db, "LPUSH L item1")
    run(db, "RPUSH L item2")
    assert run(db, "LPUSH L item3") == ["3"]
    assert run(db, "LRANGE L 0 -1") == ["item3", "item1", "item2"]
    assert run(db, "LRANGE L 1 1") == ["item1"]
    assert run(db, "LPOP L") == ["item3"]
    db = reopen(db, db_path, clock)
    assert run(db, "LRANGE L 0 -1") == ["item1", "item2"]
    db.close()


def test_incr_decr(db):
    assert run(db, "INCR n") == ["1"]
    assert run(db, "INCR n") == ["2"]
    assert run(db, "DECR n") == ["1"]
    run(db, "SET s hello")
    with pytest.raises(CommandError):
        run(db, "INCR s")


def test_wrong_type(db):
    run(db, "HSET h f v")
    with pytest.raises(CommandError):
        run(db, "GET h")


def test_flushdb(db, db_path, clock):
    run(db, "MSET a 1 b 2")
    assert run(db, "FLUSHDB") == ["OK"]
    assert run(db, "GET a") == [""]
    db = reopen(db, db_path, clock)
    assert run(db, "EXISTS a b") == ["0"]
    db.close()


def test_unknown_command(db):
    with pytest.raises(CommandError):
        run(db, "FROB x")
