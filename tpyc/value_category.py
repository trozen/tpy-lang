"""Shared expression value-category predicates (borrow-alias vs rvalue).

Codegen asks the value CATEGORY of an initializer (`is_rvalue_source`:
render a local as an owned value or a `T&` reference); sema asks whether the
bound name OWNS the object (`binds_owned_value`: owned-movable or
borrow-alias). The two agree except for a call handing back the pointer
borrow form (`T*` for a pointer-repr Optional, `Union<A*, B*>`): a C++
prvalue whose referent the callee lent. Keeping both answers in one place
avoids the divergence that lets sema mark a borrow-alias as movable -- which
then moves out of the alias and corrupts the source.

The `analyzer` argument is duck-typed: it only needs `get_expr_type(expr)`
and `registry`. Both the sema `AnalyzerContext` and the codegen
`SemanticAnalyzer` satisfy this.
"""

from enum import Enum, auto
from typing import Any, Callable, Iterator, NamedTuple, Protocol

from .typesys import (element_access, make_list,
                      pointer_repr_optional, returns_storage_form,
                      union_borrow_form)
from .modules.type_resolution import owning_element_slot
from .typesys import (
    AnyType, FunctionInfo, NominalType, PtrType, ReadonlyType, RefType, TpyType,
    TupleType,
    TypeParamRef, OwnType, UnionType, GenExprType,
    OptionalType, ResultPosition, ResultRepresentation, classify_result_representation,
    has_body, is_binding, is_open_type_param_return, is_primitive_type, is_protocol_type,
    indirection_referent_readonly, declared_result_readonly, result_follows_receiver_root,
    property_getter_returns_storage_ref, returns_cpp_reference_shape,
    unwrap_optional_own, unwrap_own, unwrap_readonly, unwrap_ref_type,
    unwrap_send_sync, bound_as_spelled,
    param_takes_ownership, answers_as_call,
    ConcreteFrameType, PendingNumType, RecordInfo, is_bufferless_scalar,
    is_dyn_protocol, is_owned_leaf, substitute_type_params_structural,
    unwrap_qualifiers, CallableType, LiteralType, PendingViewType, is_fn_type,
    peel_binding, PendingContainerType, ListRepeatType, param_may_be_written,
    contains_reference_type, peel_slot, peel_param_wrappers, owned_payload,
    without_type_param_bounds, PendingGenericInstanceType,
)
from .parse import (
    TpyExpr, TpyForEach, ResultForm, TpyCallLike,
    TpyIntLiteral, TpyFloatLiteral, TpyStrLiteral, TpyBoolLiteral,
    TpyNoneLiteral, TpyArrayLiteral, TpyListRepeat, TpyListComprehension,
    TpyDictLiteral, TpySetLiteral, TpyDictComprehension, TpySetComprehension,
    TpyGeneratorExpression, TpyCoerce, TpyBinOp, TpyUnaryOp, TpyMethodCall,
    TpySubscript, TpyCall, TpyName, TpyFieldAccess, TpyIfExpr, TpyAwait,
    TpyBytesLiteral, TpyFString, TpyNamedExpr, TpyTupleLiteral,
    SubscriptDunder, is_property_getter_read, const_tuple_index, past_cast,
    TpySlice, TpyTypeParamConstruct,
)
from .parse.nodes import as_name_read
from .storage_trace import StepKind, trace
from .type_def_registry import (has_view_param_form, is_bool_type, is_array,
                                is_borrowing_view_type,
                                is_bytes_type, is_bytes_view_type,
                                is_string_type,
                                is_str_type,
                                is_str_view_type, is_varargs, type_def_of,
                                RUNTIME_CONTAINER_CATEGORIES, TypeCategory)
from . import qnames
from .coercions import OperandStorage
from .frame_capture import frame_owns_param_copy


ElemPath = tuple[int, ...]


def bare_tuple(t: TpyType | None) -> TupleType | None:
    """`t` as a tuple, its wrappers (`peel_slot`) peeled; None for no
    tuple."""
    bare = peel_slot(t) if t is not None else None
    return bare if isinstance(bare, TupleType) else None


def leaves_at(et: TpyType, path: ElemPath
              ) -> Iterator[tuple[ElemPath, TpyType]]:
    """Every leaf of a value of type `et` at `path` with its payload type:
    the members of a nested tuple, any other type itself. The one walk
    over a tuple's leaves (`leaf_paths`, `reference_paths`, the
    conversion's copied leaves)."""
    e = peel_slot(et)
    if isinstance(e, TupleType):
        for i, sub in enumerate(e.element_types):
            yield from leaves_at(sub, path + (i,))
    else:
        # An `Own[T] | None` leaf owns its payload `T` as an `Own[T]` leaf
        # does; only nullability tells them apart.
        payload = owned_payload(e)
        yield path, (peel_slot(payload) if payload is not None else e)


def is_reference_leaf(t: TpyType) -> bool:
    """THE test of a leaf an owning slot copies or moves as an object: a
    payload that is no value type -- an open type parameter included,
    whatever its bound (`T`, `T | None`, `T | int32`): that a `ValueType`
    bound makes its copy unobservable is sema's decision, stated in the
    record as a VALUE leaf."""
    return not without_type_param_bounds(peel_slot(t)).is_value_type()


def paths_at(et: TpyType, path: ElemPath) -> frozenset[ElemPath]:
    """The reference paths of a tuple element of type `et` at `path`: its
    own when it is a reference leaf (`is_reference_leaf`), its members'
    when it is a nested value tuple."""
    return frozenset(p for p, e in leaves_at(et, path)
                     if is_reference_leaf(e))


def reference_paths(slot: TpyType | None,
                    prefix: ElemPath = ()) -> frozenset[ElemPath]:
    """The element paths of tuple `slot` -- top-level `(i,)`, nested
    `(i, j)` through value tuples -- whose leaf is a reference: the
    reference projection of `leaf_paths`. Empty for no tuple."""
    if bare_tuple(slot) is None:
        return frozenset()
    return paths_at(slot, prefix)


def declared_borrowed(declared: TpyType, slot: TpyType,
                      path: ElemPath, paths_at: Callable[
                          [TpyType, ElemPath], frozenset[ElemPath]]
                      = paths_at) -> frozenset[ElemPath]:
    """The paths at `path` a call's declared return element `declared`
    lends: an `Own[...]` marker hands its subtree over, a nested tuple
    answers per member, anything else lends every path of the slot there
    (`paths_at`: its reference paths, or every leaf path)."""
    d = unwrap_readonly(unwrap_send_sync(declared))
    if unwrap_optional_own(d) is not None:
        return frozenset()
    dt, st = bare_tuple(d), bare_tuple(slot)
    if (dt is None or st is None
            or len(dt.element_types) != len(st.element_types)):
        return paths_at(slot, path)
    out: set[ElemPath] = set()
    for i, (de, se) in enumerate(zip(dt.element_types, st.element_types)):
        out |= declared_borrowed(de, se, path + (i,), paths_at)
    return frozenset(out)


def declared_call_paths(call: 'TpyCall | TpyMethodCall', slot: TupleType,
                        prefix: ElemPath = ()) -> frozenset[ElemPath]:
    """The paths of tuple `slot` at `prefix` a call's result lends by its
    declared return (`declared_borrowed`): `Own[tuple]` nothing, an
    `Own` element marker at any depth not that subtree; every reference
    path of a callee with no declared return."""
    fi = call.resolved_function_info
    if fi is None or fi.return_type is None:
        return reference_paths(slot, prefix)
    ret = unwrap_readonly(fi.return_type)
    if isinstance(ret, OptionalType):
        # A tuple slot takes the Optional's payload: its markers say.
        ret = ret.inner
    return declared_borrowed(ret, slot, prefix)


def declared_result_paths(e: TpyExpr, slot: TupleType, type_of: "ExprTypeOf",
                          prefix: ElemPath = ()) -> frozenset[ElemPath]:
    """The paths of tuple `slot` at `prefix` the result of `e` lends by
    what its callee declares: a call's return (`declared_call_paths`), an
    owned `await`'s coroutine return (the awaited type drops a whole
    `Own`), a by-value `__getitem__`'s return; every reference path of
    anything else, a borrow `await` included."""
    if isinstance(e, (TpyCall, TpyMethodCall)):
        return declared_call_paths(e, slot, prefix)
    if isinstance(e, TpyAwait) and not e.await_result_is_borrow:
        fi = getattr(peel_coerce(e.value), "resolved_function_info", None)
        awaited = (fi.async_inner_return
                   if fi is not None and fi.async_inner_return is not None
                   else type_of(e))
        if awaited is not None:
            return declared_borrowed(awaited, slot, prefix)
        return reference_paths(slot, prefix)
    getitem = getitem_call_of(e)
    if getitem is not None and getitem.return_type is not None:
        return declared_borrowed(getitem.return_type, slot, prefix)
    return reference_paths(slot, prefix)


def tuple_subscript_index(expr: TpyExpr, type_of: "ExprTypeOf") -> int | None:
    """The element `t[i]` reads off a tuple-typed `t`, or None for any other
    step: the one place step that stays a component of a call's result."""
    if not isinstance(expr, TpySubscript):
        return None
    obj_t = type_of(expr.obj)
    tup = unwrap_qualifiers(obj_t) if obj_t is not None else None
    if not isinstance(tup, TupleType):
        return None
    i = const_tuple_index(expr.index)
    if i is None:
        return None
    n = len(tup.element_types)
    return i + n if i < 0 else i


def holds_no_pointer(t: TpyType) -> bool:
    """A value of this declared type holds nothing that can point into other
    storage: a bufferless scalar (a number whose width is still pending
    among them) or a value owning an opaque buffer (`is_owned_leaf`: `str`,
    `String`, `bytes`, `int`)."""
    t = unwrap_qualifiers(t)
    return (is_bufferless_scalar(t) or isinstance(t, PendingNumType)
            or is_owned_leaf(t))


def leaves_hold_no_pointer(t: TpyType) -> bool:
    """A binding of this declared type holds nothing that can point into
    other storage: no leaf -- through tuple, Optional and union members
    (`tuple[int32, int32]`, `str | None`) -- is a reference type, which a
    binding refers to rather than owns, or a value that may point
    (`value_may_point`)."""
    t = unwrap_qualifiers(t)
    if isinstance(t, (OptionalType, UnionType, TupleType)):
        return all(leaves_hold_no_pointer(m) for m in t.inner_types())
    return not (_is_reference_nominal(t) or value_may_point(t))


def _is_reference_nominal(t: TpyType) -> bool:
    # A generator or coroutine frame is no storage of its own: it keeps
    # what it borrows.
    return (isinstance(t, NominalType) and not t.is_value_type()
            and not isinstance(t, ConcreteFrameType)
            and not (is_protocol_type(t) or is_dyn_protocol(t)))


def value_may_point(t: TpyType, seen: frozenset[TpyType] = frozenset()) -> bool:
    """A value of this declared type (a field, a moved `self` field, a type
    argument) may be or hold a pointer into other storage. An allow-list:
    it holds none only when it is pointer-free (`holds_no_pointer`), a
    user value type whose type arguments, fields and bases hold none
    (`_parts_may_hold_pointer`), a reference type -- which holds its own
    storage; what its fields point at is `reference_may_hold_pointer`, and
    for a moved `self` field BUGS.md#self-aimed-ptr-field-borrow-unrecorded
    -- or an Optional / union / tuple of such members. Anything else (a
    `Ptr`, a view, a callable, a native value type, a generator or coroutine frame, a
    protocol, a type parameter, a type not settled yet) may point."""
    t = unwrap_qualifiers(t)
    if isinstance(t, (OptionalType, UnionType, TupleType)):
        return any(value_may_point(m, seen) for m in t.inner_types())
    if holds_no_pointer(t) or _is_reference_nominal(t):
        return False
    if isinstance(t, NominalType) and t.is_value_type():
        td = type_def_of(t)
        rec = td.record if td is not None else None
        # A native value type's fields do not describe what it holds.
        if (rec is not None and rec.is_value_type and not rec.is_native
                and not rec.is_borrowing_view):
            return _parts_may_hold_pointer(t, rec, seen)
    return True


def _parts_may_hold_pointer(t: NominalType, rec: RecordInfo | None,
                            seen: frozenset[TpyType]) -> bool:
    """Whether a record type may hold a pointer through a type argument
    (`W[StrView]`), a field or a base class (`may_hold_pointer` of each).
    A protocol it conforms to holds no storage of its own."""
    if t in seen:
        return False
    seen = seen | {t}
    args = [a for a in t.type_args if isinstance(a, TpyType)]
    if any(may_hold_pointer(a, seen) for a in args):
        return True
    if rec is None:
        return False
    subst = dict(zip(rec.type_params, args))
    return any(
        may_hold_pointer(
            substitute_type_params_structural(m, subst) if subst else m, seen)
        for m in [*(f.type for f in rec.fields),
                  *(p for p in rec.parents
                    if not (is_protocol_type(p) or is_dyn_protocol(p)))])


def reference_may_hold_pointer(t: NominalType,
                               seen: frozenset[TpyType] = frozenset()) -> bool:
    """Whether a reference-type value may hold a pointer into storage it
    does not own (`_parts_may_hold_pointer`)."""
    td = type_def_of(t)
    rec = td.record if td is not None else None
    if rec is not None and rec.is_native and not rec.owns_elements:
        # A native record's declared fields do not describe its C++ storage,
        # which may point anywhere; one owning its type arguments' values
        # (`elements=True`) holds what they hold.
        return True
    return _parts_may_hold_pointer(t, rec, seen)


def may_hold_pointer(t: TpyType, seen: frozenset[TpyType] = frozenset()) -> bool:
    """Whether a value of this type, a fresh one included, may be or hold a
    pointer into storage it does not own: `value_may_point` for a value
    type or a frame, `reference_may_hold_pointer` for a reference type,
    through tuple, Optional and union members."""
    t = unwrap_qualifiers(t)
    if isinstance(t, (OptionalType, UnionType, TupleType)):
        return any(may_hold_pointer(m, seen) for m in t.inner_types())
    if _is_reference_nominal(t):
        return reference_may_hold_pointer(t, seen)
    return value_may_point(t, seen)


def carries_borrow(t: 'TpyType | None', *, borrow_form: bool = False) -> bool:
    """Whether a value -- a result, a binding -- may carry a borrow of
    storage it does not own: held in borrow form (a reference to a
    reference-type object, a tuple, Optional or union over one held by
    pointer -- the decider that formed it says so: `borrow_form`), a
    reference result (`RefType`), or an owned value that may hold a
    pointer (`may_hold_pointer`). Unknown carries one."""
    if borrow_form or t is None:
        return True
    if isinstance(unwrap_readonly(unwrap_send_sync(t)), RefType):
        return True
    return may_hold_pointer(held_type(t))


def result_carries_borrow(fi: 'FunctionInfo',
                          shape: 'TpyType | None') -> bool:
    """Whether a call to `fi` hands back a borrow (`carries_borrow`) in the
    form it returns its result (`classify_result_representation`): a C++
    reference does; otherwise the value at the call's type `shape` (a
    generic's instantiated) as `to_cpp_return` holds it -- an `Own`
    result as the value handed over, a tuple holding a reference element
    by pointer, an Optional or union over a reference type by pointer."""
    rep = classify_result_representation(
        fi.return_type, position=ResultPosition.SYNC_CALL, fi=fi)
    if rep is ResultRepresentation.CPP_REFERENCE:
        return True
    declared = fi.return_type
    t = shape if shape is not None else declared
    if t is None:
        return True
    if declared is not None and isinstance(
            unwrap_readonly(unwrap_send_sync(declared)), OwnType):
        return carries_borrow(t)
    if holds_reference_by_pointer(t):
        return True
    if pointer_repr_optional(t) is not None or (
            union_borrow_form(t) is not None):
        return True
    return carries_borrow(t)


def binds_buffer_view(t: TpyType) -> bool:
    """Whether a binding of `t` that takes no value of its own is a view of
    another value's buffer: a type whose borrowed form is a view
    (`has_view_param_form`), a `str` / `bytes`."""
    return has_view_param_form(unwrap_qualifiers(t))


def holds_reference_by_pointer(t: 'TpyType | None') -> bool:
    """Whether a value of `t` is a tuple holding a reference-type member by
    pointer -- its borrow form, `std::tuple<..., T*>`."""
    bare = unwrap_qualifiers(t) if t is not None else None
    return isinstance(bare, TupleType) and bare.has_pointer_repr_element()


def pointer_leaf_tuple(e: object,
                       analyzer: 'ValueCategoryAnalyzer') -> 'TpyExpr | None':
    """The tuple `e` reads a reference-type element of, where that tuple
    is a call's borrow-form result (`std::tuple<..., T*>`,
    `holds_reference_by_pointer`): the element is a pointer copied out of
    it, so the read borrows what the pointer points to, not the tuple.
    None for any other node."""
    if not isinstance(e, TpySubscript):
        return None
    recv = peel_coerce(e.obj)
    fi = getattr(recv, "resolved_function_info", None)
    t = analyzer.get_expr_type(e)
    rt = analyzer.get_expr_type(recv)
    if (fi is None or t is None or rt is None
            or not isinstance(recv, (TpyCall, TpyMethodCall))
            or unwrap_qualifiers(t).is_value_type()
            or not holds_reference_by_pointer(rt)
            or not result_carries_borrow(fi, rt)):
        return None
    return recv


def element_borrow_form(t: 'TpyType | None', copies: bool) -> bool:
    """Whether a binding of an element of type `t` refers to the element
    rather than owning a copy (`copies`): a reference-type object, or a
    tuple holding a reference-type member by pointer, a `str` / `bytes`
    (a view of its buffer). The binding
    planner's per-binding decision (`loop_binding_kind`) is made while a
    body is lowered, after the frame's escaping names are computed from
    the facts sema stamped, so this reads those facts the same way."""
    if copies or t is None:
        return not copies
    if isinstance(unwrap_readonly(unwrap_ref_type(unwrap_send_sync(t))),
                  OwnType):
        return False
    if isinstance(peel_binding(t), PendingViewType):
        return True
    t = unwrap_qualifiers(t)
    return (holds_reference_by_pointer(t) or not t.is_value_type()
            or binds_buffer_view(t))


