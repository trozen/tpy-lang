"""Type-parameter bound enforcement: the bound diagnostics, and the
class-shadowed method type-param bound.

A method declared as `def m[T: Bound](...)` on `class C[T]` is interpreted as
"callable only when class T satisfies Bound" -- mirroring the C++ `requires`
clause codegen emits for such methods. Every sema dispatch path that resolves
a method on a generic record must apply this check, otherwise the C++ template
instantiation surfaces the violation as a cryptic `requires` error instead of
a clean TPy diagnostic.

Kept in a leaf module so every dispatch site can top-level-import it without
participating in the methods/expressions/operators/protocols import cycle.
"""

from __future__ import annotations
from typing import TYPE_CHECKING, Callable, Collection, Mapping, Optional

from .. import qnames
from ..typesys import (NominalType, TpyType, FunctionInfo, is_copyable_bound,
                       unwrap_own)
from .send_chain import (render_chain, why_not_copyable, why_not_send,
                         why_not_sync)
from .trait_chain import render_chain as render_trait_chain

if TYPE_CHECKING:
    from .protocols import ProtocolChecker


def find_method_class_param_bound_violation(
    method_info: FunctionInfo,
    class_type_params: Optional[Collection[str]],
    class_subst: dict[str, 'TpyType | int'],
    protocols: 'ProtocolChecker',
) -> Optional[tuple[str, TpyType, TpyType]]:
    """Return (param_name, bound, concrete_type) for the first class-shadowed
    method type-param whose bound the receiver instantiation doesn't satisfy,
    or None when every shadowed bound is satisfied.

    Callers that want to raise should prefer `raise_if_class_param_bound_violated`,
    which centralizes the diagnostic format.
    """
    if not method_info.type_param_bounds or not class_type_params:
        return None
    for tp in method_info.type_params or ():
        if tp not in method_info.type_param_bounds:
            continue
        if tp not in class_type_params:
            continue
        bound = method_info.type_param_bounds[tp]
        concrete = class_subst.get(tp)
        if not isinstance(concrete, TpyType):
            continue
        if not protocols.satisfies_bound(concrete, bound, class_subst):
            return (tp, protocols.substituted_bound(bound, class_subst),
                    concrete)
    return None


def raise_if_class_param_bound_violated(
    method_info: FunctionInfo,
    class_type_params: Optional[Collection[str]],
    class_subst: dict[str, 'TpyType | int'],
    protocols: 'ProtocolChecker',
    error_fn: Callable[[str, object], Exception],
    loc_node: object,
    builtin_owner: bool = False,
) -> None:
    """Raise a sema diagnostic if the receiver doesn't satisfy a class-shadowed
    method type-param bound. The diagnostic format is canonical -- every
    dispatch site uses the same wording so users see one consistent message
    regardless of which path detected the violation.
    """
    violation = find_method_class_param_bound_violation(
        method_info, class_type_params, class_subst, protocols,
    )
    if violation is None:
        return
    raise error_fn(bound_violation_text(method_info.name, violation,
                                        protocols,
                                        builtin_owner=builtin_owner),
                   loc_node)


def builtin_owned(method_info: FunctionInfo,
                  find_record: Callable[[str], object]) -> bool:
    """Whether the method is declared on a builtin type's stub."""
    qname = method_info.root.owning_type_qname
    record = find_record(qname) if qname else None
    return getattr(record, "builtin_type_key", None) is not None


def bound_violation_text(method_name: str,
                         violation: tuple[str, TpyType, TpyType],
                         protocols: 'ProtocolChecker', *,
                         builtin_owner: bool = False) -> str:
    """The one bound-violation diagnostic, naming the member to declare
    when only an undeclared readonly stands in the way, as a function's
    bound does (`ProtocolChecker.readonly_bound_hint`). A builtin type's
    stub names its type parameters for itself (`list[T]`), not for the
    user, so its parameter goes unnamed."""
    tp, bound, concrete = violation
    subject = "its type argument" if builtin_owner else f"type parameter '{tp}'"
    return (f"Method '{method_name}' requires {subject} to satisfy "
            f"'{bound}', but '{concrete}' does not conform"
            f"{protocols.readonly_bound_hint(concrete, bound)}"
            f"{_copyable_bound_detail(bound, unwrap_own(concrete), protocols)}")


