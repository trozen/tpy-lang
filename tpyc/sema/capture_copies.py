"""What an escaping by-value closure's capture copies, and whether the body
binds it again after the closure exists -- the facts behind the
closure-capture warnings.

A `Callable` lambda and an escaping nested def own their captures: the C++
closure copies each one where it is created. CPython's closure reads the
variable itself, so the copy shows wherever the program changes the object
the capture refers to after the closure exists, and wherever the body (a
later statement, or a later iteration of an enclosing loop) binds the name
again before a call reads it.

The copy verdict (`CaptureCopy`) is DEFINITE only on positive evidence that
the capture copies a reference-type object: the binding the closure reads
(`ReadBinding`, its captured read's `outer`) holds the object by value. A
binding whose C++ form sema does not settle -- a pointer-repr Optional, a
pointer-variant union, a rebound or hoisted local (a slot its binds
re-point), a tuple outside a storing container's element, a binding of an
`@error_return` call's result, an open `T` -- may share the object, so it
gets the hedged verdict. A pointer or a view held in the capture refers to
its object rather than holding it, so it is no evidence at all. Every
warned statement is then true of the generated C++, which this module never
changes.

An escaping nested def's parameter captures whose form sema settled
(`TpyNestedDef.storage_captures`, `slot_captures`) take their verdict from
that form, not from the type, and it is NONE: a bare open `T` held in its
storage form copies an unobservable value at a value instantiation and
aliases the caller's object at a reference one; a parameter passed in a
by-value slot copies the slot -- a pointer, or the trait's `T | None`
(`std::optional<T>` of a value).
"""

from __future__ import annotations

from collections.abc import Callable
from enum import Enum
from typing import TYPE_CHECKING

from ..identity_map import IdentityMap, IdentitySet
from ..parse.nodes import (TpyCall, TpyComprehensionGenerator, TpyExpr,
                           TpyForEach, TpyLambda, TpyMethodCall, TpyName,
                           TpyBlock, TpyNestedDef, TpyStmt, TpyTupleUnpack,
                           TpyWhile, lambdas_of, value_capture_lambdas,
                           walk_body_stmts, walk_expr_tree)
from ..prescan import loop_bindings_of
from ..type_def_registry import has_view_param_form
from ..typesys import (CallableType, FrameType, OptionalType, TpyType,
                       contains_reference_type, inner_type_param_names,
                       TupleType, UnionType, is_dyn_protocol,
                       param_takes_ownership, union_borrow_form,
                       pointer_repr_optional, unwrap_qualifiers,
                       unwrap_ref_type, unwrap_send_sync)
from ..value_category import bare_tuple, reference_paths
from .elem_paths import leaf_paths, owned_slot_paths
from .mutation_propagation import (edges_written_slots, receiver_written,
                                   slot_written)
from .pending_num import at_path
from .read_binding import ReadBinding, ReadKind, root_binding
from .takings import Answer, Answers, PartAnswer, capture_taking, take_capture

if TYPE_CHECKING:
    from ..typesys import FunctionInfo
    from .elem_paths import ElemPath
    from .context import (FunctionTrackingState, NestedMutationMark,
                          SemanticContext)

Closure = TpyLambda | TpyNestedDef


class CaptureCopy(Enum):
    """What a by-value capture copies (module docstring)."""
    DEFINITE = "definite"  # a reference-type object, for certain
    HEDGED = "hedged"      # a reference type is involved; sharing not ruled out
    COST = "cost"          # no reference object, an expensive immutable value
    NONE = "none"


class CopyReason(Enum):
    """What an escaping nested def's move analysis found of a capture: why it
    copies rather than moves it -- the text completes the def's warning -- or
    that the capture it moves is still reached."""
    USED_AFTER = (" (used after closure definition, preventing move)."
                  " Reorder code so the closure is the last use, or use"
                  " copy() to make the copy explicit")
    # A closure inside a block: a later read is not ruled out, nor proven.
    MAY_BE_USED_AFTER = (" (may be used again after the closure definition,"
                         " preventing move). Reorder code so the closure is"
                         " the last use, or use copy() to make the copy"
                         " explicit")
    ALIASES = (", which aliases storage it does not own; use copy() to"
               " make the copy explicit")
    READONLY = (" (a readonly object is never given away; use copy() to"
                " make the copy explicit)")
    # The capture is refused (no copy is made): it warns nothing.
    REFUSED = ""
    # Moved, though a name read after the closure points into the object
    # (BUGS.md#escaping-closure-moves-shared-local): no copy to word.
    STILL_REACHED = "still reached"


class ClosureReads:
    """What a closure reads of the names it captures: the binding each
    resolves to where the closure is written (`closure_bindings`), and the
    type every read of it has, when all agree (`read_types`)."""

    def __init__(self) -> None:
        self.bindings: dict[str, ReadBinding | None] = {}
        self.read_types: dict[str, TpyType | None] = {}


