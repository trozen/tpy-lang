"""The declaration record of a callable: one `ParamDecl` per parameter and
the `ResultDecl` of the value its body hands out, each read off the
declaration alone -- types and enums, no C++ text.

Everything here is pure over declaration facts, so any reader can ask it on
demand (a forward or recursive call, another module, an import cycle) and
get the value the definition publishes on its `THIRCallableSignature`.
Body facts -- a rebound parameter, its incoming name, lowered defaults, a
frame's deep-const prescans -- stay with the body (`THIRParam`, the frame).
"""

from __future__ import annotations

import os
from collections.abc import Iterable
from dataclasses import dataclass
from enum import Enum, auto
from typing import TYPE_CHECKING, Callable, NamedTuple

from ..compilation_context import get_current_compiler
from ..emitted_members import (dynamic_protocol_param, is_static_protocol_param,
                               resolve_protocol_type)
from ..frame_capture import FrameCaptureKind, capture_kind, classify_param_kind
from ..modules.type_resolution import owning_element_slot
from ..type_def_registry import ParamPassing, is_varargs
from ..typesys import (
    NONE, FunctionInfo, MethodSignature, NominalType, OwnType, ReadonlyType, TpyType, VoidType,
    body_function_info, body_method_info, contains_type_param, declared_param,
    declared_param_view, declaring_def, is_binding, is_fn_type,
    protocol_param_alternatives, signature_only, unwrap_readonly, unwrap_ref_type,
    varargs_is_readonly,
)
from ..value_category import protocol_slot

if TYPE_CHECKING:
    from ..parse.nodes import TpyFunction
    from .nodes import THIRBorrowedRecord
    from ..type_def_registry import TypeRegistry


# Under the test harness every completed node publishing a declaration is
# checked against the one any reader asks on demand (`declared_contract`).
ASSERT_PARAM_DECLS = os.environ.get("TPY_ASSERT_PARAM_DECLS") == "1"


class Deduced(Enum):
    """How a parameter's type is deduced from its argument rather than
    stated by the declaration."""
    # A `Fn` parameter: its own template parameter, the `index`-th of the
    # callable's Fn parameters.
    FN = auto()
    # A structural protocol parameter (bare, `P | None` or a protocol
    # union); `owning` when it takes its argument over (`Own[P]`, an
    # owning element slot).
    STATIC_PROTOCOL = auto()
    # A generator expression's lexical capture: the enclosing variable's
    # storage, whatever form it holds it in.
    CAPTURE = auto()
    # The `*args` pack; `const` when its elements are readonly.
    VARARG = auto()
    # A binding's (`@native`, `@cpp_template`) parameter over an open type
    # or a protocol: the template takes the instantiation's own storage.
    CPP_TEMPLATE = auto()


@dataclass(frozen=True)
class Deduction:
    kind: Deduced
    index: int | None = None
    owning: bool = False
    const: bool = False
    # A STATIC_PROTOCOL parameter's protocols, each a constraint on the
    # deduced type, and whether it also takes None (`P | None`).
    protocols: tuple[NominalType, ...] = ()
    nullable: bool = False


@dataclass(frozen=True)
class ParamDecl:
    """One parameter as its declaration states it.

    `type` is the type the body binds (`FunctionInfo.param_type_as_declared`:
    a whole-readonly declaration's parameter reads as its `readonly[...]`
    twin). `readonly` is whether it is readonly by declaration
    (`declared_param`), the one const its signature is declared with.
    `passing` is the passing that const gives `type`, for spelling the
    declaration; a call passes its argument at the type it binds
    (`THIRCallableSignature.passings`). `capture` is how a resumable frame
    holds it, `deduced` how its type comes from the argument, and
    `dynamic` the `@dynamic` protocol it adapts its argument to."""
    name: str
    type: TpyType
    readonly: bool
    passing: ParamPassing
    capture: FrameCaptureKind | None = None
    deduced: Deduction | None = None
    dynamic: NominalType | None = None
    # The callable is declared whole-readonly (`declares_whole_readonly`).
    whole: bool = False

    @property
    def const(self) -> bool:
        """The parameter's C++ const: its declaration's, nothing inferred."""
        return self.readonly

    def const_at(self, bound: TpyType) -> bool:
        """The declared const where a call binds the parameter at `bound`,
        a substitution of `type`: readonly by declaration there
        (`declared_param`) -- a substituted value or callable keeps no
        access to protect."""
        if self.deduced is not None and self.deduced.kind is Deduced.CAPTURE:
            return False
        return declared_param(bound, self.whole).readonly

    def passing_at(self, bound: TpyType) -> ParamPassing:
        """How a call binding the parameter at `bound` passes it: as
        declared at the declared type itself, else `bound` at its declared
        const there (`const_at`)."""
        if bound == self.type:
            return self.passing
        return bound.param_passing(self.const_at(bound))

    @property
    def instantiation_storage(self) -> bool:
        return self.deduced is not None and self.deduced.kind is Deduced.CPP_TEMPLATE