class CallOperands(NamedTuple):
    """A call-shaped expression as the borrow facts index it: the callee,
    its receiver (source index -1), its positional arguments (None at a
    parameter a not yet laid out call leaves to its default) and the
    keyword arguments sema left unnormalized."""
    fi: FunctionInfo
    obj: TpyExpr | None
    args: 'list[TpyExpr | None]'
    kwargs: dict[str, TpyExpr] = {}

    def positioned(self) -> list[tuple[int, TpyExpr]]:
        """Each argument with the parameter index it binds -- positionally,
        then keywords by name (-2 for a name no parameter has); a
        parameter given no operand (None) is no entry."""
        by_name = {p.name: i for i, p in enumerate(self.fi.params)}
        return [(i, a) for i, a in enumerate(self.args) if a is not None] + [
            (by_name.get(k, -2), a) for k, a in (self.kwargs or {}).items()]

    def indexed(self) -> list[tuple[int, TpyExpr]]:
        """The receiver at source index -1 when there is one, then
        `positioned()`: every operand a borrow source index can name."""
        recv = [] if self.obj is None else [(-1, self.obj)]
        return recv + self.positioned()

    def takes_ownership(self, i: int) -> bool:
        """Whether operand `i` (the receiver at -1) is received by
        ownership: an `Own[Self]` receiver, or a parameter that takes its
        argument by ownership transfer (`param_takes_ownership`). Read off
        the callee as declared (`root`): its convention, not its
        substitution, is the C++ one."""
        root = self.fi.root
        if i == -1:
            return root.is_consuming
        return (0 <= i < len(root.params) and root.params[i].type is not None
                and param_takes_ownership(root.params[i].type))


def call_operands(expr: TpyExpr) -> CallOperands | None:
    """The operands a call-shaped `expr`'s `return_borrows_from` indexes,
    whatever form sema stamped its result, or None when `expr` is not a
    resolved call.

    Operator dispatch is a method call in disguise -- a borrow-returning
    dunder hands out a borrow of an operand -- and answers with the CANONICAL
    fi: the resolved copy is synthesized before the dunder's body facts land,
    so only the root carries them.
    """
    kwargs: dict[str, TpyExpr] = {}
    if isinstance(expr, TpyCall):
        fi, obj, args = expr.resolved_function_info, None, expr.args
        kwargs = expr.kwargs or {}
    elif isinstance(expr, TpyMethodCall):
        obj = expr.receiver
        fi, args = expr.resolved_function_info, expr.args
        kwargs = expr.kwargs or {}
    elif isinstance(expr, TpyBinOp) and expr.resolved_binop is not None:
        rb = expr.resolved_binop
        fi = rb.method.root
        obj = expr.right if rb.is_reverse else expr.left
        args = [expr.left if rb.is_reverse else expr.right]
    elif isinstance(expr, TpyUnaryOp) and expr.resolved_unaryop is not None:
        fi, obj, args = expr.resolved_unaryop.method.root, expr.operand, []
    elif (isinstance(expr, TpySubscript)
          and expr.dunder(SubscriptDunder.GET) is not None):
        # A class `__getitem__` read is the call it renders, its key the
        # one argument.
        fi, obj, args = (expr.dunder(SubscriptDunder.GET).root, expr.obj,
                         [expr.index])
    elif (isinstance(expr, TpyGeneratorExpression)
          and expr.frame_creation is not None):
        return call_operands(expr.frame_creation)
    else:
        return None
    if fi is not None and fi.is_callable_value:
        # The callable itself is an operand only where the call reaches it
        # by reference (an `Fn` parameter); a `Callable` holds its own
        # state, and a field's holder is no operand of the call through it.
        callee = (expr.func if isinstance(expr, TpyCall)
                  else None if expr.is_callable_field else obj)
        obj = callee if fi.callable_type.is_template else None
    elif fi is not None and not (fi.root.is_method
                                 and not fi.root.is_staticmethod):
        # The expression a module function, a static method or a
        # classmethod (also `is_staticmethod`) is reached through (`mod.f`,
        # `C.f`) is no operand: no receiver is passed.
        obj = None
    return None if fi is None else CallOperands(fi, obj, args, kwargs)


def wants_move(t: TpyType) -> bool:
    """Whether moving a value of this type beats copying it: reference
    types always, value types only when the copy is expensive (String,
    BigInt, ...). For trivial types std::move is just noise."""
    return not t.is_value_type() or t.is_expensive_copy()


class AsyncReturnForm(Enum):
    """The Poll-payload shape of an `async def -> R` result.

    Mirrors the sync return convention (`call_returns_cpp_ref`): a bare
    reference-type return is a borrow. A C++ reference cannot live in a
    Poll payload (it travels by value up the poll chain), so the async
    borrow form is a pointer.
    """
    STORAGE = auto()  # by-value payload: value types, Own[T], unions, ...
    BORROW = auto()   # pointer payload: T* (incl. pointer-repr Optional)
    TRAIT = auto()    # generic T: ::tpy::val_or_ptr_t<T> at instantiation
    TUPLE = auto()    # a tuple in its result form: each element as TRAIT /
                      #   BORROW / STORAGE would hold it alone


def async_return_form(ret_type: 'TpyType | None') -> AsyncReturnForm:
    """Adapt the shared representation decision to the Poll-payload API."""
    representation = classify_result_representation(
        ret_type, position=ResultPosition.ASYNC_PAYLOAD)
    if representation is ResultRepresentation.ASYNC_POINTER:
        return AsyncReturnForm.BORROW
    if representation is ResultRepresentation.ASYNC_TRAIT:
        return AsyncReturnForm.TRAIT
    if representation is ResultRepresentation.RESULT_TUPLE:
        return AsyncReturnForm.TUPLE
    return AsyncReturnForm.STORAGE


def _instantiation_borrows(inner: 'TpyType | None') -> bool:
    """Whether an open `T` held through `val_or_ptr_t<T>` is a pointer at
    this substitution: a reference type is, a value type is not."""
    inner = (unwrap_readonly(unwrap_ref_type(inner))
             if inner is not None else None)
    return (inner is not None and not inner.is_value_type()
            and not isinstance(inner, TypeParamRef)
            and not is_protocol_type(inner))


def async_result_aliases(declared_return: 'TpyType | None',
                         inner_type: 'TpyType | None') -> bool:
    """True when awaiting this coroutine yields a borrow (an alias of
    caller-durable storage) rather than an owned value.

    `declared_return` is the async def's raw declared return (the
    pre-Cancellable-wrap `FunctionInfo.async_inner_return`);
    `inner_type` is the (substituted) awaited type, consulted for the
    generic TRAIT form, where borrow-ness is decided per instantiation
    exactly as `val_or_ptr_t<T>` decides it: non-value -> pointer. A
    TUPLE payload borrows when one of its elements does, each element
    answered as that form would answer it alone.
    """
    form = async_return_form(declared_return)
    if form is AsyncReturnForm.BORROW:
        return True
    if form is AsyncReturnForm.TRAIT:
        return _instantiation_borrows(inner_type)
    if form is AsyncReturnForm.TUPLE:
        declared = unwrap_readonly(unwrap_ref_type(unwrap_send_sync(
            declared_return)))
        inner = (unwrap_readonly(unwrap_ref_type(unwrap_send_sync(inner_type)))
                 if inner_type is not None else None)
        assert isinstance(declared, TupleType), declared
        if isinstance(inner, TupleType):
            assert len(inner.element_types) == len(declared.element_types), (
                declared, inner)
            substituted = inner.element_types
        else:
            substituted = declared.element_types
        return any(
            async_result_aliases(d, s) for d, s in zip(
                declared.element_types, substituted))
    return False


def owned_payload_spelling(awaited: TpyType) -> str:
    """The declared result that makes a borrowing await result owned, as
    the erasure-boundary refusals advise it: `Own[Box]` for a reference,
    and for a tuple each borrowing element wrapped (`tuple[int32,
    Own[Box]]`) -- the storage tuple the sync tuple return's advice
    names, never `Own[tuple[...]]`."""
    bare = unwrap_readonly(unwrap_ref_type(unwrap_send_sync(awaited)))
    if isinstance(bare, TupleType):
        elems = ", ".join(
            f"Own[{unwrap_readonly(e)}]" if _instantiation_borrows(e)
            else str(e)
            for e in bare.element_types)
        return f"tuple[{elems}]"
    return f"Own[{awaited}]"


class ValueCategoryAnalyzer(Protocol):
    """The slice of sema/codegen state these predicates need. The sema
    `AnalyzerContext` and the codegen `SemanticAnalyzer` both satisfy it."""
    registry: Any

    def get_expr_type(self, expr: TpyExpr) -> 'TpyType | None': ...

    def is_last_use(self, expr: TpyExpr | None) -> bool: ...

    def read_owns_storage(self, read: TpyName) -> bool: ...

    def read_gives(self, read: TpyExpr) -> bool: ...

    def recorded_handover(self, arg: TpyExpr) -> 'OwningArg | None': ...

    @property
    def head_kept_args(self) -> Any: ...

    @property
    def head_kept_borrows(self) -> Any: ...

    @property
    def head_enclosed_roots(self) -> Any: ...


# Container/generator-shaped expressions whose gen_expr emits a value
# (`vector<T>{...}`, `ordered_map<K, V>{...}`, generator state struct, ...)
# regardless of the target type. Distinct from pointer-emit rvalues
# (function calls returning T*, pointer-local names) which already yield
# stable pointer storage. Codegen sites initializing a pointer-form slot
# from an Optional source use this to decide whether to materialize a
# named slot before taking address.
CONTAINER_LITERAL_NODES: tuple = (
    TpyArrayLiteral, TpyListRepeat, TpyListComprehension,
    TpyDictLiteral, TpySetLiteral,
    TpyDictComprehension, TpySetComprehension,
    TpyGeneratorExpression,
)


def call_returns_cpp_ref(analyzer: ValueCategoryAnalyzer, fi: 'FunctionInfo | None') -> bool:
    """True if this function/method call returns a C++ lvalue reference (T&).

    The one reading of the sync call convention
    (`classify_result_representation`). A function/method returns T& iff
    its declared return is a concrete (non-generic) reference type that is
    not owned/nullable: copy is spelled `Own[T]`, nullability `Optional[T]`,
    an unresolved generic stays `TypeParamRef` (rendered val_or_ref_t<T>),
    a structural protocol return is a value-shaped concrete struct and a
    void return is none -- all of which use value semantics. A `@dynamic`
    protocol result is its base by reference (`P&`) except from a frame
    factory, and a recursive wrapper union is `Tree&`. This
    holds uniformly for user-defined AND `@native` record methods: a native
    binding declares its C++ return convention through the same `-> V` vs
    `-> Own[V]` contract, so no per-native special case is needed.

    Free `@native` functions and native record METHODS take the same
    shape check, as their TPy twins do: a binding's C++ has the signature
    TPy renders for it (so dict.setdefault / items aliasing holds, and a
    by-value C++ result is spelled `Own[V]`). This is the CALLEE's
    convention; whether one call's result may be HELD by reference is
    `call_result_holdable`.
    """
    return classify_result_representation(
        fi.return_type if fi is not None else None,
        position=ResultPosition.SYNC_CALL, fi=fi,
    ) is ResultRepresentation.CPP_REFERENCE


def declared_result_is_value(fi: 'FunctionInfo | None') -> bool:
    """Whether a binding that DECLARES its result's borrow sources hands
    that result back BY VALUE at this instantiation: the declaration lends
    only a reference-shaped result (a class instance, a container), so a
    value-shaped one -- an Optional, a union, a tuple, a number -- is a
    fresh value the caller owns, even where its pointer representation
    would read as a borrowed `T*` from an undeclared callee. A bare open
    `T` is not decided here: the instantiation may be a reference."""
    if (fi is None or not is_binding(fi)
            or not fi.root.borrow_declared):
        return False
    rt = unwrap_readonly(unwrap_ref_type(unwrap_send_sync(fi.return_type)))
    return (isinstance(rt, TpyType) and not isinstance(rt, TypeParamRef)
            and not call_returns_cpp_ref(None, fi))


def call_hands_back_value(call: TpyExpr) -> bool:
    """Whether a call's C++ result is a VALUE the caller owns rather than a
    borrow of existing storage: the callee's declared return is `Own[...]`
    (which sema strips off the call's type), or sema stamped a by-value
    form on the call (`ResultForm.by_value`). Either way a pointer-repr
    Optional result is the STORAGE `std::optional<T>`, not a `T*`. The one
    question lowering and codegen ask of a call node; an operator or a
    subscript asks `link_hands_back_value`."""
    if not isinstance(call, (TpyCall, TpyMethodCall)):
        return False
    if call.result_form.by_value:
        return True
    fi = call.resolved_function_info
    ct = getattr(fi, "callable_type", None)
    if isinstance(ct, CallableType) and ct.hands_storage():
        return True
    return _declares_own_return(fi)


def link_hands_back_value(expr: TpyExpr) -> bool:
    """`call_hands_back_value` asked of any call link: an operator or a
    `__getitem__` subscript answers through its dunder's declared return."""
    if isinstance(expr, (TpyCall, TpyMethodCall)):
        return call_hands_back_value(expr)
    link = _borrow_link(expr)
    return link is not None and _declares_own_return(link[0])


def owned_storage_return(rt: 'TpyType | None') -> bool:
    """A declared return that hands back objects of its own: `Own[...]`,
    or an Optional / union / tuple of reference types a def returns in its
    storage form (`Own[R] | None` is `std::optional<R>`, as `Own[T] | None`
    is at every `T`)."""
    if not isinstance(rt, TpyType):
        return False
    bare = unwrap_readonly(unwrap_ref_type(unwrap_send_sync(rt)))
    if isinstance(bare, OwnType):
        return True
    return (isinstance(bare, (OptionalType, UnionType, TupleType))
            and returns_storage_form(bare)
            and _holds_owned_object(bare))


def _holds_owned_object(t: TpyType) -> bool:
    """Whether `t` holds an `Own[R]` of a reference type `R` somewhere
    among its members."""
    if isinstance(t, OwnType):
        return not t.wrapped.is_value_type()
    if isinstance(t, (OptionalType, UnionType, TupleType)):
        return any(_holds_owned_object(unwrap_readonly(m))
                   for m in t.inner_types())
    return False


def _declares_own_return(fi: 'FunctionInfo | None') -> bool:
    """The callee's declared return is `Own[...]` (which sema strips off
    the call's type), or a storage form of its own (`owned_storage_return`)."""
    rt = getattr(fi, "return_type", None) if fi is not None else None
    return owned_storage_return(rt)


def lends_pointer_form_result(analyzer: 'ValueCategoryAnalyzer',
                              expr: TpyExpr) -> bool:
    """Whether a call (an operator or a `__getitem__` subscript is its
    dunder's call) hands back the pointer BORROW form -- a pointer-repr
    Optional (`T*`) or a pointer-variant union (`Union<A*, B*>`) -- of
    storage the callee lent. The return rule refuses a fresh value at such
    a return (`Own[...]` is the by-value spelling), so only
    `call_hands_back_value` makes one a value. Asked of the result TYPE, so
    a generic instantiation and a native stub answer at their substitution.
    A select (ternary, value `and` / `or`) hands back whichever arm runs, so
    it lends when either arm does."""
    expr = peel_coerce(expr)
    if isinstance(expr, TpyIfExpr):
        return (lends_pointer_form_result(analyzer, expr.then_expr)
                or lends_pointer_form_result(analyzer, expr.else_expr))
    if (isinstance(expr, TpyBinOp) and expr.op in ("&&", "||")
            and not is_bool_type(analyzer.get_expr_type(expr))):
        return (lends_pointer_form_result(analyzer, expr.left)
                or lends_pointer_form_result(analyzer, expr.right))
    link = _borrow_link(expr)
    if link is None:
        return False
    fi = link[0]
    if link_hands_back_value(expr):
        return False
    if fi is not None and fi.is_constructor:
        return False
    t = analyzer.get_expr_type(expr)
    return (pointer_repr_optional(t) is not None
            or union_borrow_form(t) is not None)


def binds_owned_value(analyzer: 'ValueCategoryAnalyzer',
                      expr: TpyExpr) -> bool:
    """Whether a name bound from `expr` OWNS the object it holds, so its
    last use may move it: no leaf of it is shared storage (`origin`). The
    one ownership question every name binding (declaration, assignment,
    walrus, the bind-kind stamp) asks. An open `T` result may lend (at a
    reference instantiation), so a name bound from it borrows, as a bare
    `x: T` parameter does."""
    return not origin_lends_open(analyzer, expr)


def result_is_fresh(analyzer: 'ValueCategoryAnalyzer',
                    expr: TpyExpr) -> bool:
    """The augmented-assignment hold policy: whether `expr` is a value the
    statement itself creates and owns, so a part held once may be moved
    from. `origin` says what is NEW; every clause below states the policy
    on top of it."""
    e = expr
    while isinstance(e, TpyCoerce):
        # A coercion that builds a value builds one the statement owns.
        if e.coercion.builds_fresh_value:
            return True
        e = e.expr
    ops = call_operands(e)
    recv = (analyzer.get_expr_type(ops.obj)
            if ops is not None and ops.obj is not None else None)
    if (isinstance(e, (TpyUnaryOp, TpyBinOp)) and recv is not None
            and not answers_as_call(recv)):
        # A builtin type's operator is no call: the runtime builds its
        # result, which `origin` reads as new.
        ops = None
    if ops is not None:
        # A macro's rewrite is held through what it expands to.
        if isinstance(e, TpyCall) and e.macro_expansion is not None:
            return False
        fi = ops.fi.root
        # A builtin constructor may hand back its argument in place
        # (`int(x)`): only a user record's construction is known new.
        if fi.is_constructor or (isinstance(e, TpyCall)
                                 and fi.name == "__init__"):
            made = analyzer.get_expr_type(e)
            return isinstance(made, NominalType) and made.is_user_record
        # A bodyless binding hands back what its C++ returns, which may be
        # an operand or an element in place (`min(a, b, key=f)`,
        # `d.setdefault`); a protocol method's call runs a conformer's
        # body, as a bodied callee.
        if ((fi.body is None or not has_body(fi.body) or is_binding(fi))
                and not isinstance(unwrap_readonly(fi.return_type)
                                   if fi.return_type else None, OwnType)
                and not (recv is not None and is_protocol_type(
                    unwrap_qualifiers(recv)))):
            return False
    leaves = origin(analyzer, e)
    if len(leaves) != 1:
        return False
    (leaf,) = leaves
    # An open `T` result is a value at a value instantiation, as the
    # monomorphic twin returns it; an Optional or a union is left out (the
    # runtime's value-type trait answers a reference for one).
    if leaf.kind is OriginKind.OPEN:
        inst = analyzer.get_expr_type(e)
        return (inst is not None
                and not isinstance(unwrap_readonly(inst),
                                   (OptionalType, UnionType))
                and not return_type_is_cpp_ref(inst))
    # A pointer-form handle is held as the handle.
    return leaf.kind is OriginKind.NEW or lends_pointer_form_result(analyzer, e)


