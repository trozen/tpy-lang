"""The declaring-site fact (`bindings.declaring_sites`) is the planner's
own answer: over every statement-level site of a sync body, the names the
names-only walk says a site declares are exactly the planner's fresh
records there, walked from the plain seed construction's roots
(`functions.body_root_names`). A resumable body reads the same answer for
its writes (`THIRResumableFrame.declares`)."""

from __future__ import annotations

import pytest

from ..parse.nodes import TpyNamedExpr, TpyVarDecl, walk_body_stmts, walrus_bindings
from .lower import bindings as _bindings
from .lower import frame as _frame
from .lower.functions import body_root_names
from .testutil import lower_bodies

_PRELUDE = '''\
from typing import Callable, Iterator, Optional
from tpy import Own


class P:
    v: int

    def __init__(self, v: int) -> None:
        self.v = v


class Ctx:
    def __enter__(self) -> Own[P]:
        return P(3)

    def __exit__(self, et, ev, tb) -> None:
        pass


class ICtx:
    def __enter__(self) -> int:
        return 3

    def __exit__(self, et, ev, tb) -> None:
        pass


def mko(v: int) -> Own[Optional[P]]:
    if v > 0:
        return P(v)
    return None


def ap(g: Callable[[int], int], v: int) -> int:
    return g(v)


G: int = 0
H: int = 0

'''

_FIXTURES = {
    "match_captures": '''
def f(t: int) -> int:
    n = 0
    match t:
        case 1:
            n = 1
        case a if a > 3:
            n = a
        case a:
            n = a + 1
    a = 5
    return n + a
''',
    "nested_def": '''
def f(x: int) -> int:
    y = x
    def inner(z: int) -> int:
        w = z + 1
        y2 = w
        return y2
    y = inner(y)
    return y
''',
    "if_try_with_hoists": '''
def f(c: bool, d: bool) -> int:
    with Ctx() as cm:
        x = cm.v
    if c:
        r = P(1)
    elif d:
        r = P(2)
    else:
        r = P(3)
    try:
        q = P(4)
    except ValueError as e:
        q = P(5)
    return x + r.v + q.v + cm.v
''',
    "walrus": '''
def f(xs: list[int]) -> int:
    if (n := len(xs)) > 2:
        return n
    while (m := n - 1) > 0:
        n = m
    return n
''',
    "rebinding_walrus": '''
def f(xs: list[int]) -> int:
    n = 0
    if (n := len(xs)) > 2:
        n = n + 1
    if (w := mko(n)) is not None:
        return w.v
    return n
''',
    "lambda": '''
def f(xs: list[int]) -> int:
    k: int = 2
    k = ap(lambda a: a * k, 3)
    return k
''',
    "comprehension": '''
def f(xs: list[int]) -> int:
    ys = [x * 2 for x in xs if x > 0]
    x = len(ys)
    s = {y for y in ys}
    return x + len(s)
''',
    "global": '''
def f(v: int) -> int:
    global G
    G = v
    t = G + 1
    return t
''',
    "int_template_param": '''
class Box[N: int]:
    def f(self, v: int) -> int:
        t = v + N
        return t
''',
    "unseeded_global": '''
def f(v: int) -> int:
    global H
    if v > 0:
        H = v
    return H
''',
}


def _captured(source: str) -> list:
    planned: list = []
    orig = _bindings.plan_bindings

    def capture(inp, body):
        table = orig(inp, body)
        if inp.frame is None and not inp.const_scope:
            planned.append((inp, body, table))
        return table

    mp = pytest.MonkeyPatch()
    mp.setattr(_bindings, "plan_bindings", capture)
    try:
        lower_bodies(_PRELUDE + source)
    finally:
        mp.undo()
    return planned


def _fresh(table) -> set:
    return {(id(site), rec.name) for site, recs in table.sites.items()
            for rec in recs if rec.site is site and rec.site_kind != "comp"}


