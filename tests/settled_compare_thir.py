"""The part of the settled-types check (`settled_compare.py`) that holds the
records to the old lowering's literal types: where the lowered THIR types a
literal (its own type, the conversion around it, the type a box into Any
stores, the element type of the container or tuple holding it), the record
must name that type; a
literal-valued operator or select by the operation THIR builds at its
location, a folded constant by the literal of its value there. Deleted with the old lowering, together with its import and its
one call in `settled_compare.check_module`."""

from __future__ import annotations

import dataclasses
import re
from collections import Counter
from types import MappingProxyType
from typing import Any, NamedTuple

from tpyc.identity_map import IdentityMap
from tpyc.prescan import literal_constant
from tpyc.sema import settled as S
from tpyc.parse.nodes import TpyFloatLiteral, TpyIntLiteral
from tpyc.thir.nodes import (THIRBinOp, THIRCoerce, THIRContainerLiteral,
                             THIRIfExpr, THIRListRepeat, THIRLiteral,
                             THIRTupleLiteral, THIRUnaryArith)
from tpyc.type_def_registry import is_dict
from tpyc.typesys import (ALL_FIXED_INTS, BIGINT, FLOAT, FLOAT32,
                          FloatLiteralType, IntLiteralType, LiteralType,
                          OptionalType, TpyType, TupleType,
                          is_any_float_type, is_integer_type)


class Compared(NamedTuple):
    """One record at a compared position: the literal, its settled type and
    the position (for the message)."""
    literal: Any
    settled: str
    where: str


# The THIR operations a literal-valued operator or select lowers to.
_OPERATIONS = (THIRBinOp, THIRUnaryArith, THIRIfExpr)


def _literals(lowered: Any) -> tuple[dict, dict, dict]:
    """The lowered number literals by (loc identity, value), each THIR
    node's parent, and the lowered operations by loc identity."""
    out: dict[tuple[int, object], list] = {}
    parents: dict[int, Any] = {}
    operations: dict[int, list] = {}
    stack: list[tuple[Any, Any]] = [
        (v, None) for name, v in vars(lowered).items() if name != "render_envs"]
    seen: set[int] = set()
    while stack:
        o, parent = stack.pop()
        if (id(o) in seen
                or isinstance(o, (str, int, float, bool, type(None), TpyType))):
            continue
        seen.add(id(o))
        if (isinstance(o, THIRLiteral) and isinstance(o.value, (int, float))
                and not isinstance(o.value, bool) and o.loc is not None):
            out.setdefault((id(o.loc), o.value), []).append(o)
        if isinstance(o, _OPERATIONS) and o.loc is not None:
            operations.setdefault(id(o.loc), []).append(o)
        if isinstance(o, (list, tuple, set, frozenset)):
            stack.extend((x, parent) for x in o)
        elif isinstance(o, (dict, IdentityMap, MappingProxyType)):
            stack.extend((x, parent) for x in o.values())
        elif dataclasses.is_dataclass(o) and not isinstance(o, type):
            if type(o).__module__.startswith(("tpyc.thir", "tpyc.codegen_cpp")):
                parents[id(o)] = parent
                stack.extend((getattr(o, f.name, None), o)
                             for f in dataclasses.fields(o))
    return out, parents, operations


def _plain(t: TpyType | None) -> TpyType | None:
    if t is None:
        return None
    t = S.peel(t)
    if isinstance(t, OptionalType):
        t = S.peel(t.inner)
    if isinstance(t, LiteralType):
        t = t.base_type
    return t


def _numeric(t: TpyType | None) -> bool:
    return (t is not None and not isinstance(t, (IntLiteralType, FloatLiteralType))
            and (is_integer_type(t) or is_any_float_type(t)))


# The type a box into Any stores, by how its template spells the payload.
_BOXED = {t.to_cpp(): str(t) for t in (*ALL_FIXED_INTS, BIGINT, FLOAT, FLOAT32)}
_BOX = re.compile(r"::tpy::make_any\((?:static_cast<(.+?)>|(.+?))\(\{0\}\)")


