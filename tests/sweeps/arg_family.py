"""The argument-source x parameter-slot x CALLEE-FAMILY sweep.

A cell is one caller function: a source expression passed at a parameter slot,
in a callee that only reads or also MUTATES its parameter, through one callee
family. The same argument at the same slot gets the same answer from every
family; a difference between two columns is a rule or a defect.
"""

from __future__ import annotations

from typing import NamedTuple

from sweeps.survey import Built, Sweep

# Quote and brace characters the cell templates need INSIDE string literals.
# Spelling them inline would close the surrounding literal or collide with the
# `@NAME@` substitution scan, and naming them keeps each row one line.
Q = chr(34)
LB = chr(123)
RB = chr(125)

class Kind(NamedTuple):
    """One argument VALUE TYPE, with the spellings the source shapes need.

    A slot names a kind; the sources ask the kind how to produce a value of
    it. `None` for a spelling means the shape does not exist for this kind and
    every source needing it is skipped.
    """
    ty: str                 # the storage-form annotation
    seed: str               # an owned rvalue of `ty`
    obs: str                # an expression reading `@X@`, for the trailing use
    fieldable: bool = True  # can be a record field / property / method return
    listable: bool = True   # `list[ty]` is constructible
    dictable: bool = True   # `dict[str, ty]` is constructible
    lit: str | None = None      # a non-empty literal of `ty`
    empty: str | None = None    # the empty literal of `ty`
    comp: str | None = None     # a comprehension of `ty`
    ctor: str | None = None     # a constructor rvalue of `ty`
    slc: str | None = None      # a slice of `@X@` yielding `ty`
    view: bool = False          # has a view-returning getter flavour
    fstr: bool = False          # an f-string is a value of `ty`
    sub: str | None = None      # a constructor rvalue of a SUBCLASS of `ty`
    imports: tuple[str, ...] = ()   # what the kind's spellings import
    getter: str | None = None   # what a getter handing out a stored `ty` returns
    defs: tuple[str, ...] = ()      # the kind's own type definitions


# The subclass of `R` the upcast rows are measured with.
SUB_DEFS = ("class Sub(R):", "    def __init__(self, x: int32) -> None:",
            "        super().__init__(x)", "", "")

# The user-`Deref` wrappers: a record whose members are reached through
# `__deref__`, over a record and over a container payload payload.
DEREF_REC_DEFS = ("class DR(Deref[R]):", "    _inner: R", "",
                  "    def __init__(self, x: int32) -> None:",
                  "        self._inner = R(x)", "",
                  "    def __deref__(self) -> R:", "        return self._inner",
                  "", "")
DEREF_LIST_DEFS = ("class DL(Deref[list[int32]]):", "    _inner: list[int32]",
                   "", "    def __init__(self) -> None:",
                   "        self._inner = [1, 2]", "",
                   "    def __deref__(self) -> list[int32]:",
                   "        return self._inner", "", "")

# The recursive-union WRAPPER: a reference type whose payload is a
# member, neither a record nor a container.
WRAPPER_DEFS = ("type Json = None | bool | int32 | str | list[Json]", "", "",
                "def mk_json() -> Own[Json]:", "    j: Json = [1, 2]",
                "    return j", "", "")


