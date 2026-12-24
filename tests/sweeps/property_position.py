"""The property x position sweep.

A `@property` read answers at every position as the spelled-method twin does,
so a cell is (position x getter flavour x receiver) in both spellings. The
receivers are a named binding, a temporary (`mk().p`), `self` inside the owning
record (cells `self_*`), and one rebuilt in every pass of a loop, whose storage
a borrow must not outlive (cells `loop_*`).
"""

from __future__ import annotations

import re

from sweeps.survey import Built, Sweep

# The cell bodies are built by string substitution, so a quote or a brace
# spelled inline would either close the surrounding literal or be eaten by
# `str.format`-style brace handling in the template. Naming them keeps every
# row readable as one line.
Q = chr(34)
LB = chr(123)
RB = chr(125)

# The imports every cell shares. A row that needs more names declares them in
# `IMPORTS` below, because an import line has to precede the defs.
PRELUDE_IMPORTS = """from typing import Iterator, Optional
from tpy import Own, ReturnException, StrView, error_return, int32
"""

# The receiver type every cell shares. `B` carries one field per getter
# flavour, a getter over each, and the spelled-method twin of each.
PRELUDE = """

class R:
    x: int32

    def __init__(self, x: int32) -> None:
        self.x = x


class Guard:
    n: int32

    def __init__(self) -> None:
        self.n = 0

    def __enter__(self) -> int32:
        self.n += 1
        return self.n

    def __exit__(self, kind, value, tb) -> None:
        pass


class B:
    _n: int32
    _s: str
    _items: list[int32]
    _rec: R
    _opt: Optional[R]
    _guard: Guard

    def __init__(self) -> None:
        self._n = 3
        self._s = "abc"
        self._items = [1, 2, 3]
        self._rec = R(9)
        self._opt = R(4)
        self._guard = Guard()

    @property
    def n(self) -> int32:
        return self._n

    @property
    def name(self) -> StrView:
        return self._s

    @property
    def text(self) -> str:
        return self._s

    @property
    def items(self) -> list[int32]:
        return self._items

    @property
    def rec(self) -> R:
        return self._rec

    @property
    def opt(self) -> Optional[R]:
        return self._opt

    @property
    def own(self) -> Own[list[int32]]:
        return [7, 8]

    @property
    def guard(self) -> Guard:
        return self._guard

    def n_m(self) -> int32:
        return self._n

    def name_m(self) -> StrView:
        return self._s

    def text_m(self) -> str:
        return self._s

    def items_m(self) -> list[int32]:
        return self._items

    def rec_m(self) -> R:
        return self._rec

    def opt_m(self) -> Optional[R]:
        return self._opt

    def own_m(self) -> Own[list[int32]]:
        return [7, 8]

    def guard_m(self) -> Guard:
        return self._guard
@SELF_PROBE@

def mk() -> Own[B]:
    return B()


def sink_i(v: int32) -> int32:
    return v + 1


def sink_s(v: StrView) -> int32:
    return len(v)


def sink_l(v: list[int32]) -> int32:
    return len(v)


def sink_r(v: R) -> int32:
    return v.x


class Taker:
    seen: int32

    def __init__(self) -> None:
        self.seen = 0

    def sink_i(self, v: int32) -> int32:
        return v + 1

    def sink_s(self, v: StrView) -> int32:
        return len(v)

    def sink_l(self, v: list[int32]) -> int32:
        return len(v)

    def sink_r(self, v: R) -> int32:
        return v.x


"""

# How a cell OBSERVES the bound value, per flavour.
USE: dict[str, str] = {
    "n": "print(v)", "name": "print(v)", "text": "print(v)",
    "items": "print(len(v))", "own": "print(len(v))",
    "rec": "print(v.x)", "opt": "print(v is None)",
    "guard": "print(v.n)"}
SINK: dict[str, str] = {
    "n": "sink_i", "name": "sink_s", "text": "sink_s",
    "items": "sink_l", "own": "sink_l", "rec": "sink_r",
    "opt": "sink_i", "guard": "sink_i"}