def call_value_optional(call: TpyExpr) -> 'OptionalType | None':
    """The pointer-repr Optional a call hands back WHOLE as a value
    (`call_hands_back_value`): the `std::optional<T>` a pointer-form holder
    lifts with `optional_to_ptr`. None for any other call."""
    if not call_hands_back_value(call):
        return None
    rt = unwrap_readonly(unwrap_ref_type(unwrap_send_sync(
        call.resolved_function_info.return_type)))
    if isinstance(rt, OwnType):
        rt = unwrap_readonly(rt.wrapped)
    return pointer_repr_optional(rt)


def call_result_holdable(analyzer: ValueCategoryAnalyzer,
                         expr: TpyExpr) -> bool:
    """Whether a holder that OUTLIVES the statement (a reseated pointer
    local, a reference binding) may keep this call's result by reference:
    the callee returns a C++ reference, and a borrow-declared call was not
    stamped a fresh value (`ResultForm.is_fresh`), whose reference may
    point into a temporary operand."""
    if isinstance(expr, TpyCallLike) and expr.result_form.is_fresh:
        return False
    if lends_a_fresh_result(analyzer, expr):
        return False
    return call_returns_cpp_ref(
        analyzer, getattr(expr, "resolved_function_info", None))


def binds_fresh_call_value(analyzer: 'ValueCategoryAnalyzer',
                           expr: TpyExpr) -> bool:
    """Whether a name bound from `expr` OWNS what it holds because `expr`
    is a borrow-declared call's value made from lent operands (`origin`'s
    COPY). Whether making that value copies an object the program still
    reaches is the binding's question (`origin_lends`, warned there); the
    bound name is no borrow afterwards, so a later sink moves it at its last
    use like any owned local."""
    return all(leaf.kind is OriginKind.COPY
               for leaf in origin(analyzer, expr))


def lends_a_fresh_result(analyzer: ValueCategoryAnalyzer,
                         expr: TpyExpr) -> bool:
    """Whether a call hands back a reference that may point into a fresh
    result of a borrow-declared call among what it lends
    (`k.ret(min(a, P(-8), key=f))`: the reference may be the temporary
    `P(-8)`). Read through the call's lending answer at its instantiated
    signature (`call_result_lenders`), recursively; a hoisted temporary
    lives only to the end of its block, so
    a holder declared outside it must not keep the reference."""
    while isinstance(expr, TpyCoerce):
        expr = expr.expr
    if isinstance(expr, (TpyFieldAccess, TpySubscript)):
        return lends_a_fresh_result(analyzer, expr.obj)
    if not isinstance(expr, (TpyCall, TpyMethodCall)):
        return False
    if expr.result_form.is_fresh:
        return True
    ops = call_operands(expr)
    # call_lends imports this module: a top-level import is a cycle.
    from .sema.call_lends import call_result_lenders
    sources = (call_result_lenders(ops.fi, analyzer.registry)
               if ops is not None else None)
    # Whole operands, not `lent_operands`' tuple-literal elements: a fresh
    # result inside a tuple literal is held by the tuple temporary, whose
    # lifetime is the temp-backing question, not this one.
    return bool(sources) and any(
        idx in sources and lends_a_fresh_result(analyzer, operand)
        for idx, operand in ops.indexed())


def call_result_is_reference(analyzer: ValueCategoryAnalyzer,
                             expr: TpyExpr) -> bool:
    """Whether this call's C++ result is a reference, which a mutable
    parameter binds in place: an lvalue result, or a borrow-declared call
    stamped a fresh value it hands back by reference (a reference into its
    operands). A value the callee hands back (`ResultForm.by_value`) binds
    no mutable reference. Not an ownership verdict: a holder that outlives
    the statement asks `call_result_holdable`. (The return SHAPE alone does
    not answer it: a container constructor's `-> list[T]` is a reference
    shape and an rvalue.)"""
    if isinstance(expr, TpyCallLike) and expr.result_form.by_value:
        return False
    if isinstance(expr, TpyCallLike) and expr.result_form.is_fresh:
        return True
    return (isinstance(expr, (TpyCall, TpyMethodCall))
            and not is_rvalue_source(analyzer, expr))


def declared_call_const(analyzer: ValueCategoryAnalyzer,
                        expr: TpyExpr) -> 'bool | None':
    """The const verdict of a borrow-declared call's result, or None when
    `expr` is not one. Sema folds it into the result TYPE (read-only exactly
    when a lent operand is), so every const reader asks this FIRST: the
    callee's `@readonly`, its receiver's const-ness and a reference-returning
    signature say nothing about a result that may be an argument
    (`ro.pick(x)` is as mutable as `x`)."""
    if not (isinstance(expr, TpyCallLike)
            and expr.result_form.is_declared):
        return None
    return isinstance(analyzer.get_expr_type(expr), ReadonlyType)


def return_type_is_cpp_ref(rt: 'TpyType | None') -> bool:
    """The return-SHAPE half of `call_returns_cpp_ref`, for a caller holding a
    composed return type rather than the callee's `FunctionInfo` (a generic
    record's re-resolved signature carries the raw `T`, which answers False
    here for a substitution that is in fact a reference)."""
    return returns_cpp_reference_shape(rt)


def getitem_call_of(expr: TpyExpr) -> 'FunctionInfo | None':
    """The `__getitem__` a subscript read calls (`TpySubscript.dunder`)
    when its result is NOT a C++ reference -- the reads whose consumption
    differs from a container element read (a by-value result is a
    temporary, a pointer-repr Optional one already borrow-form `T*`), so
    the borrow / storage and value-category classifiers treat them as the
    call they are. The callee as declared (`root`): its convention, not its
    substitution, is the C++ one. None for an element access (a winner
    declaring the contract reads the container's own storage element) and
    for a reference-returning read, which consumes as an element lvalue
    does."""
    if not isinstance(expr, TpySubscript):
        return None
    fi = expr.dunder(SubscriptDunder.GET)
    # The sync-call classifier, not the bare shape: a `Ref[T]` result at
    # `T = Own[X]` is still the stored `X&`, as the explicit call reads it.
    if (fi is None or element_access(expr, SubscriptDunder.GET) is not None
            or call_returns_cpp_ref(None, fi)):
        return None
    return fi.root


def property_getter_of(expr: TpyExpr) -> 'FunctionInfo | None':
    """The `@property` getter `expr` reads through, or None when it is not a
    property read.

    A read IS its getter call from the moment sema resolves it, so the
    question is about the resolved callee, never about the node kind. The
    predicate half lives on the node module (`is_property_getter_read`); this
    is the accessor over it, so the two cannot disagree about what a
    property read is.
    """
    return expr.resolved_function_info if is_property_getter_read(expr) else None


def getter_lends_storage(rt: 'TpyType | None') -> bool:
    """A getter result of type `rt` (at the read's instantiation) pointing
    into its receiver's storage: a pointer-repr Optional, a generic
    `T | None` included, or a pointer-variant union -- whatever C++
    convention the getter returns it by (`storage_ref_getter`)."""
    return (pointer_repr_optional(rt) is not None
            or union_borrow_form(rt) is not None)


def storage_ref_getter(fi: 'FunctionInfo') -> bool:
    """A `@property` getter that hands back its field's storage by
    reference (`property_getter_returns_storage_ref`): the C++ reference
    convention is the getter's signature, so it is asked of the DECLARED
    return, never a receiver's substitution of it -- a generic `T | None`
    getter returns its trait form at every instantiation."""
    return property_getter_returns_storage_ref(fi.root.return_type)


def storage_ref_getter_read(expr: TpyExpr) -> bool:
    """`storage_ref_getter` of the getter `expr` reads through."""
    fi = property_getter_of(expr)
    return fi is not None and storage_ref_getter(fi)


def property_access_returns_cpp_ref(analyzer: ValueCategoryAnalyzer,
                                    expr: TpyExpr) -> bool:
    """The return convention of ONE property read: does the getter hand its
    result back as a C++ lvalue reference into live storage, or by value?

    Two facts beyond the plain method convention. The storage-reference
    shapes (`property_getter_returns_storage_ref`) are spelled as the
    FIELD's storage reference where a method returns them by value. And a
    bare type-param return is spelled `val_or_ref_t<T>` -- `T&` at a
    reference argument, `T` by value at a value one -- so that convention is
    decided at the INSTANTIATION: it reads the composed property type sema
    substituted for this receiver (`get_expr_type` on the access node), not
    the declared `T`. Every other declared shape spells the same C++ at
    every instantiation and answers from the getter alone.

    The instantiation arm agrees with the emitter on every substitution it
    is asked about, but not by construction: the emitter spells
    `val_or_ref_t<T>` for EVERY open-`T` return, while `return_type_is_cpp_ref`
    subtracts Optional, Union and protocol. Nothing reaches the gap today:
    the READ does not lower at such an instantiation -- it is a located
    reject, `expr.method_call:method.record.<getter>` at a decl, the same
    one its plain-METHOD twin takes, pinned by
    `tests/cases/generics/error_open_t_property_optional_decl` -- and sema
    refuses the iterable itself before any for-each gate is asked.

    Whether the RECEIVER is a temporary is a separate question, and not this
    predicate's: a reference-returning getter answers True here however its
    receiver was obtained. `is_rvalue_source` asks both, which is what keeps
    a read off a temporary from binding a reference into it
    (`BUGS.md#readonly-borrow-of-temporary-receiver`).
    """
    fi = property_getter_of(expr)
    if fi is None:
        return False
    if storage_ref_getter(fi):
        return True
    if is_open_type_param_return(fi.return_type):
        return return_type_is_cpp_ref(analyzer.get_expr_type(expr))
    return call_returns_cpp_ref(analyzer, fi)


class AccessorTerms(NamedTuple):
    """What a resolved `@property` read is, in the two terms its consumers
    ask about. See `_accessor_terms` for why they are not one term."""
    fi: 'FunctionInfo'
    # The read renders as a C++ lvalue reference.
    returns_ref: bool
    # The result borrows the RECEIVER's storage -- wider than `returns_ref`.
    borrows_receiver: bool


def _accessor_terms(analyzer: 'ValueCategoryAnalyzer',
                    expr: TpyExpr) -> 'AccessorTerms | None':
    """The terms both accessor questions are built from, named once.

    Returns the terms for a resolved `@property` read, or `None` when `expr`
    is not one.

    The two are NOT the same question and must not be folded. `returns_ref`
    is the value CATEGORY: does the read render as a C++ lvalue reference,
    which is what decides whether a binding may bind `T&`. `borrows_receiver`
    is the LIFETIME question and is WIDER: a view return (`StrView`,
    `BytesView`, `Span[T]`) is a value the category rightly calls an rvalue
    while its payload still points into the receiver's storage, so it borrows
    although it is not a reference. Answering the lifetime question with the
    category is how a view getter off a temporary came to be stored into a
    field with no diagnostic.
    """
    fi = property_getter_of(expr)
    if fi is None:
        return None
    returns_ref = property_access_returns_cpp_ref(analyzer, expr)
    rt = unwrap_ref_type(fi.return_type)
    borrows = (returns_ref
               or getter_lends_storage(fi.return_type)
               or (not isinstance(rt, OwnType)
                   and rt is not None and is_borrowing_view_type(rt)))
    return AccessorTerms(fi, returns_ref, borrows)


def accessor_lends_receiver_storage(analyzer: 'ValueCategoryAnalyzer',
                                   expr: TpyExpr) -> bool:
    """`expr` is a `@property` read that hands back a BORROW of its
    receiver's storage -- a reference return, a storage-ref Optional/union,
    or a view whose payload points into the receiver.

    The LIFETIME term of `_accessor_terms`, on its own: a position asks it
    when what the read lends matters regardless of whether the receiver is
    alive (its const-ness, its identity), where `lends_from_dying_source`
    asks the pair.
    """
    terms = _accessor_terms(analyzer, expr)
    return terms is not None and terms.borrows_receiver


def accessor_returns_ref(analyzer: 'ValueCategoryAnalyzer',
                         expr: TpyExpr) -> bool:
    """`expr` is a `@property` read rendering as a C++ lvalue reference --
    the CATEGORY term of `_accessor_terms`, on its own."""
    terms = _accessor_terms(analyzer, expr)
    return terms is not None and terms.returns_ref


def lends_from_dying_source(analyzer: 'ValueCategoryAnalyzer',
                            expr: TpyExpr) -> bool:
    """`expr` hands back a BORROW of storage that dies at the end of the
    statement -- an accessor read off a temporary receiver.

    A minted result may be OWNED by the binding; a borrow of dying storage
    may not, since what the callee lends can OUTLIVE its receiver (a
    global, a longer-lived object) and CPython aliases it. The predicate
    reports the FACT (a `match` subject's place root reads it); whether the
    borrow outlives the storage is the lifetime checkers' to warn -- sema's
    *Result borrows from temporary* warning, MIR -- as for the spelled
    method twin, never a refusal.

    The reads that keep pointing into such storage lend it too: a field or
    element read through one (`mk().ch.sub`) whose type may hold a pointer
    or is a reference type -- a scalar or an owned leaf is copied out --
    found on the place walk (`const_place`), and a select with such an
    arm. A getter read through one borrows it when it borrows its
    receiver.
    """
    e = peel_coerce(expr)
    if isinstance(e, (TpyFieldAccess, TpySubscript)):
        # A coercion that copies the field (`_coercion_copies`) hands on
        # the field's own value, so the field's type decides; any other one
        # -- a view or an address of it (`str_to_strview`,
        # `record_to_const_ptr`) -- may point into the storage, so its
        # coerced type decides too.
        if (all(t is not None and leaves_hold_no_pointer(t)
                for t in _handed_on_types(analyzer, expr))
                or (isinstance(e, TpySubscript)
                    and is_rvalue_source(analyzer, e))):
            # Copied out, or a fresh value (a slice).
            return False
    # Typed by nothing, no handle ends the walk: what a `Ptr` or a view in
    # dying storage points at may be that storage.
    return const_place(expr, lambda _e: None,
                       lambda node, _stepped: _dying_node(analyzer, node))


def _handed_on_types(analyzer: 'ValueCategoryAnalyzer',
                     expr: TpyExpr) -> list['TpyType | None']:
    """The types whose values `expr` hands on from the read under its
    coercions: the read's own, and the result of every coercion in the stack
    that does not copy its operand (`_coercion_copies`)."""
    types = []
    while isinstance(expr, TpyCoerce):
        if not _coercion_copies(expr):
            types.append(analyzer.get_expr_type(expr))
        expr = expr.expr
    types.append(analyzer.get_expr_type(expr))
    return types


def _coercion_copies(expr: 'TpyCoerce') -> bool:
    """A coercion whose result is a value of its own, never pointing into
    its operand (its rule's `OperandStorage.COPIES`: a built value, a
    numeric widening, the store into `Any`, a cell that owns its contents;
    or `STATIC`, a view of static storage)."""
    return expr.coercion.operand_storage in (OperandStorage.COPIES,
                                             OperandStorage.STATIC)


def borrowing_ctor_arg(call: TpyExpr) -> TpyExpr | None:
    """The operand a BORROWING CONSTRUCTOR lends its result: the first
    argument of the address-taking `Ptr[T](x)`, of a borrowing view's
    constructor (`StrView(s)`, `Span[T](xs)`) and of a `@value_ptr_coercion`
    callee (`take_ptr(x)`, whose `Ptr[T]` parameter takes `x`'s address).
    None for any other call -- `Ptr[T]()` included, which points nowhere."""
    if not isinstance(call, TpyCall) or not call.args:
        return None
    ct = call.call_type
    if ct is not None and (isinstance(ct, PtrType)
                           or is_borrowing_view_type(ct)):
        return call.args[0]
    fi = call.resolved_function_info
    if fi is not None and fi.value_ptr_coercion:
        return call.args[0]
    return None


def _dying_node(analyzer: 'ValueCategoryAnalyzer', node: TpyExpr) -> bool:
    """One node of `lends_from_dying_source`'s place walk: a getter read
    borrowing a receiver that is a temporary or itself dying storage, or a
    select with a dying arm."""
    if isinstance(node, TpyIfExpr):
        return (lends_from_dying_source(analyzer, node.then_expr)
                or lends_from_dying_source(analyzer, node.else_expr))
    if isinstance(node, TpyBinOp) and node.op in ("&&", "||"):
        if not is_bool_type(analyzer.get_expr_type(node)):
            return (lends_from_dying_source(analyzer, node.left)
                    or lends_from_dying_source(analyzer, node.right))
        return False
    terms = _accessor_terms(analyzer, node)
    if terms is None or not terms.borrows_receiver:
        return False
    return (is_rvalue_source(analyzer, node.obj)
            or lends_from_dying_source(analyzer, node.obj))


def owner_finalized(analyzer: ValueCategoryAnalyzer, owner: TpyExpr) -> bool:
    """Whether the object `owner` (a field's receiver) defines `__del__`
    in its class chain: its finalizer reads its fields after a read."""
    t = analyzer.get_expr_type(owner)
    rec = (analyzer.registry.get_record_for_type(
        unwrap_own(unwrap_readonly(unwrap_ref_type(t))))
        if t is not None else None)
    return rec is not None and analyzer.registry.has_finalizer(rec)


