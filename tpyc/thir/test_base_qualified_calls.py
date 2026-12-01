"""A base-qualified call (`super().m()`, `Base.m(self)`) on an instance
method is the member call on the body's own `self`, carrying the callee it
runs and a qualifier naming the base C++ runs it of non-virtually
(`this->Base::m()`); the validator holds it to that shape."""

from dataclasses import replace

import pytest

from ..compilation_context import activate_compiler
from ..parse.nodes import NoneUse, NoneUseKind
from ..typesys import INT32, NominalType, TpyType
from . import nodes as th
from .dump import dump_codegen_thir
from .test_method_callees import Program
from .test_method_stubs import _replace_node, nodes
from .validate import THIRValidationError, validate_function

SOURCE = """\
from tpy import int32

class A:
    n: int32
    items: list[int32]
    def __init__(self) -> None:
        self.n = 0
        self.items = []
    def m(self) -> int32:
        return self.n
    def k(self, v: int32) -> int32:
        return v

class Mid(A):
    def m(self) -> int32:
        return self.n + 1

class Box[T]:
    v: T
    def __init__(self, v: T) -> None:
        self.v = v
    def get(self) -> T:
        return self.v

class IntBox(Box[int32]):
    def via_box(self) -> int32:
        return super().get()

class B(Mid):
    def via_super(self) -> int32:
        return super().m()
    def via_base(self) -> int32:
        return A.m(self)
    def with_arg(self) -> int32:
        self.items.append(1)
        return super().k(2)
    def through_mid(self) -> int32:
        return Mid.k(self, 3)

class C:
    n: int32
    def __init__(self) -> None:
        self.n = 0

def main() -> None:
    b = B()
    print(b.via_super(), b.via_base(), b.with_arg(), b.through_mid(), C().n, IntBox(4).via_box())

main()
"""

POLY = """\
from typing import Protocol
from tpy import dynamic, int32

@dynamic
class P(Protocol):
    def tag(self) -> int32: ...

class Base(P):
    def tag(self) -> int32:
        return 1
    def pick[U](self, u: U) -> U:
        return u

class Mid(Base):
    def tag(self) -> int32:
        if isinstance(self, Leaf):
            return super().tag() + Base.tag(self)
        return 2
    def picked(self) -> str:
        return super().pick("a")

class Leaf(Mid):
    def tag(self) -> int32:
        return 3

def main() -> None:
    x: P = Leaf()
    print(x.tag(), Mid().picked())

main()
"""


@pytest.fixture(scope="module")
def program() -> Program:
    return Program(SOURCE)


@pytest.fixture(autouse=True)
def _compilation(program: Program):
    # Ancestry is read from the records' TypeDefs, registered by this compilation.
    with activate_compiler(program.compiler):
        yield


def _call(program: Program, name: str, method: str = "m",
          owner: str = "B") -> tuple[th.THIRFunction, th.THIRMethodCall]:
    fn = program.fn(owner, name)
    call, = (c for c in nodes(fn, th.THIRMethodCall) if c.method_cpp == method)
    return fn, call


def _named(name: str, *type_args: TpyType) -> NominalType:
    return NominalType(name, type_args=type_args, _module_qname=f"__main__.{name}")


def test_dump_spells_the_qualified_member(program: Program) -> None:
    ctx = program.compiler.collect_thir(program.entry, tolerate_reject=True)
    out = dump_codegen_thir(program.entry.ast, program.entry.analyzer, ctx)
    assert "method_call(%self, ->Mid::m, [])" in out
    assert "method_call(%self, ->A::m, [])" in out
    assert "    [0] Mid::m: callee __main__.Mid.m(" in out


def test_validator_rejects_a_qualified_call_that_is_no_member_call_on_self(program: Program) -> None:
    fn, call = _call(program, "via_super")
    # Without its callee, so the qualifier's own rule answers.
    bare = replace(call, resolved_callee=None, receiver_access=None)
    validate_function(_replace_node(fn, call, bare))
    _, append = _call(program, "with_arg", "push_back")
    for damaged in (
            replace(bare, cpp_template="({self}).m()"),
            replace(bare, native_function_name="::tpy::m"),
            replace(bare, deref_chain=1),
            replace(bare, move_receiver=True, is_arrow=False),
            replace(bare, is_arrow=False, receiver=th.THIRNoneCheck(
                result_type=call.receiver.result_type, value=call.receiver,
                use=NoneUse(NoneUseKind.ATTR, attr="m"))),
            replace(bare, receiver=th.THIRName(result_type=call.receiver.result_type, name="self"))):
        with pytest.raises(THIRValidationError, match="base-qualified call is no member call on self"):
            validate_function(_replace_node(fn, call, damaged))
    # A stub callee fails its own check first, which runs before the qualifier's.
    with pytest.raises(THIRValidationError, match="stub callee"):
        validate_function(_replace_node(fn, call, replace(bare, stub_callee=append.stub_callee)))


