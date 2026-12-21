"""The declaration record (`ParamDecl`): what a callable's signature
publishes for each parameter equals what any reader asks of the
declaration on demand, at every shape whose declaration is read from
another place than its body: a call view, a protocol requirement read
through a child protocol, an `@overload` stub, an `@auto_readonly` clone
pair, a forward or recursive call, another module of an import cycle."""

from __future__ import annotations

import ast
import copy
import dataclasses
from collections.abc import Callable
from pathlib import Path
from typing import TypeVar

import pytest

from ..compilation_context import activate_compiler
from ..parse.nodes import TpyCall, TpyFunction, TpyMethodCall
from ..frame_capture import FrameCaptureKind
from ..type_def_registry import ParamPassing, protocol_info_of
from ..typesys import (INT32, STR, FunctionInfo, NominalType, ReadonlyType, TypeParamRef, declaring_def,
                       make_fn_type, return_representation, unwrap_ref_type)
from .lower import callables, expressions, frame, functions, resumable
from .lower.callables import MethodCallees, method_callee, method_receiver
from .signature import body_info
from .nodes import (THIRBorrowedRecord, THIRCallableSignature, THIRFunction, THIRNode, THIRParam,
                    THIRResolvedCallee, THIRStubCallee, body_header, iter_children)
from .param_contract import instantiation_storage, param_contract
from .signature import (DeclaredContract, Deduced, Deduction, ParamDecl, ResultDecl, ResultShape,
                        declared_contract, param_decl, param_decls, receiver_decl, result_decl)
from .validate import THIRValidationError, _signature_problem, validate_function
from .testutil import _compile, _entry, requirement_param_decls


LIB = """\
from tpy import int32, readonly, ValueType

class Cell[T: ValueType]:
    v: T
    def __init__(self, v: T):
        self.v = v

    @readonly
    def bump(self, x: T) -> T:
        # The body rebinds `x`: a body fact, which never reaches callers.
        x = self.v
        return x
"""

SOURCE = """\
from enum import Enum
from typing import Callable, Iterable, Iterator, Protocol, TypedDict, overload
from tpy import int32, readonly, dynamic, auto_readonly, Own, Fn, Send, Sync
from tpy.extern import cpp_template
from lib import Cell

class P:
    n: int32
    def __init__(self, n: int32):
        self.n = n

class Reader(Protocol):
    @readonly
    def read(self, p: P) -> int32: ...

class SubReader(Reader, Protocol):
    def size(self) -> int32: ...

@dynamic
class Sink(Protocol):
    def put(self, p: P) -> int32: ...

class Impl(Sink):
    @readonly
    def read(self, p: P) -> int32:
        return p.n
    def size(self) -> int32:
        return 1
    def put(self, p: P) -> int32:
        return p.n

class Box:
    items: list[P]
    def __init__(self):
        self.items = []

    @auto_readonly
    def first(self, i: int32) -> P:
        return self.items[i]

@overload
def scale(p: P, k: int32) -> int32: ...
@overload
def scale(p: P, k: float) -> int32: ...
def scale(p: P, k: int32 | float) -> int32:
    k = 2
    return p.n * int32(k)

def early(p: readonly[P]) -> int32:
    # Forward call: `later` is declared below.
    return later(p, 3)

def later(p: readonly[P], n: int32) -> int32:
    if n <= 0:
        return p.n
    return sum(walk(p, n))

def walk(p: readonly[P], n: int32) -> Iterator[int32]:
    # Mutual recursion through a generator.
    yield later(p, n - 1)

def drain(xs: Iterable[Own[P]], keep: Fn[[int32], bool], *more: int32) -> int32:
    t = 0
    for x in xs:
        if keep(x.n):
            t += x.n
    return t + len(more)

def through(r: SubReader, s: Sink, p: P) -> int32:
    return r.read(p) + s.put(p)

@cpp_template("(static_cast<void>({1}), {0})")
def ident[T](x: T, n: int32) -> T: ...

def gsum(xs: list[int32], k: int32) -> int32:
    # The generator expression's function captures `k`.
    return sum(x + k for x in xs)

class Pt(TypedDict):
    x: int32
    y: int32

def identity(x: P) -> P:
    return x

def maybe_sink(s: Sink | None, r: readonly[Sink] | None) -> int32:
    # Nullable @dynamic protocol parameters: taken by pointer, adapted.
    return 0

def marked_sink(s: Send[Sink], r: Sync[readonly[Sink]], m: Send[Sink] | None) -> int32:
    # @dynamic protocol parameters under a Send / Sync marker.
    return 0

class Tool:
    n: int32
    def __init__(self, n: int32):
        self.n = n

    @staticmethod
    def st(p: readonly[P], k: int32) -> int32:
        return p.n + k

    @classmethod
    def cm(cls, p: P, k: int32) -> int32:
        return p.n * k

    @property
    def level(self) -> int32:
        return self.n

    @level.setter
    def level(self, v: int32) -> None:
        self.n = v

class Color(Enum):
    RED = 1
    BLUE = 2

    def shade(self, p: readonly[P], k: int32) -> int32:
        return p.n + k

def main() -> None:
    p = P(2)
    c = Cell[int32](4)
    b = Box()
    b.items.append(P(1))
    i = Impl()
    print(c.bump(1), early(p), scale(p, 2), b.first(0).n, through(i, i, p),
          drain([P(3)], lambda n: n > 0, 1, 2))
    extras()

def extras() -> None:
    pt = Pt(x=1, y=2)
    print(ident(4, 1), gsum([1, 2], 3), pt["x"])
    t = Tool(1)
    t.level = 4
    p = P(5)
    print(Tool.st(p, 1), Tool.cm(p, 2), t.level, Color.RED.shade(p, 3),
          maybe_sink(None, None))

main()
"""


