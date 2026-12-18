"""How a resumable frame holds each captured parameter across suspensions
(`classify_param_kind`): the one decision the frame builder, its printer and
sema's escape checks read. Kept below `thir/` so sema reads it without
importing the IR."""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable
from enum import Enum
from typing import Protocol

from .type_def_registry import ParamPassing, is_owned_in_coro_frame
from .typesys import (
    open_type_param,
    CallableType, OwnType, TupleType, copy_owns_storage,
    is_fn_type, is_readonly_ptr, param_takes_ownership, union_borrow_form,
    pointer_repr_optional, unwrap_readonly, unwrap_ref_type, unwrap_send_sync,
    vararg_pack_is_const, PackOwner, ReadonlyType, TpyType,
)


class FrameBody(PackOwner, Protocol):
    """What the capture decisions read off a resumable body's declaration
    (a `TpyFunction`) beside its parameters and `*args` pack: which
    parameters are a generator expression's lexical captures and whether
    it is a whole-readonly method. Its parameters are resolved by the time
    a frame is built."""
    @property
    def emits_const(self) -> bool: ...
    @property
    def is_method(self) -> bool: ...

    def is_capture(self, pname: str) -> bool: ...


class FrameCaptureKind(Enum):
    """How a frame holds a captured parameter across suspensions (the
    storage-form cascade of `classify_param_kind`)."""
    REF = 0
    VALUE = 1
    POINTER = 2
    TYPE_PARAM = 3
    STATIC_PROTOCOL = 4
    OWNED_VALUE = 5
    FN = 6
    OWNED_COPY = 7
    CAPTURE = 8
    OWNED_TUPLE = 9


def classify_param_kind(
        ptype: 'TpyType',
        is_static_protocol_param: 'Callable[[TpyType], bool]',
) -> FrameCaptureKind:
    """Decide the coro-frame storage kind for an async-def param.

    Single source of truth for the kind cascade: the frame positions of
    the signature speller (`emit_signature`) spell from it, and a protocol parameter's frame
    member is built from its concrete twin's kind (`frame_member_slot`).
    """
    ptype_inner = unwrap_ref_type(ptype)
    actual = unwrap_readonly(ptype_inner)
    # str / bytes are captured owned in the frame (copied at construction)
    # so the view doesn't dangle across a suspension when the arg is a
    # temporary -- see is_owned_in_coro_frame (the sema borrow set excludes
    # the same set). Explicit view params (StrView/Span) stay borrow-form.
    if is_owned_in_coro_frame(ptype_inner):
        return FrameCaptureKind.OWNED_COPY
    # `readonly[T]` is the same slot seen through the const wrapper, so it
    # takes the same per-instantiation traits: a literal `const T&` field
    # would hold a reference at a VALUE instantiation too, where the frame
    # outlives the temporary the factory call materialized.
    if open_type_param(ptype, int_kind=True) is not None:
        return FrameCaptureKind.TYPE_PARAM
    # Checked before the OptionalType-pointer-repr branch so
    # `Own[Awaitable[T]] | None` isn't mis-routed to POINTER --
    # `check_protocol_params` rejects the nullable shape instead.
    if is_static_protocol_param(ptype):
        return FrameCaptureKind.STATIC_PROTOCOL
    # Fn callable: concrete type is deduced as an `F_<pname>` template arg
    # (like a static protocol). Checked before is_value_type() -- a
    # CallableType would otherwise route through type_to_cpp(), which a
    # template-mode Fn cannot answer.
    if is_fn_type(actual):
        return FrameCaptureKind.FN
    # A generic `T | None` slot lands here too, and the arm's spelling is
    # what it wants: `to_cpp_param_type()` renders the runtime's
    # per-instantiation form, which owns at a value T and points at a
    # reference one. Only the KIND's name is a pointer -- the borrow
    # question is answered per instantiation, on the substituted slot.
    if pointer_repr_optional(actual) is not None:
        return FrameCaptureKind.POINTER
    if union_borrow_form(actual) is not None:
        return FrameCaptureKind.POINTER
    # A borrow-form tuple param (std::tuple<..., T*>) is held in the frame
    # by value-of-pointers so it aliases the caller across suspensions; a
    # VALUE-kind field would store the storage form (std::tuple<..., T>)
    # and silently copy the element where CPython shares it.
    if isinstance(actual, TupleType) and actual.has_pointer_repr_element():
        return (FrameCaptureKind.OWNED_TUPLE if param_takes_ownership(ptype)
                else FrameCaptureKind.POINTER)
    # Own[T] checked before is_value_type(): `OwnType.is_value_type()` is
    # True (Own[T] uses T&& at param boundaries) but the move-only
    # semantics need explicit forwarding, so it can't ride the VALUE path.
    if isinstance(ptype_inner, OwnType):
        return FrameCaptureKind.OWNED_VALUE
    if ptype_inner.is_value_type():
        return FrameCaptureKind.VALUE
    return FrameCaptureKind.REF


