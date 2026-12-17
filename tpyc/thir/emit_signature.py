"""The one definition-side speller of a callable's parameters and result.

Every place that declares a parameter -- a callable's own signature, a
delegating operator shim, an `extern "C"` declaration, a concept
requirement's probe, a `@dynamic` virtual -- spells it here from its
declaration record (`ParamDecl`, `tpyc/thir/signature.py`), keyed by the
position it is printed at (`PARAM_POSITIONS`); the value a callable hands
back likewise (`RESULT_POSITIONS`). Names the declaration cannot know --
the active module's type renderer, a protocol's concept and a `@dynamic`
protocol's base class -- come in through `SignatureRender` (a result reads
only the base class). Defaults and the
incoming name of a rebound parameter are the body's, and stay with the
printer that writes them.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, auto
from typing import Callable, Iterable

from .. import qnames
from ..cpp_names import protocol_param_template_name
from ..type_def_registry import ParamPassing
from ..typesys import (
    ArgPos, CallableType, NominalType, OptionalType, OwnType, ReadonlyType, TpyType,
    VoidType, contains_type_param,
    error_return_uses_borrow_slot, param_access_core, protocol_return, result_lends,
    is_any_str_type, peel_param_wrappers, return_is_deduced, type_arg_cpp,
    unwrap_readonly, unwrap_ref_type,
    varargs_as_const, varargs_elem_cpp,
)
from .signature import Deduced, ParamDecl


DynamicBase = Callable[[NominalType], str]


@dataclass(frozen=True)
class SignatureRender:
    """The C++ names a signature spells that its declaration does not
    state: `type_cpp`, the active module's type renderer (its RenderEnv);
    `concept_name`, a protocol's concept; `dynamic_base`, a `@dynamic`
    protocol's base class."""
    type_cpp: Callable[[TpyType], str]
    concept_name: Callable[[NominalType], str]
    dynamic_base: DynamicBase


class Position(Enum):
    """Where a parameter or result is declared."""
    # The callable's own declaration and definition (a constructor's too).
    SIGNATURE = auto()
    # A delegating operator shim (`operator()`, `operator[]`, a hidden
    # friend operator), which binds what the method's signature takes.
    SHIM = auto()
    # An `extern "C"` declaration or definition.
    C_ABI = auto()
    # The probe a concept requirement offers (`std::declval<...>()`).
    CONCEPT = auto()
    # A `@dynamic` protocol's virtual and its adapters' overrides.
    VIRTUAL = auto()


def is_marker_only_bound(bound: NominalType) -> bool:
    """A Send / Sync marker bound, which lowers to an unconstrained
    `typename T` rather than a C++ concept: sema's `satisfies_bound` is the
    whole check, and no generated C++ reads a per-record `is_send` mirror."""
    return bound.qualified_name() in qnames.SEMA_ONLY_MARKER_PROTOCOLS


def _const_ref(passing: ParamPassing) -> bool:
    """A deduced or adapted parameter's passing, a reference: whether it is
    const."""
    assert passing in (ParamPassing.CONST_REF, ParamPassing.MUT_REF), passing
    return passing is ParamPassing.CONST_REF


def _fn_template_name(index: int) -> str:
    return f"__F{index}"


def _pack_cpp(decl: ParamDecl, render: SignatureRender) -> str:
    """A `*args` pack: `varargs<T>`, `varargs<const T>` when its elements
    are readonly (`Deduction.const`)."""
    assert decl.deduced is not None
    bare = unwrap_ref_type(decl.type)
    pack = varargs_as_const(bare) if decl.deduced.const else bare
    return f"::tpy::varargs<{varargs_elem_cpp(pack.type_args[0], render.type_cpp)}>"


def _deduced_cpp(decl: ParamDecl, render: SignatureRender) -> str | None:
    """The forms every position that declares the callable's own template
    shares: an `Fn` is its forwarding template parameter, a pack its
    `varargs`."""
    d = decl.deduced
    if d is None:
        return None
    if d.kind is Deduced.FN:
        assert d.index is not None
        return f"{_fn_template_name(d.index)}&&"
    if d.kind is Deduced.VARARG:
        return _pack_cpp(decl, render)
    return None


