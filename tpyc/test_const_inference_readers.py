"""The receiver write fact (`receiver_unwritten`), which `infer_method_const`
sets, follows the body: a method that writes nothing of its self leaves its
receiver unwritten whatever it returns. The C++ const (`emits_const`) is never
inferred from it; `const_inferable` keeps the emission-only gates (a returned
mutable borrow into self, a constructor, an in-place operator, an accessor)."""

from types import SimpleNamespace

import pytest

from .codegen_cpp.functions import FunctionGenerator
from .parse import TpyFunction
from .sema.call_lends import getter_holds_root
from .sema.mutation_propagation import (
    const_inferable, infer_method_const, receiver_follows_body,
    receiver_must_be_mutable,
)
from .typesys import (
    BYTESVIEW, INT32, STRVIEW, FunctionInfo, NominalType, OptionalType,
    OwnType, ParamInfo, ReadonlyType, RecordInfo, TpyType, TupleType,
    TypeParamRef, TypeRegistry, UnionType, make_span,
)


RECORD = NominalType("Cell")
MUTATED = frozenset({0, 1})
SELF = frozenset({-1})
PARAM = frozenset({0})


# `const_member`: whether a `ValueType` member of this shape may still be
# emitted C++ const (`const_inferable`); the write fact is set for every row.
@pytest.mark.parametrize("result,roots,mutated,const_member,remaining", [
    pytest.param(RECORD, None, None, True, None, id="unknown-facts"),
    pytest.param(RECORD, None, MUTATED, True, MUTATED, id="unknown-roots"),
    pytest.param(RECORD, frozenset(), MUTATED, True, MUTATED, id="empty-roots"),
    pytest.param(RECORD, SELF, MUTATED, False, MUTATED, id="self-borrow"),
    pytest.param(RECORD, PARAM, MUTATED, True, MUTATED, id="param-borrow"),
    # A mutable borrow return of a parameter is a write path through it: only
    # a declared readonly return lets the return roots go.
    pytest.param(RECORD, SELF | PARAM, MUTATED, False, MUTATED,
                 id="self-and-param-borrow"),
    pytest.param(RECORD, PARAM, None, True, None, id="unknown-mutations"),
    pytest.param(STRVIEW, SELF | PARAM, MUTATED, True, MUTATED, id="str-view"),
    pytest.param(BYTESVIEW, SELF, MUTATED, True, MUTATED, id="bytes-view"),
    pytest.param(make_span(INT32), SELF, MUTATED, False, MUTATED, id="mutable-span"),
    pytest.param(make_span(INT32, is_readonly=True), SELF, MUTATED, True, MUTATED,
                 id="readonly-span"),
    pytest.param(ReadonlyType(STRVIEW), SELF, MUTATED, False, MUTATED,
                 id="wrapped-view"),
    pytest.param(OptionalType(STRVIEW), SELF, MUTATED, False, MUTATED,
                 id="optional-view"),
    pytest.param(TupleType((STRVIEW,)), SELF, MUTATED, False, MUTATED,
                 id="tuple-view"),
    pytest.param(TupleType((RECORD, INT32)), SELF, MUTATED, False, MUTATED,
                 id="mixed-tuple"),
    pytest.param(UnionType((RECORD, INT32)), SELF, MUTATED, False, MUTATED,
                 id="union"),
    pytest.param(OwnType(RECORD), SELF, MUTATED, False, MUTATED, id="owned-result"),
    pytest.param(TypeParamRef("T"), SELF, MUTATED, False, MUTATED, id="generic"),
    pytest.param(NominalType("Cancellable", (STRVIEW,)), SELF, MUTATED,
                 False, MUTATED, id="async-wrapped-view"),
])
def test_const_inference_consumers(
        result: TpyType, roots: frozenset[int] | None,
        mutated: frozenset[int] | None, const_member: bool,
        remaining: frozenset[int] | None) -> None:
    method = TpyFunction("get", [], result, [])
    fi = FunctionInfo(
        name="get", params=[ParamInfo("borrowed", RECORD), ParamInfo("changed", RECORD)],
        return_type=result, is_method=True, direct_self_mutated=False,
        self_mutated=False, _mutated_params=mutated, _return_borrows_from=roots,
        return_lends_self_storage=roots is not None and -1 in roots,
        body=method,
    )
    infer_method_const([fi])
    # The write fact follows the body, whatever the method returns.
    assert fi.receiver_unwritten
    assert const_inferable(fi) is const_member
    assert not fi.emits_const
    assert not fi.declared_readonly

    registry = TypeRegistry()
    registry.records["Owner"] = RecordInfo("Owner", [], methods={"get": [fi]})
    ctx = SimpleNamespace(analyzer=SimpleNamespace(registry=registry))
    generator = FunctionGenerator(ctx, None, None)
    # The method's facts are the finalized mutation set whole: a return root
    # the body also writes stays written, and a readonly return marks no
    # write of its own to subtract.
    assert generator._method_body_info(method, "Owner").mutated_params == remaining
    assert fi.return_borrows_from is roots
    assert fi.mutated_params is mutated