@pytest.fixture(scope="module")
def program(tmp_path_factory: pytest.TempPathFactory):
    folder = tmp_path_factory.mktemp("signature")
    (folder / "lib.py").write_text(LIB)
    compiler, modules = _compile(SOURCE, extra_lib_dirs=[folder])
    entry = _entry(modules)
    _, ctx = compiler.generate_code_and_thir(entry)
    others = {m.name: compiler.generate_code_and_thir(m)[1]
              for m in modules if m.name == "lib"}
    return compiler, modules, entry.analyzer, ctx, others


class REG:
    """The entry module's registry, which resolves the declarations' types."""
    registry = None


@pytest.fixture(autouse=True)
def _program_compiler(program):
    # Reads of the program's registry (protocol methods, a callable's body)
    # run under its compiler.
    REG.registry = program[2].registry
    with activate_compiler(program[0]):
        yield


def _module(modules, name):
    return next(m for m in modules if m.name == name)


def _fn(analyzer, name: str) -> FunctionInfo:
    group = analyzer.registry.get_function(name)
    assert group is not None and len(group) == 1, name
    return group[0]


def _defined(ctx, name: str) -> THIRFunction:
    return next(fn for node, fn in ctx.thir_functions.items() if node.name == name)


def _method_calls(func, method: str) -> list:
    """The calls in `func`'s body whose callee is named `method`."""
    found = []
    seen: set[int] = set()

    def walk(n):
        if id(n) in seen:
            return
        seen.add(id(n))
        if (isinstance(n, (TpyCall, TpyMethodCall))
                and getattr(n, "resolved_function_info", None) is not None
                and n.resolved_function_info.root.name == method):
            found.append(n)
        if isinstance(n, (list, tuple)):
            for x in n:
                walk(x)
        elif dataclasses.is_dataclass(n) and not isinstance(n, type) and type(n).__module__.endswith("parse.nodes"):
            for f in dataclasses.fields(n):
                walk(getattr(n, f.name))
    walk(func.body)
    return found


def test_generator_frame_capture_kinds(program) -> None:
    # A generator's readonly record parameter is held by reference, its
    # value parameter by value.
    _, _, analyzer, _, _ = program
    decls = param_decls(_fn(analyzer, "walk"), REG.registry)
    assert decls[0].capture is FrameCaptureKind.REF and decls[0].const
    assert decls[1].capture is FrameCaptureKind.VALUE


def test_contract_holds_the_declaration(program) -> None:
    # The contract keeps the declaration it was asked of, and its per-call
    # facts are today's: a readonly record parameter is a const borrow.
    _, _, analyzer, _, _ = program
    fi = _fn(analyzer, "later")
    c = param_contract(fi, 0, fi.params[0].type, analyzer=analyzer)
    assert c.decl == param_decl(fi, 0, REG.registry)
    assert c.const and c.passing is ParamPassing.CONST_REF
    n = param_contract(fi, 1, fi.params[1].type, analyzer=analyzer)
    assert n.decl == param_decl(fi, 1, REG.registry) and not n.const and n.passing is ParamPassing.VALUE


def test_rebound_readonly_value_type_method_across_modules(program) -> None:
    # `Cell.bump` (another module, `@readonly`, `T: ValueType`) rebinds `x`
    # in its body: the rebinding is the body's fact (`rebound_owned` on the
    # body's parameter); a caller reads the declared const.
    _, modules, _, _, others = program
    lib = _module(modules, "lib").analyzer
    cell = lib.registry.get_record("Cell")
    root, = cell.get_method_overloads("bump")
    decl = param_decl(root, 0, REG.registry)
    assert decl.const and decl.whole
    body = next(fn for node, fn in others["lib"].thir_functions.items() if node.name == "bump")
    assert body.params[-1].decl == decl and body.params[-1].rebound_owned
    # The call's view in `main` reads the root's declaration.
    entry = next(m for m in modules if m.is_entry_point)
    main = next(f for f in entry.ast.functions if f.name == "main")
    call, = _method_calls(main, "bump")
    view = call.resolved_function_info
    assert view.root is root
    assert param_decls(view, REG.registry) == param_decls(root, REG.registry)