RT: dict[str, str] = {
    "n": "int32", "name": "StrView", "text": "str",
    "items": "list[int32]", "own": "Own[list[int32]]",
    "rec": "R", "opt": "Optional[R]", "guard": "Guard"}

ALL: list[str] = ["n", "name", "text", "items", "own", "rec", "opt"]
VAL: list[str] = ["n"]
VIEW: list[str] = ["name", "text"]
CONT: list[str] = ["items", "own"]
SCAL: list[str] = ["n", "name", "text"]

# (position, flavours, extra top-level defs, body). `None` body = the cell is
# a MODULE-LEVEL statement, which has its own variable model. A row needing
# an import beyond the shared prelude spells it in `IMPORTS`.
IMPORTS: dict[str, str] = {"async_body": "import asyncio\n"}

POS: list[tuple[str, list[str], list[str], list[str] | None]] = [
    ("decl", ALL, [], ["    v = @E@", "    @USE@"]),
    ("call_arg", ["n", "name", "text", "items", "own", "rec"], [],
     ["    print(@SINK@(@E@))"]),
    ("print", ["n", "name", "text", "items", "own"], [], ["    print(@E@)"]),
    ("ret", ALL, ["def take(b: B) -> @RT@:", "    return @E@", ""],
     ["    v = take(b)", "    @USE@"]),
    ("fstring", SCAL, [],
     ["    print(f" + Q + "v=" + LB + "@E@" + RB + Q + ")"]),
    ("tuple_elem", SCAL, [], ["    t = (@E@, 1)", "    print(t[1])"]),
    ("list_elem", ["n", "name", "text", "rec"], [],
     ["    xs = [@E@]", "    print(len(xs))"]),
    ("dict_val", SCAL, [],
     ["    d = " + LB + Q + "k" + Q + ": @E@" + RB, "    print(len(d))"]),
    ("set_elem", SCAL, [], ["    s = " + LB + "@E@" + RB, "    print(len(s))"]),
    ("subscript_index", VAL, [],
     ["    xs = [1, 2, 3, 4, 5, 6]", "    print(xs[@E@])"]),
    ("arith", VAL, [], ["    print(@E@ + 1)"]),
    ("arith_str", VIEW, [], ["    print(@E@ + " + Q + "z" + Q + ")"]),
    ("compare", VAL, [], ["    print(@E@ > 1)"]),
    ("compare_str", VIEW, [], ["    print(@E@ == " + Q + "abc" + Q + ")"]),
    ("truthy", ALL, [],
     ["    if @E@:", "        print(1)", "    else:", "        print(0)"]),
    ("foreach", CONT, [], ["    for e in @E@:", "        print(e)"]),
    ("match_subject", VAL, [],
     ["    match @E@:", "        case 3:", "            print(1)",
      "        case _:", "            print(0)"]),
    ("augassign", VAL, [], ["    v = 0", "    v += @E@", "    print(v)"]),
    ("augassign_list", ["items"], [],
     ["    acc: list[int32] = [0]", "    acc += @E@", "    print(len(acc))"]),
    ("membership", CONT, [], ["    print(1 in @E@)"]),
    ("membership_needle", VIEW, [],
     ["    d = " + LB + Q + "abc" + Q + ": 1" + RB, "    print(@E@ in d)"]),
    ("dict_key_read", VIEW, [],
     ["    d = " + LB + Q + "abc" + Q + ": 1" + RB, "    print(d[@E@])"]),
    ("dict_key_write", VIEW, [],
     ["    d = " + LB + Q + "abc" + Q + ": 1" + RB, "    d[@E@] = 2",
      "    print(len(d))"]),
    # The annotation is load-bearing: an un-annotated `[0, 0]` stays a
    # pending int-literal list, and the element write never reaches the sink
    # this row exists to exercise.
    ("setitem_value", VAL, [],
     ["    xs: list[int32] = [0, 0]", "    xs[0] = @E@", "    print(xs[0])"]),
    ("global_write", VAL, ["G: int32 = 0", ""],
     ["    global G", "    G = @E@", "    print(G)"]),
    ("method_recv_cont", CONT, [], ["    print(@E@.count(1))"]),
    ("method_recv_view", VIEW, [], ["    print(@E@.upper())"]),
    ("field_read", ["rec", "opt"], [], ["    print(@E@.x)"]),
    ("len", ["items", "own", "name", "text"], [], ["    print(len(@E@))"]),
    ("str_coerce", SCAL, [], ["    print(str(@E@))"]),
    ("sorted_arg", CONT, [], ["    print(len(sorted(@E@)))"]),
    ("reversed_arg", CONT, [],
     ["    for e in reversed(@E@):", "        print(e)"]),
    ("assert_test", VAL, [],
     ["    assert @E@ > 0, " + Q + "m" + Q, "    print(1)"]),
    ("raise_operand", VIEW, [],
     ["    try:", "        raise ValueError(@E@)", "    except ValueError:",
      "        print(1)"]),
    ("while_cond", VAL, [],
     ["    k = 0", "    while k < @E@:", "        k += 1", "    print(k)"]),
    ("comp_iter", CONT, [],
     ["    ys = [e * 2 for e in @E@]", "    print(len(ys))"]),
    ("comp_elem", SCAL + ["rec"], [],
     ["    ys = [@E@ for _ in range(2)]", "    print(len(ys))"]),
    ("genexp_iter", CONT, [], ["    print(sum(e for e in @E@))"]),
    ("range_arg", VAL, [], ["    for i in range(@E@):", "        print(i)"]),
    ("kwarg", VAL, ["def kw(v: int32) -> int32:", "    return v", ""],
     ["    print(kw(v=@E@))"]),
    ("walrus", VAL, [], ["    if (v := @E@) > 0:", "        print(v)"]),
    # An opaque test: a decided one would leave only its live arm.
    ("ternary", SCAL, [], ["    v = @E@ if len('t') > 0 else @E@", "    @USE@"]),
    ("try_finally", SCAL, [],
     ["    try:", "        print(@E@)", "    finally:", "        print(0)"]),
    # The RECORD flavour is in this row deliberately: at the PARAMETER
    # receiver this axis uses, both spellings reject together, and the row
    # exists so that pairing is visible if either side moves. The SELF
    # receiver (a record yielding its own getter) is a separate axis; see
    # the self-receiver rows below.
    ("yield_val", SCAL + CONT + ["rec"],
     ["def gen(b: B) -> Iterator[@RT@]:", "    yield @E@", ""],
     ["    for v in gen(b):", "        @USE@"]),
    ("ctor_body", SCAL,
     ["class C:", "    v: @RT@", "    def __init__(self, b: B) -> None:",
      "        self.v = @E@", ""],
     ["    c = C(b)", "    print(c.v)"]),
    ("closure", SCAL, [],
     ["    def inner() -> @RT@:", "        return @E@", "    v = inner()",
      "    @USE@"]),
    ("match_arm", SCAL, [],
     ["    k = 1", "    match k:", "        case 1:", "            print(@E@)",
      "        case _:", "            print(0)"]),
    ("module_level", SCAL, [], None),
    # A USER-record METHOD's argument. Its own body decides what it keeps of
    # the argument (a kept view of a temporary is refused), so this row and
    # the free `call_arg` row above may differ.
    ("meth_arg", ["n", "name", "text", "items", "own", "rec"], [],
     ["    t = Taker()", "    print(t.@SINK@(@E@))"]),
    # ... and a user CONSTRUCTOR's argument, the same question at the ctor.
    ("ctor_arg", ["n", "name", "text", "items", "rec"],
     ["class K:", "    v: @RT@", "    def __init__(self, v: @RT@) -> None:",
      "        self.v = v", ""],
     ["    k = K(@E@)", "    v = k.v", "    @USE@"]),
    # The with-MANAGER position: the region binds the manager by reference
    # when it is an lvalue, and a borrow-returning getter is one.
    ("with_mgr", ["guard"], [], ["    with @E@ as q:", "        print(q)"]),
    # A read inside a context-manager BODY -- the `with` block as a position,
    # not as the manager.
    ("with_body", SCAL, [],
     ["    g = Guard()", "    with g as q:", "        print(q, @E@)"]),
    # The eagerly-copying builtins, the parity-critical list: each takes the
    # argument, reads it during the call, and hands back owned storage.
    ("list_arg", CONT, [],
     ["    ys = list(@E@)", "    print(len(ys))"]),
    ("sum_arg", CONT, [], ["    print(sum(@E@))"]),
    ("any_arg", CONT, [], ["    print(any(@E@))"]),
    # A view element into an OWNING `list[str]` slot: the targeted spelling,
    # where the slot decides the copy rather than the element source.
    ("list_elem_targeted", VIEW, [],
     ["    xs: list[str] = [@E@]", "    print(len(xs))"]),
    # A getter as the augmented assignment's RECEIVER: the lvalue is reached
    # THROUGH the read.
    ("augassign_recv", ["rec"], [],
     ["    @E@.x += 1", "    print(b._rec.x)"]),
    # ... and its INDEX sibling. Four elements because the `n` flavour reads 3.
    ("augassign_index", VAL, [],
     ["    xs: list[int32] = [10, 20, 30, 40]", "    xs[@E@] += 1",
      "    print(xs[0], xs[3])"]),
    # An `@error_return` body -- its own return convention (`std::expected`)
    # around the same read.
    ("error_return_body", SCAL,
     ["class NotFound(Exception, ReturnException):", "    pass", "",
      "", "@error_return(NotFound)", "def er(b: B) -> @RT@:",
      "    if b._n < 0:", "        raise NotFound", "    return @E@", ""],
     ["    try:", "        v = er(b)", "    except NotFound:",
      "        print(0)", "    else:", "        @USE@"]),
    # ... and an `async def` body, the resumable frame's half of the same.
    ("async_body", SCAL,
     ["async def ab(b: B) -> @RT@:", "    return @E@", ""],
     ["    v = asyncio.run(ab(b))", "    @USE@"]),
]