def test_self_borrow_through_a_handle_stays_const() -> None:
    # `return self._a` on `_a: Ptr[Cell]` borrows from self for lifetime, but
    # the pointee is not self's storage: a const receiver still lends it.
    fi = FunctionInfo(
        name="get", params=[], return_type=RECORD, is_method=True,
        direct_self_mutated=False, self_mutated=False, _return_borrows_from=SELF,
        return_lends_self_storage=False,
    )
    infer_method_const([fi])
    assert fi.receiver_unwritten
    assert not fi.emits_const


@pytest.mark.parametrize("flags", [
    {"is_staticmethod": True},
    {"is_consuming": True},
    {"is_auto_readonly_mutable_clone": True},
    {"const_withheld": True},
    {"direct_self_mutated": None},
])
def test_write_fact_exclusions(flags: dict[str, object]) -> None:
    # A declaration that speaks for the receiver whatever the body writes
    # keeps the write fact unset, and the member mutable in C++ too.
    fi = FunctionInfo(
        name="get", params=[], return_type=STRVIEW, is_method=True,
        direct_self_mutated=False, self_mutated=False,
    )
    for name, value in flags.items():
        setattr(fi, name, value)
    infer_method_const([fi])
    assert not fi.receiver_unwritten
    assert not const_inferable(fi)


def test_writing_body_keeps_the_receiver_written() -> None:
    fi = FunctionInfo(
        name="get", params=[], return_type=STRVIEW, is_method=True,
        direct_self_mutated=True, self_mutated=True,
    )
    infer_method_const([fi])
    assert not fi.receiver_unwritten
    assert receiver_must_be_mutable(fi)


@pytest.mark.parametrize("flags", [
    {"name": "__init__"},
    {"name": "__del__"},
    {"name": "__iadd__"},
    {"is_property_getter": True},
    {"is_property_setter": True},
])
def test_emission_gates_keep_the_write_fact(flags: dict[str, object]) -> None:
    # A constructor, an in-place operator and an accessor that write nothing
    # of self leave their receiver unwritten; only the C++ const member is
    # withheld from them.
    fi = FunctionInfo(
        name="get", params=[], return_type=INT32, is_method=True,
        direct_self_mutated=False, self_mutated=False,
    )
    for name, value in flags.items():
        setattr(fi, name, value)
    infer_method_const([fi])
    assert fi.receiver_unwritten
    assert not receiver_must_be_mutable(fi)
    assert not const_inferable(fi)


def test_decider_reads_the_root_on_a_view() -> None:
    # A call site's substituted view carries stale defaults (no body facts,
    # `self_mutated` True); the decider answers as its root does.
    root = FunctionInfo(
        name="get", params=[], return_type=INT32, is_method=True,
        direct_self_mutated=False, self_mutated=False,
    )
    view = FunctionInfo(name="get", params=[], return_type=INT32,
                        is_method=True, canonical_fi=root)
    assert view.direct_self_mutated is None and view.self_mutated
    infer_method_const([root])
    assert receiver_follows_body(view)
    assert not receiver_must_be_mutable(view)
    withheld = FunctionInfo(
        name="get", params=[], return_type=INT32, is_method=True,
        direct_self_mutated=False, self_mutated=False, const_withheld=True,
    )
    withheld_view = FunctionInfo(name="get", params=[], return_type=INT32,
                                 is_method=True, canonical_fi=withheld)
    infer_method_const([withheld])
    assert not withheld.receiver_unwritten
    assert not receiver_follows_body(withheld_view)
    assert receiver_must_be_mutable(withheld_view)


@pytest.mark.parametrize("writes", [False, True])
def test_getter_write_fact_matches_the_decider(writes: bool) -> None:
    fi = FunctionInfo(
        name="value", params=[], return_type=INT32, is_method=True,
        is_property_getter=True, direct_self_mutated=writes,
        self_mutated=writes,
    )
    infer_method_const([fi])
    assert fi.receiver_unwritten is not receiver_must_be_mutable(fi)
    assert fi.receiver_unwritten is not writes


@pytest.mark.parametrize("declared", [False, True])
def test_getter_holds_root_reads_the_declaration(declared: bool) -> None:
    # A getter handing out a reference lends its receiver writable unless
    # it is declared readonly; a body that writes nothing (the write fact)
    # does not make it a readonly lend.
    fi = FunctionInfo(
        name="cell", params=[], return_type=RECORD, is_method=True,
        is_property_getter=True, direct_self_mutated=False,
        self_mutated=False, declared_readonly=declared,
    )
    infer_method_const([fi])
    assert fi.receiver_unwritten
    assert getter_holds_root(fi) is not declared
