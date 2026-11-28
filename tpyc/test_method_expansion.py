"""Tests for sema.method_expansion.

The per-record entry point (`expand_methods_for_record`) is invoked from
`register_record` after macros run, so macro-added methods flow through
the same self-flag derivation / wrapping / cloning pipeline as
source-authored methods (Phase F.3b.6.5). These tests pin the
idempotency contract that the per-record call relies on.
"""

from __future__ import annotations

import pytest

from .parse.nodes import TpyFunction, TpyRecord, RecordLinkage
from .diagnostics import SemanticError
from .sema.method_expansion import copy_overload_implementation, expand_methods_for_record
from .typesys import (
    AutoReadonlyType,
    AutoOwnType,
    ReadonlyType,
    OwnType,
    SelfType,
    NominalType,
    SELF,
    VOID,
    INT32,
)


def _make_record(methods: list[TpyFunction]) -> TpyRecord:
    return TpyRecord(
        name="R",
        fields=[],
        methods=methods,
        bases=[],
        linkage=RecordLinkage.DEFAULT,
    )


def _make_method(**kwargs) -> TpyFunction:
    return TpyFunction(
        name=kwargs.pop("name", "m"),
        params=kwargs.pop("params", []),
        return_type=kwargs.pop("return_type", VOID),
        body=[],
        is_method=True,
        **kwargs,
    )


class TestAutoReadonlyDecoratorExpansion:
    def test_decorator_expands_to_mutable_and_const_clones(self):
        method = _make_method(
            name="get",
            return_type=INT32,
            has_auto_readonly_decorator=True,
        )
        record = _make_record([method])

        expand_methods_for_record(record)

        assert len(record.methods) == 2
        mutable, const = record.methods
        assert mutable.is_auto_readonly_mutable_clone
        assert not mutable.declared_readonly
        assert not const.is_auto_readonly_mutable_clone
        assert const.declared_readonly
        # Both clones are "expansion done" and carry no derivation source.
        assert mutable.self_annotation is None
        assert const.self_annotation is None
        assert not mutable.has_auto_readonly_decorator
        assert not const.has_auto_readonly_decorator

    def test_decorator_expansion_is_idempotent(self):
        method = _make_method(
            name="get",
            return_type=INT32,
            has_auto_readonly_decorator=True,
        )
        record = _make_record([method])

        expand_methods_for_record(record)
        first_count = len(record.methods)
        expand_methods_for_record(record)
        assert len(record.methods) == first_count


class TestAutoReadonlySelfExpansion:
    def test_self_auto_readonly_clones_and_strips_annotation(self):
        method = _make_method(
            name="m",
            self_annotation=AutoReadonlyType(SELF),
        )
        record = _make_record([method])

        expand_methods_for_record(record)

        assert len(record.methods) == 2
        # A second expansion must not re-clone -- self_annotation is nulled
        # on both halves so _derive_self_flags doesn't re-set auto_readonly.
        expand_methods_for_record(record)
        assert len(record.methods) == 2


class TestReadonlySelfExpansion:
    def test_second_expansion_keeps_the_const_half(self):
        # A class macro's record (`@model`) may be expanded again: the
        # receiver-only callable must not be cloned a second time.
        method = _make_method(name="fill", self_annotation=ReadonlyType(SELF))
        record = _make_record([method])

        expand_methods_for_record(record)
        assert len(record.methods) == 1
        const = record.methods[0]
        assert const.readonly_self and const.auto_readonly_params_resolved
        expand_methods_for_record(record)
        assert record.methods == [const]
        assert record.methods[0] is const


class TestAutoOwnSelfExpansion:
    def test_self_auto_own_clones_and_strips_annotation(self):
        method = _make_method(
            name="take",
            self_annotation=AutoOwnType(SELF),
            return_type=AutoOwnType(NominalType("R")),
        )
        record = _make_record([method])

        expand_methods_for_record(record)

        assert len(record.methods) == 2
        borrowing, consuming = record.methods
        assert borrowing.is_auto_own_borrowing_clone
        assert not borrowing.is_consuming
        assert consuming.is_consuming
        assert borrowing.self_annotation is None
        assert consuming.self_annotation is None

        expand_methods_for_record(record)
        assert len(record.methods) == 2


