"""The parameter contract: what a resolved callee's signature promises about
one parameter, derived once and read by THIR argument lowering and by MIR.

Each fact is asked of the callee and the parameter index (an argument maps
to its parameter through `ArgBinding.at`; a call with no binding, and an
operator operand, keys on the resolved signature and the index), never of
the argument or the call's kind:

- passing: the `ParamPassing` the signature renders. The published one
  (`THIRCallableSignature.passings`, `THIRParam.passing`, both read off the
  callee's `ParamDecl`s) is read.
- const: the declared const of the parameter (`ParamDecl.const`: a
  `readonly[...]` parameter or a whole-readonly callable, asked of the
  ROOT declaration), or a declared `readonly[...]` at the type the call
  binds.
- pointer: a by-value `Ptr[T]` apart from a borrow pointer (the Optional /
  union borrow form), and whether the pointer's pointee is const.
- materializes: who copies an lvalue into an owned parameter -- the
  caller (a `T&&` parameter, a binding's as a TPy function's) or the
  callee (a binding's plain value-type payload, which its C++ takes by
  value) -- or, at a structural protocol parameter, that C++ deduces the
  destination from the argument.
- retention: how the callee may keep the argument past the call -- sema's
  retention verdict (`retention_channel`), asked of the call the argument
  is passed through; None when it keeps nothing.
- frame_captured: the callee is a generator / coroutine factory whose
  frame holds the argument.
- adapts: a protocol parameter, deduced structurally or adapted to a
  `@dynamic` protocol.
- instantiation_storage: an open parameter of a callee with no TPy body (a
  runtime template, an inline `@cpp_template`): the C++ takes the
  instantiation's own storage, not a borrow pointer at it -- the
  declaration's (`ParamDecl.instantiation_storage`), but at a construction
  that binds a class's C++ constructors (`class_ctor`).
- declared_only: the callee's signature is declared rather than inferred
  from an analyzed body, so a reference parameter binds what it is handed.
- signature_only: no def stands behind the declared signature (a protocol
  method's call info): it is the TPy one, whose mutable reference binds no
  temporary.
- written: the callee writes through the parameter.
"""

from dataclasses import dataclass
from enum import Enum, auto
from typing import TYPE_CHECKING

from ..parse.nodes import (TpyBytesLiteral, TpyExpr, TpyStmt, TpyStrLiteral,
                           TpyTupleLiteral)
from ..sema.call_lends import Retention, retention_channel
from ..sema.mutation_propagation import call_param_written
from ..type_def_registry import ParamPassing, has_view_param_form
from ..typesys import (
    FunctionInfo,
    PtrType, ReadonlyType, ResolvedBinop, ResolvedUnaryop,
    TpyType, TupleType, ValueForm, contains_type_param,
    is_binding, is_dyn_protocol,
    is_readonly_ptr, param_takes_ownership, pointer_repr_optional, union_borrow_form,
    signature_only,
    unwrap_own, unwrap_readonly, unwrap_ref_type, unwrap_send_sync,
)
from ..value_category import (protocol_binding, ValueCategoryAnalyzer, frame_factory_callee,
                              carries_borrow,
                              frame_param_lends,
                              peel_coerce,
                              param_type_can_lend,
                              param_written, protocol_slot,
                              protocol_twin_slot, instantiated_slot)
from .nodes import THIRCallableSignature, THIRParam
from .signature import ParamDecl, declared_readonly_at, param_decl

if TYPE_CHECKING:
    from ..type_def_registry import TypeRegistry


class PointerKind(Enum):
    """How a POINTER-passed parameter points: a `Ptr[T]` passed by value,
    or the borrow form of an Optional / union (`T*`, `Union<A*, B*>`)."""
    NONE = auto()
    BY_VALUE = auto()
    BORROW = auto()