# The SELF-receiver axis: the same question for a read off `self` inside the
# owning record, which has to live in a method body. `@E@` is the only
# substitution these rows need; the driver supplies the enclosing method
# signature per position.
SELF_POS: list[tuple[str, list[str], list[str]]] = [
    ("decl", ALL, ["        v = @E@", "        @USE@"]),
    ("ret", ALL, ["        return @E@"]),
    ("yield", ALL, ["        yield @E@"]),
    ("call_arg", ALL, ["        print(@SINK@(@E@))"]),
    ("foreach", CONT, ["        for e in @E@:", "            print(e)"]),
    ("print", ["n", "name", "text", "items"], ["        print(@E@)"]),
    ("truthy", ALL, ["        if @E@:", "            print(1)"]),
    ("comp_iter", CONT,
     ["        xs = [e for e in @E@]", "        print(len(xs))"]),
    ("method_recv", CONT, ["        print(@E@.count(1))"]),
    ("tuple_elem", SCAL, ["        t = (@E@, 1)", "        print(t[1])"]),
]

# The LOOP-LOCAL receiver axis: the receiver is built INSIDE a loop, so what
# a borrow-returning getter lends is destroyed at the end of the iteration.
# Rows whose sink BINDS the read read it back AFTER the loop, because that is
# the only place the escape is observable; the rest consume it in the loop and
# are here to say that the escape rule does not reach them. `@E0@` is the same
# read off the module-level receiver, for the initial binding that types the
# local (and for a fallback return).
# (position, flavours, extra defs, in-loop body, after-loop lines)
LOOP_POS: list[tuple[str, list[str], list[str], list[str], list[str]]] = [
    ("decl", ALL, [], ["        v = @E@"], ["    @USE@"]),
    ("ret", ALL,
     ["def take() -> @RT@:", "    for _i in range(2):", "        b = B()",
      "        return @E@", "    return @E0@", ""],
     [], ["    v = take()", "    @USE@"]),
    ("call_arg", ["n", "name", "text", "items", "own", "rec"], [],
     ["        print(@SINK@(@E@))"], []),
    ("foreach", CONT, [], ["        for e in @E@:", "            print(e)"],
     []),
    ("tuple_elem", SCAL, [], ["        t = (@E@, 1)", "        print(t[1])"],
     []),
    ("with_mgr", ["guard"], [], ["        with @E@ as q:",
                                 "            print(q)"], []),
]