def _capture(func: 'TpyFunction | None', name: str, ptype: TpyType,
             resumable: bool) -> FrameCaptureKind | None:
    if not resumable:
        return None
    if func is None:
        return classify_param_kind(ptype, is_static_protocol_param)
    return capture_kind(func, name, ptype, is_static_protocol_param)


def _template_binding(cpp_template: str | None, declared: TpyType | None) -> bool:
    """A binding's parameter declared `declared` is a C++ template parameter:
    declared over an open type, or a protocol a `@cpp_template` takes as
    it is. An inline template specialized for the call (a builtin stub with
    no declaration of its own, `declared` None, its protocol parameters
    already substituted) declares none it could convert to."""
    if declared is None:
        return True
    return contains_type_param(declared) or (
        cpp_template is not None and protocol_slot(declared) is not None)


def _binding_template(root: FunctionInfo, index: int) -> bool:
    """`_template_binding` of parameter `index` of binding `root`: a
    `@cpp_template`'s declaration as written (`declaring_def`; none when
    it has none, a parameter it does not declare is no template one),
    else the registered parameter."""
    if root.cpp_template is None:
        return _template_binding(None, root.params[index].type)
    declaration = declaring_def(root)
    if declaration is None:
        return _template_binding(root.cpp_template, None)
    params = declaration.params
    return 0 <= index < len(params) and _template_binding(root.cpp_template, params[index][1])


def _deduction(name: str, ptype: TpyType, fn_index: int, *, binding: bool,
               template: 'Callable[[], bool]', captured: bool, vararg: bool,
               registry: 'TypeRegistry') -> Deduction | None:
    if binding:
        return Deduction(Deduced.CPP_TEMPLATE) if template() else None
    if captured:
        return Deduction(Deduced.CAPTURE)
    if is_fn_type(ptype):
        return Deduction(Deduced.FN, index=fn_index)
    bare = unwrap_ref_type(ptype)
    if vararg and is_varargs(bare):
        return Deduction(Deduced.VARARG, const=varargs_is_readonly(bare))
    alts = protocol_param_alternatives(ptype, resolve_protocol_type)
    if alts is not None:
        unwrapped = unwrap_readonly(bare)
        owning = (isinstance(unwrapped, OwnType)
                  or owning_element_slot(unwrapped, registry))
        return Deduction(Deduced.STATIC_PROTOCOL, owning=owning,
                         protocols=tuple(a for a in alts if a is not NONE),  # type: ignore[misc]
                         nullable=NONE in alts)
    return None


def _param_types(callee: 'FunctionInfo | TpyFunction',
                 resolve: 'Callable[[TpyType], TpyType] | None' = None) -> list[TpyType]:
    if isinstance(callee, FunctionInfo):
        root = callee.root
        return [root.param_type_as_declared(i) for i in range(len(root.params))]
    whole = callee.declares_whole_readonly
    return [declared_param_view(resolve(t) if resolve is not None else t, whole)
            for _, t in callee.params]


def _declaration_facts(callee: 'FunctionInfo | TpyFunction', i: int
                       ) -> 'tuple[str, TpyFunction | None, bool, bool]':
    """Parameter `i` of `callee`: its name, the def declaring it, whether
    the callable is declared whole-readonly and whether the parameter is
    readonly by that declaration."""
    if isinstance(callee, FunctionInfo):
        root = callee.root
        return (root.params[i].name, declaring_def(root), root.declares_whole_readonly,
                root.declared_param(i).readonly)
    name, t = callee.params[i]
    whole = callee.declares_whole_readonly
    return name, callee, whole, declared_param(t, whole).readonly


def _is_nested_def(callee: 'FunctionInfo | TpyFunction') -> bool:
    """`callee` is a nested def, or the function a call of one resolves to
    (which no registry holds and `declaring_def` knows no def of)."""
    if not isinstance(callee, FunctionInfo):
        return callee.is_nested_def
    compiler = get_current_compiler()
    return compiler is not None and callee.root in compiler.nested_def_of


def declared_readonly_at(callee: 'FunctionInfo | TpyFunction', i: int) -> bool:
    """THE declared const of parameter `i` of `callee` (`ParamDecl.const`):
    readonly by its declaration, but for a lexical capture, which binds
    the enclosing variable."""
    name, func, _, readonly = _declaration_facts(callee, i)
    return readonly and not (func is not None and func.is_capture(name))


