"""Unit tests for the hand-rolled sorted index."""

from kvstore.index import SortedIndex


def test_set_get_and_last_write_wins():
    idx = SortedIndex()
    assert idx.set("a", 1) is True  # new key
    assert idx.set("a", 2) is False  # overwrite
    assert idx.get("a") == 2
    assert len(idx) == 1


def test_missing_key_returns_default():
    idx = SortedIndex()
    assert idx.get("nope") is None
    assert idx.get("nope", "x") == "x"
    assert not idx.contains("nope")


def test_keys_stay_sorted():
    idx = SortedIndex()
    for key in ["d", "b", "e", "a", "c"]:
        idx.set(key, key.upper())
    assert idx.keys() == ["a", "b", "c", "d", "e"]


def test_delete():
    idx = SortedIndex()
    idx.set("a", 1)
    assert idx.delete("a") is True
    assert idx.delete("a") is False
    assert len(idx) == 0


def test_range_inclusive_and_unbounded():
    idx = SortedIndex()
    for key in "abcde":
        idx.set(key, key)
    assert [k for k, _ in idx.range("b", "d")] == ["b", "c", "d"]
    assert [k for k, _ in idx.range(None, "c")] == ["a", "b", "c"]
    assert [k for k, _ in idx.range("d", None)] == ["d", "e"]
    assert idx.range("x", "z") == []
    assert idx.range("d", "b") == []
