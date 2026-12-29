"""The binding a per-call view of a callee carries (`CallBinding`): its
root's declaration, the class and function arguments it is substituted by,
and the record declaring it at the receiver -- stamped by every view
builder and checked against the view's parameters
(`call_binding.view_binding_error`)."""

from dataclasses import fields, replace

import pytest

from tpyc import get_lib_dir
from tpyc.compilation_context import activate_compiler
from tpyc.compiler import Compiler
from tpyc.diagnostics import SemanticError
from tpyc.parse.nodes import (TpyBinOp, TpyCall, TpyFieldAccess, TpyFunction, TpyMethodCall,
                              is_parse_node)
from tpyc.sema.call_binding import _function_infos, _same_settled, view_binding_error
from tpyc.sema.local_deduction import LocalTypeDeduction
from tpyc.typesys import (CallBinding, FunctionInfo, INT32, NominalType,
                          BYTEARRAY, BYTES, BYTESVIEW, PendingBytesType,
                          PendingStrType, PendingViewType, STR, STRING, STRVIEW,
                          TpyType)

_STDLIB_DIRS = [get_lib_dir() / "tpy"]

_SOURCE = """
from typing import Protocol, TypedDict, overload
from tpy import Array, Own, int32, readonly


class Box[T]:
    def __init__(self, v: T) -> None:
        self.v = v

    def take(self, x: T | None) -> bool:
        return x is None

    def pair[U](self, x: T, u: U) -> U:
        return u

    def __add__(self, x: T) -> int32:
        return 1

    @staticmethod
    def make[V](v: V) -> int32:
        return 2

    @classmethod
    def build(cls, n: int32) -> int32:
        return n


class IntBox(Box[int32]):
    def __init__(self, v: int32) -> None:
        super().__init__(v)

    def again(self, x: int32) -> bool:
        return super().take(x)


class Pt(TypedDict):
    x: int32
    y: int32


class Sized(Protocol):
    def size(self, k: int32) -> int32: ...


class Cup:
    def __init__(self) -> None:
        pass

    def size(self, k: int32) -> int32:
        return k


def measure(s: Sized) -> int32:
    return s.size(3) + s.size(4)


def measure_open[S: Sized](s: S) -> int32:
    return s.size(3) + s.size(4)


class Sink[T](Protocol):
    def put(self, x: T | None) -> int32: ...


def via(s: Sink[str], x: str | None) -> int32:
    return s.put(x)


@overload
def scale(x: int32) -> int32: ...

@overload
def scale(x: int32, by: int32) -> int32: ...

def scale(x: int32, by: int32 = 2) -> int32:
    return x * by


def generic_method() -> None:
    b = Box(1)
    b.pair(2, "s")


def inherited() -> None:
    i = IntBox(4)
    i.take(5)


def statics() -> None:
    Box[int32].make("v")
    Box[str].build(3)


class Base[N: int]:
    @staticmethod
    def first(xs: Array[int32, N]) -> int32:
        return xs[0]


class Child[K: int](Base[K]):
    pass


def statics_int() -> None:
    xs: Array[int32, 3] = Array[int32, 3]([4, 5, 6])
    Child.first(xs)


def ctor() -> None:
    Box("s")
    Pt(x=1, y=2)


def operator() -> None:
    b = Box(1)
    b + 2


def pending() -> None:
    xs = []
    xs.append(1)


def overloaded() -> None:
    scale(3, 4)


def protocol() -> None:
    measure(Cup())
    measure_open(Cup())


class PBase:
    def __init__(self, x: int32) -> None:
        self.x = x

    @property
    def val(self) -> int32:
        return self.x

    @val.setter
    def val(self, v: int32) -> None:
        self.x = v


class PChild[T](PBase):
    pass


class GBox[T]:
    def __init__(self, v: T) -> None:
        self.v = v

    @property
    def item(self) -> T:
        return self.v

    @item.setter
    def item(self, v: T) -> None:
        self.v = v


def props() -> None:
    c = PChild[str](10)
    a = c.val
    c.val = 20
    g = GBox(1)
    b = g.item
    g.item = 3


class Count[N: int]:
    def __add__(self, value: Array[int32, N]) -> int32:
        return value[0]


def int_dunder() -> None:
    x = Count[3]()
    x + Array[int32, 3]([1, 2, 3])


class Row:
    def __init__(self, n: int32) -> None:
        self.n = n


def take_row(r: Own[Row]) -> int32:
    return r.n


def refined() -> None:
    rows = [Row(1)]
    for v in map(take_row, rows):
        print(v)


class SelfNamed[Self, N: int]:
    def foo(self, a: Array[int32, N]) -> int32:
        return a[0]


def self_named() -> None:
    b = SelfNamed[str, 2]()
    b.foo(Array[int32, 2]([1, 3]))


class Getter[T]:
    def __init__(self, v: T) -> None:
        self.v = v

    def get(self) -> T:
        return self.v


def getter() -> None:
    g = Getter(1)
    g.get()
"""


