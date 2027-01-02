"""What the compiler decided about a function."""

from __future__ import annotations

from dataclasses import replace

from tpyc.facts import FactNotFinal
from tpyc.modules.type_resolution import owning_element_slot
from tpyc.sema.analyzer import SemanticAnalyzer
from tpyc.typesys import (
    CallSpellingKind, ElementEffect, FunctionInfo, MethodSignature, NoneType, ProtocolInfo,
    RecordInfo, TpyType, VoidType, call_spelling, declared_param, is_binding,
    requirement_declared_params, requirement_whole_readonly, unwrap_own, unwrap_ref_type,
)

from tpy_thir import Binding, BindingKind, Type, Unit

from ..errors import MissingFact, NotSupported
from .registered import Cls, Func, line
from .types import Slot, is_open, slot_of


def module(f: Func) -> str:
    """The module that declares a function outside a class."""
    i = f.info
    assert isinstance(i, FunctionInfo)
    # What the compiler handles itself says it in its own name only.
    known_by = i.builtin_decorator_key or i.qualified_name
    found = i.originating_module or known_by.rpartition(".")[0]
    if not found:
        raise MissingFact(line(f), f"module that declares {f.info.name}", "registration")
    return found


def refuse_form(f: Func) -> None:
    """A function that is no plain function."""
    if isinstance(f.info, MethodSignature):
        return
    i = f.info
    for is_it, what in ((i.builtin_decorator_key is not None, "a decorator used as a function"),
                        (i.special_handling, "a function the compiler handles itself"),
                        (i.is_async, "an async function"),
                        (i.is_generator, "a generator"),
                        (i.is_classmethod, "a classmethod"),
                        (i.error_return_type is not None, "a function that returns its error"),
                        (i.native_cpp_return_type not in (None, i.return_type),
                         "a native function whose C++ result has a type of its own"),
                        (any(p.is_variadic or p.is_kwargs for p in i.params),
                         "a parameter that takes any number of arguments")):
        if is_it:
            raise NotSupported(line(f), what)


def receiver(f: Func) -> str:
    """The receiver form as declared: borrowed, readonly, owned or none."""
    if isinstance(f.info, MethodSignature):
        return "readonly" if requirement_whole_readonly(f.info, _protocol(f)) else "borrowed"
    if f.owner is None or f.info.is_staticmethod:
        return "none"
    if f.info.is_consuming:
        return "owned"
    return "readonly" if f.info.declared_readonly else "borrowed"


def _protocol(f: Func) -> ProtocolInfo:
    assert f.owner is not None and isinstance(f.owner.info, ProtocolInfo)
    return f.owner.info


def params(f: Func) -> list[tuple[str, Slot]]:
    if isinstance(f.info, MethodSignature):
        found = zip((n for n, _ in f.info.params),
                    requirement_declared_params(f.info, _protocol(f)))
        return [(n, _param(f, d.core, d.readonly, d.readonly)) for n, d in found]
    out = []
    for i, p in enumerate(f.info.params):
        d = f.info.declared_param(i)
        # What a built-in class with type parameters is made from is asked for by
        # the type alone, not by whether the constructor changes it.
        by_type = f.info.name == "__init__" and _is_builtin_generic(f.owner)
        out.append((p.name, _param(f, d.core, d.readonly,
                                   declared_param(p.type, whole=False).readonly
                                   if by_type else d.readonly)))
    return out


def _is_builtin_generic(c: Cls | None) -> bool:
    return (c is not None and isinstance(c.info, RecordInfo) and bool(c.info.type_params)
            and c.info.builtin_type_key is not None)


def _param(f: Func, t: TpyType, readonly: bool, takes_readonly: bool) -> Slot:
    """`takes_readonly`: whether something readonly may be given for it."""
    slot = slot_of(f, t, readonly)
    if owning_element_slot(t, f.at.ctx.registry):
        if takes_readonly:
            raise NotSupported(line(f), "a readonly parameter that wants elements handed over")
        return replace(slot, elements=True, readonly=False)
    if _is_one_of_a_kind(f.at, t):
        raise NotSupported(line(f), f"a parameter that is lent {t}, a value that is never copied")
    return slot


def _is_one_of_a_kind(at: SemanticAnalyzer, t: TpyType) -> bool:
    """A value of which there is no second one, and which is not handed over."""
    t = unwrap_ref_type(t)
    record = at.ctx.registry.get_record_for_type(t) if t.is_value_type() else None
    return record is not None and at.ctx.is_type_non_copyable(t)