def capture_kind(func: 'FrameBody', pname: str, ptype: 'TpyType',
                 is_static_protocol_param: 'Callable[[TpyType], bool]',
                 ) -> FrameCaptureKind:
    """How the frame of `func` holds parameter `pname`: a lexical capture
    of a genexpr's function is the deduced-type forwarding slot whatever
    its type; any other parameter takes `classify_param_kind`."""
    if func.is_capture(pname):
        return FrameCaptureKind.CAPTURE
    return classify_param_kind(ptype, is_static_protocol_param)


def capture_const_names(
        func: 'FrameBody', verdict: 'frozenset[int] | None',
        is_static_protocol_param: 'Callable[[TpyType], bool]', *,
        member: bool) -> 'tuple[set[str], set[str], set[str]]':
    """The frame's per-capture const verdict by NAME: `(const_ref, deep)`,
    from the body's per-parameter deep-const `verdict`.

    The ONE reading of the const-borrow verdict for a resumable frame: the
    captured field spelling, the const sets the prescan types alias locals
    against, and the frame's const bindings all take it from here, so one
    capture cannot come out const in one of them and mutable in another.
    `readonly[T]` is the explicit half of the same verdict. A capture that
    holds no borrow (`Own[T]`, an owned view copy, a deduced template arg)
    is excluded whatever the verdict says; the pointer-repr forms carry
    their const inside the spelling, so they join `deep` only.

    The third set is the `*args` packs bound to const storage. The builder
    records all three as the frame's const bindings (the loop and alias
    prescans add theirs as they classify).
    """
    const_ref: set[str] = set()
    deep: set[str] = set()
    # A `*args` pack binds const storage without the CAPTURE being a const
    # borrow: an unmutated pack is emitted `varargs<const T>`
    # (`pack_emits_const`) and the pack's own spelling carries it, so the
    # field stays as it was and only the lifts rooted at it turn const.
    pack: set[str] = set()
    if func.emits_const and (member or func.is_method):
        const_ref.add("self")
    for pidx, (pname, ptype) in enumerate(func.params):
        assert isinstance(ptype, TpyType), pname
        if vararg_pack_is_const(pname, func):
            pack.add(pname)
            continue
        outer = unwrap_send_sync(unwrap_ref_type(ptype))
        if is_readonly_ptr(outer):
            # `Ptr[readonly[T]]` captures as `const T*` whatever the param
            # verdict says -- its const is on the POINTEE, so like the
            # other pointer-repr forms it joins `deep` only.
            deep.add(pname)
            continue
        explicit = isinstance(unwrap_ref_type(ptype), ReadonlyType)
        if not explicit and (verdict is None or pidx not in verdict):
            continue
        kind = classify_param_kind(ptype, is_static_protocol_param)
        if explicit or kind is FrameCaptureKind.REF:
            const_ref.add(pname)
            deep.add(pname)
            continue
        bare = unwrap_readonly(unwrap_ref_type(ptype))
        if ((isinstance(bare, TupleType) and bare.has_pointer_repr_element())
                or union_borrow_form(bare) is not None):
            deep.add(pname)
    return const_ref, deep, pack




