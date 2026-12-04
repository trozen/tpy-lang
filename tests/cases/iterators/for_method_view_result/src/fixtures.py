# Shared receivers for the for-over-a-method-view-result case: a method whose
# result is a view (Span / StrView / str) of the receiver's storage.
from __future__ import annotations
from tpy import int32, Own, Span, StrView, String, readonly, Array


class Rec:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class L:
    _data: list[int32]
    _recs: list[Rec]
    _opts: list[Rec | None]
    _text: str
    _arr: Array[int32, 3]

    def __init__(self, n: int32 = 3) -> None:
        self._data = [i + 1 for i in range(n)]
        self._recs = [Rec(i + 1) for i in range(n)]
        self._opts = [Rec(4), None, Rec(6)]
        self._text = "ab"
        self._arr = Array[int32, 3]()
        self._arr[0] = 7

    def items(self) -> Span[int32]:
        return self._data

    def ro_items(self) -> Span[readonly[int32]]:
        return self._data

    def recs(self) -> Span[Rec]:
        return self._recs

    def ro_recs(self) -> Span[readonly[Rec]]:
        return self._recs

    def ro_opts(self) -> Span[readonly[Rec | None]]:
        return self._opts

    def arr(self) -> Span[int32]:
        return self._arr

    def text_view(self) -> StrView:
        return self._text

    def text(self) -> str:
        return self._text + "c"

    def text_owned(self) -> String:
        return self._text + "d"

    @property
    def ro_prop(self) -> Span[readonly[int32]]:
        return self._data

    def window(self, other: L) -> Span[int32]:
        return other._data

    def total(self) -> int32:
        t = 0
        # `self.items()`: the receiver is `self`.
        for x in self.items():  # tpyc: ok
            t += x
        return t

    def grow(self) -> None:
        self._data.append(9)


def mk(n: int32) -> Own[L]:
    return L(n)


def view(l: L) -> Span[int32]:
    return l._data


def trim_view(x: String) -> StrView:
    return x.strip()
