"""Method expansion sema pass.

Runs between `parse.resolve_refs` and `register_enum` on the
module, and owns four transformations for record methods (free functions
are not expanded here):

1. Self-flag derivation -- walks `method.self_annotation` to set
   `is_consuming` (`Own[Self]`), `auto_own` (`AutoOwnType(Self)`),
   `auto_readonly` (`AutoReadonlyType(Self)`).
2. Self-annotation validation -- raises `SemanticError` for
   `Own[Self]` / `auto_own[Self]` / `auto_readonly[Self]` on
   `__init__` / `__del__`, plus the `@readonly` / `@auto_readonly`
   combinability checks.
3. Wrapping -- applies `AutoReadonlyType` to eligible params when the
   method carries `@auto_readonly`, detects per-param
   `auto_readonly[T]` to set the flag, and wraps the first non-self
   param of a `@property` setter with `Own[T]` when non-value.
4. Cloning -- expands `auto_readonly` methods into mutable + const
   overload pairs (`strip_auto_readonly` / `apply_auto_readonly`) and
   `auto_own` methods into borrowing + consuming pairs (`strip_auto_own`
   / `apply_auto_own`).  Clones replace the original entry in
   `record.methods` so registration sees the expanded list.

Parser state consumed here:
  - `TpyFunction.self_annotation`: resolved self type.
  - `TpyFunction.has_auto_readonly_decorator`: true iff `@auto_readonly`
    was attached.  Cleared on every clone once expanded.
  - `TpyFunction.auto_readonly`: pre-set to True for `@property` getters
    by `_parse_class` so cloning covers getters uniformly.
"""

from __future__ import annotations

import copy
import dataclasses
from typing import Iterator

from ..parse import TpyExpr, TpyFunction, TpyRecord
from ..parse.nodes import OverloadForm
from ..typesys import (
    LiteralType,
    UnionType,
    AutoOwnType,
    AutoReadonlyType,
    IMPLICIT_AUTO_READONLY_METHODS,
    OptionalType,
    OwnType,
    ReadonlyType,
    SelfType,
    apply_auto_own,
    apply_auto_readonly,
    auto_readonly_components,
    param_access_core,
    readonly_protects,
    TupleType,
    TpyType,
    has_auto_readonly,
    strip_auto_own,
    strip_auto_readonly,
)
from ..diagnostics import SemanticError
from ..modules.defs import COMPARISON_DUNDERS
from .literal_utils import literal_member
from ..identity_map import IdentityMap


_SELF_BARRED_METHODS = ("__init__", "__del__")


def expand_methods_for_record(record: TpyRecord) -> IdentityMap[TpyFunction, bool]:
    """Expand methods on a single record in place, and return the readonly
    halves of the pairs a method gets whatever is spelled -- a property
    getter's and a reference-returning dunder's
    (`_apply_implicit_auto_readonly`), which registration records as
    `ReadonlyCause.PAIR` -- each with whether the user spelled the pair too.

    Safe to call after macros have added methods: `_expand_one` is
    idempotent on already-expanded clones (their `self_annotation` is
    cleared and the transient `auto_readonly` / `auto_own` flags are
    already False), so methods added by the module-level run are left
    untouched when the per-record run visits them again.
    """
    implicit: IdentityMap[TpyFunction, bool] = IdentityMap()
    record.methods = list(_expand_record_methods(record, implicit))
    return implicit


def _expand_record_methods(record: TpyRecord,
                           implicit: IdentityMap[TpyFunction, bool]
                           ) -> Iterator[TpyFunction]:
    for method in record.methods:
        yield from _expand_one(method, implicit)