def test_readonly_child_protocol_and_dynamic_vtable_slot(program) -> None:
    # A requirement is read through the protocol a call names: `@readonly`
    # `read`, inherited by `SubReader`, is readonly there, and a protocol
    # declared readonly as a whole makes every requirement it inherits
    # readonly. A `@dynamic` protocol's vtable slot reads its owner's.
    _, modules, analyzer, _, _ = program
    entry = next(m for m in modules if m.is_entry_point)
    through = next(f for f in entry.ast.functions if f.name == "through")
    types = dict(through.params)
    child = protocol_info_of(types["r"])
    sig = next(s for s in analyzer.protocols.collect_protocol_methods(child) if s.name == "read")
    through_child = requirement_param_decls(sig, child, analyzer)
    assert [(d.name, d.const) for d in through_child] == [("p", True)]
    call, = _method_calls(through, "read")
    assert param_decls(call.resolved_function_info, REG.registry) == through_child
    sink = protocol_info_of(types["s"])
    slot = analyzer.protocols.protocol_vtable(sink)["put"]
    put, = _method_calls(through, "put")
    put_decls = requirement_param_decls(slot.sig, slot.owner, analyzer)
    assert put_decls == param_decls(put.resolved_function_info, REG.registry)
    assert [(d.name, d.const) for d in put_decls] == [("p", False)]
    # No source spelling declares a whole protocol readonly yet; the rule
    # reads the protocol's flag.
    assert requirement_param_decls(slot.sig, dataclasses.replace(sink, is_readonly=True), analyzer)[0].const


def test_overload_stub_with_rebinding_implementation(program) -> None:
    # The `@overload` stubs declare `k`; the implementation's rebinding of
    # `k` is a body fact no stub's declaration carries.
    _, _, analyzer, _, _ = program
    stubs = analyzer.registry.get_function("scale")
    assert len(stubs) == 2
    for stub in stubs:
        decls = param_decls(stub, REG.registry)
        assert [(d.name, d.const) for d in decls] == [("p", False), ("k", False)]
        assert decls[0].passing is ParamPassing.MUT_REF


def test_auto_readonly_clone_pair(program) -> None:
    # Both clones of an `@auto_readonly` method declare the same parameters;
    # the call binds the definition the const clone publishes, its receiver
    # const.
    _, modules, analyzer, ctx, _ = program
    box = analyzer.registry.get_record("Box")
    clones = box.get_method_overloads("first")
    assert len(clones) == 2
    assert param_decls(clones[0], REG.registry) == param_decls(clones[1], REG.registry)
    entry = next(m for m in modules if m.is_entry_point)
    main = next(f for f in entry.ast.functions if f.name == "main")
    call, = _method_calls(main, "first")
    fi = call.resolved_function_info
    callee = method_callee(fi, analyzer.get_expr_type(call.obj), analyzer, arity=1)
    assert callee is not None
    receiver, *params = callee.signature.params
    assert receiver == receiver_decl(callee.signature.param_types[0], True)
    assert tuple(params) == param_decls(fi.root, REG.registry)


def test_declaration_record_spells_no_cpp() -> None:
    # The record is backend-neutral: `signature.py` imports no speller and
    # reads no C++ spelling.
    tree = ast.parse((Path(__file__).parent / "signature.py").read_text())
    names: set[str] = set()
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            modules.add(node.module or "")
            names.update(a.name for a in node.names)
        elif isinstance(node, ast.Import):
            modules.update(a.name for a in node.names)
        elif isinstance(node, ast.Attribute):
            names.add(node.attr)
        elif isinstance(node, ast.Name):
            names.add(node.id)
    spellers = sorted(n for n in names
                      if n.endswith("_cpp") or "to_cpp" in n or "render" in n)
    assert spellers == []
    assert not any("codegen" in m or m == "emit" or m.endswith(".emit") for m in modules), modules


def test_deductions(program) -> None:
    # How each parameter's type comes from its argument: an owning
    # structural protocol, the first `Fn`, the `*args` pack.
    _, _, analyzer, _, _ = program
    xs, keep, more = param_decls(_fn(analyzer, "drain"), REG.registry)
    # Its one protocol, the declared `Iterable[Own[P]]`, and no None.
    assert xs.deduced == Deduction(Deduced.STATIC_PROTOCOL, owning=True,
                                   protocols=(xs.type,), nullable=False)
    assert isinstance(xs.type, NominalType) and xs.type.name == "Iterable"
    assert keep.deduced == Deduction(Deduced.FN, index=0)
    assert more.deduced is not None and more.deduced.kind is Deduced.VARARG
    assert not any(d.dynamic for d in (xs, keep, more))


def test_body_record_paired_with_another_name_is_refused(program) -> None:
    # A body's records in declaration order, each carried by the parameter
    # of another name, is a lowering bug.
    _, _, analyzer, ctx, _ = program
    fi = _fn(analyzer, "later")
    fn = _defined(ctx, "later")
    declared = DeclaredContract(param_decls(fi, REG.registry), result_decl(fi.root.declaration, member=False))
    validate_function(fn, lowered=True, declared=declared)
    p, n = fn.params
    renamed = (dataclasses.replace(p, name="n"), dataclasses.replace(n, name="p"))
    with pytest.raises(THIRValidationError, match="body parameters differ"):
        validate_function(dataclasses.replace(fn, params=renamed), lowered=True, declared=declared)


