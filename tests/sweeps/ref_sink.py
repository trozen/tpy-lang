"""The SINK x source x reference-KIND x position sweep.

`arg_family.py` covers one sink, the argument. This one covers the others a
reference-typed expression can land in: a borrow local, a reseated local, a
returned borrow, a field write, a tuple element, a receiver the mutation is
applied to, a `yield`, a `match` capture. The kinds are that module's, by name:
a record, a generic record, a user-`Deref` wrapper, the builtin containers and
the recursive-union wrapper.
"""

from __future__ import annotations

import re
from typing import NamedTuple

from sweeps.arg_family import (
    BASE_DEFS, BASE_IMPORTS, FIXTURE, KINDS, Q, SOURCES, _kind_has, _subst)
from sweeps.survey import Built, Sweep

# ---------------------------------------------------------------------------
# The axes.
# ---------------------------------------------------------------------------

# The reference axis, by name out of the arg sweep's kind table. `opt_rec` is
# left out: its sinks behave as the `rec` row behind a narrowing.
KIND_NAMES = ("rec", "gen_rec", "deref_rec", "deref_list", "list_i", "list_r",
              "dict_si", "set_i", "bytearray", "array_i", "ru_wrap")

# How a cell MUTATES through whatever the sink bound, per kind. `@X@` is the
# thing to mutate. The empty entry means the kind has no in-place write at all,
# so every sink that needs one is skipped for it.
MUTATIONS: dict[str, str] = {
    "rec": "@X@.x += 1",
    "gen_rec": "@X@.get().x += 1",
    "deref_rec": "@X@.x = 9",
    "deref_list": "@X@.append(9)",
    "list_i": "@X@.append(9)",
    "list_r": "@X@.append(R(9))",
    "dict_si": "@X@[" + Q + "z" + Q + "] = 9",
    "set_i": "@X@.add(9)",
    "bytearray": "@X@.append(9)",
    "array_i": "@X@[0] = 9",
    "ru_wrap": "",
}

# The source shapes, by name out of the arg sweep's `SOURCES`. Left out
# as the least informative on this axis: `ternary_names` (a join of two seeds, whose sink behaviour is the seed's)
# and `copy_call` (an explicit `copy()`, whose whole point is that it copies).
# `nested_field` goes with them: `obj_field` with one more receiver hop.
SOURCE_NAMES = ("local", "local_last", "param", "narrowed_opt_param",
                "obj_field", "subscript", "dict_subscript", "borrow_method",
                "prop_ref", "prop_own", "narrowed_opt", "own_call",
                "ctor_rvalue", "temp_accessor", "temp_field", "global_name",
                "loop_var", "closure_capture", "subclass_local")

# The two frame positions (generator, async) carry the source shapes that span
# the axis rather than all of them: a
# local at its last use and not, a parameter, a field, an element, a borrowing
# method, an owning call and a global.
FRAME_SOURCES = frozenset({"local", "local_last", "param", "obj_field",
                           "subscript", "borrow_method", "own_call",
                           "global_name"})

# Reading the ORIGINAL back after the sink has bound it: the expression to
# read, or "" where there is nothing to read back (the source was a temporary)
# or where the source shape already carries its own trailing read -- `local`
# and `subclass_local` are exactly the shapes whose trailing read is what
# distinguishes them from `local_last`, so a second one would be noise.
BACK: dict[str, str] = {
    "local": "",
    "local_last": "",
    "subclass_local": "",
    "param": "pv",
    "narrowed_opt_param": "pv",
    "obj_field": "b._v",
    "subscript": "xs[0]",
    "dict_subscript": "d[" + Q + "k" + Q + "]",
    "borrow_method": "b.v_m()",
    "prop_ref": "b.v",
    "prop_own": "",
    "narrowed_opt": "o0",
    "own_call": "",
    "ctor_rvalue": "",
    "temp_accessor": "",
    "temp_field": "",
    "global_name": "G",
    "loop_var": "s0",
    "closure_capture": "s0",
}

# The source shapes a BORROW-OUT sink (`return`, `yield`) can be asked about:
# a parameter, a field, an element, a call. A local's borrow escaping its own
# frame is a different question with a settled answer, and a shape whose
# expression sits inside a `wrap` cannot carry a return at all.
BORROWABLE = frozenset({"param", "obj_field", "subscript", "dict_subscript",
                        "borrow_method", "prop_ref", "prop_own", "own_call",
                        "ctor_rvalue", "temp_accessor", "temp_field",
                        "global_name"})

SOURCE_BY_NAME = {s.name: s for s in SOURCES}