class Materializer(Enum):
    """Who copies an lvalue argument into an owned parameter, or how a
    deduced parameter takes it."""
    # A `T&&` parameter binds no lvalue: the caller copies into a temporary
    # and moves it in.
    CALLER = auto()
    # A binding's value-type payload (`Own[int32]`), which its C++ takes by
    # value and binds itself.
    CALLEE = auto()
    # C++ takes the argument at its own exact type -- a structural protocol
    # parameter deduced from it (`T_x&&`), or an overload set C++ re-resolves
    # on it (the literal pin) -- so the call site hands a prvalue of the
    # slot's type wherever the concrete twin's destination holds a value.
    DEDUCED = auto()


class Adapts(Enum):
    """How a protocol parameter takes its argument."""
    STRUCTURAL = auto()
    DYNAMIC = auto()


@dataclass(frozen=True)
class ParamContract:
    """The facts above for one parameter of one resolved callee: its
    declaration (`decl`, None where the callee declares none, a pack's
    element) and what the call binds it at -- `passing` and `const` are
    the call's effective ones, at the type it binds."""
    passing: ParamPassing | None
    const: bool
    pointer: PointerKind
    const_pointee: bool
    materializes: Materializer | None
    retention: Retention | None
    frame_captured: bool
    adapts: Adapts | None
    declared_only: bool = False
    signature_only: bool = False
    written: bool = False
    decl: ParamDecl | None = None
    # The call constructs a class whose C++ constructors it binds, never
    # the template its `__init__` declares (`binds_class_ctor`).
    class_ctor: bool = False

    @property
    def instantiation_storage(self) -> bool:
        return _instantiation_storage(self.decl, self.class_ctor)


def _instantiation_storage(decl: ParamDecl | None, class_ctor: bool) -> bool:
    """Whether a parameter declared `decl` takes the instantiation's own
    storage (`ParamDecl.instantiation_storage`); at a construction binding
    the class's C++ constructors (`class_ctor`) only an open parameter is a
    template parameter."""
    if decl is None:
        return False
    if class_ctor:
        return contains_type_param(decl.type)
    return decl.instantiation_storage


# --- passing


def published_passing(signature: THIRCallableSignature | None, index: int) -> ParamPassing | None:
    """The passing `signature` publishes for parameter `index`; None when it
    publishes none (a hand-built signature) or has no such parameter."""
    if signature is None or signature.passings is None or not 0 <= index < len(signature.passings):
        return None
    return signature.passings[index]


def bound_passing(p: THIRParam) -> ParamPassing | None:
    """The passing a definition publishes for its parameter `p`; None when
    unpublished (a hand-built body)."""
    return p.passing if isinstance(p.passing, ParamPassing) else None


# --- const


def declared_at(fi: FunctionInfo | None, index: int,
                registry: 'TypeRegistry') -> ParamDecl | None:
    """Parameter `index` of `fi` as declared; None for no callee or no
    such parameter."""
    if fi is None or not 0 <= index < len(fi.root.params):
        return None
    return param_decl(fi, index, registry)


def param_const(fi: FunctionInfo | None, index: int) -> bool:
    """Whether the callee declares parameter `index` readonly
    (`ParamDecl.const`), analyzed body or stub alike. Asked of the ROOT
    signature: a substitution `U := readonly[T]` does not make the
    parameter readonly. False for no callee or no such parameter."""
    return (fi is not None and 0 <= index < len(fi.root.params)
            and declared_readonly_at(fi, index))


def _declared_trait(fi: FunctionInfo | None, index: int) -> bool:
    """Parameter `index` of `fi` is passed through a trait (an open `T`, a
    generic `T | None`) as its own declaration spells it, whatever a call
    substitutes."""
    if fi is None or not 0 <= index < len(fi.root.params):
        return False
    t = fi.root.params[index].type
    return isinstance(t, TpyType) and t.param_passing(False) is ParamPassing.TRAIT


def const_ref_slot(ptype: TpyType | None, const_verdict: bool) -> bool:
    """The parameter renders a CONST reference: declared readonly, or the
    callee's const verdict (`param_const`)."""
    return const_verdict or isinstance(ptype, ReadonlyType)


# --- pointer


def _bare(ptype: TpyType) -> TpyType:
    return unwrap_readonly(unwrap_send_sync(unwrap_ref_type(ptype)))