KINDS: dict[str, Kind] = {
    "rec": Kind(ty="R", seed="R(1)", obs="@X@.x", ctor="R(7)", sub="Sub(5)",
                defs=SUB_DEFS),
    # A GENERIC record with a record type-arg.
    "gen_rec": Kind(ty="Box[R]", seed="Box(R(1))", obs="@X@.get().x",
                    ctor="Box(R(7))", dictable=False,
                    imports=("from tplib import Box",)),
    "deref_rec": Kind(ty="DR", seed="DR(1)", obs="@X@.x", ctor="DR(7)",
                      defs=DEREF_REC_DEFS),
    "deref_list": Kind(ty="DL", seed="DL()", obs="len(deref(@X@))",
                       ctor="DL()", defs=DEREF_LIST_DEFS),
    "array_i": Kind(ty="Array[int32, 2]", seed="[1, 2]", obs="len(@X@)",
                    lit="[3, 4]", listable=False, dictable=False),
    "ru_wrap": Kind(ty="Json", seed="mk_json()", obs="1", fieldable=False,
                    listable=False, dictable=False, defs=WRAPPER_DEFS),
    "opt_rec": Kind(ty="Optional[R]", seed="R(2)",
                    obs="0 if @X@ is None else @X@.x",
                    listable=False, dictable=False, ctor="R(8)"),
    "list_i": Kind(ty="list[int32]", seed="[1, 2]", obs="len(@X@)",
                   lit="[3, 4]", empty="[]",
                   comp="[i for i in range(2)]", slc="@X@[0:1]"),
    "list_r": Kind(ty="list[R]", seed="[R(1)]", obs="len(@X@)",
                   listable=False, lit="[R(5)]", empty="[]",
                   comp="[R(i) for i in range(2)]", slc="@X@[0:1]"),
    "dict_si": Kind(ty="dict[str, int32]", seed=LB + Q + "a" + Q + ": 1" + RB,
                    obs="len(@X@)", dictable=False,
                    lit=LB + Q + "b" + Q + ": 2" + RB, empty=LB + RB,
                    comp=LB + "k: 1 for k in [" + Q + "c" + Q + "]" + RB),
    "set_i": Kind(ty="set[int32]", seed=LB + "1, 2" + RB, obs="len(@X@)",
                  lit=LB + "3, 4" + RB,
                  comp=LB + "i for i in range(2)" + RB),
    "str": Kind(ty="str", seed=Q + "abc" + Q, obs="len(@X@)",
                lit=Q + "lit" + Q, empty=Q + Q, slc="@X@[0:2]",
                view=True, fstr=True),
    "bytes": Kind(ty="bytes", seed="b" + Q + "ab" + Q, obs="len(@X@)",
                  lit="b" + Q + "xy" + Q, empty="b" + Q + Q, slc="@X@[0:1]"),
    "bytearray": Kind(ty="bytearray", seed="bytearray(b" + Q + "ab" + Q + ")",
                      obs="len(@X@)",
                      ctor="bytearray(b" + Q + "cd" + Q + ")",
                      empty="bytearray()", slc="@X@[0:1]"),
    "i32": Kind(ty="int32", seed="3", obs="@X@", lit="7"),
    "bigint": Kind(ty="int", seed="10", obs="@X@", lit="12"),
    "tup_is": Kind(ty="tuple[int32, str]", seed="(1, " + Q + "a" + Q + ")",
                   obs="@X@[0]", lit="(2, " + Q + "b" + Q + ")"),
    "tup_ri": Kind(ty="tuple[R, int32]", seed="(R(1), 2)", obs="@X@[1]",
                   lit="(R(3), 4)", getter="tuple[auto_readonly[R], int32]"),
    "uni_rec": Kind(ty="R | Other", seed="R(1)", obs="1", ctor="R(6)"),
    "uni_vals": Kind(ty="int32 | str", seed="3", obs="1", lit="5"),
    "proto_p": Kind(ty="Impl2", seed="Impl2()", obs="@X@.ping()",
                    ctor="Impl2()"),
    "callable": Kind(ty="Callable[[int32], int32]", seed="fn_id",
                     obs="@X@(1)", listable=False, dictable=False,
                     lit="lambda q: q"),
}


class Slot(NamedTuple):
    """One parameter slot: its annotation, the kind a source must produce for
    it, and the write a MUTATING callee body makes through it (`None` where a
    write is not expressible, so the slot has only the read half)."""
    name: str
    ann: str
    kind: str
    mut: tuple[str, ...] = ()
    # An OPEN type-parameter slot exists only where the callee can declare
    # one, so the non-generic columns report `n/a` rather than a verdict.
    generic_only: bool = False