class Sink(NamedTuple):
    """One place a reference-typed source expression can LAND.

    `body` is the cell's subject, with `@SRC@` for the source expression,
    `@MUT:<target>@` for the kind's mutation applied to `<target>`
    (`@MUT:SRC@` applies it to the source expression itself), `@READ:<expr>@`
    for a print of the kind's observation of `<expr>`, and `@BACK@` for the
    read of the ORIGINAL. A line whose placeholders all resolve to nothing is
    dropped.
    """
    name: str
    body: tuple[str, ...]
    pre: tuple[str, ...] = ()
    ret: bool = False           # the cell returns `@TY@`
    need_mut: bool = False      # the kind must have a mutation spelling
    need_field: bool = False    # the kind must be storable in a record field
    borrow_src: bool = False    # only the borrow-out source shapes
    positions: tuple[str, ...] = ()     # restricted to these, else all


SINKS: tuple[Sink, ...] = (
    # The single-assignment borrow local. FIRST in every row on purpose: a
    # sema error here is the SOURCE refusing to produce the kind at all, which
    # is type-invalidity for every other sink, so the whole row leaves in one
    # step instead of eight.
    Sink("decl_alias", ("x = @SRC@", "@MUT:x@", "@BACK@")),
    # The reseatable alias: bound once, then pointed at a second seed.
    Sink("decl_reassigned",
         ("x = @SRC@", "x = s1", "@MUT:x@", "@READ:s1@", "@BACK@"),
         pre=("s1 = @SEED@",)),
    Sink("return_borrow", ("return @SRC@",), ret=True, borrow_src=True),
    Sink("field_write", ("h.f = @SRC@", "@READ:h.f@"), pre=("h = H()",),
         need_field=True),
    Sink("tuple_elem", ("t = (@SRC@, 1)", "@MUT:t[0]@", "@BACK@"),
         need_mut=True),
    # The mutation applied to the source expression itself -- no binding in
    # between, so where only the binding sinks are refused, the binding is
    # what the rule objects to.
    Sink("recv_mut", ("@MUT:SRC@", "@BACK@"), need_mut=True),
    Sink("yield_borrow", ("yield @SRC@",), borrow_src=True,
         positions=("gen",)),
    Sink("match_capture",
         ("match @SRC@:", "    case v:", "        @MUT:v@", "@BACK@"),
         need_mut=True),
)

SINK_BY_NAME = {s.name: s for s in SINKS}


class Position(NamedTuple):
    """Where the cell's BODY lives."""
    name: str
    frame: bool = False     # carries FRAME_SOURCES only
    ctor: bool = False      # the body is an `__init__`
    ret_ok: bool = True     # the cell can return `@TY@`


POSITIONS: tuple[Position, ...] = (
    Position("fn"),
    Position("meth"),
    Position("ctor", ctor=True, ret_ok=False),
    Position("gen", frame=True, ret_ok=False),
    Position("async", frame=True),
    Position("nested"),
)

POSITION_BY_NAME = {p.name: p for p in POSITIONS}

# The holder the `field_write` sink writes into. Its own type, not the arg
# sweep's fixture record, so the write is the cell's only diagnostic.
HOLDER_DEFS = ("class H:", "    f: @TY@", "",
               "    def __init__(self) -> None:", "        self.f = @SEED@",
               "", "")


def _cell_ok(kind_name: str, pos: Position, src, sink: Sink) -> bool:
    kind = KINDS[kind_name]
    if sink.positions and pos.name not in sink.positions:
        return False
    if sink.ret and not pos.ret_ok:
        return False
    if sink.need_mut and not MUTATIONS[kind_name]:
        return False
    if sink.need_field and not kind.fieldable:
        return False
    if sink.borrow_src and src.name not in BORROWABLE:
        return False
    return True


def _cells(kind_name: str, pos: Position) -> list[str]:
    """The program's cells, a source's `decl_alias` one first."""
    kind = KINDS[kind_name]
    return ["%s__%s__%s__%s" % (kind_name, pos.name, name, sink.name)
            for name in SOURCE_NAMES
            if not pos.frame or name in FRAME_SOURCES
            if _kind_has(kind, SOURCE_BY_NAME[name].need)
            for sink in SINKS
            if _cell_ok(kind_name, pos, SOURCE_BY_NAME[name], sink)]


def programs() -> dict[str, list[str]]:
    return {"%s__%s" % (kind, pos.name): _cells(kind, pos)
            for kind in KIND_NAMES for pos in POSITIONS}


# ---------------------------------------------------------------------------
# Emission.
# ---------------------------------------------------------------------------

_MUT = re.compile(r"@MUT:([^@]*)@")
_READ = re.compile(r"@READ:([^@]*)@")


def _obs(kind, expr: str) -> str:
    return kind.obs.replace("@X@", expr)