def pointer_kind(ptype: TpyType | None) -> PointerKind:
    """A `Ptr[T]` parameter passes the pointer by value; an Optional or a
    union of reference types passes its borrow form, a pointer at the
    caller's storage (`pointer_repr_optional`, `union_borrow_form`)."""
    if not isinstance(ptype, TpyType):
        return PointerKind.NONE
    if isinstance(_bare(ptype), PtrType):
        return PointerKind.BY_VALUE
    if pointer_repr_optional(ptype) is not None or union_borrow_form(ptype) is not None:
        return PointerKind.BORROW
    return PointerKind.NONE


def slot_deep_const(ptype: TpyType, const_verdict: bool) -> bool:
    """A borrow pointer slot spells const pointees (`const A*`,
    `Union<const A*, const B*>`): declared readonly, or the callee's const
    verdict."""
    return isinstance(unwrap_send_sync(ptype), ReadonlyType) or const_verdict


def const_pointee(ptype: TpyType | None, const_verdict: bool) -> bool:
    """Whether a pointer parameter's pointee is const: a `Ptr[readonly[T]]`
    (`const T*`), or a deep-const borrow pointer (`slot_deep_const`)."""
    match pointer_kind(ptype):
        case PointerKind.BY_VALUE:
            return is_readonly_ptr(_bare(ptype))
        case PointerKind.BORROW:
            return slot_deep_const(ptype, const_verdict)
    return False


# --- materializes


def materializes(fi: FunctionInfo | None, ptype: TpyType | None,
                 arg: TpyExpr | None = None,
                 analyzer: ValueCategoryAnalyzer | None = None,
                 written: bool = False) -> Materializer | None:
    """Who copies an lvalue into parameter `ptype` when it takes ownership
    (`param_takes_ownership`); None when it does not. A reference type's
    `Own[T]` is `T&&` for a binding as for its TPy twin, so the caller
    copies a live lvalue. A binding's expansion binds an lvalue of a plain
    value type itself (a `str` / `bytes` buffer it may move from is the
    caller's copy). A TPy body's structural
    protocol parameter is DEDUCED at an argument `arg` it holds as that
    argument's concrete twin (`protocol_twin_slot`, a builtin value at a
    call only where the callee does not write the parameter: `written`); a
    declared callee's (a runtime binding's) reads its argument within the
    call -- but for a `str` / `bytes` literal (`deduced_literal`), which a
    binding's is handed as its twin hands it."""
    if ((not declared_only(fi)
         or (is_binding(fi) and deduced_literal(arg)))
            # Whether there is a twin does not depend on the declared type a
            # name's twin is asked at.
            and protocol_twin_slot(ptype, arg, analyzer, None,
                                   frame=frame_captured(fi),
                                   writes=written,
                                   binding=protocol_binding(fi)) is not ptype):
        return Materializer.DEDUCED
    if not isinstance(ptype, TpyType) or not param_takes_ownership(ptype):
        return None
    payload = _bare(unwrap_own(_bare(ptype)))
    if (fi is not None and is_binding(fi) and payload.is_value_type()
            and not has_view_param_form(payload)):
        return Materializer.CALLEE
    return Materializer.CALLER


def deduced_literal(arg: TpyExpr | None) -> bool:
    """A `str` / `bytes` literal: the one source a binding's structural
    protocol parameter takes as its TPy twin does (its view over the
    literal's static storage), since it has no storage a copy could
    duplicate or a move could take."""
    return isinstance(peel_coerce(arg) if arg is not None else None,
                      (TpyStrLiteral, TpyBytesLiteral))


# --- retention


def retention(fi: FunctionInfo | None, index: int,
              call: TpyExpr | None = None,
              analyzer: ValueCategoryAnalyzer | None = None,
              arg: TpyExpr | None = None,
              recv: TpyExpr | None = None) -> Retention | None:
    """How callee `fi`, reached through `call` (or receiver `recv` where
    no call node states it), keeps argument `index` past the call -- sema's
    one retention verdict (`retention_channel`) -- None when it keeps
    nothing, so the argument may hold a borrow of storage this statement
    kills. An argument with no parameter index fails closed."""
    if index < 0:
        return Retention.MEASURED
    return retention_channel(fi, index, call, analyzer, arg, recv)