def _signature_param(decl: ParamDecl, render: SignatureRender, rebound: bool) -> str:
    if (deduced := _deduced_cpp(decl, render)) is not None:
        return deduced
    d = decl.deduced
    if d is not None and d.kind is Deduced.STATIC_PROTOCOL:
        name = protocol_param_template_name(decl.name)
        if d.nullable:
            # A pointer passing carries no const of its own.
            return f"{'const ' if decl.const else ''}{name}*"
        if d.owning or not _const_ref(decl.passing):
            # A deduced parameter the callee writes or takes over binds
            # what its concrete twin is handed: a `T&` binds no prvalue.
            return f"{name}&&"
        return f"const {name}&"
    if decl.dynamic is not None:
        base = render.dynamic_base(decl.dynamic)
        if isinstance(peel_param_wrappers(decl.type), OptionalType):
            # A reference cannot be null: the pointer, const as declared.
            return f"{'const ' if decl.const else ''}{base}*"
        return f"{'const ' if _const_ref(decl.passing) else ''}{base}&"
    # A rebound parameter's incoming storage is moved or copied from.
    return decl.type.param_decl_cpp(False if rebound else decl.const)


def _shim_param(decl: ParamDecl, render: SignatureRender, rebound: bool) -> str:
    # A protocol-typed operand spells its plain declaration here, not the
    # method's template parameter (BUGS.md#protocol-param-operator-dunder-friend-t).
    if (deduced := _deduced_cpp(decl, render)) is not None:
        return deduced
    return decl.type.param_decl_cpp(decl.const)


def _c_abi_param(decl: ParamDecl, render: SignatureRender, rebound: bool) -> str:
    # Sema's C-ABI gate refuses `str`, but a `@dispatch` variant skips it
    # (BUGS.md#dispatch-c-variant-skips-c-abi-gate): keep g++ refusing it.
    if is_any_str_type(decl.type):
        return "const char*"
    return decl.type.param_decl_cpp(decl.const)


def _concept_param(decl: ParamDecl, render: SignatureRender, rebound: bool) -> str:
    """The probe stands where a real argument stands, at the parameter form
    the requirement declares; a value keeps the owned prvalue, which binds
    a by-value, a `const&`, a view and an owning (`Own[str]`) parameter."""
    core = param_access_core(decl.type)
    if unwrap_readonly(unwrap_ref_type(core)).is_value_type():
        return core.to_cpp()
    if decl.readonly:
        return ReadonlyType(core).to_cpp_param_type()
    return core.to_cpp_param_type()


def _virtual_param(decl: ParamDecl, render: SignatureRender, rebound: bool) -> str:
    # Spelled from the core and the access, so both readonly spellings
    # render alike and a spelled `readonly[Callable]` is the plain one.
    return param_access_core(decl.type).param_decl_cpp(decl.readonly)


ParamArm = Callable[[ParamDecl, SignatureRender, bool], str]

PARAM_POSITIONS: dict[Position, ParamArm] = {
    Position.SIGNATURE: _signature_param,
    Position.SHIM: _shim_param,
    Position.C_ABI: _c_abi_param,
    Position.CONCEPT: _concept_param,
    Position.VIRTUAL: _virtual_param,
}


def spells_declared_type(decl: ParamDecl) -> bool:
    """Whether a signature spells `decl` by its declared type -- not a
    deduced `Fn`, pack or structural-protocol template parameter, nor a
    `@dynamic` adapter -- so a body rebinding it renames its incoming
    storage."""
    d = decl.deduced
    return (decl.dynamic is None and (d is None or d.kind not in (
        Deduced.FN, Deduced.VARARG, Deduced.STATIC_PROTOCOL)))


def param_type_cpp(decl: ParamDecl, position: Position, render: SignatureRender, *,
                   rebound: bool = False) -> str:
    """The C++ type parameter `decl` is declared with at `position`.
    `rebound`: the body rebinds it, so the signature takes its incoming
    storage mutable (the body's owned copy takes the parameter's name)."""
    return PARAM_POSITIONS[position](decl, render, rebound)


# -- Template heads ----------------------------------------------------------

def _concept_args(protocol: NominalType) -> str:
    return ", ".join(t.to_cpp_tag() for t in protocol.type_args)


def concept_constraint(concept_name: Callable[[NominalType], str], subject: str,
                       protocol: NominalType) -> str:
    """The constraint that the C++ type `subject` satisfies `protocol`,
    whose concept `concept_name` names: `Sized<T>`, `Sequence<T, int32_t>`."""
    concept = concept_name(protocol)
    if protocol.type_args:
        return f"{concept}<{subject}, {_concept_args(protocol)}>"
    return f"{concept}<{subject}>"


def null_instantiation(targ: str) -> str:
    """The test that a nullable protocol parameter's template parameter
    `targ` is its None instantiation."""
    return f"std::same_as<{targ}, std::nullptr_t>"