def closure_bindings(ctx: 'SemanticContext', closure: Closure) -> ClosureReads:
    """The binding each name the closure captures resolves to where the
    closure is written: its captured reads' `outer` (a def's own nested
    defs' reads included), followed past every enclosing lambda to the
    body that binds it. None for a name every read
    of which resolves inside the closure (a comprehension variable of its
    body shadowing it): the closure never reads the captured binding. A
    module-level name the module does not register as a global
    (`global_scope`) is a local of the module's init body -- a block's
    binding the C++ declares there, not namespace storage.

    `read_types`: per captured name, the type each of its reads has when
    they all have the same one -- a capture narrowed where the closure is
    written (the C++ captures the narrowed member); None when they differ (a
    closure narrowing its capture itself reads the whole value first)."""
    reads = ClosureReads()
    out = reads.bindings
    types = reads.read_types

    def visit(e: TpyExpr) -> bool:
        b = ctx.read_bindings.get(e) if isinstance(e, TpyName) else None
        if b is not None and b.kind is ReadKind.CAPTURED:
            t = ctx.get_expr_type(e)
            types[e.name] = (t if e.name not in types or types[e.name] == t
                             else None)
            if out.get(e.name) is None:
                out[e.name] = root_binding(b)
        elif b is not None and out.get(e.name) is None:
            out[e.name] = None
        if isinstance(e, TpyLambda):
            walk_expr_tree(e.body, visit)
            return False
        return True

    def walk(stmts: list[TpyStmt]) -> None:
        walk_body_stmts(stmts, lambda e: walk_expr_tree(e, visit),
                        lambda s: walk(s.func.body)
                        if isinstance(s, TpyNestedDef) else None)

    if isinstance(closure, TpyLambda):
        walk_expr_tree(closure.body, visit)
    else:
        walk(closure.func.body)
    return reads


def capture_type(closure: Closure, name: str,
                 binding: ReadBinding | None) -> TpyType | None:
    """The type of the binding capture `name` reads: a parameter's declared
    type, an enclosing lambda's parameter type, else the closure's frame
    slot for it (its type where the closure is written)."""
    if binding is not None and binding.kind is ReadKind.PARAM:
        return next((t for p, t in binding.node.params if p == name), None)
    if binding is not None and binding.kind is ReadKind.LAMBDA:
        lam = binding.node
        i = lam.param_names.index(name)
        types = list(lam.inferred_param_types)
        return types[i] if i < len(types) else None
    frame = closure.frame_type
    if isinstance(frame, FrameType):
        for slot in frame.slots:
            if slot.name == name:
                return slot.type
    return None


def classify_capture(ctx: 'SemanticContext', name: str,
                     binding: ReadBinding | None, ctype: TpyType | None,
                     read_type: TpyType | None = None,
                     closure: Closure | None = None) -> CaptureCopy:
    """The copy verdict of by-value capture `name` (module docstring), in
    the body whose function state `ctx.func` is. `read_type`: the type the
    closure's reads of it have (`ClosureReads.read_types`); a value capture
    narrowed to a member copies that member only. A reference capture keeps
    the binding's verdict: its narrowed member's form is not settled here.
    `closure`: an escaping nested def's storage and slot captures take
    their verdict from the capture form sema decided for them."""
    if not isinstance(ctype, TpyType):
        return CaptureCopy.NONE
    if isinstance(closure, TpyNestedDef) and (
            name in closure.storage_captures
            or name in closure.slot_captures):
        return CaptureCopy.NONE
    typ = unwrap_send_sync(unwrap_ref_type(ctype))
    bare = unwrap_qualifiers(typ)
    bare = ctx.view_storage_verdict(bare) or bare
    if not contains_reference_type(bare, held_only=True):
        held = bare
        if isinstance(read_type, TpyType):
            held = unwrap_qualifiers(unwrap_send_sync(
                unwrap_ref_type(read_type)))
            held = ctx.view_storage_verdict(held) or held
        if (not _passed_as_view(ctx, binding, typ)
                and _copies_expensive(held)):
            return CaptureCopy.COST
        return CaptureCopy.NONE
    if (contains_reference_type(bare, open_params_as_values=True,
                                held_only=True)
            and not capture_holds_pointer(ctx.func, name, ctype, binding)
            and not inner_type_param_names(bare)
            and not is_dyn_protocol(bare)
            and _holds_by_value(ctx, name, binding, bare)):
        return CaptureCopy.DEFINITE
    return CaptureCopy.HEDGED


def _parts(ctx: 'SemanticContext', slot: TpyType) -> 'frozenset[ElemPath]':
    """The parts of a captured value of type `slot` whose copy the program
    could tell or pays for: each object in it and, in a tuple with one, each
    value whose copy allocates; without an object, a value whose copy
    allocates as a whole; nothing of a number."""
    bare = unwrap_qualifiers(unwrap_send_sync(unwrap_ref_type(slot)))
    whole = bare_tuple(bare)
    objects = frozenset(
        p for p in (reference_paths(whole) if whole is not None else ((),))
        if contains_reference_type(at_path(bare, p), held_only=True))
    if objects:
        values = {p: at_path(bare, p) for p in leaf_paths(whole) - objects}
        return objects | {
            p for p, t in values.items()
            if _copies_expensive(ctx.view_storage_verdict(t) or t)}
    bare = ctx.view_storage_verdict(bare) or bare
    return frozenset({()}) if _copies_expensive(bare) else frozenset()


