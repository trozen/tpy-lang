"""
Phase 1: what one call writes through each callee slot.

The per-call builders sema runs where it commits a call
(`commit_call_writes` -> `CallArgWrites`) and the signature walk they read
(`param_signature_writes`). Phase 2 (`mutation_propagation`) folds the
records into the callers' facts; nothing here reads a body's final facts.
"""

from __future__ import annotations
from typing import TYPE_CHECKING, Any, Callable, NamedTuple, Sequence

from ..typesys import (
    OwnType, PtrType, ReadonlyType, TupleType, VoidType, substitute_self,
    substitute_type_params_structural, unwrap_ref_type,
    AnyType, NominalType, PendingContainerType, TpyType, TypeParamRef,
    peel_binding, CallArgWrites, FunctionInfo, view_is_inherently_const,
    unwrap_qualifiers, is_dyn_protocol, declares_no_writes, is_binding,
    NoneType, OptionalType, UnionType,
)
from ..type_def_registry import (
    is_borrowing_view_type, methods_at_reference, protocol_effective_fields,
    protocol_effective_methods, protocol_info_of,
)
from ..modules.type_resolution import _structural_at_reference
from ..parse.nodes import TpyName
from ..value_category import (
    frame_factory_callee, held_type, protocol_binding, protocol_slot,
    protocol_twin_slot, peel_coerce,
)

if TYPE_CHECKING:
    from ..parse.nodes import TpyExpr
    from ..typesys import TypeRegistry
    from .context import CallOperands, SemanticContext


# A field type read at its owner's arguments: (field type, the owner as
# the asked type restates it, the owner's declaration) -> the type a read
# sees (sema's `TypeOperations.field_type_of`).
FieldAt = Callable[[TpyType, 'NominalType', Any], TpyType]


# A protocol's members a call through it may run: per method (whether it
# is `@readonly`, its result type) and the field types
# (`_protocol_members`); None when they are not known.
_Members = (tuple[tuple[tuple[bool, TpyType | None], ...],
            tuple[TpyType, ...]] | None)


class ParamWrites(NamedTuple):
    """What a binding may write through one parameter, read off its
    declared type (`param_signature_writes`)."""
    # The argument itself, a protocol's methods counted.
    argument: bool
    # The argument itself where a twin answers a protocol's methods at the
    # call (`CallArgWrites.twin_members`): only its fields count.
    twin_argument: bool
    # Storage the argument borrows.
    borrowed: bool


def param_signature_writes(t: TpyType, registry: 'TypeRegistry',
                           field_at: FieldAt) -> ParamWrites:
    """What a binding may write through a parameter of declared type `t`,
    read off the signature. A reference type is written, both ways, unless
    spelled `readonly[...]`; a value type is a copy, written through only
    where it is a view or pointer over writable elements (`Span[T]`,
    `Ptr[T]`). A protocol's members and fields say what a call through it
    may reach; a `@dynamic` protocol, and a protocol nested in an
    Optional, tuple or union, is written. An open `T` may be anything until
    the instantiation answers. A value record -- a TPy one or a `@native`
    value class -- is written through iff a field or base can write.
    `field_at` reads a field at its owner's arguments (sema's
    `field_type_of`). An `Own[...]` value is handed over, so only a
    handed-over handle still reaches the caller's storage (`Own[Span[T]]`
    views the caller's elements).

    A type the walk is already inside of answers not written at its own
    arguments (a cycle, whose other members answer), and written at others
    (a polymorphic recursion, `Chain[T]` reaching `Chain[list[T]]`, read
    conservatively). The walk is linear in the nominal types it reaches
    while it opens no parameterized type (`_LinearWalk`); a tuple, Optional
    or union is walked again at each path that reaches it
    (BUGS.md#signature-walk-tuple-dag-exponential). Once it opens a
    parameterized type it walks again as `_RevisitWalk`, whose answers
    that met a revisit are not reused -- yet an answer can still depend on
    the order fields and members are walked in
    (BUGS.md#signature-walk-order-dependent)."""
    # A structural protocol's own members are read once per query: they
    # answer both argument legs and the storage leg's first step.
    held = unwrap_ref_type(t)
    root = (held if isinstance(held, NominalType) and held.is_protocol
            and not held.is_dynamic_protocol else None)
    members = _protocol_members(root, field_at) if root is not None else None
    try:
        borrowed = _LinearWalk(registry, field_at, root, members).borrowed(t)
    except _Parameterized:
        borrowed = _RevisitWalk(registry, field_at, root, members).borrowed(t)
    if root is None:
        argument = _argument(held)
        return ParamWrites(argument, argument, borrowed)
    if members is None:
        return ParamWrites(True, True, borrowed)
    results, fields = members
    # A twin answers the protocol's methods at the call: only its fields
    # are left to write the argument itself.
    return ParamWrites(bool(fields) or any(not ro for ro, _ in results),
                       bool(fields), borrowed)