def _decl_at(callee: 'FunctionInfo | TpyFunction', i: int, ptype: TpyType,
             fn_index: int, registry: 'TypeRegistry') -> ParamDecl:
    name, func, whole, _ = _declaration_facts(callee, i)
    const = declared_readonly_at(callee, i)
    if _is_nested_def(callee):
        # A closure or a frame member declares no template: an `Fn` is the
        # `std::function` its type spells, a protocol its plain type.
        return ParamDecl(name=name, type=ptype, readonly=const,
                         passing=ptype.param_passing(const), whole=whole)
    if isinstance(callee, FunctionInfo):
        root = callee.root
        # A protocol requirement's spelling is the dispatch to its
        # implementation, not a binding declaring its parameters.
        binding = is_binding(root) and not signature_only(root)
        vararg = root.params[i].is_variadic
        template = lambda: _binding_template(root, i)  # noqa: E731
        resumable = root.is_generator or root.is_async
    else:
        binding = is_binding(callee)
        vararg = callee.vararg_name == name
        template = lambda: _template_binding(callee.cpp_template, ptype)  # noqa: E731
        resumable = callee.is_generator or callee.is_async
    captured = func is not None and func.is_capture(name)
    return ParamDecl(
        name=name, type=ptype, readonly=const,
        passing=ptype.param_passing(const),
        capture=_capture(func, name, ptype, resumable),
        deduced=_deduction(name, ptype, fn_index, binding=binding, template=template,
                           captured=captured, vararg=vararg, registry=registry),
        dynamic=dynamic_protocol_param(ptype), whole=whole)


def param_decls(callee: 'FunctionInfo | TpyFunction', registry: 'TypeRegistry',
                resolve: 'Callable[[TpyType], TpyType] | None' = None
                ) -> tuple[ParamDecl, ...]:
    """Every parameter of `callee` as declared (`ParamDecl`): a FunctionInfo
    is read at its root -- the declaration a call view binds -- and a
    `TpyFunction` with no FunctionInfo (a nested def, a generator
    expression's function) from its own parameters, each at the type
    `resolve` gives it. `registry` resolves what the parameter types name.
    O(params)."""
    types = _param_types(callee, resolve)
    out: list[ParamDecl] = []
    fn_index = 0
    for i, ptype in enumerate(types):
        out.append(_decl_at(callee, i, ptype, fn_index, registry))
        if is_fn_type(ptype):
            fn_index += 1
    return tuple(out)


def body_info(registry: 'TypeRegistry', func: 'TpyFunction',
              record_name: str | None) -> FunctionInfo | None:
    """The registry FunctionInfo of body `func`, a stub's included: the one
    registered from its declaration, on record `record_name` for a method,
    in the function registry otherwise; None for a body registered
    nowhere (a nested def lives in its enclosing body's namespace)."""
    if record_name is not None:
        return body_method_info(registry.get_record(record_name), func)
    return body_function_info(registry, func)


def body_param_decls(declaration: 'TpyFunction', owning: FunctionInfo | None,
                     registry: 'TypeRegistry') -> tuple[ParamDecl, ...]:
    """The parameters of body `declaration` as declared: its registered
    FunctionInfo's (`owning`), else its own."""
    return param_decls(declaration if owning is None else owning, registry)


def param_decl(callee: 'FunctionInfo | TpyFunction', i: int,
               registry: 'TypeRegistry') -> ParamDecl:
    """Parameter `i` of `callee` as declared (`param_decls`)."""
    types = _param_types(callee)
    return _decl_at(callee, i, types[i], sum(1 for t in types[:i] if is_fn_type(t)), registry)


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
    # A generator's or coroutine's factory, which builds its frame.
    FRAME_FACTORY = auto()
    # The frame's constructor, which the factory and an inline `await`
    # construct the frame through.
    FRAME_CTOR = auto()
    # The frame's field holding the parameter across suspensions.
    FRAME_FIELD = auto()
    # A lambda's parameter bound to the storage element its call hands it.
    LAMBDA_ELEMENT = auto()
    # A lambda's parameter as the `std::function` holding it declares it.
    LAMBDA_CALLABLE = auto()


def lambda_param_decl(name: str, typ: TpyType, const: bool) -> ParamDecl:
    """A lambda's parameter: a lambda declares no types, so its type is the
    one inferred from the slot it fills and its const its binding's
    (`const`: nothing writes through it)."""
    view = ReadonlyType(typ) if const and not isinstance(typ, ReadonlyType) else typ
    return ParamDecl(name, view, const, view.param_passing(const))


def receiver_decl(typ: TpyType, readonly: bool) -> ParamDecl:
    """A method's receiver as the parameter 0 its signature binds: the
    record at the access its declaration binds it (`method_receiver`'s
    `emits_const`, a method stub's `@readonly`)."""
    return ParamDecl("self", typ, readonly, typ.param_passing(readonly), whole=readonly)


