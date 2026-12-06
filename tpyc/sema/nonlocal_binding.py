"""A body that writes variables of the scope it is written in.

A nested def does through `nonlocal`; a generator expression's frame does
for the target of a walrus its enclosing scope also uses (PEP 572 binds it
there, `TpyGeneratorExpression.walrus_used_outside`). Both bodies are
analyzed under a function state of their own, so what a store into such a
name needs to know of the enclosing scope -- which of its names a
declaration types, where each was first bound, which a sibling closure
rebinds -- is read off the enclosing state before the switch and seeded
into the inner one, by the same two calls for both.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from ..diagnostics import Scope
from ..parse import TpyFunction
from ..typesys import (PendingViewType, TpyType, holds_reference_object,
                       param_takes_ownership, unwrap_readonly,
                       unwrap_ref_type)
from .context import SemanticContext, binding_loop_line


def nonvalue_params(func: object) -> dict[str, TpyType]:
    """The parameters of `func` a rebinding is refused for -- each holding
    a reference object (`holds_reference_object`) it borrows, at its type
    -- or none when `func` is no function. One that takes its argument by
    ownership transfer (`param_takes_ownership`: `Own[T]`, a tuple with an
    owned element) is the body's own value, so a rebind replaces nothing
    the caller sees, as for a local."""
    if not isinstance(func, TpyFunction):
        return {}
    out: dict[str, TpyType] = {}
    for pname, ptype in func.params:
        if (holds_reference_object(ptype)
                and not param_takes_ownership(ptype)):
            out[pname] = unwrap_readonly(unwrap_ref_type(ptype))
    return out


@dataclass(frozen=True)
class EnclosingScopeFacts:
    """What a store from an inner body reads of the enclosing scope's
    variables (`LocalDeduction.foreign_inferred_slot` and its siblings)."""
    nonlocal_rebinds: frozenset[str]
    declared: frozenset[str]
    annotation_lines: dict[str, int | None]
    binding_lines: dict[str, int]
    loop_bound_lines: dict[str, int | None]
    outer_locals: frozenset[str]
    # The enclosing function's locals whose C++ declaration reaches here,
    # assigned on every path or not: what a `nonlocal` declaration may name.
    # Only `outer_locals` reach the inner body definitely assigned.
    outer_bound: frozenset[str]
    self_is_receiver: bool
    # The enclosing scope's loop variables and the names that do not own
    # their object: a rebind through `nonlocal` is refused for both.
    loop_vars: frozenset[str]
    borrowing: frozenset[str]
    # The enclosing function's non-value parameters: a rebind through
    # `nonlocal` is refused as the function's own rebind is.
    nonvalue_params: dict[str, TpyType]
    # Each name's type in the enclosing scope, for the names the inner body
    # writes through.
    types: dict[str, TpyType]


def enclosing_scope_facts(
        ctx: SemanticContext, written: set[str],
        declared_here: Callable[[str], bool]) -> EnclosingScopeFacts:
    """Read the enclosing scope's facts from the live (enclosing) state.
    `written` are the names the inner body stores into; their types are
    read here, where the enclosing scope is still current.
    `declared_here`: whether a local's C++ declaration is in scope where
    the inner body is written (a name bound only in an earlier `if` arm is
    not)."""
    fs = ctx.func
    scope = fs.current_scope
    types: dict[str, TpyType] = {}
    for name in written:
        t = scope.bound_type(name) if scope is not None else None
        if t is not None:
            types[name] = t
    return EnclosingScopeFacts(
        nonlocal_rebinds=frozenset(fs.nested_nonlocal_rebinds),
        declared=frozenset(set(fs.authoritative_types) | fs.current_param_names),
        annotation_lines={n: fs.authoritative_type_lines.get(n)
                          for n in fs.authoritative_types},
        binding_lines={n: d.loc.line for n, d in fs.var_decl_by_name.items()
                       if d.loc is not None},
        loop_bound_lines={
            n: binding_loop_line(p) for n, p in fs.pending_loop_vars.items()
            if scope is None or scope.bound_type(n) is None},
        outer_locals=frozenset(fs.definitely_assigned),
        outer_bound=frozenset(fs.definitely_assigned) | frozenset(
            n for n in types
            if n in fs.current_param_names
            or n in fs.current_nonlocal_names
            or n in fs.local_names and declared_here(n)),
        self_is_receiver=ctx.receiver_self_in_scope(),
        loop_vars=frozenset(fs.loop_vars),
        borrowing=frozenset(n for n in fs.nonowning_sites
                            if not fs.owns_whole(n)),
        nonvalue_params=nonvalue_params(fs.current_function),
        types=types)


def enter_enclosing_scope(ctx: SemanticContext,
                          facts: EnclosingScopeFacts) -> None:
    """Seed the inner body's fresh state with the enclosing scope's facts."""
    fs = ctx.func
    fs.enclosing_nonlocal_rebinds = set(facts.nonlocal_rebinds)
    fs.enclosing_declared_names = set(facts.declared)
    fs.enclosing_annotation_lines = dict(facts.annotation_lines)
    fs.enclosing_binding_lines = dict(facts.binding_lines)
    fs.enclosing_loop_bound_lines = dict(facts.loop_bound_lines)
    fs.outer_scope_locals = set(facts.outer_bound)
    fs.outer_assigned_locals = set(facts.outer_locals)
    fs.outer_self_is_receiver = facts.self_is_receiver
    fs.enclosing_loop_vars = set(facts.loop_vars)
    fs.enclosing_borrowing_names = set(facts.borrowing)
    fs.enclosing_nonvalue_params = dict(facts.nonvalue_params)


def bind_nonlocals(ctx: SemanticContext, facts: EnclosingScopeFacts,
                   scope: Scope, names: set[str], *,
                   declare: bool) -> None:
    """Bind `names` in the inner body's `scope` as the enclosing scope's
    variables, at the type they have there. `declare`: the names are
    nonlocal from the start (a generator expression's implicit ones);
    a nested def's own `nonlocal` statements declare them as they run."""
    fs = ctx.func
    for name in sorted(names):
        outer_type = facts.types.get(name)
        if outer_type is None:
            continue
        pending = unwrap_readonly(unwrap_ref_type(outer_type))
        if isinstance(pending, PendingViewType):
            # A str/bytes variable whose storage the enclosing scope decides:
            # what this body stores into it decides it too.
            ctx.view_var_map(pending.family)[name] = pending.var_id
        scope.define(name, outer_type)
        if name in facts.outer_locals:
            fs.definitely_assigned.add(name)
        if fs.current_ns:
            fs.current_ns.bind_variable(name, outer_type)
        if declare:
            fs.current_nonlocal_names.add(name)