def _copyable_parts(ctx: 'SemanticContext', slot: TpyType,
                    parts: 'frozenset[ElemPath]') -> 'frozenset[ElemPath]':
    """Those of `parts` of a captured `slot` whose object has a copy."""
    bare = unwrap_qualifiers(unwrap_send_sync(unwrap_ref_type(slot)))
    return frozenset(p for p in parts
                     if not ctx.object_has_no_copy(at_path(bare, p)))


def _capture_answers(ctx: 'SemanticContext', closure: Closure, name: str,
                     slot: TpyType, copied: bool, verdict: CaptureCopy,
                     reason: 'CopyReason | None', *, sibling: bool) -> Answers:
    """What `closure` does with each part of the variable it captures as
    `name`: moves it in, copies it by `verdict`, or shares it. Of a tuple
    whose type says which elements it owns, the other objects are pointers,
    shared in either form. A nested def (`sibling`) is one object, whatever
    its signature names."""
    parts = _parts(ctx, slot)
    # An open `T`'s storage form is a reference where `T` is an object: the
    # last use of the name hands nothing on for certain.
    if (isinstance(closure, TpyNestedDef) and name in closure.move_captures
            and name not in closure.storage_captures):
        parts = parts if not sibling else frozenset({()})
        taken = (PartAnswer(Answer.COPIED, declared=False)
                 if reason is CopyReason.STILL_REACHED
                 else PartAnswer(Answer.MOVED))
    elif copied and verdict is not CaptureCopy.NONE:
        # A value narrowed where the closure is written is copied as the
        # member it is there.
        parts = parts or frozenset({()})
        # The warning of a readonly object says the copy is certain.
        taken = PartAnswer(Answer.COPIED,
                           declared=reason is not CopyReason.REFUSED,
                           hedged=verdict is CaptureCopy.HEDGED
                           and reason is not CopyReason.READONLY)
    else:
        taken = PartAnswer(Answer.SHARED)
    owned = owned_slot_paths(slot)
    owned = parts - (reference_paths(slot) - owned) if owned else parts
    if taken.answer is Answer.COPIED and reason is None and not sibling:
        # An object without a copy: the capture is a pointer to it, or the
        # program is refused. Where a def's move analysis found it copied,
        # that reason stands.
        owned = _copyable_parts(ctx, slot, owned)
    return tuple((path, taken if path in owned
                  else PartAnswer(Answer.SHARED)) for path in sorted(parts))


def _record_captures(ctx: 'SemanticContext', closure: Closure,
                     reads: ClosureReads,
                     reasons: 'dict[str, CopyReason]',
                     settled: Callable[[TpyType], TpyType]) -> None:
    """Write the entry (`takings.Taking`) of every variable `closure`
    captures, and which of them it owns, for the lowering
    (`TpyLambda.owned_captures`)."""
    siblings = ctx.func.closure_captured_defs.get(closure) or {}
    by_value = by_value_captures(closure, reads.bindings)
    owned: list[str] = []
    for name in closure.captured_names:
        sibling = siblings.get(name)
        if sibling is not None:
            held = closure_holding(ctx, sibling, IdentitySet())
            verdict = held[1] if held is not None else CaptureCopy.NONE
            copied = copies_sibling(closure, name)
            slot: TpyType | None = CallableType(
                tuple(t for _, t in sibling.func.params),
                sibling.func.return_type)
        else:
            binding = reads.bindings.get(name)
            slot = capture_type(closure, name, binding)
            copied = name in by_value
            verdict = (classify_capture(ctx, name, binding, slot,
                                        reads.read_types.get(name), closure)
                       if copied else CaptureCopy.NONE)
            if verdict in (CaptureCopy.DEFINITE, CaptureCopy.COST):
                owned.append(name)
        assert isinstance(slot, TpyType), (name, closure.loc)
        slot = settled(slot)
        take_capture(ctx, closure, name, slot, _capture_answers(
            ctx, closure, name, slot, copied, verdict, reasons.get(name),
            sibling=sibling is not None))
    if isinstance(closure, TpyLambda):
        closure.owned_captures = frozenset(owned)


def _copied_as(ctx: 'SemanticContext', closure: Closure,
               name: str) -> 'CaptureCopy | None':
    """How the warning of capture `name` words its copy, by its entry; None
    where the entry says the closure makes none, or none that is warned."""
    entry = capture_taking(ctx, closure, name)
    copies = [part for _path, part in entry.answers or ()
              if part.answer is Answer.COPIED and part.declared]
    if not copies:
        return None
    if any(part.hedged for part in copies):
        return CaptureCopy.HEDGED
    return (CaptureCopy.DEFINITE if contains_reference_type(
        unwrap_qualifiers(entry.slot), held_only=True) else CaptureCopy.COST)