SLOTS: tuple[Slot, ...] = (
    Slot("rec", "R", "rec", ("p.x += 1",)),
    Slot("rec_ro", "readonly[R]", "rec"),
    Slot("rec_own", "Own[R]", "rec", ("p.x += 1",)),
    Slot("rec_opt", "Optional[R]", "opt_rec"),
    Slot("gen_rec", "Box[R]", "gen_rec", ("p.get().x += 1",)),
    Slot("deref_rec", "DR", "deref_rec", ("p.x = 9",)),
    Slot("deref_list", "DL", "deref_list", ("p.append(9)",)),
    Slot("array_i", "Array[int32, 2]", "array_i", ("p[0] = 9",)),
    Slot("ru_wrap", "Json", "ru_wrap"),
    Slot("list_i", "list[int32]", "list_i", ("p.append(9)",)),
    Slot("list_i_ro", "readonly[list[int32]]", "list_i"),
    Slot("list_i_own", "Own[list[int32]]", "list_i", ("p.append(9)",)),
    Slot("list_r", "list[R]", "list_r", ("p.append(R(9))",)),
    Slot("dict_si", "dict[str, int32]", "dict_si",
         ("p[" + Q + "z" + Q + "] = 9",)),
    Slot("set_i", "set[int32]", "set_i", ("p.add(9)",)),
    Slot("str", "str", "str"),
    Slot("str_own", "Own[str]", "str"),
    Slot("strview", "StrView", "str"),
    Slot("bytes", "bytes", "bytes"),
    Slot("bytearray", "bytearray", "bytearray", ("p.append(9)",)),
    Slot("i32", "int32", "i32"),
    Slot("bigint", "int", "bigint"),
    Slot("tup_is", "tuple[int32, str]", "tup_is"),
    Slot("tup_ri", "tuple[R, int32]", "tup_ri"),
    Slot("uni_rec", "R | Other", "uni_rec"),
    Slot("uni_vals", "int32 | str", "uni_vals"),
    Slot("proto_p", "P2", "proto_p"),
    Slot("callable", "Callable[[int32], int32]", "callable"),
    Slot("span_i", "Span[int32]", "list_i", ("p[0] = 9",)),
    Slot("open_t", "T", "i32", generic_only=True),
)


class Source(NamedTuple):
    """One argument EXPRESSION shape.

    `need` names the kind spelling the shape consumes, so a shape is skipped
    where the kind cannot produce it. `pre` / `post` are body lines at the
    call's own indent; `wrap` lines open a construct (a loop, an `if`, a
    nested `def`) and push the call one level deeper.
    """
    name: str
    expr: str
    need: str = ""
    defs: tuple[str, ...] = ()
    pre: tuple[str, ...] = ()
    wrap: tuple[str, ...] = ()
    post: tuple[str, ...] = ()
    param: bool = False
    param_ty: str = "@TY@"      # the parameter's annotation when `param`