def test_const_and_passing_at_a_binding() -> None:
    # An open `T` declared readonly binds a record as a const borrow and a
    # callable as its bare twin; at its own type it passes as declared.
    t = TypeParamRef("T")
    d = ParamDecl("x", t, True, t.param_passing(True), whole=True)
    rec = NominalType("Rec")
    assert d.passing_at(t) is d.passing
    assert d.const_at(rec) and d.passing_at(rec) is rec.param_passing(True)
    fn = make_fn_type((INT32,), INT32)
    assert not d.const_at(fn)
    # A lexical capture binds the enclosing variable, never as const.
    capture = dataclasses.replace(d, deduced=Deduction(Deduced.CAPTURE))
    assert not capture.const_at(rec)


def test_template_binding_takes_the_instantiation_storage(program) -> None:
    # A `@cpp_template` callable's open parameter is a C++ template
    # parameter; its `int32` one is not.
    _, _, analyzer, _, _ = program
    fi = _fn(analyzer, "ident")
    x, n = param_decls(fi, REG.registry)
    assert x.deduced == Deduction(Deduced.CPP_TEMPLATE) and x.instantiation_storage
    assert n.deduced is None and not n.instantiation_storage
    assert instantiation_storage(fi, 0, REG.registry) and not instantiation_storage(fi, 1, REG.registry)


NESTED_DEDUCTIONS = """
from typing import Iterator, Protocol
from tpy import Fn, int32, dynamic

class Named(Protocol):
    def name(self) -> str: ...

@dynamic
class Shape(Protocol):
    def area(self) -> int32: ...

def gen() -> Iterator[int32]:
    def inner(f: Fn[[int32], int32], p: Named, s: Shape) -> int32:
        return f(s.area())
    yield 1
"""


def test_nested_def_deduces_nothing_to_either_reader() -> None:
    # A nested def declares no template parameter and no adapter: its own
    # def and the function its calls resolve to say the same.
    compiler, modules = _compile(NESTED_DEDUCTIONS)
    with activate_compiler(compiler):
        registry = next(m for m in modules if m.is_entry_point).analyzer.registry
        (fi, func), = ((fi, f) for fi, f in compiler.nested_def_of.items() if f.name == "inner")
        called = param_decls(fi, registry)
        assert called == param_decls(func, registry)
        assert not any(d.deduced or d.dynamic for d in called)


def test_generator_expression_capture(program) -> None:
    # The generator expression's function takes the enclosing `k` as a
    # lexical capture: deduced from it, held as the enclosing storage, not
    # const.
    _, modules, _, _, _ = program
    entry = next(m for m in modules if m.is_entry_point)
    genexpr = next(f for f in entry.ast.functions
                   if any(f.is_capture(n) for n, _ in f.params))
    decls = {d.name: d for d in param_decls(genexpr, REG.registry)}
    k = decls["k"]
    assert k.deduced == Deduction(Deduced.CAPTURE)
    assert k.capture is FrameCaptureKind.CAPTURE and not k.const


def test_result_contradicting_its_callable_is_refused(program) -> None:
    # A function's closed result is the type it returns, at the access it
    # declares: neither another type nor a readonly record its declaration
    # does not state.
    _, _, analyzer, ctx, _ = program
    walk = next(node for node in ctx.thir_resumable_frames if node.name == "walk")
    assert result_decl(walk, member=False) == ResultDecl(ResultShape.GENERATOR_SLOT, INT32)
    sig = _defined(ctx, "identity").signature
    assert not _signature_problem(sig)
    record = unwrap_ref_type(sig.result.type)
    for forged in (sig.result._replace(type=ReadonlyType(record)), ResultDecl(ResultShape.SIGNATURE, STR)):
        assert _signature_problem(dataclasses.replace(sig, result=forged)), forged


GENERATOR = """\
from typing import Iterator
from tpy import int32

def counter(a: int32, b: int32) -> Iterator[int32]:
    yield a
    yield b

for v in counter(1, 2):
    print(v)
"""

CLOSED = """\
from tpy import int32

def twice(a: int32, b: int32) -> int32:
    return a + b

print(twice(1, 2))
"""


_Forged = TypeVar("_Forged")


def _forge_params(decls: tuple[ParamDecl, ...]) -> tuple[ParamDecl, ...]:
    # The parameter records of `(a, b)`, reversed.
    return tuple(reversed(decls)) if [d.name for d in decls] == ["a", "b"] else decls


def _forge_whole(decls: tuple[ParamDecl, ...]) -> tuple[ParamDecl, ...]:
    # The first record of `(a, b)` with its whole-readonly bit flipped.
    if [d.name for d in decls] != ["a", "b"]:
        return decls
    return (dataclasses.replace(decls[0], whole=not decls[0].whole), *decls[1:])


def _forge_leaf_decls(params: tuple[THIRParam, ...]) -> tuple[THIRParam, ...]:
    # The body parameters `(a, b)` keeping their names, each paired with
    # the other's record.
    if [p.name for p in params] != ["a", "b"]:
        return params
    a, b = params
    return (dataclasses.replace(a, decl=b.decl), dataclasses.replace(b, decl=a.decl))


def _forge_signature(**result: object) -> Callable[[THIRCallableSignature], THIRCallableSignature]:
    # A signature over `(a, b)` publishing another result than declared.
    def forge(sig: THIRCallableSignature) -> THIRCallableSignature:
        if sig.params is None or [d.name for d in sig.params] != ["a", "b"]:
            return sig
        return dataclasses.replace(sig, result=sig.result._replace(**result))
    return forge