def _held_as_pointer(typ: TpyType) -> bool:
    """A type whose borrow form is a pointer to its object: a capture
    of a binding of it copies the pointer."""
    return pointer_repr_optional(typ) is not None or union_borrow_form(typ) is not None


def capture_holds_pointer(fs: 'FunctionTrackingState', name: str,
                          ctype: TpyType | None,
                          binding: ReadBinding | None) -> bool:
    """THE capture-form fact: whether a by-value capture of local `name`
    (of type `ctype`, in the body whose function state is `fs`) copies a
    pointer rather than the object it refers to -- its type's borrow form is
    a pointer, or the body's local (`binding`; a lambda parameter and a
    comprehension variable are scopes of their own) is held in a slot its
    binds re-point. The copy verdict (`classify_capture`) and the
    escaping-capture refusal both read it."""
    if not isinstance(ctype, TpyType):
        return False
    if _held_as_pointer(unwrap_send_sync(unwrap_ref_type(ctype))):
        return True
    own_scope = binding is not None and (
        binding.kind is ReadKind.LAMBDA
        or isinstance(binding.node, TpyComprehensionGenerator))
    return not own_scope and _slot_bound(fs, name)


def _copies_expensive(t: TpyType) -> bool:
    """Whether a copy of value `t` allocates (`is_expensive_copy`), through
    the members of an Optional, a union and a tuple, which hold them in
    place. Not `is_expensive_copy` of the wrapper alone, which answers for
    its own shape (BUGS.md#optional-union-expensive-member-not-expensive)."""
    t = unwrap_qualifiers(t)
    if isinstance(t, (OptionalType, UnionType, TupleType)):
        return any(_copies_expensive(m) for m in t.inner_types())
    return t.is_expensive_copy()


def _passed_as_view(ctx: 'SemanticContext', binding: ReadBinding | None,
                    typ: TpyType) -> bool:
    """A parameter whose passing form is a view of the caller's buffer
    (`has_view_param_form`: `str`, `bytes`, an Optional of one) and that
    takes no ownership: its capture copies the view. Not one the body
    rebinds, which then holds a value of its own."""
    if (binding is None or param_takes_ownership(typ)
            or not has_view_param_form(typ)):
        return False
    if binding.kind is ReadKind.LAMBDA:
        return True
    if binding.kind is not ReadKind.PARAM:
        return False
    fs = ctx.func
    # An enclosing function's parameter: its rebinds are not in this state,
    # so it reads as passed.
    return (binding.node is not fs.current_function
            or not (binding.name in fs.current_rebound_params
                    or _slot_bound(fs, binding.name)))


def _holds_by_value(ctx: 'SemanticContext', name: str,
                    binding: ReadBinding | None, bare: TpyType) -> bool:
    """Whether the binding holds its object by value, so the capture
    copies it: a local bound once, never hoisted, from no `@error_return`
    call; a parameter never rebound; an iteration step or comprehension
    variable; an enclosing lambda's parameter. A tuple holds its reference
    elements by value only as an element of a container that stores them
    (an iteration step, a comprehension variable); any other tuple may be
    the borrow form, a tuple of pointers. A local held in a slot its binds
    re-point is `capture_holds_pointer`'s, asked before this."""
    if binding is None:
        return False
    fs = ctx.func
    kind = binding.kind
    is_tuple = isinstance(bare, TupleType)
    if kind is ReadKind.LAMBDA:
        return not is_tuple
    if kind in (ReadKind.LOCAL, ReadKind.PARAM):
        if is_tuple or binding.node is not fs.current_function:
            return False
        if kind is ReadKind.PARAM:
            return name not in fs.current_rebound_params
        decl = fs.var_decl_by_name.get(name)
        return not _calls_error_return(decl.init if decl is not None
                                       else None)
    if kind is ReadKind.SITE:
        node = binding.node
        if isinstance(node, TpyComprehensionGenerator):
            return not is_tuple or _stores_elements(ctx, node.iterable)
        if isinstance(node, TpyForEach):
            return not is_tuple or _stores_elements(ctx, node.iterable)
        if isinstance(node, TpyTupleUnpack) and node.is_loop_head:
            return not is_tuple
    return False


def _stores_elements(ctx: 'SemanticContext', container: TpyExpr) -> bool:
    """Whether `container` holds its elements in storage of its own that an
    iteration step refers to, so a tuple element is the storage form;
    another iterator may hand out a tuple of borrows."""
    t = ctx.get_expr_type(container)
    if not isinstance(t, TpyType):
        return False
    bare = unwrap_qualifiers(t)
    return not isinstance(bare, TupleType) and bare.subscript_borrows()


