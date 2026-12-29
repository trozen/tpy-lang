"""The declarations of the library as they are pass the checker, and those that
other tests write by hand are among them."""

from __future__ import annotations

import importlib.util
from collections import Counter
from dataclasses import replace
from pathlib import Path
from types import ModuleType

import pytest

from compiled import CASES, Read, program, read
from tpy_thir import FuncId, check

# Small programs that use many parts of the library.
PROGRAMS = (
    "annotations/forward_ref_basic", "auto_move/auto_move_loop", "auto_move/borrowed_field_alias",
    "auto_move/warn_alias_after_source_reassign", "auto_move/warn_copy_not_consuming",
    "class_const/classvar_mutable_via_instance", "control_flow/control_flow",
    "defaults/make_default", "float/float32_coercion", "float/float_large_int",
    "globals/module_global_own_last_use", "inference/reassign_list_cross_var_different_size",
    "inference/reassign_literal_out_of_range_stays_bigint", "int/bit_length",
    "int/fixed_int_comparison_print", "int/int_large", "kwargs/kwonly_basic",
    "list/method_call_stmts", "pointers/escape_hoist_multi",
    "pointers/escape_hoist_rvalue_restored", "records/ctor_record_rvalue_args",
    "records/getitem_nonint_key", "records/recursive_record_mutual",
    "returns/return_ref_direct_arg", "str/str_methods", "str/strview_local_from_call",
)


@pytest.mark.parametrize("name", PROGRAMS)
def test_all_that_a_program_uses_is_there_and_passes(name: str) -> None:
    found = read(CASES / name / "src" / "main.py")
    p = program(found.declarations)
    assert found.uses and not found.uses & found.declarations.left_out.keys()
    assert check(p) == ()


@pytest.fixture(scope="module")
def small(tmp_path_factory: pytest.TempPathFactory) -> Read:
    path = tmp_path_factory.mktemp("small") / "main.py"
    path.write_text("print(1)\n")
    return read(path)


def test_the_whole_library_passes_but_for_what_is_not_supported(small: Read) -> None:
    d = small.declarations
    assert check(program(d)) == ()
    left_out = [i for i in d.left_out if isinstance(i, FuncId)]
    assert len(d.functions) + len(left_out) == small.registered
    assert len(d.functions) > 1100
    whys = Counter(str(e).removesuffix(" is not supported yet") for e in d.left_out.values())
    assert whys.keys() <= {
        "a class with a base class", "a decorator used as a function", "a tuple",
        "a function as a value", "a function the compiler handles itself",
        "a name that only means something in an annotation", "a class whose type argument is "
        "readonly[T]", "a class whose type argument is readonly[K]",
        "a class whose type argument is readonly[V]", "a class whose type argument is Own[V]",
        "a readonly parameter that wants elements handed over", "a Ptr",
        "a class of the output with fields", "an Optional",
        "None as the type of a value", "a protocol that is dispatched at run time",
        "a Literal type", "a function that returns its error",
        "a parameter that takes any number of arguments"}


def samples() -> ModuleType:
    """The library that the tests of the checker write by hand."""
    path = Path(__file__).resolve().parents[2] / "tpy_thir" / "tests" / "thir_samples.py"
    spec = importlib.util.spec_from_file_location("thir_samples", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_library_written_by_hand_is_the_real_one(small: Read) -> None:
    real = {d.id: d for d in (*small.declarations.functions, *small.declarations.classes,
                                *small.declarations.protocols, *small.declarations.builtins)}
    by_hand = samples()
    for d in (*by_hand.LIBRARY, *by_hand.LIBRARY_CLASSES, *by_hand.PROTOCOLS):
        assert d == real[d.id]
    # What these are called in C++ is for the library alone to say.
    for b in by_hand.BUILTINS:
        assert replace(b, bindings=real[b.id].bindings) == real[b.id]
    for v in by_hand.VIEWS:
        cls = real[v.id]
        assert replace(v, fields=replace(v.native, bindings=cls.native.bindings)) == cls
