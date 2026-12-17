"""Structural form validator: a lowering-time check the snapshots cannot make.

Snapshot parity is corpus-observational -- a node carrying a wrong `form` tag
survives it unless some case happens to RENDER the difference (a passthrough
defaulting `form=VALUE` over a STORAGE source emits identical C++). Wherever
form drives a real conversion this walk makes a form lie fail loudly at the
function that carries it, instead of waiting for a corpus witness.

Node-local checks:
  * `THIRFormConvert` must convert -- change the form or the (family-internal)
    result type. A no-op convert is a lie: emit would render a conversion
    helper around an already-converted value.
  * `THIRCoerce` is an emit passthrough -- it must carry its inner form,
    EXCEPT the view-target disposition (str_to_strview / string_to_strview):
    the result is a view into the source's buffer whatever the source's form,
    so lowering sets BORROW itself.

Sink-position checks (where borrow/storage conversions become
load-bearing across union slots):
  * A field write into a POINTER-LIFTED storage slot (pointer-repr Optional /
    pointer-variant union / pointer-repr tuple) never takes a BORROW value --
    the borrow->storage converts (`ptr_to_optional` / `union_convert (deref)` /
    a tuple built element by element) must have wrapped it. A plain record
    borrow (`T&`)
    copy-constructs implicitly and form alone cannot tell `T&` from `T*`, so
    plain-record sinks are left unchecked.
  * A MIL cell's value gets the value-side version of the same test (the ctor
    node carries no field types; an unconverted Optional borrow's
    `result_type` is the pointee record, a known blind spot).
  * A BORROW return value requires a borrow-legal return type: a non-value
    type (pointer/pointer-variant), a pointer-repr tuple, or a str/bytes VIEW
    (a `std::string_view` / span return is a legitimate borrow of a value
    type) -- or else a borrow whose OWN type is a value record, whose `T&`
    render copy-constructs into the by-value `T` slot.
`THIRBytesLiteral`'s render verdict rides the `form` tag rather than a bespoke
`owned` flag, so bytes literals sit on the validated axis like every other
expression.

Every lowered body is validated, whatever its shape: ordinary functions and
constructors through `validate_function` / `validate_constructor`, and the
resumable-frame bodies -- whose leaves sit at the frame's slots rather than
in one linear body -- through `validate_resumable_leaves`.
A module's callee definitions are checked together by
`validate_definitions`, once the codegen pass has lowered every function
body of the module.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from contextvars import ContextVar
from dataclasses import fields as dc_fields

from ..codegen_cpp.forms import is_plain_nonvalue
from ..typesys import is_recursive_alias_value, union_borrow_form
from ..type_def_registry import (
    ParamPassing,
    is_basic_slice_type, is_bytearray_type, is_bytes_type, is_bytes_view_type,
    is_slice_type, is_span, is_str_type, is_str_view_type, is_string_type,
    record_info_of, type_def_of, zero_value_of,
)
from ..sema.landings import landing_exempt, union_members
from ..sema.own_copy import OptTraitKey
from ..typesys import generic_opt_trait_type, pointer_repr_optional, property_getter_returns_storage_ref
from ..typesys import (
    AliasRef, FunctionInfo, NoneType, AnyType, NominalType, OptionalType, OwnType, PtrType, ReadonlyType,
    Representation, method_definer_in_mro, same_class,
    TupleType, receiver_neutral_return, contains_type_param,
    UnionType, TpyType,
    TypeParamRef,
    is_inert_leaf, return_representation, is_void_like_type, unwrap_qualifiers, unwrap_readonly, unwrap_ref_type,
    unwrap_send_sync,
)
from .scalar_leaves import (
    holds_elements, leaf_constant, leaf_global, modeled_ancestors, native_container_subject, native_container_type,
    optional_record_field, owned_leaf, storage_leaf,
)
from .signature import (DeclaredContract, ParamDecl, ResultDecl, ResultShape,
                        construction_result, initializer_stub)
from .nodes import (FORM_CONVERSIONS, SlotFill, UNION_MEMBER_COERCION, iter_children,
    own_flush_children,
    may_leave_function,
    FLUSHING_REBIND_KINDS, Form, OpenTSink, SeatLifetime,
    THIRArgTemp, THIRAssign, THIRInlineTemp, THIRVarargArray, THIRVarargPack,
    THIRCall, THIRCoerce, THIRConstructor, THIRConsumingIter,
    THIRMove, THIRCtorCall, THIRDelItem, THIRErrorReturnBind,
    THIRErrorReturnDiscard, THIRErrorReturnUnwrap, THIRExprStmt,
    THIRFieldAccess, THIRFieldIdentity, THIRFormConvert, THIRBinOp, THIRExpr,
    THIRForIterProto, THIRFunction, THIRIf, THIRIfExpr, THIRMethodCall, THIRBaseQualifier,
    builds_assigned_record, declared_param_type, effective_params, THIRNode, THIRName,
    THIRParam, THIRWhile, THIRModuleVar, THIRWalrus, THIRTry,
    THIRGlobalBinding, THIRPrint, THIRRaise, THIRReturn, THIRSetItem,
    THIRSliceAssign, THIRFinallyDeferredReturn, DeferredPartKind,
    THIRStrAppend, THIRStrSlice, THIRSubscript, THIRTempRead, BOUND_SOURCE_READ,
    THIRTupleUnpack,
    THIRCoroHandleMove, THIRMatch, THIRMatchArmEntry, THIRMatchBinding,
    THIRAssert,
    THIRWith, THIRWithItem, WithTargetArm, THIRFrameSlotWrite, TupleElemBind,
    THIRPtrLocalDecl, THIRPtrLocalRebind, THIRResumableLeaves,
    THIRResumableReturn, THIRResumeExtraction, THIRStmt, THIRLent, THIRSelf,
    PtrSlotKind, SlotLift, THIRUnionArgLift, THIRUnionConvert, THIRUnionSlotLift, UnionStep,
    THIRValueSelect, THIRVarDecl,
    THIRBorrowedRecord, THIRBorrowTupleLiteral, THIRLiteral, THIRTupleLiteral,
    THIRContainerLiteral,
    THIRTupleLayout, THIROwnedRecord, THIRStoragePlacement,
    THIRTupleStorageAlias,
    THIRForEach, THIRForRange, THIROptionalLayout, THIROptionalPtrArg,
    THIROptionalRead, THIRUnionLayout, THIRUnionTest, THIRUnionExtraction,
    THIRUnionLiteral, THIRWrapperDefault, THIRIsinstance, THIRNarrowAlias,
    THIRHold, THIRDynIsinstanceMulti,
    THIRNarrowedRead, THIRResolvedCallee, THIRFunctionIdentity,
    THIRCallableSignature, THIRStubCallee, THIRStubContract, THIRStubIdentity,
    THIRLambda, THIRNestedDef, THIRClosureIdentity, THIRClosureKind,
    THIRCapture, THIRCaptureSlot, THIRCaptureSourceKind, THIRCaptureRelation,
    THIRCompInsert,
    hoists_declaration, record_rvalue_storage)
from .frame import (
    FrameCaptureKind, FrameLocalKind, FrameLocalLayout, FrameLoopOwner, THIRAsyncWithSetup, THIRAwaitSuspension, THIRBlock, THIRBranch,
    THIRExceptRegion, THIRFall, THIRFinallyExit, THIRFinallyRegion,
    THIRForAdvance, THIRForIterSetup, THIRFrameRaise, THIRFrameReturn,
    THIRLeafSlot, LeafRole, THIRLoopSourceRegion, THIRMatchDispatch,
    HolderRole, THIRFrameHolder,
    THIRResumableFrame, THIRSuspend, THIRTryRegion, THIRFallOff,
    THIRWithEnter, THIRWithRegion, THIRYieldSuspension, terminator_targets,
)
from ..parse.nodes import TpyAwait, TpyExpr, TpyNamedExpr, TpyStmt
from .source import UNBOUND, BindingConstruct, BindingForm, BindingRepr, TraitAbi
from .temp_plan import if_chain


class THIRValidationError(Exception):
    """A lowered node violates a THIR structural invariant -- a lowering bug,
    never an unsupported shape (those must raise during lowering, not produce
    inconsistent THIR)."""


def _declared_member(fact: THIRFieldIdentity) -> bool:
    """Whether a field identity names a member its owner declares, at the
    member's declared type. An owner with no TypeDef (THIR lowered outside
    its compilation) has nothing to check against."""
    td = type_def_of(fact.owner)
    if td is None or td.record is None:
        return td is None
    member = next((f for f in td.record.fields if f.name == fact.name), None)
    return member is not None and member.type == fact.type


def _member_read(declared: TpyType, result: TpyType) -> bool:
    """Whether `result` is how an access reads a member of type `declared`:
    whole, or as flow narrowing reads it -- an Optional's payload, a union
    member or a smaller union."""
    if result == declared:
        return True
    if isinstance(declared, OptionalType):
        inner = unwrap_readonly(declared.inner)
        if isinstance(result, OptionalType):
            return _member_read(inner, unwrap_readonly(result.inner))
        return _member_read(inner, result)
    if isinstance(declared, UnionType):
        parts = result.members if isinstance(result, UnionType) else (result,)
        return all(any(_member_read(unwrap_readonly(m), unwrap_readonly(p)) for m in declared.members)
                   for p in parts)
    return False


def _check_tuple(owner: str, node: object, layout: THIRTupleLayout, typ: TpyType) -> None:
    readonly = isinstance(unwrap_ref_type(typ), ReadonlyType)
    typ = unwrap_ref_type(unwrap_readonly(unwrap_ref_type(typ)))
    if (not isinstance(layout, THIRTupleLayout) or not isinstance(typ, TupleType)
            or len(layout.elements) != len(typ.element_types)):
        _fail(owner, node, "tuple layout disagrees with its type")
    for member, element in zip(layout.elements, typ.element_types):
        if isinstance(member, (THIRBorrowedRecord, THIROwnedRecord)):
            valid = (isinstance(member.type, NominalType)
                     and member.type.qualified_name() is not None
                     and not member.type.type_args and not member.type.is_protocol
                     and not is_inert_leaf(member.type)
                     and type(member.readonly) is bool
                     and unwrap_readonly(element) == member.type
                     and (not readonly and not isinstance(element, ReadonlyType) or member.readonly))
        else:
            valid = storage_leaf(member) and element == member
        if not valid:
            _fail(owner, node, "invalid tuple member fact")
    if any(isinstance(m, THIROwnedRecord) for m in layout.elements):
        if not isinstance(node, (THIRVarDecl, THIRTupleLiteral)):
            _fail(owner, node, "owned tuple fact needs local constructor literal")



def _deferred_leaf_parts(parts):
    for part in parts:
        if part.kind is DeferredPartKind.TUPLE:
            yield from _deferred_leaf_parts(part.parts)
        else:
            yield part


def _fail(owner: str, node: THIRNode, why: str) -> None:
    loc = getattr(node, "loc", None)
    where = f" at {loc}" if loc is not None else ""
    raise THIRValidationError(
        f"{owner}: {type(node).__name__}{where}: {why}")


def _check_optional(owner: str, node: THIRNode, layout: THIROptionalLayout,
                    typ: TpyType | None = None) -> None:
    if not isinstance(layout, THIROptionalLayout):
        _fail(owner, node, "invalid optional layout")
    payload = layout.payload
    if isinstance(payload, THIRBorrowedRecord):
        valid = (isinstance(payload.type, NominalType) and payload.type.qualified_name() is not None
                 and not payload.type.type_args and not payload.type.is_protocol
                 and not is_inert_leaf(payload.type) and type(payload.readonly) is bool)
        inner = payload.type
    else:
        valid = storage_leaf(payload)
        inner = payload
    if not valid:
        _fail(owner, node, "invalid optional payload")
    if typ is not None:
        outer_readonly = unwrap_readonly(unwrap_ref_type(typ)) != unwrap_ref_type(typ)
        typ = unwrap_readonly(unwrap_ref_type(typ))
        if (not isinstance(typ, OptionalType)
                or unwrap_readonly(typ.inner) != inner):
            _fail(owner, node, "optional layout disagrees with type")
        if (isinstance(payload, THIRBorrowedRecord) and not payload.readonly
                and (outer_readonly or unwrap_readonly(typ.inner) != typ.inner)):
            _fail(owner, node, "optional layout increases access")


def _check_union(owner: str, node: object, layout: THIRUnionLayout,
                 typ: TpyType | None = None) -> None:
    if (not isinstance(layout, THIRUnionLayout) or not isinstance(layout.type, UnionType)
            or len(layout.elements) != len(layout.type.members) or len(layout.elements) < 2):
        _fail(owner, node, "invalid union layout")
    if typ is not None and unwrap_readonly(unwrap_ref_type(typ)) != layout.type:
        _fail(owner, node, "union layout disagrees with type")
    if type(layout.borrow) is not bool:
        _fail(owner, node, "union layout names no holder form")
    if layout.disagrees_with_holder():
        _fail(owner, node, "union layout disagrees with its holder form")
    kinds = set()
    for payload, member in zip(layout.elements, layout.type.members):
        if payload is None:
            if not is_void_like_type(member):
                _fail(owner, node, "invalid union absence alternative")
        elif isinstance(payload, THIRBorrowedRecord):
            _check_optional(owner, node, THIROptionalLayout(payload))
            if (payload.type != unwrap_readonly(member) or not payload.readonly
                    and (member != payload.type or typ is not None and unwrap_readonly(typ) != typ)):
                _fail(owner, node, "union layout increases access or changes type")
            kinds.add("reference")
        else:
            if not storage_leaf(payload) or payload != member:
                _fail(owner, node, "invalid union scalar alternative")
            kinds.add("scalar")
    if len(kinds) != 1:
        _fail(owner, node, "mixed or empty union layout")


def _signature_problem(signature: object) -> bool:
    """Whether `signature` is malformed or contradicts itself."""
    if (not isinstance(signature, THIRCallableSignature)
            or not isinstance(signature.param_types, tuple)
            or not all(isinstance(t, TpyType) for t in signature.param_types)
            or not isinstance(signature.return_type, TpyType)):
        return True
    params = signature.params
    if params is not None and (
            not isinstance(params, tuple) or len(params) != len(signature.param_types)
            or not all(isinstance(p, ParamDecl) for p in params)):
        return True
    if type(signature.storage_reference_result) is not bool or (
            signature.storage_reference_result
            and not property_getter_returns_storage_ref(signature.return_type)):
        return True
    result = signature.result
    if result is not None and (
            not isinstance(result, ResultDecl) or not isinstance(result.shape, ResultShape)
            or not isinstance(result.type, TpyType) or type(result.const) is not bool
            or not (result.error is None or isinstance(result.error, str) and result.error)
            # A closed declared return is the type the signature returns, at
            # the reference form the signature binds it; only a result that
            # follows the receiver takes its access from the call.
            or result.shape is ResultShape.SIGNATURE and not contains_type_param(result.type)
            and unwrap_ref_type(result.type) != unwrap_ref_type(signature.return_type)
            and not (signature.result_follows_receiver
                     and unwrap_readonly(unwrap_ref_type(result.type))
                     == unwrap_readonly(unwrap_ref_type(signature.return_type)))):
        return True
    return (signature.return_representation is not None
            and signature.return_representation is not return_representation(signature.return_type))


def _check_callee(owner: str, node: object, fact: THIRResolvedCallee) -> None:
    if (not isinstance(fact, THIRResolvedCallee)
            or not isinstance(fact.identity, THIRFunctionIdentity)
            or not isinstance(fact.identity.module, str) or not fact.identity.module
            or not isinstance(fact.identity.name, str) or not fact.identity.name
            or not (fact.identity.owner is None or isinstance(fact.identity.owner, str) and fact.identity.owner)
            or _signature_problem(fact.signature)):
        _fail(owner, node, "invalid resolved callee")
    _check_declared_callee(owner, node, fact.identity, fact.signature, receiver=fact.identity.owner is not None)
    accessor = fact.identity.accessor
    signature = fact.signature
    # A getter binds the receiver alone, a setter the receiver and the value.
    if (accessor not in (None, "fget", "fset")
            or accessor is not None and (fact.identity.owner is None
                                         or len(signature.param_types) != (1 if accessor == "fget" else 2))):
        _fail(owner, node, "invalid accessor identity")
    # The body of a follows-receiver callable is certified against a const receiver.
    if type(signature.result_follows_receiver) is not bool or signature.result_follows_receiver and (
            fact.identity.owner is None or signature.passings is None
            or signature.passings[0] is not ParamPassing.CONST_REF):
        _fail(owner, node, "follows-receiver signature needs a const receiver")
    # One value at the definition and every call: the result that const
    # receiver binds. A call derives its own access from its receiver.
    if (signature.result_follows_receiver and signature.borrowed_result is not None
            and not signature.borrowed_result.readonly):
        _fail(owner, node, "follows-receiver signature needs a readonly result")


def _check_declared_params(owner: str, node: object, params: 'Sequence[THIRParam]',
                           declared: tuple[ParamDecl, ...], what: str) -> None:
    """The parameters a completed body or frame carries are its
    declaration's records, in order, each paired with its own name."""
    if (tuple(p.decl for p in params) != declared
            or any(p.decl is None or p.name != p.decl.name for p in params)):
        _fail(owner, node, f"{what} parameters differ from the declaration's")


def _check_declared_callee(owner: str, node: object, identity: THIRFunctionIdentity | THIRStubIdentity,
                           signature: THIRCallableSignature, *, receiver: bool) -> None:
    """A resolved or stub callee publishes the records of the declaration
    its identity names (`callables.callee_declarations`)."""
    resolve = _CALLEE_DECLARATION.get()
    if resolve is None:
        return
    declared = resolve(identity)
    if declared is None:
        _fail(owner, node, "callee names no declaration")
    _check_published(owner, node, signature, declared, receiver=receiver)


def _check_published(owner: str, node: object, signature: THIRCallableSignature,
                     declared: DeclaredContract, *, receiver: bool) -> None:
    """A published signature carries its declaration's records: a method's
    receiver, every other parameter and the whole result."""
    params = signature.params
    if params is not None and receiver:
        if not params or params[0] != declared.receiver:
            _fail(owner, node, "published receiver differs from the declaration's")
        params = params[1:]
    if params != declared.params or signature.result != declared.result:
        _fail(owner, node, "published signature differs from the declaration's")


