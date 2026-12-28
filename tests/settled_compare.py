"""Holds each module's settled types (`TpyModule.settled_types`,
`tpyc/sema/settled.py`) to what they must be, for every module a case
generates.

Over every number literal reachable from the module's sema roots:

- presence: a record, or a part of a fold whose root (or, for a written
  default, its landing's twin) has one; a fold part with a record fails, as
  does a root that is not above its part.
  Two boundaries for one literal only in the closed list: a chained
  comparison's middle, a tuple-literal membership needle, an augmented
  subscript key, a written default (one per landing);
- a record that names no type (a slot left a union, tuple or container, a
  width that cannot hold the literal: the parity invariant) fails, a fold
  root's too; an undecided union element passes only as an element of a
  container literal, repeat or comprehension at a union element slot
  (pinned in harness/settled_types);
- the sweep: every literal-valued operator / select node and every
  expression typed by a literal or a pending type answers (a record, a fold
  part, or a resolved read);
- the sweep asks through the readers sema's consumers use (`_Readers`);
  `expr_type` of an expression that is no literal's value and was left
  settled is sema's own type for it, and of a cast over a literal (or a
  call a macro replaced by one) that literal's answer;
- a whole tuple literal's record names a tuple type of its arity, each
  element with a record of its own at a type that offers that record's;
- a comparison operand's record names its own type or the number type of the
  other side;
- pins: `# tpyc: settled(<value>: <type>)` pins the final type of each
  literal of that value on its line (`<type> & <type>` for a literal whose
  boundaries disagree, `undecided` for an undecided element);
- a gap write the check's own record refused and disagrees with fails,
  except the designed pair (a container resolution under the check's
  element record, an undecided proposal); a trial's refusals are its own,
  dropped with it;
- compared with the old lowering's literal types where it types the
  literal, outside the positions it builds differently by design
  (`pin_of`): `settled_compare_thir.py`, which goes with the old lowering.
  A read is not compared: the old lowering types it by the same written
  type, a literal's or a pending one, the settled type stands beside.

Literals no position takes as a value are excluded: under a type argument,
in a call a macro replaced, an unjudged default (`excluded`).

`SETTLED_MUTATE=<row>:drop|wrong` (test side) drops the writes of one
writer row, or writes a wrong width: every row's mutation must fail a case.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any, NamedTuple

import settled_compare_thir
from tpyc.identity_map import IdentityMap
from tpyc.parse import nodes as P
from tpyc.parse.parser import split_source_lines
from tpyc.sema import settled as S
from tpyc.sema.landings import union_members
from tpyc.sema.number_compare import own_number_type
from tpyc.typesys import (INT8, INT64, AnyType, IntLiteralType, LiteralType,
                          OptionalType, SlotKind, TpyType, TupleType, UnionType,
                          contains_type_param, is_any_float_type,
                          is_integer_type, is_number_literal, unwrap_own)

# ---------------------------------------------------------------- the hook

# On a context: the gap writes the check's own record refused, disagreeing.
_REFUSED = "_settled_refused"
_WRITE = S.write
_MUTATE = os.environ.get("SETTLED_MUTATE")


def _designed(old: S.Settled, new: S.Settled) -> bool:
    """A refusal by design: a container resolution under the check's
    element record, or an undecided proposal."""
    return new.kind is S.Kind.RESOLUTION or new.slot == S.UNDECIDED


def _mutated(st: S.Settled) -> S.Settled | None:
    row, mode = _MUTATE.rsplit(":", 1)  # type: ignore[union-attr]
    if st.row != row and not (row.endswith("*") and st.row.startswith(row[:-1])):
        return st
    if mode == "drop":
        return None
    slot = st.slot if isinstance(st.slot, (str, tuple)) else S.peel(st.slot)
    return st._replace(slot=INT8 if slot != INT8 else INT64)


def _write(ctx, boundary, path, st, *, standing, gated=True):
    if _MUTATE:
        st = _mutated(st)
        if st is None:
            return
    if not standing and not ctx.at_query and not ctx.trial_depth:
        old = S.recorded(ctx, boundary, path)
        if (S.check_stands(ctx, old)
                and old.slot != st.slot and not _designed(old, st)):
            vars(ctx).setdefault(_REFUSED, []).append((old, st))
    _WRITE(ctx, boundary, path, st, standing=standing, gated=gated)


# Hooked for good: a compile server analyzes library modules before any case
# runs.
S.write = _write

# ---------------------------------------------------------------- the tree


def _is_node(o: Any) -> bool:
    return P.is_parse_node(o) and not isinstance(o, TpyType)


def _children(o: Any) -> Iterator[tuple[str, Any]]:
    return P.field_nodes(o)


def _roots(ctx, module) -> list:
    roots = [*module.top_level_stmts, *module.functions,
             *(m for r in module.all_records() for m in r.methods),
             # a field's written default: its landings analyze copies
             *(f.default_expr for r in module.all_records() for f in r.fields)]
    for ri in ctx.registry.records.values():
        if ctx.module_name in (ri.defining_module, ri.module):
            roots.extend(f.default_expr for f in ri.class_constants.values()
                         if f.default_expr is not None)
    for role in SlotKind:
        roots.extend(landing.node
                     for _o, _k, landing in ctx.default_landings.of_role(role)
                     if landing.module == ctx.module_name)
    return [r for r in roots if r is not None]


class Tree(NamedTuple):
    order: list
    # node -> (parent, field)
    parents: IdentityMap
    toplevel: set


def _walk(ctx, module) -> Tree:
    parents: IdentityMap = IdentityMap()
    seen: set[int] = set()
    order = []
    stack = _roots(ctx, module)
    while stack:
        o = stack.pop()
        if id(o) in seen or not _is_node(o):
            continue
        seen.add(id(o))
        order.append(o)
        for name, x in _children(o):
            if x not in parents:
                parents[x] = (o, name)
            stack.append(x)
    toplevel: set[int] = set()
    todo = list(module.top_level_stmts)
    while todo:
        o = todo.pop()
        if id(o) in toplevel or not _is_node(o):
            continue
        toplevel.add(id(o))
        if not isinstance(o, (P.TpyFunction, P.TpyLambda)):
            todo.extend(x for _n, x in _children(o))
    return Tree(order, parents, toplevel)


def _up(tree: Tree, node: Any) -> tuple[Any, str] | None:
    """The first parent that is no coercion, with the field it holds the
    node in."""
    p = tree.parents.get(node)
    while p is not None and isinstance(p[0], P.TpyCoerce):
        p = tree.parents.get(p[0])
    return p


def excluded(tree: Tree, lit: Any) -> str | None:
    """Not a value position: under a type-argument subscript, in a call a
    macro replaced (its head, nested heads included), an unjudged default."""
    cur = lit
    while True:
        p = tree.parents.get(cur)
        if p is None:
            return None
        par, fld = p
        if isinstance(par, P.TpySubscript) and fld == "index":
            return "type argument"
        if getattr(par, "macro_expansion", None) is not None:
            return "macro call"
        if isinstance(par, P.TpyFunction) and fld == "defaults":
            return "unjudged default"
        # A lambda is no value position of its own: a macro call holding it
        # still drops it.
        if isinstance(par, (P.TpyFunction, P.TpyStmt)):
            return None
        cur = par


# ---------------------------------------------------------------- positions

_ELEMENT_ROLES = ("elements", "keys", "values", "element_expr", "key_expr",
                  "value_expr")


def multi_ok(recs: list) -> bool:
    """The closed list of literals with two boundaries: a chained
    comparison's middle (the right operand of one comparison, the left of
    the next), a tuple-literal membership needle (one operand per pair of
    one test), an augmented subscript key (the getter's and the setter's
    of one subscript), a written default (one per landing)."""
    places = {(id(h), r): (h, r) for h, r, _p, _e in recs}
    holders = [h for h, _r in places.values()]
    roles = [r for _h, r in places.values()]
    if (len(places) == 2 and all(isinstance(h, P.TpyBinOp)
                                 and h.op in S.COMPARE_OPS for h in holders)
            and sorted(r[0] for r in roles) == ["left", "right"]):
        return True
    one = all(h is holders[0] for h in holders)
    if (one and isinstance(holders[0], P.TpyBinOp)
            and holders[0].op in ("in", "not in")
            and all(r[0] == "operands" for r in roles)):
        return True
    if (one and isinstance(holders[0], P.TpySubscript)
            and all(r[0] in ("index", "args") for r in roles)):
        return True
    return all(r == ("default", None) for r in roles)


def undecided_ok(holder: Any, role: Any, e: Any) -> bool:
    """An undecided record is pinned only as an element of a container
    literal, repeat or comprehension at a union element slot."""
    return (role[0] in _ELEMENT_ROLES and isinstance(
        holder, (P.TpyArrayLiteral, P.TpySetLiteral, P.TpyDictLiteral,
                 P.TpyListRepeat, P.TpyListComprehension,
                 P.TpySetComprehension, P.TpyDictComprehension))
            and e.via is not None)


def pin_of(ctx, tree: Tree, holder: Any, role: Any, path: tuple,
           lit: Any) -> str | None:
    """The positions the old lowering builds differently by design: never
    compared with it. Keyed on the position and sema's facts, never
    on the record."""
    r = role[0]
    if isinstance(holder, P.TpyBinOp):
        if holder.op in S.COMPARE_OPS and r in ("left", "right"):
            return "comparison operand"
        if holder.op in ("in", "not in") and r == "left":
            return "membership needle"
        if r == "operands":
            return "tuple pair"
        if holder.op in ("&&", "||"):
            return "and / or arm"
        t = ctx.expr_types.get(holder)
        if r in ("left", "right") and isinstance(t, IntLiteralType) and t.value is None:
            return "operation without a value"
    if isinstance(holder, P.TpySlice):
        return "slice bound"
    if isinstance(holder, P.TpySubscript):
        if r == "index":
            ot = ctx.expr_types.get(holder.obj)
            if ot is not None and isinstance(S.peel(ot), TupleType):
                return "constant tuple index"
        if r == "obj":
            return "tuple-literal subscript object"
    if (isinstance(holder, P.TpyFString) or r == "test"
            or (isinstance(holder, P.TpyUnaryOp) and holder.op in ("!", "not"))):
        return "no slot"
    if (isinstance(holder, P.TpyCall) and isinstance(holder.func, P.TpyName)
            and holder.func.name == "print"):
        return "no slot"
    if isinstance(holder, P.TpyIfExpr) and r in ("then_expr", "else_expr"):
        if _equal_arms(holder):
            return "equal-literal arms"
    # The select itself the old lowering builds at its arms' type; as a
    # unary operator's receiver that is the type it takes.
    if (isinstance(lit, P.TpyIfExpr) and _equal_arms(lit)
            and not isinstance(holder, P.TpyUnaryOp)):
        return "equal-literal arms"
    if isinstance(holder, P.TpyNamedExpr):
        return "walrus value"
    if path:
        tup = _tuple_of(tree, lit, path)
        if isinstance(tup, P.TpyTupleLiteral):
            if _built_concrete(ctx, tup, path):
                return "tuple sema built"
            up = tree.parents.get(tup)
            if up is not None and isinstance(up[0], P.TpyCoerce):
                return "tuple converted whole"
            if _declared_differs(ctx, tree, holder, role, path, lit):
                return "tuple converted whole"
    if (isinstance(holder, P.TpyListRepeat) and r == "elements"
            and id(holder) in tree.toplevel):
        return "module-level repeat"
    if ((isinstance(holder, P.TpyListRepeat) and r == "count")
            or isinstance(holder, P.TpyExprStmt)):
        return "no slot"
    return None


def _equal_arms(select: Any) -> bool:
    a, b = select.then_expr, select.else_expr
    return (isinstance(a, (P.TpyIntLiteral, P.TpyFloatLiteral))
            and type(a) is type(b) and a.value == b.value)


def _tuple_of(tree: Tree, lit: Any, path: tuple) -> Any:
    """The tuple literal `path` reaches `lit` from."""
    cur = lit
    for _ in path:
        p = _up(tree, cur)
        if p is None:
            return None
        cur = p[0]
    return cur


def _built_concrete(ctx, tup: Any, path: tuple) -> bool:
    """Sema built the tuple itself: its analyzed element type at `path`
    is already concrete."""
    t = ctx.expr_types.get(tup)
    et = S.peel(t) if t is not None else None
    for j in path:
        if not isinstance(et, TupleType) or j >= len(et.element_types):
            return False
        et = S.peel(et.element_types[j])
    return et is not None and not S.is_number_literal_type(et)


def _declared_differs(ctx, tree: Tree, holder: Any, role: Any, path: tuple,
                      lit: Any) -> bool:
    """A tuple literal at a call parameter, subscript key or return the old
    lowering builds at the literal's own types and converts whole: a tuple
    the declared slot read off the holder offers (itself, an Optional's
    payload, a union member) holds the literal at another type than its
    natural one."""
    slot = _declared_slot(ctx, tree, holder, role)
    if slot is None:
        return False
    natural = str(S.natural(ctx, lit))
    return any(str(S.peel(t)) != natural for t in _at_path(slot, path))


def _at_path(slot: TpyType, path: tuple) -> list[TpyType]:
    """The element types at `path` of each tuple `slot` offers."""
    if not path:
        return [slot]
    s = S.peel(unwrap_own(slot))
    if isinstance(s, OptionalType):
        return _at_path(s.inner, path)
    if isinstance(s, UnionType):
        return [t for m in s.members for t in _at_path(m, path)]
    if isinstance(s, TupleType) and path[0] < len(s.element_types):
        return _at_path(s.element_types[path[0]], path[1:])
    return []


def _declared_slot(ctx, tree: Tree, holder: Any, role: Any) -> TpyType | None:
    r, k = role
    if r == "param" and isinstance(holder, (P.TpyCall, P.TpyMethodCall)):
        fi = holder.resolved_function_info
        if fi is not None and isinstance(k, int) and k < len(fi.params):
            return fi.params[k].type
    if r == "index" and isinstance(holder, P.TpySubscript):
        fi = holder.dunder(P.SubscriptDunder(k))
        if fi is not None and fi.params:
            return fi.params[0].type
    if r == "value" and isinstance(holder, P.TpyReturn):
        cur = holder
        while (p := tree.parents.get(cur)) is not None:
            cur = p[0]
            if isinstance(cur, P.TpyFunction):
                return cur.return_type
    return None


# ---------------------------------------------------------------- pins

_PIN = re.compile(r"\bsettled\(\s*([^:()]+?)\s*:\s*([^()]+?)\s*\)")


def parse_pins(source: str) -> dict[int, list[tuple[str, frozenset[str]]]]:
    """`# tpyc: settled(<value>: <type>[ & <type>])` per line; on a
    comment-only line it applies to the next line."""
    out: dict[int, list[tuple[str, frozenset[str]]]] = {}
    for lineno, line in enumerate(split_source_lines(source), start=1):
        m = re.search(r"#\s*tpyc:\s", line)
        if m is None:
            continue
        at = lineno + 1 if line.lstrip().startswith("#") else lineno
        for value, types in _PIN.findall(line[m.end():]):
            out.setdefault(at, []).append(
                (value, frozenset(t.strip() for t in types.split("&"))))
    return out


# ---------------------------------------------------------------- the check

class Found(NamedTuple):
    line: int
    what: str


def _line(o: Any) -> int:
    return o.loc.line if getattr(o, "loc", None) is not None else 0


def _finals(recs: list, line: int, what: str,
            found: list[Found]) -> tuple[set[str], bool]:
    """The types `recs` settle to, and whether one is an undecided element;
    a record with no type, or an undecided one outside its pinned
    position, is a finding."""
    finals: set[str] = set()
    undecided = False
    for h, r, _p, e in recs:
        if isinstance(e.type, S.Missing):
            if e.type.why == S.UNDECIDED and undecided_ok(h, r, e):
                undecided = True
            else:
                found.append(Found(line, f"{what} settles to no type "
                                   f"({e.type.why}, row {e.row})"))
            continue
        finals.add(str(e.type))
    return finals, undecided


def _whole_tuple(o: Any, recs: list, st: S.SettledTypes,
                 found: list[Found]) -> set[str]:
    """The types the records of tuple literal `o` settle to: each names a
    tuple type of its arity, and gives an element with a record of its own at
    that place a type that offers it."""
    finals, _ = _finals(recs, _line(o), type(o).__name__, found)
    for h, r, p, e in recs:
        if isinstance(e.type, S.Missing):
            continue
        if not isinstance(e.type, TupleType):
            found.append(Found(_line(o), f"the tuple at {r[0]} settles to "
                               f"{e.type}, no tuple type"))
            continue
        if len(e.type.element_types) != len(o.elements):
            found.append(Found(_line(o), f"the tuple of {len(o.elements)} at "
                               f"{r[0]} settles to {e.type}"))
            continue
        for j, (el, t) in enumerate(zip(o.elements, e.type.element_types)):
            own = next((x.type for h2, r2, p2, x in
                        S.records_of(st, S.peel_source(el))
                        if h2 is h and r2 == r and p2 == p + (j,)), None)
            if (own is not None and not isinstance(own, S.Missing)
                    and not _offers(t, own)):
                found.append(Found(_line(o), f"the tuple at {r[0]} settles "
                                   f"element {j} to {t}, its own record to "
                                   f"{own}"))
    return finals


def _offers(slot: TpyType, own: TpyType) -> bool:
    """Whether a value settled to `own` enters `slot` as it is: the type
    itself, an Optional's payload, a union's member; one in a box or at a
    type parameter is held to nothing here."""
    s = S.peel(slot)
    if isinstance(s, LiteralType):
        s = s.base_type
    if isinstance(s, OptionalType):
        return _offers(s.inner, own)
    members = union_members(s)
    if members is not None:
        return any(_offers(m, own) for m in members)
    return (str(s) == str(S.peel(own)) or isinstance(s, AnyType)
            or contains_type_param(s))


def _is_number(t: TpyType) -> bool:
    return is_integer_type(t) or is_any_float_type(t)


class _Readers:
    """The production readers over one module, asked as a lowering asks:
    an answer, or the refusal raised."""

    def __init__(self, ctx, module, tree: Tree) -> None:
        self.ctx, self.module, self.tree = ctx, module, tree

    def parent_of(self, n: Any) -> Any:
        p = self.tree.parents.get(n)
        return p[0] if p is not None else None

    def ask(self, o: Any) -> TpyType | Exception:
        try:
            return S.expr_type(self.module, o, self.parent_of,
                               self.ctx.expr_types.get)
        except (S.SettledMissing, S.SettledDisagree, S.SettledFolded) as x:
            return x

    def fold_root(self, o: Any) -> Any:
        return S.folded_into(self.module, o, self.parent_of)

    def under(self, o: Any, root: Any) -> bool:
        while (o := self.parent_of(o)) is not None:
            if o is root:
                return True
        return False

    def handed_back(self, o: Any, found: list[Found]) -> None:
        """A cast over a literal, or a call a macro replaced by one, answers
        as the literal does (held to its records on its own)."""
        src = S.peel_source(o)
        got, want = self.ask(o), self.ask(src)
        if (_said(got) != _said(want)
                or getattr(got, "root", None) is not getattr(want, "root", None)):
            found.append(Found(_line(o), f"the {type(o).__name__} over a "
                               f"{type(src).__name__} reads as {_said(got)}, "
                               f"the literal as {_said(want)}"))

    def literal(self, o: Any, what: str, recs: list, finals: set[str],
                found: list[Found]) -> None:
        """The reader's answer for a literal with records `recs`: their one
        type, or the refusal naming why there is none."""
        got = self.ask(o)
        if any(isinstance(e.type, S.Missing) for _h, _r, _p, e in recs):
            ok = isinstance(got, S.SettledMissing)
        elif len(finals) > 1:
            ok = isinstance(got, S.SettledDisagree)
        else:
            ok = not isinstance(got, Exception) and {str(got)} == finals
        if not ok:
            found.append(Found(_line(o), f"{what} reads as {_said(got)}, its "
                               f"records settle to "
                               f"{' & '.join(sorted(finals)) or 'nothing'}"))

    def fold_part(self, o: Any, what: str, root: Any,
                  found: list[Found]) -> None:
        """A fold's part has no record, and its reader names the root."""
        if S.records_of(self.module.settled_types, o):
            found.append(Found(_line(o), f"fold part {what} has a record"))
            return
        if not self.under(o, root):
            found.append(Found(_line(o), f"the root of fold part {what} is not "
                               f"above it"))
            return
        got = self.ask(o)
        if not isinstance(got, S.SettledFolded) or got.root is not root:
            found.append(Found(_line(o), f"fold part {what} reads as "
                               f"{_said(got)}, not as a part of its root"))
        elif isinstance(self.ask(root), S.SettledFolded):
            found.append(Found(_line(o), f"the root of fold part {what} is a "
                               f"part itself"))