def finalized_on_path(analyzer: ValueCategoryAnalyzer, expr: TpyExpr) -> bool:
    """Whether any owner on place path `expr` -- the object of each of its
    field and element steps -- defines `__del__` (`owner_finalized`): that
    finalizer reads the path after the read."""
    while isinstance(expr, (TpyFieldAccess, TpySubscript)):
        expr = peel_coerce(expr.obj)
        if owner_finalized(analyzer, expr):
            return True
    return False


def open_type_param_call_result(call: 'TpyExpr | None',
                                t: 'TpyType | None') -> bool:
    """A call whose result is a still-open `T` its callee declares bare
    (`returns_open_type_param`): `val_or_ref_t<T>`, a reference at a
    reference instantiation and the value at a value one -- the borrow
    form, as an open-T tuple element's."""
    if not isinstance(call, (TpyCall, TpyMethodCall)):
        return False
    return open_type_param_result_of(call.resolved_function_info, t)


def open_type_param_result_of(fi: 'FunctionInfo | None',
                              t: 'TpyType | None') -> bool:
    """Whether callee `fi`'s result of type `t` is a still-open `T` it
    declares bare (`returns_open_type_param`)."""
    if t is None or not isinstance(unwrap_readonly(unwrap_ref_type(
            unwrap_send_sync(t))), TypeParamRef):
        return False
    return fi is not None and returns_open_type_param(fi.root)


def _open_param_result_lends(analyzer: ValueCategoryAnalyzer,
                             expr: TpyExpr) -> 'list[TpyExpr] | None':
    """The operands an open-T call result (`open_type_param_call_result`)
    may be a reference into: the call's lending answer at its instantiated
    signature (`call_result_lenders`), every operand where the callee
    records none. None for any other expression,
    a coercion that builds a fresh value among them."""
    while (isinstance(expr, TpyCoerce)
           and not expr.coercion.builds_fresh_value):
        expr = expr.expr
    if not open_type_param_call_result(expr, analyzer.get_expr_type(expr)):
        return None
    return call_result_lent_operands(analyzer, expr)


def call_result_lent_operands(analyzer: ValueCategoryAnalyzer,
                              expr: TpyExpr) -> 'list[TpyExpr] | None':
    """The operands a call's result may point into: its lending answer at
    the instantiated signature (`call_result_lenders`), every operand where
    the callee records none. None when `expr` is not a resolved call."""
    ops = call_operands(expr)
    if ops is None:
        return None
    if ops.fi.root.return_borrows_from is None:
        return list(o for _, o in ops.indexed())
    # call_lends imports this module: a top-level import is a cycle.
    from .sema.call_lends import call_result_lenders
    lenders = call_result_lenders(ops.fi, analyzer.registry)
    return [o for i, o in ops.indexed() if i in lenders]


def lends_pointer_whole(analyzer: ValueCategoryAnalyzer, expr: TpyExpr, *,
                        names: bool = False) -> bool:
    """Whether `expr` evaluates to a non-owning pointer to storage it does
    not own on EVERY path: each non-None leaf of a select (`select_arms`)
    is one (`_lends_pointer_leaf`)."""
    expr = peel_coerce(expr)
    arms = select_arms(expr, leaves=True)
    if arms is None:
        return _lends_pointer_leaf(analyzer, expr, names=names)
    live = [peel_coerce(a) for a in arms
            if not isinstance(peel_coerce(a), TpyNoneLiteral)]
    return bool(live) and all(_lends_pointer_leaf(analyzer, a, names=names)
                              for a in live)


def _lends_pointer_leaf(analyzer: ValueCategoryAnalyzer, expr: TpyExpr, *,
                        names: bool) -> bool:
    """One non-select operand of `lends_pointer_whole`: a `Ptr` value, a
    pointer-form Optional name, a borrowing await, or a pointer borrow form
    a call / dunder / subscript lends. A storage getter (its C++ result is
    the field's `std::optional<H>&`) is storage, not pointer form. Shape
    only: whether what it points at outlives the statement is
    `durable_place`'s answer."""
    if storage_ref_getter_read(expr):
        return False
    t = analyzer.get_expr_type(expr)
    if t is not None and isinstance(unwrap_qualifiers(t), PtrType):
        return True
    if isinstance(expr, TpyName):
        # Only as an arm of a checked select receiver (`names`): counting
        # a step off the name itself turns an element read through a
        # nullable container into a view of a dying copy.
        return (names and pointer_repr_optional(t) is not None
                and not reads_storage_form_optional(analyzer, expr))
    if isinstance(expr, TpyAwait):
        return bool(expr.await_result_is_borrow) and (
            pointer_repr_optional(t) is not None)
    return lends_pointer_form_result(analyzer, expr)


def _step_indirection(analyzer: ValueCategoryAnalyzer,
                      expr: TpyExpr) -> TpyExpr | None:
    """The non-owning indirection a FIELD / ELEMENT / DEREF step `expr`
    goes through -- a `Ptr` (or a pointer borrow form lent on every path)
    for any step, a borrowing view only for a non-slice element step that
    hands back a reference -- or None when the step stays in its
    receiver's own storage."""
    if (isinstance(expr, TpyCoerce)
            and expr.coercion.name == "deref_to_target"):
        return expr.expr if lends_pointer_whole(analyzer, expr.expr) else None
    if not isinstance(expr, (TpyFieldAccess, TpySubscript)):
        return None
    if isinstance(expr, TpyFieldAccess) and expr.hidden_call is not None:
        return None
    obj = peel_coerce(expr.obj)
    if lends_pointer_whole(analyzer, obj):
        return obj
    if (isinstance(expr, TpySubscript)
            and not isinstance(expr.index, TpySlice)
            and expr.slice_function_info is None
            and indirection_referent_readonly(
                analyzer.get_expr_type(obj)) is not None):
        getitem = getitem_call_of(expr)
        if getitem is None or call_returns_cpp_ref(analyzer, getitem):
            return obj
    return None


def durable_place(analyzer: ValueCategoryAnalyzer, e: TpyExpr) -> bool:
    """Whether `e` reaches storage that outlives its statement. An
    ALLOW-list: a name (a local, a parameter, a global), a field or element
    of a durable place, the pointee of a step through a durable
    indirection, or a call that hands back no fresh object and whose every
    operand reaching storage (`_reaches_storage`, its receiver included) is
    durable by this same rule. A call or constructor result object, a
    temporary argument, anything else, is not."""
    if isinstance(e, TpyCoerce):
        if e.coercion.builds_fresh_value:
            return False
        ind = _step_indirection(analyzer, e)
        return durable_place(analyzer, ind if ind is not None else e.expr)
    e = peel_coerce(e)
    arms = select_arms(e, leaves=True)
    if arms is not None:
        return all(durable_place(analyzer, a) for a in arms
                   if not isinstance(peel_coerce(a), TpyNoneLiteral))
    if isinstance(e, TpyName):
        return True
    if isinstance(e, TpyNamedExpr):
        return durable_place(analyzer, e.value)
    if isinstance(e, TpyAwait):
        call = peel_coerce(e.value)
        return (bool(e.await_result_is_borrow)
                and call_operands(call) is not None
                and _operands_durable(analyzer, call))
    if isinstance(e, TpyFieldAccess) and e.hidden_call is not None:
        return _call_durable(analyzer, e.hidden_call)
    ind = _step_indirection(analyzer, e)
    if ind is not None:
        return durable_place(analyzer, ind)
    if call_operands(e) is not None:
        return _call_durable(analyzer, e)
    if isinstance(e, (TpyFieldAccess, TpySubscript)):
        return durable_place(analyzer, e.obj)
    return False


def _call_durable(analyzer: ValueCategoryAnalyzer, call: TpyExpr) -> bool:
    """`durable_place` of a call: no fresh result object, every operand
    reaching storage durable."""
    if (not lends_pointer_whole(analyzer, call)
            and is_rvalue_source(analyzer, call)):
        return False
    return _operands_durable(analyzer, call)


def _operands_durable(analyzer: ValueCategoryAnalyzer,
                      call: TpyExpr) -> bool:
    ops = call_operands(call)
    return ops is not None and all(
        durable_place(analyzer, o) for _, o in ops.indexed()
        if _reaches_storage(analyzer, o))


def _reaches_storage(analyzer: ValueCategoryAnalyzer, o: TpyExpr) -> bool:
    """An operand a call result may point into: one with a leaf that is a
    reference or may point (`leaves_hold_no_pointer`) -- a `Ptr`, a view,
    a tuple holding either or a reference."""
    t = analyzer.get_expr_type(o)
    return t is not None and not leaves_hold_no_pointer(t)


def pointee_step(analyzer: ValueCategoryAnalyzer, expr: TpyExpr) -> bool:
    """Whether a FIELD / ELEMENT / DEREF step names the pointee's storage
    rather than part of its receiver: it goes through a non-owning
    indirection (`_step_indirection`) rooted in a durable place
    (`durable_place`). A step through an indirection rooted anywhere else
    is an ordinary step of its receiver."""
    ind = _step_indirection(analyzer, expr)
    return ind is not None and durable_place(analyzer, ind)


def _chain_pointer_step(analyzer: ValueCategoryAnalyzer,
                        expr: TpyExpr) -> TpyExpr | None:
    """The outermost FIELD / ELEMENT / DEREF step of `expr` or of the
    receiver chain it reads its value through (`ptr(h).h2.o`) that goes
    through a non-owning indirection (`_step_indirection`), or None."""
    for step in trace(expr).steps:
        if (step.kind not in (StepKind.COERCE, StepKind.FIELD,
                              StepKind.INDEX)
                or (step.kind is StepKind.FIELD
                    and step.node.hidden_call is not None)):
            # A getter, a walrus or an await reads a value of its own.
            return None
        if _step_indirection(analyzer, step.node) is not None:
            return step.node
    return None


def step_off_temporary(analyzer: ValueCategoryAnalyzer,
                       expr: TpyExpr) -> bool:
    """Whether `expr` reads its value through a pointer step
    (`_chain_pointer_step`) that is no pointee step: an ordinary step of
    its receiver, rooted in a temporary (`ptr(mk()).h2.o`)."""
    step = _chain_pointer_step(analyzer, expr)
    return step is not None and not pointee_step(analyzer, step)


def reads_through_pointee(analyzer: ValueCategoryAnalyzer,
                          expr: TpyExpr) -> bool:
    """Whether `expr` reads its value through a pointee step
    (`_chain_pointer_step`, `pointee_step`): `ptr(h).a`, `ptr(h).a.b`."""
    step = _chain_pointer_step(analyzer, expr)
    return step is not None and pointee_step(analyzer, step)


def pointer_result_lenders(analyzer: ValueCategoryAnalyzer,
                           call: TpyExpr) -> 'frozenset[int] | None':
    """For a call handing back a `Ptr` or a borrowing view its callee
    records no lend for: the operand positions (-1 the receiver) it may
    point into, every operand reaching storage (`_reaches_storage`). None
    for any other expression."""
    if (call_result_lent_operands(analyzer, call) != []
            or indirection_referent_readonly(
                analyzer.get_expr_type(call)) is None):
        return None
    ops = call_operands(call)
    assert ops is not None
    return frozenset(i for i, o in ops.indexed()
                     if _reaches_storage(analyzer, o))


def place_dies(analyzer: ValueCategoryAnalyzer, expr: TpyExpr) -> bool:
    """Whether `expr`'s storage dies with its statement: an rvalue, or a
    member or element read off one (a container's `operator[]` hands back
    an lvalue whose owner still dies with the statement). An open-T call
    result is a reference into the operands it lends at a reference
    instantiation, so it dies exactly when one of them does; a member read
    off one (`f(x).a`, an attribute of T's protocol bound) still answers
    dying -- the lowering refuses every such read before a verdict asks.
    A reference element of a call's borrow-form tuple (`pointer_leaf_tuple`)
    is the object it points to, not the tuple's storage."""
    while True:
        lent = _open_param_result_lends(analyzer, expr)
        if lent is not None:
            return any(place_dies(analyzer, o) for o in lent)
        if pointer_leaf_tuple(expr, analyzer) is not None:
            # The element is the pointee, not part of the dying tuple; what
            # the tuple's operands lend is kept by their own hands.
            return False
        if pointee_step(analyzer, expr):
            return False
        if is_rvalue_source(analyzer, expr):
            return True
        if not isinstance(expr, (TpySubscript, TpyFieldAccess)):
            return False
        expr = expr.obj


def _select_is_rvalue(analyzer: ValueCategoryAnalyzer, expr: TpyExpr,
                      a: TpyExpr, b: TpyExpr, *,
                      held_first: bool = False) -> bool:
    """A select of arms `a` and `b`. `held_first`: an and/or, whose `?:`
    reads its left operand as itself or through the temp holding it -- an
    lvalue either way."""
    first = is_rvalue_source(analyzer, a)
    second = is_rvalue_source(analyzer, b)
    result_type = analyzer.get_expr_type(expr)
    if result_type is not None and result_type.is_value_type():
        return second or (first and not held_first)
    return first and second


def is_rvalue_source(analyzer: ValueCategoryAnalyzer, expr: TpyExpr) -> bool:
    """Check if an expression produces an rvalue (a fresh value / temporary).

    Rvalues: constructor calls, Own[T] returns, literals, binop/unop results,
    field access on rvalue objects (member of temporary).
    Lvalues (borrow-aliases): variable names, field access on lvalues,
    subscript, function/method returning T&, a non-value ternary or and/or
    select with at least one lvalue operand, and a value one with no
    rvalue operand.
    """
    # Names are lvalues (either pointer-locals, params, or globals)
    if isinstance(expr, TpyName):
        return False
    # A walrus DENOTES its target: the expression is that binding, whatever
    # the value it was given. Reading it as a fresh value would take a copy
    # away from the name the same statement just bound.
    if isinstance(expr, TpyNamedExpr):
        return False
    # Field access: rvalue iff the object is rvalue (member of temporary).
    # A `__getattr__` access keeps the field-access node kind but RENDERS as
    # a method call, so it takes the accessor's return CONVENTION, as a
    # getter read does: a reference it hands back is existing storage
    # whatever its receiver -- off a temporary it is a borrow of DYING
    # storage (`lends_from_dying_source`), never a fresh value to own.
    if isinstance(expr, TpyFieldAccess):
        if expr.enum_member_of is not None:
            return True  # an enum member is a constant, no storage
        hidden = expr.hidden_call
        if hidden is not None:
            return not call_returns_cpp_ref(analyzer,
                                            hidden.resolved_function_info)
        if pointee_step(analyzer, expr):
            # The step names the pointee's storage, never a fresh value.
            return False
        return is_rvalue_source(analyzer, expr.obj)
    # Subscript into containers is an lvalue (returns T&).
    # Exceptions: slice calls (e.g. list_stepped_slice) and user-record
    # __getitem__ calls may return by value (e.g. a pointer-repr Optional
    # returns T*) -- both follow the resolved callee's convention.
    if isinstance(expr, TpySubscript):
        if expr.slice_function_info is not None:
            return not call_returns_cpp_ref(analyzer, expr.slice_function_info)
        getitem = getitem_call_of(expr)
        if getitem is not None:
            return not call_returns_cpp_ref(analyzer, getitem)
        return False
    # A select. A non-value one is an lvalue unless BOTH arms are fresh: a
    # fresh arm beside an lvalue arm is emplaced into a hoisted slot. A
    # value one is the C++ `?:` of one class type: a prvalue as soon as
    # either arm is one (the lvalue arm is copied into it), else an lvalue
    # naming one of the arms' objects.
    if isinstance(expr, TpyIfExpr):
        return _select_is_rvalue(analyzer, expr, expr.then_expr,
                                 expr.else_expr)
    if isinstance(expr, TpyBinOp) and expr.op in ("&&", "||"):
        result_type = analyzer.get_expr_type(expr)
        if not is_bool_type(result_type):
            return _select_is_rvalue(analyzer, expr, expr.left, expr.right,
                                     held_first=True)
    # An awaited borrow-returning coroutine hands back a pointer into
    # caller-durable storage -- an lvalue alias, like the sync
    # borrow-returning call arm below. Owned results stay rvalues. The
    # fact is stamped on the node by sema's await analysis (the callee's
    # declared-return form), never re-derived here.
    if isinstance(expr, TpyAwait):
        return not expr.await_result_is_borrow
    # An arithmetic binop/unaryop resolved to a dunder follows the method's
    # return convention, like the method-call and subscript arms: a
    # borrow-returning `__add__`/`__neg__` aliases an operand, it does not
    # create a value.
    if isinstance(expr, TpyBinOp) and expr.resolved_binop is not None:
        return not call_returns_cpp_ref(analyzer, expr.resolved_binop.method)
    if isinstance(expr, TpyUnaryOp) and expr.resolved_unaryop is not None:
        return not call_returns_cpp_ref(analyzer, expr.resolved_unaryop.method)
    # Constructor calls, literals, ops are rvalues.
    if isinstance(expr, (TpyIntLiteral, TpyFloatLiteral, TpyStrLiteral,
                         TpyBoolLiteral, TpyNoneLiteral,
                         TpyBinOp, TpyUnaryOp)):
        return True
    if isinstance(expr, CONTAINER_LITERAL_NODES):
        return True
    if isinstance(expr, TpyMethodCall):
        # A declared-borrow method's call: sema decided, as for a free
        # binding's call below.
        if expr.result_form.is_declared:
            return expr.result_form is not ResultForm.BORROW
        terms = _accessor_terms(analyzer, expr)
        if terms is not None:
            # A getter handing back a C++ reference hands back existing
            # storage whatever its receiver: off a temporary, what it lends
            # may outlive the receiver (a global), so it is a borrow of
            # dying storage (`lends_from_dying_source`), never a fresh value
            # a sink may own or move from. The CATEGORY term is the narrow
            # one -- see `_accessor_terms`.
            return not terms.returns_ref
        return not call_returns_cpp_ref(analyzer, expr.resolved_function_info)
    # Coercions: a rule that builds a fresh value yields a prvalue whatever the
    # source was; every other rule renders the inner through, so it inherits
    # the inner's category.
    if isinstance(expr, TpyCoerce):
        if expr.coercion.builds_fresh_value:
            return True
        if pointee_step(analyzer, expr):
            return False
        return is_rvalue_source(analyzer, expr.expr)
    # Function calls
    if isinstance(expr, TpyCall):
        # `cast(T, x)` renders its argument.
        if expr.cast_operand is not None:
            return is_rvalue_source(analyzer, expr.cast_operand)
        fi = expr.resolved_function_info
        # A callable value reached through an expression (`cbs[i](x)`,
        # `make()(x)`) hands back what its contract declares.
        if not isinstance(expr.func, TpyName):
            return (fi is None or not fi.is_callable_value
                    or not call_returns_cpp_ref(analyzer, fi))
        # A declared-borrow binding's call: sema decided, from its lent
        # arguments, whether it hands back one of them or a fresh value.
        if expr.result_form.is_declared:
            return expr.result_form is not ResultForm.BORROW
        # Record constructors -> rvalue
        if analyzer.registry.get_record(expr.func_name):
            return True
        # Generic type constructors -> rvalue
        if expr.call_type is not None:
            return True
        # A function's call, a nested def's and a callable value's
        # included (the registry knows only module-level names); a builtin
        # sema renders itself (`cast` from `Any`) is by value.
        if (analyzer.registry.get_function(expr.func_name) is not None
                or (fi is not None and not fi.special_handling)):
            return not call_returns_cpp_ref(analyzer, fi)
        return True  # Default: treat unknown calls as rvalue
    return True  # Default: rvalue