def _forge_callee(**result: object
                  ) -> Callable[[THIRResolvedCallee | None], THIRResolvedCallee | None]:
    # A resolved callee whose signature publishes another result.
    forge = _forge_signature(**result)

    def callee(defined: THIRResolvedCallee | None) -> THIRResolvedCallee | None:
        if defined is None:
            return None
        return dataclasses.replace(defined, signature=forge(defined.signature))
    return callee


def _forge_callee_params(forge: Callable[[tuple[ParamDecl, ...]], tuple[ParamDecl, ...]]
                         ) -> Callable[[THIRResolvedCallee | None], THIRResolvedCallee | None]:
    # A resolved callee whose signature publishes `forge` of its records.
    def callee(resolved: THIRResolvedCallee | None) -> THIRResolvedCallee | None:
        if resolved is None or resolved.signature.params is None:
            return resolved
        return dataclasses.replace(resolved, signature=dataclasses.replace(
            resolved.signature, params=forge(resolved.signature.params)))
    return callee


def _forge_identity(**identity: object
                    ) -> Callable[[THIRResolvedCallee | None], THIRResolvedCallee | None]:
    # A resolved callee of `twice` or `read` whose identity is changed.
    def callee(resolved: THIRResolvedCallee | None) -> THIRResolvedCallee | None:
        if resolved is None or resolved.identity.name not in ("twice", "read"):
            return resolved
        return dataclasses.replace(resolved, identity=dataclasses.replace(resolved.identity, **identity))
    return callee


def _flip_receiver(resolved: THIRResolvedCallee | None) -> THIRResolvedCallee | None:
    # A method callee whose receiver is published at the other access.
    if resolved is None or resolved.identity.owner is None:
        return resolved
    sig = resolved.signature
    receiver, *rest = sig.params
    flipped = receiver_decl(receiver.type, not receiver.readonly)
    return dataclasses.replace(resolved, signature=dataclasses.replace(sig, params=(flipped, *rest)))


def _flip_definition(defined: tuple[THIRResolvedCallee | None, bool]
                     ) -> tuple[THIRResolvedCallee | None, bool]:
    # A method body's own definition with its receiver at the other access.
    callee, twin = defined
    return _flip_receiver(callee), twin


def _method_outcomes(forge: Callable[[THIRResolvedCallee | None], THIRResolvedCallee | None]
                     ) -> Callable[[MethodCallees], MethodCallees]:
    # A method call's outcomes with `forge` of the user method it runs.
    return lambda outcomes: dataclasses.replace(outcomes, resolved_callee=forge(outcomes.resolved_callee))


def _wrapped(original: Callable[..., _Forged], forge: Callable[[_Forged], _Forged]) -> Callable[..., _Forged]:
    # `original` with `forge` applied to what it returns.
    return lambda *args, **kwargs: forge(original(*args, **kwargs))


CALL_TWICE = """\
from tpy import int32

def twice(a: int32, b: int32) -> int32:
    return a + b

def report(x: int32) -> int32:
    return twice(x, 1)

print(report(2))
"""

MEMBER_INIT_CALL = """\
from tpy import int32

def twice(a: int32, b: int32) -> int32:
    return a + b

class Counter:
    n: int32
    def __init__(self, x: int32):
        # The call is the field's member initializer.
        self.n = twice(x, 1)

print(Counter(2).n)
"""

GENERATOR_NESTED_CALL = """\
from typing import Iterator
from tpy import int32

def twice(a: int32, b: int32) -> int32:
    return a + b

def gen(k: int32) -> Iterator[int32]:
    # The nested def is a member of the generator's frame.
    def inner(j: int32) -> int32:
        return twice(j, 1)
    yield inner(k)

for v in gen(2):
    print(v)
"""

METHOD_CALL = """\
from tpy import int32

class Counter:
    n: int32
    def __init__(self, n: int32):
        self.n = n

    def read(self) -> int32:
        return self.n

def report(c: Counter) -> int32:
    return c.read()

print(report(Counter(2)))
"""

CONSTRUCTOR = """\
from tpy import int32

class Pair:
    n: int32
    def __init__(self, a: int32, b: int32):
        self.n = a + b

print(Pair(1, 2).n)
"""

STUB_KEYWORD = """\
from tpy import dispatch, int32
from tpy.extern import cpp_template

@dispatch
@cpp_template("({0} + 1)")
def echo[T](generic: T) -> int32: ...

@dispatch
@cpp_template("({0} + 2)")
def echo(concrete: int32) -> int32: ...

def use(n: int32) -> int32:
    return echo(generic=n)

print(use(10))
"""


STUB_BOTH = STUB_KEYWORD.replace("return echo(generic=n)", "return echo(concrete=n) + echo(generic=n)")


