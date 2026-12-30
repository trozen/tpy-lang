"""Unit tests for the @function_macro context API surface that needs no
running compiler -- chiefly FunctionMacroContext.resolve_type, which maps a
builtin type name to a TypeInfo without touching the SemanticContext, and
the method-context properties (is_method / self_type).
"""
import copy
import pickle
from types import SimpleNamespace

import pytest

from tpyc.macro_api import ClassInfo, FunctionMacroContext, SignatureParam, ast
from tpyc.parse.nodes import TpyFunction, TpyName, TpyRaise, TpyRecord
from tpyc.typesys import RecordInfo


def _ctx() -> FunctionMacroContext:
    # resolve_type reads neither ctx nor func, so a skeleton func and a None
    # SemanticContext are sufficient to exercise it.
    fn = TpyFunction(name="f", params=[], return_type=None, body=[])
    return FunctionMacroContext(None, fn, "testmod")


def _method_ctx(is_staticmethod: bool = False,
                record: bool = True) -> FunctionMacroContext:
    fn = TpyFunction(name="m", params=[], return_type=None, body=[],
                     is_method=record, is_staticmethod=is_staticmethod)
    rec = TpyRecord(name="R", fields=[]) if record else None
    return FunctionMacroContext(None, fn, "testmod", record=rec)


# --- method-context properties (is_method / self_type) --------------------

def test_free_function_has_no_method_context():
    ctx = _ctx()
    assert ctx.is_method is False
    assert ctx.self_type is None


def test_method_context_exposes_self_type():
    # Without a SemanticContext the property takes the bare-NominalType
    # fallback; the name is what matters for the API contract.
    ctx = _method_ctx()
    assert ctx.is_method is True
    assert ctx.self_type is not None
    assert ctx.self_type.name == "R"


def test_staticmethod_has_no_self_type():
    ctx = _method_ctx(is_staticmethod=True)
    assert ctx.is_method is True
    assert ctx.self_type is None


@pytest.mark.parametrize("name", [
    "bool", "int", "str", "String", "StrView", "char",
    "int32", "uint64", "float", "float32", "float64",
    "bytes", "bytearray", "BytesView", "basic_slice", "slice"])
def test_resolve_type_known_names(name):
    ti = _ctx().resolve_type(name)
    assert ti is not None


def test_resolve_type_none_is_not_mintable():
    # `None` resolves to VOID in the shared resolver, but void is not a
    # valid local type, so resolve_type rejects it.
    assert _ctx().resolve_type("None") is None


def test_resolve_type_int32_roundtrips_name():
    assert _ctx().resolve_type("int32").name == "int32"


def test_resolve_type_bool_is_bool():
    assert _ctx().resolve_type("bool").name == "bool"


def test_resolve_type_float64_aliases_float():
    # float64 is TPy `float`; it resolves to a real type but round-trips its
    # name as "float" since there is no distinct FLOAT64 singleton.
    ti = _ctx().resolve_type("float64")
    assert ti is not None and ti.is_float


@pytest.mark.parametrize("name", ["UnknownThing", "", "list", "MyRecord"])
def test_resolve_type_unknown_returns_none(name):
    assert _ctx().resolve_type(name) is None


def test_from_tpy_type_int_type_arg_passthrough():
    # An `N: int` generic binding is a plain int in NominalType.type_args (the
    # compiler-wide `TpyType | int` convention); TypeInfo.from_tpy_type must
    # pass it through as-is instead of recursing into it (it used to crash
    # "'int' object has no attribute 'is_value_type'"). Positions must stay
    # aligned with the declared params.
    from tpyc.macro_api import TypeInfo
    from tpyc.typesys import INT32, NominalType

    box = NominalType("Box", (INT32, 8), _module_qname="testmod.Box")
    ti = TypeInfo.from_tpy_type(box)
    assert len(ti.type_args) == 2
    assert ti.type_args[0].name == "int32"
    assert ti.type_args[1] == 8


def test_from_tpy_type_nested_int_type_arg():
    # The recursion re-enters the fixed branch: an int arg INSIDE a nested
    # generic type arg (Box[Inner[int32, 4], 8]) converts the same way.
    from tpyc.macro_api import TypeInfo
    from tpyc.typesys import INT32, NominalType

    inner = NominalType("Inner", (INT32, 4), _module_qname="testmod.Inner")
    box = NominalType("Box", (inner, 8), _module_qname="testmod.Box")
    ti = TypeInfo.from_tpy_type(box)
    assert ti.type_args[1] == 8
    nested = ti.type_args[0]
    assert nested.name.startswith("Inner")
    assert nested.type_args[0].name == "int32"
    assert nested.type_args[1] == 4


def test_macro_deps_imports_outside_the_compiler(tmp_path, monkeypatch):
    # A CPython run of a macro module initializes its `macro_deps` modules at
    # the declaration, where the compiled program initializes them.
    import sys
    from tpyc import macro_api
    (tmp_path / "walk_dep_mod.py").write_text("LOADED = True\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.delitem(sys.modules, "walk_dep_mod", raising=False)
    monkeypatch.setattr(macro_api, "_pending_macro_deps", None)
    macro_api.macro_deps("walk_dep_mod")
    macro_api.macro_deps(("walk_dep_mod", "LOADED"))
    assert sys.modules["walk_dep_mod"].LOADED
    assert macro_api._pending_macro_deps is None



# --- AstBuilder.raise_: the parser's statement for the same text ----------

def test_raise_of_quoted_name_is_the_type_form() -> None:
    # A plain quoted name is `raise E` as parsed, not a form to install.
    stmt = ast.raise_(ast.quote_expr("StopIteration"))
    assert stmt.exception_type == "StopIteration" and stmt.raise_expr is None
    # Unlocated: installation reports it at the macro's call site, not at
    # the quoted text's own line.
    assert stmt.loc is None


def test_raise_positional_second_field_is_the_expression_form() -> None:
    # Macros build `TpyRaise(None, expr)` positionally: the second field is
    # the raised expression, the first the type form's name.
    expr = TpyName(name="err")
    stmt = TpyRaise(None, expr)
    assert stmt.exception_type is None and stmt.raise_expr is expr


@pytest.mark.parametrize("key, qualified", [
    (None, "pkg._k.A"), ("alt.A", "alt.A")])
def test_class_identity_is_the_registered_record_s(
        key: str | None, qualified: str) -> None:
    # A macro finds a base in its registry by the base's RecordInfo.
    record = TpyRecord(name="A", fields=[], builtin_type_key=key)
    ctx = SimpleNamespace(module_name="pkg._k", module_cpp_namespace=None)
    info = RecordInfo(name="A", fields=[], module="pkg._k", builtin_type_key=key)
    cls = ClassInfo(record, ctx)
    cls.name = "Other"
    assert cls.qualified_name == qualified
    assert info.qualified_name() == qualified


# --- SignatureParam: a pair whose attributes survive a copy ---------------

@pytest.mark.parametrize("duplicate", [
    copy.copy, copy.deepcopy, lambda p: pickle.loads(pickle.dumps(p))])
def test_signature_param_copy_keeps_its_kind(duplicate) -> None:
    param = SignatureParam("xs", _ctx().resolve_type("int32"),
                           is_variadic=True)
    twin = duplicate(param)
    assert twin == param and vars(twin) == vars(param)
    assert repr(twin).endswith(", is_variadic=True)")