# `@SEED@` / `@TY@` / `@LIT@` / `@EMPTY@` / `@COMP@` / `@CTOR@` / `@SLICE@`
# come from the kind; `@OBS_x@` reads the local `x`.
SOURCES: tuple[Source, ...] = (
    # A local read AGAIN after the call: never a move candidate.
    Source("local", "s0", pre=("s0 = @SEED@",), post=("print(@OBS_s0@)",)),
    # ... and the same local at its LAST use, which is.
    Source("local_last", "s0", pre=("s0 = @SEED@",)),
    # A SUBCLASS instance at the base-typed slot: the upcast rows.
    Source("subclass_local", "s0", need="sub", pre=("s0 = @SUB@",),
           post=("print(@OBS_s0@)",)),
    Source("param", "pv", param=True),
    # An Optional PARAMETER proven non-None: the pointer-repr borrow binding
    # (`T*`), where the narrowed local above is a value-repr slot.
    Source("narrowed_opt_param", "pv", need="field", param=True,
           param_ty="Optional[@TY@]", wrap=("if pv is not None:",)),
    Source("obj_field", "b._v", need="field", pre=("b = B()",)),
    Source("nested_field", "w.inner._v", need="field", pre=("w = W()",)),
    Source("subscript", "xs[0]", need="list", pre=("xs = [@SEED@]",)),
    Source("dict_subscript", "d[" + Q + "k" + Q + "]", need="dict",
           pre=("d = " + LB + Q + "k" + Q + ": @SEED@" + RB,)),
    Source("borrow_method", "b.v_m()", need="field", pre=("b = B()",)),
    Source("prop_ref", "b.v", need="field", pre=("b = B()",)),
    Source("prop_own", "b.v_own", need="field", pre=("b = B()",)),
    Source("prop_opt", "b.v_opt", need="field", pre=("b = B()",)),
    Source("prop_view", "b.v_view", need="view", pre=("b = B()",)),
    Source("own_call", "mk()", need="field"),
    Source("ctor_rvalue", "@CTOR@", need="ctor"),
    Source("temp_accessor", "mk_b().v", need="field"),
    # The FIELD of a call rvalue, beside the property above.
    Source("temp_field", "mk_b()._v", need="field"),
    Source("literal", "@LIT@", need="lit"),
    Source("empty_literal", "@EMPTY@", need="empty"),
    Source("comprehension", "@COMP@", need="comp"),
    Source("ternary_names", "s0 if cond() else s1",
           pre=("s0 = @SEED@", "s1 = @SEED@")),
    Source("ternary_calls", "mk() if cond() else mk()", need="field"),
    # A narrowed Optional local: the name is the OPTIONAL's, proven non-None.
    Source("narrowed_opt", "o0", need="field",
           pre=("o0: Optional[@TY@] = @SEED@",),
           wrap=("if o0 is not None:",)),
    Source("none_lit", "None"),
    Source("fstring", "f" + Q + "v" + LB + "s0" + RB + Q, need="fstr",
           pre=("s0 = @SEED@",)),
    Source("slice_expr", "@SLICE_s0@", need="slice", pre=("s0 = @SEED@",)),
    Source("copy_call", "copy(s0)", pre=("s0 = @SEED@",),
           post=("print(@OBS_s0@)",)),
    Source("global_name", "G", need="field"),
    Source("loop_var", "s0", need="list",
           pre=("xs = [@SEED@, @SEED@]",), wrap=("for s0 in xs:",)),
    Source("dict_items_value", "s0", need="dict",
           pre=("d = " + LB + Q + "k" + Q + ": @SEED@" + RB,),
           wrap=("for dk0, s0 in d.items():",)),
    # A name captured by a nested def, the call inside it.
    Source("closure_capture", "s0", pre=("s0 = @SEED@",),
           wrap=("def inner() -> None:",), post=("inner()",)),
)


class Family(NamedTuple):
    """One CALLEE family: the fixture that declares it, and the call that
    reaches it. Every family's callee body is the same text, so a verdict
    difference between two columns is a difference between their argument
    tables.

    The columns share one program, so the callee names are distinct, the
    method names too: no column's record may conform to another's protocol.
    """
    name: str
    defs: tuple[str, ...]
    call: tuple[str, ...]
    head: tuple[str, ...] = ()      # cell-function preamble (receiver, ...)
    params: tuple[str, ...] = ()    # extra cell-function parameters
    args: tuple[str, ...] = ()      # ... and what the cell's driver passes
    imports: tuple[str, ...] = ()
    open_t: bool = False            # may carry an open type-parameter slot