def _protocol_head_part(decl: ParamDecl, render: SignatureRender, *,
                        emit_defaults: bool) -> tuple[str, str | None]:
    """A structural-protocol parameter's template parameter, and the
    requires term a nullable or several-protocol one constrains it by."""
    d = decl.deduced
    assert d is not None
    targ = protocol_param_template_name(decl.name)
    # The `std::nullptr_t` default is the null-pointer instantiation a
    # nullable parameter takes for an omitted or None argument.
    default = " = std::nullptr_t" if d.nullable and emit_defaults else ""
    if any(is_marker_only_bound(p) for p in d.protocols):
        return f"typename {targ}{default}", None
    if len(d.protocols) == 1 and not d.nullable:
        p = d.protocols[0]
        concept = render.concept_name(p)
        if p.type_args:
            return f"{concept}<{_concept_args(p)}> {targ}", None
        return f"{concept} {targ}", None
    terms = [null_instantiation(targ)] if d.nullable else []
    terms.extend(concept_constraint(render.concept_name, targ, p) for p in d.protocols)
    return f"typename {targ}{default}", f"({' || '.join(terms)})"


def _fn_requires(index: int, fn_type: CallableType) -> str:
    """What an `Fn` parameter's callable must accept and hand back."""
    params = [f"{_fn_template_name(index)}& __fn"] + [
        f"{pt.to_cpp_param_type()} __a{i}" for i, pt in enumerate(fn_type.param_types)]
    # A parameter an instantiation may own (`T` at `T = Own[X]` is `X&&`)
    # is forwarded as declared, as the body's call hands it.
    args = ", ".join(
        f"static_cast<decltype(__a{i})&&>(__a{i})"
        if contains_type_param(pt) or isinstance(pt, OwnType) else f"__a{i}"
        for i, pt in enumerate(fn_type.param_types))
    head = f"requires({', '.join(params)}) {{\n"
    call = f"__fn({args})"
    if isinstance(fn_type.return_type, VoidType):
        return f"{head}    {call};\n}}"
    ret_cpp = fn_type.return_type.to_cpp()
    concept = "std::convertible_to"
    form = ""
    if result_lends(fn_type.return_type):
        # A borrow contract asks for the def twin's return form (`R&`, `R*`,
        # `opt_val_or_ptr_t<T>`); another form would convert by a copy.
        ret_cpp = fn_type.contract_return().to_cpp_return()
        if fn_type.returns_reference():
            form = f"\n    requires std::is_lvalue_reference_v<decltype({call})>;"
    elif contains_type_param(fn_type.return_type):
        # A bare or owned open result takes its instantiation's storage form
        # (`X` at `R = Own[X]`); the concept peels the owned tag itself.
        concept = "::tpy::returns_form"
        ret_cpp = fn_type.return_type.to_cpp_tag()
    if fn_type.returns_owned_object():
        form = f"\n    requires !std::is_reference_v<decltype({call})>;"
    return f"{head}    {{ {call} }} -> {concept}<{ret_cpp}>;{form}\n}}"


def _indented(text: str, indent: str) -> str:
    return "\n".join(f"{indent}  {line}" for line in text.split("\n"))


def template_head(type_parts: list[str], decls: Iterable[ParamDecl],
                  render: SignatureRender, *, emit_defaults: bool = True,
                  indent: str = "", fn: bool = True) -> str:
    """A callable's own `template<...>` head with its requires clause, ""
    when it has none: its type parameters (`type_parts`, already spelled),
    then a template parameter per structural-protocol parameter, then one
    per `Fn` parameter (`fn`) with what its callable must satisfy.
    `indent` prefixes the requires lines that follow an Fn group (a member's
    head). A constructor declares no Fn group
    (BUGS.md#plain-ctor-fn-param-no-template-head)."""
    decls = tuple(decls)
    parts = list(type_parts)
    protocol_terms: list[str] = []
    fn_parts: list[str] = []
    fn_terms: list[str] = []
    for d in decls:
        kind = d.deduced.kind if d.deduced is not None else None
        if kind is Deduced.STATIC_PROTOCOL:
            part, term = _protocol_head_part(d, render, emit_defaults=emit_defaults)
            parts.append(part)
            if term is not None:
                protocol_terms.append(term)
        elif kind is Deduced.FN and fn:
            assert d.deduced is not None and d.deduced.index is not None
            fn_type = param_access_core(d.type)
            assert isinstance(fn_type, CallableType)
            fn_parts.append(f"typename {_fn_template_name(d.deduced.index)}")
            fn_terms.append(_fn_requires(d.deduced.index, fn_type))
    if not parts and not fn_parts:
        return ""
    head = f"template<{', '.join(parts + fn_parts)}>\n"
    protocol_req = f"requires {' && '.join(protocol_terms)}" if protocol_terms else ""
    if not fn_parts:
        return head + (f"  {protocol_req}\n" if protocol_req else "")
    fn_req = " && ".join(fn_terms)
    if protocol_req:
        return f"{head}{indent}  {protocol_req} &&\n{_indented(fn_req, indent)}\n"
    return f"{head}{_indented('requires ' + fn_req, indent)}\n"