def _boxed(box: THIRCoerce, value: object) -> str | None:
    """The number type `box`, a conversion into Any, stores its payload at:
    the one its template spells, else the literal token's own."""
    m = _BOX.match(box.wrap)
    if m is not None:
        return _BOXED.get(m[1] or m[2])
    if isinstance(value, float):
        return str(FLOAT)
    return "int32" if isinstance(value, int) and -2**31 <= value < 2**31 else None


def _typed(lit: Any, parents: dict) -> str | None:
    """The type the lowering gives `lit`, where it gives one."""
    par = parents.get(id(lit))
    if isinstance(par, THIRCoerce) and par.coercion_name == "into_any":
        return _boxed(par, lit.value)
    own = _plain(lit.result_type)
    if _numeric(own):
        return str(own)
    t: TpyType | None = None
    if isinstance(par, THIRCoerce):
        t = _plain(par.member) if par.member is not None else _plain(par.result_type)
    elif isinstance(par, (THIRContainerLiteral, THIRListRepeat)):
        rt = _plain(par.result_type)
        args = getattr(rt, "type_args", None) or ()
        k = 0
        if is_dict(rt) and isinstance(par, THIRContainerLiteral):
            k = 1 if any(v is lit for v in (par.values or ())) else 0
        t = _plain(args[k]) if k < len(args) else None
    elif isinstance(par, THIRTupleLiteral):
        rt = _plain(par.result_type)
        if isinstance(rt, TupleType):
            t = next((_plain(rt.element_types[i])
                      for i, e in enumerate(par.elements) if e is lit), None)
    return str(t) if _numeric(t) else None


def _op_typed(op: Any, parents: dict) -> str | None:
    """The type the lowering gives operation `op` where it enters: the
    conversion around it, else its own."""
    par = parents.get(id(op))
    if isinstance(par, THIRCoerce) and par.coercion_name == "into_any":
        return _boxed(par, None)
    if isinstance(par, THIRCoerce):
        t = _plain(par.member) if par.member is not None else _plain(par.result_type)
    else:
        t = _plain(op.result_type)
    if (not _numeric(t) and isinstance(op, THIRUnaryArith)
            and isinstance(op.operand, THIRLiteral)):
        return _typed(op.operand, parents)  # a sign over a float token
    return str(t) if _numeric(t) else None


def compare(lowered: Any, literals: list, compared: list[Compared]
            ) -> list[tuple[int, str]]:
    """(line, what) for each compared record that names another type than
    the lowering gives the literal."""
    thir, parents, operations = _literals(lowered)
    # Two literals of one value at one location (a default copied per call)
    # cannot be told apart: not compared.
    keys = Counter((id(o.loc), o.value) for o in literals if o.loc is not None)
    out = []
    for c in compared:
        o = c.literal
        if o.loc is None:
            continue
        if not isinstance(o, (TpyIntLiteral, TpyFloatLiteral)):
            types = {t for t in (_op_typed(n, parents)
                                 for n in operations.get(id(o.loc), ()))
                     if t is not None}
            folded = literal_constant(o)
            if folded is not None and folded.value is not None:
                types |= {t for t in (_typed(l, parents) for l in thir.get(
                    (id(o.loc), folded.value), ())) if t is not None}
        elif keys[(id(o.loc), o.value)] > 1:
            continue
        else:
            types = {t for t in (_typed(l, parents)
                                 for l in thir.get((id(o.loc), o.value), ()))
                     if t is not None}
        if types and c.settled not in types:
            what = getattr(o, "value", type(o).__name__)
            out.append((o.loc.line, f"{what} at {c.where} settles to "
                        f"{c.settled}, the lowering builds "
                        f"{' / '.join(sorted(types))}"))
    return out