FAMILIES: tuple[Family, ...] = (
    Family("fn",
           defs=("def take(p: @SLOT@) -> None:", "    @BODY@", ""),
           call=("take(@ARG@)",)),
    Family("gen",
           defs=("def take[T](x: T, p: @SLOT@) -> None:", "    print(x)",
                 "    @BODY@", ""),
           call=("take(1, @ARG@)",), open_t=True),
    Family("meth",
           defs=("class Taker:", "    tag: int32", "",
                 "    def __init__(self) -> None:", "        self.tag = 0",
                 "", "    def take_meth(self, p: @SLOT@) -> None:",
                 "        @BODY@", ""),
           head=("t = Taker()",), call=("t.take_meth(@ARG@)",)),
    Family("static",
           defs=("class Holder:", "    @staticmethod",
                 "    def take_static(p: @SLOT@) -> None:", "        @BODY@",
                 ""),
           call=("Holder.take_static(@ARG@)",)),
    Family("ctor",
           defs=("class Take:", "    tag: int32", "",
                 "    def __init__(self, p: @SLOT@) -> None:",
                 "        self.tag = 0", "        @BODY@", ""),
           call=("k0 = Take(@ARG@)", "print(k0.tag)")),
    # A constructor inside a second owning constructor, converted to an
    # `Own[@dynamic P]` slot on the way.
    Family("nested",
           imports=("from tplib import Box, Rc",),
           defs=("@dynamic", "class DynP(Protocol):",
                 "    def ping(self) -> int32: ...", "", "",
                 "class KNested:", "    tag: int32", "",
                 "    def __init__(self, p: @SLOT@) -> None:",
                 "        self.tag = 0", "        @BODY@", "",
                 "    def ping(self) -> int32:", "        return self.tag",
                 ""),
           call=("rc: Rc[Box[DynP]] = Rc.new(Box(KNested(@ARG@)))",
                 "print(rc.get().get().ping())")),
    Family("proto",
           defs=("class Reader(Protocol):",
                 "    def take_proto(self, p: @SLOT@) -> None: ...", "", "",
                 "class Impl:", "    tag: int32", "",
                 "    def __init__(self) -> None:", "        self.tag = 0",
                 "", "    def take_proto(self, p: @SLOT@) -> None:",
                 "        @BODY@", ""),
           params=("pp: Reader",), args=("Impl()",),
           call=("pp.take_proto(@ARG@)",)),
    Family("genrec",
           # The type parameter arrives as `Own[T]`, so the record's own
           # constructor does not add a copy warning to every cell in this
           # column and bury the cell's own diagnostic.
           defs=("class GR[T]:", "    t: T", "",
                 "    def __init__(self, t: Own[T]) -> None:",
                 "        self.t = t",
                 "", "    def take_genrec(self, p: @SLOT@) -> None:",
                 "        @BODY@", ""),
           head=("g = GR(1)",), call=("g.take_genrec(@ARG@)",), open_t=True),
)

FAMILY_BY_NAME = {f.name: f for f in FAMILIES}

# The generic column has most of the refused cells, and each costs another
# analysis of its program when the table is rewritten.
GROUPS: dict[str, tuple[str, ...]] = {
    "gen": ("gen",),
    "main": ("fn", "meth", "static", "ctor", "nested", "proto", "genrec"),
}

BASE_IMPORTS = (
    "from typing import Callable, Optional, Protocol",
    "from tpy import (Array, Deref, Own, Span, StrView, auto_readonly, copy, deref, dynamic,"
    " int32, readonly)",
)

# The records every cell shares. `Other` and `P2`/`Impl2` are spliced in only
# where a slot names them, so an unrelated program does not carry their
# diagnostics.
BASE_DEFS = (
    "class R:",
    "    x: int32",
    "",
    "    def __init__(self, x: int32) -> None:",
    "        self.x = x",
    "",
    "",
    "def cond() -> bool:",
    "    return True",
    "",
    "",
    "def fn_id(n: int32) -> int32:",
    "    return n",
    "",
)

OTHER_DEFS = ("class Other:", "    y: int32", "",
              "    def __init__(self, y: int32) -> None:", "        self.y = y",
              "", "")

PROTO_DEFS = ("class P2(Protocol):", "    def ping(self) -> int32: ...", "",
              "", "class Impl2:", "    n: int32", "",
              "    def __init__(self) -> None:", "        self.n = 1", "",
              "    def ping(self) -> int32:", "        return self.n", "")