def _slot_bound(fs: 'FunctionTrackingState', name: str) -> bool:
    """A local held in a slot its binds re-point (rebound or hoisted): its
    capture may copy the pointer. Read off the function state, since the
    ownership table is written after the closure pass."""
    return (name in fs.current_reassigned_vars or name in fs.hoisted_vars
            or fs.placement.backs_at_entry(name))


def _calls_error_return(init: TpyExpr | None) -> bool:
    """Whether a binding's value comes through an `@error_return` call,
    whose result the binding may refer to rather than hold."""
    if init is None:
        return False
    found = False

    def visit(e: TpyExpr) -> bool:
        nonlocal found
        if isinstance(e, (TpyCall, TpyMethodCall)):
            fi = getattr(e, "resolved_function_info", None)
            found = found or (fi is not None and bool(fi.error_return_type))
        return not found

    walk_expr_tree(init, visit)
    return found


# --- The warnings ------------------------------------------------------

def closure_noun(closure: Closure) -> str:
    """How a warning names the closure: a lambda by its line, a nested
    def by its name."""
    if isinstance(closure, TpyNestedDef):
        return f"nested function '{closure.func.name}'"
    line = closure.loc.line if closure.loc is not None else "?"
    return f"lambda at line {line}"


def copy_message(closure: Closure, name: str, verdict: CaptureCopy,
                 reason: CopyReason | None = None) -> str:
    """The copy warning of capture `name`, worded for `verdict`; a nested
    def's capture its move analysis gave `reason` keeps that wording."""
    # The lever names a parameter: a closure returned, bound to a local or
    # stored in a field has none to declare.
    share = "" if closure.escapes_without_parameter else _SHARE
    if reason is not None and isinstance(closure, TpyNestedDef):
        fname = closure.func.name
        if reason is CopyReason.READONLY:
            # A readonly capture writes nothing: only the outside's later
            # changes go unseen.
            return (f"Escaping closure '{fname}' copies '{name}' when it is"
                    f" created; later changes to the original are not seen"
                    f" by '{fname}'{reason.value}")
        if verdict is CaptureCopy.HEDGED:
            return (f"Escaping closure '{fname}' may keep its own copy of"
                    f" local '{name}'{reason.value}; changes the closure"
                    f" makes to it may not be seen outside it{share}")
        if verdict is CaptureCopy.DEFINITE:
            return (f"Escaping closure '{fname}' copies local"
                    f" '{name}'{reason.value}; changes the closure makes to"
                    f" it are not seen outside it{share}")
        return f"Escaping closure '{fname}' copies local '{name}'{reason.value}"
    subject = closure_noun(closure)
    if verdict is CaptureCopy.DEFINITE:
        return (f"{subject} copies the object '{name}' refers to when it is"
                f" created; it works on its own copy: changes made to that"
                f" object after this are not seen by it, and changes it makes"
                f" are not seen outside it (a Python closure shares the"
                f" object){share}")
    if verdict is CaptureCopy.HEDGED:
        return (f"{subject} may keep its own copy of '{name}': changes made"
                f" after it is created may not be seen by it, and changes it"
                f" makes may not be seen outside it{share}")
    return f"{subject} copies '{name}' when it is created"


# The lever that keeps the object shared: a `Fn` parameter is a template
# the closure binds by reference.
_SHARE = "; declare the parameter `Fn[...]` to share the object"


def loop_message(closure: Closure, name: str, definite: bool) -> str:
    """The loop-rebinding warning of capture `name`; `definite` when the
    closure certainly keeps its own iteration's value
    (`_keeps_own_iteration`)."""
    noun = ("lambda" if isinstance(closure, TpyLambda)
            else closure_noun(closure))
    if definite:
        return (f"'{name}' is bound again on each iteration; the {noun}"
                f" keeps the value from its own iteration, while a Python"
                f" closure called after the loop sees the last one")
    return (f"'{name}' may be bound again on each iteration; the {noun} may"
            f" keep the value from its own iteration, while a Python closure"
            f" called after the loop sees the last one")


def rebound_after_message(name: str) -> str:
    return (f"Escaping closure captures local '{name}' by value, but"
            f" '{name}' is reassigned after the closure is created; the"
            f" closure keeps the value from capture time (CPython would"
            f" observe the later value). Capture a fresh local that is"
            f" not reassigned (e.g. `snap = {name}`), or use copy() to"
            f" make the snapshot explicit.")


def by_value_captures(closure: Closure,
                      bindings: dict[str, ReadBinding | None]) -> list[str]:
    """The names `closure` copies and reads: a by-value lambda's captures,
    an escaping def's captures it neither moves, references nor declares
    nonlocal. Not a method's receiver, which the closure captures as
    itself, nor a name the closure's body only shadows
    (`closure_bindings`), nor module storage, which the closure reads in
    place as a Python closure does."""
    if isinstance(closure, TpyLambda):
        names = (list(closure.captured_names) if closure.captures_by_value
                 else [])
    elif closure.escapes:
        names = [n for n in closure.captured_names
                 if n not in closure.ref_captures
                 and n not in closure.move_captures
                 and n not in closure.nonlocal_names]
    else:
        names = []
    return [n for n in names
            if not (n in bindings and (bindings[n] is None
                                       or bindings[n].kind
                                       in (ReadKind.RECEIVER,
                                           ReadKind.MODULE)))]