def _iter_overloads(t: 'TpyType | None',
                    registry: Any) -> 'list[FunctionInfo]':
    """The `__iter__` overloads `t`'s class declares; a container literal
    not decided yet asks the container it spells."""
    if not isinstance(t, TpyType):
        return []
    if isinstance(t, OwnType):
        t = t.wrapped
    record = registry.get_record_for_type(bound_as_spelled(t, lists=True))
    if record is None:
        return []
    return record.get_method_overloads("__iter__")


def consuming_iter_of(t: 'TpyType | None', registry: Any) -> 'FunctionInfo | None':
    """The `__iter__(self: Own[Self])` overload of `t`'s class: iterating a
    value of `t` the caller gives up hands over the elements it owns. A
    container literal not decided yet asks the container it spells; a
    readonly value has none (its storage is not the caller's to give up)."""
    return next((fi for fi in _iter_overloads(t, registry)
                 if fi.is_consuming), None)


def own_iter_source(expr: TpyExpr) -> 'TpyName | None':
    """The name an explicit `own_iter(name)` call (`TpyCall.
    consuming_iter_fi`) gives up to its consuming `__iter__`, or None for
    any other expression: iterating the call is a consuming iteration of
    that name."""
    if (not isinstance(expr, TpyCall) or expr.consuming_iter_fi is None
            or not isinstance(expr.args[0], TpyName)):
        return None
    return expr.args[0]


def consuming_only(t: 'TpyType | None', registry: Any) -> bool:
    """`t`'s class has a consuming `__iter__` (`consuming_iter_of`) and no
    lending one: a value of `t` is iterated only by giving it up."""
    overloads = _iter_overloads(t, registry)
    return bool(overloads) and all(fi.is_consuming for fi in overloads)


def consuming_only_message(display: str) -> str:
    """The diagnostic for a value of a consuming-only type (`consuming_only`)
    iterated or lent while the caller keeps it."""
    return (f"'{display}' can only be iterated once it is given up: its only "
            f"__iter__ consumes")


def handed_over_iter(analyzer: ValueCategoryAnalyzer, source: TpyExpr, *,
                     dead: bool) -> 'FunctionInfo | None':
    """The consuming `__iter__` through which `source`, at an owning element
    slot, hands its elements over: `source` is given up -- a name at its last
    use (`dead`, the caller's movability verdict) or a fresh temporary -- and
    its type defines one. None when the source keeps its elements."""
    if not (dead or (not isinstance(source, TpyName)
                     and is_rvalue_source(analyzer, source))):
        return None
    return consuming_iter_of(analyzer.get_expr_type(source),
                             analyzer.registry)


def for_source_is_rvalue(stmt: TpyForEach,
                         analyzer: ValueCategoryAnalyzer) -> bool:
    """What a `for` head ITERATES is a fresh value rather than existing
    storage.

    One question, one answer, for every layer that has to place the loop's
    source: the THIR for-each route (which spells the capture `auto` or
    `auto&`) and the resumable-frame prescan (for which it is half of
    "does the frame have to own this source"). A layer that re-derives it
    from node kinds disagrees with the other about a slice or a ternary, and
    the frame then lends out elements of storage it does not hold.

    The question is about the source AS WRITTEN. A route that WRAPS the
    source (`own_iter(std::move(xs))` at a container's last use) builds a
    fresh value out of an lvalue; that is a transformation downstream of this
    verdict, and the arm that performs it says so about its own product.
    """
    return is_rvalue_source(analyzer, stmt.iterable)


def for_hands_source_over(stmt: TpyForEach) -> bool:
    """Sema hands a `for` head's source over to its consuming `__iter__`
    (`consuming_iter_fi`: a name at its last use, a fresh record, an
    explicit `own_iter(x)`): each element moves into the loop variable,
    which keeps nothing of the source."""
    src = peel_coerce(stmt.iterable)
    return stmt.consuming_iter_fi is not None or (
        isinstance(src, TpyCall) and src.consuming_iter_fi is not None)


def peel_coerce(e: TpyExpr) -> TpyExpr:
    """The expression under any stack of TpyCoerce wrappers and of the
    `typing.cast` calls that hand back their argument as it is."""
    while True:
        under = e.expr if isinstance(e, TpyCoerce) else past_cast(e)
        if under is e:
            return e
        e = under


def peeled_read(e: TpyExpr) -> TpyExpr:
    """`peel_coerce(e)`, a rebinding walrus there being the read of its name
    (`as_name_read`): the value a reader classifying `e` sees."""
    return as_name_read(peel_coerce(e))


def const_place(expr: TpyExpr, type_of: "ExprTypeOf",
                const_node: Callable[[TpyExpr, bool], bool],
                const_referent: Callable[[TpyExpr], bool] = lambda _h: False) -> bool:
    """Whether the place `expr` is const, walked toward its root. A step
    taken through an indirection (a `Ptr` dereference, a borrowing-view
    element) ends the walk with the handle's referent access
    (`handle_referent_const`): readonly protects what holds a handle, not
    what it points at. Every other step -- a field, an owning container's
    element -- is storage of what it is taken off, so the place is const
    when a node the walk reaches is: `const_node(node, stepped)` is the
    consumer's verdict for one node (`stepped` once it is reached through a
    step rather than being `expr` itself). A subscript through class code
    is its `__getitem__` call (`class_getitem_const`)."""
    stepped = False
    while True:
        referent = deref_step_const(expr, type_of, const_referent)
        if referent is not None:
            return referent
        expr = peel_coerce(expr)
        if const_node(expr, stepped):
            return True
        if not isinstance(expr, (TpyFieldAccess, TpySubscript)):
            return False
        declared = class_getitem_const(expr, type_of)
        if declared is not None:
            return declared
        referent = handle_referent_const(expr.obj, type_of, const_referent)
        if referent is not None:
            return referent
        expr, stepped = expr.obj, True


def class_getitem_const(expr: TpyExpr, type_of: "ExprTypeOf") -> bool | None:
    """The access of a subscript through class code (a record's
    `__getitem__` declaring no element access), which is that call: its
    declared result access (`call_result_const`), None when the result
    follows the receiver -- the receiver's access then answers, as for an
    element -- or when `expr` reads an element."""
    if not isinstance(expr, TpySubscript):
        return None
    fi = expr.dunder(SubscriptDunder.GET)
    if fi is None or element_access(expr, SubscriptDunder.GET) is not None:
        return None
    recv = type_of(expr.obj)
    if recv is None or not answers_as_call(recv):
        return None
    return result_access_const(fi, type_of(expr), lambda: None)


def deref_step(expr: TpyExpr) -> 'TpyCoerce | None':
    """The deref coercion in `expr`'s coercion stack (`x: A = m._a` on
    `_a: Ptr[A]`), whose operand is the handle; None for none."""
    while isinstance(expr, TpyCoerce):
        if expr.coercion.name == "deref_to_target":
            return expr
        expr = expr.expr
    return None


def deref_step_const(expr: TpyExpr, type_of: "ExprTypeOf",
                      const_referent: Callable[[TpyExpr], bool]) -> bool | None:
    """A deref coercion over a handle is a step through that handle
    (`deref_step`), so it ends `const_place`'s walk with the handle's
    referent access; None when the coercion stack has no such step."""
    step = deref_step(expr)
    if step is None:
        return None
    return handle_referent_const(step.expr, type_of, const_referent)


def handle_referent_const(handle: TpyExpr, type_of: "ExprTypeOf",
                          const_referent: Callable[[TpyExpr], bool]) -> bool | None:
    """Whether what the handle `handle` points at is const
    (`indirection_referent_readonly` of its type), None when it is no
    handle. `const_referent` is the consumer's verdict a handle's type
    cannot carry: a `*args` pack the body leaves unmutated is emitted over
    const elements (`varargs<const T>`) though its declared type is not."""
    referent = indirection_referent_readonly(type_of(handle))
    if referent is None:
        return None
    return referent or const_referent(peel_coerce(handle))


def receiver_const(recv: TpyExpr, type_of: "ExprTypeOf",
                   place_const: Callable[[TpyExpr], bool],
                   const_referent: Callable[[TpyExpr], bool] = lambda _h: False) -> bool:
    """Whether the object a member call runs on is const: a handle receiver
    is dereferenced by the call, so its referent's access; any other
    receiver is the place it names (`place_const`)."""
    referent = handle_referent_const(recv, type_of, const_referent)
    if referent is not None:
        return referent
    return place_const(recv)


def call_result_const(call: TpyMethodCall, type_of: "ExprTypeOf",
                      place_const: Callable[[TpyExpr], bool],
                      const_referent: Callable[[TpyExpr], bool] = lambda _h: False) -> bool:
    """Whether a method call's result is const: its callee's declared
    result access (sema typed the call off it), or, for a callee declaring
    its whole result as following the receiver, the receiver's
    (`receiver_const`) -- C++ picks the clone by it, whichever clone sema
    resolved. A borrowing VIEW whose elements so follow
    (`dict_values[K, auto_readonly[V]]`) counts though readonly does not
    attach to a view: its elements are the receiver's storage, and the C++
    overload set hands a const receiver a const view."""
    return bool(result_access_const(
        call.resolved_function_info, type_of(call),
        lambda: receiver_const(call.receiver, type_of, place_const,
                               const_referent)))


def result_access_const(fi: 'FunctionInfo | None',
                        result_type: 'TpyType | None',
                        receiver: Callable[[], bool | None]) -> bool | None:
    """The one result-access rule of a call (`call_result_const`) and of a
    subscript through class code (`class_getitem_const`): const when sema
    typed the result readonly or the callee declares it so; else, when the
    whole result follows the receiver, the receiver's access (`receiver`,
    None when the caller's walk answers it); else mutable."""
    if isinstance(result_type, ReadonlyType) or declared_result_readonly(fi):
        return True
    return receiver() if result_access_follows_receiver(fi) else False


def result_access_follows_receiver(fi: 'FunctionInfo | None') -> bool:
    """Whether a method's result takes its receiver's access, so a const
    receiver makes it const (`call_result_const`): its whole result follows
    the receiver, or it is a borrowing view whose elements do. Any other
    result's access is its declared type's, whatever it borrows."""
    return result_follows_receiver_root(fi) or (
        fi is not None and bool(fi.root.following_components)
        and is_borrowing_view_type(unwrap_ref_type(fi.return_type)))


def const_storage_source(analyzer: ValueCategoryAnalyzer, expr: TpyExpr, *,
                         root_const: Callable[[str], bool],
                         name_const: Callable[[str], bool]) -> bool:
    """True when `expr` reads from a const-bound storage location, so
    element addresses derived from it come out `const T*`: an lvalue chain
    (field / subscript, arbitrarily deep) rooted at a name `root_const`
    answers for (a const receiver, param or local), a bare name
    `name_const` answers for, or a call whose result is const
    (`call_result_const`) and lends storage: a borrowing view, or a
    reference.

    The name sets are the caller's environment: the body emitter's scope
    and a resumable frame's builder bind different ones, and this is the
    one rule both read."""
    if const_place(expr, analyzer.get_expr_type, lambda e, stepped: (
            stepped and isinstance(e, TpyName) and root_const(e.name))):
        return True
    declared = declared_call_const(analyzer, expr)
    if declared is not None:
        return declared
    if isinstance(expr, TpyMethodCall) and expr.obj is not None:
        fi = expr.resolved_function_info
        # A `@property` getter over a container field is the member read
        # one spelling over (`property_access_returns_cpp_ref`: storage-ref
        # Optional / union returns are references into the field too).
        lends = fi is not None and (
            is_borrowing_view_type(unwrap_ref_type(fi.return_type))
            or property_access_returns_cpp_ref(analyzer, expr)
            or call_returns_cpp_ref(analyzer, fi))
        return (declared_result_readonly(fi)
                or lends and call_result_const(
                    expr, analyzer.get_expr_type,
                    lambda e: const_storage_source(
                        analyzer, e, root_const=root_const,
                        name_const=name_const)))
    if isinstance(expr, TpyName):
        return name_const(expr.name)
    return False


def const_indirect_local(analyzer: ValueCategoryAnalyzer,
                         target_type: TpyType | None,
                         init: TpyExpr | None, stmt: Any = None, *,
                         storage_const: Callable[[TpyExpr], bool],
                         name_const: Callable[[str], bool]) -> bool:
    """Whether a local should use const indirection (const T* or const T&):
    it is derived from a ReadonlyType source -- an Optional whose inner is
    readonly (None-seeded from a readonly param), an init sema types
    readonly, an annotated Optional local sema's var_types holds readonly --
    or from const storage (`storage_const`, the caller's
    `const_storage_source`), or it aliases a name `name_const` answers for.
    The name sets are the caller's environment (see
    `const_storage_source`)."""
    if isinstance(target_type, OptionalType) and isinstance(target_type.inner, ReadonlyType):
        return True
    if init is not None:
        sema_type = analyzer.get_expr_type(init)
        if isinstance(sema_type, ReadonlyType):
            return True
    # For annotated Optional locals, sema var_types may hold
    # OptionalType(ReadonlyType(T)) even when stmt.type is plain Optional[T].
    if stmt is not None:
        sema_var_type = analyzer.var_types.get(stmt)
        if (isinstance(sema_var_type, OptionalType)
                and isinstance(sema_var_type.inner, ReadonlyType)):
            return True
    # A call's result access is its callee's declared one (the raw sema type
    # above); one whose callee declares that its whole result follows the
    # receiver is const on a const receiver, which C++ overload resolution
    # picks whichever clone sema resolved. An element of a const-rooted
    # container is const storage.
    if isinstance(init, TpyMethodCall):
        return call_result_const(init, analyzer.get_expr_type, storage_const)
    if isinstance(init, TpySubscript):
        declared = class_getitem_const(init, analyzer.get_expr_type)
        if declared is not None:
            return declared
        if receiver_const(init.obj, analyzer.get_expr_type, storage_const):
            return True
    # An alias of a const source must also bind const, else a mutable
    # reference/pointer would be taken from a const source. Sound because a
    # const source is declared readonly, which refuses a write through the
    # alias.
    # Covers the pointer-local (Optional) branch, which the T&-branch
    # call-site propagation does not reach.
    return isinstance(init, TpyName) and name_const(init.name)


def unpack_source_const_slots(value: TpyExpr,
                              name_const: Callable[[str], bool]) -> bool:
    """True when a tuple unpack's source has const-typed borrow slots: a
    name `name_const` answers for (a deep-const declared param, a
    synthesized for-loop tuple iterating a const-bound source). Drives the
    unpacked locals' `const T*` / `const T&` spelling, which binding from a
    const slot needs. The name set is the caller's environment."""
    return isinstance(value, TpyName) and name_const(value.name)


def is_value_emit_rvalue(analyzer: ValueCategoryAnalyzer, expr: TpyExpr) -> bool:
    """Rvalue source that renders as a value (not a `T*`), so a
    pointer-form Optional sink needs to materialize a named slot before
    taking address. Container/comprehension/generator literals plus
    rvalue field accesses (`temp.field` on a moved-from object) are the
    exhaustive set under the pointer-repr-Optional outer guard at the
    pointer-local init and rebind sites.
    """
    return isinstance(expr, CONTAINER_LITERAL_NODES) or (
        isinstance(expr, TpyFieldAccess) and is_rvalue_source(analyzer, expr))


def head_kept_argument(analyzer: ValueCategoryAnalyzer, arg: TpyExpr, *,
                       borrows: bool = False) -> bool:
    """Whether a compound statement's head keeps argument (or receiver)
    `arg` until the statement ends -- with `borrows`, or `arg` borrows out
    of what it keeps -- (sema's `keep_head_arguments` verdict)."""
    return arg in analyzer.head_kept_args or (
        borrows and arg in analyzer.head_kept_borrows)


def head_enclosed_root(analyzer: ValueCategoryAnalyzer, e: TpyExpr) -> bool:
    """Whether `e` is a head's fresh object a name the statement binds and
    reads after it borrows (sema's `enclose_head_roots` verdict): storage
    the enclosing scope holds."""
    return e in analyzer.head_enclosed_roots


def frame_receiver_temp(obj: TpyExpr, analyzer: ValueCategoryAnalyzer) -> bool:
    """A generator method's receiver a frame keeps by reference, seated on a
    named local by the call (`Counter __tmp_N = Counter(..); __tmp_N.each()`):
    a constructor rvalue of a record."""
    if not isinstance(obj, TpyCall):
        return False
    fi = obj.resolved_function_info
    return (fi is not None and fi.is_constructor
            and is_rvalue_source(analyzer, obj)
            and isinstance(analyzer.get_expr_type(obj), NominalType))