def _forge_stub(name: str | None = None,
                declaration: Callable[[FunctionInfo], object] | None = None,
                ) -> Callable[[THIRStubCallee | None], THIRStubCallee | None]:
    # The stub callee of `echo` with its parameter record renamed, or its
    # identity naming another declaration.
    def callee(stub: THIRStubCallee | None) -> THIRStubCallee | None:
        if stub is None or not stub.identity.qualified_name.endswith(".echo"):
            return stub
        if name is not None:
            param, = stub.signature.params
            return dataclasses.replace(stub, signature=dataclasses.replace(
                stub.signature, params=(dataclasses.replace(param, name=name),)))
        assert declaration is not None
        return dataclasses.replace(stub, identity=dataclasses.replace(
            stub.identity, declaration=declaration(stub.identity.declaration)))
    return callee


def _forge_other_overload() -> Callable[[THIRStubCallee | None], THIRStubCallee | None]:
    # Each `echo` call after the first naming the overload the first selected.
    seen: list[FunctionInfo] = []

    def other(declaration: FunctionInfo) -> FunctionInfo:
        if not seen:
            seen.append(declaration)
        return seen[0]
    return _forge_stub(declaration=other)


def _view_of(declaration: FunctionInfo) -> FunctionInfo:
    # A per-call view of the declaration: not the root itself.
    view = copy.copy(declaration)
    view.canonical_fi = declaration
    return view


def _callees(forge: Callable[[THIRResolvedCallee | None], THIRResolvedCallee | None]
             ) -> list[tuple[object, str, Callable[..., object]]]:
    # `forge` of every resolved callee a call binds: a function's, and a
    # method's where the call's lowering and its callee facts ask for it.
    return [(expressions, "resolved_callee", forge),
            (callables, "method_callees", _method_outcomes(forge)),
            (expressions, "method_callees", _method_outcomes(forge))]


def test_access_twin_publishes_its_const_clone(program) -> None:
    # The mutable clone of an `@auto_readonly` pair publishes the contract
    # its const clone defines: a receiver bound const, not its own.
    _, _, analyzer, ctx, _ = program
    node, twin = next((node, fn) for node, fn in ctx.thir_functions.items()
                      if node.name == "first" and fn.access_twin)
    const = node.clone_of

    def contract(func: TpyFunction, receiver: THIRBorrowedRecord | None) -> DeclaredContract | None:
        return declared_contract(func, body_info(analyzer.registry, func, "Box"), REG.registry,
                                 member=True, receiver=receiver)
    declared = contract(node, twin.receiver)
    published = contract(const, method_receiver(const, twin.receiver.type, analyzer))
    assert not declared.receiver.readonly and published.receiver.readonly
    validate_function(twin, lowered=True, declared=declared, published=published)
    with pytest.raises(THIRValidationError, match="published receiver differs"):
        validate_function(twin, lowered=True, declared=declared, published=declared)


def test_field_constructor_declares_its_fields(program) -> None:
    # A construction of a record without `__init__` binds its field
    # constructor: its declaration record is the fields'.
    _, modules, analyzer, _, _ = program
    entry = next(m for m in modules if m.is_entry_point)
    extras = next(f for f in entry.ast.functions if f.name == "extras")
    call, = _method_calls(extras, "Pt")
    fi = call.resolved_function_info
    record = analyzer.registry.get_record("Pt")
    assert fi.root is record.field_ctor
    decls = param_decls(fi, REG.registry)
    assert [(d.name, d.type, d.const) for d in decls] == [("x", INT32, False), ("y", INT32, False)]



def test_nullable_dynamic_protocol_parameter_adapts(program) -> None:
    # `Sink | None` takes the `@dynamic` branch of the signature (`Sink*`):
    # its declaration says it adapts its argument, readonly or not.
    _, _, analyzer, _, _ = program
    s, r = param_decls(_fn(analyzer, "maybe_sink"), REG.registry)
    assert s.dynamic and r.dynamic
    assert not s.const and r.const


def test_marked_dynamic_protocol_parameter_adapts(program) -> None:
    # A Send / Sync marker leaves the `@dynamic` parameter what it is: it
    # adapts its argument, bare, readonly or nullable.
    _, _, analyzer, _, _ = program
    s, r, m = param_decls(_fn(analyzer, "marked_sink"), REG.registry)
    assert s.dynamic and r.dynamic and m.dynamic
    assert not s.const and r.const


@pytest.mark.parametrize("owner, name, expected", [
    ("Tool", "st", [("p", True), ("k", False)]),
    ("Tool", "cm", [("p", False), ("k", False)]),
    ("Color", "shade", [("p", True), ("k", False)]),
])
def test_static_class_and_enum_methods_declare_their_own(program, owner, name, expected) -> None:
    # A static method, a class method and an enum's method each declare
    # their own parameters.
    _, _, analyzer, _, _ = program
    # An enum's methods live on its companion record.
    record = (analyzer.registry.get_record(owner)
              or analyzer.registry.get_record(f"__enum_{owner}"))
    root, = record.get_method_overloads(name)
    decls = param_decls(root, REG.registry)
    assert [(d.name, d.const) for d in decls] == expected


def test_property_setter_declares_its_value(program) -> None:
    # A setter's value parameter is declared by the setter.
    _, _, analyzer, _, _ = program
    setter = analyzer.registry.get_record("Tool").properties["level"].setter
    assert setter is not None
    value, = param_decls(setter, REG.registry)
    assert (value.name, value.type, value.const) == ("v", INT32, False)