def _check_method_callee(owner: str, node: THIRMethodCall, fact: THIRResolvedCallee) -> None:
    """A user method binds the call's receiver record as parameter 0, at
    one of the two accesses that record type is passed at, and renders as
    the plain member call."""
    _check_callee(owner, node, fact)
    types = fact.signature.param_types
    passings = fact.signature.passings
    receiver = unwrap_readonly(unwrap_ref_type(node.receiver.result_type))
    # Parameter 0 is the declaring record: the receiver's or a struct-base ancestor's.
    declaring = types[0] if types else None
    ancestors = modeled_ancestors(receiver) if declaring != receiver else ()
    if (fact.identity.owner is None
            or len(types) != len(node.args) + 1 or ancestors is None
            or declaring != receiver and declaring not in ancestors
            or not isinstance(declaring, NominalType) or declaring.qualified_name() != fact.identity.owner
            or passings is None or passings[0] not in (declaring.param_passing(False), declaring.param_passing(True))
            or not node.renders_plain_member_call):
        _fail(owner, node, "resolved method callee on incompatible call")
    # The receiver's emitted access: never wider than its type lends.
    access = node.receiver_access
    if (not isinstance(access, THIRBorrowedRecord) or access.type != receiver or type(access.readonly) is not bool
            or not access.readonly and unwrap_ref_type(node.receiver.result_type) != receiver):
        _fail(owner, node, "receiver access disagrees with the receiver")


def _check_base_qualifier(owner: str, node: THIRMethodCall, q: THIRBaseQualifier) -> None:
    """A base-qualified call is the plain member call on `self`, naming a
    class among the receiver record's proper ancestors; a callee it runs is
    the one a call naming that class resolves to. The lowering owns the
    member's spelling, the receiver's type and the base's type arguments
    (sema's resolved parent)."""
    receiver = node.receiver
    if (node.cpp_template is not None or node.native_function_name is not None or node.deref_chain
            or node.move_receiver or node.stub_callee is not None or not isinstance(receiver, THIRSelf)):
        _fail(owner, node, "base-qualified call is no member call on self")
    # The member is reached through `this` or on the frame's `__self` reference, never a deref.
    if node.is_arrow != receiver.pointer or receiver.deref:
        _fail(owner, node, "base-qualified call reaches self with the wrong access")
    self_t = unwrap_send_sync(unwrap_readonly(unwrap_ref_type(receiver.result_type)))
    record = record_info_of(self_t) if isinstance(self_t, NominalType) else None
    base = q.base
    if (not isinstance(base, NominalType) or base.is_protocol or record is None
            or not any(same_class(a, base) for a in record.mro_ancestors)):
        _fail(owner, node, "base qualifier names no ancestor of the receiver")
    # `to_cpp()` reads codegen state, so the spelling is not re-derived here.
    if not q.cpp:
        _fail(owner, node, "base qualifier has no spelling")
    base_record = record_info_of(base)
    if base_record is None:
        _fail(owner, node, "base qualifier names no record")
    callee = node.resolved_callee
    if callee is not None:
        found = method_definer_in_mro(base_record, callee.identity.name, record_info_of)
        if (callee.identity.accessor is not None or found is None
                or found[1].qualified_name() != callee.identity.owner):
            _fail(owner, node, "base-qualified callee is not the base's method")


def _stub_callee_problem(fact: THIRStubCallee) -> bool:
    # The stub's shape alone; its records are compared with the declaration
    # its identity selects by `_check_declared_callee`.
    if (not isinstance(fact, THIRStubCallee) or not isinstance(fact.identity, THIRStubIdentity)
            or not isinstance(fact.identity.qualified_name, str) or not fact.identity.qualified_name
            or not isinstance(fact.identity.declaration, FunctionInfo)
            or fact.identity.declaration.root is not fact.identity.declaration):
        return True
    # An initializer's call hands back the record it builds: the type the
    # signature returns.
    result = fact.signature.result if isinstance(fact.signature, THIRCallableSignature) else None
    return (_signature_problem(fact.signature)
            or initializer_stub(fact.identity.declaration) and result is not None
            and result.type != OwnType(fact.signature.return_type)
            or fact.identity.param_types != fact.signature.param_types
            or fact.signature.passings is None or not isinstance(fact.signature.return_representation, Representation)
            or fact.signature.borrowed_result is not None
            or not (fact.contract is None or isinstance(fact.contract, THIRStubContract))
            or type(fact.mutates_elements) is not bool or type(fact.receiver) is not bool
            or type(fact.constructs_result) is not bool or fact.constructs_result and fact.receiver
            or not isinstance(fact.result_origins, frozenset)
            or not all(type(i) is int and 0 <= i < len(fact.signature.param_types) for i in fact.result_origins)
            # A declared element write on a method that declares no write.
            or fact.mutates_elements and (not fact.readonly or fact.readonly[0]
                                          or fact.contract is THIRStubContract.PURE)
            or not isinstance(fact.bound_arguments, tuple)
            or not all(isinstance(t, TpyType) for t in fact.bound_arguments))


def _check_method_stub_callee(owner: str, node: THIRMethodCall | THIRSetItem, fact: THIRStubCallee,
                              receiver: TpyType, arity: int) -> None:
    """A native method stub binds the call's receiver as parameter 0, at
    the passing its type has under the method's receiver verdict."""
    if _stub_callee_problem(fact) or not fact.receiver:
        _fail(owner, node, "invalid stub callee")
    types = fact.signature.param_types
    if (len(types) != arity + 1 or types[0] != unwrap_send_sync(native_container_subject(receiver))
            or fact.signature.passings[0] is not types[0].param_passing(fact.readonly[0])):
        _fail(owner, node, "method stub callee disagrees with its receiver")
    _check_declared_callee(owner, node, fact.identity, fact.signature, receiver=True)


def _check_stub_callee(owner: str, node: THIRCall, fact: THIRStubCallee) -> None:
    if _stub_callee_problem(fact) or fact.receiver or fact.mutates_elements or fact.bound_arguments:
        _fail(owner, node, "invalid stub callee")
    # A stub renders through its bound symbol or template, never a TPy
    # callee spelling of its own.
    if (len(node.args) != len(fact.signature.param_types)
            or node.callee_expr is not None or node.template_args_cpp is not None
            or (node.native_name is None and node.cpp_template is None and node.callee_cpp is None)):
        _fail(owner, node, "stub callee on incompatible call")
    _check_declared_callee(owner, node, fact.identity, fact.signature, receiver=False)


def _check_captures(owner: str, node: THIRLambda | THIRNestedDef) -> None:
    identity = node.closure_id
    kind = THIRClosureKind.LAMBDA if isinstance(node, THIRLambda) else THIRClosureKind.NESTED_DEF
    if identity is not None and (
            not isinstance(identity, THIRClosureIdentity) or type(identity.index) is not int
            or identity.index < 0 or identity.kind is not kind):
        _fail(owner, node, "invalid closure identity")
    if node.captures is None:
        return
    if identity is None or not isinstance(node.captures, tuple):
        _fail(owner, node, "capture inventory needs closure identity and tuple")
    names: set[str] = set()
    for index, fact in enumerate(node.captures):
        if (not isinstance(fact, THIRCapture) or not isinstance(fact.slot, THIRCaptureSlot)
                or fact.slot.closure != identity or type(fact.slot.index) is not int or fact.slot.index != index
                or not isinstance(fact.source_name, str) or not fact.source_name or fact.source_name in names
                or not isinstance(fact.source_kind, THIRCaptureSourceKind)
                or not isinstance(fact.relation, THIRCaptureRelation) or type(fact.readonly) is not bool):
            _fail(owner, node, "invalid capture slot or source")
        names.add(fact.source_name)
        match fact.relation:
            case THIRCaptureRelation.SCALAR_BINDING | THIRCaptureRelation.SCALAR_SNAPSHOT:
                if (not storage_leaf(fact.type) or fact.source_kind is THIRCaptureSourceKind.RECEIVER
                        or (fact.relation is THIRCaptureRelation.SCALAR_SNAPSHOT and not fact.readonly)):
                    _fail(owner, node, "invalid scalar capture")
            case THIRCaptureRelation.RECORD_REFERENT | THIRCaptureRelation.RECEIVER_ALIAS:
                expected = (THIRCaptureSourceKind.PARAMETER
                            if fact.relation is THIRCaptureRelation.RECORD_REFERENT
                            else THIRCaptureSourceKind.RECEIVER)
                if (fact.source_kind is not expected or not isinstance(fact.type, NominalType)
                        or not fact.type.qualified_name() or fact.type.type_args or fact.type.is_protocol
                        or is_inert_leaf(fact.type)):
                    _fail(owner, node, "invalid reference capture")


def _check_hoists(owner: str, node: THIRIf | THIRWhile | THIRForRange | THIRForEach) -> None:
    for binding in node.hoisted_bindings:
        record = binding.optional_record_storage
        if record is not None:
            if (not isinstance(record, THIRBorrowedRecord) or record.readonly is not False
                    or record.type != binding.type or binding.initially_assigned is not False
                    or any(f is not None for f in (binding.borrowed_record, binding.optional_layout,
                                                   binding.tuple_layout, binding.union_layout,
                                                   binding.physical_default))):
                _fail(owner, node, "invalid optional record backing fact")
        if binding.optional_layout is not None:
            _check_optional(owner, node, binding.optional_layout, binding.type)
        if binding.union_layout is not None:
            _check_union(owner, node, binding.union_layout, binding.type)
        default = binding.physical_default
        if default is not None:
            optional = binding.optional_layout
            union = binding.union_layout
            scalar = (optional is not None and storage_leaf(optional.payload) and union is None
                      or union is not None and optional is None
                      and all(m is None or storage_leaf(m) for m in union.elements))
            first = union.elements[0] if union is not None else None
            expected = None if first is None else zero_value_of(first)
            # A None value only defaults the None alternative.
            if (not scalar or first is not None and expected is None
                    or binding.borrowed_record is not None or binding.tuple_layout is not None
                    or not isinstance(default, THIRWrapperDefault)
                    or type(default.alternative) is not int or default.alternative != 0
                    or type(default.value) is not type(expected) or default.value != expected):
                _fail(owner, node, "invalid physical wrapper default")


def _select_ref_type(t: TpyType) -> TpyType:
    t = unwrap_readonly(unwrap_ref_type(unwrap_send_sync(t)))
    return unwrap_readonly(t.wrapped) if isinstance(t, OwnType) else t


# Whether the body being validated came out of the lowering, which stamps a
# record on every binding-emitting node (`statements.stamp_bindings`):
# there a node without one is a lowering bug; hand-built THIR may omit it.
_LOWERED: ContextVar[bool] = ContextVar("thir_validate_lowered", default=False)
# The declared contract a resolved or stub callee's identity names, for the
# body being validated (`callables.callee_declarations`); None when unchecked.
CalleeDeclaration = Callable[[THIRFunctionIdentity | THIRStubIdentity], DeclaredContract | None]
_CALLEE_DECLARATION: ContextVar[CalleeDeclaration | None] = (
    ContextVar("thir_validate_callee_declaration", default=None))
# Set while a resumable frame's leaves are walked: the only body whose
# writes fill a frame field.
_IN_FRAME: ContextVar[bool] = ContextVar("thir_validate_in_frame",
                                         default=False)

# The trait-form `T | None` results and locals sema refuses per
# instantiation for the body being validated, by (name, declaring line,
# scope) (`THIRFunction.opt_trait_slots`); None for a body with no record.
_OPT_TRAIT_SLOTS: ContextVar['frozenset[OptTraitKey] | None'] = (
    ContextVar("thir_validate_opt_trait_slots", default=None))
# The scope of that record the walk is in: None for the body's own
# statements, a nested def's line inside that def.
_OPT_TRAIT_SCOPE: ContextVar['int | None'] = (
    ContextVar("thir_validate_opt_trait_scope", default=None))


def _opt_trait_fed(owner: str, node: object, name: 'str | None',
                   line: 'int | None', what: str, *,
                   any_line: bool = False) -> None:
    """A slot the lowering holds in the trait form `opt_val_or_ptr_t<T>` is
    one sema refuses at the instantiations where that form is not the
    concrete twin's (`own_copy.OptTraitSlot`), found by that slot's key in
    the scope being walked: a slot the feed missed would take the wrong
    form there silently. `any_line`: a hoist or frame field, one slot per
    name in its scope, whatever line sema keyed it by."""
    slots = _OPT_TRAIT_SLOTS.get()
    if slots is None:
        return
    scope = _OPT_TRAIT_SCOPE.get()
    if any_line:
        if any(n == name and s == scope for n, _, s in slots):
            return
    elif (name, line, scope) in slots:
        return
    _fail(owner, node, f"trait-form {what} is no slot of the body's sema "
                       f"record")


def _check_opt_trait_record(owner: str, node: object,
                            rec: 'BindingRepr | object | None') -> None:
    """A binding record the lowering built in the trait form
    (`BindingConstruct.OPT_TRAIT`), against the body's sema record: a
    declaration or walrus by its name and line, a hoist by its name."""
    if not isinstance(rec, BindingRepr) or rec.construct is not BindingConstruct.OPT_TRAIT:
        return
    exact = rec.site_kind in ("decl", "walrus")
    line = (getattr(getattr(rec.site, "loc", None), "line", None)
            if exact else None)
    _opt_trait_fed(owner, node, rec.name, line, f"local {rec.name!r}",
                   any_line=not exact)

# The PtrSlotKinds that declare a pointer-variant union rather than a
# pointer.
_UNION_SLOT_KINDS = frozenset({PtrSlotKind.UNION_RVALUE,
                               PtrSlotKind.UNION_ADDR})


def _contract_problem(node: object, rec) -> 'str | None':
    """The first representation fact of a binding-emitting node its record
    contradicts. The checks read the record's fields, never its read form
    (a BORROW binding cannot tell `T&` from `T*`). A `THIRVarDecl` has no
    clause: a first declaration's node takes its shape and const from its
    record and the first-declaration dispatch refuses a frame slot, while
    the hoist, unpack, with, match and walrus arms still build theirs from
    their own conditions, unchecked here."""
    if isinstance(node, THIRPtrLocalDecl):
        if node.kind in _UNION_SLOT_KINDS:
            if not rec.union_borrow:
                return f"a {node.kind} declaration of a non-pointer-variant binding"
        elif node.opt_trait_cpp is not None:
            if rec.construct is not BindingConstruct.OPT_TRAIT:
                return (f"a {node.kind} trait-form declaration of a binding "
                        f"in no trait form")
        elif not rec.pointer:
            return f"a {node.kind} declaration of a non-pointer binding"
    elif isinstance(node, THIRPtrLocalRebind):
        if node.kind in _UNION_SLOT_KINDS:
            if not rec.union_borrow:
                return f"a {node.kind} reseat of a non-pointer-variant binding"
        elif not rec.pointer:
            return f"a {node.kind} reseat of a non-pointer binding"
    elif isinstance(node, THIRErrorReturnBind):
        if node.ptr_rebind and not rec.pointer:
            return "a pointer error-return bind of a non-pointer binding"
    elif isinstance(node, THIRAssign):
        if node.frame_slot is not None and not rec.pointer:
            return "a frame-field fill of a non-pointer binding"
    elif isinstance(node, THIRFrameSlotWrite):
        if not (rec.frame_slot or rec.coro_frame):
            return "an emplace into a binding that is no frame slot"
    elif isinstance(node, THIRCoroHandleMove):
        if not (rec.coro_frame or rec.frame_slot):
            return "a coroutine handle move into a binding holding no frame"
    elif isinstance(node, THIRForEach) and not node.hoist_loop_var:
        if node.consuming and not rec.movable:
            return "a consuming loop variable whose record is not movable"
    elif isinstance(node, THIRWithItem):
        arm = node.target_arm
        if arm in (WithTargetArm.PTR_DECL, WithTargetArm.ASSIGN_PTR) and not rec.pointer:
            return f"a {arm} with target that is no pointer"
        if arm is WithTargetArm.FRAME_SLOT and not rec.frame_slot:
            return "a frame-slot with target that is no frame slot"
    elif isinstance(node, THIRMatchBinding):
        if node.mode == "frame_emplace" and not rec.frame_slot:
            return "a frame-slot match capture that is no frame slot"
    return None


def _contract_fail(owner: str, node: object, why: str) -> None:
    _fail(owner, node, f"binding contract: {why}")


def _check_contract(owner: str, node: object, name: 'str | None', rec) -> None:
    if name is None:
        return
    if rec is None:
        if _LOWERED.get():
            _contract_fail(owner, node, f"{type(node).__name__} {name!r} carries no record")
        return
    if rec is UNBOUND:
        return
    _check_opt_trait_record(owner, node, rec)
    why = _contract_problem(node, rec)
    if why is not None:
        _contract_fail(owner, node, f"{type(node).__name__} {name!r} ({rec.label}): {why}")


def _pointer_tuple_global(rec) -> bool:
    """A module global held as a tuple of pointer slots: its record holds
    every reference element through a pointer (`THIRBorrowedRecord`), none
    inline."""
    layout = rec.tuple_layout
    return (rec.site_kind == "module_global" and not rec.refinements
            and layout is not None and not layout.owns_records
            and any(isinstance(m, THIRBorrowedRecord)
                    for m in layout.elements))


def _check_tuple_target_contract(owner: str, node: THIRTupleUnpack) -> None:
    """A tuple-target write binds the pointer tuple its record describes --
    a local's `ptr_tuple`, a module global's pointer-slot layout -- and
    lands each element by that form: a pointer element owned or
    re-pointed, any other element as a value."""
    name = node.tuple_target.name
    rec = node.tuple_binding
    if rec is None:
        if _LOWERED.get():
            _contract_fail(owner, node, f"tuple target {name!r} carries no record")
        return
    if rec is UNBOUND:
        return
    target_t = node.tuple_target.result_type
    if rec.ptr_tuple is not None:
        if target_t != rec.ptr_tuple:
            _contract_fail(owner, node, f"tuple target {name!r} ({rec.label}) is not its record's pointer tuple")
    elif not _pointer_tuple_global(rec) or node.tuple_decl_cpp is not None:
        _contract_fail(owner, node, f"tuple target {name!r} ({rec.label}) is no pointer tuple")
    elems = target_t.element_types if isinstance(target_t, TupleType) else ()
    for t in node.elem_targets:
        if t.index >= len(elems):
            _contract_fail(owner, node, f"tuple target {name!r} element {t.index} out of range")
        pointer = TupleType._element_is_pointer_repr(elems[t.index])
        if pointer != (t.bind is not TupleElemBind.VALUE):
            _contract_fail(owner, node, f"tuple target {name!r} element {t.index} bound {t.bind.name} against its form")