def _argument(x: TpyType) -> bool:
    """Whether a call may write the argument itself, for a type other than
    a top-level structural protocol (`param_signature_writes`): a protocol
    here -- `@dynamic`, or nested in an Optional, tuple or union -- is
    written."""
    x = unwrap_ref_type(x)
    if isinstance(x, (ReadonlyType, OwnType)):
        return False
    if isinstance(x, (TypeParamRef, AnyType)):
        return True
    if isinstance(x, (OptionalType, TupleType, UnionType)):
        return any(_argument(m) for m in x.inner_types())
    if isinstance(x, (VoidType, NoneType)):
        return False
    if isinstance(x, NominalType) and x.is_protocol:
        return True
    return not x.is_value_type()


class _Parameterized(Exception):
    """The linear walk opened a parameterized type, where a revisit at
    other arguments may answer written: the query walks again."""


class _SignatureWalk:
    """The storage leg of `param_signature_writes`, over one query; the
    subclasses differ in how a type the walk opens is entered
    (`inside`)."""

    def __init__(self, registry: 'TypeRegistry', field_at: FieldAt,
                 root: 'NominalType | None' = None,
                 root_members: _Members = None) -> None:
        self.registry = registry
        self.field_at = field_at
        # The query's own structural protocol and its members, already read.
        self.root = root
        self.root_members = root_members

    def inside(self, x: 'NominalType', walk: Callable[[], bool]) -> bool:
        raise NotImplementedError

    def can_write(self, x: TpyType) -> bool:
        x = unwrap_ref_type(x)
        if isinstance(x, ReadonlyType):
            return False
        if isinstance(x, OwnType):
            return self.handed_over(x)
        if isinstance(x, NominalType) and not x.is_protocol and not x.is_value_type():
            return True
        return self.borrowed(x)

    def handed_over(self, x: OwnType) -> bool:
        # Only a handle still reaches the caller's storage once handed
        # over: every other value is the callee's own copy.
        inner = unwrap_ref_type(x.wrapped)
        if isinstance(inner, PtrType):
            return self.borrowed(inner)
        return (isinstance(inner, NominalType)
                and is_borrowing_view_type(inner) and self.borrowed(inner))

    def borrowed(self, x: TpyType) -> bool:
        x = unwrap_ref_type(x)
        if isinstance(x, ReadonlyType):
            return False
        if isinstance(x, OwnType):
            return self.handed_over(x)
        if isinstance(x, (TypeParamRef, AnyType)):
            return True
        if isinstance(x, PtrType):
            return not isinstance(x.pointee, ReadonlyType)
        if isinstance(x, (OptionalType, TupleType, UnionType)):
            return any(self.can_write(m) for m in x.inner_types())
        if isinstance(x, (VoidType, NoneType)):
            return False
        if not isinstance(x, NominalType):
            # A type the walk does not open (a recursive alias): as written.
            return not x.is_value_type()
        if is_borrowing_view_type(x):
            # A view's elements are the viewed storage itself; an opaque
            # one names none, and may reach anything unless its type is
            # const by nature.
            if not x.type_args:
                return not view_is_inherently_const(x)
            return any(isinstance(a, TpyType) and not isinstance(a, ReadonlyType)
                       for a in x.type_args)
        if x.is_dynamic_protocol:
            # No twin answers a `@dynamic` protocol's members at the call:
            # conservatively written.
            return True
        if not x.is_protocol:
            if not x.is_value_type():
                return True
            # A value record is a copy, but a field may still borrow
            # storage it does not own (`s: Span[int32]`). A `@native`
            # record's declared fields and bases are its signature, read
            # as a TPy record's are.
            record = self.registry.get_record_for_type(x)
            if record is None:
                return False
            # Each field and base as a read of `x` sees it (`field_at`:
            # substituted, in its storage form -- `Own[P]` holds a `P`).
            return self.inside(x, lambda: any(
                self.can_write(self.field_at(t, x, record)) for t in
                (*(f.type for f in record.fields), *record.parents)))
        return self.inside(x, lambda: self.protocol_reaches(x))

    def protocol_reaches(self, x: 'NominalType') -> bool:
        members = (self.root_members if x is self.root
                   else _protocol_members(x, self.field_at))
        if members is None:
            # An unresolved protocol may write anything.
            return True
        results, fields = members
        return (any(r is not None and self.can_write(r) for _, r in results)
                or any(self.can_write(f) for f in fields))