def test_validator_rejects_a_qualifier_with_no_spelling(program: Program) -> None:
    fn, call = _call(program, "via_super")
    with pytest.raises(THIRValidationError, match="base qualifier has no spelling"):
        validate_function(_replace_node(fn, call, replace(call, qualifier=replace(call.qualifier, cpp=""))))


def test_validator_rejects_a_callee_the_base_does_not_resolve_to(program: Program) -> None:
    # `A.m` is what `A.m(self)` runs; named through `Mid`, which overrides it, it is not.
    fn, call = _call(program, "via_base")
    damaged = replace(call, qualifier=th.THIRBaseQualifier.of(_named("Mid")))
    with pytest.raises(THIRValidationError, match="base-qualified callee is not the base's method"):
        validate_function(_replace_node(fn, call, damaged))


def test_validator_accepts_a_callee_inherited_through_the_named_base(program: Program) -> None:
    # `Mid` inherits `A.k`: named through `Mid`, the call runs `A`'s body.
    fn, call = _call(program, "through_mid", "k")
    validate_function(_replace_node(fn, call, replace(call, qualifier=th.THIRBaseQualifier.of(_named("Mid")))))


def test_validator_rejects_a_base_with_no_record(program: Program) -> None:
    # A placeholder `Box` names the ancestor class but resolves to no record.
    fn, call = _call(program, "via_box", "get", owner="IntBox")
    with pytest.raises(THIRValidationError, match="base qualifier names no record"):
        validate_function(_replace_node(fn, call, replace(call, qualifier=th.THIRBaseQualifier(NominalType("Box"), "Box"))))


def test_validator_rejects_a_base_that_is_no_ancestor(program: Program) -> None:
    fn, call = _call(program, "via_super")
    bare = replace(call, resolved_callee=None, receiver_access=None)
    for base in (_named("C"), _named("B"), INT32):
        with pytest.raises(THIRValidationError, match="base qualifier names no ancestor of the receiver"):
            validate_function(_replace_node(fn, call, replace(bare, qualifier=th.THIRBaseQualifier(base, "X"))))


def test_validator_rejects_a_protocol_base(poly: Program) -> None:
    fn = poly.fn("Mid", "tag")
    call = next(c for c in nodes(fn, th.THIRMethodCall) if c.qualifier is not None)
    bare = replace(call, resolved_callee=None, receiver_access=None)
    # The protocol the hierarchy conforms to, and a protocol spelling of the ancestor's own name:
    # a protocol is never a base a member call runs non-virtually.
    protocols = (NominalType("P", is_protocol=True, is_dynamic_protocol=True, _module_qname="__main__.P"),
                 NominalType("Base", is_protocol=True, _module_qname="__main__.Base"))
    with activate_compiler(poly.compiler):
        validate_function(_replace_node(fn, call, bare))
        for protocol in protocols:
            with pytest.raises(THIRValidationError, match="base qualifier names no ancestor of the receiver"):
                validate_function(_replace_node(fn, call, replace(bare, qualifier=th.THIRBaseQualifier(protocol, "P"))))


def test_validator_rejects_a_callee_no_class_from_the_base_defines(program: Program) -> None:
    fn, call = _call(program, "via_base")
    missing = replace(call.resolved_callee, identity=replace(call.resolved_callee.identity, name="missing"))
    with pytest.raises(THIRValidationError, match="base-qualified callee is not the base's method"):
        validate_function(_replace_node(fn, call, replace(call, resolved_callee=missing)))


def test_validator_rejects_self_reached_with_the_wrong_access(program: Program) -> None:
    fn, call = _call(program, "via_super")
    with pytest.raises(THIRValidationError, match="base-qualified call reaches self with the wrong access"):
        validate_function(_replace_node(fn, call, replace(call, is_arrow=False)))
    with pytest.raises(THIRValidationError, match="base-qualified call reaches self with the wrong access"):
        validate_function(_replace_node(fn, call, replace(call, receiver=replace(call.receiver, deref=True))))


@pytest.fixture(scope="module")
def poly() -> Program:
    return Program(POLY)


def test_dump_spells_a_member_template_through_its_base(poly: Program) -> None:
    ctx = poly.compiler.collect_thir(poly.entry, tolerate_reject=True)
    out = dump_codegen_thir(poly.entry.ast, poly.entry.analyzer, ctx)
    assert "method_call(%self, ->Base::template pick<std::string>, [" in out


def test_validator_rejects_a_property_accessor_callee(program: Program) -> None:
    fn, call = _call(program, "via_base")
    accessor = replace(call.resolved_callee, identity=replace(call.resolved_callee.identity, accessor="fget"))
    with pytest.raises(THIRValidationError, match="base-qualified callee is not the base's method"):
        validate_function(_replace_node(fn, call, replace(call, resolved_callee=accessor)))