def _check_binding_contracts(owner: str, node: object) -> None:
    """A binding-emitting node against the binding table's record it carries
    (`THIRVarDecl.binding` and its siblings)."""
    if isinstance(node, (THIRVarDecl, THIRPtrLocalDecl, THIRPtrLocalRebind,
                         THIRErrorReturnBind, THIRFrameSlotWrite)):
        _check_contract(owner, node, node.name, node.binding)
    elif isinstance(node, THIRCoroHandleMove):
        _check_contract(owner, node, node.target, node.binding)
    elif isinstance(node, THIRAssign) and node.frame_slot is not None:
        _check_contract(owner, node, node.bound_name, node.binding)
    elif isinstance(node, (THIRForEach, THIRForIterProto, THIRForRange)):
        _check_contract(owner, node, node.var, node.binding)
    elif isinstance(node, THIRTupleUnpack):
        if node.tuple_target is not None:
            _check_tuple_target_contract(owner, node)
        recs = node.bindings or (None,) * len(node.targets)
        if len(recs) != len(node.targets):
            _contract_fail(owner, node, "one record per unpack target")
        for n, rec in zip(node.targets, recs):
            _check_contract(owner, node, n, rec)
    elif isinstance(node, THIRWith):
        for item in node.items:
            _check_contract(owner, item, item.target, item.binding)
    elif isinstance(node, THIRMatch):
        for arm in node.arms:
            for entry in arm.entries:
                for mb in (entry.binding, *entry.pre_bindings, *entry.field_bindings):
                    if mb is not None:
                        _check_contract(owner, mb, mb.name, mb.binding)


def _frame_fill_problem(node: THIRAssign) -> 'str | None':
    """A write into a frame field fills storage of its own -- not through
    the pointer, not a slot of its own block -- and only in a resumable
    frame, the one body with frame fields."""
    if not _IN_FRAME.get():
        return "a frame-field fill outside a resumable frame"
    if node.fill is None or node.fill is SlotFill.IN_PLACE:
        return "a frame-field fill that fills no storage of its own"
    if node.inline_slot:
        return "a frame-field fill with an inline slot"
    return None


def _check_own_cpp_name(owner: str, node: THIRNode) -> None:
    """A binding whose record gives it a C++ name of its own
    (`BindingRepr.cpp_name`) is spelled by it at every node that names it:
    a node spelling the Python name would read or write another variable."""
    if isinstance(node, THIRName) and node.cpp is None:
        rec = node.source.binding if node.source is not None else None
        if (rec is not None and rec.name == node.name
                and node.cpp_name != rec.cpp_name):
            _fail(owner, node, f"name {node.name!r} not spelled as its "
                               f"record's C++ name {rec.cpp_name!r}")
    elif isinstance(node, THIRAssign) and isinstance(node.target, THIRName):
        rec = node.binding
        if (rec is not None and rec.name == node.target.name
                and node.target.cpp is None
                and node.target.cpp_name != rec.cpp_name):
            _fail(owner, node, f"write of {node.target.name!r} not spelled as "
                               f"its record's C++ name {rec.cpp_name!r}")
    elif isinstance(node, THIRWalrus):
        rec = node.binding
        if (rec is not None and rec.name == node.name
                and rec.cpp_name is not None
                and node.cpp_name != rec.cpp_name):
            _fail(owner, node, f"walrus write of {node.name!r} not spelled as "
                               f"its record's C++ name {rec.cpp_name!r}")
    elif isinstance(node, THIRTry):
        for h in node.handlers:
            if (h.binding is None) != (h.binding_cpp is None):
                _fail(owner, node, "a handler capture without its own C++ "
                                   "name, or a C++ name without a capture")
    # A node spelling its binding off the record it carries
    # (`nodes.binding_cpp_name`) takes the record's C++ name only from a record
    # of its own name: another name's record would leave the Python name.
    if isinstance(node, (THIRVarDecl, THIRPtrLocalDecl, THIRPtrLocalRebind,
                         THIRErrorReturnBind, THIRFrameSlotWrite)):
        _check_record_name(owner, node, node.name, node.binding)
    elif isinstance(node, (THIRCoroHandleMove, THIRStrAppend)):
        _check_record_name(owner, node, node.target, node.binding)
    elif isinstance(node, THIRWith):
        for item in node.items:
            _check_record_name(owner, node, item.target, item.binding)
    for hoist in getattr(node, "hoist_decls", ()):
        _check_record_name(owner, node, hoist.name, hoist.binding)


def _check_record_name(owner: str, node: THIRNode, name: 'str | None',
                       rec: 'BindingRepr | None') -> None:
    if (name and rec is not None and rec.cpp_name is not None
            and rec.name != name):
        _fail(owner, node, f"{name!r} carries the record of {rec.name!r}, "
                           f"whose C++ name {rec.cpp_name!r} it cannot spell")


def _given_away(node: THIRNode) -> 'THIRExpr | None':
    """The value transfer `node` gives away: a move, a consuming
    iteration's or receiver's object, a moving form conversion's value, a
    returned id-expression of the body's own object (C++ moves it
    implicitly, a resumable frame's return too); None for any other
    node."""
    if isinstance(node, (THIRMove, THIRConsumingIter)):
        return node.value
    if isinstance(node, THIRMethodCall) and node.move_receiver:
        return node.receiver
    if isinstance(node, FORM_CONVERSIONS) and node.move:
        return node.value
    if isinstance(node, (THIRReturn, THIRResumableReturn)):
        return _implicit_move(node.value)
    return None


def _implicit_move(value: 'THIRExpr | None') -> 'THIRExpr | None':
    """`value` where it is an id-expression of the body's own object,
    which a return or a yield hands on by moving it implicitly. A
    coercion's template (`make_any(x)`) is a call of its own, which reads
    the name as the lvalue it is."""
    read = value
    while isinstance(read, THIRCoerce) and read.wrap is None:
        read = read.expr
    if read is None or read.source is None:
        return None
    rec = read.source.binding
    if (isinstance(read, THIRName) and read.reads_binding
            and rec is not None and rec.owns):
        return read
    return None


def _check_readonly_transfer(owner: str, node: THIRNode) -> None:
    """No transfer gives a readonly object away: a name read keeping a
    leaf (`Source.keeps`, sema's per-read fact) is never handed on whole --
    its owning sink copies it, or moves the leaves it does not keep."""
    _check_given(owner, node, _given_away(node))


def _check_given(owner: str, node: object,
                 value: 'THIRExpr | None') -> None:
    while isinstance(value, THIRCoerce):
        value = value.expr
    if (isinstance(value, THIRName) and value.source is not None
            and value.source.keeps):
        _fail(owner, node, "a transfer gives a readonly object away")


