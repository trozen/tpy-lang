# Every name a call macro builds has its meaning fixed by the form that
# built it (a pasted argument, ast.fresh_tmp, ctx.module, ctx.builtin,
# ctx.caller_ref): it means the same wherever the expansion lands and
# whatever the caller binds, as the macro's CPython fallback does.
import struct
from typing import Callable, Final

from tpy import Own, int32
from nm import (each_callback, sized, both_dep, call_kw, callkw, clone_arg, dep_size,
                doubled, get_k, iterator, keep, m_id, quote_arg, typed_quote,
                unpack_comp,
                m_keep, m_lst, m_opt, m_rec, make_pt, nested_own,
                own_member, quoted_text, to64, typed_call,
                typed_method, unpack_effects)
from nmh import emit_a, emit_b
import part_alias
import part_builtins
import part_helpers

# a star import of a module whose module-level expansion generated a name
from nstar import *

nums = [10, 20]
# module level: a builtin form
it = iterator(nums)  # tpyc: ok
for k in it:
    print("module iter", k)

# module level: a helper
top: int32 = emit_a(1)  # tpyc: ok


def run(g: Callable[[int32], int32]) -> int32:
    return emit_b(10)


def wrong(n: int32) -> int32:
    return 999


class Local:
    def val(self) -> int32:
        return 99


def module_form(ndep: Local) -> int32:
    # a parameter named like the macro_deps module
    return both_dep()  # tpyc: ok


def ident(x: int32) -> int32:
    return x


def binder_forms() -> None:
    print("binder token hint", keep(7), "<b:1:a__b>")  # tpyc: ok


def text_like_names() -> int32:
    s = "<b:1:t>"
    # user text that reads like a provisional name stays text
    print("text literal", s, {"<b:1:t>": 1}, quoted_text())  # tpyc: ok
    return m_keep(7)  # tpyc: ok


def pasted(x: int32, xs: list[int32]) -> None:
    # pasted comprehensions, calls and subscripts keep their binders
    print("pasted", doubled([v + x for v in xs]), doubled(sum([w for w in xs])),  # tpyc: ok
          doubled(xs[x]), m_keep(x) + m_keep(x + 1))
    fs: list[Callable[[int32], int32]] = [ident]
    print("pasted index", m_id(fs[0](10)))  # tpyc: ok


K: Final[int32] = 42


def size[T]() -> Own[list[T]]:
    xs: list[T] = []
    return xs


class Store:
    callbacks: list[Callable[[int32], int32]]

    def __init__(self) -> None:
        self.callbacks = [ident, ident]


def subscripts(o: Store) -> None:
    # a quoted subscript: the caller's generic call, a generated index
    print("subscript generic", len(sized()))  # tpyc: ok
    print("subscript index", each_callback(o))  # tpyc: ok
    # a walrus the caller wrote, pasted: the parser's rule judged it
    n = m_id((t := 5))  # tpyc: ok
    print("pasted walrus", n, t)


def target(v: int32) -> int32:
    return v + 1


def offset() -> int32:
    return 0


def buffer() -> bytes:
    return b"A\x00"


def main() -> None:
    print("module form", module_form(Local()))
    binder_forms()
    t = text_like_names()
    print("text", t)
    pasted(1, [1, 2, 3])
    print("own module", own_member(), nested_own())  # tpyc: ok
    print("filtered dep", to64(3) + 1)  # tpyc: ok
    print("keywords", call_kw(3, 4), callkw(4))  # tpyc: ok
    print("dep class", make_pt(7).x)  # tpyc: ok
    # a pasted call cloned or quoted is still the caller's call
    print("pasted call kept", clone_arg(get_k()), quote_arg(get_k()))  # tpyc: ok
    # a type a quote spells, a quote's own temporary, a re-exported macro
    print("quote forms", typed_quote(5), unpack_comp(), dep_size("<h"))  # tpyc: ok
    # explicit type arguments, as an attribute call and as a method call
    print("type args", typed_call(5), typed_method(6))  # tpyc: ok
    xs = m_lst()  # tpyc: ok
    xs.append(1)
    o = m_opt()  # tpyc: ok
    print("dep results", xs, o if o is not None else 0, m_rec())  # tpyc: ok
    # keyword operands in the written order (their C++ evaluation order is
    # the evaluation-order policy's, BUGS.md#subexpression-right-to-left-eval, so not printed)
    w = struct.unpack_from("<h", offset=offset(), buffer=buffer())
    print("struct written", w)
    u = unpack_effects()  # tpyc: ok
    print("struct macro", u)
    g: Callable[[int32], int32] = wrong
    print("late producers", top, run(g))
    print("star import", V)
    subscripts(Store())
    part_builtins.main()
    part_alias.main()
    part_helpers.main()


main()