class _LinearWalk(_SignatureWalk):
    """Each type opened once. With no parameterized type open, a revisit
    is always a cycle at the same arguments, so a type's answer is whether
    it reaches a written leaf -- one answer per strongly connected group of
    types, settled when the group's head finishes (Tarjan's index / low
    link; `tpyc/scc.py`). A written answer is final as soon as it is
    found, whatever the group's open members still reach."""

    def __init__(self, registry: 'TypeRegistry', field_at: FieldAt,
                 root: 'NominalType | None' = None,
                 root_members: _Members = None) -> None:
        super().__init__(registry, field_at, root, root_members)
        self.done: dict[str, bool] = {}
        self.index: dict[str, int] = {}
        # The types opened and not yet settled, in the order opened: every
        # one is in the group of an open type.
        self.stack: list[str] = []
        # Per open type, the lowest index its walk has reached so far.
        self.low: list[int] = []

    def inside(self, x: 'NominalType', walk: Callable[[], bool]) -> bool:
        if x.type_args:
            raise _Parameterized
        qname = x.qualified_name()
        found = self.done.get(qname)
        if found is not None:
            return found
        reached = self.index.get(qname)
        if reached is not None:
            # Opened and not settled: on the stack, in an open group.
            self.low[-1] = min(self.low[-1], reached)
            return False
        mine = len(self.index)
        self.index[qname] = mine
        at = len(self.stack)
        self.stack.append(qname)
        self.low.append(mine)
        try:
            result = walk()
        finally:
            low = self.low.pop()
        if result or low == mine:
            for member in self.stack[at:]:
                self.done[member] = result
            del self.stack[at:]
        elif self.low:
            self.low[-1] = min(self.low[-1], low)
        return result


class _RevisitWalk(_SignatureWalk):
    """A type's answer reused only when it met no revisit; a revisit at
    other arguments (polymorphic recursion) answers written."""

    def __init__(self, registry: 'TypeRegistry', field_at: FieldAt,
                 root: 'NominalType | None' = None,
                 root_members: _Members = None) -> None:
        super().__init__(registry, field_at, root, root_members)
        # Per type the walk is inside of, the type arguments it is asked
        # at; the answer of each type it has finished without revisiting a
        # type it was inside of, which a later visit reuses (a type reached
        # along two paths is walked once); and how many revisits the walk
        # has met.
        self.active: dict[str, tuple[object, ...]] = {}
        self.done: dict[tuple[str, tuple[object, ...]], bool] = {}
        self.revisits = 0

    def inside(self, x: 'NominalType', walk: Callable[[], bool]) -> bool:
        qname = x.qualified_name()
        args = tuple(x.type_args)
        found = self.done.get((qname, args))
        if found is not None:
            return found
        if qname in self.active:
            self.revisits += 1
            return self.active[qname] != args
        self.active[qname] = args
        before = self.revisits
        try:
            result = walk()
        finally:
            del self.active[qname]
        if self.revisits == before:
            self.done[(qname, args)] = result
        return result


def _protocol_members(x: 'NominalType', field_at: FieldAt) -> _Members:
    """The members of protocol `x` a call through it may run, at its type
    arguments: per method (whether it is `@readonly`, its result type) and
    the field types, along its ancestors; None for an unresolved protocol,
    whose members are not known."""
    info = protocol_info_of(x)
    if info is None:
        return None
    members = tuple((m.is_readonly, _self_as(m.return_type, x))
                    for m in methods_at_reference(
                        protocol_effective_methods(info, at=_structural_at_reference),
                        x, info, substitute_type_params_structural))
    fields = tuple(field_at(ft, x, info) for _, ft in protocol_effective_fields(
        info, substitute_type_params_structural))
    return members, fields