class TestConsumingSelfNotCloned:
    def test_own_self_sets_is_consuming_no_clone(self):
        method = _make_method(
            name="take",
            self_annotation=OwnType(SELF),
        )
        record = _make_record([method])

        expand_methods_for_record(record)

        assert len(record.methods) == 1
        assert record.methods[0].is_consuming
        # self_annotation is cleared after derivation so a second pass
        # doesn't re-fire `_derive_self_flags` on it (symmetric with the
        # clone paths).
        assert record.methods[0].self_annotation is None

        expand_methods_for_record(record)
        assert len(record.methods) == 1
        assert record.methods[0].is_consuming


class TestSelfAnnotationValidation:
    def test_own_self_on_init_raises_semantic_error(self):
        method = _make_method(
            name="__init__",
            self_annotation=OwnType(SELF),
        )
        record = _make_record([method])

        with pytest.raises(SemanticError, match="Own\\[Self\\] is not allowed on '__init__'"):
            expand_methods_for_record(record)

    def test_own_self_on_del_raises_semantic_error(self):
        method = _make_method(
            name="__del__",
            self_annotation=OwnType(SELF),
        )
        record = _make_record([method])

        with pytest.raises(SemanticError, match="Own\\[Self\\] is not allowed on '__del__'"):
            expand_methods_for_record(record)

    def test_auto_readonly_self_on_init_raises_semantic_error(self):
        method = _make_method(
            name="__init__",
            self_annotation=AutoReadonlyType(SELF),
        )
        record = _make_record([method])

        with pytest.raises(SemanticError, match="auto_readonly\\[Self\\] is not allowed on '__init__'"):
            expand_methods_for_record(record)

    def test_own_self_with_readonly_raises_semantic_error(self):
        method = _make_method(
            name="m",
            self_annotation=OwnType(SELF),
            declared_readonly=True,
        )
        record = _make_record([method])

        with pytest.raises(SemanticError, match="Own\\[Self\\] cannot be combined with @readonly"):
            expand_methods_for_record(record)


class TestPerParamAutoReadonlyTriggersCloning:
    """Per-param `auto_readonly[T]` annotation alone (no decorator, no self:
    auto_readonly[Self]) must still set `auto_readonly=True` in sema and
    trigger cloning. Regression path for F.3b.6.2 which moved the per-param
    detection out of the parser.
    """

    def test_per_param_auto_readonly_clones(self):
        # Method with a param whose type carries AutoReadonlyType.
        method = _make_method(
            name="pick",
            params=[("x", AutoReadonlyType(NominalType("T")))],
            return_type=INT32,
        )
        record = _make_record([method])

        expand_methods_for_record(record)

        # Cloned into mutable + const halves.
        assert len(record.methods) == 2
        mutable, const = record.methods
        assert mutable.is_auto_readonly_mutable_clone
        assert not mutable.declared_readonly
        assert not const.is_auto_readonly_mutable_clone
        assert const.declared_readonly
        # Mutable clone strips the AutoReadonlyType; const clone applies it.
        from .typesys import ReadonlyType, strip_auto_readonly, apply_auto_readonly
        _, mut_ptype = mutable.params[0]
        _, const_ptype = const.params[0]
        assert not isinstance(mut_ptype, AutoReadonlyType)
        assert isinstance(const_ptype, ReadonlyType)


class TestMacroAddedMethodExpansion:
    """Simulates the macro-added method flow: add a method post-parse and
    verify it flows through the same pipeline when the per-record entry
    point runs. This is the regression the F.3b.6.5 change protects.
    """

    def test_method_added_after_initial_expansion_gets_expanded(self):
        # First method: already expanded form (simulates parser output
        # that the module-level caller might have processed before
        # macros add theirs). It stays put.
        existing = _make_method(name="existing", return_type=INT32)
        record = _make_record([existing])
        expand_methods_for_record(record)
        assert len(record.methods) == 1

        # Macro adds a new method with @auto_readonly decorator flag.
        new_method = _make_method(
            name="new_method",
            return_type=INT32,
            has_auto_readonly_decorator=True,
        )
        record.methods.append(new_method)

        expand_methods_for_record(record)

        # existing stays as 1 method; new_method cloned into 2. Total 3.
        assert len(record.methods) == 3
        names = [m.name for m in record.methods]
        assert names.count("existing") == 1
        assert names.count("new_method") == 2