def _expand_one(method: TpyFunction,
                implicit: IdentityMap[TpyFunction, bool]) -> list[TpyFunction]:
    """Expand a single method into one or more TpyFunction entries.

    Order matters:
      1. Self-flag derivation -- populates `is_consuming` / `auto_own` /
         `auto_readonly` from `self_annotation` before validation reads
         the combined state.
      2. Validation -- runs against freshly-derived flags.
      3. Wrapping -- applies AutoReadonlyType / Own[T] mutations to
         params. Must run before cloning because the cloner walks the
         AutoReadonlyType markers to produce mutable / const halves.
      4. Cloning -- replaces the single method with its expansion.
    """
    if method.is_staticmethod or not method.is_method:
        # Not a regular method -- nothing to expand.
        return [method]

    _derive_self_flags(method)
    _validate_self_annotation(method)
    if method.is_pure:
        # @pure makes every operand readonly, self included: it wins over a
        # receiver-only `self: readonly[Self]` / `self: auto_readonly[Self]`.
        # A pair stays only where something else follows the receiver (an
        # `auto_readonly[...]` operand or result, a property's getter), and
        # its halves keep every parameter readonly (`declares_whole_readonly`).
        method.readonly_self = False
        if (isinstance(method.self_annotation, AutoReadonlyType)
                and _auto_readonly_marker(method) is None
                and not method.is_property_getter):
            method.auto_readonly = False
    if method.name in COMPARISON_DUNDERS:
        # A comparison dunder is implicitly readonly as a whole, argument
        # included: a spelled `self: readonly[Self]` does not narrow that
        # to the receiver, and an `auto_readonly` spelling gets no mutable
        # half -- one variant, readonly as the plain spelling is.
        method.readonly_self = False
        method.auto_readonly = False
        method.has_auto_readonly_decorator = False
        method.params = [(n, strip_auto_readonly(t)) for n, t in method.params]
        if method.return_type is not None:
            method.return_type = strip_auto_readonly(method.return_type)
    pair_spelled = _apply_implicit_auto_readonly(method)
    _apply_auto_readonly_decorator_wrapping(method)
    _detect_per_param_auto_readonly(method)
    _check_auto_readonly_generic_method(method)
    _apply_property_setter_wrapping(method)
    _mark_whole_result_follows_receiver(method)

    if method.readonly_self and method.auto_readonly_params_resolved:
        # Already the expanded const half: a second pass keeps it.
        return [method]
    if method.readonly_self:
        # The const half of the pair alone: a mutable receiver runs it too.
        const = _clone_auto_readonly(method)[1]
        const.readonly_self = True
        # One callable, not a pair's half.
        const.auto_readonly_polarity = None
        return [const]
    if method.auto_readonly:
        clones = _clone_auto_readonly(method)
        if pair_spelled is not None:
            implicit[clones[1]] = pair_spelled
        return clones
    if method.auto_own:
        return _clone_auto_own(method)
    # Consuming method (Own[Self]) isn't cloned, but clear self_annotation
    # for symmetry with the cloned paths: a second `_expand_one` pass
    # shouldn't re-derive flags. Idempotent today either way, but keeps
    # the "expansion done -> self_annotation is None" invariant uniform.
    method.self_annotation = None
    return [method]


def _derive_self_flags(method: TpyFunction) -> None:
    stype = method.self_annotation
    if stype is None:
        return
    if isinstance(stype, OwnType) and isinstance(stype.wrapped, SelfType):
        method.is_consuming = True
    elif isinstance(stype, AutoOwnType) and isinstance(stype.wrapped, SelfType):
        method.auto_own = True
    elif isinstance(stype, AutoReadonlyType) and isinstance(stype.wrapped, SelfType):
        method.auto_readonly = True
    elif isinstance(stype, ReadonlyType) and isinstance(stype.wrapped, SelfType):
        method.readonly_self = True


