"""What may be put in for the type parameters of a function or class."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import TypeAlias

from tpyc.parse.nodes import visible_type_params
from tpyc.sema.analyzer import SemanticAnalyzer
from tpyc.sema.type_ops import REFERENCE_TYPE_PROTOCOL
from tpyc.typesys import FunctionInfo, NominalType, TpyType, TypeParamKind, TypeParamRef

from tpy_thir import ParamKind

from .registered import Cls, Func

Bounds: TypeAlias = Mapping[str, NominalType]


def param_kinds(where: Func | Cls) -> dict[str, ParamKind]:
    """Those of its class, then its own. One declared again, to ask more of it,
    is written once, and may be no more than in the class."""
    c = where if isinstance(where, Cls) else where.owner
    f = where.info if isinstance(where, Func) and isinstance(where.info, FunctionInfo) else None
    kinds = dict(visible_type_params(c.info) or {}) if c is not None else {}
    if f is not None:
        kinds |= visible_type_params(f.body) or {}
    names = dict.fromkeys((*(c.info.type_params if c is not None else ()),
                           *(f.type_params if f is not None else ())))
    return {n: _kind(where.at, n, kinds.get(n), bounds(where)) for n in names}


def bounds(where: Func | Cls) -> list[Bounds]:
    """Those of the function, then those of its class, which hold for a `T` that
    is declared again, too: no other can be put in."""
    if isinstance(where, Cls):
        return [where.info.type_param_bounds]
    own = [where.info.type_param_bounds] if isinstance(where.info, FunctionInfo) else []
    return own + (bounds(where.owner) if where.owner is not None else [])


def _kind(at: SemanticAnalyzer, name: str, kind: TypeParamKind | None,
          scopes: Sequence[Bounds]) -> ParamKind:
    if kind is TypeParamKind.INT:
        return ParamKind.NUMBER
    for k in range(len(scopes)):
        t = _bounded(name, scopes[k:])
        # Not `satisfies_bound`: an object may be given for a `T` bound to a
        # protocol below ValueType, and is lent then.
        if t.is_value_type():
            return ParamKind.VALUE
        if at.protocols.satisfies_bound(t, REFERENCE_TYPE_PROTOCOL):
            return ParamKind.OBJECT
    return ParamKind.ANY


def _bounded(name: str, scopes: Sequence[Bounds]) -> TypeParamRef:
    """The type parameter with its bound, which may be another one with its own."""
    bound: TpyType | None = next((b[name] for b in scopes if name in b), None)
    if isinstance(bound, TypeParamRef):
        bound = _bounded(bound.name, scopes)
    return TypeParamRef(name, bound)