def _calls(fn: TpyFunction) -> list[object]:
    """The call nodes of `fn`'s body, in no particular order."""
    out: list[object] = []
    seen: set[int] = set()
    stack: list[object] = list(fn.body or [])
    while stack:
        obj = stack.pop()
        if id(obj) in seen:
            continue
        seen.add(id(obj))
        if isinstance(obj, (list, tuple)):
            stack.extend(obj)
            continue
        if not is_parse_node(obj) or isinstance(obj, TpyType):
            continue
        if isinstance(obj, (TpyCall, TpyMethodCall, TpyBinOp, TpyFieldAccess)):
            out.append(obj)
        for f in fields(obj):  # type: ignore[arg-type]
            v = getattr(obj, f.name, None)
            if is_parse_node(v) or isinstance(v, (list, tuple)):
                stack.append(v)
    return out


_COMPILED: 'dict[str, TpyFunction] | None' = None
_ENTRY: object = None


def _functions() -> 'dict[str, TpyFunction]':
    global _COMPILED, _ENTRY
    if _COMPILED is None:
        compiler = Compiler.from_source(_SOURCE, lib_dirs=_STDLIB_DIRS)
        entry = next(m for m in compiler.compile() if m.is_entry_point)
        _ENTRY = (compiler, entry)
        fns = {f.name: f for f in entry.ast.functions}
        for r in entry.ast.records:
            for m in r.methods:
                fns[f"{r.name}.{m.name}"] = m
        _COMPILED = fns
    return _COMPILED


def _view(fn: str, name: str) -> FunctionInfo:
    """The view the call to `name` in function `fn` resolved to."""
    for c in _calls(_functions()[fn]):
        if isinstance(c, TpyFieldAccess):
            continue
        if isinstance(c, TpyBinOp):
            rb = c.resolved_binop
            if rb is not None and rb.method.name == name:
                return rb.method
            continue
        fi = c.resolved_function_info  # type: ignore[union-attr]
        if fi is not None and fi.name == name:
            return fi
    raise AssertionError(f"no call to {name} in {fn}")


def _binding(fi: FunctionInfo) -> CallBinding:
    assert fi.call_binding is not None, fi.name
    return fi.call_binding


def _args(m: 'dict[str, object]') -> dict[str, str]:
    return {k: str(v) for k, v in m.items()}


def test_generic_method_binds_class_and_method_arguments() -> None:
    fi = _view("generic_method", "pair")
    b = _binding(fi)
    assert _args(b.class_args) == {"T": "int32"}
    assert _args(b.fn_args) == {"U": "str"}
    assert str(b.owner) == "Box[int32]"
    assert fi.root.name == "pair" and fi.root is not fi


def test_inherited_method_binds_the_declaring_base() -> None:
    b = _binding(_view("inherited", "take"))
    assert str(b.owner) == "Box[int32]"
    assert _args(b.class_args) == {"T": "int32"}
    assert b.fn_args == {}


def test_super_call_binds_the_parent_instantiation() -> None:
    b = _binding(_view("IntBox.again", "take"))
    assert str(b.owner) == "Box[int32]"
    assert _args(b.class_args) == {"T": "int32"}
    init = _binding(_view("IntBox.__init__", "__init__"))
    assert str(init.owner) == "Box[int32]"


def test_static_and_class_method_bind_the_spelled_class() -> None:
    b = _binding(_view("statics", "make"))
    assert _args(b.class_args) == {"T": "int32"}
    assert _args(b.fn_args) == {"V": "str"}
    assert str(b.owner) == "Box[int32]"
    cm = _binding(_view("statics", "build"))
    assert _args(cm.class_args) == {"T": "str"}
    assert str(cm.owner) == "Box[str]"