def _validate_self_annotation(method: TpyFunction) -> None:
    """Raise SemanticError for invalid self annotations.

    Includes the catch-all shape check that used to live in the parser:
    only `Own[Self]`, `auto_own[Self]`, and `auto_readonly[Self]` are
    accepted on `self`.
    """
    stype = method.self_annotation
    if stype is None:
        return

    shape_ok = (
        isinstance(stype, (OwnType, AutoOwnType, AutoReadonlyType, ReadonlyType))
        and isinstance(stype.wrapped, SelfType)
    )
    if not shape_ok:
        raise SemanticError(
            f"Only 'Own[Self]', 'auto_own[Self]', 'auto_readonly[Self]' or "
            f"'readonly[Self]' is allowed as a type annotation for 'self', "
            f"got '{stype}'",
            loc=method.loc,
        )

    if isinstance(stype, ReadonlyType):
        if method.name in _SELF_BARRED_METHODS:
            raise SemanticError(
                f"readonly[Self] is not allowed on '{method.name}'",
                loc=method.loc,
            )
        if method.declared_readonly:
            raise SemanticError(
                f"'self: readonly[Self]' cannot be combined with @readonly on "
                f"method '{method.name}'; @readonly already makes self readonly",
                loc=method.loc,
            )
        if method.readonly_opt_out:
            raise SemanticError(
                f"'self: readonly[Self]' cannot be combined with "
                f"@readonly(False) on method '{method.name}'",
                loc=method.loc,
            )
        if (method.has_auto_readonly_decorator
                or (method.auto_readonly and not method.is_property_getter)):
            raise SemanticError(
                f"'self: readonly[Self]' cannot be combined with "
                f"@auto_readonly on method '{method.name}'",
                loc=method.loc,
            )
        what = _auto_readonly_marker(method)
        if what is not None:
            # `auto_readonly[...]` follows the receiver's access, which
            # `readonly[Self]` fixes: there is no pair to follow.
            raise SemanticError(
                f"'self: readonly[Self]' cannot be combined with "
                f"'auto_readonly[...]' on {what} of method '{method.name}'; "
                f"spell it 'readonly[...]', or drop it to keep it mutable",
                loc=method.loc,
            )
        return

    if isinstance(stype, OwnType) and isinstance(stype.wrapped, SelfType):
        if method.name in _SELF_BARRED_METHODS:
            raise SemanticError(
                f"Own[Self] is not allowed on '{method.name}'",
                loc=method.loc,
            )
        if method.declared_readonly:
            raise SemanticError(
                f"Own[Self] cannot be combined with @readonly on method "
                f"'{method.name}'",
                loc=method.loc,
            )
        return

    if isinstance(stype, AutoOwnType) and isinstance(stype.wrapped, SelfType):
        if method.name in _SELF_BARRED_METHODS:
            raise SemanticError(
                f"auto_own[Self] is not allowed on '{method.name}'",
                loc=method.loc,
            )
        if method.declared_readonly:
            raise SemanticError(
                f"auto_own[Self] cannot be combined with @readonly on method "
                f"'{method.name}'",
                loc=method.loc,
            )
        return

    if (isinstance(stype, AutoReadonlyType)
            and isinstance(stype.wrapped, SelfType)):
        if method.name in _SELF_BARRED_METHODS:
            raise SemanticError(
                f"auto_readonly[Self] is not allowed on '{method.name}'",
                loc=method.loc,
            )
        if method.declared_readonly:
            raise SemanticError(
                f"auto_readonly[Self] cannot be combined with @readonly on "
                f"method '{method.name}'",
                loc=method.loc,
            )
        if method.has_auto_readonly_decorator:
            raise SemanticError(
                f"'self: auto_readonly[Self]' cannot be combined with the "
                f"@auto_readonly decorator on method '{method.name}'",
                loc=method.loc,
            )
        return


def _auto_readonly_marker(method: TpyFunction) -> str | None:
    """Where `method`'s signature spells an `auto_readonly[...]` marker:
    the first marked parameter (`*args` / `**kwargs` included), else the
    result, worded for a diagnostic; None when it spells none."""
    operands = list(method.params)
    if method.vararg_type is not None:
        operands.append((f"*{method.vararg_name}", method.vararg_type))
    if method.kwarg_type is not None:
        operands.append((f"**{method.kwarg_name}", method.kwarg_type))
    marked = next((n for n, t in operands if has_auto_readonly(t)), None)
    if marked is not None:
        return f"parameter '{marked}'"
    if method.return_type is not None and has_auto_readonly(method.return_type):
        return "the result"
    return None