def _subst(lines: list[str], expr: str, kind: str,
           expr0: str = "") -> list[str]:
    out = []
    for ln in lines:
        ln = ln.replace("@E0@", expr0)
        ln = ln.replace("@E@", expr)
        ln = ln.replace("@USE@", USE[kind])
        ln = ln.replace("@SINK@", SINK.get(kind, "sink_i"))
        ln = ln.replace("@RT@", RT[kind])
        out.append(ln)
    return out


def _prelude(pos: str, probe: list[str] | None = None) -> list[str]:
    """The shared program head, with this row's imports and (for a SELF cell)
    the probe method spliced into the receiver record."""
    body = PRELUDE.replace(
        "@SELF_PROBE@", "\n".join(probe) if probe else "")
    return (PRELUDE_IMPORTS + IMPORTS.get(pos, "")
            + body).split("\n")


_TOP_DEF = re.compile(r"^(?:def|class)\s+(\w+)|^(\w+)\s*:")


def _renames(lines: list[str], suffix: str) -> dict[str, str]:
    """The top-level names a cell's own defs introduce, mapped to a suffixed
    spelling. Every cell of a position declares the same names, so sharing one
    program means giving each its own."""
    out: dict[str, str] = {}
    for line in lines:
        m = _TOP_DEF.match(line)
        if m:
            name = m.group(1) or m.group(2)
            out[name] = name + "_" + suffix
    return out