def test_constructor_binds_the_constructed_class() -> None:
    fi = _view("ctor", "Box")
    assert fi.is_constructor and fi.root.name == "__init__"
    b = _binding(fi)
    assert str(b.owner) == "Box[str]"
    assert _args(b.class_args) == {"T": "str"}


def test_field_constructor_binds_its_class() -> None:
    fi = _view("ctor", "Pt")
    # No `__init__` declares it: the stamp is rooted at the record's field
    # constructor, whose parameters are its fields.
    assert fi.root is not fi and [p.name for p in fi.root.params] == ["x", "y"]
    assert [p.type for p in fi.params] == [p.type for p in fi.root.params]
    b = _binding(fi)
    assert str(b.owner) == "Pt"
    assert b.class_args == {} and b.fn_args == {}


def test_operator_dunder_binds_the_receiver() -> None:
    b = _binding(_view("operator", "__add__"))
    assert _args(b.class_args) == {"T": "int32"}
    assert str(b.owner) == "Box[int32]"


_OPERATOR_AT_OWN_NAME = """
from tpy import int32, readonly, ValueType


class Table[A, B, N: int]:
    def __init__(self, value: A) -> None:
        self.value = value

    def __add__(self, k: int32) -> readonly[A]:
        return self.value


def use[B: ValueType](table: Table[B, int32, 3]) -> bool:
    return isinstance(table + 1, int32)


print(use(Table[float, int32, 3](1.25)))
"""


def test_operator_substitutes_the_receiver_arguments_once() -> None:
    # `A` binds the caller's `B`; substituting again would make it the
    # class's `B` (int32) and answer the isinstance at compile time.
    compiler = Compiler.from_source(_OPERATOR_AT_OWN_NAME,
                                    lib_dirs=_STDLIB_DIRS)
    with pytest.raises(SemanticError,
                       match=r"isinstance\(\) on type parameter 'B'"):
        compiler.compile()


def test_pending_element_method_binds_the_settled_element() -> None:
    fi = _view("pending", "append")
    b = _binding(fi)
    assert _args(b.class_args) == {"T": "int32"}
    assert str(b.owner) == "list[int32]"


def test_overload_view_is_rooted_at_its_stub() -> None:
    fi = _view("overloaded", "scale")
    # The two-parameter stub the call picked, not the implementation.
    assert [p.name for p in fi.root.params] == ["x", "by"]
    assert fi.root.params[1].default_expr is None
    assert [p.type for p in fi.params] == [p.type for p in fi.root.params]


def test_protocol_method_binds_the_requirement_its_protocol_declares() -> None:
    # A call through a protocol binds no C++ declaration of the
    # requirement's own: its root is the requirement as the protocol the
    # call reaches declares it (`Self` and the protocol's arguments bound),
    # as a hand-written protocol over those types declares it, closed
    # receiver or open (`S`) alike.
    calls = [c.resolved_function_info for c in _calls(_functions()["measure"])
             if isinstance(c, TpyMethodCall)]
    open_calls = [c.resolved_function_info for c in _calls(_functions()["measure_open"])
                  if isinstance(c, TpyMethodCall)]
    assert len(calls) == 2 and len(open_calls) == 2
    for fi in (*calls, *open_calls):
        assert fi.root is not fi
        assert [(p.name, str(p.type)) for p in fi.root.params] == [("k", "int32")]
        assert str(fi.root.return_type) == "int32"
        assert str(_binding(fi).owner) == "Sized"
    b = _binding(calls[0])
    assert str(b.owner) == "Sized"
    assert b.class_args == {} and b.fn_args == {}
    fi = _view("via", "put")
    assert str(_binding(fi).owner) == "Sink[str]"
    assert [str(p.type) for p in fi.root.params] == [str(p.type) for p in fi.params]
    assert "T" not in str(fi.root.params[0].type)


def test_inherited_static_binds_an_integer_class_argument() -> None:
    # `Child[K: int](Base[K])`: `Child.first` on a 3-array binds the base's
    # `N` to the extent, not to `K`, as the resolved parameter does.
    b = _binding(_view("statics_int", "first"))
    assert b.class_args == {"N": 3}
    assert str(b.owner) == "Base[3]"