# -- Results ------------------------------------------------------------------

class ReturnSlot(Enum):
    """What a function's C++ return holds (`result_cpp` spells it)."""
    PROTOCOL = "protocol"   # the @dynamic base by reference, or deduced `auto`
    PLAIN = "plain"         # `to_cpp_return`'s form
    EXPECTED = "expected"   # `std::expected<storage form, E>`
    EXPECTED_BORROW = "expected_borrow"  # `std::expected<val_or_ref<T>, E>`


def return_slot_kind(return_type: TpyType, *, error_return: bool) -> ReturnSlot:
    """The slot a return of `return_type` takes, `@error_return` or not."""
    if protocol_return(return_type) is not None:
        return ReturnSlot.PROTOCOL
    if not error_return:
        return ReturnSlot.PLAIN
    if error_return_uses_borrow_slot(return_type):
        return ReturnSlot.EXPECTED_BORROW
    return ReturnSlot.EXPECTED


def _signature_result(return_type: TpyType, dynamic_base: DynamicBase, *,
                      const: bool, cpp_error: str | None, payload: bool) -> str:
    """`Base&` for a @dynamic protocol, `auto` for a structural one; else
    the return form, which `cpp_error` wraps in `std::expected<T, E>`;
    `payload` spells instead the type a returned value is built at --
    inside the `std::expected` its success value (`val_or_ref`'s referent
    where the payload is a borrow)."""
    readonly = const or isinstance(unwrap_ref_type(return_type), ReadonlyType)
    slot = return_slot_kind(return_type, error_return=cpp_error is not None)
    if slot is ReturnSlot.PROTOCOL:
        protocol = protocol_return(return_type)
        assert protocol is not None
        if return_is_deduced(return_type):
            return "auto"
        base = dynamic_base(protocol)
        if cpp_error and not payload:
            inner = f"::tpy::val_or_ref<const {base}>" if readonly else f"::tpy::val_or_ref<{base}>"
            return f"std::expected<{inner}, {cpp_error}>"
        return f"const {base}&" if readonly else f"{base}&"
    if slot is ReturnSlot.PLAIN:
        return return_type.to_cpp_return_const() if const else return_type.to_cpp_return()
    # std::expected holds no reference: a reference-returned type (a
    # recursive-union wrapper included) is held by `val_or_ref<T>`, which
    # stores a pointer and keeps a readonly return's const through it.
    inner_type = unwrap_ref_type(unwrap_readonly(return_type))
    inner = inner_type.to_cpp()
    if slot is ReturnSlot.EXPECTED_BORROW:
        inner = type_arg_cpp(inner_type, ArgPos.BORROW, lambda t: t.to_cpp())
        if readonly:
            inner = f"const {inner}"
        if payload:
            return inner
        inner = f"::tpy::val_or_ref<{inner}>"
    if payload:
        return inner
    return f"std::expected<{inner}, {cpp_error}>"


def _c_abi_result(return_type: TpyType, dynamic_base: DynamicBase, *,
                  const: bool, cpp_error: str | None, payload: bool) -> str:
    return return_type.to_cpp_return()


def _virtual_result(return_type: TpyType, dynamic_base: DynamicBase, *,
                    const: bool, cpp_error: str | None, payload: bool) -> str:
    # A virtual returns its storage form: an override of any conformer's
    # return form converts into it.
    if isinstance(return_type, VoidType):
        return "void"
    return return_type.to_cpp()


ResultArm = Callable[..., str]

RESULT_POSITIONS: dict[Position, ResultArm] = {
    Position.SIGNATURE: _signature_result,
    # A shim binds whatever its method hands back.
    Position.SHIM: _signature_result,
    Position.C_ABI: _c_abi_result,
    Position.VIRTUAL: _virtual_result,
}


def result_cpp(return_type: TpyType, position: Position, dynamic_base: DynamicBase, *,
               const: bool = False, cpp_error: str | None = None,
               payload: bool = False) -> str:
    """The C++ return a callable declaring `return_type` spells at
    `position`, a `@dynamic` protocol by the base class `dynamic_base`
    names: `const` a const-qualified return, `cpp_error` the
    `@error_return` error type it is wrapped with, `payload` the type a
    returned value is built at."""
    return RESULT_POSITIONS[position](return_type, dynamic_base, const=const,
                                      cpp_error=cpp_error, payload=payload)