def _check_node(owner: str, node: THIRNode) -> None:
    _check_binding_contracts(owner, node)
    _check_readonly_transfer(owner, node)
    _check_own_cpp_name(owner, node)
    if isinstance(node, (THIRWalrus, THIRAssign)):
        _check_opt_trait_record(owner, node, node.binding)
    for hoist in getattr(node, "hoist_decls", ()):
        _check_opt_trait_record(owner, node, hoist.binding)
    if (isinstance(node, THIRNestedDef)
            and generic_opt_trait_type(node.return_type) is not None):
        scope = _OPT_TRAIT_SCOPE.set(node.def_line)
        try:
            _opt_trait_fed(owner, node, None, None,
                           f"result of nested def {node.name!r}")
        finally:
            _OPT_TRAIT_SCOPE.reset(scope)
    _check_landed_elements(owner, node)
    if isinstance(node, THIRAssign) and node.frame_slot is not None:
        problem = _frame_fill_problem(node)
        if problem is not None:
            _fail(owner, node, problem)
    if isinstance(node, (THIRPtrLocalDecl, THIRAssign)):
        problem = _slot_lift_problem(node)
        if problem is not None:
            _fail(owner, node, problem)
    if (isinstance(node, (THIRIfExpr, THIRValueSelect))
            and node.form is Form.VALUE):
        # A prvalue `?:` of a reference type initializes its storage by
        # guaranteed elision only when every arm is that type: an arm of
        # another type would be converted into a temporary and copied or
        # sliced, with nothing in the source saying so.
        want = _select_ref_type(node.result_type)
        if not want.is_value_type():
            arms = ((node.then, node.orelse) if isinstance(node, THIRIfExpr)
                    else (node.lhs, node.rhs))
            if any(_select_ref_type(arm.result_type) != want for arm in arms):
                _fail(owner, node, "prvalue select arm is not the select's own type")
    if (fact := record_rvalue_storage(node)) is not None:
        # A call's storage is its callee's result handed over, never a borrow.
        source = (not node.brace_init if isinstance(node, THIRCtorCall)
                  else node.resolved_callee is not None
                  and node.resolved_callee.signature.hands_over(node.result_type))
        if (not isinstance(fact, THIROwnedRecord) or not isinstance(fact.type, NominalType)
                or is_inert_leaf(fact.type) or not fact.type.qualified_name()
                or fact.type.type_args or fact.type.is_protocol or fact.type != node.result_type
                or fact.readonly is not False or node.form is not Form.STORAGE or not source):
            _fail(owner, node, "full-expression storage disagrees with its record rvalue")
    if isinstance(node, (THIRIf, THIRWhile, THIRForRange, THIRForEach)):
        _check_hoists(owner, node)
    if isinstance(node, THIRIf) and node.decided is not None:
        if node.else_body if node.decided else node.then_body:
            _fail(owner, node, "decided if keeps its ruled-out arm")
    if isinstance(node, THIRWhile) and node.decided is not None:
        if node.orelse if node.decided else node.body:
            _fail(owner, node, "decided while keeps its ruled-out arm")
    if isinstance(node, THIRMatch):
        for entry in _match_entries(node):
            if entry.decided is False and (entry.body or entry.guard is None):
                _fail(owner, node, "decided match guard keeps its ruled-out arm")
    if isinstance(node, THIRIf):
        # The emitter prints only the chain head's predecls: a flattened
        # `else if` link has no block of its own to hold one.
        for link in if_chain(node)[1:]:
            if link.hoist_decls:
                _fail(owner, link, "elif link carries a predeclaration")
    if isinstance(node, (THIRLambda, THIRNestedDef)):
        _check_captures(owner, node)
    if (isinstance(node, (THIRCall, THIRMethodCall))
            and node.resolved_callee is not None and node.stub_callee is not None):
        _fail(owner, node, "call carries both a resolved and a stub callee")
    if isinstance(node, THIRCall) and node.stub_callee is not None:
        _check_stub_callee(owner, node, node.stub_callee)
    if isinstance(node, THIRMethodCall) and node.stub_callee is not None:
        _check_method_stub_callee(owner, node, node.stub_callee, node.receiver.result_type, len(node.args))
    if isinstance(node, THIRSetItem) and node.stub_callee is not None:
        target = node.target
        if not isinstance(target, THIRSubscript):
            _fail(owner, node, "setitem stub callee needs a subscript target")
        _check_method_stub_callee(owner, node, node.stub_callee, target.receiver.result_type, 2)
    if isinstance(node, THIRCall) and node.resolved_callee is not None:
        _check_callee(owner, node, node.resolved_callee)
        if (len(node.args) != len(node.resolved_callee.signature.param_types)
                or node.resolved_callee.identity.owner is not None
                or any(value is not None for value in (
                    node.native_name, node.cpp_template, node.callee_expr, node.template_args_cpp))):
            _fail(owner, node, "resolved callee on incompatible call")
    if isinstance(node, THIRMethodCall) and (node.receiver_access is None) != (node.resolved_callee is None):
        _fail(owner, node, "receiver access needs exactly a resolved callee")
    if isinstance(node, THIRMethodCall) and node.resolved_callee is not None:
        _check_method_callee(owner, node, node.resolved_callee)
    if isinstance(node, THIRMethodCall) and node.qualifier is not None:
        _check_base_qualifier(owner, node, node.qualifier)
    if isinstance(node, (THIRName, THIRModuleVar, THIRWalrus)) and node.global_binding is not None:
        fact = node.global_binding
        if (not isinstance(fact, THIRGlobalBinding) or not fact.module or not fact.name
                or not (leaf_global(fact.type) and (node.form is Form.VALUE or owned_leaf(fact.type)))
                or fact.type != node.result_type or type(fact.writable) is not bool):
            _fail(owner, node, "invalid leaf global binding")
        if isinstance(node, THIRWalrus) and not fact.writable:
            _fail(owner, node, "global walrus needs writable binding")
    if isinstance(node, (THIRVarDecl, THIRPtrLocalDecl, THIRPtrLocalRebind, THIRAssign)):
        if isinstance(node, THIRAssign) and node.optional_record_assignment is not None:
            fact = node.optional_record_assignment
            valid_form = builds_assigned_record(node.value)
            if (not isinstance(fact, THIRBorrowedRecord) or fact.readonly is not False
                    or not isinstance(node.target, THIRName)
                    or node.target.result_type != fact.type
                    or unwrap_readonly(unwrap_ref_type(node.value.result_type)) != fact.type
                    or not valid_form
                    or any(f is not None for f in (node.optional_layout, node.union_layout,
                                                   node.alias_binding, node.storage_borrow, node.rebind_storage))):
                _fail(owner, node, "invalid optional record assignment fact")
        if node.union_layout is not None:
            _check_union(owner, node, node.union_layout,
                         node.resolved_type if isinstance(node, (THIRVarDecl, THIRPtrLocalDecl)) else None)
        if node.union_literal is not None:
            fact = node.union_literal
            if (not isinstance(fact, THIRUnionLiteral) or fact.layout != node.union_layout
                    or fact.layout is None or type(fact.alternative) is not int
                    or not 0 <= fact.alternative < len(fact.layout.elements)):
                _fail(owner, node, "invalid union literal fact")
            value = node.init if isinstance(node, (THIRVarDecl, THIRPtrLocalDecl)) else node.value
            while (isinstance(value, THIRCoerce) and value.wrap is None
                   and value.coercion_name in ("int_literal_to_fixed_int", UNION_MEMBER_COERCION)):
                value = value.expr
            member = fact.layout.elements[fact.alternative]
            if (not isinstance(value, THIRLiteral) or type(value.value) is not type(fact.value)
                    or value.value != fact.value or not (
                        member is None and fact.value is None
                        or leaf_constant(member, fact.value))):
                _fail(owner, node, "union literal payload mismatch")
    if isinstance(node, THIRName) and node.union_read is not None:
        _check_union(owner, node, node.union_read)
    if isinstance(node, (THIRIsinstance, THIRNarrowAlias, THIRNarrowedRead)):
        fact = node.union_test if isinstance(node, THIRIsinstance) else node.union_extraction
        if fact is not None:
            if not isinstance(fact, THIRUnionTest if isinstance(node, THIRIsinstance) else THIRUnionExtraction):
                _fail(owner, node, "invalid union selection fact")
            _check_union(owner, node, fact.layout)
            alternatives = fact.alternatives if isinstance(fact, THIRUnionTest) else (fact.alternative,)
            if (not fact.source or not alternatives or len(set(alternatives)) != len(alternatives)
                    or any(type(i) is not int or not 0 <= i < len(fact.layout.elements) for i in alternatives)):
                _fail(owner, node, "invalid union selection alternatives")
            if isinstance(fact, THIRUnionExtraction) and fact.layout.elements[fact.alternative] is None:
                _fail(owner, node, "absent union alternative has no payload")
            # The test reads the slot its fact selects in.
            if isinstance(fact, THIRUnionTest) and not (
                    isinstance(node.subject, THIRName)
                    and node.subject.name == fact.source):
                _fail(owner, node, "union test subject is not its fact's source")
    if isinstance(node, THIRHold):
        if node.init is None or node.body is None:
            _fail(owner, node, "a hold needs an operand and a body")
        if node.read_id is not None:
            if node.form is not Form.VALUE:
                # Its binding dies at the closing brace.
                _fail(owner, node, "a hold's result borrows its binding")
            if _reads_temp(node.init, node.read_id):
                _fail(owner, node, "a hold's operand reads its own binding")
    if isinstance(node, THIRDynIsinstanceMulti) and (
            node.subject is None or not node.member_cpps):
        _fail(owner, node, "polymorphic isinstance needs a subject and members")
    if isinstance(node, (THIRVarDecl, THIRPtrLocalDecl, THIRPtrLocalRebind, THIRAssign)):
        if node.optional_layout is not None:
            _check_optional(owner, node, node.optional_layout,
                            node.resolved_type if isinstance(node, (THIRVarDecl, THIRPtrLocalDecl)) else None)
    if isinstance(node, THIRName) and node.optional_read is not None:
        read = node.optional_read
        if not isinstance(read, THIROptionalRead) or type(read.extract) is not bool:
            _fail(owner, node, "invalid optional read")
        _check_optional(owner, node, read.layout)
    if isinstance(node, THIRVarDecl) and node.tuple_storage_alias is not None:
        fact = node.tuple_storage_alias
        if (not isinstance(fact, THIRTupleStorageAlias) or not fact.source
                or not isinstance(node.init, THIRName) or node.init.name != fact.source
                or node.init.result_type != node.resolved_type
                or node.form is not Form.STORAGE or node.init.form is not Form.STORAGE
                or node.is_const
                or any(f is not None for f in (node.tuple_layout, node.storage_placement,
                    node.owned_storage, node.alias_binding, node.storage_borrow,
                    node.optional_layout, node.union_layout))):
            _fail(owner, node, "tuple storage alias disagrees with its binding")
        _check_tuple(owner, node, fact.layout, node.resolved_type)
        if not fact.layout.owns_records:
            _fail(owner, node, "tuple storage alias needs owned backing")
    if isinstance(node, (THIRVarDecl, THIRTupleLiteral, THIRBorrowTupleLiteral)):
        layout = node.tuple_layout
        if layout is not None:
            typ = node.resolved_type if isinstance(node, THIRVarDecl) else node.result_type
            _check_tuple(owner, node, layout, typ)
            if not isinstance(node, THIRVarDecl) and len(node.elements) != len(layout.elements):
                _fail(owner, node, "tuple capture arity mismatch")
            if any(isinstance(m, THIROwnedRecord) for m in layout.elements):
                literal = node.init if isinstance(node, THIRVarDecl) else node
                if (not isinstance(literal, THIRTupleLiteral) or literal.tuple_layout != layout
                        or len(literal.elements) != len(layout.elements)
                        or any(isinstance(m, THIRBorrowedRecord) for m in layout.elements)):
                    _fail(owner, node, "owned tuple needs consistent constructor literal")
                if isinstance(node, THIRVarDecl) and (
                        node.form is not Form.STORAGE or node.storage_placement is not THIRStoragePlacement.SCOPE
                        or any(f is not None for f in (node.owned_storage, node.alias_binding, node.storage_borrow,
                                                      node.optional_layout, node.union_layout))):
                    _fail(owner, node, "owned tuple needs direct storage declaration")
                for member, value in zip(layout.elements, literal.elements):
                    if isinstance(member, THIROwnedRecord) and (
                            not isinstance(value, THIRCtorCall) or value.result_type != member.type
                            or value.form is not Form.STORAGE):
                        _fail(owner, node, "owned tuple member needs matching constructor")
    if isinstance(node, THIRSubscript) and node.tuple_index is not None:
        typ = unwrap_readonly(unwrap_ref_type(node.receiver.result_type))
        if (not isinstance(typ, TupleType) or type(node.tuple_index) is not int
                or not 0 <= node.tuple_index < len(typ.element_types)
                or not isinstance(node.index, THIRLiteral)
                or type(node.index.value) is not int or node.index.value != node.tuple_index):
            _fail(owner, node, "invalid normalized tuple index")
    if isinstance(node, (THIRVarDecl, THIRPtrLocalDecl)) and node.owned_storage is not None:
        fact = node.owned_storage
        typ = unwrap_readonly(unwrap_ref_type(node.resolved_type))
        if isinstance(typ, OptionalType):
            if (not isinstance(node, THIRPtrLocalDecl) or node.kind is not PtrSlotKind.OPT_RVALUE
                    or not isinstance(node.init, THIRCtorCall) or node.init.form is not Form.STORAGE
                    or node.init.result_type != fact.type
                    or node.optional_layout != THIROptionalLayout(fact)):
                _fail(owner, node, "owned optional storage disagrees with its payload")
            typ = unwrap_readonly(typ.inner)
        if (node.alias_binding is not None or node.init is None
                or typ != fact.type
                or type(fact.readonly) is not bool or node.is_const != fact.readonly):
            _fail(owner, node, "owned storage disagrees with its declaration")
    if isinstance(node, (THIRVarDecl, THIRPtrLocalDecl, THIRPtrLocalRebind, THIRAssign)):
        fact = node.alias_binding
        if fact is not None:
            source = node.init if isinstance(node, (THIRVarDecl, THIRPtrLocalDecl)) else node.value
            if isinstance(source, THIRFormConvert):
                if (source.form is not Form.BORROW or source.move
                        or source.materialize is not None or source.open_t_sink is not OpenTSink.STORAGE
                        or source.is_const != fact.reference.readonly
                        or unwrap_readonly(unwrap_ref_type(source.result_type)) != fact.reference.type):
                    _fail(owner, node, "alias binding has a non-borrow conversion")
                source = source.value
            name = source.name if isinstance(source, THIRName) else "self" if isinstance(source, THIRSelf) else None
            if (name is None or fact.source != name
                    or unwrap_readonly(unwrap_ref_type(source.result_type)) != fact.reference.type
                    or type(fact.reference.readonly) is not bool):
                _fail(owner, node, "alias binding disagrees with its source")
            if isinstance(node, (THIRVarDecl, THIRPtrLocalDecl)):
                if (unwrap_readonly(unwrap_ref_type(node.resolved_type)) != fact.reference.type
                        or node.is_const != fact.reference.readonly):
                    _fail(owner, node, "alias binding disagrees with its destination")
    if isinstance(node, (THIRVarDecl, THIRPtrLocalDecl, THIRAssign, THIRPtrLocalRebind)):
        fact = node.storage_borrow
        if fact is not None:
            if (not isinstance(fact, THIRBorrowedRecord) or type(fact.readonly) is not bool
                    or node.alias_binding is not None or getattr(node, "owned_storage", None) is not None):
                _fail(owner, node, "invalid storage borrow fact")
            source = node.init if isinstance(node, (THIRVarDecl, THIRPtrLocalDecl)) else node.value
            if isinstance(source, THIRFormConvert):
                if (source.form is not Form.BORROW or source.move or source.materialize is not None
                        or source.open_t_sink is not OpenTSink.STORAGE or source.is_const != fact.readonly
                        or unwrap_readonly(unwrap_ref_type(source.result_type)) != fact.type):
                    _fail(owner, node, "storage borrow has a non-borrow conversion")
                source = source.value
            if isinstance(source, THIRFieldAccess):
                valid = (source.field_identity is not None and source.form is Form.STORAGE
                         and unwrap_readonly(source.field_identity.type) == fact.type)
            elif isinstance(source, THIRSubscript):
                typ = unwrap_readonly(unwrap_ref_type(source.receiver.result_type))
                valid = (source.form is Form.BORROW and source.deref
                         and isinstance(source.receiver, THIRName) and isinstance(typ, TupleType)
                         and type(source.tuple_index) is int and 0 <= source.tuple_index < len(typ.element_types)
                         and unwrap_readonly(unwrap_ref_type(typ.element_types[source.tuple_index])) == fact.type)
            else:
                valid = False
            if not valid or unwrap_readonly(unwrap_ref_type(source.result_type)) != fact.type:
                _fail(owner, node, "storage borrow disagrees with its source")
            if isinstance(node, (THIRVarDecl, THIRPtrLocalDecl)):
                if (unwrap_readonly(unwrap_ref_type(node.resolved_type)) != fact.type
                        or node.is_const != fact.readonly):
                    _fail(owner, node, "storage borrow disagrees with its destination")
    if isinstance(node, THIRFieldAccess) and node.field_identity is not None:
        fact = node.field_identity
        direct = isinstance(node.receiver, (THIRName, THIRSelf)) or (
            isinstance(node.receiver, THIRFieldAccess) and node.receiver.field_identity is not None) or (
            isinstance(node.receiver, THIRSubscript) and (
                node.receiver.tuple_index is not None or holds_elements(node.receiver.receiver.result_type))) or (
            isinstance(node.receiver, THIRNarrowedRead) and node.receiver.union_extraction is not None) or (
            record_rvalue_storage(node.receiver) is not None and storage_leaf(fact.type) and not node.is_arrow)
        typ = unwrap_readonly(fact.type)
        # A container member is reached in place like a record member.
        record = (isinstance(typ, NominalType) and not is_inert_leaf(typ)
                  and (not typ.type_args or native_container_type(typ)) and not typ.is_protocol)
        receiver = unwrap_readonly(unwrap_ref_type(node.receiver.result_type))
        # An Optional record member is its own storage: read as its payload
        # record once narrowed (`narrowed_deref`), else whole. Without the
        # flag the payload type is accepted too, at any position: an assign
        # target inside a narrowed region carries it while it writes the
        # whole storage (BUGS.md#narrowed-optional-field-assign-target-type),
        # and MIR keys on the flag, never on that type.
        payload = optional_record_field(fact.type)
        result = unwrap_readonly(unwrap_ref_type(node.result_type))
        # A scalar leaf reads by value at its declared type (a readonly
        # leaf's read may drop the wrapper).
        scalar = payload is None and not record and storage_leaf(typ)
        # Any other member reads whole or narrowed, a narrowed deref reading
        # an Optional's payload; its form is the read type's own at the slot
        # (a `Literal` str member reads as a view).
        other = payload is None and not record and not scalar
        deref = not node.narrowed_deref or isinstance(typ, OptionalType) and result == unwrap_readonly(typ.inner)
        # The declaring owner: the receiver's record or one of its struct-base ancestors.
        if (not direct or not fact.name
                or receiver != fact.owner and fact.owner not in (modeled_ancestors(receiver) or ())
                or not _declared_member(fact)
                or (payload is not None and (node.form is not Form.STORAGE or result not in (
                    (payload,) if node.narrowed_deref else (typ, payload))))
                or (scalar and (node.form is not Form.VALUE or node.result_type != fact.type and not (
                    isinstance(fact.type, ReadonlyType) and node.result_type == typ)))
                or (other and (not deref or not _member_read(typ, result)))
                or (record and result != typ)):
            _fail(owner, node, "field identity disagrees with its access")
    if isinstance(node, (THIRFieldAccess, THIRMethodCall)):
        # A plain method's receiver read carries its own value-position
        # deref (`(*this)`), so the member reached THROUGH the pointer must
        # take the raw receiver -- `(*this)->x` is not valid C++. Keeping
        # this a structural rule is what stops the deref from drifting back
        # into a fact each consumer re-applies by hand.
        recv = node.receiver
        if (isinstance(recv, THIRSelf) and recv.deref
                and node.receiver_through_pointer):
            _fail(owner, node,
                  "dereferenced receiver behind an arrow member access")
    if isinstance(node, THIRCall):
        # Explicit template args ride only the plain / imported spellings: a
        # native or `cpp_template` callee spells its own arguments.
        if node.template_args_cpp and (node.native_name is not None
                                       or node.cpp_template is not None):
            _fail(owner, node,
                  "template_args_cpp combined with a native/template callee")
    if (isinstance(node, THIRFormConvert)
            and isinstance(unwrap_qualifiers(node.result_type), UnionType)
            and not unwrap_qualifiers(node.result_type).needs_wrapper()):
        # Every union-to-union form conversion is one THIRUnionConvert,
        # planned alternative by alternative (`convert._union_plan`); a
        # recursive alias's wrapper is one struct, lent by address.
        _fail(owner, node, "a union form conversion outside "
                           "THIRUnionConvert")
    if isinstance(node, THIRFormConvert):
        # `move` is part of the node's identity (its helper is a pure function of
        # family / form / is_const / move), so a same-form same-type convert that
        # carries a move is NOT a no-op -- it materializes `std::move(x)` (an
        # Own[T] param written into a `T` field is already STORAGE form, so the
        # move is the whole operation).
        cv = node.result_type
        cv = (unwrap_readonly(unwrap_ref_type(unwrap_send_sync(cv)))
              if cv is not None else None)
        # A plain-non-value BORROW convert is the `T&` -> reseatable `T*`
        # address-of lift, and BORROW spells BOTH of those for such a type,
        # so form + type cannot tell the two apart -- the same blind spot
        # the pointer-lifted field sink rule names. Its same-form same-type
        # shape is the lift doing its job, not a dead node.
        # An open `T`'s BORROW convert is its `val_or_ptr_t<T>` lift, the
        # same reference-to-pointer step at a reference instantiation.
        # A generic `T | None` storage read lifted into the trait form is the
        # same per instantiation: a copy, or the payload's address.
        ref_to_ptr_lift = ((node.form is Form.BORROW and cv is not None
                            and (is_plain_nonvalue(cv)
                                 or (isinstance(cv, TypeParamRef)
                                     and node.trait is not None)))
                           or node.trait is TraitAbi.OPT_VAL_OR_PTR)
        # An open-`T` hand-off at the same `T` (`param_pass<T>`), a last
        # use (`param_consume<T>`) or a fresh result (`fresh_return<T>`)
        # differs per instantiation, never a no-op.
        open_t_handoff = (node.open_t_sink in (OpenTSink.PASS,
                                               OpenTSink.FRESH_RETURN)
                          or node.open_t_last or node.open_slot_last
                          or node.open_t_handoff)
        if (node.form is node.value.form
                and node.result_type == node.value.result_type
                and not node.move and not ref_to_ptr_lift
                and not open_t_handoff):
            _fail(owner, node,
                  f"no-op form convert (form={node.form.name}, "
                  f"type={node.result_type})")
        if node.materialize:
            # The view->owned copy: only the view families own the render,
            # and a fresh buffer never moves.
            if not (cv is not None
                    and (is_str_type(cv) or is_string_type(cv)
                         or is_bytes_type(cv) or is_bytearray_type(cv))):
                _fail(owner, node,
                      f"materialize convert with non-view-family result "
                      f"{node.result_type}")
            if node.move:
                _fail(owner, node, "materialize convert carrying a move "
                                   "(a fresh buffer never moves)")
        if node.from_fresh and not (
                node.form is Form.BORROW
                and node.trait is TraitAbi.OPT_VAL_OR_PTR
                and isinstance(cv, OptionalType)
                and isinstance(unwrap_qualifiers(node.value.result_type),
                               OptionalType)):
            # The fresh lend takes an Optional into the generic `T | None`
            # trait form, nothing else.
            _fail(owner, node, "from_fresh convert outside a generic "
                               "optional's trait lend")
        if (cv is not None and is_bytearray_type(cv)
                and node.form is Form.STORAGE and node.materialize is None):
            # bytearray is the one view-family member whose (family, form)
            # pair does NOT determine the render (see the node docstring):
            # the meaning must be decided at lowering.
            _fail(owner, node,
                  "bytearray STORAGE convert without an explicit "
                  "materialize decision")
    elif isinstance(node, THIRUnionConvert):
        problem = _union_convert_problem(node)
        if problem is not None:
            _fail(owner, node, problem)
    elif isinstance(node, THIRCoerce):
        rt = node.result_type
        rt = (unwrap_readonly(unwrap_ref_type(unwrap_send_sync(rt)))
              if rt is not None else None)
        view_target = rt is not None and is_str_view_type(rt)
        # The ptr/span/slice coercion families produce VALUE results (`T*`,
        # std::span, Slice) whatever the inner's form; lowering tags VALUE.
        # An `into_any` coerce materializes a fresh `tpy::Any` VALUE cell via
        # make_any whatever the wrapped source's form (a STORAGE `std::monostate`
        # None, a VALUE literal), so it is form-producing like the ptr/span
        # families, not a form passthrough.
        value_target = rt is not None and (
            isinstance(rt, (PtrType, AnyType)) or is_span(rt)
            or is_slice_type(rt) or is_basic_slice_type(rt)
            # An `Optional[Span[...]]` slot coerce produces the same VALUE
            # result (`std::optional<span>` absorbs the as_span rvalue).
            or (isinstance(rt, OptionalType)
                and is_span(unwrap_readonly(rt.inner))))
        # The optional-borrow-tuple wrap (`std::optional<B>{<borrow rhs>}`)
        # materializes a STORAGE optional out of the borrow tuple -- form-
        # producing like the ptr/span families.
        opt_btuple_target = node.coercion_name == "opt_btuple_wrap"
        # A value converted to its union member's own type is a prvalue of
        # that type, whatever the source's form.
        member_cast = node.coercion_name == UNION_MEMBER_COERCION
        _check_union_member(owner, node)
        if node.form is not node.expr.form and not (
                (view_target and node.form is Form.BORROW)
                or (value_target and node.form is Form.VALUE)
                or (member_cast and node.form is Form.VALUE)
                or (opt_btuple_target and node.form is Form.STORAGE)):
            _fail(owner, node,
                  f"coerce form {node.form.name} != inner "
                  f"{node.expr.form.name} (non-view-target passthrough)")


def _check_union_member(owner: str, node: THIRCoerce) -> None:
    """A conversion of a non-union value into a union carries the member
    sema landed it in, one of the union's own -- except where the member is
    decided per instantiation (`landing_exempt`)."""
    members = union_members(node.result_type) if node.result_type is not None else None
    target = unwrap_readonly(node.result_type) if members is not None else None
    if isinstance(target, OptionalType):
        target = unwrap_readonly(target.inner)
    if members is None or not isinstance(target, UnionType) or target.needs_wrapper():
        # A recursive alias's wrapper converts the value itself.
        return
    under = node.uncoerced
    src = under.result_type
    bare_src = unwrap_readonly(src) if src is not None else None
    if bare_src is None or isinstance(bare_src, NoneType) or (
            union_members(bare_src) is not None
            and not under.spells_literal):
        return
    if node.member is None:
        if landing_exempt(node.result_type, src):
            return
        _fail(owner, node, "union conversion carries no landed member")
    if unwrap_readonly(node.member) not in {unwrap_readonly(m) for m in members}:
        _fail(owner, node, f"landed member {node.member} is not a member of "
                           f"{node.result_type}")


def _element_slots(node: THIRNode) -> 'list[tuple[THIRExpr, TpyType]]':
    """The (element, element type) pairs a container or tuple
    construction builds, read off its result type."""
    rt = node.result_type
    if rt is None:
        return []
    rt = unwrap_readonly(unwrap_ref_type(unwrap_send_sync(rt)))
    if isinstance(node, THIRTupleLiteral):
        if not isinstance(rt, TupleType):
            return []
        return list(zip(node.elements, rt.element_types))
    args = getattr(rt, "type_args", ())
    if not args or not isinstance(args[0], TpyType):
        return []
    pairs = [(el, args[0]) for el in node.elements]
    if node.values and len(args) > 1 and isinstance(args[1], TpyType):
        pairs += [(v, args[1]) for v in node.values]
    return pairs


def _check_landed_elements(owner: str, node: THIRNode) -> None:
    """Each element a container or tuple construction builds into a value
    union is the member sema landed it in: a conversion carrying it, or a
    value whose own type is a member."""
    if not isinstance(node, (THIRContainerLiteral, THIRTupleLiteral)):
        return
    for el, slot_t in _element_slots(node):
        members = union_members(slot_t)
        target = unwrap_readonly(slot_t)
        if isinstance(target, OptionalType):
            target = unwrap_readonly(target.inner)
        # A recursive alias's wrapper builds each element from the member
        # sema landed it in too; its self-reference names the alias only.
        wrapper = is_recursive_alias_value(target)
        if not wrapper and (members is None or not isinstance(target, UnionType)
                            or not target.is_value_type()):
            continue
        if isinstance(el, THIRCoerce) and el.member is not None:
            continue
        under = el.uncoerced
        src = under.result_type
        bare_src = unwrap_readonly(src) if src is not None else None
        if bare_src is None or isinstance(bare_src, (NoneType, AliasRef)) or (
                union_members(bare_src) is not None
                and not under.spells_literal):
            continue
        if wrapper and members is None:
            _fail(owner, el, f"element built into {slot_t} carries no landed "
                             f"member")
        if landing_exempt(slot_t, src):
            continue
        _fail(owner, el, f"element built into {slot_t} carries no landed "
                         f"member")