# The FIXTURE record: one field of the program's kind plus a getter per
# flavour the property sweep distinguishes, so the field / property /
# borrow-method / temporary-receiver sources all read the same storage.
FIXTURE = (
    "class B:",
    "    _v: @TY@",
    "",
    "    def __init__(self) -> None:",
    "        self._v = @SEED@",
    "",
    "    @property",
    "    def v(self) -> @GETTER@:",
    "        return self._v",
    "",
    "    @property",
    "    def v_own(self) -> Own[@TY@]:",
    "        return @SEED@",
    "",
    "    @property",
    "    def v_opt(self) -> Optional[@GETTER@]:",
    "        return self._v",
    "",
    "    def v_m(self) -> @TY@:",
    "        return self._v",
    "",
    "",
    "class W:",
    "    inner: B",
    "",
    "    def __init__(self) -> None:",
    "        self.inner = B()",
    "",
    "",
    "def mk() -> Own[@TY@]:",
    "    return @SEED@",
    "",
    "",
    "def mk_b() -> Own[B]:",
    "    return B()",
    "",
    "",
    "G: @TY@ = @SEED@",
    "",
)

VIEW_GETTER = ("    @property", "    def v_view(self) -> StrView:",
               "        return self._v", "")


def _kind_has(kind: Kind, need: str) -> bool:
    return {
        "": True,
        "field": kind.fieldable,
        "list": kind.listable,
        "dict": kind.dictable,
        "lit": kind.lit is not None,
        "empty": kind.empty is not None,
        "comp": kind.comp is not None,
        "ctor": kind.ctor is not None,
        "slice": kind.slc is not None,
        "view": kind.view,
        "fstr": kind.fstr,
        "sub": kind.sub is not None,
    }[need]


def _subst(text: str, kind: Kind) -> str:
    out = text.replace("@TY@", kind.ty).replace("@SEED@", kind.seed)
    out = out.replace("@GETTER@", kind.getter or kind.ty)
    out = out.replace("@LIT@", kind.lit or "").replace("@EMPTY@",
                                                       kind.empty or "")
    out = out.replace("@COMP@", kind.comp or "")
    out = out.replace("@CTOR@", kind.ctor or "")
    out = out.replace("@SUB@", kind.sub or "")
    for name in ("s0", "s1"):
        out = out.replace("@OBS_" + name + "@", kind.obs.replace("@X@", name))
        out = out.replace("@SLICE_" + name + "@",
                          (kind.slc or "").replace("@X@", name))
    return out


# ---------------------------------------------------------------------------
# The matrix.
# ---------------------------------------------------------------------------

class Program(NamedTuple):
    slot: Slot
    mut: bool
    group: str


def _programs() -> dict[str, Program]:
    return {"%s__%s__%s" % (slot.name, "mut" if mut else "ro", group): Program(slot, mut, group)
            for slot in SLOTS for mut in (False, True) if slot.mut or not mut
            for group in GROUPS
            if not slot.generic_only or any(FAMILY_BY_NAME[f].open_t for f in GROUPS[group])}


def _cells(program: Program) -> list[str]:
    """The program's cells, a source's free-function one first."""
    slot, kind = program.slot, KINDS[program.slot.kind]
    families = [f for f in GROUPS[program.group]
                if not slot.generic_only or FAMILY_BY_NAME[f].open_t]
    return ["%s__%s__%s__%s" % (slot.name, "mut" if program.mut else "ro", source.name, family)
            for source in SOURCES if _kind_has(kind, source.need) for family in families]


def programs() -> dict[str, list[str]]:
    return {name: _cells(program) for name, program in _programs().items()}


def build(name: str, cells: list[str]) -> Built:
    program = _programs()[name]
    pairs = [tuple(cell.rsplit("__", 2)[1:]) for cell in cells]
    text, cell_lines, family_lines = _build_program(*program, pairs)
    # The callee fixture its column declares is part of a cell's answer: an
    # `Own` parameter that is never consumed warns at the signature.
    return Built(text, {cell: [cell_lines[pair], family_lines[pair[1]]]
                        for cell, pair in zip(cells, pairs)})