def _apply_implicit_auto_readonly(method: TpyFunction) -> bool | None:
    """Reference-returning dunders (`__deref__`, `__getitem__`, `__span__`)
    with a *reference-typed* return implicitly get dual mutable/const
    overloads. Wrapping the return type with `AutoReadonlyType` reuses the
    existing decorator path: the cloner produces the mutable + const pair.

    Value-typed returns (int32, etc.) skip this -- they stay on the
    IMPLICIT_READONLY_METHODS path (single const overload is correct because
    there's no aliasing to mutate). Without this dual-overload synthesis, a
    class with `def __deref__(self) -> SomeRecord:` would be const-only,
    and mutation through the wrapper would silently miscompile at C++
    ("assignment of member in read-only object"). Explicit `@readonly` opts
    back out. A property getter gets the pair from the parser.

    None when `method` gets no pair whatever is spelled; otherwise whether
    the user spelled the pair as well (`@auto_readonly`, or an
    `auto_readonly[...]` marker anywhere in the signature).
    """
    # A getter's `auto_readonly` flag is the parser's, not the user's.
    spelled = (method.has_auto_readonly_decorator
               or (method.auto_readonly and not method.is_property_getter)
               or _auto_readonly_marker(method) is not None)
    if method.is_property_getter:
        return spelled
    if method.name not in IMPLICIT_AUTO_READONLY_METHODS:
        return None
    # Idempotency: a mutable clone of a prior auto_readonly expansion already
    # has the return type stripped to T; a second pass would re-wrap and
    # re-clone, multiplying the overload count.
    if method.is_auto_readonly_mutable_clone:
        return None
    if method.declared_readonly or method.readonly_opt_out:
        return None
    rtype = method.return_type
    if rtype is None or isinstance(rtype, ReadonlyType):
        return None
    if method.readonly_self:
        # One callable, its result as written (as `@readonly` leaves it);
        # a pair would also turn its parameters readonly.
        return None
    # The pair is already asked for: nothing to rewrite.
    asked = (isinstance(rtype, AutoReadonlyType)
             or method.has_auto_readonly_decorator or method.auto_readonly)
    if isinstance(rtype, AutoReadonlyType):
        rtype = rtype.wrapped
    # A returned copy carries no aliasing risk, and a tuple's elements are
    # marked one by one (`readonly_result`): the IMPLICIT_READONLY path
    # handles both (single const overload).
    if not _whole_borrow(rtype):
        return None
    if not asked:
        method.return_type = AutoReadonlyType(rtype)
        method.has_auto_readonly_decorator = True
    return spelled


def _apply_auto_readonly_decorator_wrapping(method: TpyFunction) -> None:
    """Sugar for @auto_readonly: wrap all eligible params with AutoReadonlyType.

    The decorator also implies `method.auto_readonly`, so cloning picks it
    up even when the method takes no non-self params to wrap.
    """
    if not method.has_auto_readonly_decorator:
        return
    method.auto_readonly = True
    method.params = [
        (n,
         AutoReadonlyType(t)
         if (not t.is_value_type()
             and not isinstance(t, (AutoReadonlyType, ReadonlyType)))
         else t)
        for n, t in method.params
    ]


def _detect_per_param_auto_readonly(method: TpyFunction) -> None:
    """Per-param `auto_readonly[T]` annotations imply the auto_readonly flag."""
    if method.auto_readonly:
        return
    for _, ptype in method.params:
        if has_auto_readonly(ptype):
            method.auto_readonly = True
            return


def _check_auto_readonly_generic_method(method: TpyFunction) -> None:
    if method.auto_readonly and method.type_params:
        raise SemanticError(
            f"auto_readonly on methods with method-level type parameters "
            f"is not yet supported ('{method.name}')",
            loc=method.loc,
        )


def _whole_borrow(rtype: TpyType) -> bool:
    """A result the clone pair marks as a whole: a borrow (`readonly_protects`)
    that is not a tuple (marked per element) and not already readonly. `X |
    None` is marked as `X` is."""
    shape = rtype.inner if isinstance(rtype, OptionalType) else rtype
    return (not isinstance(shape, (TupleType, ReadonlyType, AutoReadonlyType))
            and readonly_protects(rtype))


def _mark_whole_result_follows_receiver(method: TpyFunction) -> None:
    """A `@property` getter, and an `@auto_readonly` method whose result
    carries no `auto_readonly[...]` marker, declare their whole reference
    result as following the receiver -- the shape the implicit dunder pairs
    spell (`_apply_implicit_auto_readonly`): marked whole, so the const clone
    declares it readonly."""
    if not (method.is_property_getter or method.has_auto_readonly_decorator):
        return
    if not method.auto_readonly or method.is_generator or method.is_async:
        return
    rtype = method.return_type
    if rtype is None or has_auto_readonly(rtype) or not _whole_borrow(rtype):
        return
    method.return_type = AutoReadonlyType(rtype)


def _apply_property_setter_wrapping(method: TpyFunction) -> None:
    """@property setter: first non-self param is an ownership transfer."""
    if not method.is_property_setter or not method.params:
        return
    pname, ptype = method.params[0]
    if not isinstance(ptype, OwnType) and not ptype.is_value_type():
        method.params[0] = (pname, OwnType(ptype))


