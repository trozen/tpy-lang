"""The check of every per-call view's binding (`CallBinding`).

A view's parameters are its root's, substituted by the binding its builder
stamped (`bind_view`) and then refined; a view without a binding is its
root's own signature. Under the test harness (`TPY_ASSERT_CALL_BINDINGS`)
every FunctionInfo an analyzed module's tree holds is checked once the
module's component is analyzed, so a builder that does not bind, or a
later rewrite of a view's parameters its binding does not say, is an
internal error rather than a lowering that re-derives the binding."""

from __future__ import annotations

import os
from dataclasses import fields, is_dataclass
from typing import TYPE_CHECKING, Iterator

from ..diagnostics import SemanticError
from ..parse.nodes import TpyModule, is_parse_node
from ..typesys import (CallBinding, FunctionInfo, PendingViewType, RecordInfo, TpyType,
                       contains_type_param, is_protocol_type, total_subst, unwrap_ref_type)
from .type_ops import resolve_inferred_type_arg

if TYPE_CHECKING:
    from .type_ops import TypeOperations

ASSERT_CALL_BINDINGS = bool(os.environ.get("TPY_ASSERT_CALL_BINDINGS"))


def bound_result_type(type_ops: 'TypeOperations', binding: CallBinding,
                      root: FunctionInfo) -> TpyType:
    """The result a view of `root` bound by `binding` returns: the root's
    declared result as a call at the binding's arguments produces it
    (`TypeOperations.callee_result`), or a protocol requirement's
    substituted with its `Self`."""
    if binds_requirement(type_ops, root, binding):
        return _bound_type(type_ops, binding, root, root.return_type)
    subst = binding.subst()
    for t in (root.return_type, root.async_inner_return):
        if isinstance(t, TpyType):
            subst = total_subst(t, subst)
    return type_ops.callee_result(root, subst)


def _bound_type(type_ops: 'TypeOperations', binding: CallBinding,
                root: FunctionInfo, t: TpyType) -> TpyType:
    """`t`, a type `root` declares, substituted by `binding`."""
    subst = binding.subst()
    if subst and binds_requirement(type_ops, root, binding):
        # A protocol's declaration binds its `Self` too.
        return type_ops.substitute_types(t, subst)  # type: ignore[arg-type]
    if subst:
        return type_ops.substitute_type_params(t, total_subst(t, subst))
    return t


def binds_requirement(type_ops: 'TypeOperations', root: FunctionInfo,
                      binding: CallBinding) -> bool:
    """`binding` binds a protocol requirement: no record declares `root`
    and its binder bound it at the protocol (`_protocol_method_view`)."""
    return (type_ops.declaring_class_params(root) is None
            and binding.owner is not None and is_protocol_type(binding.owner))


def view_binding_error(type_ops: 'TypeOperations',
                       view: FunctionInfo) -> str | None:
    """Why `view`'s parameters are not its root's under its binding; None
    when they are."""
    root = view.root
    binding = view.call_binding
    if view is root:
        return None
    if len(view.params) != len(root.params):
        return (f"{len(view.params)} parameters where its root declares "
                f"{len(root.params)}")
    if binding is not None:
        why = _binder_error(type_ops, root, binding)
        if why is not None:
            return why
    settle = type_ops.ctx.default_int_for_literal
    for i, p in enumerate(view.params):
        want = root.params[i].type
        got = p.type
        if binding is not None:
            try:
                want = binding.refine(i, _bound_type(type_ops, binding, root, want))
            except SemanticError as e:
                return f"parameter '{p.name}' does not substitute: {e}"
            # A literal argument's marker stays in the view's parameter.
            want = resolve_inferred_type_arg(want, settle)
            got = resolve_inferred_type_arg(got, settle)
        if not _same_settled(got, want):
            return (f"parameter '{p.name}' is '{p.type}' where the binding "
                    f"gives '{want}'")
    # A constructor's view hands out the constructed record, which its root
    # `__init__` does not declare; with no binding the view is its root's own
    # signature, its open result included.
    if (view.is_constructor or not isinstance(root.return_type, TpyType)
            or not isinstance(view.return_type, TpyType)
            or binding is None and not contains_type_param(root.return_type)):
        return None
    want = root.return_type
    if binding is not None:
        try:
            want = bound_result_type(type_ops, binding, root)
        except SemanticError as e:
            return f"result does not substitute: {e}"
    # A view's result is the call's value: a `Ref` it is returned through
    # is the callee's return form, not part of the value
    # (`OperatorResolver._make_resolved` drops it).
    want = unwrap_ref_type(resolve_inferred_type_arg(want, settle))
    got = unwrap_ref_type(resolve_inferred_type_arg(view.return_type, settle))
    if not _same_settled(got, want):
        return f"result '{view.return_type}' where the binding gives '{want}'"
    return None