def validate_type_param_bounds(
    type_subst: dict[str, TpyType],
    bounds: dict[str, TpyType],
    func_name: str,
    protocols: 'ProtocolChecker',
    error_fn,
    detail: str = "",
) -> None:
    """Validate that resolved type args satisfy their type parameter bounds
    (`type_param_bound_error`), raising `error_fn` of the message."""
    msg = type_param_bound_error(type_subst, bounds, func_name, protocols,
                                 detail)
    if msg is not None:
        raise error_fn(msg)


def type_param_bound_error(
    type_subst: dict[str, TpyType],
    bounds: dict[str, TpyType],
    func_name: str,
    protocols: 'ProtocolChecker',
    detail: str = "",
    *, remedy: bool = True, names: Mapping[str, str] | None = None,
) -> str | None:
    """Why a resolved type arg breaks its type parameter's bound, or None.

    A bound may name sibling type parameters (`[R, T: Proto[R]]`);
    `satisfies_bound` resolves them against `type_subst` so `T`'s bound is
    checked as `Proto[<resolved R>]`, not the raw `Proto[R]`.

    `detail` is appended to the message by a call site whose type args are
    INFERRED from the argument slots, where the reason the bound has to hold is
    not obvious from the source. `remedy`: name the declaration to edit
    where a plain member fills a `@readonly` requirement. `names`: the
    source's name of a type parameter inferred under another one.
    """
    missed = first_bound_miss(type_subst, bounds, protocols)
    if missed is None:
        return None
    param_name, type_arg = missed
    bound = protocols.substituted_bound(bounds[param_name], type_subst)
    shown = (names or {}).get(param_name, param_name)
    return (
        f"Type argument '{type_arg}' does not satisfy bound '{bound}' "
        f"for type parameter '{shown}' of '{func_name}'"
        f"{protocols.readonly_bound_hint(type_arg, bound, remedy=remedy)}"
        f"{detail}"
        f"{_send_sync_bound_detail(bound, unwrap_own(type_arg))}"
        f"{_copyable_bound_detail(bound, unwrap_own(type_arg), protocols)}")


def first_bound_miss(
    type_subst: dict[str, TpyType],
    bounds: dict[str, TpyType],
    protocols: 'ProtocolChecker',
) -> tuple[str, TpyType] | None:
    """The first (type parameter, type argument) of `type_subst` that
    breaks its bound, or None: `type_param_bound_error`'s question, for a
    caller that asks it without wording a refusal."""
    for param_name, type_arg in type_subst.items():
        if param_name in bounds and not protocols.satisfies_bound(
                type_arg, bounds[param_name], type_subst):
            return param_name, type_arg
    return None


def _copyable_bound_detail(bound: TpyType, type_arg: TpyType,
                           protocols: 'ProtocolChecker') -> str:
    """Why-not chain appended to a failing `T: Copyable` bound."""
    if not is_copyable_bound(bound):
        return ""
    chain = why_not_copyable(type_arg, protocols.ctx)
    return f"\n{render_trait_chain(chain, 'copyable')}" if chain is not None else ""


def _send_sync_bound_detail(bound: TpyType, type_arg: TpyType) -> str:
    """Why-not chain appended to a failing `T: Send` / `T: Sync` bound."""
    qname = bound.qualified_name() if isinstance(bound, NominalType) else None
    if qname not in qnames.SEMA_ONLY_MARKER_PROTOCOLS:
        return ""
    send = qname == qnames.SEND
    chain = why_not_send(type_arg) if send else why_not_sync(type_arg)
    return f"\n{render_chain(chain, send)}" if chain is not None else ""