def result(f: Func) -> Type:
    t = f.info.return_type
    if t is None or isinstance(t, (VoidType, NoneType)):
        return Unit()
    found = slot_of(f, t)
    if found.type is not None:
        # A protocol's own `T` may be a reference, so it has to be said.
        if found.owned and is_open(unwrap_own(unwrap_ref_type(t)), f):
            raise NotSupported(line(f), f"a protocol whose method gives {t}")
        return found.type
    assert found.protocol is not None
    if found.readonly:
        raise NotSupported(line(f), "a readonly object behind a protocol as a result")
    return found.protocol


def is_native(f: Func) -> bool:
    """Whether C++ provides it: neither a body does, nor whatever class has the
    protocol."""
    return isinstance(f.info, FunctionInfo) and is_binding(f.info)


def is_generated(f: Func) -> bool:
    """Whether a macro made it for its class."""
    return (isinstance(f.info, FunctionInfo) and f.info.body is not None
            and f.info.body.is_macro_generated)


def binding(f: Func) -> Binding | None:
    """How C++ spells a native function, as declared; None: a constructor that
    has no name of its own, only that of its class, and an operator of a number,
    which belongs to the language."""
    i = f.info
    assert is_native(f) and isinstance(i, FunctionInfo)
    spelling = call_spelling(i)
    if spelling.kind is CallSpellingKind.MEMBER and spelling.text == "__init__":
        return None
    if spelling.kind is CallSpellingKind.OPERATOR:
        return None
    assert spelling.text is not None
    if spelling.kind is CallSpellingKind.TEMPLATE:
        return Binding(BindingKind.TEMPLATE, spelling.text)
    is_method = receiver(f) != "none" and spelling.kind is CallSpellingKind.MEMBER
    return Binding(BindingKind.METHOD if is_method else BindingKind.FUNCTION, spelling.text)


def promises(f: Func) -> bool:
    """Whether a function without a body does nothing beside what its
    declaration says. A pure one is one that writes nothing, too."""
    return isinstance(f.info, FunctionInfo) and (f.info.is_transient or f.info.is_pure)


def is_pure(f: Func) -> bool:
    return isinstance(f.info, FunctionInfo) and f.info.is_pure


def moves_none(f: Func) -> bool:
    """Whether the elements that are there stay where they are; it may add one."""
    return isinstance(f.info, FunctionInfo) and f.info.native_mutates


def stores_its_arguments(f: Func) -> bool:
    return (isinstance(f.info, FunctionInfo)
            and f.info.native_element_effect is ElementEffect.INSERT)


def is_element_access(f: Func) -> bool:
    """Whether it reads or writes the element its first argument names, and
    does nothing else."""
    return isinstance(f.info, FunctionInfo) and bool(f.info.element_access)


def unchecked(f: Func) -> Func | None:
    twin = f.info.unchecked_twin if isinstance(f.info, FunctionInfo) else None
    return Func(twin.root, f.owner, f.at) if twin is not None else None


def is_same(f: Func, g: Func) -> bool:
    """Whether two functions of one name and class are one declaration. The twin
    that the compiler keeps is an object of its own, not the registered one."""
    def declared(i: FunctionInfo | MethodSignature) -> tuple[object, ...]:
        assert isinstance(i, FunctionInfo)
        return [p.type for p in i.params], i.declared_readonly, i.type_param_bounds

    return declared(f.info) == declared(g.info)


def result_from(f: Func) -> frozenset[int]:
    """The parameters the result may refer to, `self` as -1."""
    found = f.info.return_borrows_from if isinstance(f.info, FunctionInfo) else None
    if found is None:
        raise MissingFact(line(f), f"answer what the result of {f.info.name} refers to",
                          "the borrow analysis")
    return found


def adopts(f: Func) -> frozenset[int]:
    """The parameters whose value the result may take over, `self` as -1."""
    return f.info.adopted_params if isinstance(f.info, FunctionInfo) else frozenset()


def result_from_elements(f: Func) -> frozenset[int]:
    """Those of `result_from` whose elements the result refers to, never the
    object itself."""
    return f.info.element_borrows_from if isinstance(f.info, FunctionInfo) else frozenset()


def may_interrupt(f: Func) -> bool:
    """What a protocol asks for says nothing about it, so a function that has it may."""
    if not isinstance(f.info, FunctionInfo):
        return True
    try:
        return f.info.may_interrupt_answer()
    except FactNotFinal:
        # Sema skips a body that nothing reaches, so nothing is known of it: it may.
        return True


def is_noalloc(f: Func) -> bool:
    return isinstance(f.info, FunctionInfo) and f.info.is_noalloc