INIT_STUB_CALL = """\
def convert(x: float) -> int:
    return int(x)

print(convert(3.2))
"""


def _forge_initializer(stub: THIRStubCallee | None) -> THIRStubCallee | None:
    # The `int` initializer stub binding another return type than the
    # record its construction result builds.
    if stub is None or stub.identity.qualified_name != "builtins.int.__init__":
        return stub
    return dataclasses.replace(stub, signature=dataclasses.replace(
        stub.signature, return_type=STR, return_representation=return_representation(STR)))


def _stub_signatures(fn: THIRFunction) -> dict[str, THIRCallableSignature]:
    """The signatures the stub callees of `fn`'s calls publish, by the name
    of their last parameter."""
    found: dict[str, THIRCallableSignature] = {}
    pending: list[THIRNode] = list(fn.body)
    while pending:
        node = pending.pop()
        stub = getattr(node, "stub_callee", None)
        if isinstance(stub, THIRStubCallee):
            found[stub.signature.params[-1].name] = stub.signature
        pending.extend(iter_children(node))
    return found


METHOD_STUBS = """\
from tpy import int32

def use() -> int32:
    xs = [1, 2, 3]
    xs.insert(0, 5)
    return xs.unchecked_get(0) + len(xs)

print(use())
"""


def test_method_stubs_publish_their_own_declaration() -> None:
    # A native type's method stub reads its own def: a `@cpp_template`
    # method's concrete parameter is no template parameter
    # (`unchecked_get`'s `index`), where an open one is (`insert`'s
    # `object`).
    compiler, modules = _compile(METHOD_STUBS)
    with activate_compiler(compiler):
        _, ctx = compiler.generate_code_and_thir(_entry(modules))
        stubs = _stub_signatures(_defined(ctx, "use"))
    _, index = stubs["index"].params
    assert index.deduced is None and not index.instantiation_storage
    _, at, obj = stubs["object"].params
    assert at.deduced is None and obj.deduced == Deduction(Deduced.CPP_TEMPLATE)


def test_dispatch_variants_publish_their_own_declaration() -> None:
    # Each bodyless `@dispatch` variant publishes its own def's records: the
    # generic one's open parameter is a template parameter, the concrete
    # one's `int32` is not.
    compiler, modules = _compile(STUB_BOTH)
    with activate_compiler(compiler):
        _, ctx = compiler.generate_code_and_thir(_entry(modules))
        by_param = _stub_signatures(_defined(ctx, "use"))
    assert set(by_param) == {"generic", "concrete"}
    assert by_param["generic"].params[0].deduced == Deduction(Deduced.CPP_TEMPLATE)
    assert by_param["concrete"].params[0].deduced is None


REQUIREMENT_DUNDER = """\
from typing import Protocol
from tpy import int32

class Indexed(Protocol):
    def __getitem__(self, k: int32) -> int32: ...

def via(x: Indexed) -> int32:
    return x.__getitem__(2)

class Concrete:
    def __getitem__(self, k: int32) -> int32:
        return k

print(via(Concrete()))
"""


def test_requirement_call_reads_the_requirement_declaration() -> None:
    # An explicit call of a requirement spelled by a dispatch template reads
    # the requirement's own records, every field: no binding declares them.
    compiler, modules = _compile(REQUIREMENT_DUNDER)
    entry = _entry(modules)
    with activate_compiler(compiler):
        via = next(f for f in entry.ast.functions if f.name == "via")
        call, = _method_calls(via, "__getitem__")
        info = protocol_info_of(via.params[0][1])
        declared = requirement_param_decls(info.methods[0], info, entry.analyzer)
        assert param_decls(call.resolved_function_info, entry.analyzer.registry) == declared
        assert declared[0].deduced is None


CTOR_GENERIC = """\
from tpy import int32, ValueType

class Box[T: ValueType]:
    def __init__(self, value: T) -> None:
        self.value = value

print(Box[int32](7).value)
"""


def test_generic_constructor_publishes_its_construction_result() -> None:
    # A generic record's constructor publishes its construction result as a
    # concrete one does, whatever layout MIR models for it.
    compiler, modules = _compile(CTOR_GENERIC)
    with activate_compiler(compiler):
        _, ctx = compiler.generate_code_and_thir(_entry(modules))
    ctor = next(c for c in ctx.thir_constructors.values() if c.record_name == "Box")
    assert ctor.record_layout is None
    sig = body_header(ctor).signature
    assert sig is not None and sig.result is not None
    assert sig.result.shape is ResultShape.CONSTRUCTION
    assert str(sig.result.type) == "Own[Box[T]]"
    # The result's `T` is the record's own, its bound included, as the
    # parameter's is.
    result_t, = sig.result.type.wrapped.type_args
    param_t = ctor.params[0].decl.type
    assert result_t.bound is not None and str(result_t.bound) == "ValueType"
    assert result_t.bound == param_t.bound


METHOD_STUB_CALLS = """\
from tpy import int32

def use() -> int32:
    xs = [1, 2, 3]
    xs.insert(0, 5)
    return len(xs)

print(use())
"""

