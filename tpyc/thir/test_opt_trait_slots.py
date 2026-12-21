"""The validator holds every trait-form `T | None` slot the lowering builds
to the body's sema record, one slot at a time (`THIRFunction.
opt_trait_slots`): a slot the feed missed would take the trait form at an
instantiation sema never refuses. Mostly hand-built THIR: no compiling
program reaches the failure arm. The frame cases mutate a compiled frame's
record, since a frame is too large to build by hand."""

from __future__ import annotations

import dataclasses

import pytest

from ..codegen_cpp.context import CodeGenOptions
from ..parse.nodes import (
    SourceLocation, TpyBoolLiteral, TpyIf, TpyNamedExpr, TpyNoneLiteral,
    TpyVarDecl,
)
from ..typesys import BOOL, OptionalType, TypeParamRef, VoidType
from .nodes import (
    HoistDecl, THIRAssign, THIRDefaultConstruct, THIRExprStmt, THIRFunction,
    THIRFunctionLayout, THIRIf, THIRLiteral, THIRName, THIRNestedDef, THIRNestedSignature,
    THIRVarDecl, THIRWalrus, Form,
)
from .signature import ResultDecl, ResultShape
from .source import BindingConstruct, BindingForm, BindingRepr
from .testutil import _compile, _entry
from .frame import LeafRole
from .validate import (
    THIRValidationError, validate_function, validate_resumable_frame,
    validate_resumable_leaves, validate_stmts,
)

_OPT_T = OptionalType(TypeParamRef("T"))
_CPP = "::tpy::opt_val_or_ptr_t<T>"


def _rec(name: str, site: object, kind: str) -> BindingRepr:
    return BindingRepr(name=name, site=site, type=_OPT_T,
                       form=BindingForm.VALUE,
                       construct=BindingConstruct.OPT_TRAIT, site_kind=kind)


def _empty() -> THIRDefaultConstruct:
    return THIRDefaultConstruct(result_type=_OPT_T, cpp_type=_CPP,
                                form=Form.VALUE)


def _trait_decl(name: str, line: int) -> THIRVarDecl:
    site = TpyVarDecl(name, _OPT_T, None, loc=SourceLocation(line, 4))
    return THIRVarDecl(name=name, resolved_type=_OPT_T, init=_empty(),
                       cpp_type=_CPP, binding=_rec(name, site, "decl"))


def _trait_walrus(name: str, line: int) -> THIRExprStmt:
    site = TpyNamedExpr(name, TpyNoneLiteral(), loc=SourceLocation(line, 8))
    walrus = THIRWalrus(result_type=_OPT_T, name=name, cpp_name=name,
                        value=_empty(), cpp_type=_CPP,
                        binding=_rec(name, site, "walrus"))
    return THIRExprStmt(expr=walrus)


def _trait_hoist(name: str, if_line: int) -> THIRIf:
    """`if c: name = ...` predeclaring `name`, one slot of its scope."""
    site = TpyIf(TpyBoolLiteral(True), [], [], loc=SourceLocation(if_line, 4))
    rec = _rec(name, site, "hoist")
    write = THIRAssign(target=THIRName(name=name, result_type=_OPT_T),
                       value=_empty(), binding=rec)
    return THIRIf(condition=THIRLiteral(result_type=BOOL, value=True),
                  then_body=(write,),
                  hoist_decls=(HoistDecl(name, _CPP, "", binding=rec),))


def _fn(slots: frozenset, *body, return_type=VoidType()) -> THIRFunction:
    return THIRFunction(name="f", params=(), return_type=return_type,
                        body=body or (_trait_decl("p", 3),
                                      _trait_decl("x", 5)),
                        layout=THIRFunctionLayout(), opt_trait_slots=slots)


def test_every_fed_slot_validates() -> None:
    validate_function(_fn(frozenset({("p", 3, None), ("x", 5, None)})))


def test_unfed_slot_beside_a_fed_one_is_rejected() -> None:
    # `p` is fed and names the same `T` as `x`: a per-body set of type
    # parameters would let `x` through.
    with pytest.raises(THIRValidationError, match="local 'x'"):
        validate_function(_fn(frozenset({("p", 3, None)})))


def test_slot_fed_at_another_line_is_rejected() -> None:
    # A second declaration of the same name is its own slot.
    with pytest.raises(THIRValidationError, match="local 'x'"):
        validate_function(_fn(frozenset({("p", 3, None), ("x", 9, None)})))


def test_declaration_fed_only_in_a_nested_def_is_rejected() -> None:
    with pytest.raises(THIRValidationError, match="local 'x'"):
        validate_function(_fn(frozenset({("p", 3, None), ("x", 5, 4)})))


def test_walrus_is_held_to_its_own_line() -> None:
    validate_function(_fn(frozenset({("w", 4, None)}),
                          _trait_walrus("w", 4)))
    with pytest.raises(THIRValidationError, match="local 'w'"):
        validate_function(_fn(frozenset({("w", 6, None)}),
                              _trait_walrus("w", 4)))


def test_hoist_is_one_slot_of_its_scope() -> None:
    # Whatever line sema keyed the name by: an annotation-only
    # declaration's, or the first assignment's.
    validate_function(_fn(frozenset({("h", 5, None)}), _trait_hoist("h", 4)))
    validate_function(_fn(frozenset({("h", 3, None)}), _trait_hoist("h", 4)))
    # The same name fed only in a nested def is no feed for this hoist.
    with pytest.raises(THIRValidationError, match="local 'h'"):
        validate_function(_fn(frozenset({("h", 9, 8)}),
                              _trait_hoist("h", 4)))