def frame_const_params(func: 'FrameBody',
                       passings: 'Iterable[ParamPassing]',
                       captures: 'Iterable[FrameCaptureKind]',
                       deep: 'Collection[str]') -> frozenset[str]:
    """The captured parameters of `func` a frame holds const
    (`THIRResumableFrame.const_params`): a reference capture as its
    parameter is passed; any other (a pointer-repr union or tuple, a
    `Ptr[readonly[T]]`) holds its const inside its own spelling, which a
    POINTER or VALUE passing does not carry, as the deep-const verdict
    (`capture_const_names`) says."""
    return frozenset(
        pname for (pname, _t), passing, kind in zip(func.params, passings,
                                                    captures, strict=True)
        if (passing is ParamPassing.CONST_REF
            if kind is FrameCaptureKind.REF else pname in deep))


def frame_owns_param_copy(ptype: 'TpyType') -> bool:
    """Whether a coroutine frame holds its own copy of a parameter declared
    `ptype` that owns storage, by the frame's storage decision
    (`classify_param_kind`): an owned copy (`str` / `bytes`), a value
    member (a value record, tuple or union; a handle -- a view or a `Ptr`
    -- copied by value still points at the caller's storage) or a moved-in
    `Own[...]`. A tuple
    with `Own` elements is held per element, a deduced or generic slot
    per instantiation, and neither answers here."""
    kind = classify_param_kind(ptype, lambda _t: False)
    if kind is FrameCaptureKind.OWNED_COPY or kind is FrameCaptureKind.OWNED_VALUE:
        return True
    if kind is not FrameCaptureKind.VALUE:
        return False
    bare = unwrap_readonly(unwrap_ref_type(ptype))
    # A callable value holds no buffer a view could point into; what a call
    # through it lends is its contract's.
    if isinstance(bare, CallableType):
        return False
    return copy_owns_storage(bare)


def frame_param_cpp(kind: FrameCaptureKind, ptype: 'TpyType', const: bool,
                    render: 'Callable[[TpyType], str]') -> 'str | None':
    """The C++ type a frame's field and constructor parameter hold captured
    parameter `ptype` at, for the kinds whose spelling is the type's own: a
    VALUE or an OWNED_VALUE capture its storage type (`render`), a POINTER
    capture of a pointer-repr Optional the parameter's spelling (const where
    the frame holds it const). None for the kinds the frame printer spells
    itself."""
    inner = unwrap_ref_type(ptype)
    actual = unwrap_readonly(inner)
    if kind in (FrameCaptureKind.VALUE, FrameCaptureKind.OWNED_VALUE):
        return render(inner)
    if (kind is FrameCaptureKind.POINTER
            and pointer_repr_optional(actual) is not None):
        spell = ReadonlyType(actual) if inner is actual and const else inner
        return spell.to_cpp_param_type()
    return None


def param_type_cpp(ptype: 'TpyType', *, const: bool,
                   kind: 'FrameCaptureKind | None' = None,
                   render: 'Callable[[TpyType], str] | None' = None
                   ) -> 'str | None':
    """The C++ type a parameter declared `ptype` is held at, at its const
    verdict `const` (`ParamDecl.const`, or the frame's const capture): a
    resumable body's frame capture of kind `kind` (`frame_param_cpp`, its
    storage spelled by `render`; None for the kinds the frame printer
    spells itself), else the signature's (`TpyType.param_decl_cpp`). The
    one spelling of a parameter's declared type."""
    if kind is not None:
        assert render is not None
        return frame_param_cpp(kind, ptype, const, render)
    return ptype.param_decl_cpp(const)