def _forge_method_stub(name: str, *, rename: bool = False, receiver: bool = False
                       ) -> Callable[[THIRStubCallee | None], THIRStubCallee | None]:
    # The method stub callee `name` with its last parameter record renamed,
    # or bound at another receiver than the call's (`list[str]`).
    def forge(stub: THIRStubCallee | None) -> THIRStubCallee | None:
        if stub is None or not stub.identity.qualified_name.endswith("." + name):
            return stub
        sig = stub.signature
        if rename:
            *head, last = sig.params
            return dataclasses.replace(stub, signature=dataclasses.replace(
                sig, params=(*head, dataclasses.replace(last, name="forged"))))
        assert receiver
        other = NominalType("list", (STR,), _module_qname="builtins.list")
        types = (other, *sig.param_types[1:])
        return dataclasses.replace(
            stub, identity=dataclasses.replace(stub.identity, param_types=types),
            signature=dataclasses.replace(sig, param_types=types, params=(
                receiver_decl(other, sig.params[0].readonly), *sig.params[1:])))
    return forge


def _method_stub_patches(forge: Callable[[THIRStubCallee | None], THIRStubCallee | None]
                         ) -> list[tuple[object, str, Callable[..., object]]]:
    # `forge` of the method stub every method call binds.
    def outcomes(callees: MethodCallees) -> MethodCallees:
        return dataclasses.replace(callees, stub_callee=forge(callees.stub_callee))
    return [(callables, "method_callees", outcomes), (expressions, "method_callees", outcomes)]


@pytest.mark.parametrize("source, patches, message", [
    # Every completed body, frame and signature carries its declaration's
    # records: a frame's parameters paired with another parameter's record,
    # a body parameter's whole-readonly bit flipped, a constructor's, a
    # generator's body parameters (only those) paired with each other's.
    (GENERATOR, [(frame, "body_param_decls", _forge_params)], "frame parameters differ"),
    (CLOSED, [(functions, "body_param_decls", _forge_whole)], "body parameters differ"),
    (CONSTRUCTOR, [(functions, "body_param_decls", _forge_whole)], "constructor parameters differ"),
    (GENERATOR, [(resumable, "body_params", _forge_leaf_decls)], "counter: .*body parameters differ"),
    # A generator's element slot at another type; a closed function's
    # result naming a type parameter it does not declare.
    (GENERATOR, [(resumable, "definition_signature", _forge_signature(type=STR))], "published signature differs"),
    (CLOSED, [(functions, "resolved_definition", _forge_callee(type=TypeParamRef("Undeclared")))],
     "published signature differs"),
    # A call's callee publishing another record than its declaration, at
    # every body that holds one: a function's, a constructor's member
    # initializer, a generator's nested def (a member body of its frame).
    (CALL_TWICE, _callees(_forge_callee_params(_forge_params)), "report: .*published signature differs"),
    (MEMBER_INIT_CALL, _callees(_forge_callee_params(_forge_params)),
     r"Counter\.__init__: THIRCall.*published signature differs"),
    (GENERATOR_NESTED_CALL, _callees(_forge_callee_params(_forge_params)),
     "inner: THIRCall.*published signature differs"),
    # A resolved identity naming no declaration: a function of a module
    # that does not exist, a method its module does not declare.
    (CALL_TWICE, _callees(_forge_identity(module="nonexistent")), "names no declaration"),
    (METHOD_CALL, _callees(_forge_identity(module="nonexistent")), "names no declaration"),
    # A method call's receiver at the other access than its definition's,
    # and a method's own lowered signature, the definition its calls bind.
    (METHOD_CALL, _callees(_flip_receiver), "report: .*published receiver differs"),
    (METHOD_CALL, [(functions, "method_definition", _flip_definition)], "read: .*published receiver differs"),
    # A keyword-selected stub overload publishing another parameter record
    # than the one it selected, or naming the other overload or a view of
    # its declaration.
    (STUB_KEYWORD, [(expressions, "stub_callee", _forge_stub(name="forged"))],
     "use: .*published signature differs"),
    (STUB_BOTH, [(expressions, "stub_callee", _forge_other_overload())],
     "use: .*published signature differs"),
    (STUB_KEYWORD, [(expressions, "stub_callee", _forge_stub(declaration=_view_of))],
     "use: .*invalid stub callee"),
    # An initializer stub's call hands back the record it builds.
    (INIT_STUB_CALL, [(expressions, "stub_callee", _forge_initializer)], "convert: .*invalid stub callee"),
    # A method stub publishing a parameter record its def does not declare,
    # or bound at another receiver than the call's.
    (METHOD_STUB_CALLS, _method_stub_patches(_forge_method_stub("insert", rename=True)),
     "use: .*published signature differs"),
    (METHOD_STUB_CALLS, _method_stub_patches(_forge_method_stub("insert", receiver=True)),
     "use: .*method stub callee disagrees with its receiver"),
])
def test_forged_record_is_refused(monkeypatch, source, patches, message) -> None:
    # A record built from anything but its declaration is a lowering bug.
    for module, name, forge in patches:
        monkeypatch.setattr(module, name, _wrapped(getattr(module, name), forge))
    compiler, modules = _compile(source)
    with activate_compiler(compiler), pytest.raises(THIRValidationError, match=message):
        compiler.generate_code_and_thir(_entry(modules))