def copies_sibling(closure: Closure, name: str) -> bool:
    """Whether `closure` copies the nested def it captures as `name`
    rather than moving it in or referring to it."""
    if isinstance(closure, TpyLambda):
        return closure.captures_by_value
    return closure.escapes and name not in closure.move_captures


def closure_holding(ctx: 'SemanticContext', closure: TpyNestedDef,
                    seen: IdentitySet) -> tuple[str, CaptureCopy] | None:
    """A capture an escaping nested def holds by value (copied or moved
    in) whose copy is not free, with its copy verdict -- what a copy of the
    closure object duplicates; through the nested defs it holds in turn.
    None when copying it duplicates nothing costly."""
    if not closure.escapes or closure in seen:
        return None
    seen.add(closure)
    reads = closure_bindings(ctx, closure)
    bindings = reads.bindings
    sibling_defs = ctx.func.closure_captured_defs.get(closure) or {}
    held = by_value_captures(closure, bindings)
    held += [n for n in closure.captured_names
             if n in closure.move_captures and n not in held]
    for name in held:
        if name in sibling_defs:
            continue
        binding = bindings.get(name)
        ctype = capture_type(closure, name, binding)
        # A capture none of whose parts has a copy duplicates nothing: each is
        # a pointer, or the program is refused.
        if isinstance(ctype, TpyType) and not _copyable_parts(
                ctx, ctype, _parts(ctx, ctype) or frozenset({()})):
            continue
        verdict = classify_capture(ctx, name, binding, ctype,
                                   reads.read_types.get(name), closure)
        if verdict is not CaptureCopy.NONE:
            return name, verdict
    for name, sibling in sibling_defs.items():
        found = closure_holding(ctx, sibling, seen)
        if found is not None:
            return found
    return None


def sibling_copy_message(closure: Closure, name: str,
                         held: tuple[str, CaptureCopy],
                         reason: CopyReason | None) -> str:
    """The warning of `closure` copying the nested def `name`, which holds
    capture `held` by value: the copy duplicates it too. `reason`: the
    body uses `name` again after the closure (USED_AFTER), so the two live
    side by side and the warning says they do not share the held object;
    or it may (MAY_BE_USED_AFTER), which the warning says without that
    claim."""
    inner, verdict = held
    what = (f"what it may hold of '{inner}'" if verdict is CaptureCopy.HEDGED
            else f"its own copy of '{inner}'")
    proven = reason is CopyReason.USED_AFTER
    apart = ("" if not proven or verdict is CaptureCopy.COST
             else "; a change made through one copy is not seen through"
                  " the other (Python closures share it)")
    use = "is used" if proven else "may be used again"
    if reason is not None and isinstance(closure, TpyNestedDef):
        fname = closure.func.name
        return (f"Escaping closure '{fname}' copies nested function '{name}',"
                f" and with it {what} ('{name}' {use} after the closure"
                f" definition, preventing a move){apart}. Reorder code so the"
                f" closure is the last use of '{name}'")
    used = f"; '{name}' {use} after it" if reason is not None else ""
    return (f"{closure_noun(closure)} copies nested function '{name}' when"
            f" it is created, and with it {what}{used}{apart}")


def warn_once(ctx: 'SemanticContext', message: str, node: Closure) -> None:
    """Emit a capture warning once per source position: the two bodies of
    an `@auto_readonly` pair are one source occurrence. Two macros' lambdas
    share the line of the call, and are two."""
    loc = node.loc
    key = ((loc.line, loc.column, loc.macros, message)
           if loc is not None else None)
    if key is not None:
        if key in ctx.capture_warnings:
            return
        ctx.capture_warnings.add(key)
    ctx.warning(message, node)