def arg_retention(fi: FunctionInfo | None, index: int,
                  call: TpyExpr | None, analyzer,
                  arg: TpyExpr | None = None,
                  recv: TpyExpr | None = None) -> Retention | None:
    """`retention` typed by `analyzer`: the verdict a call site takes for
    its argument `index`."""
    return retention(fi, index, call, analyzer, arg, recv)


def operand_retention(resolved: ResolvedBinop | ResolvedUnaryop | None,
                      operand: TpyExpr, recv: TpyExpr,
                      analyzer) -> Retention | None:
    """How the dunder an operator resolved to keeps one of its operands past
    the operation (`retention_channel`), None when it keeps nothing. The
    operand IS an argument of that dunder: its receiver (-1) when it is
    `recv` -- the left operand, the right one of a reflected dunder, a
    unary operator's only one -- else its parameter 0. An operator with no
    dunder (a C++ operator over primitives) only reads its operands."""
    if resolved is None or resolved.method is None:
        return None
    return retention_channel(resolved.method, -1 if operand is recv else 0,
                             None, analyzer, operand, recv)


# --- frame_captured


def frame_captured(fi: FunctionInfo | None) -> bool:
    """The callee is a generator or coroutine factory: its frame borrows its
    reference arguments past the statement (`frame_factory_callee`)."""
    return fi is not None and (frame_factory_callee(fi) or fi.is_async)


# --- handle use


class HandleUse(Enum):
    """What a consuming parameter does with an operand that borrows a seat
    (`handle_use`)."""
    # The borrow ends with the call: the parameter borrows only for it.
    CONSUMED = auto()
    # The callee's frame keeps it, or its result borrows it: the call's
    # result carries it on.
    KEPT_BY_RESULT = auto()
    # Anything else, the default: taken over (`Own`, an owning element
    # slot), copied or stored, or a callee nothing is known of.
    ESCAPES = auto()


def handle_use(fi: FunctionInfo | None, index: int, call: TpyExpr | None,
               analyzer: ValueCategoryAnalyzer | None,
               operand: TpyExpr | None = None) -> HandleUse:
    """How callee `fi` takes operand `index` (-1: the receiver) at `call`,
    answered from sema's retention verdict (`retention_channel`): sound by
    default -- what is not known to end with the call or ride its result
    ESCAPES. An `Own` parameter takes the argument over."""
    if fi is None or index < -1:
        return HandleUse.ESCAPES
    ptype = fi.params[index].type if 0 <= index < len(fi.params) else None
    if own_param_takes(fi, index, operand):
        return HandleUse.ESCAPES
    if index == -1 and frame_captured(fi):
        # The frame keeps its receiver; sema records no other fact of it
        # (BUGS.md#generator-method-receiver-borrow-unrepresented).
        return HandleUse.KEPT_BY_RESULT
    kept = retention_channel(fi, index, call, analyzer, operand)
    escapes = kept is not None and bool(
        kept & Retention.COPIES
        or (kept & Retention.MEASURED
            and not kept & (Retention.MEASURED_RESULT
                            | Retention.CONSTRUCTED)))
    if escapes:
        return HandleUse.ESCAPES
    iterated = kept is not None and bool(kept & Retention.ITERATED)
    if frame_captured(fi):
        # Measured to keep it nowhere else: the frame the call builds does,
        # where the frame borrows the parameter (`frame_param_lends`); a
        # `str` it copies into an owned `std::string` it does not.
        lent = instantiated_param(ptype, operand, analyzer)
        if lent is not None and not frame_param_lends(lent):
            return (HandleUse.KEPT_BY_RESULT if iterated
                    else HandleUse.CONSUMED)
        return HandleUse.KEPT_BY_RESULT
    if kept is None:
        return HandleUse.CONSUMED
    if kept & (
            Retention.RESULT | Retention.DECLARED_RESULT
            | Retention.MEASURED_RESULT | Retention.CONSTRUCTED
            | Retention.ITERATED):
        return HandleUse.KEPT_BY_RESULT
    return HandleUse.ESCAPES