def test_pending_view_settles_only_to_its_family() -> None:
    pending = PendingStrType(1)
    assert _same_settled(pending, STR) and _same_settled(STRVIEW, pending)
    assert not _same_settled(pending, INT32)
    assert not _same_settled(INT32, pending)
    # Only the family's settlement outcomes: not another member of the
    # family, not another pending cell.
    assert not _same_settled(pending, STRING)
    assert not _same_settled(pending, PendingStrType(3))
    blob = PendingBytesType(4)
    assert _same_settled(blob, BYTES) and _same_settled(BYTESVIEW, blob)
    assert not _same_settled(blob, BYTEARRAY)


def test_settled_binding_settles_its_refinements() -> None:
    pending = PendingStrType(2)
    b = CallBinding(None, {"T": pending}, {"U": pending}, refined=((1, pending),))

    def settle(t: TpyType) -> TpyType:
        return STR if isinstance(t, PendingViewType) else t
    s = b.settled(settle)
    assert s.class_args == {"T": STR} and s.fn_args == {"U": STR}
    assert s.refined == ((1, STR),)


_PENDING_TYPE_ARGS = """
from tpy import int32


def pair[T](x: T) -> int32:
    return 1


def settle() -> None:
    s = "ab"
    print(pair((s, 1)))


settle()
"""


def test_settled_type_args_rebind_a_fresh_view(monkeypatch) -> None:
    # `T` is inferred as `tuple[<pending str>, int32]`; settling the body's
    # pending types gives the call a new view bound at the settled type and
    # leaves the view it had -- which may have escaped -- as it was.
    seen: list[tuple[object, FunctionInfo, FunctionInfo]] = []
    original = LocalTypeDeduction._finalize_pending_elem_type_fields

    def spy(self: LocalTypeDeduction) -> None:
        before = [(node, node.resolved_function_info)
                  for node, attr in self.ctx.func.pending_elem_type_fields
                  if attr == "inferred_type_args"]
        held = [(fi, fi.call_binding) for _, fi in before]
        original(self)
        for (node, fi), (_, binding) in zip(before, held):
            assert fi.call_binding is binding
            seen.append((binding, fi, node.resolved_function_info))
    monkeypatch.setattr(LocalTypeDeduction, "_finalize_pending_elem_type_fields", spy)
    Compiler.from_source(_PENDING_TYPE_ARGS, lib_dirs=_STDLIB_DIRS).compile()
    (binding, old, new), = seen
    assert new is not old and new.root is old.root
    assert isinstance(binding.fn_args["T"].element_types[0], PendingStrType)
    assert str(_binding(new).fn_args["T"]) == "tuple[StrView, int32]"



_FRAME_BOUNDS = """
from typing import Iterator, Protocol
from tpy import int32


class A(Protocol):
    def a(self) -> int32: ...


class B(Protocol):
    def b(self) -> int32: ...


def numbers[U](x: U) -> Iterator[int32]:
    yield 1


def from_a[T: A](x: T) -> int32:
    it = numbers(x)
    it.__iter__()
    return 3


def from_b[T: B](x: T) -> int32:
    it = numbers(x)
    it.__iter__()
    return 4
"""


def test_generator_frame_requirement_keeps_its_callers_bound() -> None:
    # Two callers' binders are both named `T`, bounded by `A` and `B`; a
    # `TypeParamRef` equals another of its name and kind, so a requirement
    # root shared between them would hand one caller the other's frame.
    compiler = Compiler.from_source(_FRAME_BOUNDS, lib_dirs=_STDLIB_DIRS)
    entry = next(m for m in compiler.compile() if m.is_entry_point)
    fns = {f.name: f for f in entry.ast.functions}
    for caller, bound in (("from_a", "A"), ("from_b", "B")):
        fi, = [c.resolved_function_info for c in _calls(fns[caller])
               if isinstance(c, TpyMethodCall) and c.resolved_function_info is not None
               and c.resolved_function_info.name == "__iter__"]
        # The requirement's `Self` result is the caller's own frame.
        binder, = fi.root.return_type.frame_inferred_type_args
        assert binder.name == "T" and str(binder.bound) == bound, caller


def _accessors(fn: str, prop: str) -> list[FunctionInfo]:
    """The accessor views property `prop`'s reads and writes in `fn` hold."""
    out: list[FunctionInfo] = []
    for c in _calls(_functions()[fn]):
        if isinstance(c, TpyFieldAccess) and c.resolved_property is not None \
                and c.resolved_property.name == prop:
            out.extend(a for a in c.resolved_property.accessors if a.root is not a)
    return out