def test_hoist_in_a_nested_def_needs_that_defs_feed() -> None:
    nested = THIRNestedDef(name="g", capture_cpp="[&]",
                           signature=THIRNestedSignature((), ResultDecl(ResultShape.SIGNATURE, VoidType())),
                           def_line=7, body=(_trait_hoist("h", 8),))
    validate_function(_fn(frozenset({("h", 9, 7)}), nested))
    with pytest.raises(THIRValidationError, match="local 'h'"):
        validate_function(_fn(frozenset({("h", 9, None)}), nested))


def test_outer_result_needs_the_body_key() -> None:
    validate_function(_fn(frozenset({(None, None, None), ("p", 3, None)}),
                          _trait_decl("p", 3), return_type=_OPT_T))
    # A nested def's result key is that def's, not the body's.
    with pytest.raises(THIRValidationError, match="result"):
        validate_function(_fn(frozenset({(None, None, 7), ("p", 3, None)}),
                              _trait_decl("p", 3), return_type=_OPT_T))


def test_nested_def_result_is_held_to_its_def_line() -> None:
    nested = THIRNestedDef(name="g", capture_cpp="[&]",
                           signature=THIRNestedSignature((), ResultDecl(ResultShape.SIGNATURE, _OPT_T)),
                           body=(), def_line=7)
    validate_function(_fn(frozenset({(None, None, 7)}), nested))
    with pytest.raises(THIRValidationError, match="nested def 'g'"):
        validate_function(_fn(frozenset({(None, None, None)}), nested))


_GEN = """from typing import Iterator
from tpy import int32


def g[T](x: T) -> Iterator[bool]:
    r: T | None = x
    yield r is None
    yield False


def gn[T](x: T) -> Iterator[bool]:
    def none_of() -> T | None:
        return None
    yield none_of() is None


def h[T](x: T, c: bool) -> bool:
    if c:
        p: T | None = x
    else:
        p = None
    return p is None


def ga[T](x: T) -> Iterator[bool]:
    p: T | None
    p = x
    yield p is None
    p = None
    yield p is None


def main() -> None:
    for b in g(int32(1)):
        print(b)
    for b in gn(int32(1)):
        print(b)
    print(h(int32(1), True))
    for b in ga(int32(1)):
        print(b)


main()
"""


@pytest.fixture(scope="module")
def gen_ctx():
    compiler, modules = _compile(_GEN)
    return compiler.collect_thir(_entry(modules), CodeGenOptions(),
                                 tolerate_reject=True)


def _frame(gen_ctx, name: str):
    return next(f for func, f in gen_ctx.thir_resumable_frames.items()
                if func.name == name)


def test_frame_local_is_held_to_its_scope(gen_ctx) -> None:
    frame = _frame(gen_ctx, "g")
    validate_resumable_frame(frame)
    # The name fed only in a nested def is no feed for the body's field.
    with pytest.raises(THIRValidationError, match="frame local 'r'"):
        validate_resumable_frame(dataclasses.replace(
            frame, opt_trait_slots=frozenset({(None, None, None),
                                              ("r", 6, 12)})))


def test_annotation_only_frame_local_validates(gen_ctx) -> None:
    # Sema keys `p: T | None` by its annotation line, and each later
    # assignment by its own; the frame field is the body's one slot of
    # that name.
    frame = _frame(gen_ctx, "ga")
    assert frame.opt_trait_slots == frozenset({("p", 26, None),
                                               ("p", 27, None),
                                               ("p", 29, None)})
    validate_resumable_frame(frame)


def test_resumable_leaf_is_checked_against_the_frame_feed(gen_ctx) -> None:
    leaves = next(lv for func, lv in gen_ctx.thir_resumables.items()
                  if func.name == "g")
    validate_resumable_leaves("g", leaves)
    unfed = dataclasses.replace(leaves, frame=dataclasses.replace(
        leaves.frame, opt_trait_slots=frozenset()))
    with pytest.raises(THIRValidationError, match="local 'r'"):
        validate_resumable_leaves("g", unfed)


def test_compiled_hoist_is_held_to_its_scope(gen_ctx) -> None:
    fn = next(f for f in gen_ctx.thir_functions.values() if f.name == "h")
    assert fn.opt_trait_slots == frozenset({("p", 19, None),
                                            ("p", 21, None)})
    hoists = [h.binding for st in fn.body
              for h in getattr(st, "hoist_decls", ())]
    assert [b.name for b in hoists] == ["p"]
    validate_function(fn)
    with pytest.raises(THIRValidationError, match="local 'p'"):
        validate_function(dataclasses.replace(
            fn, opt_trait_slots=frozenset({("p", 19, 5)})))


def test_frame_nested_def_member_is_held_to_the_frame_feed(gen_ctx) -> None:
    leaves = next(lv for func, lv in gen_ctx.thir_resumables.items()
                  if func.name == "gn")
    (slot, body), = ((s, b) for s, b in leaves.leaves.items()
                     if s.role is LeafRole.NESTED_DEF)
    fed = leaves.frame.opt_trait_slots
    assert (None, None, 12) in fed
    validate_stmts("none_of", body, _OPT_T, lowered=True,
                   opt_trait_slots=fed, def_line=12)
    with pytest.raises(THIRValidationError, match="nested def 'none_of'"):
        validate_stmts("none_of", body, _OPT_T, lowered=True,
                       opt_trait_slots=fed - {(None, None, 12)}, def_line=12)