def _borrow_legal_return(rt) -> bool:
    if rt is None:
        return True
    t = unwrap_readonly(unwrap_ref_type(unwrap_send_sync(rt)))
    # `return name;` into a by-value RECORD or CONTAINER return (`Own[Box]` ->
    # `Box`, `Own[list[T]]` -> `std::vector<T>`; containers are plain
    # NominalTypes): C++ materializes the storage from the borrow source
    # (NRVO / implicit move / copy-construct) with no spelled convert -- the
    # borrow value is legal.
    if (isinstance(t, OwnType)
            and isinstance(unwrap_readonly(t.wrapped), NominalType)
            and not t.wrapped.is_value_type()):
        return True
    # `Own[T]` with T an open type param: the C++ argument above is the same
    # at every instantiation (`val_or_cref_t<T>` -> `T` is the same NRVO /
    # implicit-move materialization), but a TypeParamRef is not a
    # NominalType, so without this row the walk would reject a legal return.
    if (isinstance(t, OwnType)
            and isinstance(unwrap_readonly(t.wrapped), TypeParamRef)):
        return True
    # `return name;` / a slice rvalue into a by-value `Own[A | B]` variant
    # return (`std::variant<...>`): the variant's converting ctor
    # materializes from the borrow source (implicit move for a returned
    # local under P1825), no spelled convert -- the return arm gates the
    # admitted source shapes.
    if (isinstance(t, OwnType)
            and isinstance(unwrap_readonly(t.wrapped), UnionType)):
        return True
    if not t.is_value_type():
        return True
    if generic_opt_trait_type(t) is not None:
        # The instantiation picks the trait form: a borrow lift is its
        # pointer at a reference `T`, its value at any other.
        return True
    if isinstance(t, TupleType) and t.has_pointer_or_proxy_element():
        return True
    # A REFERENCE-element tuple return (`std::tuple<Tree&, int32_t>` -- a
    # wrapper element with no Own marker): the slot itself is the borrow
    # form, so a BORROW value is exactly right (ret.wrapper_ref_tuple).
    if isinstance(t, TupleType) and t.has_ref_elements():
        return True
    if isinstance(t, OptionalType) and not t.uses_pointer_repr():
        # A VIEW-inner value optional (`std::optional<std::string_view>`):
        # the view converts into the optional implicitly, exactly as it does
        # into the bare view slot below -- no spelled convert to miss.
        inner = unwrap_readonly(t.inner)
        if is_str_view_type(inner) or is_bytes_view_type(inner):
            return True
        # A nullable tuple return holds the tuple's return layout
        # (`std::optional<std::tuple<Box*, int32_t>>`), so a borrow-form
        # value of it is the slot's own form.
        if isinstance(inner, TupleType) and inner.has_pointer_repr_element():
            return True
    return is_str_view_type(t) or is_bytes_view_type(t)


def _pointer_lifted_storage(t) -> bool:
    """A storage slot whose borrow form is a POINTER shape with no implicit
    C++ conversion back: `optional<T>` (vs `T*`), value-variant (vs pointer
    variant), storage tuple (vs pointer tuple, an open-T one's
    `val_or_ptr_t<T>` included). A BORROW value at such a slot
    is a form lie -- the convert must have wrapped it."""
    if t is None:
        return False
    t = unwrap_readonly(unwrap_ref_type(unwrap_send_sync(t)))
    if pointer_repr_optional(t) is not None:
        return True
    if union_borrow_form(t) is not None:
        return True
    return isinstance(t, TupleType) and t.has_pointer_or_proxy_element()


def _value_record_borrow(v: THIRExpr) -> bool:
    """A BORROW whose own type is a VALUE record, so its render is a `T&` /
    `const T&` lvalue (`ps[i]`, an lvalue ternary, a `T&`-returning call).

    Such a value materializes into any slot that accepts a `T` -- the return
    object copy-constructs from the reference with no spelled convert, exactly
    as the non-value `Own[record]` row of `_borrow_legal_return` argues. That
    row keys on the return TYPE alone, which cannot see this: a value record
    returned by value is spelled `-> T`, so every borrow source at it reads as
    a form lie. The pointer-lifted shapes a BORROW genuinely could not
    initialize from are other types (Optional / variant / tuple), never a
    plain record."""
    t = unwrap_readonly(unwrap_ref_type(unwrap_send_sync(v.result_type)))
    return (isinstance(t, NominalType) and t.is_value_type()
            and t.is_user_record)


def _check_stmt(owner: str, stmt: THIRNode, return_type) -> None:
    if isinstance(stmt, THIRAssign):
        if (isinstance(stmt.target, THIRFieldAccess)
                and stmt.value.form is Form.BORROW
                and _pointer_lifted_storage(stmt.target.result_type)):
            _fail(owner, stmt,
                  "BORROW value at a pointer-lifted field-write sink "
                  "(missing a borrow->storage convert)")
    elif isinstance(stmt, THIRReturn):
        if (stmt.value is not None and stmt.value.form is Form.BORROW
                and not _borrow_legal_return(return_type)
                and not _value_record_borrow(stmt.value)):
            _fail(owner, stmt,
                  f"BORROW return value for value-typed return {return_type}")


def _check_held_init(owner: str, temp: THIRArgTemp) -> None:
    """What an argument temp holds -- hoisted before its statement, or in a
    frame holder -- is decided by the keep plan: it is a frame holder
    exactly where the plan keeps it on the frame (`SeatLifetime`), a
    temporary inside it is one the plan left to its full expression, and
    the held value is neither the address of such a temporary nor a borrow
    out of a fresh object built inside it (a field or method of a
    construction or of a call's fresh result), which would dangle once
    that expression ends. The one exception is a held operand
    (`THIRArgTemp.held`, master's `auto&& t = X;`) over a fresh object
    whose value may leave the function (`may_leave_function`): the
    operand rule leaves that object inline rather than seat it, read as
    master reads it, dangling as there
    (BUGS.md#held-operand-nested-unwrap-eager), a lifetime fact MIR is to
    warn on, not a malformed tree."""
    if temp.lifetime is SeatLifetime.FRAME and temp.frame_holder is None:
        _fail(owner, temp, "a temporary the keep plan keeps on the frame "
                           "declared before its statement instead")
    if (temp.frame_holder is not None and temp.lifetime is not None
            and temp.lifetime is not SeatLifetime.FRAME):
        _fail(owner, temp, "a frame holder for a temporary the keep plan "
                           "does not keep on the frame")
    stack = [temp.init]
    while stack:
        n = stack.pop()
        if isinstance(n, THIRArgTemp):
            # A seat of its own, checked where it is walked.
            continue
        if (isinstance(n, THIRInlineTemp)
                and n.lifetime is not SeatLifetime.FULL_EXPRESSION):
            _fail(owner, n, "a temporary inside a held argument the keep "
                            "plan did not leave to its full expression")
        stack.extend(iter_children(n))
    held = temp.init
    while isinstance(held, THIRCoerce) and held.form is held.expr.form:
        held = held.expr
    if isinstance(held, THIRInlineTemp) and held.addr_of:
        _fail(owner, held, "a held argument is the address of a temporary "
                           "of its full expression")
    if (temp.form is Form.BORROW
            and isinstance(held, (THIRFieldAccess, THIRMethodCall))
            and held.form is Form.BORROW):
        root = held.receiver
        while isinstance(root, THIRFieldAccess):
            root = root.receiver
        if ((isinstance(root, THIRCtorCall) or (
                isinstance(root, THIRCall) and root.form is Form.STORAGE))
                and not (temp.held and may_leave_function(root))):
            _fail(owner, held, "a held argument borrows a fresh object "
                               "built inside it")


def _walk_arg_list(owner: str, args: 'Sequence[THIRExpr]',
                   return_type=None, *,
                   argtemp_ok: bool = False,
                   eager_only: bool = False) -> None:
    """Walk one call-shaped argument list -- the call/ctor/method args, a
    raise's ctor args, an await emplace's args.

    All three are the same position: a temp there flushes at the enclosing
    statement iff that statement is a flush point, and a temp's own SOURCE
    ctor flushes its nested temps at the SAME point (`describe(Canvas(
    Circle(5)))` -- __tmp_1 innermost-first, then __tmp_2), so the right
    propagates through call-arg nesting."""
    for a in args:
        if isinstance(a, THIRArgTemp):
            # A frame holder is filled in place: it needs no flush point.
            if not argtemp_ok and a.frame_holder is None:
                _fail(owner, a, "THIRArgTemp under a non-flushable "
                                "statement position")
            if eager_only and a.movable is None:
                _fail(owner, a, "unaudited THIRArgTemp under "
                                "a conditional operand")
            _check_held_init(owner, a)
            _walk(owner, a.init, return_type, argtemp_ok=argtemp_ok,
                  eager_only=eager_only)
        elif isinstance(a, THIRBorrowTupleLiteral):
            # A borrow tuple AT an argument position is built in place there,
            # so an element hoisted for a frame-capturing callee (`&(__tmp_N)`)
            # flushes exactly as a direct argument's temp does.
            _check_node(owner, a)
            _walk_arg_list(owner, a.elements, return_type,
                           argtemp_ok=argtemp_ok, eager_only=eager_only)
        else:
            _walk(owner, a, return_type, argtemp_ok=argtemp_ok,
                  eager_only=eager_only)


# The wrappers this walk treats as pass-through for flushability -- the ONE
# place that says "transparent": a coerce, a form conversion and a
# pointer-variant lift are pure inline wraps around their source
# (`::tpy::as_mut_span({0})`, `::tpy::union_convert<..>({0})`,
# `V{&({0})}`) and an error-return unwrap only composes the `({ ... })`
# render around its call. None moves where an inner temp's decl lands, so a
# temp reached through one keeps the flush right (and the
# conditional-operand rule) of the position the wrapper sits in. All reach
# their child through the generic tail, which reads this tuple.
_TRANSPARENT_WRAPPERS = (THIRCoerce, THIRErrorReturnUnwrap, *FORM_CONVERSIONS,
                         THIRUnionArgLift)


def _walk_held(owner: str, held: 'Sequence[THIRArgTemp]',
               return_type=None) -> None:
    """The temps a statement holds (`THIRExprStmt.held`): each an argument
    temp its expression reads by name, declared at the statement's flush
    point."""
    for temp in held:
        if not isinstance(temp, THIRArgTemp) or temp.read_id is None:
            _fail(owner, temp, "a held value that is no named argument temp")
    _walk_arg_list(owner, held, return_type, argtemp_ok=True)


def _walk_receiver(owner: str, recv: THIRNode, return_type=None, *,
                   argtemp_ok: bool, eager_only: bool) -> None:
    """A method call's receiver, or a field, element or slice read's
    object. A call-shaped receiver's arg temps flush at the same statement
    (allow_temps rides into receivers at lowering). The receiver itself may
    BE a temp -- the generator-factory ctor-rvalue lift (`Counter __tmp_N = Counter(..);` + `__tmp_N.each()`),
    a fresh receiver its statement keeps -- flushed at that statement."""
    if isinstance(recv, THIRArgTemp):
        if not argtemp_ok and recv.frame_holder is None:
            _fail(owner, recv, "receiver THIRArgTemp under a non-flushable "
                               "statement position")
        if eager_only and recv.movable is None:
            _fail(owner, recv, "unaudited THIRArgTemp receiver under "
                               "a conditional operand")
        _check_held_init(owner, recv)
        _walk(owner, recv.init, return_type, argtemp_ok=argtemp_ok,
              eager_only=eager_only)
    else:
        _walk(owner, recv, return_type, argtemp_ok=argtemp_ok,
              eager_only=eager_only)