def _check(fi: FunctionInfo) -> 'str | None':
    compiler, entry = _ENTRY  # type: ignore[misc]
    with activate_compiler(compiler):
        return view_binding_error(entry.analyzer.type_ops, fi)


def test_property_accessors_bind_their_declaring_record() -> None:
    # A generic record's own property binds its class argument; one a
    # generic child inherits from a non-generic base binds none of the
    # child's (`class_args` are the declaring record's).
    generic = _accessors("props", "item")
    inherited = _accessors("props", "val")
    assert {a.is_property_getter for a in generic} == {True, False}
    assert {a.is_property_getter for a in inherited} == {True, False}
    for a in generic:
        b = _binding(a)
        assert _args(b.class_args) == {"T": "int32"} and str(b.owner) == "GBox[int32]"
        assert _check(a) is None
    for a in inherited:
        b = _binding(a)
        assert b.class_args == {} and str(b.owner) == "PBase"
        assert _check(a) is None
    # Every accessor view is one the module check walks.
    walked = {id(f) for f in _function_infos(_ENTRY[1].ast)}  # type: ignore[index]
    assert all(id(a) in walked for a in (*generic, *inherited))


def test_inherited_constructor_of_a_generic_child_binds_no_child_argument() -> None:
    fi = _view("props", "PChild")
    b = _binding(fi)
    assert b.class_args == {} and str(b.owner) == "PBase"
    assert _check(fi) is None


def test_operator_dunder_binds_an_integer_class_argument() -> None:
    fi = _view("int_dunder", "__add__")
    b = _binding(fi)
    assert b.class_args == {"N": 3} and str(b.owner) == "Count[3]"
    assert [str(p.type) for p in fi.params] == ["Ref[Array[int32, 3]]"]
    assert _check(fi) is None


def test_refined_view_checks_against_its_refinement() -> None:
    fi = _view("refined", "map")
    b = _binding(fi)
    assert b.refined, "an Own-fed iterable parameter is a refinement"
    assert _check(fi) is None
    # A refinement the view's parameter does not carry disagrees with it.
    forged = b.with_refined(((1, INT32),))
    assert "binding gives" in (_check(replace(fi, call_binding=forged)) or "")


def test_forged_owner_and_foreign_arguments_fail() -> None:
    fi = _view("generic_method", "pair")
    b = _binding(fi)
    forged = [# The declaring record at other arguments than its class args.
              replace(b, owner=replace(b.owner, type_args=(STR,))),
              replace(b, class_args={**b.class_args, "Z": INT32}),
              replace(b, fn_args={**b.fn_args, "T": INT32})]
    for f in forged:
        assert _check(replace(fi, call_binding=f)) is not None, f
    # An unbound view whose parameters are not its root's.
    assert "binding gives" in (_check(replace(fi, call_binding=None)) or "")
    # A free function is bound at no owner and no class args.
    free = _view("protocol", "measure_open")
    forged_free = replace(_binding(free), owner=NominalType("Cup"))
    assert "free function" in (_check(replace(free, call_binding=forged_free)) or "")


def test_class_param_named_self_binds_as_a_class_param() -> None:
    # A record's own type parameter spelled `Self` is a class argument, not
    # a protocol's `Self`: the integer `N` substitutes beside it.
    fi = _view("self_named", "foo")
    b = _binding(fi)
    assert _args(b.class_args) == {"Self": "str", "N": "2"}
    assert _check(fi) is None


def test_view_giving_another_result_fails() -> None:
    # A parameter-less view's result is checked alone: without a binding its
    # substituted open result is no view of its root, and a binding forged
    # consistently (owner and class argument) to `Getter[str]` gives a `str`
    # result the view's `int32` is not.
    fi = _view("getter", "get")
    b = _binding(fi)
    forged = replace(b, owner=replace(b.owner, type_args=(STR,)),
                     class_args={"T": STR})
    for f in (None, forged):
        assert "result" in (_check(replace(fi, call_binding=f)) or ""), f


def test_requirement_binding_with_a_class_arg_fails() -> None:
    # A protocol requirement's root is already bound at the protocol's
    # arguments: its view binds no class argument.
    fi = _view("via", "put")
    b = _binding(fi)
    assert b.class_args == {} and _check(fi) is None
    forged = replace(b, class_args={"Unrelated": STR})
    assert "does not declare" in (_check(replace(fi, call_binding=forged)) or "")