def _clone_auto_readonly(method: TpyFunction) -> list[TpyFunction]:
    """Expand an auto_readonly method into mutable + const overloads.

    - Mutable: params/return stripped of AutoReadonlyType, declared_readonly=False.
    - Const:   params/return with AutoReadonlyType -> ReadonlyType, declared_readonly=True.

    AutoReadonlyType nodes mark where readonly is applied in the const
    overload. The @auto_readonly decorator path wraps all eligible params
    first, so both decorator-driven and per-param annotations converge
    on the same cloning logic.
    """
    mutable_params = [(n, strip_auto_readonly(t)) for n, t in method.params]
    const_params = [(n, apply_auto_readonly(t)) for n, t in method.params]
    mutable_return = strip_auto_readonly(method.return_type)
    const_return = apply_auto_readonly(method.return_type)
    # Decided here, where the markers still sit in the declared result.
    marked_return = method.return_type
    following = (auto_readonly_components(marked_return)
                 if marked_return is not None else frozenset())
    mutable = dataclasses.replace(
        method,
        params=mutable_params,
        return_type=mutable_return,
        declared_readonly=False,
        emits_const=False,
        auto_readonly=False,
        has_auto_readonly_decorator=False,
        auto_readonly_params_resolved=True,
        auto_readonly_polarity="strip",
        is_auto_readonly_mutable_clone=True,
        marked_return_type=marked_return,
        following_components=following,
        # Clear the derivation source so a second expand pass (per-record
        # run after macros) doesn't re-derive auto_readonly and re-clone.
        self_annotation=None,
    )
    const = dataclasses.replace(
        method,
        params=const_params,
        return_type=const_return,
        body=copy.deepcopy(method.body),
        declared_readonly=True,
        emits_const=True,
        auto_readonly=False,
        has_auto_readonly_decorator=False,
        auto_readonly_params_resolved=True,
        auto_readonly_polarity="apply",
        defaults=copy.deepcopy(method.defaults),
        marked_return_type=marked_return,
        following_components=following,
        self_annotation=None,
    )
    mutable.clone_of = const
    return [mutable, const]


def _clone_auto_own(method: TpyFunction) -> list[TpyFunction]:
    """Expand a `self: auto_own[Self]` method into borrowing + consuming overloads.

    - Borrowing: is_consuming=False, return stripped of AutoOwnType.
    - Consuming: is_consuming=True, return with AutoOwnType -> OwnType.
    """
    borrowing_return = strip_auto_own(method.return_type)
    consuming_return = apply_auto_own(method.return_type)
    borrowing = dataclasses.replace(
        method,
        return_type=borrowing_return,
        is_consuming=False,
        auto_own=False,
        is_auto_own_borrowing_clone=True,
        self_annotation=None,
    )
    consuming = dataclasses.replace(
        method,
        return_type=consuming_return,
        body=copy.deepcopy(method.body),
        is_consuming=True,
        auto_own=False,
        is_auto_own_consuming_clone=True,
        defaults=copy.deepcopy(method.defaults),
        self_annotation=None,
    )
    return [borrowing, consuming]


def copy_overload_implementation(impl: TpyFunction,
                                 stubs: list[TpyFunction]) -> list[TpyFunction]:
    """The `@dispatch` variants a `typing.overload` set is: per stub, the
    implementation's body under the stub's signature, so each registers,
    expands and is analyzed as a written variant. The step needs no type
    facts, so it can run on the parsed defs before registration."""
    impl_defaults = impl.defaults or []

    def impl_default(i: int) -> TpyExpr | None:
        return impl_defaults[i] if i < len(impl_defaults) else None

    narrowed = [[_copy_param(stub, impl, i) for i in range(len(stub.params))]
                 for stub in stubs]
    def omits(stub: TpyFunction, i: int) -> bool:
        return i < len(stub.defaults or []) and stub.defaults[i] is not None

    # A parameter some stub makes omittable is omittable at every copy
    # declaring it, with the implementation's default: CPython runs the
    # implementation with that value whichever stub a checker picks. A copy
    # whose type does not admit it drops it where its defaults are checked
    # (`TypeRegistrar.resolve_defaults`).
    omittable = {i for i in range(len(impl.params))
                 if impl_default(i) is not None
                 and any(omits(stub, i) for stub in stubs)}

    copies: list[TpyFunction] = []
    for stub, types in zip(stubs, narrowed):
        if (stub.is_staticmethod != impl.is_staticmethod
                or stub.is_classmethod != impl.is_classmethod):
            kind = ("@classmethod" if impl.is_classmethod else
                    "@staticmethod" if impl.is_staticmethod
                    else "an instance method")
            raise SemanticError(
                f"@overload stub of '{impl.name}' must be {kind}, as its "
                f"implementation is", loc=stub.loc)
        n = len(stub.params)
        params = [(impl.params[i][0], types[i]) for i in range(n)]
        defaults = [copy.deepcopy(impl_default(i)) if i in omittable
                    else None for i in range(n)]
        omitted = tuple((impl.params[i][0], impl.params[i][1],
                         impl_default(i))
                        for i in range(n, len(impl.params)))
        copies.append(dataclasses.replace(
            impl,
            params=params,
            return_type=stub.return_type,
            body=copy.deepcopy(impl.body),
            defaults=defaults if any(d is not None for d in defaults) else [],
            overload_form=OverloadForm.DISPATCH,
            overload_stub=stub,
            omitted_params=omitted,
            type_params=list(stub.type_params),
            type_param_kinds=list(stub.type_param_kinds),
            type_param_bounds=dict(stub.type_param_bounds),
            type_param_defaults=dict(stub.type_param_defaults),
            keyword_only_start=stub.keyword_only_start,
            num_posonly_params=stub.num_posonly_params,
            vararg_name=stub.vararg_name,
            vararg_type=stub.vararg_type,
            kwarg_name=stub.kwarg_name,
            kwarg_type=stub.kwarg_type,
            **_stub_receiver_access(stub, impl),
            pending_macros=list(impl.pending_macros),
            pending_deferred_sema_macros=[],
            loc=stub.loc,
        ))
    return copies