def _walk(owner: str, node: THIRNode, return_type=None, *,
          argtemp_ok: bool = False, eager_only: bool = False,
          via_transparent: bool = False, held_fill: object = None) -> None:
    """`argtemp_ok` marks the value expression of a flushable statement
    (expr stmt / var-decl init / assign value / return value / print arg /
    tuple-unpack source) -- the only
    region where a THIRArgTemp may appear, and there only under call-arg
    nesting (the flush right rides through call-shaped args / receivers /
    operands). If, while and assert CONDITIONS and match guards are also
    flushable: the emit places their temps (pre-`if` flush, the nested-elif
    block, the restructured `while (true)` loop head -- never a pre-loop
    stale snapshot -- before the assert's or the guard's test), and so are
    for-loop sources and range bounds. Anywhere else (a MIL cell) a temp has
    no flush point at all, so reaching one is a lowering bug.

    `eager_only` marks a CONDITIONAL operand position (a ternary arm, a
    logical RHS): only an AUDITED temp -- one whose creator recorded the
    movable fact -- is legal there, since the emit's conditional region
    banks it or, where the payload cannot move, knowingly keeps it eager
    under sema's warning. An UNAUDITED temp never decided that, so
    reaching one here is a lowering bug.

    `held_fill`: a value select's held left operand, which its truth test
    evaluates where the test reads it (`THIRValueSelect.truth`)."""
    _check_node(owner, node)
    _check_stmt(owner, node, return_type)
    if isinstance(node, THIRArgTemp):
        # Reached through a transparent wrapper the temp keeps the arg-list
        # rules, since the wrapper only re-renders it in place; anywhere else
        # a temp outside a call-arg position has no flush point at all.
        if (not (via_transparent and argtemp_ok) and node is not held_fill
                and node.frame_holder is None):
            _fail(owner, node, "THIRArgTemp outside a call arg position")
        if eager_only and node.movable is None:
            _fail(owner, node, "unaudited THIRArgTemp under "
                               "a conditional operand")
        _check_held_init(owner, node)
        _walk(owner, node.init, return_type, argtemp_ok=argtemp_ok,
              eager_only=eager_only)
        return
    if isinstance(node, THIRVarargPack):
        # A `*args` pack is built at its call's position: an element it
        # points at is an argument temp flushed as the call's own are.
        _check_node(owner, node)
        if node.array is not None:
            _walk_arg_list(owner, [node.array], return_type,
                           argtemp_ok=argtemp_ok, eager_only=eager_only)
        if node.star_source is not None:
            _walk(owner, node.star_source, return_type, argtemp_ok=argtemp_ok,
                  eager_only=eager_only)
        return
    if isinstance(node, THIRVarargArray):
        _check_node(owner, node)
        _walk_arg_list(owner, node.elements, return_type,
                       argtemp_ok=argtemp_ok, eager_only=eager_only)
        return
    if isinstance(node, (THIRCall, THIRMethodCall, THIRCtorCall)):
        # A ctor call carries a temp only for its mutated-ref-slot record
        # rvalue (the ctor_mutated arm); const-slot rvalues inline temp-free.
        if isinstance(node, THIRMethodCall):
            _walk_receiver(owner, node.receiver, return_type,
                           argtemp_ok=argtemp_ok, eager_only=eager_only)
        _walk_arg_list(owner, node.args, return_type, argtemp_ok=argtemp_ok,
                       eager_only=eager_only)
        return
    if isinstance(node, THIRSubscript) and (
            node.record_getitem or node.bound_getitem is not None):
        # A subscript is the `__getitem__` call it renders (the record's
        # operator or the stamped variant's binding): its key is that
        # call's argument, its object the receiver.
        _walk_receiver(owner, node.receiver, return_type,
                       argtemp_ok=argtemp_ok, eager_only=eager_only)
        _walk_arg_list(owner, [node.index], return_type,
                       argtemp_ok=argtemp_ok, eager_only=eager_only)
        return
    if (isinstance(node, (THIRFieldAccess, THIRSubscript, THIRStrSlice))
            and isinstance(node.receiver, THIRArgTemp)):
        _walk_receiver(owner, node.receiver, return_type,
                       argtemp_ok=argtemp_ok, eager_only=eager_only)
        for child in iter_children(node):
            if child is not node.receiver:
                _walk(owner, child, return_type, argtemp_ok=argtemp_ok,
                      eager_only=eager_only)
        return
    if isinstance(node, (THIRErrorReturnBind, THIRErrorReturnDiscard)):
        # Statement-level unwrap blocks: the call renders and its temps
        # flush before the block line (the statement has one flush point), so
        # the call is a flushable value position.
        _walk(owner, node.call, return_type, argtemp_ok=True)
        return
    if isinstance(node, THIRExprStmt):
        _walk_held(owner, node.held, return_type)
        _walk(owner, node.expr, return_type, argtemp_ok=True)
        return
    if isinstance(node, THIRDelItem):
        # Each target's call is its own line, its temps flushed before it.
        for call in node.calls:
            _walk(owner, call, return_type, argtemp_ok=True)
        return
    if isinstance(node, THIRTupleUnpack):
        # Every holder form that renders an expression source flushes its
        # temps before the `__tup_N` line, so the source is a flushable
        # value position; each per-target write is a statement of its own.
        if node.holder is not None:
            _walk(owner, node.holder, return_type, argtemp_ok=True)
        for write in node.writes:
            _walk(owner, write, return_type)
        if node.source_expr is not None:
            _walk(owner, node.source_expr, return_type, argtemp_ok=True)
        return
    if isinstance(node, (THIRIf, THIRWhile, THIRAssert)):
        # Conditions are flushable: _emit_if flushes before the `if (` /
        # inside the nested-elif block, _emit_while restructures the loop
        # head (`while (true) { <temps> if (!cond) break;`), an assert
        # flushes before its test.
        _walk(owner, node.condition, return_type, argtemp_ok=True)
        for child in iter_children(node):
            if child is not node.condition:
                _walk(owner, child, return_type)
        return
    if isinstance(node, (THIRForEach, THIRForIterProto, THIRForRange)):
        # A for-each / iterator-protocol source flushes its temps right
        # before its one capture line (inside the rvalue brace scope for the
        # protocol loop), and each range bound right before its own
        # `__start_N` / `__stop_N` / `__step_N` capture, so every loop source
        # is a flushable value position -- a comprehension's first loop's
        # too: its temps flush in the comprehension's block.
        sources = _loop_sources(node)
        for child in sources:
            _walk(owner, child, return_type, argtemp_ok=True)
        for child in iter_children(node):
            if not any(child is c for c in sources):
                _walk(owner, child, return_type)
        return
    if isinstance(node, THIRPrint):
        # A print statement is a flush position (arg temps
        # hoist before the `std::cout` chain).
        for a in node.args:
            _walk(owner, a.expr, return_type, argtemp_ok=True)
        # sep=/end=/file= are call arguments too, so their temps take the
        # same flush right.
        _walk_arg_list(owner,
                       [x for x in (node.sep_expr, node.end_expr,
                                    node.sink_expr) if x is not None],
                       return_type, argtemp_ok=True)
        return
    if isinstance(node, (THIRVarDecl, THIRPtrLocalDecl)):
        # Both decl flavors are flush positions: a slot init's arg temps
        # hoist BEFORE the decl / `__slot_N` line.
        if node.init is not None:
            _walk(owner, node.init, return_type, argtemp_ok=True)
        return
    if isinstance(node, THIRAssign):
        # The receiver eval is lowered with the default (temp-free) use, so
        # no argtemp exemption -- a temp reaching it is a lowering bug.
        if node.recv_eval is not None:
            _walk(owner, node.recv_eval, return_type)
        _walk_held(owner, node.held, return_type)
        # The borrow-tuple reseat renders only under its optional spelling.
        if (node.btuple_lent is None) != (node.btuple_opt_cpp is None):
            _fail(owner, node, "borrow-tuple reseat without its optional spelling")
        _walk(owner, node.target, return_type)
        _walk(owner, node.value, return_type, argtemp_ok=True)
        return
    if isinstance(node, THIRPtrLocalRebind):
        # A flushing reseat kind makes the value a flushable position like
        # THIRAssign's; the rest keep the default.
        if node.value is not None:
            _walk(owner, node.value, return_type,
                  argtemp_ok=node.kind in FLUSHING_REBIND_KINDS)
        return
    if isinstance(node, THIRSetItem):
        # The value AND the target's INDEX are flushable positions: the
        # write sits at a statement, so an index-call's arg temps hoist
        # before the setitem line exactly like the value's (threaded via
        # the setitem arm's allow_temps target use). The RECEIVER stays
        # temp-free -- the lowering never
        # forwards flushability there, so a temp reaching it is a
        # lowering bug (the THIRAssign discipline).
        _walk_held(owner, node.held, return_type)
        if isinstance(node.target, THIRSubscript):
            _walk(owner, node.target.receiver, return_type)
            _walk(owner, node.target.index, return_type, argtemp_ok=True)
        else:
            _walk(owner, node.target, return_type)
        _walk(owner, node.value, return_type, argtemp_ok=True)
        return
    if isinstance(node, THIRSliceAssign):
        # Same flush semantics as a subscript write: the RHS is a flushable
        # position; the receiver and slice bounds never carry temps.
        _walk(owner, node.receiver, return_type)
        for b in (node.lower, node.upper, node.step):
            if b is not None:
                _walk(owner, b, return_type)
        _walk(owner, node.value, return_type, argtemp_ok=True)
        return
    if isinstance(node, THIRFrameSlotWrite):
        # `name.emplace(value);` -- a statement, so the value's arg temps
        # hoist before the emplace line exactly like a THIRAssign value.
        _walk(owner, node.value, return_type, argtemp_ok=True)
        return
    if isinstance(node, THIRReturn):
        if node.value is not None:
            _walk(owner, node.value, return_type, argtemp_ok=True)
        return
    if isinstance(node, THIRNestedDef):
        # Its returns are the nested def's, not the enclosing body's; the
        # node does not carry that return type, so they go unchecked, as a
        # lambda body's do.
        scope = _OPT_TRAIT_SCOPE.set(node.def_line)
        try:
            for child in node.body:
                _walk(owner, child, None)
        finally:
            _OPT_TRAIT_SCOPE.reset(scope)
        return
    if isinstance(node, THIRResumableReturn):
        _walk_resumable_return(owner, node)
        return
    if isinstance(node, THIRFinallyDeferredReturn):
        # A tuple part evaluated before the chain is its own declaration
        # line, which the sync emit flushes its temps ahead of.
        if node.capture is not None:
            _walk(owner, node.capture, return_type)
        if node.materialize is not None:
            _walk(owner, node.materialize, return_type)
        for part in _deferred_leaf_parts(node.tuple_parts):
            _walk(owner, part.expr, return_type,
                  argtemp_ok=part.kind is DeferredPartKind.TEMP)
        return
    if isinstance(node, THIRRaise):
        # The raised object's temps flush before the raising line, so it is
        # a flush position exactly like a return value; the object held
        # ahead of the cause flushes before the cause's line.
        _walk_held(owner, node.held, return_type)
        if node.cause is not None:
            _walk(owner, node.cause, return_type)
        if node.raise_expr is not None:
            _walk(owner, node.raise_expr, return_type, argtemp_ok=True)
        return
    if isinstance(node, THIRWith):
        # A manager's temps flush before its `__ctx_N` line (a fresh
        # argument of the head lives for the whole statement).
        managers = [item.ctx_expr for item in node.items]
        for child in iter_children(node):
            _walk(owner, child, return_type,
                  argtemp_ok=any(child is m for m in managers))
        return
    if isinstance(node, THIRMatch):
        # The subject's temps flush before its bind line, a guard's before
        # the test reading it (`_match_guard`).
        flushed = [node.subject, *(e.guard for e in _match_entries(node))]
        for child in iter_children(node):
            _walk(owner, child, return_type,
                  argtemp_ok=any(child is f for f in flushed))
        return
    if isinstance(node, THIRCompInsert):
        # The insert flushes its operands' temps right above itself.
        for child in (node.element, node.key, node.value):
            if child is not None:
                _walk(owner, child, return_type, argtemp_ok=True)
        return
    own_flush = own_flush_children(node)
    if own_flush:
        # A child that flushes its own temps (a comprehension's body
        # statements, an Array comprehension's element and head, a lambda's
        # body) is a flushable position wherever the node sits; the others
        # -- an Array source's source, the range bounds -- keep the
        # enclosing right.
        for child in own_flush:
            _walk(owner, child, return_type, argtemp_ok=True)
        for child in iter_children(node):
            if not any(child is c for c in own_flush):
                _walk(owner, child, return_type, argtemp_ok=argtemp_ok,
                      eager_only=eager_only)
        return
    if isinstance(node, THIRIfExpr):
        # Ternary ARMS evaluate lazily: only a NON-DEFERRING temp may hoist
        # there, hoisted eagerly at the statement; a deferring temp would
        # need a conditional-region render THIR does not carry. The
        # CONDITION evaluates exactly once unconditionally, so it inherits
        # the enclosing flush right (`Gate __tmp_1 = Gate(true);` hoists
        # before `((check(__tmp_1)) ? (1) : (0))`).
        for child in iter_children(node):
            if child is node.cond:
                _walk(owner, child, return_type, argtemp_ok=argtemp_ok,
                      eager_only=eager_only, held_fill=held_fill)
            else:
                _walk(owner, child, return_type, argtemp_ok=argtemp_ok,
                      eager_only=True, held_fill=held_fill)
        return
    if isinstance(node, THIRTupleLiteral) and node.bound is not None:
        _check_lambda_bound(owner, node)
    if isinstance(node, THIRValueSelect):
        # Value-position `and`/`or`: the RHS sits in the ternary branch the
        # emit renders, so it is the same conditional-operand position as a
        # logical THIRBinOp's right (which lowering grants cond_eager from
        # the same site). The LHS evaluates once, unconditionally.
        # A held LHS is the argument temp it is read from, declared
        # wherever the lowering found a statement (`_hoisted`).
        for child in iter_children(node):
            if child is node.lhs and node.truth is not None:
                # The test evaluates it (`truth`).
                continue
            held = node.lhs_held is not None and child is node.lhs
            _walk(owner, child, return_type, argtemp_ok=argtemp_ok or held,
                  eager_only=(True if child is node.rhs else eager_only),
                  via_transparent=held,
                  held_fill=(node.lhs if child is node.truth
                             and node.lhs_held is not None else held_fill))
        return
    if isinstance(node, THIRHold):
        # The emitter shares one pair of braces between a hold and the hold
        # that is its body, which runs right after it; so both walk at the
        # hold's own position, and a hold whose init must stay behind a
        # guard can sit only under that guard (a short-circuit operand, a
        # ternary arm), never as another hold's body.
        _walk(owner, node.init, return_type, argtemp_ok=argtemp_ok,
              eager_only=eager_only, held_fill=held_fill)
        _walk(owner, node.body, return_type, argtemp_ok=argtemp_ok,
              eager_only=eager_only, held_fill=held_fill)
        return
    if (isinstance(node, THIRBinOp) and node.resolved is None
            and node.op in ("&&", "||")):
        # Short-circuit RHS: the conditional-operand rule (audited temps
        # bank into the emit region, unaudited ones are a
        # lowering bug). The LHS always evaluates: it keeps the plain
        # inherited right (its temp hoists at the statement or banks into
        # an enclosing region).
        for child in iter_children(node):
            _walk(owner, child, return_type, argtemp_ok=argtemp_ok,
                  eager_only=(True if child is node.right else eager_only),
                  held_fill=held_fill)
        return
    # The flush right propagates through EXPRESSION nesting (binop operands,
    # coerce wraps, ...): every sub-position of a flushable value expression
    # flushes at the same statement. Statement nodes reset it
    # -- each statement handler above grants the right per position.
    for child in iter_children(node):
        _walk(owner, child, return_type,
              argtemp_ok=argtemp_ok and isinstance(node, THIRExpr),
              eager_only=eager_only and isinstance(node, THIRExpr),
              held_fill=held_fill,
              via_transparent=(isinstance(node, _TRANSPARENT_WRAPPERS)
                               # A tuple's borrow form re-renders the
                               # tuple it binds in place.
                               or isinstance(node, THIRTupleLiteral)
                               and child is node.bound))


def _walk_resumable_return(owner: str, ret: THIRResumableReturn) -> None:
    """A routed resumable body's return, a terminator's or one nested in
    a leaf: the scaffolding flushes the value's temporaries once, ahead of
    the line that renders it, where its payload slot hosts any
    (`hosts_temps`); a deferred tuple part evaluated before the chain is
    one of those lines, as in the sync deferred return."""
    if ret.value is not None:
        _walk(owner, ret.value, argtemp_ok=ret.hosts_temps)
    if ret.deferred is not None:
        if ret.deferred.capture is not None:
            _walk(owner, ret.deferred.capture)
        if ret.deferred.materialize is not None:
            _walk(owner, ret.deferred.materialize)
        for part in _deferred_leaf_parts(ret.deferred.tuple_parts):
            _walk(owner, part.expr,
                  argtemp_ok=(ret.hosts_temps
                              and part.kind is DeferredPartKind.TEMP))


def _check_param(owner: str, param: THIRParam) -> None:
    """The storage facts of one function or constructor parameter: each
    agrees with the parameter's type, and at most one describes it."""
    if param.tuple_layout is not None:
        if any(f is not None for f in (param.borrowed_record, param.optional_layout, param.union_layout)):
            _fail(owner, param, "conflicting parameter facts")
        _check_tuple(owner, param, param.tuple_layout, param.type)
    if param.union_layout is not None:
        _check_union(owner, param, param.union_layout, param.type)
    if param.optional_layout is not None:
        _check_optional(owner, param, param.optional_layout, param.type)
    fact = param.borrowed_record
    if fact is not None and (
            unwrap_readonly(unwrap_ref_type(param.type)) != fact.type
            or type(fact.readonly) is not bool):
        _fail(owner, param, "borrowed record fact disagrees with parameter")


def validate_function(fn: THIRFunction, *, lowered: bool = False,
                      declared: DeclaredContract | None = None,
                      published: DeclaredContract | None = None,
                      callee_declaration: CalleeDeclaration | None
                      = None) -> None:
    """`lowered`: the lowering built `fn`, so every binding-emitting node
    carries its record (`_LOWERED`). `declared`: the body's contract as its
    declaration states it; `published`: the one its signature publishes,
    when that is another callable's (an access twin's const clone).
    `callee_declaration` resolves the contract a resolved callee names."""
    token = _LOWERED.set(lowered)
    slots = _OPT_TRAIT_SLOTS.set(fn.opt_trait_slots)
    callees = _CALLEE_DECLARATION.set(callee_declaration)
    try:
        if generic_opt_trait_type(fn.return_type) is not None:
            _opt_trait_fed(fn.name, fn, None, None, "result")
        _validate_function(fn, declared, published)
    finally:
        _CALLEE_DECLARATION.reset(callees)
        _OPT_TRAIT_SLOTS.reset(slots)
        _LOWERED.reset(token)


def _check_signature(fn: THIRFunction, signature: THIRCallableSignature, what: str) -> None:
    """A contract `fn` binds is its own parameters (the receiver first) and
    result, at the passings its parameters bind."""
    params = effective_params(fn)
    # The access twin binds a mutable receiver where the callable it
    # publishes binds a const one; every other parameter is the same.
    skip = 1 if fn.access_twin else 0
    if (fn.receiver is not None and (
                signature.passings is None or signature.param_types[:1] != (fn.receiver.type,)
                or not fn.access_twin and signature.passings[0] is not params[0].passing)
            or tuple(declared_param_type(p.type) for p in params)
            != tuple(declared_param_type(t) for t in signature.param_types)
            or signature.return_type not in (
                fn.return_type, receiver_neutral_return(
                    fn.return_type, signature.result_follows_receiver))
            or (signature.passings is not None and all(p.passing is not None for p in params)
                and signature.passings[skip:] != tuple(p.passing for p in params)[skip:])):
        _fail(fn.name, fn, f"{what} disagrees with definition")


def _validate_function(fn: THIRFunction, declared: DeclaredContract | None = None,
                       published: DeclaredContract | None = None) -> None:
    if fn.receiver is not None:
        fact = fn.receiver
        if (not isinstance(fact, THIRBorrowedRecord) or not isinstance(fact.type, NominalType)
                or fact.type.qualified_name() is None or is_inert_leaf(fact.type)
                or fact.type.type_args or fact.type.is_protocol or type(fact.readonly) is not bool
                or any(p.name == "self" for p in fn.params)):
            _fail(fn.name, fn, "invalid receiver fact")
    for param in fn.params:
        _check_param(fn.name, param)
    callee = fn.resolved_callee
    if callee is not None:
        _check_callee(fn.name, fn, callee)
        owner = callee.identity.owner
        if ((owner is None) != (fn.receiver is None)
                or fn.receiver is not None and owner != fn.receiver.type.qualified_name()
                or fn.error_return_cpp is not None
                or fn.name != callee.identity.name):
            _fail(fn.name, fn, "resolved callee disagrees with definition")
        _check_signature(fn, callee.signature, "resolved callee")
    # A lowered body lowers under its signature; with a resolved callee it
    # publishes that very object, which the storage facts bind by identity.
    # A body rebuilt by hand from a lowered one may leave it stale.
    if _LOWERED.get():
        if fn.signature is None or _signature_problem(fn.signature):
            _fail(fn.name, fn, "lowered body without a valid signature")
        if callee is not None and callee.signature is not fn.signature:
            _fail(fn.name, fn, "resolved callee is not the body's signature")
        _check_signature(fn, fn.signature, "signature")
        if declared is not None:
            _check_declared_params(fn.name, fn, fn.params, declared.params, "body")
            _check_published(fn.name, fn, fn.signature, published or declared,
                             receiver=fn.receiver is not None)
    if type(fn.access_twin) is not bool or fn.access_twin and (
            fn.resolved_callee is None or not fn.resolved_callee.signature.result_follows_receiver
            or fn.receiver is None or fn.receiver.readonly):
        _fail(fn.name, fn, "access twin needs a mutable receiver and a follows-receiver callee")
    for stmt in fn.body:
        _walk(fn.name, stmt, fn.return_type)
    _check_hold_scopes(fn.name, fn.body)


def _lent_children(n: THIRNode) -> 'Iterator[THIRNode]':
    """`iter_children` plus the expression of a `THIRLent` field (a loop's
    hoisted step), which is no THIRNode itself. `iter_children` does not
    step into it: that would change what every THIR walker sees, most of
    them in the lowering's decisions."""
    yield from iter_children(n)
    for f in dc_fields(n):
        v = getattr(n, f.name)
        if isinstance(v, THIRLent):
            yield v.lent


def _check_hold_scopes(owner: str, roots: 'Sequence[THIRNode]') -> None:
    """Every read of a hold's binding sits in that hold's body (or in the
    operand of a hold flattened into its braces, which is its body): the
    binding is a C++ local whose braces close with the hold, so a read in
    a sibling operand names nothing."""
    held: set[int] = set()

    def collect(n: THIRNode) -> None:
        if isinstance(n, THIRHold) and n.read_id is not None:
            held.add(n.read_id)
        for c in _lent_children(n):
            collect(c)

    def walk(n: THIRNode, scope: frozenset[int]) -> None:
        if (isinstance(n, THIRTempRead) and n.read_id in held
                and n.read_id not in scope):
            _fail(owner, n, "a hold's read escapes its body")
        if isinstance(n, THIRHold):
            walk(n.init, scope)
            walk(n.body, scope if n.read_id is None
                 else scope | {n.read_id})
            return
        for c in _lent_children(n):
            walk(c, scope)
    for root in roots:
        collect(root)
    if held:
        for root in roots:
            walk(root, frozenset())


def _match_entries(node: THIRMatch) -> 'tuple[THIRMatchArmEntry, ...]':
    """Every case entry of `node`, its str dispatch's guarded and trailing
    ones included."""
    return (*(e for arm in node.arms for e in arm.entries),
            *node.str_guarded, *node.str_trailing)