def own_param_takes(fi: FunctionInfo | None, index: int | None,
                    operand: TpyExpr | None) -> bool:
    """Parameter `index` of `fi` is an `Own` parameter that takes argument
    `operand` over whole -- not a tuple passing some of its leaves on as
    borrows (`owned_tuple_leaves`)."""
    if fi is None or index is None or not 0 <= index < len(fi.params):
        return False
    ptype = fi.params[index].type
    return (ptype is not None and param_takes_ownership(ptype)
            and owned_tuple_leaves(fi, index, operand) is None)


def instantiated_param(ptype: TpyType | None, operand: TpyExpr | None,
                       analyzer: ValueCategoryAnalyzer | None
                       ) -> TpyType | None:
    """The type a generator or coroutine factory's parameter `ptype` holds
    at argument `operand` (`instantiated_slot`)."""
    return instantiated_slot(ptype, operand, analyzer, frame=True,
                             binding=False)


def _mixed_tuple(ptype: TpyType | None) -> TupleType | None:
    """A parameter taking ownership (`param_takes_ownership`) that also
    passes some leaves on as borrows: a tuple whose non-`Own` elements can
    lend (`param_type_can_lend`)."""
    if ptype is None:
        return None
    bare = unwrap_readonly(unwrap_send_sync(unwrap_ref_type(ptype)))
    if isinstance(bare, TupleType) and any(
            e.value_form() is not ValueForm.OWN
            and param_type_can_lend(e, callables=False)
            for e in bare.element_types):
        return bare
    return None


def owned_tuple_leaves(fi: FunctionInfo | None, index: int,
                       operand: TpyExpr | None) -> list[TpyExpr] | None:
    """THE per-leaf rule for a tuple handed to a parameter that takes its
    `Own` leaves over and passes the others on (`_mixed_tuple`): the
    elements of `operand` that escape into the callee, while its other
    leaves follow the call. A tuple literal's leaves are told apart: its
    `Own` elements. Any other source is one value: when an `Own` leaf may
    hold a borrow (`carries_borrow`), which operand it borrows is not
    known, so the whole value escapes (None); otherwise nothing escapes.
    None as well for a parameter that is not such a tuple."""
    if fi is None or not 0 <= index < len(fi.params):
        return None
    bare = _mixed_tuple(fi.params[index].type)
    if bare is None:
        return None
    owned = [i for i, et in enumerate(bare.element_types)
             if et.value_form() is ValueForm.OWN]
    lit = peel_coerce(operand) if operand is not None else None
    if isinstance(lit, TpyTupleLiteral):
        return [lit.elements[i] for i in owned if i < len(lit.elements)]
    if any(carries_borrow(unwrap_own(bare.element_types[i])) for i in owned):
        return None
    return []


def awaited_result_keeps(result_t: TpyType | None,
                         borrow_form: bool = False) -> bool:
    """Whether what an `await` hands back may keep what the awaited frame
    was given: a value that carries a borrow (`carries_borrow`) does -- a
    borrowed result (sema's `await_result_is_borrow`), or one that may hold
    a pointer (a `Task` over a coroutine that borrows its argument); sema
    measures no such fact of a coroutine's result."""
    return carries_borrow(result_t, borrow_form=borrow_form)


# --- adapts


def adapts(ptype: TpyType | None) -> Adapts | None:
    """How a protocol parameter (`protocol_slot`) takes its argument."""
    proto = protocol_slot(ptype)
    if proto is None:
        return None
    return Adapts.DYNAMIC if is_dyn_protocol(proto) else Adapts.STRUCTURAL


# --- what the callee's declaration states


def binds_class_ctor(fi: FunctionInfo | None) -> bool:
    """A construction binding a native class's `@cpp_template` `__init__`
    calls the class's C++ constructors: the construction's view does not
    take the template (`_stamp_construction`)."""
    return (fi is not None and fi.is_constructor and fi.cpp_template is None
            and fi.root.cpp_template is not None and is_binding(fi))