def _build_program(slot: Slot, mut: bool, group: str,
                   cells: list[tuple[str, str]]) -> tuple[
                       str, dict[tuple[str, str], tuple[int, int]],
                       dict[str, tuple[int, int]]]:
    """One program: the shared fixture, one callee fixture per family in the
    group, and one caller function per cell."""
    kind = KINDS[slot.kind]
    body = list(slot.mut) if mut else ["pass"]
    fams = [FAMILY_BY_NAME[f] for f in GROUPS[group]]
    fams = [f for f in fams if not slot.generic_only or f.open_t]
    used = {fam for _src, fam in cells}

    lines: list[str] = list(BASE_IMPORTS)
    # Only what the cells present actually need: a one-cell program built for
    # a sema check must not drag in a column's library imports.
    for fam in fams:
        if fam.name not in used:
            continue
        lines += [i for i in fam.imports if i not in lines]
    lines += [i for i in kind.imports if i not in lines]
    lines += [""]
    lines += list(BASE_DEFS) + [""]
    lines += list(kind.defs)
    if slot.kind == "uni_rec":
        lines += list(OTHER_DEFS)
    if slot.kind == "proto_p":
        lines += list(PROTO_DEFS)
    if kind.fieldable:
        fixture = list(FIXTURE)
        if kind.view:
            fixture = fixture[:fixture.index("    def v_m(self) -> @TY@:")]
            fixture += list(VIEW_GETTER)
            fixture += ["    def v_m(self) -> @TY@:", "        return self._v",
                        "", ""]
            fixture += FIXTURE[FIXTURE.index("class W:"):]
        lines += [_subst(x, kind) for x in fixture]

    family_lines: dict[str, tuple[int, int]] = {}
    for fam in fams:
        if fam.name not in used:
            continue
        start = len(lines) + 1
        for line in fam.defs:
            if "@BODY@" in line:
                pad = line[:len(line) - len(line.lstrip())]
                lines += [pad + b for b in body]
            else:
                lines.append(line.replace("@SLOT@", slot.ann))
        family_lines[fam.name] = (start, len(lines))

    cell_lines: dict[tuple[str, str], tuple[int, int]] = {}
    by_name = {s.name: s for s in SOURCES}
    for source, family in cells:
        src, fam = by_name[source], FAMILY_BY_NAME[family]
        start = len(lines) + 1
        params = list(fam.params) + (
            ["pv: " + _subst(src.param_ty, kind)] if src.param else [])
        lines += ["def cell_%s__%s(%s) -> None:"
                  % (source, family, ", ".join(params))]
        lines += ["    " + h for h in fam.head]
        lines += ["    " + _subst(p, kind) for p in src.pre]
        depth = 1 + len(src.wrap)
        for i, w in enumerate(src.wrap):
            lines += ["    " * (1 + i) + _subst(w, kind)]
        arg = _subst(src.expr, kind)
        lines += ["    " * depth + c.replace("@ARG@", arg) for c in fam.call]
        lines += ["    " + _subst(p, kind) for p in src.post]
        # The driver, for the cells whose PARAMETERS carry a check of their
        # own: a protocol-typed parameter has its conformance verdict only
        # where a conformer is passed, and a value parameter its type check.
        # Kept inside a function rather than at module level so the whole
        # program stays surveyable.
        call_args = list(fam.args) + ([kind.seed] if src.param else [])
        if call_args:
            lines += ["", "", "def drive_%s__%s() -> None:" % (source, family),
                      "    cell_%s__%s(%s)" % (source, family,
                                               ", ".join(call_args))]
        lines += ["", ""]
        cell_lines[(source, family)] = (start, len(lines))
    return "\n".join(lines) + "\n", cell_lines, family_lines


SWEEP = Sweep("arg_family", programs, build, lead="fn")