def materializing_temp_source(a: TpyExpr, analyzer) -> bool:
    """Whether this expression MATERIALIZES a fresh object whose lifetime the
    enclosing statement bounds, restricted to the shapes that can occupy a
    generator/coroutine factory's borrowed slot (a non-value ref /
    readonly-ref param, or the storage a borrowing-view param aliases).
    The frame borrows past the statement, so every such temporary must
    materialize as a named scope-local.

    A `str` / `bytes` LITERAL counts: its own render is a view over static
    storage, but the frame that receives it must still hold a named local, and
    a str-family argument is the one place where the OWNED form of the hoisted
    local differs from what the argument position renders. Scalar literals
    (int / float / bool) are omitted -- the only slots they reach are the
    primitive ones the frame rule excludes anyway."""
    if isinstance(a, CONTAINER_LITERAL_NODES):
        return True
    if isinstance(a, TpyIfExpr) or (isinstance(a, TpyBinOp)
                                    and a.op in ("&&", "||")):
        # A ternary picks one of its operands, as Python's and/or does: over
        # two existing objects it is an lvalue the frame binds in place.
        return is_rvalue_source(analyzer, a)
    if isinstance(a, (TpyBinOp, TpyUnaryOp, TpyFString,
                      TpyStrLiteral, TpyBytesLiteral, TpyTypeParamConstruct)):
        return True
    if isinstance(a, TpyCoerce):
        # A Ptr deref coercion is an lvalue; every other coercion produces
        # a temporary.
        return not isinstance(a.actual_type, PtrType)
    if isinstance(a, (TpyCall, TpyMethodCall, TpySubscript)):
        # A subscript is the `__getitem__` call it renders.
        fi = (a.dunder(SubscriptDunder.GET) if isinstance(a, TpySubscript)
              else a.resolved_function_info)
        if (fi is not None and fi.return_type is not None
                and is_open_type_param_return(fi.return_type)):
            # An open `T` result (`val_or_ref_t<T>`) is a reference at a
            # reference instantiation: nothing materializes.
            return False
        if borrowing_view_result(analyzer.get_expr_type(a)):
            # A view points into what it views: it holds no storage of its
            # own for a statement to keep.
            return False
        return is_rvalue_source(analyzer, a)
    return False


def borrowing_view_result(t: 'TpyType | None') -> bool:
    """Whether a call result of type `t` is a borrowing view (`StrView`,
    `BytesView`, `Span[T]`, a user type declaring itself one)."""
    if t is None:
        return False
    t = unwrap_readonly(unwrap_ref_type(unwrap_send_sync(t)))
    return isinstance(t, PendingViewType) or is_borrowing_view_type(t)


def method_owner_type(call: TpyMethodCall,
                      written: 'TpyType | None') -> 'TpyType | None':
    """THE type method resolution ran method call `call` on: the type its
    Deref chain reaches (`deref_receiver_type`: a `Ptr`, `Box` or `Rc`
    receiver's pointee), else the written receiver's type `written`, an
    unproven Optional's payload -- qualifiers stripped."""
    t = call.deref_receiver_type or written
    if t is None:
        return None
    t = unwrap_qualifiers(t)
    return unwrap_qualifiers(t.inner) if isinstance(t, OptionalType) else t


def is_iterator_protocol(t: 'TpyType | None') -> bool:
    """Whether `t` is the `typing.Iterator` protocol -- the declared return
    of a frame factory or combinator, or the type of a handle bound from
    one (a concrete frame included: it is a subtype of the protocol)."""
    if not isinstance(t, TpyType):
        return False
    t = unwrap_readonly(unwrap_ref_type(unwrap_send_sync(t)))
    return (isinstance(t, NominalType) and t.is_protocol
            and t.qualified_name() == qnames.ITERATOR)


def frame_factory_callee(fi: 'FunctionInfo | None') -> bool:
    """Is this callee a call whose result may hold its reference-typed
    arguments past the statement?

    A TPy callee returning `typing.Iterator` may: a generator's frame holds
    them, and a non-generator's iterator (`iter(xs)` handed out by a nested
    def or an `__iter__`) iterates over them. The fact is the CALLEE's, so
    it must not depend on how the call was resolved: `is_generator` answers
    through the root, from the expanded body -- a `typing.overload` copy's
    own body is the implementation's. `@native` / `@cpp_template` callees
    are excluded: their `Iterator[T]` returns are C++ combinator objects
    (map / zip / filter / iter). The lowering's `_genfac_like_call`
    delegates to this, so the two cannot drift."""
    if fi is None or is_binding(fi):
        return False
    return fi.is_generator or is_iterator_protocol(fi.return_type)


def iterator_source_callee(fi: 'FunctionInfo | None') -> bool:
    """Does this callee hand back an ITERATOR over its arguments -- a frame
    factory, or a lazy combinator (`zip`, `enumerate`, `reversed`, ...)?
    Both keep their reference-typed arguments alive for as long as the
    result is driven, so where the result is held by a frame, the arguments
    must be too. Same declared-return test as `frame_factory_callee`, without
    its native / template exclusion: a C++ combinator object retains exactly
    as a frame does."""
    if fi is None:
        return False
    if frame_factory_callee(fi):
        return True
    return is_iterator_protocol(getattr(fi, "return_type", None))


def param_type_can_lend(ptype: TpyType, *, callables: bool = True,
                        pointers: bool = False) -> bool:
    """Whether an argument at a parameter of this type can be storage a
    callee's result borrows: a reference type or open `T` (passed by
    reference), a view, a `str` / `bytes` view parameter, a `String`
    (passed by reference, so a view of its buffer can be lent), a `*args`
    pack, a tuple with a borrowing element -- and, unless `callables` is
    off, a callable, whose environment may hold references. With
    `pointers`, also a value holding a pointer (a `Ptr`): what a body-less
    binding's result may point into. The generator
    frame's captures and the undeclared callee default read it; the
    `result=` "borrow" validation admits a by-reference owned leaf beside
    it."""
    t = unwrap_readonly(unwrap_ref_type(unwrap_send_sync(ptype)))
    return (not t.is_value_type() or binds_buffer_view(t)
            or is_borrowing_view_type(t) or is_varargs(t)
            or is_string_type(unwrap_qualifiers(t))
            or (isinstance(t, TupleType) and t.has_borrowing_element())
            or (callables and (isinstance(t, CallableType) or is_fn_type(t)))
            or (pointers and not holds_no_pointer(t)))


def frame_param_lends(ptype: TpyType) -> bool:
    """Whether a generator or coroutine frame holding a parameter of this
    type borrows its argument: it can lend (`param_type_can_lend`) and the
    frame does not hold its own copy (`frame_owns_param_copy`: a `str` /
    `bytes` is copied in, a `String` held by value). A callable is held by
    value. The frame's copy of a tuple with a borrowing element still
    points at the caller's storage through that element."""
    bare = unwrap_readonly(unwrap_ref_type(ptype))
    return (param_type_can_lend(ptype, callables=False)
            and (not frame_owns_param_copy(ptype)
                 or (isinstance(bare, TupleType)
                     and bare.has_borrowing_element())))


def protocol_slot(ptype: TpyType | None) -> NominalType | None:
    """The protocol a parameter names: a bare (or `readonly[P]` / `Send[P]`)
    protocol, `@dynamic` or structural; None for anything else.

    `Own[P]` (`::tpy::make_adapter<Base>` / `std::make_unique`) and the
    `Optional[P]` / protocol-union parameters are not protocol parameters
    here: their renders (typed null, `&(...)` address-of, `optional_to_ptr`)
    are the borrow pointer's.

    An `Own[...]` TYPE ARG (`Iterable[Own[T]]`, a `T_p&&` forwarding-ref
    slot) is a structural slot like any other: whether its argument is
    handed over (the container itself, moved) or lent is the argument's
    record, read by the one argument conversion at an owning element slot
    (`owning_element_slot`), not by a protocol pre-arm.
    """
    if not isinstance(ptype, TpyType):
        return None
    u = peel_param_wrappers(ptype)
    if isinstance(u, OwnType) or not is_protocol_type(u):
        return None
    return u


DeclaredOf = Callable[[str], 'TpyType | None']


def param_written(fi: 'FunctionInfo | None', index: int) -> bool:
    """The callee may write through parameter `index`
    (`param_may_be_written`); an unresolved callee writes nothing."""
    if fi is None:
        return False
    if fi.root.mutated_params is None and 0 <= index < len(fi.params):
        # A write reaches the caller only through a reference leaf (an
        # open type parameter may be one) or a handle with a mutable
        # referent (`Ptr[T]`, a mutable `Span[T]`).
        ptype = unwrap_qualifiers(fi.params[index].type)
        if (not contains_reference_type(ptype)
                and indirection_referent_readonly(ptype) is not False):
            return False
    return param_may_be_written(fi, index)


def is_generic_protocol(slot: TpyType | None) -> bool:
    """Whether `slot` names a protocol (`protocol_slot`) with type arguments
    (`Iterable[T]`, a user `Adder[T]`)."""
    proto = protocol_slot(slot)
    return proto is not None and bool(proto.type_args)


def protocol_binding(fi: FunctionInfo | None) -> bool:
    """The callee is a binding (`is_binding`): its
    protocol parameter takes no fresh argument as the concrete twin's, since
    what a binding does with a handed-over rvalue is not a modelled fact.
    The one answer every `protocol_twin_slot` reader passes as `binding`."""
    return fi is not None and is_binding(fi)


def protocol_twin_slot(slot: TpyType | None, arg: TpyExpr | None,
                       analyzer: 'ValueCategoryAnalyzer | None',
                       declared_of: 'DeclaredOf | None', *,
                       frame: bool, writes: bool,
                       binding: bool) -> TpyType | None:
    """The type a structural protocol parameter `slot` holds at
    argument `arg`: its concrete twin, the argument's own held type -- a
    literal as its base type, a `str` / `bytes` local's pending view as the
    owned type its declaration names. Any other slot, or an argument with
    no type (no `analyzer`), is the slot itself; so is an argument that
    conforms by its bound rather than by a type of its own (a protocol,
    `Any`, a callable's template parameter) and, at a generator or
    coroutine factory (`frame`), an open `T`, which the frame holds through
    its own trait; an iterable (`_bound_by_iteration`); and, at a call
    whose callee writes the parameter (`writes`, `param_written`), a value
    of a builtin type (`str`, `StrView`, a number): its C++ type spells
    none of the protocol's methods, so its rows keep it, refusing what
    they cannot bind. A record value the callee writes takes its twin's
    copy, as an unwritten one does, bound by the parameter's `T_p&&` as a
    frame factory's deduced parameter binds it.

    A generic protocol (`Iterable[T]`, a user `Adder[T]`) is the slot
    itself too, but for a reference-type object read in place
    (`_twin_in_place`), which binds every protocol, generic or not, as its
    twin does. A fresh argument (`_twin_fresh`: a comprehension, a literal,
    a range, a call result) takes its twin too, but only at a callee with a
    body: a binding (`binding`, `protocol_binding`) keeps its own rows,
    since what it does with a handed-over rvalue is not a modelled fact.
    That is the one thing the answer reads of the callee, and it is a
    signature fact, so it does not depend on which body sema reached
    first.

    The one answer sema's loans, the frame hoist and the lowering's slot
    read: the lowering only refines it with the facts it alone has (a
    narrowed read's payload, a number literal's default int).

    A name whose declared type (`declared_of`; None where the asker has no
    binding scope) is an Optional or a union is asked at that type, not at
    a narrowed read's: the lowering may hand the whole binding over (a
    union narrowed by assignment installs no member alias), so the answer
    may keep a loan the lowering does not need, never drop one it does."""
    proto = protocol_slot(slot)
    if (proto is None or is_dyn_protocol(proto)
            or arg is None or analyzer is None):
        return slot
    type_of = analyzer.get_expr_type
    at = type_of(arg)
    while (isinstance(arg, TpyCoerce) and isinstance(at, TpyType)
           and is_protocol_type(unwrap_readonly(at))):
        # A coercion into the protocol types the argument as the protocol:
        # the twin is what it coerces.
        arg = arg.expr
        at = type_of(arg)
    if not isinstance(at, TpyType):
        return slot
    at = held_type(at)
    name = peel_coerce(arg)
    whole = (declared_of(name.name) if declared_of is not None
             and isinstance(name, TpyName) else None)
    if isinstance(at, PendingContainerType) and isinstance(whole, TpyType):
        # A literal-seeded local's read is still typed by its literal; the
        # binding holds the container its declaration settled on.
        at = held_type(whole)
    if isinstance(name, TpyListComprehension) and is_array(at):
        # A constant-trip comprehension's fixed-bound array is a declaration's
        # optimization; at a parameter it builds its list, as at its twin's.
        at = make_list(unwrap_readonly(at.type_args[0]))
    in_place = (_twin_in_place(proto, arg, at, analyzer)
                or (not binding
                    and _twin_fresh(proto, arg, at, analyzer, frame)))
    if not in_place and (
            is_generic_protocol(proto) or not _has_twin(at, frame) or (
            writes and not frame and at.is_value_type()
            # No TypeDef fact says a type's C++ spells its methods as
            # members; a user record's class is the one that does.
            and not (isinstance(at, NominalType) and at.is_user_record))):
        return slot
    if isinstance(whole, TpyType) and isinstance(
            peel_binding(whole), (OptionalType, UnionType)):
        at = peel_binding(whole)
    return at


def instantiated_slot(slot: TpyType | None, arg: TpyExpr | None,
                      analyzer: 'ValueCategoryAnalyzer | None', *,
                      frame: bool, binding: bool) -> TpyType | None:
    """The type parameter `slot` holds at argument `arg`, as a callee
    reads it (`frame`: a generator or coroutine factory's): a structural
    protocol at its concrete twin (`protocol_twin_slot`), an open `T` at
    the argument's own type where it has one, any other slot as it is."""
    if slot is None:
        return None
    t = protocol_twin_slot(slot, arg, analyzer, None, frame=frame,
                           writes=False, binding=binding)
    bare = unwrap_readonly(unwrap_ref_type(unwrap_send_sync(t)))
    if (isinstance(bare, TypeParamRef) and arg is not None
            and analyzer is not None):
        return analyzer.get_expr_type(arg) or t
    return t


def _twin_in_place(proto: NominalType, arg: TpyExpr, t: TpyType,
                   analyzer: 'ValueCategoryAnalyzer') -> bool:
    """Argument `arg` of held type `t` binds protocol `proto` in place, as
    its twin's reference parameter binds it: a reference-type object
    (`_reference_object`) the argument does not build (`is_rvalue_source`),
    whatever the callee (a runtime binding's parameter binds the lvalue as
    a TPy body's twin does). At an owning element slot
    (`owning_element_slot`) a container handed over (`owning_arg`) is moved
    in itself; a lent one binds in place as anywhere else."""
    if (owning_element_slot(proto, analyzer.registry)
            and settled_owning_arg(analyzer, arg) is OwningArg.HANDED_OVER):
        return False
    return (_reference_object(t, records=True)
            and not is_rvalue_source(analyzer, arg))


def _twin_fresh(proto: NominalType, arg: TpyExpr, t: TpyType,
                analyzer: 'ValueCategoryAnalyzer', frame: bool) -> bool:
    """Argument `arg` of held type `t` is a fresh value (`is_rvalue_source`)
    a TPy body's protocol parameter takes as its concrete twin's parameter
    takes it: a reference-type object the call builds, or a value with a
    twin of its own. Not at an owning element slot (`owning_arg` decides
    that), nor for a value of the `str` / `bytes` family (its view slot is
    its own step) or a borrowing view."""
    if (owning_element_slot(proto, analyzer.registry)
            or not is_rvalue_source(analyzer, arg)):
        return False
    bare = unwrap_qualifiers(t)
    if has_view_param_form(bare) or is_borrowing_view_type(bare):
        return False
    if _reference_object(t, records=True):
        return True
    # A frame holding a fresh value by value would move-construct its member
    # from the parameter, a move the frame's hold of the argument avoids.
    return not frame and t.is_value_type() and _has_twin(t, frame)


class OwningArg(Enum):
    """What an argument at an owning element slot is (`owning_arg`)."""
    # A container the caller gives up, moved in whole: the callee consumes it.
    HANDED_OVER = "handed_over"
    # An iterator object written as the argument, passed as itself.
    ITERATOR = "iterator"
    # Storage the caller keeps: its elements are copied (warned).
    LENT = "lent"


def settled_owning_arg(analyzer: 'ValueCategoryAnalyzer',
                       arg: TpyExpr) -> OwningArg:
    """`owning_arg` as settlement recorded it on the argument's record
    (`SourceRecord.handover`) once published -- what the lowering reads,
    which `recorded_handover` asserts exists -- else as the walk asks
    it."""
    recorded = analyzer.recorded_handover(arg)
    return recorded if recorded is not None else owning_arg(analyzer, arg)


def owning_arg(analyzer: 'ValueCategoryAnalyzer',
               arg: TpyExpr) -> OwningArg:
    """THE verdict on argument `arg` of an owning element slot: handed over
    where the caller gives the container up -- a name whose binding owns
    its storage (`read_owns_storage`, the one ownership input) read at its
    last use, or a fresh temporary -- and its type has a consuming
    `__iter__` (`handed_over_iter`); an iterator object written as the
    argument, or a binding of one, is passed as itself
    (`iteration_object`); anything else is lent. Settlement stores the
    answer on the argument's record (`SourceRecord.handover`), which the
    lowering reads; a reader during the walk asks it here
    (`read_owns_storage` says which ownership fact the walk has)."""
    src = peel_coerce(arg)
    dead = (isinstance(src, TpyName) and analyzer.read_owns_storage(src)
            and analyzer.is_last_use(src))
    # A readonly object is never handed over, by a holder or a temporary.
    if (analyzer.read_gives(src)
            and handed_over_iter(analyzer, src, dead=dead) is not None):
        return OwningArg.HANDED_OVER
    if iteration_object(analyzer, src):
        return OwningArg.ITERATOR
    return OwningArg.LENT


def iteration_object(analyzer: 'ValueCategoryAnalyzer', arg: TpyExpr) -> bool:
    """Argument `arg` is an iterator object rather than a container: its
    type is no reference-type object (`_reference_object`) nor a protocol
    other than an iterator one, so an iterating slot takes it as it is (a
    generator, a generator expression, an iteration adapter, a view)."""
    t = analyzer.get_expr_type(peel_coerce(arg))
    if not isinstance(t, TpyType):
        return False
    t = unwrap_readonly(unwrap_ref_type(unwrap_send_sync(unwrap_own(t))))
    if is_protocol_type(t) and not is_iterator_protocol(t):
        return False
    return not _reference_object(t, records=True)


