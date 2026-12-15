"""Unit tests for the one declared const verdict of a parameter
(`ParamDecl.const`)."""

from ..thir.signature import param_decls
from ..typesys import (
    CallableType, FunctionInfo, INT32, NominalType, OptionalType, ParamInfo,
    ReadonlyType, RefType, SendType, SyncType, TupleType, VOID, declared_param,
    callable_part, is_callable_type, is_fn_type,
    make_fn_type,
    make_varargs, param_access_core,
)


T = NominalType("T")
OPT_T = OptionalType(T)


def decl_consts(types, *, whole: bool) -> tuple[bool, ...]:
    """The const each parameter of a callable declaring `types` is declared
    with (`ParamDecl.const`), `@readonly` as a whole when `whole`."""
    fi = FunctionInfo(name="f", params=[ParamInfo(f"p{i}", t) for i, t in enumerate(types)],
                      return_type=VOID, declared_readonly=whole)
    return tuple(d.const for d in param_decls(fi, None))  # type: ignore[arg-type]


class TestDeclaredParamConsts:
    """The declared verdict sees `readonly[...]` where the type mapping
    renders the parameter's own const: at the top, under a `Send` / `Sync`
    bound, as an Optional's payload."""

    def test_top_level_readonly(self):
        assert decl_consts((ReadonlyType(T), T), whole=False) == (True, False)

    def test_readonly_under_send_and_sync(self):
        types = (RefType(SendType(ReadonlyType(T))), SyncType(ReadonlyType(T)),
                 SendType(T))
        assert decl_consts(types, whole=False) == (True, True, False)

    def test_readonly_optional_payload(self):
        types = (OptionalType(ReadonlyType(T)), OptionalType(SendType(ReadonlyType(T))),
                 OPT_T)
        assert decl_consts(types, whole=False) == (True, True, False)

    def test_whole_callable_declaration(self):
        assert decl_consts((T, INT32), whole=True) == (True, True)

    def test_whole_declaration_leaves_a_callable_bare(self):
        fn = CallableType((INT32,), INT32)
        assert decl_consts((fn, SendType(fn), make_fn_type((INT32,), INT32)),
                                     whole=True) == (False, False, False)

    def test_undeclared_is_not_const(self):
        types = (T, OPT_T, TupleType((T, T)))
        assert decl_consts(types, whole=False) == (False, False, False)


class TestDeclaredParam:
    """`declared_param` peels the parameter's own `readonly[...]` where
    `decl_consts` sees it and keeps the wrappers around it."""

    def test_core_peels_own_access(self):
        assert param_access_core(ReadonlyType(T)) == T
        assert param_access_core(RefType(SendType(ReadonlyType(T)))) == RefType(SendType(T))
        assert param_access_core(OptionalType(ReadonlyType(T))) == OPT_T
        assert param_access_core(OptionalType(SyncType(ReadonlyType(T)))) == OptionalType(SyncType(T))

    def test_core_keeps_inner_access(self):
        inner = TupleType((ReadonlyType(T), T))
        assert param_access_core(inner) is inner
        assert param_access_core(OPT_T) is OPT_T

    def test_spellings_agree(self):
        assert declared_param(T, True) == declared_param(ReadonlyType(T), False)
        assert declared_param(T, False).readonly is False

    def test_pack_access_is_on_its_elements(self):
        assert not declared_param(make_varargs(T, is_readonly=True), False).readonly
        assert declared_param(make_varargs(T), True).readonly

    def test_pure_callable_params_are_readonly(self):
        fi = FunctionInfo("f", [ParamInfo("a", T), ParamInfo("b", T)], INT32,
                          is_pure=True)
        assert fi.declared_param(0).readonly and fi.declared_param(1).readonly


class TestCallablePredicates:
    """`is_fn_type` peels only the parameter's own access: a readonly
    Optional or container of callables is no callable."""

    FN = make_fn_type((INT32,), INT32)
    CB = CallableType((INT32,), INT32)

    def test_own_access_peeled(self):
        assert is_fn_type(ReadonlyType(self.FN))

    def test_optional_of_readonly_is_no_callable(self):
        for fn in (self.FN, self.CB):
            assert not is_fn_type(OptionalType(ReadonlyType(fn)))
            assert not is_callable_type(OptionalType(ReadonlyType(fn)))

    def test_readonly_container_is_no_callable(self):
        for fn in (self.FN, self.CB):
            lst = ReadonlyType(NominalType("list", (fn,), _module_qname="builtins.list"))
            assert not is_fn_type(lst)
            assert not is_callable_type(lst)

    def test_callable_slot_peels_top_level_readonly(self):
        assert callable_part(ReadonlyType(self.CB)) == self.CB
        assert callable_part(SendType(ReadonlyType(self.CB))) == self.CB
        assert not is_callable_type(callable_part(OptionalType(ReadonlyType(self.CB))))