def warn_closure_captures(ctx: 'SemanticContext', body: list[TpyStmt],
                          settled: Callable[[TpyType], TpyType],
                          def_reasons: IdentityMap | None = None) -> None:
    """The entry of every variable a closure `body` creates captures, at the
    type `settled` gives it, then every warning of the by-value ones (nested
    lambdas included; a nested def's own body is its own): what each capture
    copies, as its entry says, a capture the body binds again at a later
    top-level statement, and one a loop around the closure binds again each
    iteration. `def_reasons`: per escaping nested def, the `CopyReason` of
    each capture its move analysis copies."""
    defs: list[TpyNestedDef] = []
    loops: list[TpyStmt] = []
    # The statements a function runs one after the other: its own and, as a
    # called function's would be, those of each macro block in it.
    runs = [body]

    def on_stmt(s: TpyStmt) -> None:
        if isinstance(s, TpyNestedDef):
            defs.append(s)
        elif isinstance(s, TpyBlock):
            runs.append(s.body)
        elif isinstance(s, (TpyForEach, TpyWhile)):
            loops.append(s)

    walk_body_stmts(body, lambda e: None, on_stmt)
    every = lambdas_of(body, nested=True)
    lambdas = [(lam, chain) for lam, chain in every if lam.captures_by_value]
    closures: list[Closure] = [*defs, *(lam for lam, _ in lambdas)]
    reads_of: IdentityMap = IdentityMap(
        (closure, closure_bindings(ctx, closure))
        for closure in (*defs, *(lam for lam, _ in every)))
    reasons_of = def_reasons if def_reasons is not None else IdentityMap()
    for closure, reads in reads_of.items():
        _record_captures(ctx, closure, reads, reasons_of.get(closure) or {},
                         settled)
    # A lambda inside one that copies the same binding copies that copy,
    # which nothing else reaches: the enclosing lambda's warning speaks
    # for it.
    inherited: IdentityMap = IdentityMap(
        (lam, {n for outer in chain if outer.captures_by_value
               for n in outer.captured_names
               if _same_binding(reads_of[lam].bindings.get(n),
                                reads_of[outer].bindings.get(n))})
        for lam, chain in lambdas)
    captures: IdentityMap = IdentityMap()
    for closure in closures:
        bindings = reads_of[closure].bindings
        copied = by_value_captures(closure, bindings)
        reasons = reasons_of.get(closure) or {}
        skip = set(inherited.get(closure) or ()) | {
            n for n, r in reasons.items() if r is CopyReason.REFUSED}
        names = [n for n in copied if n not in skip]
        # A storage capture the closure takes over is still a value of its
        # own, which a later rebinding does not reach.
        held = names + [n for n in getattr(closure, "storage_captures", ())
                        if n in closure.move_captures and n not in names
                        and n not in skip]
        captures[closure] = (held, bindings)
        sibling_defs = ctx.func.closure_captured_defs.get(closure) or {}
        for name, sibling in sibling_defs.items():
            if _copied_as(ctx, closure, name) is not None:
                # What the copy duplicates, which its words name.
                inner = closure_holding(ctx, sibling, IdentitySet())
                assert inner is not None, (name, closure.loc)
                warn_once(ctx, sibling_copy_message(
                    closure, name, inner, reasons.get(name)), closure)
        for name in names:
            verdict = _copied_as(ctx, closure, name)
            if name not in sibling_defs and verdict is not None:
                warn_once(ctx, copy_message(closure, name, verdict,
                                            reasons.get(name)), closure)
    for closure in closures:
        names, bindings = captures[closure]
        for name in names:
            binding = bindings.get(name)
            if (binding is not None and binding.kind is ReadKind.SITE
                    and isinstance(binding.node, TpyComprehensionGenerator)):
                warn_once(ctx, loop_message(closure, name, True), closure)
    for run in runs:
        _warn_rebound_after(ctx, run, captures)
    for loop in loops:
        _warn_loop_rebinds(ctx, loop, captures)


def _same_binding(a: ReadBinding | None, b: ReadBinding | None) -> bool:
    """Whether two closures' reads of a name resolve to one binding."""
    return (a is not None and b is not None and a.kind is b.kind
            and a.name == b.name and a.node is b.node)


def _warn_rebound_after(ctx: 'SemanticContext', body: list[TpyStmt],
                        captures: IdentityMap) -> None:
    """A closure at a top-level statement of `body` whose capture a later
    top-level statement binds again: the closure keeps the value it
    captured. A nested def bound deeper has no position here and is
    skipped."""
    later: set[str] = set()
    found: list[tuple[Closure, str]] = []
    for stmt in reversed(body):
        if isinstance(stmt, TpyNestedDef):
            at: list[Closure] = [stmt]
        else:
            at = [lam for lam, _ in value_capture_lambdas([stmt])]
        for closure in reversed(at):
            names, _bindings = captures.get(closure) or ([], {})
            stale = [n for n in names if n in later]
            if stale:
                found.append((closure, stale[0]))
        later |= ctx.fact_kills([stmt]).names
    for closure, name in reversed(found):
        warn_once(ctx, rebound_after_message(name), closure)