def _loop_sources(node: 'THIRForEach | THIRForIterProto | THIRForRange'
                  ) -> 'tuple[THIRNode, ...]':
    if isinstance(node, THIRForRange):
        return tuple(c for c in (node.start, node.stop, node.step)
                     if c is not None)
    return (node.iterable,)


def _check_lambda_bound(owner: str, node: THIRTupleLiteral) -> None:
    """A tuple whose source its own lambda binds (`bound`): the body --
    the literal's elements -- reads that parameter alone, through element
    reads, their conversions and moves, and nested tuples of them. The
    lambda is captureless, so anything else of the enclosing scope would
    not be in its scope."""
    def body(e: THIRNode) -> None:
        if isinstance(e, THIRTempRead):
            if e.read_id != BOUND_SOURCE_READ:
                _fail(owner, e, "a lambda-bound tuple reads another temp")
        elif isinstance(e, THIRSubscript) and e.tuple_index is not None:
            body(e.receiver)
        elif isinstance(e, (*FORM_CONVERSIONS, THIRMove)):
            body(e.value)
        elif isinstance(e, THIRCoerce):
            # An element built into its union member.
            body(e.expr)
        elif isinstance(e, THIROptionalPtrArg) and e.value is not None:
            # An element addressed into its pointer slot.
            body(e.value)
        elif isinstance(e, THIRTupleLiteral) and e.bound is None:
            for element in e.elements:
                body(element)
        else:
            _fail(owner, e, "a lambda-bound tuple element reads the "
                            "enclosing scope")

    for element in node.elements:
        body(element)


def _check_no_statement_temp(owner: str, node: THIRNode) -> None:
    """A member-init or base-init cell runs before the ctor body, so no
    statement exists to host a hoisted declaration: lowering demotes an
    init whose source needs one. A child that flushes its own temps
    (`own_flush_children`: a comprehension's body, its first loop's source
    included, and a lambda's body) is skipped."""
    if hoists_declaration(node):
        _fail(owner, node, "statement temp in a member-init / base-init cell")
    skip = own_flush_children(node)
    for child in iter_children(node):
        if not any(child is c for c in skip):
            _check_no_statement_temp(owner, child)


def validate_constructor(ctor: THIRConstructor, *,
                         lowered: bool = False,
                         declared: DeclaredContract | None = None,
                         callee_declaration: CalleeDeclaration | None
                         = None) -> None:
    """`declared`: the `__init__` contract as its declaration states it,
    whose parameters the constructor carries; `callee_declaration` as
    `validate_function`'s."""
    token = _LOWERED.set(lowered)
    slots = _OPT_TRAIT_SLOTS.set(ctor.opt_trait_slots)
    callees = _CALLEE_DECLARATION.set(callee_declaration)
    try:
        _validate_constructor(ctor, declared)
    finally:
        _CALLEE_DECLARATION.reset(callees)
        _OPT_TRAIT_SLOTS.reset(slots)
        _LOWERED.reset(token)


def _validate_constructor(ctor: THIRConstructor, declared: DeclaredContract | None = None) -> None:
    owner = f"{ctor.record_name}.__init__"
    for param in ctor.params:
        _check_param(owner, param)
    if _LOWERED.get():
        # MIR certifies the constructor's callee from its result.
        if ctor.result is None:
            _fail(owner, ctor, "constructor publishes no result")
        if (ctor.record_layout is not None
                and ctor.result != construction_result(ctor.record_layout.type)):
            _fail(owner, ctor, "constructor result is not its layout's construction")
    if declared is not None:
        _check_declared_params(owner, ctor, ctor.params, declared.params, "constructor")
    for mil in ctor.mil_inits:
        if mil.field_identity is not None and (
                ctor.record_layout is None
                or mil.field_identity not in ctor.record_layout.fields):
            _fail(owner, mil.value, "member identity disagrees with record layout")
        _check_no_statement_temp(owner, mil.value)
        _walk(owner, mil.value)
        if (mil.value.form is Form.BORROW
                and _pointer_lifted_storage(mil.value.result_type)):
            _fail(owner, mil.value,
                  "BORROW value at a MIL cell (missing a borrow->storage "
                  "convert)")
    for base in ctor.base_inits:
        for arg in base.args:
            _check_no_statement_temp(owner, arg)
            _walk(owner, arg)
    for stmt in ctor.body:
        _walk(owner, stmt)
    _check_hold_scopes(owner, (*(m.value for m in ctor.mil_inits),
                               *(a for b in ctor.base_inits for a in b.args),
                               *ctor.body))


def validate_definitions(functions: 'Sequence[THIRFunction]') -> None:
    """One module's bodies together: each callee identity has one defining
    body and at most one access twin, which publishes exactly the
    definition's callee."""
    defining: dict[THIRFunctionIdentity, THIRFunction] = {}
    twins: dict[THIRFunctionIdentity, THIRFunction] = {}
    for fn in functions:
        if fn.resolved_callee is None:
            continue
        table = twins if fn.access_twin else defining
        if fn.resolved_callee.identity in table:
            _fail(fn.name, fn, "two bodies define one callee identity")
        table[fn.resolved_callee.identity] = fn
    for identity, twin in twins.items():
        definition = defining.get(identity)
        if definition is not None and definition.resolved_callee != twin.resolved_callee:
            _fail(twin.name, twin, "access twin disagrees with its definition")


def validate_stmts(owner: str, stmts, return_type=None, *,
                   lowered: bool = False,
                   opt_trait_slots: 'frozenset[OptTraitKey] | None' = None,
                   def_line: 'int | None' = None,
                   callee_declaration: CalleeDeclaration | None
                   = None) -> None:
    """Validate a statement block that is not a whole function body -- a
    frame nested def's member body, a seam's leaf block. A member body is
    checked against its frame's sema record (`opt_trait_slots`) in the
    nested def's own scope, `def_line`; `callee_declaration` as
    `validate_function`'s."""
    stmts = tuple(stmts)
    token = _LOWERED.set(lowered)
    slots = _OPT_TRAIT_SLOTS.set(opt_trait_slots)
    scope = _OPT_TRAIT_SCOPE.set(def_line)
    callees = _CALLEE_DECLARATION.set(callee_declaration)
    try:
        if generic_opt_trait_type(return_type) is not None:
            _opt_trait_fed(owner, stmts, None, None,
                           f"result of nested def {owner!r}")
        for stmt in stmts:
            _walk(owner, stmt, return_type)
        _check_hold_scopes(owner, stmts)
    finally:
        _CALLEE_DECLARATION.reset(callees)
        _OPT_TRAIT_SCOPE.reset(scope)
        _OPT_TRAIT_SLOTS.reset(slots)
        _LOWERED.reset(token)


def validate_resumable_leaves(owner: str, leaves: THIRResumableLeaves, *,
                              lowered: bool = False,
                              declared: DeclaredContract | None = None,
                              callee_declaration: CalleeDeclaration | None
                              = None) -> None:
    """`declared`: the frame's contract as its declaration states it,
    which its parameters, its leaves' and its signature carry."""
    token = _LOWERED.set(lowered)
    frame_token = _IN_FRAME.set(True)
    slots = _OPT_TRAIT_SLOTS.set(leaves.frame.opt_trait_slots)
    callees = _CALLEE_DECLARATION.set(callee_declaration)
    try:
        _validate_resumable_leaves(owner, leaves, declared)
    finally:
        _CALLEE_DECLARATION.reset(callees)
        _OPT_TRAIT_SLOTS.reset(slots)
        _IN_FRAME.reset(frame_token)
        _LOWERED.reset(token)


# The statement roles, and the expression roles a lone expression fills.
_STMT_ROLES = frozenset({LeafRole.STMT, LeafRole.RAISE, LeafRole.FINALLY_STMT})
_EXPR_ROLES = frozenset({
    LeafRole.COND, LeafRole.YIELD_VALUE, LeafRole.AWAIT_OPERAND,
    LeafRole.AWAIT_RECEIVER, LeafRole.WITH_MANAGER, LeafRole.FOR_ITERABLE,
    LeafRole.ASYNC_FOR_ITERABLE, LeafRole.RANGE_BOUND})


def _validate_resumable_leaves(owner: str, leaves: THIRResumableLeaves,
                               declared: DeclaredContract | None = None) -> None:
    """Same structural gate the ordinary bodies get, applied to a resumable
    frame's leaves: every leaf is keyed by a slot of its frame, has the
    form its slot's role fixes, and is walked at the flush right of its
    position -- an argument temporary only where the printer flushes ahead
    of the line (`LeafRole.flushes`; a yield value where its slot hosts
    temporaries). A lowered body fills every slot the printer renders
    through a leaf (`_renders_without_leaf` names the one it does not).

    `return_type` stays out: a `return` in a resumable is a terminator
    whose value the printer's scaffolding binds to its own
    `__tpy_async_ret` slot, so the frame's declared return type is not the
    sink type of that value render. A nested def's member body is
    validated where it is lowered, under the member's own return type."""
    if _LOWERED.get() and (leaves.signature is None or _signature_problem(leaves.signature)):
        _fail(owner, leaves, "lowered body without a valid signature")
    if _LOWERED.get():
        if (tuple(p.name for p in leaves.params)
                != tuple(p.name for p in leaves.frame.params)):
            _fail(owner, leaves, "leaf params do not mirror the frame's")
        for param in leaves.params:
            _check_param(owner, param)
        if declared is not None:
            _check_declared_params(owner, leaves, leaves.frame.params, declared.params, "frame")
            _check_declared_params(owner, leaves, leaves.params, declared.params, "body")
            _check_published(owner, leaves, leaves.signature, declared, receiver=False)
    own = {id(s) for s in leaves.frame.slots()}
    for slot, leaf in leaves.leaves.items():
        if not isinstance(slot, THIRLeafSlot) or id(slot) not in own:
            _fail(owner, leaves, "a leaf is keyed by no slot of its frame")
        role = slot.role
        if role in _STMT_ROLES or role is LeafRole.MATCH_DISPATCH:
            if not isinstance(leaf, THIRStmt):
                _fail(owner, leaves, f"{role.value} slot holds "
                      f"{type(leaf).__name__}")
            _walk(owner, leaf)
        elif role in _EXPR_ROLES:
            if not isinstance(leaf, THIRExpr):
                _fail(owner, leaves, f"{role.value} slot holds "
                      f"{type(leaf).__name__}")
            flush = (leaves.yield_hosts_temps
                     if role is LeafRole.YIELD_VALUE else role.flushes)
            if role is LeafRole.YIELD_VALUE:
                # A yielded id-expression of the frame's own object moves.
                _check_given(owner, leaf, _implicit_move(leaf))
            _walk(owner, leaf, argtemp_ok=flush)
        elif role is LeafRole.AWAIT_ARGS:
            # The tuple IS the emplace's arg list, so it is walked the way
            # the call-node arm walks a call's args.
            _walk_arg_list(owner, leaf, argtemp_ok=True)
        elif role is LeafRole.RETURN:
            if not isinstance(leaf, THIRResumableReturn):
                _fail(owner, leaves, "return slot holds "
                      f"{type(leaf).__name__}")
            _walk_resumable_return(owner, leaf)
        elif role is LeafRole.LOOP_STEP:
            if not isinstance(leaf, THIRLent):
                _fail(owner, leaves, "loop step slot holds "
                      f"{type(leaf).__name__}")
        elif role is not LeafRole.NESTED_DEF:
            _fail(owner, leaves, f"leaf for unknown role {role}")
    if _LOWERED.get():
        for slot in leaves.frame.slots():
            if slot not in leaves.leaves and not _renders_without_leaf(slot):
                _fail(owner, leaves, f"a {slot.role.value} slot has no leaf")
    _check_frame_field_fills(owner, leaves)
    _check_hold_scopes(owner, tuple(
        n.lent if isinstance(n, THIRLent) else n
        for leaf in leaves.leaves.values()
        for n in (leaf if isinstance(leaf, tuple) else (leaf,))
        if isinstance(n, (THIRNode, THIRLent))))
    _validate_leaf_verdicts(owner, leaves, own)


def _check_frame_field_fills(owner: str, leaves: THIRResumableLeaves) -> None:
    """Each pointer slot is reserved for exactly one write site (one
    element of it). A write filling a frame field (`THIRAssign.frame_slot`)
    fills the slot reserved for its own site (`frame_site`), a site of its
    own leaf, re-points that slot's local, and is the only write filling
    it."""
    frame = leaves.frame
    reserved: dict[int, int] = {}
    for per_site in frame.ptr_slot_map.values():
        for h in per_site.values():
            reserved[id(h)] = reserved.get(id(h), 0) + 1
    for h in frame.ptr_slot_fields:
        if reserved.get(id(h), 0) != 1:
            _fail(owner, leaves, f"pointer slot {h.name} is reserved for "
                  f"{reserved.get(id(h), 0)} write sites, not one")
    by_name = {h.name: h for h in frame.ptr_slot_fields}
    filled: dict[str, int] = {}
    for slot, leaf in leaves.leaves.items():
        mine: 'set[int] | None' = None
        seen: set[int] = set()
        stack: list = [x for x in (leaf if isinstance(leaf, tuple)
                                   else (leaf,))
                       if isinstance(x, THIRNode)]
        while stack:
            n = stack.pop()
            # A node reachable twice (a walrus's value and its write's)
            # is one write.
            if id(n) in seen:
                continue
            seen.add(id(n))
            stack.extend(iter_children(n))
            if not (isinstance(n, THIRAssign) and n.frame_slot is not None):
                continue
            holder = by_name.get(n.frame_slot)
            if holder is None:
                _fail(owner, n, f"a frame-field fill of {n.frame_slot}, "
                      "which the frame publishes no pointer slot for")
            if holder.local != n.bound_name:
                _fail(owner, n, f"a fill of {n.bound_name!r} into "
                      f"{n.frame_slot}, the slot of {holder.local!r}")
            if filled.setdefault(n.frame_slot, id(n)) != id(n):
                _fail(owner, n, f"a second write filling {n.frame_slot}, "
                      "the slot of another write site")
            if mine is None:
                mine = _write_sites(slot.source)
            if n.frame_site is None or id(n.frame_site) not in mine:
                _fail(owner, n, f"a frame-field fill of {n.frame_slot} "
                      "whose write site is not of its own leaf")
            if frame.ptr_slot_field(n.frame_site) is not holder:
                _fail(owner, n, f"a frame-field fill of {n.frame_slot}, "
                      "which the frame reserved for another write site")


def _write_sites(source: object) -> set[int]:
    """The ids of every parse node under a leaf's source that may be a
    write site the pointer-slot prescan keys: its statements, expressions
    and walruses, with the binding statement of a rebinding walrus."""
    seen: set[int] = set()
    stack = [source]
    while stack:
        n = stack.pop()
        # A rebinding walrus's value is reached again through its binding
        # statement.
        if id(n) in seen:
            continue
        seen.add(id(n))
        if isinstance(n, TpyNamedExpr) and n.binding is not None:
            stack.append(n.binding)
        if isinstance(n, TpyStmt):
            stack.extend(n.exprs())
            for body in n.sub_bodies():
                stack.extend(body)
        elif isinstance(n, TpyExpr):
            stack.extend(n.children())
    return seen


# The slot roles each carried print verdict is decided at.
_VERDICT_ROLES = (
    ("pointer_sources", frozenset({LeafRole.WITH_MANAGER, LeafRole.ASYNC_FOR_ITERABLE,
                                   LeafRole.AWAIT_OPERAND})),
    ("unwrapped_sources", frozenset({LeafRole.FOR_ITERABLE})),
    ("owned_erased_operands", frozenset({LeafRole.AWAIT_OPERAND})),
)


def _validate_leaf_verdicts(owner: str, leaves: THIRResumableLeaves,
                            own: 'set[int]') -> None:
    """Each source-derived verdict names a slot of the frame at a role it
    is decided for, and the resume extractions cover exactly the
    narrowing subjects the aliases spell."""
    for name, roles in _VERDICT_ROLES:
        for slot in getattr(leaves, name):
            if (not isinstance(slot, THIRLeafSlot) or id(slot) not in own
                    or slot.role not in roles):
                _fail(owner, leaves, f"{name} holds a slot it is not decided for")
    if set(leaves.resume_extractions) != set(leaves.narrow_aliases):
        _fail(owner, leaves, "resume extractions disagree with the narrowing aliases")
    for var, sub in leaves.resume_extractions.items():
        if (not isinstance(sub, THIRResumeExtraction)
                or sub.receiver and (sub.indirect or leaves.frame.receiver is None)
                or sub.ptr_const and not any(sub.member_pointer.values())
                or not isinstance(sub.cast_arg, str) or not sub.cast_arg):
            _fail(owner, leaves, f"invalid resume extraction for {var}")


def _renders_without_leaf(slot: THIRLeafSlot) -> bool:
    """The one slot the printer renders from the frame alone: the return
    of a `return await` resume block, whose resume step returns the polled
    result itself."""
    return (slot.role is LeafRole.RETURN
            and isinstance(slot.source.value, TpyAwait))


# -- The resumable frame, validated where it is published