def _apply(lines: list[str], renames: dict[str, str]) -> list[str]:
    out = []
    for line in lines:
        for old, new in renames.items():
            line = re.sub(r"(?<![A-Za-z0-9_])" + old + r"(?![A-Za-z0-9_])",
                          new, line)
        out.append(line)
    return out


def _cell_axes():
    """Every (axis, position, cell name, defs, body, probe) the matrix holds,
    as the batched builder needs them."""
    for pos, kinds, defs, body in POS:
        for kind in kinds:
            for spelling, suffix in (("prop", ""), ("meth", "_m()")):
                for recv_kind, recv in (("named", "b"), ("temp", "mk()")):
                    expr = recv + "." + kind + suffix
                    name = f"{pos}__{kind}__{spelling}__{recv_kind}"
                    yield ("pos", pos, name, kind, expr, "", defs, body, None)
    for pos, kinds, body in SELF_POS:
        for kind in kinds:
            for spelling, suffix in (("prop", ""), ("meth", "_m()")):
                expr = "self." + kind + suffix
                name = f"self_{pos}__{kind}__{spelling}__self"
                yield ("self", pos, name, kind, expr, "", (), body, True)
    for pos, kinds, defs, body, after in LOOP_POS:
        for kind in kinds:
            for spelling, suffix in (("prop", ""), ("meth", "_m()")):
                name = f"loop_{pos}__{kind}__{spelling}__local"
                yield ("loop", pos, name, kind, "b." + kind + suffix,
                       "b0." + kind + suffix, defs, (body, after), None)


def _program(axis: str, pos: str, cell: str) -> str:
    """A position's cells share one program, except at module level, where
    the cells would share their variables."""
    return cell if (axis, pos) == ("pos", "module_level") else f"{axis}@{pos}"


def programs() -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for axis, pos, cell, *_rest in _cell_axes():
        out.setdefault(_program(axis, pos, cell), []).append(cell)
    return out


