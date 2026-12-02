"""A hand-rolled sorted index.

The assignment forbids relying on the language's built-in dictionary/map for
the key index, so this module stores keys in a plain Python list that is kept
in sorted order. Lookups use a binary search written by hand (O(log n)), and
because the keys are always sorted, lexicographic range queries are just a
contiguous slice of the list.
"""

from __future__ import annotations

from typing import Any


class SortedIndex:
    """An ordered key -> value index backed by two parallel sorted lists."""

    def __init__(self) -> None:
        self._keys: list[str] = []
        self._values: list[Any] = []

    # ------------------------------------------------------------------ #
    # Internal helpers
    # ------------------------------------------------------------------ #
    def _lower_bound(self, key: str) -> int:
        """Return the first position whose key is >= ``key`` (binary search)."""
        lo, hi = 0, len(self._keys)
        while lo < hi:
            mid = (lo + hi) // 2
            if self._keys[mid] < key:
                lo = mid + 1
            else:
                hi = mid
        return lo

    def _upper_bound(self, key: str) -> int:
        """Return the first position whose key is > ``key``."""
        lo, hi = 0, len(self._keys)
        while lo < hi:
            mid = (lo + hi) // 2
            if self._keys[mid] <= key:
                lo = mid + 1
            else:
                hi = mid
        return lo

    def _find(self, key: str) -> int:
        """Return the position of ``key``, or -1 if it is not present."""
        pos = self._lower_bound(key)
        if pos < len(self._keys) and self._keys[pos] == key:
            return pos
        return -1

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #
    def get(self, key: str, default: Any = None) -> Any:
        pos = self._find(key)
        return self._values[pos] if pos >= 0 else default

    def contains(self, key: str) -> bool:
        return self._find(key) >= 0

    def set(self, key: str, value: Any) -> bool:
        """Insert or replace ``key``. Returns True if the key was new.

        Replacing an existing key in place is what gives us
        "last write wins" semantics.
        """
        pos = self._lower_bound(key)
        if pos < len(self._keys) and self._keys[pos] == key:
            self._values[pos] = value
            return False
        self._keys.insert(pos, key)
        self._values.insert(pos, value)
        return True

    def delete(self, key: str) -> bool:
        """Remove ``key``. Returns True if something was removed."""
        pos = self._find(key)
        if pos < 0:
            return False
        del self._keys[pos]
        del self._values[pos]
        return True

    def clear(self) -> None:
        self._keys.clear()
        self._values.clear()

    def range(self, start: str | None, end: str | None) -> list[tuple[str, Any]]:
        """Return (key, value) pairs with start <= key <= end, in sorted order.

        ``None`` for either bound means "unbounded" on that side. The result
        is a copy, so callers may safely delete keys while looping over it.
        """
        lo = 0 if start is None else self._lower_bound(start)
        hi = len(self._keys) if end is None else self._upper_bound(end)
        if lo >= hi:
            return []
        return list(zip(self._keys[lo:hi], self._values[lo:hi], strict=True))

    def items(self) -> list[tuple[str, Any]]:
        return self.range(None, None)

    def keys(self) -> list[str]:
        return list(self._keys)

    def __len__(self) -> int:
        return len(self._keys)
