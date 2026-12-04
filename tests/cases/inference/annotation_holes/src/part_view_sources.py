# Which supplier owns a hole's view: only one whose own type is the view.
# A value whose type wraps the view (`StrView | None`) or holds it (a
# `sorted` list) keeps that type, as the unannotated binding does.
from __future__ import annotations

from typing import Final, cast

from tpy import BytesView, StrView, int32


def opt(v: StrView) -> StrView | None:
    return v


# `o` and `opt(v)` are `StrView | None` values, not views: the elements
# keep that type (the append of `None` needs the Optional element). A view
# cannot show a mutation, so the append is what observes the type.
def kept_optional(v: StrView) -> None:
    o = opt(v)
    xs: list[_] = [o]  # tpyc: type(/list\[StrView \| None\]/)
    ys: list[_] = [opt(v)]  # tpyc: type(/list\[StrView \| None\]/)
    a: _ = [o]  # tpyc: type(/list\[StrView \| None\]/)
    xs.append(None)
    ys.append(None)
    print("sources kept optional:", xs, ys, a)


# The scalar twin: `opt(v)` keeps its `StrView | None` type.
def scalar_optional(v: StrView) -> None:
    x: _ | None = opt(v)  # tpyc: type(/StrView \| None/)
    print("sources scalar optional:", x)


# A view the value itself is under `_ | None` owns, as `str | None` does:
# replacing `xs[0]` leaves `saved` as built.
def cast_select_scalar(xs: list[str], v: StrView, flag: bool) -> None:
    saved: _ | None = cast(StrView, xs[0].strip() if flag else v)  # tpyc: type(/str \| None/)
    xs[0] = "pear"
    print("sources cast select scalar:", saved)


class Holder:
    s: StrView

    def __init__(self, value: StrView) -> None:
        self.s = value


# Field reads of existing views own too: `h.s` views the stripped `xs[0]`.
def field_select_scalar(xs: list[str], flag: bool) -> None:
    h = Holder(xs[0].strip())
    k = Holder("fig")
    saved: _ | None = h.s if flag else k.s  # tpyc: type(/str \| None/)
    xs[0] = "pear"
    print("sources field select scalar:", saved)


# Over two stable view parameters the cast still owns, as `str | None`.
def cast_params_scalar(a: StrView, b: StrView, flag: bool) -> None:
    x: _ | None = cast(StrView, a if flag else b)  # tpyc: type(/str \| None/)
    print("sources cast params scalar:", x)


class Const:
    V: Final[StrView] = "pear"


# A field's `_ | None` default owns a constant's view, as a local's does
# and as `str | None` does, so a built string can be written to it: the
# write owns, and replacing `xs[0]` does not show (the header pins the
# field's `std::optional<std::string>`).
class OwnedField:
    saved: _ | None = Const.V  # tpyc: ok

    def __init__(self) -> None:
        pass


def field_default_scalar(xs: list[str]) -> None:
    h = OwnedField()
    print("sources field default:", h.saved)
    h.saved = xs[0].strip()
    xs[0] = "pear"
    print("sources field default write:", h.saved)


# A bytes view parameter (a slice of `xs[0]`) owns under `_ | None` too.
def bytes_param_scalar(v: BytesView, xs: list[bytes]) -> None:
    saved: _ | None = v  # tpyc: type(/bytes \| None/)
    xs[0] = b"pear"
    print("sources bytes param scalar:", saved)


# A cast supplies a value of its own type: `cast(StrView, s)` is the view,
# which the literal builds into an owning `str`, as `list[str]` does.
def cast_supplier(s: str) -> None:
    xs: list[_] = [cast(StrView, s)]  # tpyc: type(/list\[str\]/)
    xs.append("b")
    print("sources cast:", xs, isinstance(xs[0], str))


# A cast of a select is judged by its own type too, not by its arms: the
# `StrView` it supplies owns, so replacing `xs[0]` leaves `data` as built.
def cast_select(xs: list[str], flag: bool) -> None:
    data: list[_ | None] = [cast(StrView, xs[0] if flag else xs[1])]  # tpyc: type(/list\[str \| None\]/)
    xs[0] = "pear"
    print("sources cast select:", data)


# An empty literal arm supplies no element: the built arm's view owns.
def empty_literal_arm(xs: list[str], flag: bool) -> None:
    data: list[_] = [xs[0].strip()] if flag else []  # tpyc: type(/list\[str\]/)
    xs[0] = "new"
    print("sources empty literal arm:", data)


# `sorted` gives a new list of the same StrView elements.
def sorted_keeps(vs: list[StrView]) -> None:
    s: list[_] = sorted(vs)  # tpyc: type(/list\[StrView\]/)
    s.append("z")
    print("sources sorted:", s, vs)


# A set comprehension's element and a dict comprehension's key are built
# by the declaration, so they own their strings.
def comprehension_keys(xs: list[str]) -> None:
    st: set[_] = {s.strip() for s in xs}  # tpyc: type(/set\[str\]/)
    dk: dict[_, int32] = {s.strip(): i for i, s in enumerate(xs)}  # tpyc: type(/dict\[str, int32\]/)
    xs[0] = "new"
    print("sources comprehension keys:", sorted(st), dk)


def main() -> None:
    kept_optional("k")
    scalar_optional("s")
    cast_supplier("c")
    cast_select(["plum", "fig"], True)
    cast_select_scalar(["plum", "fig"], "vv", True)
    field_select_scalar(["  plum  ", "fig"], True)
    cast_params_scalar("a", "b", False)
    field_default_scalar(["  plum  "])
    bs = [b"plum"]
    bytes_param_scalar(bs[0][1:], bs)
    empty_literal_arm(["  old  "], True)
    empty_literal_arm(["  old  "], False)
    lv: list[StrView] = []
    lv.append("b")
    lv.append("a")
    sorted_keeps(lv)
    comprehension_keys([" a ", " b "])