def _binder_error(type_ops: 'TypeOperations', root: FunctionInfo,
                  binding: CallBinding) -> str | None:
    """Why `binding` does not bind `root`'s declaration: its owner is not
    the record declaring the root at its class arguments
    (`TypeOperations.binding_owner`, as the binder states it), a free
    function names an owner or class arguments, or it binds a type
    parameter neither that record (`class_args`) nor the root itself
    (`fn_args`) declares."""
    declaring = type_ops.declaring_class_params(root)
    own = set(root.type_params) - (declaring or set())
    foreign = set(binding.fn_args) - own
    if foreign:
        return f"function args bind {sorted(foreign)}, not '{root.name}''s own"
    if declaring is None:
        # A protocol requirement or a field constructor is declared by no
        # record: its owner is the protocol or the constructed class.
        free = not (root.owning_type_qname or root.is_method or root.is_constructor)
        if free and (binding.owner is not None or binding.class_args):
            return f"free function '{root.name}' bound at an owner or class args"
        if binding.class_args and binds_requirement(type_ops, root, binding):
            # The requirement's root is already the protocol's declaration
            # at its arguments (`requirement_root`): it declares no class
            # parameter left to bind.
            return (f"class args bind {sorted(binding.class_args)}, which "
                    f"requirement '{root.name}' does not declare")
        return None
    foreign = set(binding.class_args) - declaring
    if foreign:
        return (f"class args bind {sorted(foreign)}, not params of the "
                f"record declaring '{root.name}'")
    want = type_ops.binding_owner(root, binding.class_args)
    if binding.owner != want:
        return (f"owner '{binding.owner}' is not the record declaring "
                f"'{root.name}' at its class args ('{want}')")
    return None


def _same_settled(got: TpyType, want: TpyType) -> bool:
    """`got` is `want`, a pending view on either side standing for what
    it settles to (the binding settles with the call's type arguments,
    `note_pending_type_args`; the view's parameters keep it)."""
    if got == want:
        return True
    for pending, other in ((got, want), (want, got)):
        if isinstance(pending, PendingViewType):
            # It settles to its family's owned or view type, nothing else.
            return other in (pending.family.owned_type, pending.family.view_type)
    gi, wi = got.inner_types(), want.inner_types()
    if type(got) is not type(want) or not gi or len(gi) != len(wi):
        return False
    if not all(_same_settled(g, w) for g, w in zip(gi, wi)):
        return False
    try:
        return got.with_inner_types(wi) == want
    except (TypeError, ValueError, AssertionError, NotImplementedError):
        return False


def _function_infos(module: TpyModule) -> Iterator[FunctionInfo]:
    """Every FunctionInfo the parse nodes reachable from `module` hold,
    a macro expansion's tree included."""
    seen: set[int] = set()
    stack: list[object] = [module]
    while stack:
        obj = stack.pop()
        if id(obj) in seen:
            continue
        seen.add(id(obj))
        if isinstance(obj, FunctionInfo):
            yield obj
            if obj.unchecked_twin is not None:
                stack.append(obj.unchecked_twin)
            continue
        if isinstance(obj, (list, tuple, set, frozenset)):
            stack.extend(obj)
            continue
        if isinstance(obj, dict):
            stack.extend(obj.keys())
            stack.extend(obj.values())
            continue
        if isinstance(obj, TpyType) or not (is_parse_node(obj)
                                            or _holds_views(obj)):
            continue
        for f in fields(obj):  # type: ignore[arg-type]
            v = getattr(obj, f.name, None)
            if v is None or isinstance(v, (str, int, float, bool, TpyType)):
                continue
            stack.append(v)


def _holds_views(obj: object) -> bool:
    """A resolution result a parse node holds that names a FunctionInfo
    (`ResolvedBinop`, `ResolvedUnaryop`, `PropertyInfo`, ...): a dataclass
    instance with a field holding one, alone or in a list, tuple or dict.
    A `RecordInfo` is the registry's declaration and holds roots only."""
    if not is_dataclass(obj) or isinstance(obj, (type, RecordInfo)):
        return False
    for f in fields(obj):
        v = getattr(obj, f.name, None)
        held = (v.values() if isinstance(v, dict)
                else v if isinstance(v, (list, tuple)) else (v,))
        if any(isinstance(x, FunctionInfo) for x in held):
            return True
    return False


def check_module_call_bindings(type_ops: 'TypeOperations',
                               module: TpyModule) -> None:
    """Internal error at the first view of `module` whose parameters its
    binding does not give (`view_binding_error`)."""
    for fi in _function_infos(module):
        why = view_binding_error(type_ops, fi)
        if why is not None:
            raise AssertionError(
                f"Internal error: call binding of '{fi.qualified_name or fi.name}' "
                f"disagrees with its view: {why}")