class TestReadonlySelf:
    def test_expands_to_the_const_clone_alone(self):
        record = _make_record([_make_method(
            params=[("out", NominalType("list", (INT32,)))],
            self_annotation=ReadonlyType(SELF))])
        expand_methods_for_record(record)
        [const] = record.methods
        assert const.declared_readonly and const.readonly_self
        assert const.auto_readonly_params_resolved
        assert not const.is_auto_readonly_mutable_clone
        assert const.params[0][1] == NominalType("list", (INT32,))

    @pytest.mark.parametrize("kwargs,message", [
        ({"name": "__init__"}, "readonly\\[Self\\] is not allowed on '__init__'"),
        ({"declared_readonly": True}, "cannot be combined with @readonly on"),
        ({"readonly_opt_out": True}, "cannot be combined with @readonly\\(False\\)"),
        ({"has_auto_readonly_decorator": True}, "cannot be combined with @auto_readonly"),
    ])
    def test_refused_combinations(self, kwargs, message):
        record = _make_record([_make_method(self_annotation=ReadonlyType(SELF), **kwargs)])
        with pytest.raises(SemanticError, match=message):
            expand_methods_for_record(record)

    @pytest.mark.parametrize("kwargs,where", [
        ({"params": [("b", AutoReadonlyType(NominalType("list", (INT32,))))]},
         "on parameter 'b'"),
        ({"return_type": AutoReadonlyType(NominalType("list", (INT32,)))},
         "on the result"),
        ({"vararg_name": "cells",
          "vararg_type": AutoReadonlyType(NominalType("list", (INT32,)))},
         "on parameter '\\*cells'"),
    ])
    def test_refused_beside_auto_readonly_marker(self, kwargs, where):
        record = _make_record([_make_method(self_annotation=ReadonlyType(SELF), **kwargs)])
        with pytest.raises(SemanticError,
                           match=f"cannot be combined with 'auto_readonly\\[...\\]' {where}"):
            expand_methods_for_record(record)

    def test_pure_wins(self):
        # @pure already makes every operand readonly: one plain @pure method.
        record = _make_record([_make_method(
            params=[("out", NominalType("list", (INT32,)))],
            self_annotation=ReadonlyType(SELF), is_pure=True)])
        expand_methods_for_record(record)
        [method] = record.methods
        assert method.is_pure and not method.readonly_self
        assert not method.auto_readonly_params_resolved

    def test_dunder_keeps_its_result_and_parameters(self):
        # No implicit pair: the parameter keeps its own access.
        log = NominalType("list", (INT32,))
        record = _make_record([_make_method(
            name="__getitem__", params=[("log", log)],
            return_type=NominalType("list", (INT32,)),
            self_annotation=ReadonlyType(SELF))])
        expand_methods_for_record(record)
        [const] = record.methods
        assert const.params[0][1] == log
        assert const.return_type == NominalType("list", (INT32,))


class TestOverloadCopies:
    def test_stub_readonly_self_reaches_its_copy(self):
        impl = _make_method(name="put", params=[("x", INT32)])
        stub = _make_method(name="put", params=[("x", INT32)],
                            self_annotation=ReadonlyType(SELF))
        [copy] = copy_overload_implementation(impl, [stub])
        assert copy.self_annotation == ReadonlyType(SELF)

    def test_stub_pure_reaches_its_copy(self):
        # `@pure` on a stub declares that variant's receiver as `@readonly`
        # does.
        impl = _make_method(name="put", params=[("x", INT32)])
        stub = _make_method(name="put", params=[("x", INT32)], is_pure=True)
        [copy] = copy_overload_implementation(impl, [stub])
        assert copy.is_pure

    def test_other_stub_receiver_forms_stay_the_implementations(self):
        impl = _make_method(name="put", params=[("x", INT32)])
        stub = _make_method(name="put", params=[("x", INT32)],
                            self_annotation=OwnType(SELF))
        [copy] = copy_overload_implementation(impl, [stub])
        assert copy.self_annotation is None