def _answer(inp, body):
    func = inp.func
    if inp.top_level:
        roots = frozenset(inp.seeds)
    else:
        roots = body_root_names(
            func, inp.analyzer, inp.prescan.native_globals or {},
            tparam_record=inp.record_name,
            receiver=(inp.record_name is not None and func.is_method
                      and not func.is_staticmethod))
        # The plain entry seeded its plan from the same roots.
        assert roots == frozenset(inp.seeds), func.name
    return _bindings.declaring_sites(func, inp.analyzer, body, roots,
                                     self_receiver=inp.self_receiver,
                                     top_level=inp.top_level)


@pytest.mark.parametrize("name", sorted(_FIXTURES))
def test_names_only_walk_equals_the_planners_fresh_records(name: str) -> None:
    planned = _captured(_FIXTURES[name])
    f_bodies = [p for p in planned if p[0].func.name == "f"]
    assert f_bodies, name
    for inp, body, table in planned:
        ans = _answer(inp, body)
        aliased = {id(w.binding) for s in _all_stmts(body)
                   for w in walrus_bindings(s) if w.binding is not None}
        cand = {(id(site), n) for site, names in ans.items()
                if id(site) not in aliased for n in names}
        assert cand == _fresh(table), (name, inp.func.name)


def _all_stmts(body) -> list:
    out: list = []
    walk_body_stmts(body, lambda e: None, out.append)
    return out


def test_every_binding_site_has_an_explicit_answer() -> None:
    # A reassignment has an empty answer, not a missing one; a rebinding
    # walrus's binding statement answers as its walrus does.
    planned = _captured(_FIXTURES["rebinding_walrus"])
    inp, body, _table = next(p for p in planned if p[0].func.name == "f")
    ans = _answer(inp, body)
    decl_n, if_n = body[0], body[1]
    assert isinstance(decl_n, TpyVarDecl)
    assert ans[decl_n] == {"n"}
    w, = walrus_bindings(if_n)
    assert isinstance(w, TpyNamedExpr) and w.binding is not None
    assert ans[w] == frozenset() and ans[w.binding] is ans[w]
    reassign = if_n.then_body[0]
    assert ans[reassign] == frozenset()
    w2, = walrus_bindings(body[2])
    assert ans[w2] == {"w"}


def test_a_frame_publishes_the_plain_twins_answer() -> None:
    # A with target's body write and the arms of an if / elif chain: each
    # write of the generator declares exactly where the same write of its
    # plain twin does.
    body_src = """
    with ICtx() as cm:
        x = cm + 1
    {y}
    if c:
        r = P(1)
    elif d:
        r = P(2)
    {y}
    if c:
        s = P(1)
    elif d:
        s = P(2)
    else:
        s = P(3)
    {y}
"""
    src = ("\ndef gen(c: bool, d: bool) -> Iterator[int]:"
           + body_src.format(y="yield 1")
           + "\ndef plain(c: bool, d: bool) -> int:"
           + body_src.format(y="print(1)") + "    return 0\n")
    frames: list = []
    orig = _frame.FrameBuilder.build

    def build(self):
        out = orig(self)
        frames.append(out)
        return out

    mp = pytest.MonkeyPatch()
    mp.setattr(_frame.FrameBuilder, "build", build)
    try:
        planned = _captured(src)
    finally:
        mp.undo()
    frame = next(fr for fr in frames if fr.func.name == "gen")
    gen_decls = [s for s in _all_stmts(frame.func.body)
                 if isinstance(s, TpyVarDecl)]
    inp, body, table = next(p for p in planned if p[0].func.name == "plain")
    plain_decls = [s for s in _all_stmts(body) if isinstance(s, TpyVarDecl)]
    fresh = _fresh(table)
    assert ([g.name for g in gen_decls] == [p.name for p in plain_decls]
            == ["x", "r", "r", "s", "s", "s"])
    assert ([g.name in frame.declares[g] for g in gen_decls]
            == [(id(p), p.name) in fresh for p in plain_decls])
    # The with target's write reassigns it.
    assert frame.declares[gen_decls[0]] == frozenset()