def _validate_frame_holders(owner: str, frame: THIRResumableFrame) -> None:
    """Each machinery table holds holders of its role, no two holders share a
    C++ member, and every reference to one -- a held loop source, a homed
    manager, a write site's pointer slot -- names a holder of the frame; a
    bound-handle await polls a local of the frame. Only a LOOP holder names
    a loop, and that loop is one of the frame's, with the strategy record
    and alias the frame keeps for it (`_check_loop_owner`); only an `async
    for` iterator has no loop, and it is destroyed as running user code; a
    held loop source names the loop it is held for."""
    names: set[str] = set()
    loops = ({id(s) for s in frame.for_loop_info}
             | {id(s) for s in frame.for_src_fields})
    sync_fields = ({fn for s, info in frame.for_loop_info.items()
                    if not s.is_async for fn, _ in info.fields}
                   | {h.name for h in frame.for_src_fields.values()
                      if h is not None})
    async_iters = {f"__for_itr_{frame.for_uid_map[s]}"
                   for s in frame.for_loop_info
                   if s.is_async and s in frame.for_uid_map}
    for table, role in ((frame.for_fields, HolderRole.LOOP),
                        (frame.with_fields, HolderRole.WITH_CONTEXT),
                        (frame.ptr_slot_fields, HolderRole.PTR_SLOT),
                        (frame.try_finally_fields, HolderRole.TRY_FINALLY)):
        for h in table:
            if not isinstance(h, THIRFrameHolder) or h.role is not role:
                _fail(owner, frame, f"a {role.value} table holds {h!r}")
            if h.name in names:
                _fail(owner, frame, f"holder {h.name} is declared twice")
            names.add(h.name)
            if role is not HolderRole.LOOP and h.cpp_type:
                _fail(owner, frame, f"{role.value} holder {h.name} carries "
                      "a C++ spelling")
            if (h.finally_slot is None) is (role is HolderRole.TRY_FINALLY):
                _fail(owner, frame, f"holder {h.name}'s finally slot does "
                      f"not fit its role {role.value}")
            if role is not HolderRole.LOOP:
                if h.loop is not None or h.drop_runs_user_code:
                    _fail(owner, frame, f"{role.value} holder {h.name} "
                          "carries a loop fact")
            elif h.loop is None:
                if not h.drop_runs_user_code:
                    _fail(owner, frame, f"loop holder {h.name} has no loop "
                          "and is dropped as running no user code")
                if h.name in sync_fields:
                    _fail(owner, frame, f"synchronous loop holder {h.name} "
                          "has no loop")
                if h.name not in async_iters:
                    _fail(owner, frame, f"loop holder {h.name} has no loop "
                          "and is no `async for` iterator")
            elif (not isinstance(h.loop, FrameLoopOwner)
                  or id(h.loop.stmt) not in loops):
                _fail(owner, frame, f"loop holder {h.name} names no loop "
                      "of the frame")
            else:
                _check_loop_owner(owner, frame, h)
    def held(refs, table, what: str) -> None:
        ids = {id(h) for h in table}
        for h in refs:
            if h is not None and id(h) not in ids:
                _fail(owner, frame, f"a {what} names no holder of the frame")
    held(frame.for_src_fields.values(), frame.for_fields, "held loop source")
    held((h for per in frame.with_owned_ctx_map.values() for h in per),
         frame.with_fields, "homed manager")
    held((h for per in frame.ptr_slot_map.values() for h in per.values()),
         frame.ptr_slot_fields, "pointer slot")
    for s, h in frame.for_src_fields.items():
        if h is not None and (h.loop is None or h.loop.stmt is not s):
            _fail(owner, frame, f"held loop source {h.name} is not its "
                  "loop's")
    local_ids = {id(loc) for loc in frame.locals}
    for y in frame.suspensions:
        p = y.payload
        if (isinstance(p, THIRAwaitSuspension) and p.prebuilt_slot is not None
                and id(p.prebuilt_slot) not in local_ids):
            _fail(owner, frame, "a bound-handle await polls no local of the frame")


def _check_loop_owner(owner: str, frame: THIRResumableFrame,
                      h: THIRFrameHolder) -> None:
    """A loop holder's owner agrees with the frame's record of its loop: a
    decomposed loop's holder carries that loop's strategy record and is
    one of its fields, spelled off the record's source alias; a kept-whole
    loop's holder is that loop's held source, spelled as the alias
    itself."""
    loop = h.loop
    if loop.info is None:
        if frame.for_src_fields.get(loop.stmt) is not h:
            _fail(owner, frame, f"loop holder {h.name} has no strategy and "
                  "is not its loop's held source")
        if loop.alias != h.cpp_type:
            _fail(owner, frame, f"held loop source {h.name} is not spelled "
                  "as its alias")
        return
    if loop.info is not frame.for_loop_info.get(loop.stmt):
        _fail(owner, frame, f"loop holder {h.name} carries a strategy that "
              "is not its loop's")
    if h.name not in {fn for fn, _ in loop.info.fields}:
        _fail(owner, frame, f"loop holder {h.name} is no field of its "
              "loop's strategy")
    if loop.alias != loop.info.src_alias:
        _fail(owner, frame, f"loop holder {h.name} names an alias its "
              "loop's strategy does not declare")


_PSEUDO_STMTS = (THIRForIterSetup, THIRFinallyExit, THIRWithEnter,
                 THIRAsyncWithSetup)
_REGIONS = (THIRTryRegion, THIRFinallyRegion, THIRExceptRegion,
            THIRWithRegion, THIRLoopSourceRegion)


def _region_targets(r: object) -> 'tuple[int, ...]':
    """The block ids a region transfers to: a CFG finally's entry and exit,
    the parent finally a handler raises into, the block a suppressing
    `with` resumes at."""
    if isinstance(r, THIRTryRegion):
        targets = (r.finally_entry_bb,)
    elif isinstance(r, THIRFinallyRegion):
        targets = (r.finally_exit_bb,)
    elif isinstance(r, THIRExceptRegion):
        targets = (r.parent_finally_entry_bb,)
    elif isinstance(r, THIRWithRegion):
        targets = (r.post_with_bb,)
    else:
        targets = ()
    return tuple(t for t in targets if t is not None)


def _check_frame_receiver(owner: str, frame: THIRResumableFrame) -> None:
    """A method frame borrows its record at the body's access. A second
    rule beside a function body's receiver (`_validate_function`) because
    the two answer different questions: a function's receiver is the borrow
    MIR models and is absent where MIR models none, while a frame's is the
    `__self` every method frame captures, so a generic record's receiver
    is admitted, spelled over the record's own type parameters (never
    concrete arguments)."""
    fact = frame.receiver
    if (fact is None) != (frame.record_name is None):
        _fail(owner, frame, "receiver disagrees with the frame's record")
    if fact is None:
        return
    if (not isinstance(fact, THIRBorrowedRecord) or not isinstance(fact.type, NominalType)
            or fact.type.name != frame.record_name
            or fact.type.qualified_name() is None or is_inert_leaf(fact.type)
            or fact.type.is_protocol
            or not all(isinstance(a, TypeParamRef) for a in fact.type.type_args)
            or type(fact.readonly) is not bool
            or fact.readonly != bool(frame.func.emits_const)
            or any(p.name == "self" for p in frame.params)):
        _fail(owner, frame, "invalid receiver fact")


def validate_resumable_frame(frame: THIRResumableFrame) -> None:
    """The structural invariants of a published frame: every block
    transfers only to blocks of the frame; the suspensions
    are the frame's `THIRSuspend` terminators, numbered 0..n-1 one-to-one
    with their resume blocks; the case entries are frame blocks and include
    the entry and every resume block; region stacks hold regions whose
    edges (a CFG finally's entry and exit, a handler's parent finally, a
    suppressing `with`'s resume block) name frame blocks; block statements
    are source statements or the frame's pseudo-statements; handler entries
    name frame blocks; params mirror the source's, each with a capture kind;
    no local is declared twice, each carries a placement, and the frame's
    locals are exactly the body's hoisted locals."""
    owner = f"frame {frame.func.name}"
    slots = _OPT_TRAIT_SLOTS.set(frame.opt_trait_slots)
    try:
        if generic_opt_trait_type(frame.func.return_type) is not None:
            _opt_trait_fed(owner, frame, None, None, "result")
        for local in frame.locals:
            if (local.placement is not None
                    and local.placement.kind is FrameLocalKind.OPT_TRAIT):
                _opt_trait_fed(owner, frame, local.name, None,
                               f"frame local {local.name!r}", any_line=True)
    finally:
        _OPT_TRAIT_SLOTS.reset(slots)
    blocks = frame.blocks
    if frame.entry_block not in blocks:
        _fail(owner, frame, f"entry block {frame.entry_block} is not a block")
    suspends: list[THIRSuspend] = []
    for bid, block in blocks.items():
        if not isinstance(block, THIRBlock) or block.id != bid:
            _fail(owner, frame, f"block {bid} is keyed under another id")
        t = block.terminator
        # A block no edge reaches (the join of a match whose arms all leave)
        # stays open.
        if t is not None and not isinstance(t, (THIRFall, THIRBranch, THIRSuspend,
                              THIRFrameReturn, THIRFrameRaise, THIRFallOff,
                              THIRForAdvance, THIRMatchDispatch)):
            _fail(owner, block, f"block {bid} ends in {type(t).__name__}")
        for target in terminator_targets(t):
            if target not in blocks:
                _fail(owner, block, f"block {bid} transfers to missing block {target}")
        if isinstance(t, THIRSuspend):
            if not isinstance(t.payload, (THIRAwaitSuspension, THIRYieldSuspension)):
                _fail(owner, block, f"block {bid} suspends with {type(t.payload).__name__}")
            suspends.append(t)
        for r in block.region_stack:
            if not isinstance(r, _REGIONS):
                _fail(owner, block, f"block {bid} region stack holds {type(r).__name__}")
            for target in _region_targets(r):
                if target not in blocks:
                    _fail(owner, block, f"a {type(r).__name__} of block {bid} "
                          f"enters missing block {target}")
        for s in block.stmts:
            if isinstance(s, THIRLeafSlot):
                if s.role is not LeafRole.STMT or not isinstance(s.source, TpyStmt):
                    _fail(owner, block, f"block {bid} holds a {s.role.value} slot")
            elif not isinstance(s, _PSEUDO_STMTS):
                _fail(owner, block, f"block {bid} holds {type(s).__name__}")
    if sorted(id(y) for y in suspends) != sorted(id(y) for y in frame.suspensions):
        _fail(owner, frame, "suspensions are not the frame's suspend terminators")
    if sorted(y.suspension_index for y in frame.suspensions) != list(range(len(frame.suspensions))):
        _fail(owner, frame, "suspension indices are not 0..n-1")
    resumes = [y.resume_bb for y in frame.suspensions]
    if len(set(resumes)) != len(resumes):
        _fail(owner, frame, "two suspensions resume at one block")
    entries = set(frame.case_entries)
    if len(entries) != len(frame.case_entries):
        _fail(owner, frame, "a case entry is listed twice")
    if not entries <= set(blocks):
        _fail(owner, frame, "a case entry is not a block")
    if frame.entry_block not in entries or not set(resumes) <= entries:
        _fail(owner, frame, "the entry or a resume block is no case entry")
    for region, by_handler in frame.handler_entries.items():
        if not isinstance(region, THIRTryRegion):
            _fail(owner, frame, f"handler entries keyed by {type(region).__name__}")
        for bid in by_handler.values():
            if bid not in blocks:
                _fail(owner, frame, f"a handler enters missing block {bid}")
    _validate_frame_holders(owner, frame)
    seen: set[int] = set()
    for slot, role in frame.positioned_slots():
        if not isinstance(slot, THIRLeafSlot) or slot.role is not role:
            _fail(owner, frame, f"a {role.value} position holds "
                  f"{getattr(slot, 'role', slot)}")
        if id(slot) in seen:
            _fail(owner, frame, f"a {role.value} slot sits at two positions")
        seen.add(id(slot))
    _check_frame_receiver(owner, frame)
    if tuple(p.name for p in frame.params) != tuple(n for n, _ in frame.func.params):
        _fail(owner, frame, "params do not mirror the source parameters")
    if any(p.decl is None for p in frame.params):
        _fail(owner, frame, "a param has no declaration")
    if not all(isinstance(k, FrameCaptureKind) for k in frame.captures):
        _fail(owner, frame, "a capture kind is no FrameCaptureKind")
    if any(p.type is None for p in frame.params):
        _fail(owner, frame, "a param has no type")
    if not frame.const_params <= {p.name for p in frame.params}:
        _fail(owner, frame, "a const capture names no param")
    names = [loc.name for loc in frame.locals]
    if len(set(names)) != len(names):
        _fail(owner, frame, "a frame local is declared twice")
    hoisted = {n for n, _ in (frame.func.generator_locals or [])}
    for loc in frame.locals:
        if not isinstance(loc.placement, FrameLocalLayout):
            _fail(owner, frame, f"local {loc.name} has no placement")
        if loc.name not in hoisted:
            _fail(owner, frame, f"local {loc.name} is no hoisted local of "
                  "the body")
    for missing in sorted(hoisted - set(names)):
        _fail(owner, frame, f"hoisted local {missing} is no frame local")


def _reads_temp(node: THIRNode, read_id: int) -> bool:
    """Whether `node` reads the temp `read_id` names (`THIRTempRead`)."""
    if isinstance(node, THIRTempRead) and node.read_id == read_id:
        return True
    return any(_reads_temp(c, read_id) for c in iter_children(node))


def _union_steps_problem(holder: UnionType, st: UnionType, *,
                         source_borrow: bool, target_borrow: bool,
                         steps: 'tuple[UnionStep, ...]') -> 'str | None':
    """The first step that disagrees with its member's form at either
    holder (`member_is_pointer`): a pointer stays a pointer (`PASS`),
    storage is borrowed (`REF`), a pointee is copied or moved into storage
    (`DEREF` / `TAKE`), a monostate passes -- or a step count that is not
    one per alternative of the source's holder."""
    if len(steps) != len(holder.members):
        return (f"{len(steps)} union steps for the {len(holder.members)} "
                f"alternatives of {holder}")
    for m, step in zip(holder.members, steps):
        if step in UnionStep.for_member(m, holder, st,
                                        source_borrow=source_borrow,
                                        target_borrow=target_borrow):
            continue
        if is_void_like_type(m):
            return f"a {step.value} step at the monostate of {holder}"
        from_ptr = holder.member_is_pointer(source_borrow, m)
        to_ptr = st.member_is_pointer(target_borrow, m)
        return (f"a {step.value} step for member {m}, held "
                f"{'by pointer' if from_ptr else 'by value'} at the "
                f"source and {'by pointer' if to_ptr else 'by value'} "
                f"at the target")
    return None


def _union_convert_problem(node: THIRUnionConvert) -> 'str | None':
    """A union conversion whose steps disagree with either holder, as the
    node records them (`holder`, `source_form`), or whose recorded source
    form disagrees with what the operand's binding holds."""
    st = unwrap_qualifiers(node.result_type)
    if not isinstance(st, UnionType):
        return f"a union conversion to {node.result_type}"
    if node.form not in (Form.BORROW, Form.STORAGE):
        return f"a union conversion at form {node.form.name}"
    if node.source_form not in (Form.BORROW, Form.STORAGE):
        return f"a union conversion from form {node.source_form.name}"
    if node.form is Form.STORAGE and node.is_const:
        return "a const union conversion into storage"
    holder = node.holder
    if not (isinstance(holder, UnionType)
            and (holder == st or set(st.members) < set(holder.members))):
        return f"a union conversion to {st} over the holder {holder}"
    problem = _union_steps_problem(
        holder, st, source_borrow=node.source_form is Form.BORROW,
        target_borrow=node.form is Form.BORROW, steps=node.steps)
    if problem is not None:
        return problem
    # The steps run over the operand's own alternatives: its declared
    # union (a narrowed read keeps its storage's), else its type's.
    src = node.value.uncoerced.source
    named = (unwrap_qualifiers(src.named_type)
             if src is not None and src.named_type is not None else None)
    actual = (named if isinstance(named, UnionType)
              else unwrap_qualifiers(node.value.result_type)
              if node.value.result_type is not None else None)
    if not isinstance(actual, UnionType):
        return (f"a union conversion over the holder {holder} of an "
                f"operand of type {node.value.result_type}")
    if actual != holder:
        return (f"a union conversion over the holder {holder} of an "
                f"operand holding {actual}")
    # A name's binding says which form it holds; any other operand, where
    # its value lives.
    borrowed = src.union_borrowed if src is not None else None
    if borrowed is not None and borrowed != (node.source_form is Form.BORROW):
        return (f"a union conversion planned from its "
                f"{node.source_form.name.lower()} form over an operand that "
                f"holds the {'pointer variant' if borrowed else 'storage'}")
    # The operand's pointee constness: a conversion's own target, else what
    # the read denotes.
    inner = node.value.uncoerced
    const_pointees = (inner.is_const if isinstance(inner, THIRUnionConvert)
                      else src is not None and src.const)
    if (node.form is Form.BORROW and node.source_form is Form.BORROW
            and all(step is UnionStep.PASS for step in node.steps)
            and (not node.is_const or const_pointees)):
        return "a union conversion that converts nothing"
    return None


def _slot_lift_problem(node: 'THIRPtrLocalDecl | THIRAssign'
                       ) -> 'str | None':
    """A pointer-variant local over storage of its own (`__slot_N`) borrows
    that storage -- the union storage the node spells -- through the one
    union conversion plan, over the union the local declares: a
    UNION_RVALUE declaration, or a write re-lifting a whole union
    (`SlotLift.VARIANT`). Nothing else carries one."""
    lift = node.slot_lift
    if isinstance(node, THIRPtrLocalDecl):
        needs, what, spelled = (node.kind is PtrSlotKind.UNION_RVALUE,
                                f"a {node.kind} local", node.val_cpp)
    else:
        needs, what, spelled = (node.relift is SlotLift.VARIANT,
                                "a union re-lifting write", node.slot_cpp)
        # The union storage is emplaced, then re-lifted; nothing else is.
        emplaced = node.fill is SlotFill.EMPLACE or node.inline_slot
        if needs and not emplaced:
            return f"{what} filling its slot {node.fill}"
    if not needs:
        if lift is not None:
            return f"{what} carrying a slot lift"
        if isinstance(node, THIRAssign) and emplaced:
            return f"a union slot write re-lifting by {node.relift}"
        return None
    if lift is None:
        return f"{what} without its slot lift"
    if spelled is None:
        return f"{what} lifting a slot it does not spell"
    st = unwrap_qualifiers(lift.target)
    if not isinstance(st, UnionType):
        return f"a slot lift to {lift.target}"
    declared = (node.resolved_type if isinstance(node, THIRPtrLocalDecl)
                else node.binding.type if node.binding is not None
                else None)
    # The slot holds the declared union's storage: the lift's target is
    # that union, by type identity, whatever scope spelled the slot.
    if declared is None:
        return f"a slot lift to {st} for a local with no declared union"
    if unwrap_qualifiers(declared) != st:
        return (f"a slot lift to {st} for a local declared {declared}")
    if node.binding is not None and lift.is_const != node.binding.const:
        return (f"a {'const' if lift.is_const else 'mutable'} slot lift for "
                f"a {'const' if node.binding.const else 'mutable'} local")
    return _union_steps_problem(st, st, source_borrow=False,
                                target_borrow=True, steps=lift.steps)
