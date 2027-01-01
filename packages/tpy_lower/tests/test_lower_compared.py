"""Nothing that a declaration records is left out of the comparison with the
compiler in silence: each field, changed to something else in every declaration
that has it, is noticed, or it is in the list of those that are not compared."""

from __future__ import annotations

import pathlib as files
from collections import Counter, defaultdict
from collections.abc import Iterator, Mapping
from dataclasses import fields, is_dataclass, replace
from enum import Enum
from typing import Any

import asked
from compiled import compiled, program
from tpy_lower import declarations
from tpy_lower.declarations import func_ids
from tpy_lower.sema import all_classes, class_id, is_protocol
from tpy_thir import (
    Binding, BindingKind, Borrowed, BuiltinDecl, Change, ClassDecl, ClassType, Effects, FieldDecl,
    FunctionDecl, Index, NativeClass, NativeFunction, ParamDecl, ParamKind, Path, Program,
    ProtocolDecl, Ref, Type, TypeParam, Unit,
)

PROGRAM = files.Path(__file__).parent / "who_hands_over" / "main.py"

NOT_COMPARED = {
    "FunctionDecl.id": "it finds the function, in the compiler and in THIR",
    "FunctionDecl.locals": "a declaration has none",
    "FunctionDecl.lines": "a declaration has no statements",
    "Effects.output": "the compiler records nothing about it, so it is never set",
    "Effects.fails": "the compiler records nothing about it, so it says anything can happen",
    "FieldDecl.default": "lowered with the class when a program has it",
    "ParamDecl.default": "a declaration of a library function that is asked for alone has none",
    "ClassDecl.id": "it finds the class, in the compiler and in THIR",
    "ProtocolDecl.id": "it finds the protocol, in the compiler and in THIR",
    "BuiltinDecl.id": "it finds the class, in the compiler and in THIR",
}

# What a field may hold that holds nothing.
SOMETHING: Mapping[str, Any] = {
    "FunctionDecl.params": ParamDecl("a", Unit()), "FunctionDecl.type_params": TypeParam("A"),
    "FunctionDecl.body": NativeFunction(),
    "NativeFunction.bindings": Binding(BindingKind.FUNCTION, "f"), "NativeFunction.adopts": 0,
    "NativeClass.bindings": Binding(BindingKind.TYPE, "c"), "NativeClass.like": Unit(),
    "TypeParam.bound": ClassType(asked.OBJECT),
    "Effects.reads": Path(0), "Effects.writes": (Path(0), Change.RESIZES),
    "Effects.keeps": (Path(0), Path(0)), "Effects.result_from": Path(0),
    "ClassDecl.type_params": TypeParam("A"), "ClassDecl.fields": FieldDecl("a", Unit()),
    "ProtocolDecl.type_params": TypeParam("A"), "ProtocolDecl.extends": ClassType(asked.OBJECT)}
# The other thing that may stand in a field, where it holds this.
INSTEAD: Mapping[tuple[str, type], Any] = {
    ("FunctionDecl.body", NativeFunction): None, ("ClassDecl.fields", NativeClass): (),
    ("ClassDecl.fields", tuple): NativeClass(), ("TypeParam.bound", ClassType): None}


def other_types(t: Type) -> Iterator[Type]:
    yield Unit() if t != Unit() else ClassType(asked.OBJECT)
    if isinstance(t, (Ref, Borrowed)):
        yield replace(t, readonly=not t.readonly)
        yield t.target
        yield from (replace(t, target=x) for x in other_types(t.target)
                    if not isinstance(x, (Ref, Borrowed)))
        return
    yield Ref(t)
    if isinstance(t, ClassType):
        yield replace(t, id=replace(t.id, name=t.id.name + "_"))
        for k, a in enumerate(t.args):
            for x in [a + 1] if isinstance(a, int) else other_types(a):
                yield replace(t, args=(*t.args[:k], x, *t.args[k + 1:]))