def requirement_param_decls(sig: MethodSignature, whole_readonly: bool
                            ) -> tuple[ParamDecl, ...]:
    """Every parameter of protocol requirement `sig` as declared where it is
    read with whole-readonly flag `whole_readonly`: a concept's requirement
    (`requirement_whole_readonly`), a `@dynamic` vtable slot (its
    `readonly`). A requirement is a dispatch to its conformer, so no
    parameter deduces its type or is held by a frame."""
    out: list[ParamDecl] = []
    for name, t in sig.params:
        view = declared_param_view(t, whole_readonly)
        readonly = declared_param(t, whole_readonly).readonly
        out.append(ParamDecl(name, view, readonly, view.param_passing(readonly),
                             dynamic=dynamic_protocol_param(view), whole=whole_readonly))
    return tuple(out)


class ResultShape(Enum):
    """Where a body hands out its value (`ResultDecl.shape`)."""
    # The function's own C++ return.
    SIGNATURE = auto()
    # A coroutine's Poll payload.
    ASYNC_PAYLOAD = auto()
    # A generator's element slot.
    GENERATOR_SLOT = auto()
    # A constructor's: the record it builds, handed to the caller.
    CONSTRUCTION = auto()


class ResultDecl(NamedTuple):
    """How a function declares the value its body hands out (`result_decl`):
    the shape, the type, whether the return is declared const, and the
    `@error_return` error type it is wrapped with."""
    shape: ResultShape
    type: TpyType
    const: bool = False
    error: 'str | None' = None


def result_decl(func: 'TpyFunction', *, member: bool,
                resolve: 'Callable[[TpyType], TpyType] | None' = None,
                constructs: TpyType | None = None) -> ResultDecl:
    """The one decision of the type `func` declares the value its body hands
    out with, which its printer spells and its lowering builds a returned
    or yielded None at. `member`: a record's method, whose return is never
    const-qualified by the receiver's const (`emits_const`). A nested
    def, a closure or a frame member, declares its return at the type `resolve` gives it
    (none where its annotation is unresolved), neither const nor wrapped.
    `constructs`: `func` is the `__init__` of a construction of that record,
    which hands its caller the record by value (`construction_result`)."""
    if constructs is not None:
        return construction_result(constructs)
    if func.is_generator:
        return ResultDecl(ResultShape.GENERATOR_SLOT, func.generator_yield_type)
    if func.is_async:
        return ResultDecl(ResultShape.ASYNC_PAYLOAD, func.return_type)
    if func.is_nested_def:
        rt = func.return_type
        if not isinstance(rt, TpyType):
            rt = VoidType()
        elif resolve is not None:
            rt = resolve(rt)
        return ResultDecl(ResultShape.SIGNATURE, rt)
    return ResultDecl(ResultShape.SIGNATURE, func.return_type,
                      const=func.emits_const and not member,
                      error=func.error_return or None)


def construction_result(record: TpyType) -> ResultDecl:
    """The result a construction of `record` declares: the record, owned
    by the caller (`Own[R]`)."""
    return ResultDecl(ResultShape.CONSTRUCTION, OwnType(record))


def initializer_stub(fi: FunctionInfo) -> bool:
    """`fi` is a type's initializer (an instance `__init__` some type
    declares), whose call hands back the record it builds
    (`construction_result`) rather than its own None return."""
    return (fi.is_method and fi.name == "__init__" and not fi.is_staticmethod
            and bool(fi.owning_type_qname))


class DeclaredContract(NamedTuple):
    """A callable's contract as its declaration states it, read by the
    deciders (`param_decls`, `result_decl`, `receiver_decl`): what every
    completed node publishing that contract -- a body, a frame, a
    signature -- carries. `params` stop short of a method's receiver, which
    is `receiver`."""
    params: tuple[ParamDecl, ...]
    result: ResultDecl | None
    receiver: ParamDecl | None = None


def declared_contract(declaration: 'TpyFunction', owning: FunctionInfo | None,
                      registry: 'TypeRegistry', *, member: bool,
                      receiver: 'THIRBorrowedRecord | None' = None,
                      constructs: TpyType | None = None) -> DeclaredContract | None:
    """The contract of body `declaration`, whose registered FunctionInfo is
    `owning` (`body_param_decls`), for the validator to compare a completed
    node against; `receiver` is the record a method binds as its receiver,
    `constructs` the record a constructor builds (`result_decl`). None
    outside the test harness."""
    if not ASSERT_PARAM_DECLS:
        return None
    return DeclaredContract(
        body_param_decls(declaration, owning, registry),
        result_decl(declaration, member=member, constructs=constructs),
        receiver_decl(receiver.type, receiver.readonly) if receiver is not None else None)


def published_params(params: 'Iterable[ParamDecl | None]') -> tuple[ParamDecl, ...] | None:
    """`params` as a signature publishes them: None when any is unpublished
    (a hand-built body)."""
    out = tuple(params)
    return out if all(p is not None for p in out) else None