def build(program: str, cells: list[str]) -> Built:
    """One program: the shared prelude plus the cells, each with its own
    top-level names suffixed so they cannot collide. A SELF cell has two line
    ranges: its probe method, spliced into the receiver record, and the
    caller that invokes it."""
    members = [c for c in _cell_axes() if c[2] in cells]
    axis, pos = members[0][0], members[0][1]
    probes: list[str] = []
    tails: list[tuple[str, list[str]]] = []
    for i, (_ax, _pos, name, kind, expr, expr0, defs, body,
            is_self) in enumerate(members):
        tag = "c%d" % i
        if is_self:
            if pos == "ret":
                sig = "    def probe(self) -> " + RT[kind] + ":"
            elif pos == "yield":
                sig = "    def probe(self) -> Iterator[" + RT[kind] + "]:"
            else:
                sig = "    def probe(self) -> None:"
            probe = ["", sig] + _subst(list(body), expr, kind)
            probe = [ln.replace("def probe(", "def probe_%s(" % tag)
                     for ln in probe]
            probes += probe
            cell = ["def main() -> None:", "    b = B()"]
            if pos == "ret":
                cell += ["    v = b.probe_%s()" % tag, "    " + USE[kind]]
            elif pos == "yield":
                cell += ["    for v in b.probe_%s():" % tag,
                         "        " + USE[kind]]
            else:
                cell += ["    b.probe_%s()" % tag]
            tails.append((name, _apply(cell, {"main": "cell_" + tag})))
            continue
        if axis == "loop":
            loop_body, after = body
            block = _subst(list(defs), expr, kind, expr0)
            ren = _renames(block, tag)
            block = _apply(block, ren)
            cell = ["def main() -> None:", "    v = " + expr0]
            if loop_body:
                cell += ["    for _i in range(2):", "        b = B()"]
                cell += _subst(list(loop_body), expr, kind, expr0)
            cell += _subst(list(after), expr, kind, expr0)
            ren["main"] = "cell_" + tag
            tails.append((name, block + _apply(cell, ren)))
            continue
        block = _subst(list(defs), expr, kind)
        ren = _renames(block, tag)
        block = _apply(block, ren)
        if body is None:
            # The module-level position IS top-level code, so it keeps a
            # program of its own and stays at module level.
            cell = ["b = B()", "v = " + expr, USE[kind]]
            tails.append((name, block + cell))
            continue
        cell = ["def main() -> None:", "    b = B()"]
        cell += _subst(list(body), expr, kind)
        ren["main"] = "cell_" + tag
        tails.append((name, block + _apply(cell, ren)))

    lines = _prelude(pos, probes or None)
    if axis == "loop":
        # The loop axis reads its initial value off a MODULE-LEVEL receiver,
        # which every cell of the position shares.
        lines += ["b0 = B()", ""]
    # The spliced probes sit inside the receiver record, well above the
    # callers, so each SELF cell's probe range is found back by its name.
    probe_at: dict[str, list[tuple[int, int]]] = {}
    marks = [(i, m.group(1)) for i, ln in enumerate(lines, start=1)
             if (m := re.match(r"\s+def (probe_c\d+)\(", ln))]
    for k, (ln_no, pname) in enumerate(marks):
        end = marks[k + 1][0] - 1 if k + 1 < len(marks) else ln_no
        if k + 1 == len(marks):
            for j in range(ln_no, len(lines) + 1):
                if lines[j - 1] and not lines[j - 1][0].isspace():
                    break
                end = j
        probe_at[pname] = [(ln_no, end)]
    spans: dict[str, list[tuple[int, int]]] = {}
    for i, (name, block) in enumerate(tails):
        start = len(lines) + 1
        lines += block + ["", ""]
        spans[name] = probe_at.get("probe_c%d" % i, []) + [(start,
                                                            len(lines))]
    return Built("\n".join(lines) + "\n", spans)


SWEEP = Sweep("property_position", programs, build)