def _fill(line: str, kind_name: str, src, back: str) -> str:
    """Resolve a template line's placeholders. `@MUT:` and `@READ:` go first
    so a target spelled `SRC` still sees the source expression."""
    kind = KINDS[kind_name]
    mut = MUTATIONS[kind_name]
    line = _MUT.sub(
        lambda m: mut.replace("@X@", src.expr if m.group(1) == "SRC"
                              else m.group(1)) if mut else "", line)
    line = _READ.sub(lambda m: "print(" + _obs(kind, m.group(1)) + ")", line)
    line = line.replace("@BACK@",
                        "print(" + _obs(kind, back) + ")" if back else "")
    line = line.replace("@SRC@", src.expr)
    return _subst(line, kind).rstrip()


def _cell_body(kind_name: str, src, sink: Sink) -> list[str]:
    """The cell's own lines, relative to the body's own indent."""
    back = BACK[src.name]
    out = [_fill(p, kind_name, src, back) for p in src.pre]
    out += [_fill(p, kind_name, src, back) for p in sink.pre]
    depth = 0
    for w in src.wrap:
        out.append("    " * depth + _fill(w, kind_name, src, back))
        depth += 1
    pad = "    " * depth
    for line in sink.body:
        filled = _fill(line, kind_name, src, back)
        if filled.strip():
            out.append(pad + filled)
    out += [_fill(p, kind_name, src, back) for p in src.post]
    return out


def _cell_def(kind_name: str, pos: Position, src, sink: Sink) -> list[str]:
    """One cell's whole definition, at module indent."""
    kind = KINDS[kind_name]
    tag = "%s__%s" % (src.name, sink.name)
    body = _cell_body(kind_name, src, sink)
    params = ["pv: " + _subst(src.param_ty, kind)] if src.param else []
    sig = ", ".join(params)
    ret = kind.ty if sink.ret else "None"
    if pos.ctor:
        head = ["class Ctor_" + tag + ":", "    tag: int32", "",
                "    def __init__(self" + ("" if not sig else ", " + sig)
                + ") -> None:", "        self.tag = 0"]
        return head + ["        " + b for b in body] + ["", ""]
    if pos.name == "meth":
        head = ["    def cell_" + tag + "(self"
                + ("" if not sig else ", " + sig) + ") -> " + ret + ":"]
        return head + ["        " + b for b in body] + [""]
    if pos.name == "gen":
        elem = kind.ty if sink.name == "yield_borrow" else "int32"
        head = ["def cell_" + tag + "(" + sig + ") -> Iterator[" + elem + "]:"]
        # Every other sink needs the body to be a frame without the source
        # being what makes it one, so it opens with a yield of its own.
        lead = [] if sink.name == "yield_borrow" else ["    yield 0"]
        return head + lead + ["    " + b for b in body] + ["", ""]
    if pos.name == "async":
        head = ["async def cell_" + tag + "(" + sig + ") -> " + ret + ":"]
        return head + ["    " + b for b in body] + ["", ""]
    if pos.name == "nested":
        call = "nested_inner(" + ("pv" if src.param else "") + ")"
        # A kind whose observation ignores its subject (the recursive-union
        # wrapper) would drop the call itself if the read were wrapped around
        # it, and the nested def would never be reached.
        consume = ("print(" + _obs(kind, call) + ")"
                   if sink.ret and "@X@" in kind.obs else call)
        head = ["def cell_" + tag + "(" + sig + ") -> None:",
                "    def nested_inner(" + sig + ") -> " + ret + ":"]
        return (head + ["        " + b for b in body]
                + ["    " + consume, "", ""])
    head = ["def cell_" + tag + "(" + sig + ") -> " + ret + ":"]
    return head + ["    " + b for b in body] + ["", ""]


def build(program: str, cells: list[str]) -> Built:
    """One program: the shared fixture plus one body per cell."""
    kind_name, pos_name = program.split("__")
    kind, pos = KINDS[kind_name], POSITION_BY_NAME[pos_name]
    lines: list[str] = list(BASE_IMPORTS)
    if pos.name == "gen":
        lines.append("from typing import Iterator")
    lines += [i for i in kind.imports if i not in lines]
    lines += [""]
    lines += list(BASE_DEFS) + [""]
    lines += list(kind.defs)
    if kind.fieldable:
        lines += [_subst(x, kind) for x in FIXTURE]
    if any(cell.endswith("__field_write") for cell in cells):
        lines += [_subst(x, kind) for x in HOLDER_DEFS]
    if pos.name == "meth":
        lines += ["class Host:", "    tag: int32", "",
                  "    def __init__(self) -> None:", "        self.tag = 0",
                  ""]

    spans: dict[str, list[tuple[int, int]]] = {}
    for cell in cells:
        _kind, _pos, source, sink = cell.split("__")
        start = len(lines) + 1
        lines += _cell_def(kind_name, pos, SOURCE_BY_NAME[source],
                           SINK_BY_NAME[sink])
        spans[cell] = [(start, len(lines))]
    return Built("\n".join(lines) + "\n", spans)


SWEEP = Sweep("ref_sink", programs, build, lead="decl_alias")
