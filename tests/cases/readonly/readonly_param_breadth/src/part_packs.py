# `*args` packs -- a readonly argument as an element, a readonly pack
# forwarded with `*ps`, a readonly span unpacked with `*span` -- and the
# keyword arguments of a `**kw: Unpack[TD]` parameter.
from typing import TypedDict, Unpack
from fixtures import P
from tpy import readonly, int32, Span


@readonly
def total_ro(*ps: P) -> str:
    n = 0
    for p in ps:
        n += p.w
    return f"{n} {ps[0] is ps[1]}"


def total_ex(*ps: readonly[P]) -> str:
    n = 0
    for p in ps:
        n += p.w
    return f"{n} {ps[0] is ps[1]}"


@readonly
def pack_pass(a: P) -> str:
    return f"{total_ro(a, a)} {total_ex(a, a)}"  # tpyc: ok


@readonly
def forward_pass(*ps: P) -> str:
    return f"{total_ro(*ps)} {total_ex(*ps)}"  # tpyc: ok


@readonly
def head_ro(q: P, *ps: P) -> str:
    return f"{ps[0].w} {q is ps[0]}"


def head_ex(q: readonly[P], *ps: readonly[P]) -> str:
    return f"{ps[0].w} {q is ps[0]}"


# The callee only reads the span's elements, so no caller write can reach
# them during the call (BUGS.md#star-forward-pack-views-caller-list). The
# span's first element is also passed alone, so a copy of the unpacked
# elements shows as `False`.
def span_pass(span: Span[readonly[P]]) -> str:
    return f"{head_ro(span[0], *span)} {head_ex(span[0], *span)}"  # tpyc: ok


class Kw(TypedDict):
    x: int32


@readonly
def kw_ro(**kw: Unpack[Kw]) -> int32:
    return kw["x"]


def kw_ex(**kw: Unpack[readonly[Kw]]) -> int32:
    return kw["x"]


def main() -> None:
    a = P(1)
    ps = [P(2), P(3)]
    for _ in range(2):
        print("pack", pack_pass(a))
        print("pack forward", forward_pass(a, a))
        print("span", span_pass(ps))
        a.w += 10
        ps[0].w += 10
    # Keyword arguments build the TypedDict the same way in both spellings.
    d = Kw(x=7)
    print("kwargs", kw_ro(x=5), kw_ex(x=5), kw_ro(**d), kw_ex(**d))  # tpyc: ok
