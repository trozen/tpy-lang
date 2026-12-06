"""Unit tests for the one declared const verdict of a parameter."""

from ..typesys import (
    INT32, NominalType, OptionalType, ReadonlyType, RefType, SendType,
    SyncType, TupleType, declared_param_consts,
)


T = NominalType("T")
OPT_T = OptionalType(T)


class TestDeclaredParamConsts:
    """The declared verdict sees `readonly[...]` where the type mapping
    renders the parameter's own const: at the top, under a `Send` / `Sync`
    bound, as an Optional's payload."""

    def test_top_level_readonly(self):
        assert declared_param_consts((ReadonlyType(T), T), is_pure=False,
                                     is_readonly=False) == (True, False)

    def test_readonly_under_send_and_sync(self):
        types = (RefType(SendType(ReadonlyType(T))), SyncType(ReadonlyType(T)),
                 SendType(T))
        assert declared_param_consts(types, is_pure=False,
                                     is_readonly=False) == (True, True, False)

    def test_readonly_optional_payload(self):
        types = (OptionalType(ReadonlyType(T)), OptionalType(SendType(ReadonlyType(T))),
                 OPT_T)
        assert declared_param_consts(types, is_pure=False,
                                     is_readonly=False) == (True, True, False)

    def test_whole_callable_declaration(self):
        assert declared_param_consts((T, INT32), is_pure=False,
                                     is_readonly=True) == (True, True)
        assert declared_param_consts((T,), is_pure=True,
                                     is_readonly=False) == (True,)

    def test_undeclared_is_not_const(self):
        types = (T, OPT_T, TupleType((T, T)))
        assert declared_param_consts(types, is_pure=False,
                                     is_readonly=False) == (False, False, False)