def others(name: str, value: Any, inside: bool = False) -> Iterator[tuple[str, Any]]:
    """The value of the field `name` with one thing in it changed, and the name of
    the innermost field that is. `inside`: it is one of several values there."""
    if name in NOT_COMPARED:
        return
    if (name, type(value)) in INSTEAD:
        yield name, INSTEAD[name, type(value)]
    if isinstance(value, Type):
        yield from ((name, t) for t in other_types(value))
    elif isinstance(value, bool):
        yield name, not value
    elif isinstance(value, int):
        yield name, value + 1
    elif isinstance(value, str):
        yield name, value + "_"
    elif isinstance(value, Enum):
        yield from ((name, x) for x in type(value) if x is not value)
    elif isinstance(value, Mapping):
        yield name, {} if value else {"cpp": SOMETHING[name]}
        yield from ((n, {**value, k: x}) for k, v in value.items() for n, x in others(name, v))
    elif isinstance(value, (tuple, frozenset)):
        kind, parts = type(value), list(value)
        if parts and not inside:
            yield name, kind(parts[1:])
        elif not parts and name in SOMETHING:
            yield name, kind([SOMETHING[name]])
        for k, part in enumerate(parts):
            of = f"{name}.{type(part).__name__}" if isinstance(part, Enum) else name
            yield from ((n, kind([*parts[:k], x, *parts[k + 1:]]))
                       for n, x in others(of, part, True))
    elif is_dataclass(value) and not isinstance(value, type):
        # What is said of a path depends on what the path is there for.
        of = name if isinstance(value, Path) else type(value).__name__
        for f in fields(value):
            for n, x in others(f"{of}.{f.name}", getattr(value, f.name)):
                try:
                    yield n, replace(value, **{f.name: x})
                except ValueError:
                    pass  # nobody can write that down
    elif value is None:
        yield name, SOMETHING.get(name, "something")


def other_copyable(c: ClassDecl) -> Iterator[ClassDecl]:
    """One more type parameter that has to be copyable, or one less, or none can be."""
    yield replace(c, copyable=() if c.copyable is None else None)
    if c.copyable is not None:
        for p in c.type_params:
            if p.kind is not ParamKind.NUMBER:
                yield replace(c, copyable=tuple({p.name} ^ set(c.copyable)))


def test_every_field_is_compared_or_said_not_to_be() -> None:
    tried: Counter[str] = Counter()
    missed: dict[str, list[object]] = defaultdict(list)

    def note(name: str, noticed: bool, changed: object) -> None:
        tried[name] += 1
        if not noticed:
            missed[name].append(changed)

    with compiled(PROGRAM) as modules:
        known = all_classes(modules)
        p = program(declarations(modules))
        nothing = ClassDecl(asked.OBJECT)
        builtins = {b.id: b for b in p.builtins}
        index = Index(replace(p, classes=(*p.classes, nothing)))
        for f, fid in func_ids(modules):
            thir = index.functions.get(fid)
            if thir is None:
                continue
            effects = thir.native.effects if thir.native is not None else Effects()
            assert (thir.statements, thir.locals, thir.lines) == ((), (), {})
            assert (effects.output, effects.fails) == (Effects.output, Effects.fails)
            of_compiler = asked.asked(f)
            assert asked.different(of_compiler, asked.told(thir, index)) == {}
            for name, x in others("", thir):
                note(name, bool(asked.different(of_compiler, asked.told(x, index))), x)
        for c in known:
            if is_protocol(c):
                protocol = index.protocols.get(class_id(c))
                if protocol is not None:
                    assert asked.different(*asked.protocol_facts(c, protocol, index)) == {}
                    for name, y in others("", protocol):
                        note(name, bool(asked.different(*asked.protocol_facts(c, y, index))), y)
                continue
            builtin = builtins.get(class_id(c))
            if builtin is not None:
                assert asked.different(*asked.builtin_facts(c, builtin)) == {}
                for name, b in others("", builtin):
                    note(name, bool(asked.different(*asked.builtin_facts(c, b))), b)
                continue
            cls = index.classes.get(class_id(c))
            if cls is None:
                continue
            alone = Index(Program((), (), (cls, nothing), p.protocols, (), ""))
            assert asked.different(*asked.class_facts(c, cls, alone)) == {}
            changed = [(n, x) for n, x in others("", cls) if n != "ClassDecl.copyable"]
            changed += [("ClassDecl.copyable", x) for x in other_copyable(cls)]
            for name, x in changed:
                alone = Index(Program((), (), (x, nothing), p.protocols, (), ""))
                note(name, bool(asked.different(*asked.class_facts(c, x, alone))), x)
    assert {n: (len(xs), xs[0]) for n, xs in missed.items()} == {}
    every = {f"{c.__name__}.{f.name}" for c in (
        FunctionDecl, ParamDecl, TypeParam, NativeFunction, Effects, Binding, ClassDecl,
        FieldDecl, NativeClass, ProtocolDecl, BuiltinDecl) for f in fields(c)}
    every.remove("NativeFunction.effects")  # each part of it is changed
    assert every <= tried.keys() | NOT_COMPARED.keys()