def _reference_object(t: TpyType, *, records: bool) -> bool:
    """`t` is a reference-type object of a type of its own: a builtin
    container, `bytearray` (the bytes family's one reference type) or,
    with `records`, a user record. A pending literal, a lazy repeat or a
    generator object is not one yet."""
    if (not isinstance(t, NominalType) or t.is_value_type()
            or isinstance(t, (PendingContainerType, ListRepeatType,
                              ConcreteFrameType))):
        return False
    td = type_def_of(t)
    return td is not None and (
        td.category in RUNTIME_CONTAINER_CATEGORIES
        or td.category is TypeCategory.BYTES
        or (records and t.is_user_record))


def held_type(t: TpyType) -> TpyType:
    """The type a binding of `t` holds, a literal as its base type and a
    pending `str` / `bytes` view as the owned type its family names."""
    t = peel_binding(t)
    if isinstance(t, LiteralType):
        t = t.base_type
    if isinstance(t, PendingViewType):
        t = t.family.owned_type
    return t


def _has_twin(t: TpyType, frame: bool) -> bool:
    """Whether an argument of (held) type `t` binds a protocol slot as a
    concrete twin of its own type: not where it conforms by its bound (a
    protocol, `Any`, a callable's template parameter, and at a frame an
    open `T`, which the frame holds through its own trait), nor where it
    is bound as an iterable (`_bound_by_iteration`)."""
    # The registry's category covers every protocol, @dynamic or not, and a
    # builtin stub's type whose `is_protocol` flag is not set.
    td = type_def_of(t) if isinstance(t, NominalType) else None
    return not (
        (td is not None and td.category is TypeCategory.PROTOCOL)
        or isinstance(t, (AnyType, CallableType)) or is_fn_type(t)
        or (frame and isinstance(t, TypeParamRef))
        or _bound_by_iteration(t, frame))


def _bound_by_iteration(t: TpyType, frame: bool) -> bool:
    """An argument a protocol slot binds in place as an iterable rather
    than as a held value of a type of its own (generic protocols and
    iterables are their own step): a reference-type iterable -- a builtin
    container (a container literal still pending its element type, a lazy
    repeat), `bytearray`, a generator object or expression -- which its
    twin would bind in place too. A value-type iterable (a range, a span)
    is held as its twin holds it, a copy."""
    if isinstance(t, (PendingContainerType, ListRepeatType,
                      ConcreteFrameType, GenExprType)):
        return True
    td = type_def_of(t) if isinstance(t, NominalType) else None
    if td is None:
        return False
    # Value-type iterables no row takes at their own type, bound in place
    # instead: a dict view (BUGS.md#protocol-twin-dict-view-no-row) and a
    # `*args` pack at a frame member
    # (BUGS.md#protocol-twin-frame-varargs-no-row).
    if td.category is TypeCategory.DICT_VIEW or (
            frame and td.category is TypeCategory.VARARGS):
        return True
    return _reference_object(t, records=False)


def frame_temp_arg_source(a: TpyExpr, ptype: 'TpyType | None',
                          analyzer) -> 'TpyExpr | None':
    """The SOURCE expression a TEMPORARY argument to a generator/coroutine
    factory materializes, and which must therefore be hoisted to a named local
    of the block that owns the handle -- or None when nothing is owed.

    THE INVARIANT: a frame never receives a temporary. Whatever a frame does
    with an argument -- keep a `T&`, keep a view whose VALUE is a borrow, copy
    it into an owned field -- it does it after the full expression that built
    the argument has ended, so every argument it is handed must already be a
    named local (or, for an inline `await`, a slot of the awaiter's own frame).
    That is one rule over every slot, and it needs no taxonomy of which C++
    shapes alias their source: the hoist is what makes the question moot.

    Three slots are excluded, none by type taxonomy: a PRIMITIVE param
    (register-sized, trivially copyable, nothing to borrow), a `Ptr[T]` param
    (a pointer VALUE the frame copies -- what it points at is the caller's
    problem, and naming the pointer pins nothing the pointee did not already
    outlive) and an `Own[T]` param (the frame takes ownership -- the temporary
    moves in, which is exactly what an unnamed rvalue is for). One SOURCE is
    excluded too: a `str` / `bytes` LITERAL at a view slot (`str`, `StrView`,
    `bytes`, `BytesView`) is a view over static storage that outlives any
    frame, and hoisting it would only buy an owned copy. At a protocol slot
    the frame deduces its member from the literal itself: a `str` literal
    binds its static array by reference, and a `bytes` literal is an owned
    prvalue the frame takes by value -- neither references a temporary.
    Everything else hoists: the hoisted local is then passed through the
    same per-param coercion the argument already went through, so an owning
    sink still moves, a borrowing sink still views, and a value sink still
    copies.

    Two callers ask: the lowering rows that BUILD the hoist
    (`frame_temp_arg_slot`, which adds the storage type on top), and the sema
    dangling-borrow warnings, which must not fire where the hoist has already
    pinned the storage. Both must read one answer -- a second copy of this
    shape rule is how a warning and a hoist drift into disagreeing about the
    same argument. `frame_temp_elem_plan` applies this same rule to the
    elements of a tuple-literal argument.

    A structural protocol parameter holds its concrete twin
    (`protocol_twin_slot`): the twin's slot answers, and a twin the frame
    holds by value (`frame_param_lends`) takes the prvalue itself. A fresh
    container an owning element slot takes over hoists too: the call moves
    it from the local (its record moves it)."""
    ptype = _frame_twin(a, ptype, analyzer)
    pt = unwrap_ref_type(ptype) if isinstance(ptype, TpyType) else None
    if pt is None:
        return None
    if unwrap_optional_own(unwrap_readonly(pt)) is not None:
        return None
    bare = unwrap_readonly(unwrap_send_sync(pt))
    if is_primitive_type(bare) or isinstance(bare, PtrType):
        return None
    src = peel_coerce(a)
    if (isinstance(src, (TpyStrLiteral, TpyBytesLiteral))
            and (_view_slot(bare) or is_protocol_type(bare))):
        return None
    arms = select_arms(src)
    if arms is not None:
        # A select is the arm it picks: a temporary only where some arm is
        # one (a select of existing views or of literals binds in place).
        return (src if any(frame_temp_arg_source(arm, ptype, analyzer)
                           is not None for arm in arms) else None)
    if not materializing_temp_source(src, analyzer):
        return None
    return src


def select_arms(e: TpyExpr, *, leaves: bool = False
                ) -> 'tuple[TpyExpr, ...] | None':
    """The operands a ternary or an `and` / `or` may evaluate to; with
    `leaves`, through nested selects (and conversions of them) down to the
    operands that are none. None for an expression that is no select."""
    if isinstance(e, TpyIfExpr):
        arms = (e.then_expr, e.else_expr)
    elif isinstance(e, TpyBinOp) and e.op in ("&&", "||"):
        arms = (e.left, e.right)
    else:
        return None
    if not leaves:
        return arms
    return tuple(leaf for arm in arms
                 for leaf in (select_arms(peel_coerce(arm), leaves=True)
                              or (arm,)))


def _frame_twin(a: TpyExpr, ptype: 'TpyType | None',
                analyzer) -> 'TpyType | None':
    """The slot a frame holds argument `a` of parameter `ptype` at:
    a structural protocol's concrete twin (`protocol_twin_slot`), None
    where that twin is held by value; any other slot as it is."""
    # A temporary names no binding: no declared type refines it. A
    # generator or coroutine factory always has a body, so it is never a
    # binding (`protocol_binding`) and a fresh argument takes its twin.
    twin = protocol_twin_slot(ptype, a, analyzer, None,
                              frame=True, writes=False, binding=False)
    if twin is ptype:
        return ptype
    return twin if frame_param_lends(twin) else None


def _view_slot(bare: TpyType) -> bool:
    """A slot a str / bytes argument binds as a VIEW (`std::string_view` /
    `::tpy::BytesView`), which a literal fills without a copy."""
    return (is_str_type(bare) or is_str_view_type(bare)
            or is_bytes_type(bare) or is_bytes_view_type(bare))


class FrameTempElem(NamedTuple):
    """One temporary ELEMENT of a tuple-literal argument that a
    frame-capturing call owes a named local: it sits at
    `holder.elements[path[-1]]` (`path` locates it inside the argument),
    materializes `source` and fills element slot `slot`; `owned` is the
    local's storage type once a lowering row has spelled it."""
    path: tuple[int, ...]
    holder: TpyTupleLiteral
    source: TpyExpr
    slot: TpyType
    owned: 'TpyType | None' = None


def frame_temp_elem_plan(a: TpyExpr, ptype: 'TpyType | None',
                         analyzer) -> tuple[FrameTempElem, ...]:
    """Every temporary element of tuple-literal argument `a` that a
    generator/coroutine factory keeps past the statement:
    `frame_temp_arg_source`'s rule applied to each element the tuple only
    borrows (`TupleType.element_borrows`) -- the frame holds the tuple
    itself by value, and an owned element owes nothing. A non-literal
    element at a nested tuple slot has no hoist render, so it owes none."""
    out: list[FrameTempElem] = []
    for leaf in tuple_literal_elems(
            a, _frame_twin(a, ptype, analyzer)) or ():
        if not TupleType.element_borrows(_bare_slot(leaf.slot)):
            continue
        src = frame_temp_arg_source(leaf.elem, leaf.slot, analyzer)
        if src is not None:
            out.append(FrameTempElem(leaf.path, leaf.holder, src, leaf.slot))
    return tuple(out)


class TupleLiteralElem(NamedTuple):
    """One leaf element of a tuple literal filling a tuple slot: it sits at
    `holder.elements[path[-1]]` (`path` locates it inside the whole
    literal) and fills element slot `slot`, as written; `under_readonly`
    says an enclosing tuple slot is `readonly[...]`."""
    path: tuple[int, ...]
    holder: TpyTupleLiteral
    elem: TpyExpr
    slot: TpyType
    under_readonly: bool = False


def _bare_slot(t: TpyType) -> TpyType:
    return unwrap_readonly(unwrap_ref_type(unwrap_send_sync(t)))


def _is_readonly_slot(t: 'TpyType | None') -> bool:
    return (isinstance(t, TpyType)
            and isinstance(unwrap_ref_type(unwrap_send_sync(t)), ReadonlyType))


def tuple_literal_elems(expr: TpyExpr, slot: 'TpyType | None'
                        ) -> 'tuple[TupleLiteralElem, ...] | None':
    """The leaf elements of `expr` when it is a tuple literal filling a
    tuple slot of its arity -- a nested literal at a nested tuple slot is
    expanded in place -- or None for any other shape."""
    lit = peel_coerce(expr)
    if not isinstance(lit, TpyTupleLiteral) or not isinstance(slot, TpyType):
        return None
    bare = _bare_slot(slot)
    if (not isinstance(bare, TupleType)
            or len(bare.element_types) != len(lit.elements)):
        return None
    out: list[TupleLiteralElem] = []
    _collect_tuple_literal_elems(lit, bare, (), _is_readonly_slot(slot), out)
    return tuple(out)


def _collect_tuple_literal_elems(lit: TpyTupleLiteral, bare: TupleType,
                                 path: tuple[int, ...], under_readonly: bool,
                                 out: 'list[TupleLiteralElem]') -> None:
    for i, (elem, et) in enumerate(zip(lit.elements, bare.element_types)):
        inner = peel_coerce(elem)
        et_bare = _bare_slot(et)
        if (isinstance(inner, TpyTupleLiteral) and isinstance(et_bare, TupleType)
                and len(et_bare.element_types) == len(inner.elements)):
            _collect_tuple_literal_elems(
                inner, et_bare, path + (i,),
                under_readonly or _is_readonly_slot(et), out)
        else:
            out.append(TupleLiteralElem(path + (i,), lit, elem, et,
                                        under_readonly))


ExprTypeOf = Callable[[TpyExpr], "TpyType | None"]


def slot_declared_type(expr: TpyExpr, local_type: Callable[[str], "TpyType | None"],
                       type_of: ExprTypeOf, record_of: Callable[[NominalType], Any]
                       ) -> "TpyType | None":
    """The declared type of the C++ slot a name or field access reads: a
    name's local or parameter type (`local_type`; a module global is None),
    a field's declaration on its record, which may be Optional where sema
    narrowed the read. None for every other expression.

    Unlike lowering's `_declared_type`, a name falls back to nothing, not
    to sema's type: callers ask whether the slot itself is declared so."""
    if isinstance(expr, TpyName):
        return local_type(expr.name)
    if not isinstance(expr, TpyFieldAccess):
        return None
    obj_type = slot_declared_type(expr.obj, local_type, type_of, record_of)
    if obj_type is None:
        obj_type = type_of(expr.obj)
    if obj_type is None:
        return None
    actual_type = unwrap_readonly(obj_type)
    if isinstance(actual_type, PtrType):
        actual_type = actual_type.pointee
    elif isinstance(actual_type, OwnType):
        actual_type = actual_type.wrapped
    elif isinstance(actual_type, OptionalType):
        if actual_type.inner.is_value_type():
            return None
        actual_type = actual_type.inner
    if isinstance(actual_type, NominalType) and actual_type.is_record:
        record = record_of(actual_type)
        if record:
            for f in record.fields:
                if f.name == expr.field:
                    return f.type
    return None


class LentOperand(NamedTuple):
    """One expression an operand lends at its slot (`lent_operands`)."""
    expr: TpyExpr
    # The slot `expr` fills: the parameter, or the tuple element slot.
    slot: 'TpyType | None'
    # A write through the callee's view of `expr` reaches `expr`'s storage.
    grants_write: bool
    # Where `expr` sits inside a tuple-literal operand; () for the operand.
    path: tuple[int, ...] = ()
    # Not a lent operand: the storage the operand's tuple temporary holds
    # by value for `expr`. A result borrowing the operand can point into
    # it, but `expr`'s own storage is not lent (no root, no write).
    temp_backed: bool = False


def _operand_is_pointer_value(expr: TpyExpr,
                              expr_type: 'ExprTypeOf | None') -> bool:
    # A `Ptr[T]` operand is a pointer VALUE copied out of its storage:
    # writing through the copy reaches the pointee, never that storage.
    return (expr_type is not None
            and isinstance(expr_type(expr), PtrType))


def lent_operands(expr: TpyExpr, slot: 'TpyType | None', *,
                  expr_type: 'ExprTypeOf | None',
                  temp_backing: bool = False
                  ) -> 'list[LentOperand]':
    """What `expr` lends as the value of slot `slot`: the expression itself,
    or -- a tuple literal at a tuple slot -- each element whose slot borrows,
    exactly as that element would lend at its slot as a scalar; an owned
    element (a primitive, a `str`, an `Own[T]`) lends nothing.

    `temp_backing` also reports each element the tuple temporary holds as
    storage a borrow can point into (`TupleType.element_holds_storage`),
    flagged `temp_backed`: the question "can a result borrowing `expr`
    point into a temporary" needs them, the question "which caller storage
    is lent" must not see them.

    Write access is decided here, once: a readonly slot grants none, and an
    element grants it only through a bare-pointer (reference) element slot
    -- a union or view element's borrow form is const. A `Ptr[T]` operand
    grants none either; `expr_type=None` leaves that unknown and gives
    the wider answer, so a caller reading `grants_write` passes the getter
    (required, so no caller omits it by accident)."""
    leaves = tuple_literal_elems(expr, slot)
    if leaves is None:
        return [LentOperand(
            expr, slot, not _is_readonly_slot(slot)
            and not _operand_is_pointer_value(expr, expr_type))]
    out: list[LentOperand] = []
    for leaf in leaves:
        if TupleType.element_lends(leaf.slot):
            out.append(LentOperand(
                leaf.elem, leaf.slot,
                not leaf.under_readonly and not _is_readonly_slot(leaf.slot)
                and TupleType._element_is_pointer_repr(leaf.slot)
                and not _operand_is_pointer_value(leaf.elem, expr_type),
                leaf.path))
        # A nested tuple value can do both: lend its borrowing elements and
        # have its owned ones copied into the temporary.
        if temp_backing and TupleType.element_holds_storage(leaf.slot):
            out.append(LentOperand(leaf.elem, leaf.slot, False, leaf.path,
                                   True))
    return out


def slot_binds_open_param(slot: 'TpyType | None') -> bool:
    """Whether a DECLARED slot is an open type param, whose C++ form
    (`param_val_or_ref_t<T>`, `val_or_ptr_t<T>`) is a mutable borrow at
    every reference instantiation whatever the body does with it.
    `readonly[T]` renders the const form."""
    return (isinstance(slot, TpyType)
            and isinstance(unwrap_ref_type(unwrap_send_sync(slot)),
                           TypeParamRef))


def lent_operand_binds_open_param(operand: LentOperand,
                                  arg: TpyExpr,
                                  declared: 'TpyType | None') -> bool:
    """Whether `operand` (lent by `arg`) fills a position that the callee's
    DECLARED parameter type `declared` spells as an open type param -- the
    parameter itself, or an element slot at or enclosing `operand.path`
    (a `T` element filled by a nested literal holds the whole literal).
    Asked of the declaration: a call site's substituted slot no longer says
    it was generic."""
    if not operand.path:
        return slot_binds_open_param(declared)
    for leaf in tuple_literal_elems(arg, declared) or ():
        if (operand.path[:len(leaf.path)] == leaf.path
                and not leaf.under_readonly):
            return slot_binds_open_param(leaf.slot)
    return False


def peel_value_wrappers(expr: TpyExpr) -> TpyExpr:
    """Unwrap coercions and walrus wrappers to the value expression a
    return/yield actually hands out -- `return (t := items[0])` hands out
    the subscript read, so provenance checks must see through the binding.
    A walrus rebinding a bound name hands out the read of the name its
    binding statement wrote (`TpyNamedExpr.read`).
    """
    while True:
        if isinstance(expr, TpyCoerce):
            expr = expr.expr
        elif isinstance(expr, TpyNamedExpr):
            if as_name_read(expr) is not expr:
                return as_name_read(expr)
            expr = expr.value
        elif past_cast(expr) is not expr:
            expr = past_cast(expr)
        else:
            return expr