def _self_as(t: 'TpyType | None', x: 'NominalType') -> 'TpyType | None':
    """A member's result type with `Self`, at any depth, read as the type
    `x` it is asked of (`TypeOperations.substitute_self`)."""
    if not isinstance(t, TpyType):
        return None
    return substitute_self(t, x)


def structural_protocol_slot(ptype: 'TpyType | None') -> 'NominalType | None':
    """The structural protocol a parameter names (`protocol_slot`); None
    for a `@dynamic` one, whose members no twin answers at the call."""
    proto = protocol_slot(ptype)
    return None if proto is None or is_dyn_protocol(proto) else proto


def caller_protocol_param(ctx: 'SemanticContext', idx: int
                          ) -> 'tuple[str, NominalType] | None':
    """The name and declared structural protocol of the current body's
    parameter `idx`, when it is one."""
    fn = ctx.func
    name = next((n for n, i in fn.current_param_name_to_idx.items()
                 if i == idx), None)
    if name is None or name in fn.current_rebound_params:
        return None
    proto = structural_protocol_slot(ctx.declared_type(name))
    if proto is None:
        return None
    return name, proto


def forwards_protocol_param(ctx: 'SemanticContext', fi: FunctionInfo,
                            i: int, arg: 'TpyExpr | None', caller_idx: int,
                            ) -> bool:
    """Argument `arg` of `fi`'s structural-protocol slot `i` is the current
    body's own protocol parameter `caller_idx` (or a whole alias of it,
    `protocol_alias_param`), whose declared protocol statically conforms to
    the slot's: every member the callee may call through the slot is one
    the caller's twin resolves (`MutationCallEdge.forward_slots`)."""
    if not 0 <= i < len(fi.params):
        return False
    proto = structural_protocol_slot(fi.params[i].type)
    caller = caller_protocol_param(ctx, caller_idx)
    if proto is None or caller is None:
        return False
    name, caller_proto = caller
    arg = peel_coerce(arg) if arg is not None else None
    return (isinstance(arg, TpyName)
            and ctx.protocol_alias_param(arg.name) == name
            and ctx.protocols.type_conforms_to_protocol(caller_proto, proto))


def declared_arg_type(ctx: 'SemanticContext',
                      arg: 'TpyExpr | None') -> 'TpyType | None':
    """The type the binding argument `arg` names declares in the scope
    being analyzed, which its protocol twin is asked at
    (`protocol_twin_slot`'s `declared_of`). Read where the call is
    analyzed: a check re-asked after Phase 2 runs once every function
    scope has closed."""
    name = peel_coerce(arg) if arg is not None else None
    return ctx.declared_type(name.name) if isinstance(name, TpyName) else None


def protocol_twin_members(ctx: 'SemanticContext', fi: FunctionInfo, i: int,
                          arg: 'TpyExpr | None', declared: 'TpyType | None',
                          ) -> 'tuple[FunctionInfo, ...] | None':
    """The members of argument `arg`'s twin a call through `fi`'s
    structural-protocol slot `i` may run on it and that may write it
    (`CallArgWrites.twin_members`): the twin is the type the call's
    C++ deduces (`protocol_twin_slot`, at the argument's `declared` type,
    `declared_arg_type`); a twin asked at a declared Optional or union
    runs the members of each type it may hold; a member declared to write
    nothing is left out, as its receiver edge would be. None: no twin or a
    member that does not resolve."""
    slot = fi.params[i].type
    proto = structural_protocol_slot(slot)
    if proto is None:
        return None
    # Asked as at a written parameter whatever the callee's facts say so
    # far: they are not final here, and the answer must not depend on
    # which body sema reached first.
    twin = protocol_twin_slot(
        slot, arg, ctx, lambda _name: declared,
        frame=fi.is_async or frame_factory_callee(fi),
        writes=True, binding=protocol_binding(fi))
    if twin is slot or twin is None:
        # The C++ keeps the protocol's rows (a generic protocol, a builtin
        # value), but a call through it still runs the argument's own
        # members.
        twin = _held_argument_type(ctx, arg, declared)
        if twin is None:
            return None
    held = unwrap_qualifiers(twin)
    members: list[FunctionInfo] = []
    for alt in (held.inner_types() if isinstance(held, (OptionalType, UnionType))
                else (held,)):
        if isinstance(alt, NoneType):
            continue
        alt = unwrap_qualifiers(alt)
        # A protocol, type parameter or `Any` arm conforms by its bound:
        # no member of its own resolves.
        found = (None if isinstance(alt, (TypeParamRef, AnyType))
                 else ctx.protocols.protocol_members_on(alt, proto))
        if found is None:
            return None
        members += found
    return tuple(m for m in members if not declares_no_writes(m))