def _said(got: Any) -> str:
    return type(got).__name__ if isinstance(got, Exception) else str(got)


def _compared_with(ask: _Readers, holder: Any, role: Any,
                   settled: TpyType, lit: P.TpyExpr) -> str | None:
    """A literal beside a number in a comparison takes that number's type
    or keeps its own (beside another literal the one it has as a variable):
    the number's type where the record names neither. The boundaries of a
    chained middle are told apart by nothing else."""
    if (not isinstance(holder, P.TpyBinOp) or holder.op not in S.COMPARE_OPS
            or role[0] not in ("left", "right")):
        return None
    other = ask.ask(holder.right if role[0] == "left" else holder.left)
    if isinstance(other, Exception):
        return None
    other = S.peel(other)
    if isinstance(other, OptionalType):
        other = S.peel(other.inner)
    if isinstance(other, LiteralType):
        other = other.base_type
    t = ask.ctx.expr_types.get(lit)
    own = own_number_type(t) if t is not None and is_number_literal(t) else t
    if not _is_number(other) or str(settled) in (
            str(other), str(own), str(S.natural(ask.ctx, lit))):
        return None
    return str(other)


def check_module(compiled, lowered) -> list[Found]:
    """Every rule of the module docstring over one compiled module."""
    ctx = compiled.analyzer.ctx
    module = compiled.ast
    st = module.settled_types
    tree = _walk(ctx, module)
    ask = _Readers(ctx, module, tree)
    found: list[Found] = []
    twins = st.twins
    twin_ids = {id(t) for copies in twins.values() for t in copies}

    def type_of(o: Any) -> TpyType | None:
        # Sema types a written default in its landings' copies only.
        return next((t for n in (o, *twins.get(o, ()))
                     if (t := ctx.expr_types.get(n)) is not None), None)

    compared: list[settled_compare_thir.Compared] = []
    # The sweep.
    for o in tree.order:
        if (id(o) in twin_ids or not isinstance(o, P.TpyExpr)
                or isinstance(o, P.TpyCoerce)):
            continue
        t = type_of(o)
        if t is None:
            continue
        recs = S.records_of(st, o)
        if isinstance(o, P.TpyTupleLiteral) and recs:
            ask.literal(o, "the tuple", recs, _whole_tuple(o, recs, st, found),
                        found)
            continue
        if S.is_literal_source(S.peel_source(o), type_of):
            if isinstance(o, (P.TpyIntLiteral, P.TpyFloatLiteral)):
                continue  # below
            if S.peel_source(o) is not o:
                ask.handed_back(o, found)
                continue
            what = type(o).__name__
            root = ask.fold_root(o)
            if root is not None:
                ask.fold_part(o, what, root, found)
            elif recs:
                finals, _ = _finals(recs, _line(o), what, found)
                ask.literal(o, what, recs, finals, found)
                for holder, role, path, e in recs:
                    if (not isinstance(e.type, S.Missing) and pin_of(
                            ctx, tree, holder, role, path, o) is None):
                        compared.append(settled_compare_thir.Compared(
                            o, str(e.type), f"{type(holder).__name__}."
                            f"{role[0]} [{e.row}]"))
            else:
                found.append(Found(_line(o), f"no settled type for the "
                                   f"{what} typed {t}"))
            continue
        got = ask.ask(o)
        if S.unsettled(t):
            if isinstance(got, Exception):
                found.append(Found(_line(o), f"no settled type for the read "
                                   f"{type(o).__name__} typed {t} "
                                   f"({_said(got)})"))
            elif S.unsettled(got):
                found.append(Found(_line(o), f"the read {type(o).__name__} "
                                   f"settles to {got}, still unsettled"))
        elif str(got) != str(t):
            found.append(Found(_line(o), f"the {type(o).__name__} sema typed "
                               f"{t} reads as {_said(got)}"))

    source = Path(compiled.path).read_text(encoding="utf-8")
    pins = parse_pins(source)
    pinned_seen: set[tuple[int, str]] = set()
    lits = [o for o in tree.order
            if isinstance(o, (P.TpyIntLiteral, P.TpyFloatLiteral))
            and not isinstance(o.value, bool) and id(o) not in twin_ids]
    for o in lits:
        line = _line(o)
        recs = S.records_of(st, o)
        root = ask.fold_root(o)
        if root is not None:
            ask.fold_part(o, str(o.value), root, found)
            if not S.records_of(st, root):
                found.append(Found(line, f"the fold {o.value} is part of has "
                                   f"no record"))
            continue
        if not recs:
            if ctx.expr_types.get(o) is None and excluded(tree, o) is not None:
                continue
            found.append(Found(line, f"no settled type for {o.value}"))
            continue
        # A written default has one copy per landing, each with its own
        # boundary: the rule holds per copy.
        for group in ([st.by_source.get(t, []) for t in twins[o]]
                      if o in twins else [recs]):
            if (len({(id(h), r) for h, r, _p, _e in group}) > 1
                    and not multi_ok(group)):
                found.append(Found(line, f"{o.value} has several boundaries: "
                                   + ", ".join(sorted(
                                       f"{type(h).__name__}.{r[0]}"
                                       for h, r, _p, _e in group))))
        finals, undecided = _finals(recs, line, str(o.value), found)
        ask.literal(o, str(o.value), recs, finals, found)
        pinned = False
        for value, want in pins.get(line, ()):
            if value in (repr(o.value), str(o.value)):
                pinned = True
                pinned_seen.add((line, value))
                got = frozenset(finals) or (frozenset({"undecided"})
                                            if undecided else frozenset())
                if got != want:
                    found.append(Found(line, f"pinned {value}: "
                                       f"{' & '.join(sorted(want))}, settled "
                                       f"{' & '.join(sorted(got)) or 'nothing'}"))
        for holder, role, path, e in recs:
            if isinstance(e.type, S.Missing):
                continue
            beside = _compared_with(ask, holder, role, e.type, o)
            if beside is not None:
                found.append(Found(line, f"{o.value} compared with {beside} "
                                   f"settles to {e.type}"))
            # A pinned literal is held to its pin, not to the lowering.
            if not pinned and pin_of(ctx, tree, holder, role, path, o) is None:
                compared.append(settled_compare_thir.Compared(
                    o, str(e.type), f"{type(holder).__name__}.{role[0]}"
                    f" [{e.row}]"))
    for line, items in pins.items():
        for value, _want in items:
            if (line, value) not in pinned_seen:
                found.append(Found(line, f"pinned {value}: no recorded "
                                   f"literal {value} on the line"))
    for old, new in vars(ctx).get(_REFUSED, ()):
        found.append(Found(_line(new.source), f"the check's record "
                           f"{old.slot} [{old.row}] refused {new.slot} "
                           f"[{new.row}]"))
    if lowered is not None:
        found += [Found(line, what) for line, what in
                  settled_compare_thir.compare(lowered, lits, compared)]
    return found


def check_emission(modules) -> list[str]:
    """`check_module` over the lowered modules of one compiled case."""
    errors = []
    for emitted in modules:
        compiled = emitted.compiled
        if compiled.analyzer is None:
            continue
        for f in check_module(compiled, emitted.lowered):
            errors.append(f"{compiled.name}:{f.line}: settled types: {f.what}")
    return errors