def _stub_receiver_access(stub: TpyFunction,
                          impl: TpyFunction) -> dict[str, object]:
    """What a `typing.overload` stub declares about its variant's receiver
    access, the facts `@readonly` / `@pure` / `@auto_readonly` /
    `self: readonly[Self]` set: the stub declares them per variant, so a
    copy carries every one of them, never a subset, and never one the
    implementation declares (its `self: readonly[Self]` included) -- except
    `is_pure`, `auto_readonly` and `has_auto_readonly_decorator`, still
    OR'ed from the implementation (BUGS.md#overload-impl-readonly-unchecked).
    The stub's `self` annotation is held to a standalone method's rules first,
    so a form no method may spell is refused. An ownership receiver
    (`Own[Self]`, `auto_own[Self]`) is NOT carried: the copy silently takes
    the implementation's `self` (BUGS.md#overload-stub-own-self-dropped)."""
    _validate_self_annotation(stub)
    own_access = (_declares_receiver_access(stub.self_annotation)
                  or _declares_receiver_access(impl.self_annotation))
    return dict(
        self_annotation=(stub.self_annotation if own_access
                         else impl.self_annotation),
        declared_readonly=stub.declared_readonly,
        emits_const=stub.emits_const,
        readonly_opt_out=stub.readonly_opt_out,
        is_pure=stub.is_pure or impl.is_pure,
        auto_readonly=stub.auto_readonly or impl.auto_readonly,
        has_auto_readonly_decorator=(stub.has_auto_readonly_decorator
                                     or impl.has_auto_readonly_decorator),
    )


def _declares_receiver_access(annotation: TpyType | None) -> bool:
    return (isinstance(annotation, (ReadonlyType, AutoReadonlyType))
            and isinstance(annotation.wrapped, SelfType))


def _copy_param(stub: TpyFunction, impl: TpyFunction, i: int) -> TpyType:
    """Parameter `i` of the copy of `impl` under `stub`: the stub's type,
    its access included -- the stub alone declares the copy's signature. A
    `Literal` stub's parameter is narrowed over the implementation's core
    (`_narrowed_param`) and is a value, which readonly protects nothing in."""
    stub_type = stub.params[i][1]
    core = param_access_core(stub_type)
    typ = _narrowed_param(core, param_access_core(impl.params[i][1]))
    return stub_type if typ is core else typ


def _narrowed_param(stub_type, impl_type):
    """A `Literal` stub's parameter holds the implementation's type
    (`literal_member`), so `Literal[2]` over `x: int` holds a BigInt as the
    implementation's body does. A literal no member admits is left as
    written, for `validate_overload_signatures` to report."""
    if not isinstance(stub_type, LiteralType) or not stub_type.values:
        return stub_type
    if isinstance(impl_type, OptionalType):
        members: tuple = (impl_type.inner,)
    elif isinstance(impl_type, UnionType):
        members = tuple(impl_type.members)
    else:
        members = (impl_type,)
    member = literal_member(stub_type, members)
    if member is None:
        return stub_type
    return dataclasses.replace(stub_type, base_type=member)