def _borrow_link(expr: TpyExpr) -> 'tuple[FunctionInfo | None, TpyExpr | None] | None':
    """The (callee, receiver) of `expr` as a call link, or None if it is not
    a call. Operator dispatch is a method call in disguise, so a dunder is a
    link with its operand as receiver -- the same reading the borrow
    registration in sema/statements.py does.
    """
    if isinstance(expr, TpyMethodCall):
        return (expr.resolved_function_info, expr.obj)
    if isinstance(expr, TpyCall):
        return (expr.resolved_function_info, None)
    if isinstance(expr, TpySubscript) and getitem_call_of(expr) is not None:
        return (getitem_call_of(expr), expr.obj)
    if isinstance(expr, TpyBinOp) and expr.resolved_binop is not None:
        rb = expr.resolved_binop
        return (rb.method, expr.right if rb.is_reverse else expr.left)
    if isinstance(expr, TpyUnaryOp) and expr.resolved_unaryop is not None:
        return (expr.resolved_unaryop.method, expr.operand)
    return None


def returns_open_type_param(fi: 'FunctionInfo | None') -> bool:
    """The callee's return is a bare type parameter still open in this
    signature -- a substituted view's reads its substitution, unlike
    `FunctionInfo.returns_open` -- and the callee is one whose declaration
    says what its return convention is -- a callable value's included: a
    call through `f: Fn[[T], K]` returns what `K` says at each
    instantiation (`P` a borrow, `Own[P]` a fresh value), as the def's
    `-> K` does.
    """
    if fi is None or fi.is_constructor:
        return False
    return is_open_type_param_return(fi.return_type)


# -- origin: would CPython share the value with storage the program holds? --

class OriginKind(Enum):
    # The statement creates the object (a construction, a by-value result,
    # a literal, an operator's value, a member / element of a new whole).
    NEW = auto()
    # A borrow-declared call's value made from lent operands
    # (`ResultForm.is_fresh`); `observable` when the copy is.
    COPY = auto()
    # Storage the program holds: a name, a member / element of it, a call
    # whose signature hands back a reference.
    SHARED = auto()
    # An open `T` result in a generic body: either, per instantiation.
    OPEN = auto()


class Origin(NamedTuple):
    kind: OriginKind
    # COPY: the copy reaches an object the program still holds.
    observable: bool = False
    # NEW call result: the call proves it fresh (`call_result_is_fresh`'s
    # proof), which a member read off it needs.
    proven: bool = True


_NEW = Origin(OriginKind.NEW)
_SHARED = Origin(OriginKind.SHARED)
_OPEN = Origin(OriginKind.OPEN)
_LITERALS = CONTAINER_LITERAL_NODES + (
    TpyIntLiteral, TpyFloatLiteral, TpyStrLiteral, TpyBytesLiteral,
    TpyBoolLiteral, TpyNoneLiteral, TpyFString, TpyTupleLiteral)


def origin(analyzer: ValueCategoryAnalyzer, expr: TpyExpr,
           path: ElemPath = (), *, members: bool = False
           ) -> frozenset[Origin]:
    """Where the value at element `path` of `expr` comes from, as one
    `Origin` per leaf it may come from: a select (a ternary, a value `and` /
    `or`) any of its arms, every other expression one. Read off types,
    signatures (the sync-call convention reader) and the node stamps sema
    made at the expression -- never a callee body fact or a tracker -- so
    sema and the lowering get the same answer. The path of a tuple-typed
    value names an element; `()` is the value whole (a tuple literal or a
    call's tuple is NEW whole whatever its elements are). With `members`, a
    tuple literal answers as the members it is built from instead."""
    e = expr
    while isinstance(e, TpyCoerce):
        if e.coercion.builds_fresh_value:
            return frozenset({_NEW})
        if pointee_step(analyzer, e):
            # The DEREF step names the pointee's storage.
            return frozenset({_SHARED})
        e = e.expr
    if isinstance(e, TpyIfExpr):
        return (origin(analyzer, e.then_expr, path, members=members)
                | origin(analyzer, e.else_expr, path, members=members))
    if (isinstance(e, TpyBinOp) and e.op in ("&&", "||")
            and not is_bool_type(analyzer.get_expr_type(e))):
        return (origin(analyzer, e.left, path, members=members)
                | origin(analyzer, e.right, path, members=members))
    if isinstance(e, (TpyName, TpyNamedExpr)):
        return frozenset({_SHARED})
    if isinstance(e, TpyTupleLiteral):
        if path and 0 <= path[0] < len(e.elements):
            return origin(analyzer, e.elements[path[0]], path[1:],
                          members=members)
        if members and not path:
            return frozenset({_NEW}).union(*(
                origin(analyzer, m, members=True) for m in e.elements))
        return frozenset({_NEW})
    if isinstance(e, TpyFieldAccess):
        if e.enum_member_of is not None:
            return frozenset({_NEW})
        if e.hidden_call is not None:
            return _call_origin(analyzer, e.hidden_call, path)
        return _member_origin(analyzer, e, path)
    if isinstance(e, TpySubscript):
        if e.slice_function_info is not None:
            return frozenset({_SHARED if call_returns_cpp_ref(
                analyzer, e.slice_function_info) else _NEW})
        if getitem_call_of(e) is not None:
            return _call_origin(analyzer, e, path)
        index = tuple_subscript_index(e, analyzer.get_expr_type)
        if index is not None:
            return origin(analyzer, e.obj, (index,) + path, members=members)
        if const_tuple_index(e.index) is None:
            return frozenset({_SHARED})
        # An element of a new whole is new; of existing storage, shared.
        return origin(analyzer, e.obj)
    if isinstance(e, TpyAwait):
        if e.await_result_is_borrow:
            return frozenset({_SHARED})
        return frozenset({_await_element(analyzer, e, path)})
    if isinstance(e, (TpyBinOp, TpyUnaryOp)):
        dunder = (e.resolved_binop if isinstance(e, TpyBinOp)
                  else e.resolved_unaryop)
        return (_call_origin(analyzer, e, path) if dunder is not None
                else frozenset({_NEW}))
    if isinstance(e, (TpyCall, TpyMethodCall)):
        return _call_origin(analyzer, e, path)
    return frozenset({_NEW})


def _member_origin(analyzer: ValueCategoryAnalyzer, e: TpyFieldAccess,
                   path: ElemPath) -> frozenset[Origin]:
    """A member read: through a pointer or `__deref__` the pointee's
    storage; off a new whole a new member only where the whole is a call
    that proves its result fresh -- a reference member of an unproven
    result (a callable value's, a bodyless binding's by-value one) may be a
    copy of a borrow its target returned. An element of a tuple member of a
    call's result is lent as the call's declared return lends it."""
    obj = peel_coerce(e.obj)
    if e.deref_depth or isinstance(
            unwrap_qualifiers(analyzer.get_expr_type(obj)), PtrType):
        return frozenset({_SHARED})
    slot = bare_tuple(analyzer.get_expr_type(e))
    if (path and slot is not None and isinstance(obj, (TpyCall, TpyMethodCall))
            and all(leaf.kind is OriginKind.NEW
                    for leaf in origin(analyzer, obj))
            and _paths_overlap(path, declared_call_paths(obj, slot))):
        return frozenset({_SHARED})
    member_t = analyzer.get_expr_type(e)
    by_value = member_t is not None and unwrap_qualifiers(
        member_t).is_value_type()
    out: set[Origin] = set()
    for leaf in origin(analyzer, obj):
        if leaf.kind is OriginKind.NEW:
            out.add(_NEW if leaf.proven or by_value else _SHARED)
        else:
            out.add(leaf)
    return frozenset(out)


def _await_element(analyzer: ValueCategoryAnalyzer, e: TpyAwait,
                   path: ElemPath) -> Origin:
    """An owned `await` result: new, except an element its coroutine's
    declared return lends."""
    t = bare_tuple(analyzer.get_expr_type(e))
    if not path or t is None:
        return _NEW
    lent = declared_result_paths(e, t, analyzer.get_expr_type)
    return _SHARED if _paths_overlap(path, lent) else _NEW


def _paths_overlap(path: ElemPath, paths: 'frozenset[ElemPath]') -> bool:
    return any(path[:len(p)] == p or p[:len(path)] == path for p in paths)


def _call_origin(analyzer: ValueCategoryAnalyzer, e: TpyExpr,
                 path: ElemPath) -> frozenset[Origin]:
    """A call's result (an operator dispatched to its dunder and a
    `__getitem__` subscript are the calls they render): the stamp sema made
    at the call, else the callee's signature. An element of a tuple result
    is the whole's unless the declared return hands it over (`Own`), and a
    new tuple's element the callee lends by its declaration is shared."""
    if past_cast(e) is not e:
        # `cast` hands back its argument.
        return origin(analyzer, past_cast(e), path)
    whole = _call_whole(analyzer, e)
    if not path or whole.kind is OriginKind.OPEN:
        return frozenset({whole})
    t = bare_tuple(analyzer.get_expr_type(e))
    if t is None:
        return frozenset({whole})
    lent = declared_result_paths(e, t, analyzer.get_expr_type)
    if not _paths_overlap(path, lent):
        return frozenset({_NEW})
    return frozenset({_SHARED if whole.kind is OriginKind.NEW else whole})


def _call_whole(analyzer: ValueCategoryAnalyzer, e: TpyExpr) -> Origin:
    if isinstance(e, TpyCallLike) and e.result_form.is_fresh:
        return Origin(OriginKind.COPY, observable=e.copy_observable)
    if (property_access_returns_cpp_ref(analyzer, e)
            or lends_pointer_form_result(analyzer, e)):
        return _SHARED
    link = _borrow_link(e)
    if (returns_open_type_param(link[0] if link is not None else None)
            and not unwrap_ref_type(unwrap_readonly(
                link[0].return_type)).is_value_type()):
        return _OPEN
    if not is_rvalue_source(analyzer, e):
        return _SHARED
    if isinstance(e, TpyCallLike):
        return Origin(OriginKind.NEW, proven=_call_proves_fresh(analyzer, e))
    return _NEW


def _call_proves_fresh(analyzer: ValueCategoryAnalyzer,
                       call: TpyCallLike) -> bool:
    """Whether a by-value call result is PROVEN a fresh object: a
    construction (a borrowing view's or a null `Ptr`'s is none), an
    `Own[T]` return, or a reference-type result the callee's convention
    returns by value -- a callable value's contract read as a def's."""
    if isinstance(call, TpyCall) and call.call_type is not None:
        ct = call.call_type
        return not (isinstance(ct, PtrType) or is_borrowing_view_type(ct))
    if isinstance(analyzer.get_expr_type(call), PendingGenericInstanceType):
        return True
    ops = call_operands(call)
    if ops is None:
        return False
    fi = ops.fi
    if fi.is_constructor:
        return True
    if call.result_form.is_declared:
        return False
    ret = unwrap_readonly(fi.return_type) if fi.return_type else None
    if isinstance(ret, OwnType):
        return True
    if ret is None or fi.returns_open():
        return False
    if owned_storage_return(ret):
        return True
    return (isinstance(ret, NominalType) and not ret.is_value_type()
            and not (is_protocol_type(ret) or is_dyn_protocol(ret))
            and not call_returns_cpp_ref(analyzer, fi))


def _lends(leaf: Origin) -> bool:
    """A leaf a holder of it would share with storage the program holds."""
    return (leaf.kind in (OriginKind.SHARED, OriginKind.OPEN)
            or (leaf.kind is OriginKind.COPY and leaf.observable))


def origin_lends(analyzer: ValueCategoryAnalyzer, expr: TpyExpr,
                 path: ElemPath = ()) -> bool:
    """Some leaf of `expr` at `path` is shared storage."""
    return any(_lends(leaf) for leaf in origin(analyzer, expr, path))


def origin_shared(analyzer: ValueCategoryAnalyzer, expr: TpyExpr) -> bool:
    """Some leaf of `expr` is storage the program holds -- what it names
    exists beyond the statement (`binds_owned_value`'s complement)."""
    return any(leaf.kind is OriginKind.SHARED
               for leaf in origin(analyzer, expr))


def origin_lends_open(analyzer: ValueCategoryAnalyzer, expr: TpyExpr) -> bool:
    """Some leaf of `expr` is shared storage or an open `T` result."""
    return any(leaf.kind in (OriginKind.SHARED, OriginKind.OPEN)
               for leaf in origin(analyzer, expr))


def origin_open(analyzer: ValueCategoryAnalyzer, expr: TpyExpr) -> bool:
    """Some leaf of `expr` is an open `T` result, a reference only at a
    reference instantiation (`val_or_ref_t<T>` / `val_or_cref_t<T>`); a
    copy sema stamped on the call is a value instead."""
    return any(leaf.kind is OriginKind.OPEN
               for leaf in origin(analyzer, expr))


def origin_new(analyzer: ValueCategoryAnalyzer, expr: TpyExpr,
               path: ElemPath = ()) -> bool:
    """Every leaf of `expr` at `path` is new: no storage the program
    holds, a tuple literal's members included."""
    return not any(_lends(leaf)
                   for leaf in origin(analyzer, expr, path, members=True))


def is_constructor_call(expr: 'TpyExpr',
                       get_record: 'Callable[[str], object | None]') -> bool:
    """Whether this call CONSTRUCTS a value, i.e. yields a C++ prvalue.

    Three spellings reach it, and the middle one is why this is shared rather
    than re-derived: a builtin or generic type instantiation carries
    `call_type`; a resolved user-record constructor carries `is_constructor`
    on its fi, which holds however the callee is SPELLED (`cls(...)` inside a
    @classmethod names no record at all); and a record lookup by name covers
    the builtin constructors whose fi is a `@cpp_template` `__init__` rather
    than a synthetic ctor.

    Binding `auto&` to such a result does not compile, so every
    iterable-lvalue decision must ask exactly this question.
    """
    if not isinstance(expr, TpyCall):
        return False
    if expr.call_type is not None:
        return True
    rfi = expr.resolved_function_info
    if rfi is not None and rfi.is_constructor:
        return True
    return (isinstance(expr.func, TpyName)
            and get_record(expr.func_name) is not None)


def is_lvalue_iterable(
    expr: TpyExpr,
    get_record: Callable[[str], object | None],
) -> bool:
    """Check if an iterable expression is a C++ lvalue.

    Lvalue expressions get ``auto&`` to preserve consumption semantics.
    Rvalue expressions (constructors, value-returning calls, literals)
    get ``auto`` to own the temporary safely.

    get_record: look up a record by name (e.g. registry.get_record).
    """
    while isinstance(expr, TpyCoerce):
        expr = expr.expr
    if isinstance(expr, TpyName):
        return True
    if isinstance(expr, TpyFieldAccess):
        return is_lvalue_iterable(expr.obj, get_record)
    if isinstance(expr, TpySubscript):
        # Slicing (a[1:]) returns an rvalue span/view, not a reference into obj.
        # Only single-index subscripting (a[0]) returns T& and inherits lvalueness from obj.
        if isinstance(expr.index, TpySlice):
            return False
        # A class `__getitem__` answers as its explicit call does.
        getitem = expr.dunder(SubscriptDunder.GET)
        if (getitem is not None
                and element_access(expr, SubscriptDunder.GET) is None):
            return call_returns_cpp_ref(None, getitem)
        return is_lvalue_iterable(expr.obj, get_record)
    if isinstance(expr, (TpyMethodCall, TpyCall)):
        return (not is_constructor_call(expr, get_record)
                and call_returns_cpp_ref(
                    None, expr.resolved_function_info))
    return False


def _unreadonly_type(analyzer, expr: TpyExpr) -> 'TpyType | None':
    typ = analyzer.get_expr_type(expr)
    return unwrap_readonly(typ) if typ is not None else None


def reads_storage_form_optional(analyzer, expr: TpyExpr) -> bool:
    """Whether a field / subscript read renders as a storage-form
    `std::optional<T>` lvalue, which a borrow consumer must lift via
    `optional_to_ptr` -- a fact of the read and its sema type, which sema
    and the lowering ask alike (the analyzer-pure core of
    `CodeGenContext.is_storage_form_optional_source`).

    The GETTER arm answers for the ptr-variant UNION too, which the name
    does not say: both are `property_getter_returns_storage_ref` shapes --
    the FIELD's storage handed back by reference where a plain method
    returns the borrow form -- and every consumer of this predicate wants
    the same lift for either. Renaming it would touch 20 call sites for a
    word; the fact is stated here instead. The `TpyName`/`STORAGE_OPTIONAL`-local case stays on the
    ctx method -- it needs the walk-built local-form sets, not just the analyzer.
    """
    if isinstance(expr, TpyFieldAccess):
        vt = _unreadonly_type(analyzer, expr)
        return pointer_repr_optional(vt) is not None
    if is_property_getter_read(expr):
        # A @property read is a getter CALL, but its return convention is
        # the FIELD's: a pointer-repr Optional comes back as
        # `std::optional<T>&`, not as the `T*` a plain method returns, so
        # the borrow consumer still has to lift it.
        return storage_ref_getter_read(expr)
    if isinstance(expr, TpySubscript):
        vt = _unreadonly_type(analyzer, expr)
        if pointer_repr_optional(vt) is None:
            return False
        # A user-record __getitem__ CALL follows the call convention: a
        # pointer-repr Optional return is already borrow-form `T*` unless the
        # accessor returns a C++ reference aliasing a stored optional (the
        # cpp-ref case keeps the storage lift, like a container element).
        getitem = getitem_call_of(expr)
        if getitem is not None:
            return call_returns_cpp_ref(analyzer, getitem)
        # A tuple element is not this form: how a tuple holds it is its
        # lowered read's leaf (`THIRSubscript.elem_pointer`), which this
        # parse-node question cannot see.
        obj_type = _unreadonly_type(analyzer, expr.obj)
        return not (obj_type is not None
                    and isinstance(unwrap_qualifiers(obj_type), TupleType))
    return False