def instantiation_storage(fi: FunctionInfo | None, index: int, registry: 'TypeRegistry') -> bool:
    """`ParamContract.instantiation_storage` of parameter `index` of a
    call's resolved callee `fi`."""
    return _instantiation_storage(declared_at(fi, index, registry), binds_class_ctor(fi))


def declared_only(fi: FunctionInfo | None) -> bool:
    """The callee's signature is its declaration's: a binding, or a body
    sema did not analyze (no mutation verdicts)."""
    return fi is not None and (is_binding(fi) or fi.mutated_params is None)


# --- the contract


def param_contract(fi: FunctionInfo | None, index: int, ptype: TpyType | None, *,
                   signature: THIRCallableSignature | None = None,
                   published: ParamPassing | None = None,
                   call: TpyExpr | None = None,
                   analyzer: ValueCategoryAnalyzer | None = None,
                   arg: TpyExpr | None = None,
                   recv: TpyExpr | None = None,
                   record_site: TpyExpr | TpyStmt | None = None) -> ParamContract:
    """Every fact for parameter `index` (of declared type `ptype`) of the
    resolved callee `fi`, whose published signature is `signature` when it
    has one, or whose body publishes `published` for it. Where nothing is
    published (a stub or template family, a
    generic or resumable body, a base constructor), the passing is the one
    `ptype` takes at the declared const (`param_const`). A published
    `const T&` is const whatever the verdict says: the signature is what
    the callee renders.
    The retention is asked of the call context: `call` (or the receiver
    `recv` where no call node states it), argument `arg`, typed by
    `analyzer` (`retention`). `record_site` is the node a call asked
    without `call` (a method's) keeps its write record at. `analyzer`'s
    registry resolves the declaration's types; without one the contract
    holds no declaration."""
    # The call's write record answers only where it grants a binding's
    # structural slot the view form of a `str` / `bytes` literal (its
    # argument's own members); every other contract, free or method, is
    # the signature's.
    site = ((call if call is not None else record_site)
            if fi is not None and is_binding(fi) and deduced_literal(arg)
            else None)
    writes = (call_param_written(analyzer.call_arg_writes, site, fi, index)
              if site is not None and analyzer is not None
              else param_written(fi, index))
    decl = declared_at(fi, index, analyzer.registry) if analyzer is not None else None
    verdict = param_const(fi, index)
    passing = published if published is not None else published_passing(signature, index)
    if passing is None and isinstance(ptype, TpyType):
        passing = ptype.param_passing(const_ref_slot(ptype, verdict))
    if frame_captured(fi) and _declared_trait(fi, index):
        # A generator or coroutine factory spells a trait parameter as
        # declared (`param_val_or_ref_t<T>`, `opt_val_or_ptr_t<T>`, const
        # only where `readonly` says so): the const verdict never reaches
        # its signature.
        verdict = False
    return ParamContract(
        passing=passing,
        const=const_ref_slot(ptype, verdict) or passing is ParamPassing.CONST_REF,
        pointer=pointer_kind(ptype),
        const_pointee=const_pointee(ptype, verdict),
        materializes=materializes(fi, ptype, arg, analyzer, writes),
        retention=retention(fi, index, call, analyzer, arg, recv),
        frame_captured=frame_captured(fi),
        adapts=adapts(ptype),
        declared_only=declared_only(fi),
        signature_only=fi is not None and signature_only(fi),
        written=writes,
        decl=decl,
        class_ctor=binds_class_ctor(fi))


def pack_element_contract(pack_retention: Retention | None) -> ParamContract:
    """A `*args` pack's value element: storage of the pack's array, held by
    value whatever its type's parameter passing (a `str` element owns its
    buffer); the pack, not the element, is what the callee receives, so the
    element is kept as the pack is (`pack_retention`)."""
    return ParamContract(
        passing=ParamPassing.VALUE, const=False, pointer=PointerKind.NONE,
        const_pointee=False, materializes=None, retention=pack_retention,
        frame_captured=False, adapts=None)