def _held_argument_type(ctx: 'SemanticContext', arg: 'TpyExpr | None',
                        declared: 'TpyType | None') -> 'TpyType | None':
    """The type argument `arg` holds -- a literal-seeded local as its
    declaration settled it, a name declared Optional or union as that
    type, whatever a narrowed read says."""
    arg = peel_coerce(arg) if arg is not None else None
    at = ctx.get_expr_type(arg) if arg is not None else None
    if not isinstance(at, TpyType):
        return None
    if not isinstance(declared, TpyType):
        return held_type(at)
    if isinstance(peel_binding(declared), (OptionalType, UnionType)):
        return peel_binding(declared)
    if isinstance(held_type(at), PendingContainerType):
        return held_type(declared)
    return held_type(at)


def readonly_param(t: 'TpyType | None') -> bool:
    """A parameter spelled `readonly[...]`: declared unwritten, whatever
    the argument's own members do."""
    return isinstance(t, ReadonlyType) or isinstance(
        unwrap_ref_type(t), ReadonlyType)


def call_arg_writes(ctx: 'SemanticContext', fi: FunctionInfo,
                    args: 'Sequence[TpyExpr | None]',
                    declared_of: 'Callable[[TpyExpr | None], TpyType | None]',
                    ) -> CallArgWrites:
    """The record of what a call to `fi` passing `args` (by parameter
    index) writes through each slot (`CallArgWrites`), built once where the
    call is committed: the twin members of each structural-protocol slot's
    argument not spelled `readonly[...]`, asked at the type `declared_of`
    says its name declares (`declared_arg_type`); the slots whose parameter
    type no call writes through; and, for a callee whose signature is its
    whole contract, the slots its instantiated parameter types write
    (`param_signature_writes`; a protocol slot with a twin counts only its
    fields for the argument itself, its methods answered by the twin)."""
    # A slot is a protocol slot as declared: a generic's `T` instantiated
    # at a protocol type stays a type parameter, which a `@pure` /
    # `@readonly` declaration answers.
    declared_params = fi.root.params
    twin = {i: protocol_twin_members(ctx, fi, i, arg, declared_of(arg))
            for i, arg in enumerate(args[:len(fi.params)])
            if arg is not None and i < len(declared_params)
            and not readonly_param(declared_params[i].type)
            and structural_protocol_slot(declared_params[i].type) is not None}
    declared = declares_no_writes(fi)
    by_signature = declared or is_binding(fi) or fi.root.special_handling
    field_at = ctx.protocols.type_ops.field_type_of
    lent: set[int] = set()
    itself: set[int] = set()
    sealed: set[int] = set()
    for i, param in enumerate(fi.params):
        # A body answers its protocol slots by what it calls; only a
        # binding has nothing but the protocol's members to answer with.
        sealable = ((is_binding(fi) or protocol_slot(param.type) is None)
                    and param.type is not None)
        if not (sealable or by_signature):
            continue
        walked = param_signature_writes(param.type, ctx.registry, field_at)
        if sealable and not (walked.argument or walked.borrowed):
            sealed.add(i)
        if not by_signature:
            continue
        argument = walked.twin_argument if i in twin else walked.argument
        borrowed = walked.borrowed
        if borrowed or (argument and protocol_slot(param.type) is None):
            lent.add(i)
        if argument:
            itself.add(i)
    return CallArgWrites(by_signature=by_signature, declared=declared,
                         lent=frozenset(lent), itself=frozenset(itself),
                         sealed=frozenset(sealed), twin_members=twin)


def commit_call_writes(ctx: 'SemanticContext', site: object,
                       ops: 'CallOperands | None') -> 'CallArgWrites | None':
    """THE commit of what call `site`, passing `ops`, writes through each
    callee slot (`call_arg_writes`), made where sema analyzes the call and
    kept for the readers that meet it later
    (`SemanticContext.call_arg_writes`)."""
    if ops is None or ops.fi is None:
        return None
    writes = call_arg_writes(ctx, ops.fi, ops.args,
                             lambda arg: declared_arg_type(ctx, arg))
    ctx.call_arg_writes[site] = writes
    return writes