def _warn_loop_rebinds(ctx: 'SemanticContext', loop: TpyStmt,
                       captures: IdentityMap) -> None:
    """A closure in `loop`'s body whose capture a pass of the loop binds
    again (`LoopBindings`): each closure may keep its own iteration's
    value. Not an escape-hoisted local, which every closure reads through
    one slot, as a Python cell does."""
    facts = loop_bindings_of(ctx.loop_bindings, loop, ctx.write_summaries)
    fs = ctx.func
    inside: list[Closure] = [lam for lam, _ in
                             value_capture_lambdas(loop.body, nested=True)]
    # A name of a macro's block in the body is a new variable on each pass.
    fresh: set[str] = set()

    def on_stmt(s: TpyStmt) -> None:
        if isinstance(s, TpyNestedDef):
            inside.append(s)
        elif isinstance(s, TpyBlock):
            fresh.update(s.names)
    walk_body_stmts(loop.body, lambda e: None, on_stmt)
    rebound = (facts.body | facts.target) - fresh
    for closure in inside:
        names, bindings = captures.get(closure) or ([], {})
        for name in names:
            binding = bindings.get(name)
            if (binding is None or name not in rebound
                    or fs.placement.backs_at_entry(name)):
                continue
            if (binding.kind is ReadKind.SITE
                    or (binding.kind in (ReadKind.LOCAL, ReadKind.PARAM)
                        and binding.node is fs.current_function)):
                definite = _keeps_own_iteration(ctx, closure, name, binding,
                                                facts.target)
                warn_once(ctx, loop_message(closure, name, definite),
                          closure)


def _keeps_own_iteration(ctx: 'SemanticContext', closure: Closure,
                         name: str, binding: ReadBinding,
                         targets: frozenset[str]) -> bool:
    """Whether each closure certainly keeps its own iteration's value of
    rebound capture `name`: a loop's own variable, a value local the loop
    binds again, or an object the closure certainly copies
    (`CaptureCopy.DEFINITE`). Any other reference or Optional local may be
    held in one slot each pass writes in place, which every closure then
    reads as a Python cell is read; sema does not settle which."""
    if binding.kind is ReadKind.SITE or name in targets:
        return True
    t = capture_type(closure, name, binding)
    if not isinstance(t, TpyType):
        return False
    bare = unwrap_qualifiers(unwrap_send_sync(unwrap_ref_type(t)))
    if (not isinstance(bare, OptionalType)
            and not contains_reference_type(bare, held_only=True)):
        return True
    return classify_capture(ctx, name, binding, t) is CaptureCopy.DEFINITE


# --- A closure handed to a Sync slot ------------------------------------

def written_capture(ctx: 'SemanticContext', source: TpyExpr
                    ) -> tuple[Closure, str, str | None] | None:
    """A capture the closure `source` stands for (a lambda, or a reference
    to an escaping nested def) holds by value and whose body may write it,
    with the name of the callee that may (None: the body stores into it
    itself); None when it writes no copy. Both read the mutation marks
    their body made (`NestedMutationMark`), with final mutation facts: the
    copy is the closure's own, so calls from several threads would race
    on it."""
    if isinstance(source, TpyLambda):
        entry = ctx.nested_def_writes.get(source)
    else:
        fi = getattr(source, "function_ref_info", None)
        if fi is None:
            return None
        entry = (ctx.nested_def_writes.get(fi)
                 or ctx.nested_def_writes.get(fi.root))
    if entry is None:
        return None
    closure, marks = entry.closure, entry.marks
    if isinstance(closure, TpyNestedDef) and not closure.escapes:
        return None
    bindings = closure_bindings(ctx, closure).bindings
    copied = set(by_value_captures(closure, bindings))
    if isinstance(closure, TpyNestedDef):
        copied |= {n for n in closure.captured_names
                   if n in closure.move_captures}
    for mark in marks:
        name = mark.key.root
        if name not in copied:
            continue
        if mark_writes(mark):
            callee = mark.callee
            return closure, name, (mark.via if callee is None
                                   else callee.name)
    return None


def mark_writes(mark: 'NestedMutationMark') -> bool:
    """Whether a closure body's mutation mark writes its storage, with
    final mutation facts: a mark deferred to a callee writes only when
    that callee writes through the slot it was handed."""
    callee = mark.callee
    if callee is None:
        return True
    return (receiver_written(callee.root) if mark.slot == -1
            else slot_written(mark.writes, callee.root, mark.slot,
                              lent=mark.lent))


def nested_def_param_written(ctx: 'SemanticContext', fi: 'FunctionInfo',
                             idx: int) -> bool | None:
    """Whether the nested def `fi` writes through its parameter `idx`,
    read off what its body recorded (`ClosureWrites`) with final mutation
    facts, as a lambda's parameter site is decided; None for a function
    that is not a nested def."""
    entry = (ctx.nested_def_writes.get(fi)
             or ctx.nested_def_writes.get(fi.root))
    if entry is None or not isinstance(entry.closure, TpyNestedDef):
        return None
    params = fi.root.params
    if not 0 <= idx < len(params):
        return None
    name = params[idx].name
    if any(mark.key.root == name and mark_writes(mark)
           for mark in entry.marks):
        return True
    return idx in edges_written_slots(entry.param_edges)


def sync_write_message(closure: Closure, name: str,
                       callee: str | None) -> str:
    how = (f"its call to '{callee}' may write it" if callee is not None
           else "it stores into it")
    return (f"{closure_noun(closure)} is not Sync: it holds its own copy of"
            f" '{name}' and {how}, so calls from several threads would race"
            f" on that copy")
