"""The structural validator over the SEAM body shape -- the resumable
frame, whose leaves sit at the frame's slots rather than in one linear
function body.

Pins that lowering actually runs the gate (a body reaching the seam
unvalidated is the hole these units exist for), that a planted form lie in a
seam position is caught, and that the two rules narrowed for shapes only
these bodies carry still reject their adjacent form."""

from __future__ import annotations

import dataclasses
from unittest import mock

import pytest

from ..codegen_cpp.context import CodeGenOptions
from ..compilation_context import activate_compiler
from ..typesys import (BOOL, CHAR, INT32, INT64, NONE, AliasRef, NominalType,
                       TupleType, UnionType, VoidType, make_list,
                       qualify_shadowed_nominals, unwrap_readonly,
                       unwrap_ref_type)
from ..parse.nodes import RebindStorage
from .nodes import (Form, WriteFill, SlotLift, THIRAssign, HoistDecl, SeatLifetime, THIRArgTemp, THIRInlineTemp, THIRBaseInit, THIRBinOp,
    THIRCall, THIRCoerce, THIRComprehensionBlock, THIRContainerLiteral, THIRCompInsert, THIRCtorCall,
    THIRConstructor, THIRExpr, THIRExprStmt, THIRForEach, THIRForRange,
    THIRMilInit, THIRFieldAccess, THIRFieldIdentity, THIRFormConvert,
    THIRFunction, THIRFunctionLayout, THIRIf, THIRIfExpr, THIRLambda, THIRLent, THIRLiteral,
    THIRMethodCall, THIRName, THIRRaise, THIRResumableLeaves,
    THIRResumableReturn, THIRReturn,
    THIRSelf, THIRSubscript, THIRTempRead, BOUND_SOURCE_READ, THIRTupleLiteral,
    THIRTupleUnpack, THIRUnionArgLift, THIRHold, THIRIsinstance,
    THIRErrorReturnUnwrap,
    THIRUnionLayout, THIRUnionTest, THIRDynIsinstanceMulti, THIRWhile,
    THIRMatch, THIRMatchArm, THIRMatchArmEntry, THIRPtrLocalDecl, THIRStmt,
    THIRWalrus,
    THIRUnionConvert, UnionStep, iter_children)
from . import validate as _validate
from .lower import iter_module_callables, iter_module_constructors, lower_constructor, lower_function
from .lower import resumable as _lower_resumable_mod
from .lower import expressions as _lower_expressions
from .lower.convert import Refuse, convert, local_slot
from .signature import ResultDecl, ResultShape
from .source import BindingForm, Held
from .testutil import _compile, _entry, _lower_fn
from .validate import (
    THIRValidationError, validate_constructor, validate_function,
    validate_resumable_leaves, validate_stmts,
)
from .frame import HolderRole, LeafRole, THIRFrameHolder, THIRLeafSlot
from ..identity_map import IdentityMap
from ..parse.nodes import (SourceLocation, TpyIf, TpyName, TpyNamedExpr,
                           TpyVarDecl)

# The whole-function / constructor validator rules: no compiling program can
# reach a _fail arm (reaching one would mean lowering emitted malformed THIR),
# so the rules have no case-shaped pin and live here over hand-built THIR.
_PTR_RECORDS = (
    "from tpy import int32, Own, readonly\n"
    "class A:\n    x: int32\n    def __init__(self, x: int32):\n        self.x = x\n"
    "class B:\n    y: int32\n    def __init__(self, y: int32):\n        self.y = y\n"
    "class H:\n"
    "    u: A | B\n"
    "    n: int32\n"
    "    def __init__(self, v: Own[A | B]):\n"
    "        self.u = v\n        self.n = 0\n"
)


_PRE = "from tpy import int32\nfrom typing import Iterator\n\n"

_ASYNC_SRC = (_PRE
              + "async def step(n: int32) -> int32:\n"
              + "    return n + 1\n\n"
              + "async def runner(a: int32) -> int32:\n"
              + "    n = a\n"
              + "    while n < 3:\n"
              + "        n = await step(n)\n"
              + "    return n\n\n"
              + "def main() -> None:\n    pass\nmain()\n")

def _emit_thir(src: str) -> None:
    compiler, modules = _compile(src)
    compiler.generate_code_to_strings(
        _entry(modules),
        options=CodeGenOptions(emit_source_comments=True))


def _form_lie() -> THIRCoerce:
    """A coerce claiming VALUE over a STORAGE inner -- the shape the
    validator exists to catch."""
    inner = THIRLiteral(result_type=INT32, value=1, form=Form.STORAGE)
    return THIRCoerce(result_type=INT32, expr=inner,
                      coercion_name="int_literal", form=Form.VALUE)


class _SlotFrame:
    """The part of a frame the leaves validator reads: its slots, the
    pointer slots its writes may fill, by write site (none here), and no
    trait-form slot record."""

    ptr_slot_fields: tuple = ()
    opt_trait_slots = None

    def __init__(self, *slots: THIRLeafSlot) -> None:
        self._slots = list(slots)
        self.ptr_slot_map = IdentityMap()

    def slots(self) -> list[THIRLeafSlot]:
        return self._slots

    def ptr_slot_field(self, stmt: object, elem: 'int | None' = None):
        return self.ptr_slot_map.get(stmt, {}).get(elem)


def _at(role: LeafRole, leaf, source: object = None,
        **kw) -> THIRResumableLeaves:
    """Leaves holding one hand-built `leaf` at a slot of `role` whose
    source is `source`."""
    slot = THIRLeafSlot(role, source)
    table = IdentityMap()
    table[slot] = leaf
    return THIRResumableLeaves(frame=_SlotFrame(slot), leaves=table, **kw)


class TestSeamBodiesAreValidated:
    """Mechanical: the lowering entry point CALLS the gate. A render-string
    or byte-identity assertion here would pass even with the call removed."""

    def _record(self, monkeypatch, module, attr, real):
        seen = []

        def spy(owner, body, **kw):
            seen.append((owner, body))
            return real(owner, body, **kw)

        monkeypatch.setattr(module, attr, spy)
        return seen

    def test_resumable_body_reaches_the_validator(self, monkeypatch):
        seen = self._record(monkeypatch, _lower_resumable_mod,
                            "validate_resumable_leaves", validate_resumable_leaves)
        _emit_thir(_ASYNC_SRC)
        assert seen, "no resumable body was validated"
        assert any(b.leaves for _owner, b in seen)

    def test_frame_nested_def_body_reaches_the_validator(self, monkeypatch):
        seen = []
        real = _validate.validate_stmts

        def spy(owner, stmts, return_type=None, **kw):
            seen.append((owner, stmts))
            return real(owner, stmts, return_type, **kw)

        monkeypatch.setattr(_lower_resumable_mod, "validate_stmts", spy)
        _emit_thir(_PRE
                   + "async def outer(a: int32) -> int32:\n"
                   + "    def helper(v: int32) -> int32:\n"
                   + "        return v + 1\n"
                   + "    try:\n"
                   + "        return helper(a)\n"
                   + "    finally:\n"
                   + "        print(a)\n\n"
                   + "def main() -> None:\n    pass\nmain()\n")
        assert seen, "no frame nested-def member body was validated"


def _ptr_slot(name: str, local: str = "p") -> THIRFrameHolder:
    return THIRFrameHolder(HolderRole.PTR_SLOT, name, local=local)


def _fill_write(frame_slot: str = "__ptr_slot_f0", site: object = None,
                name: str = "p", value: 'THIRExpr | None' = None,
                **write) -> THIRAssign:
    fields = dict(slot_cpp="int32_t", fill=WriteFill.WRITE,
                  rebind_storage=RebindStorage.OWN,
                  relift=SlotLift.ADDRESS, frame_slot=frame_slot,
                  frame_site=site)
    fields.update(write)
    return THIRAssign(
        target=THIRName(result_type=INT32, name=name),
        value=(value if value is not None else
               THIRLiteral(result_type=INT32, value=1, form=Form.STORAGE)),
        **fields)


def _site(line: int) -> TpyVarDecl:
    return TpyVarDecl("p", INT32, TpyName(name="num"),
                      loc=SourceLocation(line=line, column=4))


def _frame_fill(holders: tuple, reserved: 'dict | None' = None,
                others: tuple = (), **write) -> THIRResumableLeaves:
    """A frame write of `p` filling field `__ptr_slot_f0`, the statement
    leaf's source being the write's site, which the frame reserved
    `reserved` (element -> holder; the first holder by default) for, over
    a frame publishing `holders` as its pointer slots; `others` are the
    element -> holder reservations of further sites, held by a leaf of
    their own."""
    site = _site(1)
    write.setdefault("site", site)
    body = _at(LeafRole.STMT, _fill_write(**write), source=site)
    body.frame.ptr_slot_fields = holders
    body.frame.ptr_slot_map[site] = (
        reserved if reserved is not None
        else ({None: holders[0]} if holders else {}))
    for k, per_site in enumerate(others):
        other = _site(10 + k)
        body.frame.ptr_slot_map[other] = per_site
        slot = THIRLeafSlot(LeafRole.STMT, other)
        body.frame._slots.append(slot)
        body.leaves[slot] = THIRExprStmt(
            expr=THIRLiteral(result_type=INT32, value=0))
    return body


def _two_arm_fill(then_slot: str, else_slot: str) -> THIRResumableLeaves:
    """One leaf, a non-suspending `if` writing `p` in each arm: the then
    arm's site reserved `__ptr_slot_f0`, the else arm's `__ptr_slot_f1`;
    the arms fill `then_slot` and `else_slot`."""
    left, right = _site(2), _site(4)
    src = TpyIf(TpyName(name="flag"), [left], [right])
    f0, f1 = _ptr_slot("__ptr_slot_f0"), _ptr_slot("__ptr_slot_f1")
    writes = THIRIf(condition=THIRName(name="flag", result_type=BOOL),
                    then_body=(_fill_write(then_slot, site=left),),
                    else_body=(_fill_write(else_slot, site=right),))
    body = _at(LeafRole.STMT, writes, source=src)
    body.frame.ptr_slot_fields = (f0, f1)
    body.frame.ptr_slot_map[left] = {None: f0}
    body.frame.ptr_slot_map[right] = {None: f1}
    return body


class TestFrameFieldFill:
    def test_fill_of_its_sites_slot_passes(self):
        validate_resumable_leaves("f", _frame_fill((_ptr_slot("__ptr_slot_f0"),)))

    def test_fill_of_an_unpublished_slot_raises(self):
        with pytest.raises(THIRValidationError,
                           match="publishes no pointer slot"):
            validate_resumable_leaves("f", _frame_fill(()))

    def test_fill_of_another_sites_slot_raises(self):
        # Both slots are the local's; the leaf's site holds only the second.
        f0, f1 = _ptr_slot("__ptr_slot_f0"), _ptr_slot("__ptr_slot_f1")
        with pytest.raises(THIRValidationError,
                           match="reserved for another write site"):
            validate_resumable_leaves(
                "f", _frame_fill((f0, f1), reserved={None: f1},
                                 others=({None: f0},)))

    def test_fill_naming_no_site_raises(self):
        with pytest.raises(THIRValidationError,
                           match="write site is not of its own leaf"):
            validate_resumable_leaves(
                "f", _frame_fill((_ptr_slot("__ptr_slot_f0"),), site=None))

    def test_fill_of_another_leafs_site_raises(self):
        f0, f1 = _ptr_slot("__ptr_slot_f0"), _ptr_slot("__ptr_slot_f1")
        body = _frame_fill((f0, f1), others=({None: f1},))
        other = next(k for k in body.frame.ptr_slot_map
                     if body.frame.ptr_slot_map[k] == {None: f1})
        (slot, leaf), = [(s, l) for s, l in body.leaves.items()
                         if isinstance(l, THIRAssign)]
        body.leaves[slot] = dataclasses.replace(leaf, frame_site=other,
                                                frame_slot="__ptr_slot_f1")
        with pytest.raises(THIRValidationError,
                           match="write site is not of its own leaf"):
            validate_resumable_leaves("f", body)

    def test_slot_reserved_for_two_sites_raises(self):
        f0 = _ptr_slot("__ptr_slot_f0")
        with pytest.raises(THIRValidationError,
                           match="reserved for 2 write sites"):
            validate_resumable_leaves(
                "f", _frame_fill((f0,), others=({None: f0},)))

    def test_slot_reserved_for_no_site_raises(self):
        f0, f1 = _ptr_slot("__ptr_slot_f0"), _ptr_slot("__ptr_slot_f1")
        with pytest.raises(THIRValidationError,
                           match="reserved for 0 write sites"):
            validate_resumable_leaves(
                "f", _frame_fill((f0, f1), reserved={None: f0}))

    def test_arms_filling_their_own_slots_pass(self):
        validate_resumable_leaves(
            "f", _two_arm_fill("__ptr_slot_f0", "__ptr_slot_f1"))

    def test_arms_filling_one_slot_raise(self):
        # The second arm filling the first's slot aliases its object.
        with pytest.raises(THIRValidationError,
                           match="second write filling __ptr_slot_f0|"
                                 "reserved for another write site"):
            validate_resumable_leaves(
                "f", _two_arm_fill("__ptr_slot_f0", "__ptr_slot_f0"))

    def test_arms_swapping_slots_raise(self):
        with pytest.raises(THIRValidationError,
                           match="reserved for another write site"):
            validate_resumable_leaves(
                "f", _two_arm_fill("__ptr_slot_f1", "__ptr_slot_f0"))

    def test_write_reached_twice_is_one_write(self):
        # `(p := (q := v))`: the inner walrus is the outer walrus's value
        # and its write's, one write reached twice.
        inner_site = TpyNamedExpr(target="q", value=TpyName(name="v"))
        outer_site = TpyNamedExpr(target="p", value=inner_site)
        inner_write = _fill_write("__ptr_slot_f1", site=inner_site, name="q")
        inner = THIRWalrus(result_type=INT32, name="q", cpp_name="q",
                           value=inner_write.value, write=inner_write)
        outer_write = _fill_write("__ptr_slot_f0", site=outer_site,
                                  value=inner)
        outer = THIRWalrus(result_type=INT32, name="p", cpp_name="p",
                           value=inner, write=outer_write)
        f0, f1 = _ptr_slot("__ptr_slot_f0"), _ptr_slot("__ptr_slot_f1", "q")
        body = _at(LeafRole.STMT, THIRExprStmt(expr=outer),
                   source=outer_site)
        body.frame.ptr_slot_fields = (f0, f1)
        body.frame.ptr_slot_map[outer_site] = {None: f0}
        body.frame.ptr_slot_map[inner_site] = {None: f1}
        validate_resumable_leaves("f", body)

    def test_fill_of_another_locals_slot_raises(self):
        with pytest.raises(THIRValidationError, match="the slot of 'q'"):
            validate_resumable_leaves(
                "f", _frame_fill((_ptr_slot("__ptr_slot_f0", local="q"),)))

    @pytest.mark.parametrize("write", [
        dict(rebind_storage=RebindStorage.IN_PLACE), dict(fill=None),
    ])
    def test_fill_without_storage_of_its_own_raises(self, write):
        with pytest.raises(THIRValidationError,
                           match="fills no storage of its own"):
            validate_resumable_leaves(
                "f", _frame_fill((_ptr_slot("__ptr_slot_f0"),), **write))

    def test_fill_with_an_inline_slot_raises(self):
        with pytest.raises(THIRValidationError, match="an inline slot"):
            validate_resumable_leaves(
                "f", _frame_fill((_ptr_slot("__ptr_slot_f0"),),
                                 inline_slot=True))

    def test_fill_outside_a_frame_raises(self):
        with pytest.raises(THIRValidationError,
                           match="outside a resumable frame"):
            validate_stmts("f", [_fill_write()])


class TestSeamPositionsRaise:
    def test_leaf_form_lie_raises(self):
        body = _at(LeafRole.STMT, THIRExprStmt(expr=_form_lie()))
        with pytest.raises(THIRValidationError, match="coerce form"):
            validate_resumable_leaves("f", body)

    def test_condition_form_lie_raises(self):
        body = _at(LeafRole.COND, _form_lie())
        with pytest.raises(THIRValidationError, match="coerce form"):
            validate_resumable_leaves("f", body)

    def test_yield_value_form_lie_raises(self):
        body = _at(LeafRole.YIELD_VALUE, _form_lie())
        with pytest.raises(THIRValidationError, match="coerce form"):
            validate_resumable_leaves("f", body)


class TestPerPositionFlushRights:
    """Each slot is walked at its own position's flush right: a temporary is
    admitted where the printer flushes ahead of the line and rejected where
    it does not -- the with-manager, the async-for source and the
    bound-method receiver have no flush point, though the for source and
    the erased await operand do."""

    @staticmethod
    def _temp():
        # A call whose argument hoists a temporary ahead of the line.
        temp = THIRArgTemp(result_type=INT32,
                           init=THIRLiteral(result_type=INT32, value=1),
                           cpp_type="int32_t", movable=True)
        return THIRCall(result_type=INT32, callee="f", args=(temp,))

    @pytest.mark.parametrize("role", [LeafRole.FOR_ITERABLE,
                                      LeafRole.RANGE_BOUND,
                                      LeafRole.AWAIT_OPERAND, LeafRole.COND])
    def test_temp_at_a_flushing_position_passes(self, role):
        validate_resumable_leaves("f", _at(role, self._temp()))

    @pytest.mark.parametrize("role", [LeafRole.WITH_MANAGER,
                                      LeafRole.ASYNC_FOR_ITERABLE,
                                      LeafRole.AWAIT_RECEIVER])
    def test_temp_at_a_position_without_a_flush_raises(self, role):
        with pytest.raises(THIRValidationError,
                           match="non-flushable"):
            validate_resumable_leaves("f", _at(role, self._temp()))

    def test_yield_value_flushes_only_where_its_slot_hosts_temps(self):
        validate_resumable_leaves(
            "f", _at(LeafRole.YIELD_VALUE, self._temp(),
                     yield_hosts_temps=True))
        with pytest.raises(THIRValidationError,
                           match="non-flushable"):
            validate_resumable_leaves(
                "f", _at(LeafRole.YIELD_VALUE, self._temp()))

    def test_leaf_keyed_by_a_foreign_slot_raises(self):
        body = _at(LeafRole.COND, THIRLiteral(result_type=BOOL, value=True))
        stray = THIRLeafSlot(LeafRole.COND, None)
        body.leaves[stray] = THIRLiteral(result_type=BOOL, value=True)
        with pytest.raises(THIRValidationError, match="no slot of its frame"):
            validate_resumable_leaves("f", body)

    def test_leaf_of_the_wrong_form_raises(self):
        with pytest.raises(THIRValidationError, match="cond slot holds"):
            validate_resumable_leaves(
                "f", _at(LeafRole.COND, THIRExprStmt(expr=_form_lie())))


class TestNarrowedRules:
    """The two rules widened for shapes the seam bodies carry, each with the
    adjacent form that must keep failing."""

    def _in_return(self, expr):
        return _at(LeafRole.RETURN, THIRResumableReturn(value=expr))

    def test_value_typed_noop_convert_still_raises(self):
        # The address-of exemption is keyed on the plain-non-value families;
        # a VALUE-typed same-form convert stays dead.
        inner = THIRLiteral(result_type=INT32, value=1, form=Form.BORROW)
        bad = THIRFormConvert(result_type=INT32, value=inner,
                              form=Form.BORROW, move=False)
        with pytest.raises(THIRValidationError, match="no-op form convert"):
            validate_resumable_leaves("f", self._in_return(bad))

    def test_unnamed_wrap_with_the_same_shape_still_raises(self):
        inner = THIRLiteral(result_type=INT32, value=1, form=Form.BORROW)
        bad = THIRCoerce(result_type=INT32, expr=inner,
                         coercion_name="int_literal", wrap="&({0})",
                         form=Form.VALUE)
        with pytest.raises(THIRValidationError, match="coerce form"):
            validate_resumable_leaves("f", self._in_return(bad))


class TestArgListFlushRight:
    """The one arg-list walk carries a per-position flush right. The raise arm
    grants it (its ctor arg temps hoist before the throw line); sharing the
    walk must not have loosened what a NON-flush position rejects."""

    @staticmethod
    def _lift(value):
        return THIRUnionArgLift(
            result_type=INT32, variant_cpp="std::variant<int32_t*>",
            value=value)

    @staticmethod
    def _temp():
        return THIRArgTemp(result_type=INT32,
                           init=THIRLiteral(result_type=INT32, value=1),
                           cpp_type="int32_t", movable=True)

    def test_temp_at_a_cond_seam_raises(self):
        # A resumable CONDITION has no flush point in the skeleton.
        body = _at(LeafRole.COND, self._temp())
        with pytest.raises(THIRValidationError,
                           match="THIRArgTemp outside a call arg"):
            validate_resumable_leaves("f", body)

    def test_temp_under_a_lift_keeps_the_flush_right(self):
        # A pointer-variant lift renders its value in place (`V{&(...)}`), so
        # a temp under it flushes where the lift's own position does, as one
        # under a form conversion does.
        validate_resumable_leaves(
            "f", _at(LeafRole.AWAIT_ARGS, (self._lift(self._temp()),)))

    @staticmethod
    def _raise(*args):
        return THIRRaise(raise_expr=THIRCtorCall(
            result_type=NominalType("ValueError"),
            type_cpp="::tpy::ValueError", args=args, form=Form.STORAGE))

    def test_raise_args_grant_the_flush_right(self):
        # A raised construction's args ARE a flush position: its temps hoist
        # before the throw line, so a temp is admitted there and
        # the same node at a cond seam, which has no flush point, is not.
        body = _at(LeafRole.RAISE, self._raise(self._temp()))
        validate_resumable_leaves("f", body)

    def test_raise_args_admit_a_temp_under_a_lift(self):
        body = _at(LeafRole.RAISE, self._raise(self._lift(self._temp())))
        validate_resumable_leaves("f", body)

    def test_plain_temp_in_an_arg_list_passes(self):
        # The emplace arg list IS a flush position, like a call's or a raise's.
        body = _at(LeafRole.AWAIT_ARGS, (self._temp(),))
        validate_resumable_leaves("f", body)


class TestTransparentWrapperTemps:
    """`_TRANSPARENT_WRAPPERS`: a temp reached through a wrapper that only
    re-renders it in place keeps the flush right of the position the wrapper
    sits in -- the frame-view backing arg (`::tpy::as_mut_span(__tmp_N)`) is
    the shape that needs it. The right comes from the POSITION, not from the
    wrapper, and an opaque parent grants nothing."""

    @staticmethod
    def _temp():
        return THIRArgTemp(result_type=INT32,
                           init=THIRLiteral(result_type=INT32, value=1),
                           cpp_type="int32_t", movable=True)

    def _coerced_temp(self):
        return THIRCoerce(result_type=INT32, expr=self._temp(),
                          coercion_name="int_literal")

    def test_temp_under_a_coerce_in_an_arg_list_passes(self):
        body = _at(LeafRole.AWAIT_ARGS, (self._coerced_temp(),))
        validate_resumable_leaves("f", body)

    def test_temp_under_an_opaque_parent_in_an_arg_list_raises(self):
        # A binop is not a pure re-render of its operand: the operand's decl
        # would have to hoist out of an expression the emit composes itself.
        opaque = THIRBinOp(result_type=INT32, left=self._temp(), op="<=",
                           right=THIRLiteral(result_type=INT32, value=1),
                           resolved=None)
        body = _at(LeafRole.AWAIT_ARGS, (opaque,))
        with pytest.raises(THIRValidationError,
                           match="THIRArgTemp outside a call arg"):
            validate_resumable_leaves("f", body)

    def test_coerced_temp_outside_a_flush_position_raises(self):
        # A resumable return whose payload slot hosts no temporary (one that
        # lends) has no flush point, and transparency does not manufacture
        # one.
        body = _at(LeafRole.RETURN,
                   THIRResumableReturn(value=self._coerced_temp()))
        with pytest.raises(THIRValidationError,
                           match="THIRArgTemp outside a call arg"):
            validate_resumable_leaves("f", body)

    def test_coerced_temp_at_a_hosting_return_passes(self):
        # The scaffolding flushes ahead of the value's line where the
        # payload slot hosts temporaries.
        body = _at(LeafRole.RETURN,
                   THIRResumableReturn(value=self._coerced_temp(),
                                       hosts_temps=True))
        validate_resumable_leaves("f", body)


class TestValidator:
    def _valid_fn(self, body) -> THIRFunction:
        return THIRFunction(name="t", params=(), return_type=VoidType(),
                            body=tuple(body), layout=THIRFunctionLayout())

    def test_noop_form_convert_raises(self):
        inner = THIRLiteral(result_type=INT32, value=1, form=Form.STORAGE)
        bad = THIRFormConvert(result_type=INT32, value=inner, form=Form.STORAGE)
        fn = self._valid_fn([THIRReturn(value=bad)])
        with pytest.raises(THIRValidationError, match="no-op form convert"):
            validate_function(fn)

    def test_form_changing_convert_passes(self):
        inner = THIRLiteral(result_type=INT32, value=1, form=Form.BORROW)
        ok = THIRFormConvert(result_type=INT32, value=inner, form=Form.STORAGE)
        validate_function(self._valid_fn([THIRReturn(value=ok)]))

    def test_coerce_form_lie_raises(self):
        # A non-view-target coerce must carry its inner form.
        inner = THIRLiteral(result_type=INT32, value=1, form=Form.STORAGE)
        bad = THIRCoerce(result_type=INT32, expr=inner,
                         coercion_name="int_literal", form=Form.VALUE)
        fn = self._valid_fn([THIRReturn(value=bad)])
        with pytest.raises(THIRValidationError, match="coerce form"):
            validate_function(fn)

    def test_corpus_units_still_validate(self):
        # The validator runs inside lower_function; any unit in this file
        # lowering successfully already exercises it. Sanity-check one shape
        # with a genuine THIRFormConvert (str view->owned).
        fn = _lower_fn('def s(v: str) -> str:\n    t: str = v\n    return t\n',
                       "s")
        assert fn is not None

    # --- sink-position raise paths (U2): strip the convert off a GOOD
    # --- lowering and assert the validator screams. Built inside a compiler
    # --- context so the pointer-repr predicates resolve.

    def test_borrow_at_pointer_lifted_field_write_raises(self):
        fn = _lower_fn(
            _PTR_RECORDS + "def wf(h: H, v: A | B) -> None:\n    h.u = v\n",
            "wf")
        good = fn.body[0]
        bad = dataclasses.replace(good, value=good.value.value)
        with pytest.raises(THIRValidationError,
                           match="pointer-lifted field-write"):
            validate_function(dataclasses.replace(fn, body=(bad,)))

    # --- a field identity names a declared member of any type: it holds
    # --- when it names the member's declared type, and the access reads
    # --- that member whole or narrowed.

    def test_field_identity_of_an_unmodeled_member(self):
        compiler, modules = _compile(_PTR_RECORDS + "def wf(h: H, v: A | B) -> None:\n    h.u = v\n")
        entry = _entry(modules)
        func = next(f for f, _ in iter_module_callables(entry.ast, entry.analyzer) if f.name == "wf")
        with activate_compiler(compiler):
            self._check_field_identity(lower_function(func, entry.analyzer))

    def _check_field_identity(self, fn: THIRFunction) -> None:
        assign = fn.body[0]
        target = assign.target
        owner = unwrap_readonly(unwrap_ref_type(target.receiver.result_type))
        union = target.result_type
        assert isinstance(union, UnionType)
        identity = THIRFieldIdentity(owner, "u", union)
        assert target.field_identity in (None, identity)

        def check(access: THIRFieldAccess) -> None:
            validate_function(dataclasses.replace(fn, body=(dataclasses.replace(assign, target=access),)))

        check(dataclasses.replace(target, field_identity=identity))
        # Narrowing reads a union member.
        check(dataclasses.replace(target, field_identity=identity, result_type=union.members[0]))
        for bad in (
                # Not the member's declared type, or not a member of the owner.
                dataclasses.replace(target, field_identity=dataclasses.replace(identity, type=union.members[0])),
                dataclasses.replace(target, field_identity=dataclasses.replace(identity, name="n")),
                dataclasses.replace(target, field_identity=dataclasses.replace(identity, name="missing")),
                # A read of another type than the member's.
                dataclasses.replace(target, field_identity=identity, result_type=INT32),
                # A narrowed deref reads an Optional's payload only.
                dataclasses.replace(target, field_identity=identity, narrowed_deref=True)):
            with pytest.raises(THIRValidationError, match="field identity disagrees with its access"):
                check(bad)

    # --- prvalue select: every arm is the select's own type, so the `?:`
    # --- initializes its storage by elision; an arm of another type
    # --- (a conversion, a slice) must not reach the emit.

    _FRESH_SELECT = (
        "from tpy import int32\n"
        "class C:\n"
        "    n: int32\n"
        "    def __init__(self, n: int32) -> None:\n"
        "        self.n = n\n"
        "class D:\n"
        "    n: int32\n"
        "    def __init__(self, n: int32) -> None:\n"
        "        self.n = n\n"
        "def t(c: bool) -> None:\n"
        "    z = C(3) if c else C(6)\n"
        "    print(z.n)\n"
        "def o() -> None:\n"
        "    z = C(0) or C(5)\n"
        "    print(z.n)\n")

    def test_prvalue_ternary_arm_of_another_type_raises(self):
        fn = _lower_fn(self._FRESH_SELECT
                       + "def d(x: D) -> None:\n    print(x.n)\n", "t")
        decl = fn.body[0]
        sel = decl.init
        assert sel.form is Form.VALUE
        other = _lower_fn(self._FRESH_SELECT
                          + "def d(x: D) -> None:\n    print(x.n)\n",
                          "d").params[0].type
        bad = dataclasses.replace(sel, orelse=dataclasses.replace(
            sel.orelse, result_type=other))
        with pytest.raises(THIRValidationError, match="prvalue select arm"):
            validate_function(dataclasses.replace(
                fn, body=(dataclasses.replace(decl, init=bad),) + fn.body[1:]))

    def test_prvalue_value_select_arm_of_another_type_raises(self):
        fn = _lower_fn(self._FRESH_SELECT
                       + "def d(x: D) -> None:\n    print(x.n)\n", "o")
        decl = fn.body[0]
        sel = decl.init
        assert sel.form is Form.VALUE
        other = _lower_fn(self._FRESH_SELECT
                          + "def d(x: D) -> None:\n    print(x.n)\n",
                          "d").params[0].type
        bad = dataclasses.replace(sel, rhs=dataclasses.replace(
            sel.rhs, result_type=other))
        with pytest.raises(THIRValidationError, match="prvalue select arm"):
            validate_function(dataclasses.replace(
                fn, body=(dataclasses.replace(decl, init=bad),) + fn.body[1:]))

    def test_borrow_at_mil_cell_raises(self):
        compiler, modules = _compile(_PTR_RECORDS)
        entry = _entry(modules)
        with activate_compiler(compiler):
            for rec, init, self_type in iter_module_constructors(
                    entry.ast, entry.analyzer):
                if rec.name != "H":
                    continue
                ctor = lower_constructor(rec, init, entry.analyzer,
                                         self_type=self_type)
                mil = ctor.mil_inits[0]
                bad = dataclasses.replace(
                    mil, value=dataclasses.replace(mil.value,
                                                   form=Form.BORROW))
                with pytest.raises(THIRValidationError, match="MIL cell"):
                    validate_constructor(
                        dataclasses.replace(ctor, mil_inits=(bad,)))
                return
        raise AssertionError("H ctor not lowered")

    @staticmethod
    def _call_with_temp() -> THIRCall:
        temp = THIRArgTemp(result_type=INT32,
                           init=THIRLiteral(result_type=INT32, value=1),
                           cpp_type="int32_t", movable=True)
        return THIRCall(result_type=INT32, callee="f", args=(temp,))

    def test_arg_temp_in_a_mil_cell_raises(self):
        # A member-init runs before the ctor body: no statement exists to
        # declare the temp before, so lowering must have demoted the init.
        ctor = THIRConstructor(
            record_name="R", params=(),
            mil_inits=(THIRMilInit(field_cpp="n",
                                   value=self._call_with_temp()),))
        with pytest.raises(THIRValidationError,
                           match="statement temp in a member-init"):
            validate_constructor(ctor)

    def test_arg_temp_in_a_base_init_arg_raises(self):
        ctor = THIRConstructor(
            record_name="R", params=(), mil_inits=(),
            base_inits=(THIRBaseInit(base_cpp="B",
                                     args=(self._call_with_temp(),),
                                     base=NominalType("B")),))
        with pytest.raises(THIRValidationError,
                           match="statement temp in a member-init"):
            validate_constructor(ctor)

    def test_arg_temp_in_a_mil_comprehension_element_passes(self):
        # The element renders inside the comprehension's loop body, which
        # flushes its temps per iteration: a flush point of its own.
        loop = THIRForRange(
            var="i", elem_type=INT32,
            stop=THIRLiteral(result_type=INT32, value=3),
            body=(THIRCompInsert(kind="list",
                                 element=self._call_with_temp()),))
        comp = THIRComprehensionBlock(
            result_type=INT32, kind="list",
            container_cpp="std::vector<int32_t>", body=(loop,))
        validate_constructor(THIRConstructor(
            record_name="R", params=(),
            mil_inits=(THIRMilInit(field_cpp="xs", value=comp),)))

    def test_arg_temp_in_a_lambda_body_passes(self):
        # A lambda's body declares its temps inside the closure, so a lambda
        # in a member-init cell or a base-init argument holds none of the
        # statement's; the same temp outside the lambda still fails.
        def lam(body: THIRExpr) -> THIRLambda:
            return THIRLambda(result_type=INT32, capture_cpp="[]",
                              params=(), result=ResultDecl(ResultShape.SIGNATURE, INT32), body=body)

        def call(arg: THIRExpr) -> THIRCall:
            return THIRCall(result_type=INT32, callee="skip", args=(arg,))

        validate_constructor(THIRConstructor(
            record_name="R", params=(),
            mil_inits=(THIRMilInit(field_cpp="n",
                                   value=call(lam(self._call_with_temp()))),),
            base_inits=(THIRBaseInit(base_cpp="B",
                                     args=(call(lam(self._call_with_temp())),),
                                     base=NominalType("B")),)))
        with pytest.raises(THIRValidationError,
                           match="statement temp in a member-init"):
            validate_constructor(THIRConstructor(
                record_name="R", params=(),
                mil_inits=(THIRMilInit(field_cpp="n",
                                       value=call(self._call_with_temp())),)))

    def test_unaudited_temp_in_a_lambda_body_passes_in_a_ternary_arm(self):
        # The conditional-operand rule of the arm does not reach the body.
        lam = THIRLambda(result_type=INT32, capture_cpp="[]", params=(),
                         result=ResultDecl(ResultShape.SIGNATURE, INT32), body=self._call_with_unaudited_temp())
        arg = THIRCall(result_type=INT32, callee="skip", args=(lam,))
        sel = THIRIfExpr(result_type=INT32,
                         cond=THIRLiteral(result_type=BOOL, value=True),
                         then=arg, orelse=THIRLiteral(result_type=INT32,
                                                      value=0))
        validate_function(self._fn_of(THIRExprStmt(expr=sel)))

    @staticmethod
    def _comp_over(first_source: THIRExpr, *, inner_source=None,
                   range_first: bool = False) -> THIRComprehensionBlock:
        """`[i for _ in <first_source> (for i in <inner_source>)]`, the first
        loop evaluating its source in the enclosing position."""
        body: tuple = (THIRCompInsert(
            kind="list", element=THIRLiteral(result_type=INT32, value=0)),)
        if inner_source is not None:
            body = (THIRForEach(var="i", elem_type=INT32,
                                iterable=inner_source, body=body),)
        if range_first:
            first = THIRForRange(var="k", elem_type=INT32, stop=first_source,
                                 stop_is_literal=False, body=body,
                                 source_in_enclosing=True)
        else:
            first = THIRForEach(var="k", elem_type=INT32,
                                iterable=first_source, body=body,
                                source_in_enclosing=True)
        return THIRComprehensionBlock(
            result_type=INT32, kind="list",
            container_cpp="std::vector<int32_t>", body=(first,))

    @classmethod
    def _call_with_unaudited_temp(cls) -> THIRCall:
        call = cls._call_with_temp()
        return dataclasses.replace(call, args=(dataclasses.replace(
            call.args[0], movable=None),))

    @staticmethod
    def _fn_of(*stmts) -> THIRFunction:
        return THIRFunction(name="w", params=(), return_type=VoidType(),
                            body=stmts, layout=THIRFunctionLayout())

    def _in_ternary_arm(self, comp: THIRComprehensionBlock) -> THIRFunction:
        sel = THIRIfExpr(result_type=INT32,
                         cond=THIRLiteral(result_type=BOOL, value=True),
                         then=comp, orelse=comp)
        return self._fn_of(THIRExprStmt(expr=sel))

    def test_first_loop_source_temp_flushes_in_the_block(self):
        # The first source's temps flush inside the comprehension's block
        # too, so the conditional-operand rule of its position is moot.
        validate_function(self._fn_of(THIRExprStmt(
            expr=self._comp_over(self._call_with_unaudited_temp()))))
        validate_function(self._in_ternary_arm(
            self._comp_over(self._call_with_unaudited_temp())))

    def test_inner_loop_source_temp_flushes_in_the_block(self):
        # An inner loop flushes its own source temps inside the block, so the
        # conditional-operand rule of the comprehension's position is moot.
        validate_function(self._in_ternary_arm(self._comp_over(
            THIRLiteral(result_type=INT32, value=0),
            inner_source=self._call_with_unaudited_temp())))

    def test_loop_source_temps_flush_in_a_mil_cell_block(self):
        # The comprehension's block declares every loop source's temps, the
        # first's included, so a member-init cell holds none of them.
        def ctor(comp: THIRComprehensionBlock) -> THIRConstructor:
            return THIRConstructor(
                record_name="R", params=(),
                mil_inits=(THIRMilInit(field_cpp="xs", value=comp),))
        validate_constructor(ctor(self._comp_over(
            THIRLiteral(result_type=INT32, value=0),
            inner_source=self._call_with_temp())))
        for range_first in (False, True):
            validate_constructor(ctor(self._comp_over(
                self._call_with_temp(), range_first=range_first)))

    def test_range_bound_temp_flushes_before_its_capture(self):
        # Each bound's temps are declared right before its `__start_N` /
        # `__stop_N` / `__step_N` capture, for a statement loop and a
        # comprehension's inner loop alike.
        loop = THIRForRange(var="i", elem_type=INT32,
                            start=self._call_with_temp(),
                            start_is_literal=False,
                            stop=self._call_with_temp(),
                            stop_is_literal=False,
                            step=self._call_with_temp(), step_kind="variable")
        validate_function(self._fn_of(loop))
        inner = THIRComprehensionBlock(
            result_type=INT32, kind="list",
            container_cpp="std::vector<int32_t>",
            body=(THIRForRange(
                var="k", elem_type=INT32,
                stop=THIRLiteral(result_type=INT32, value=2),
                body=(dataclasses.replace(loop, body=(THIRCompInsert(
                    kind="list",
                    element=THIRLiteral(result_type=INT32, value=0)),)),),
                source_in_enclosing=True),))
        validate_function(self._fn_of(THIRExprStmt(expr=inner)))

    # --- a tuple converted element by element binds its source once
    # --- (`THIRTupleLiteral.bound`), by the literal's own lambda.

    @staticmethod
    def _held_tuple(*, elements: 'tuple[THIRExpr, ...] | None' = None,
                    bound: 'THIRExpr | None' = None) -> THIRTupleLiteral:
        pair = TupleType((INT32, INT32))
        if elements is None:
            elements = tuple(THIRSubscript(
                result_type=INT32,
                receiver=THIRTempRead(result_type=pair,
                                      read_id=BOUND_SOURCE_READ),
                index=THIRLiteral(result_type=INT32, value=i), tuple_index=i)
                for i in range(2))
        return THIRTupleLiteral(
            result_type=pair, elements=elements,
            bound=bound or THIRCall(result_type=pair, callee="mk", args=()))

    def test_held_tuple_source_runs_in_its_conditional_operand(self):
        # Bound where it stands, the source runs inside the arm it sits in.
        held = self._held_tuple()
        validate_function(self._fn_of(THIRExprStmt(expr=THIRIfExpr(
            result_type=held.result_type,
            cond=THIRLiteral(result_type=BOOL, value=True),
            then=held, orelse=held))))

    def test_held_tuple_source_in_a_mil_cell_declares_nothing(self):
        validate_constructor(THIRConstructor(
            record_name="R", params=(),
            mil_inits=(THIRMilInit(field_cpp="p", value=self._held_tuple()),)))

    def test_lambda_bound_elements_read_only_the_parameter(self):
        # The lambda is captureless: its body -- the elements -- reads its
        # parameter through element reads, conversions and moves, and
        # nothing of the enclosing scope.
        pair = TupleType((INT32, INT32))
        read = THIRSubscript(
            result_type=INT32,
            receiver=THIRTempRead(result_type=pair, read_id=BOUND_SOURCE_READ),
            index=THIRLiteral(result_type=INT32, value=0), tuple_index=0)
        validate_function(self._fn_of(THIRExprStmt(expr=self._held_tuple(
            elements=(read, read.moved())))))
        for bad, why in (
                (THIRName(result_type=INT32, name="x"), "enclosing scope"),
                (THIRLiteral(result_type=INT32, value=0), "enclosing scope"),
                (dataclasses.replace(read, receiver=THIRTempRead(
                    result_type=pair, read_id=2)), "another temp")):
            with pytest.raises(THIRValidationError, match=why):
                validate_function(self._fn_of(THIRExprStmt(
                    expr=self._held_tuple(elements=(read, bad)))))

    def test_lambda_bound_elements_hoist_nothing(self):
        # The lambda's body has no statement to declare a temp before; its
        # source does, being part of the enclosing full expression.
        temp = THIRArgTemp(result_type=INT32,
                           init=THIRLiteral(result_type=INT32, value=1),
                           cpp_type="int32_t", movable=True)
        held = self._held_tuple()
        validate_function(self._fn_of(THIRExprStmt(expr=self._held_tuple(
            bound=THIRCall(result_type=held.result_type, callee="mk",
                           args=(temp,))))))
        with pytest.raises(THIRValidationError, match="enclosing scope"):
            validate_function(self._fn_of(THIRExprStmt(
                expr=self._held_tuple(elements=(temp, temp)))))

    def test_unpack_walks_its_holder(self):
        # The source an unpack holds once (`holder`) is walked like any
        # expression: a malformed conversion there raises.
        pair = TupleType((INT32, INT32))
        bad = THIRFormConvert(result_type=INT32,
                              value=THIRLiteral(result_type=INT32, value=1,
                                                form=Form.STORAGE),
                              form=Form.STORAGE)

        def unpack(elem: THIRExpr) -> THIRTupleUnpack:
            return THIRTupleUnpack(
                source="", targets=(), target_cpps=(), per_target=True,
                holder=THIRTupleLiteral(result_type=pair,
                                        elements=(elem, elem)),
                holder_read=1)
        validate_function(self._fn_of(unpack(THIRLiteral(
            result_type=INT32, value=1))))
        with pytest.raises(THIRValidationError, match="no-op form convert"):
            validate_function(self._fn_of(unpack(bad)))

    def test_borrow_return_of_value_type_raises(self):
        bad = THIRReturn(value=THIRLiteral(result_type=INT32, value=1,
                                           form=Form.BORROW))
        fn = THIRFunction(name="t", params=(), return_type=INT32,
                          body=(bad,), layout=THIRFunctionLayout())
        with pytest.raises(THIRValidationError, match="BORROW return"):
            validate_function(fn)


class TestNodeStructuralRules:
    """Per-node invariants the validator holds over hand-built THIR: no
    lowering builds these shapes, so a case cannot reach them."""

    def _fn(self, node) -> THIRFunction:
        return THIRFunction(
            name="w", params=(), return_type=VoidType(),
            body=(THIRReturn(value=node),), layout=THIRFunctionLayout())

    def _self(self, deref: bool) -> THIRSelf:
        return THIRSelf(result_type=INT32, form=Form.BORROW, deref=deref,
                        pointer=True)

    def test_arrow_field_over_bare_receiver_passes(self):
        validate_function(self._fn(THIRFieldAccess(
            result_type=INT32, receiver=self._self(False),
            field_cpp="n", is_arrow=True)))

    def test_arrow_field_over_dereferenced_receiver_fails(self):
        # `(*this)->x` is not valid C++: the member reached through the
        # pointer must take the raw receiver.
        with pytest.raises(THIRValidationError, match="arrow member access"):
            validate_function(self._fn(THIRFieldAccess(
                result_type=INT32, receiver=self._self(True),
                field_cpp="n", is_arrow=True)))

    def test_arrow_method_over_dereferenced_receiver_fails(self):
        with pytest.raises(THIRValidationError, match="arrow member access"):
            validate_function(self._fn(THIRMethodCall(
                result_type=INT32, receiver=self._self(True),
                method_cpp="m", args=(), is_arrow=True)))

    @staticmethod
    def _chain(head: dict, link: dict) -> THIRFunction:
        # Both links unlocated, so `if_chain` flattens the inner one.
        cond = THIRLiteral(result_type=BOOL, value=True)
        inner = THIRIf(condition=cond, then_body=(), **link)
        outer = THIRIf(condition=cond, then_body=(), else_body=(inner,),
                       **head)
        return THIRFunction(name="w", params=(), return_type=VoidType(),
                            body=(outer,), layout=THIRFunctionLayout())

    def test_predecl_on_the_chain_head_passes(self):
        validate_function(self._chain({"hoist_decls": (HoistDecl("r", "int32_t"),)}, {}))

    def test_predecl_on_an_elif_link_fails(self):
        # The emitter prints only the head's predecls; a flattened link has
        # no block of its own to hold one.
        with pytest.raises(THIRValidationError, match="elif link carries"):
            validate_function(
                self._chain({}, {"hoist_decls": (HoistDecl("r", "int32_t"),)}))

    def test_template_args_with_native_callee_fails(self):
        # A native or cpp_template callee spells its own template arguments.
        bad = THIRCall(result_type=VoidType(), callee="f", args=(),
                       native_name="tpy::f", template_args_cpp=("int32_t",))
        fn = THIRFunction(name="f", params=(), return_type=VoidType(),
                          body=(THIRExprStmt(expr=bad),),
                          layout=THIRFunctionLayout())
        with pytest.raises(THIRValidationError, match="template_args_cpp"):
            validate_function(fn)

    @staticmethod
    def _union_test(subject: THIRExpr) -> THIRIsinstance:
        u = UnionType((INT32, CHAR))
        fact = THIRUnionTest(source="u", layout=THIRUnionLayout(
            type=u, elements=u.members, borrow=False), alternatives=(0,))
        return THIRIsinstance(result_type=BOOL, subject=subject,
                              member_cpps=("int32_t",), union_test=fact)

    def test_union_test_over_its_source_passes(self):
        validate_function(self._fn(self._union_test(
            THIRName(result_type=UnionType((INT32, CHAR)), name="u"))))

    def test_union_test_over_another_name_fails(self):
        # The fact selects in `u`'s slot; a test over `v` would test a
        # value the branch facts never see.
        with pytest.raises(THIRValidationError,
                           match="union test subject is not its fact's source"):
            validate_function(self._fn(self._union_test(
                THIRName(result_type=UnionType((INT32, CHAR)), name="v"))))

    def test_union_test_over_a_non_name_fails(self):
        with pytest.raises(THIRValidationError,
                           match="union test subject is not its fact's source"):
            validate_function(self._fn(self._union_test(
                THIRLiteral(result_type=INT32, value=1))))

    @staticmethod
    def _poly_test(members: tuple[str, ...]) -> THIRDynIsinstanceMulti:
        return THIRDynIsinstanceMulti(
            result_type=BOOL, member_cpps=members,
            subject=THIRName(result_type=NominalType("P"), name="p"))

    def test_poly_test_over_its_members_passes(self):
        validate_function(self._fn(self._poly_test(("const C",))))

    def test_poly_test_without_members_fails(self):
        with pytest.raises(THIRValidationError,
                           match="polymorphic isinstance needs a subject"):
            validate_function(self._fn(self._poly_test(())))

    @staticmethod
    def _eval_then(init, value) -> THIRHold:
        return THIRHold(result_type=BOOL, init=init, body=value)

    def test_eval_then_for_effect_passes(self):
        validate_function(self._fn(self._eval_then(
            THIRLiteral(result_type=INT32, value=1),
            THIRLiteral(result_type=BOOL, value=True))))

    def test_eval_then_without_operand_fails(self):
        with pytest.raises(THIRValidationError,
                           match="a hold needs an operand and a body"):
            validate_function(self._fn(self._eval_then(
                None, THIRLiteral(result_type=BOOL, value=True))))

    def test_eval_then_without_value_fails(self):
        with pytest.raises(THIRValidationError,
                           match="a hold needs an operand and a body"):
            validate_function(self._fn(self._eval_then(
                THIRLiteral(result_type=INT32, value=1), None)))

    @staticmethod
    def _hold(init, body, form=Form.VALUE) -> THIRHold:
        return THIRHold(result_type=BOOL, init=init, body=body, read_id=7,
                        stem="__h", form=form)

    def test_hold_read_in_its_body_passes(self):
        validate_function(self._fn(self._hold(
            THIRLiteral(result_type=INT32, value=1),
            THIRTempRead(result_type=BOOL, read_id=7))))

    def test_hold_borrowing_result_fails(self):
        with pytest.raises(THIRValidationError,
                           match="a hold's result borrows its binding"):
            validate_function(self._fn(self._hold(
                THIRLiteral(result_type=INT32, value=1),
                THIRTempRead(result_type=BOOL, read_id=7),
                form=Form.BORROW)))

    def test_hold_read_escaping_into_a_sibling_fails(self):
        # `hold(x) && read(x)`: the right operand reads a binding whose
        # braces closed with the left one.
        read = THIRTempRead(result_type=BOOL, read_id=7)
        with pytest.raises(THIRValidationError,
                           match="a hold's read escapes its body"):
            validate_function(self._fn(THIRBinOp(
                result_type=BOOL,
                left=self._hold(THIRLiteral(result_type=INT32, value=1),
                                read),
                op="&&", right=read, resolved=None)))

    def _escaping_hold(self) -> THIRBinOp:
        read = THIRTempRead(result_type=BOOL, read_id=7)
        return THIRBinOp(
            result_type=BOOL,
            left=self._hold(THIRLiteral(result_type=INT32, value=1), read),
            op="&&", right=read, resolved=None)

    @pytest.mark.parametrize("role", [LeafRole.COND, LeafRole.YIELD_VALUE])
    def test_hold_read_escaping_in_a_resumable_leaf_fails(self, role):
        with pytest.raises(THIRValidationError,
                           match="a hold's read escapes its body"):
            validate_resumable_leaves("f", _at(role, self._escaping_hold()))

    def test_hold_read_escaping_in_a_loop_step_fails(self):
        # The loop step's leaf is a `THIRLent` holder around its expression.
        with pytest.raises(THIRValidationError,
                           match="a hold's read escapes its body"):
            validate_resumable_leaves("f", _at(
                LeafRole.LOOP_STEP,
                THIRLent(read_id=5, lent=self._escaping_hold())))

    def test_hold_read_escaping_in_an_ordinary_loop_step_fails(self):
        # The hoisted step of a plain (non-resumable) loop is a `THIRLent`
        # field, which `iter_children` does not yield.
        loop = THIRForEach(
            var="i", elem_type=INT32,
            iterable=THIRLiteral(result_type=INT32, value=0), body=(),
            hoisted_step=THIRLent(read_id=5, lent=self._escaping_hold()))
        with pytest.raises(THIRValidationError,
                           match="a hold's read escapes its body"):
            validate_function(THIRFunction(
                name="w", params=(), return_type=VoidType(), body=(loop,),
                layout=THIRFunctionLayout()))

    def test_hold_read_escaping_in_a_one_shot_block_fails(self):
        with pytest.raises(THIRValidationError,
                           match="a hold's read escapes its body"):
            validate_stmts("f", iter([THIRExprStmt(
                expr=self._escaping_hold())]))

    def test_flattened_hold_reads_its_outer_binding_passes(self):
        # A hold that is another's body shares its braces and runs right
        # after it: its operand and body see the outer binding.
        inner = THIRHold(result_type=BOOL,
                         init=THIRTempRead(result_type=INT32, read_id=7),
                         body=THIRBinOp(
                             result_type=BOOL,
                             left=THIRTempRead(result_type=BOOL, read_id=7),
                             op="&&",
                             right=THIRTempRead(result_type=BOOL, read_id=8),
                             resolved=None),
                         read_id=8, stem="__g")
        validate_function(self._fn(self._hold(
            THIRLiteral(result_type=INT32, value=1), inner)))

    def test_guarded_hold_keeps_its_own_braces_passes(self):
        # A hold under a short-circuit operand is not flattened: it reads
        # the enclosing binding, and nothing outside reads its own.
        guarded = THIRHold(result_type=BOOL,
                           init=THIRTempRead(result_type=INT32, read_id=7),
                           body=THIRTempRead(result_type=BOOL, read_id=8),
                           read_id=8, stem="__g")
        validate_function(self._fn(self._hold(
            THIRLiteral(result_type=INT32, value=1),
            THIRBinOp(result_type=BOOL,
                      left=THIRTempRead(result_type=BOOL, read_id=7),
                      op="&&", right=guarded, resolved=None))))

    def test_outer_operand_reading_an_inner_binding_fails(self):
        inner = self._hold(THIRLiteral(result_type=INT32, value=2),
                           THIRTempRead(result_type=BOOL, read_id=7))
        with pytest.raises(THIRValidationError,
                           match="a hold's read escapes its body"):
            validate_function(self._fn(THIRHold(
                result_type=BOOL,
                init=THIRTempRead(result_type=INT32, read_id=7),
                body=inner, read_id=9, stem="__o")))

    def test_hold_operand_reading_its_binding_fails(self):
        with pytest.raises(THIRValidationError,
                           match="a hold's operand reads its own binding"):
            validate_function(self._fn(self._hold(
                THIRTempRead(result_type=INT32, read_id=7),
                THIRLiteral(result_type=BOOL, value=True))))


class TestDecidedBranch:
    """A branch whose test sema decided keeps its test and an EMPTY arm on
    the ruled-out side: the emitter renders the test for its effects and
    the live arm alone, so a statement left there would be dropped."""

    @staticmethod
    def _stmt():
        return THIRExprStmt(expr=THIRCall(result_type=INT32, callee="f", args=()))

    @staticmethod
    def _cond():
        return THIRCall(result_type=BOOL, callee="g", args=())

    @pytest.mark.parametrize("decided", [True, False])
    def test_if_with_empty_dead_arm_passes(self, decided):
        live = (self._stmt(),)
        validate_stmts("f", (THIRIf(
            condition=self._cond(), decided=decided,
            then_body=live if decided else (),
            else_body=() if decided else live),))

    @pytest.mark.parametrize("decided", [True, False])
    def test_if_keeping_its_dead_arm_raises(self, decided):
        with pytest.raises(THIRValidationError, match="ruled-out arm"):
            validate_stmts("f", (THIRIf(
                condition=self._cond(), decided=decided,
                then_body=(self._stmt(),), else_body=(self._stmt(),)),))

    @pytest.mark.parametrize("decided", [True, False])
    def test_while_with_empty_dead_arm_passes(self, decided):
        live = (self._stmt(),)
        validate_stmts("f", (THIRWhile(
            condition=self._cond(), decided=decided,
            body=live if decided else (),
            orelse=() if decided else live),))

    @pytest.mark.parametrize("decided", [True, False])
    def test_while_keeping_its_dead_arm_raises(self, decided):
        with pytest.raises(THIRValidationError, match="ruled-out arm"):
            validate_stmts("f", (THIRWhile(
                condition=self._cond(), decided=decided,
                body=(self._stmt(),), orelse=(self._stmt(),)),))

    def _match(self, body):
        entry = THIRMatchArmEntry(body=body, guard=self._cond(), decided=False)
        return THIRMatch(strategy="if_elif_guarded",
                         arms=(THIRMatchArm(entries=(entry,)),))

    def test_match_guard_decided_false_with_empty_arm_passes(self):
        validate_stmts("f", (self._match(()),))

    def test_match_guard_decided_false_keeping_its_arm_raises(self):
        with pytest.raises(THIRValidationError, match="ruled-out arm"):
            validate_stmts("f", (self._match((self._stmt(),)),))


def test_wrapper_element_needs_its_landed_member() -> None:
    # An element built into a recursive alias's wrapper carries the member
    # sema landed it in; a bare scalar element with none fails, the same
    # element converted to its member passes.
    alias = AliasRef("U")
    bare = THIRLiteral(result_type=INT32, value=5, form=Form.VALUE)
    lit = THIRContainerLiteral(result_type=make_list(alias), elements=(bare,))
    with pytest.raises(THIRValidationError, match="carries no landed member"):
        _validate._check_landed_elements("f", lit)
    landed = THIRCoerce(result_type=alias, expr=bare,
                        coercion_name="union_member", member=INT64,
                        form=Form.VALUE)
    _validate._check_landed_elements(
        "f", dataclasses.replace(lit, elements=(landed,)))


class TestHeldArgumentKeepPlan:
    """What an argument temp holds is the keep plan's: a temporary inside
    it is one the plan left to its full expression, and the held value is
    neither that temporary's address nor a borrow out of a construction
    built inside it."""

    _REC = NominalType("Src")

    @staticmethod
    def _stmt(temp):
        return (THIRExprStmt(expr=THIRCall(result_type=INT32, callee="f",
                                           args=(temp,))),)

    def _inline(self, **kw):
        return THIRInlineTemp(result_type=INT32,
                              value=THIRLiteral(result_type=INT32, value=1),
                              cpp_type="int32_t", **kw)

    def _held(self, init, form=Form.VALUE):
        return THIRArgTemp(result_type=INT32, init=init, cpp_type="int32_t",
                           movable=True, form=form)

    def test_full_expression_temp_inside_passes(self):
        init = THIRCall(result_type=INT32, callee="g",
                        args=(self._inline(
                            lifetime=SeatLifetime.FULL_EXPRESSION),))
        validate_stmts("f", self._stmt(self._held(init)))

    def test_unplanned_temp_inside_raises(self):
        init = THIRCall(result_type=INT32, callee="g",
                        args=(self._inline(),))
        with pytest.raises(THIRValidationError, match="keep plan"):
            validate_stmts("f", self._stmt(self._held(init)))

    def test_address_of_a_full_expression_temp_raises(self):
        init = self._inline(lifetime=SeatLifetime.FULL_EXPRESSION,
                            addr_of=True)
        with pytest.raises(THIRValidationError, match="address of"):
            validate_stmts("f", self._stmt(self._held(init)))

    def test_borrow_out_of_a_construction_raises(self):
        ctor = THIRCtorCall(result_type=self._REC, type_cpp="Src", args=(),
                            form=Form.STORAGE)
        field = THIRFieldAccess(result_type=INT32, receiver=ctor,
                                field_cpp="n", form=Form.BORROW)
        with pytest.raises(THIRValidationError, match="fresh object"):
            validate_stmts("f", self._stmt(self._held(field, Form.BORROW)))

    def test_value_read_of_a_construction_passes(self):
        ctor = THIRCtorCall(result_type=self._REC, type_cpp="Src", args=(),
                            form=Form.STORAGE)
        field = THIRFieldAccess(result_type=INT32, receiver=ctor,
                                field_cpp="n", form=Form.VALUE)
        validate_stmts("f", self._stmt(self._held(field)))

    def test_frame_planned_temp_hoisted_raises(self):
        temp = dataclasses.replace(
            self._held(THIRLiteral(result_type=INT32, value=1)),
            lifetime=SeatLifetime.FRAME)
        with pytest.raises(THIRValidationError, match="keeps on the frame"):
            validate_stmts("f", self._stmt(temp))

    def test_frame_holder_for_unplanned_lifetime_raises(self):
        holder = THIRFrameHolder(HolderRole.HEAD_ARG, "__head_arg_0",
                                 "int32_t")
        temp = dataclasses.replace(
            self._held(THIRLiteral(result_type=INT32, value=1)),
            lifetime=SeatLifetime.STATEMENT, frame_holder=holder)
        with pytest.raises(THIRValidationError, match="does not keep on"):
            validate_stmts("f", self._stmt(temp))

    def test_borrow_out_of_a_fresh_call_result_raises(self):
        call = THIRCall(result_type=self._REC, callee="mk", args=(),
                        form=Form.STORAGE)
        field = THIRFieldAccess(result_type=INT32, receiver=call,
                                field_cpp="n", form=Form.BORROW)
        with pytest.raises(THIRValidationError, match="fresh object"):
            validate_stmts("f", self._stmt(self._held(field, Form.BORROW)))

    def test_held_operand_borrow_out_of_a_leaving_fresh_call_passes(self):
        # A held operand is master's `auto&& t = X;`: a fresh object the
        # operand rule leaves inline because its value may leave the
        # function dangles as on master, for MIR to warn.
        unwrap = THIRErrorReturnUnwrap(
            result_type=INT32,
            call=THIRCall(result_type=INT32, callee="er", args=()))
        call = THIRCall(result_type=self._REC, callee="mk", args=(unwrap,),
                        form=Form.STORAGE)
        field = THIRFieldAccess(result_type=INT32, receiver=call,
                                field_cpp="n", form=Form.BORROW)
        temp = dataclasses.replace(self._held(field, Form.BORROW), held=True)
        validate_stmts("f", self._stmt(temp))

    def test_held_operand_borrow_out_of_a_fresh_call_raises(self):
        # The operand rule seats every fresh object that cannot leave the
        # function: one left inline is a malformed tree.
        call = THIRCall(result_type=self._REC, callee="mk", args=(),
                        form=Form.STORAGE)
        field = THIRFieldAccess(result_type=INT32, receiver=call,
                                field_cpp="n", form=Form.BORROW)
        temp = dataclasses.replace(self._held(field, Form.BORROW), held=True)
        with pytest.raises(THIRValidationError, match="fresh object"):
            validate_stmts("f", self._stmt(temp))


class TestUnionConvertRules:
    """The union form conversion's rules over a real lowering: (1) no
    union-typed `THIRFormConvert` but a recursive alias's wrapper, (2) each
    step against its member's form at the two holders the node records,
    (3) the recorded source form against what the operand's binding holds,
    and the slot lift a pointer-variant local takes of its `__slot_N`."""

    _SRC = (_PTR_RECORDS
            + "def rd(u: readonly[A | B]) -> int32:\n    return 0\n"
            + "def bump(u: A | B) -> None:\n    pass\n"
            + "def wf(h: H, p: A | B) -> int32:\n"
            + "    x = h.u\n"
            + "    bump(p)\n"
            + "    rd(p)\n"
            + "    v: A | B = A(1)\n"
            + "    v = B(2)\n"
            + "    return rd(v)\n")

    @staticmethod
    def _all(fn: THIRFunction):
        stack = list(fn.body)
        while stack:
            n = stack.pop(0)
            yield n
            stack.extend(iter_children(n))

    def _lowered(self):
        compiler, modules = _compile(self._SRC)
        entry = _entry(modules)
        func = next(f for f, _ in iter_module_callables(entry.ast, entry.analyzer)
                    if f.name == "wf")
        return compiler, entry, func

    def _check(self, compiler, node, match: 'str | None') -> None:
        stmt = node if isinstance(node, THIRStmt) else THIRExprStmt(expr=node)
        with activate_compiler(compiler):
            if match is None:
                validate_stmts("wf", (stmt,))
            else:
                with pytest.raises(THIRValidationError, match=match):
                    validate_stmts("wf", (stmt,))

    def _nodes(self):
        compiler, entry, func = self._lowered()
        with activate_compiler(compiler):
            fn = lower_function(func, entry.analyzer)
        converts = [n for n in self._all(fn) if isinstance(n, THIRUnionConvert)]
        ref = next(n for n in converts if UnionStep.REF in n.steps
                   and isinstance(n.value, THIRFieldAccess))
        passed = next(n for n in converts if n.steps
                      and all(s is UnionStep.PASS for s in n.steps))
        decl = next(n for n in self._all(fn) if isinstance(n, THIRPtrLocalDecl)
                    and n.slot_lift is not None)
        return compiler, ref, passed, decl

    def test_lowered_conversions_pass(self):
        compiler, ref, passed, decl = self._nodes()
        for node in (ref, passed, decl):
            self._check(compiler, node, None)

    def test_union_form_convert_fails(self):
        compiler, ref, _, _ = self._nodes()
        bad = THIRFormConvert(result_type=ref.result_type, value=ref.value,
                              form=Form.BORROW)
        self._check(compiler, bad, "outside THIRUnionConvert")

    def test_wrapper_form_convert_is_not_a_union_conversion(self):
        compiler, modules = _compile(
            "from tpy import int32\n"
            "type Tree = None | int32 | list[Tree]\n"
            "def f(t: Tree) -> None:\n    pass\n")
        entry = _entry(modules)
        func = next(f for f, _ in iter_module_callables(entry.ast, entry.analyzer)
                    if f.name == "f")
        with activate_compiler(compiler):
            wrapper = unwrap_readonly(unwrap_ref_type(
                lower_function(func, entry.analyzer).params[0].type))
            assert wrapper.needs_wrapper()
        node = THIRFormConvert(result_type=wrapper,
                               value=THIRName(result_type=wrapper, name="t",
                                              form=Form.STORAGE),
                               form=Form.BORROW)
        with activate_compiler(compiler):
            try:
                validate_stmts("f", (THIRExprStmt(expr=node),))
            except THIRValidationError as e:
                assert "outside THIRUnionConvert" not in str(e)

    def test_step_against_member_form_fails(self):
        compiler, ref, passed, _ = self._nodes()
        self._check(compiler, dataclasses.replace(
            ref, steps=(UnionStep.DEREF,) * len(ref.steps)), "a deref step")
        self._check(compiler, dataclasses.replace(
            passed, steps=(UnionStep.REF,) * len(passed.steps)), "a ref step")

    def test_step_count_fails(self):
        compiler, ref, _, _ = self._nodes()
        self._check(compiler, dataclasses.replace(ref, steps=ref.steps[:1]),
                    "1 union steps")

    def test_holder_against_operand_union_fails(self):
        # `h.u` holds `A | B`: a plan over a wider holder passes its own
        # step checks but spells steps the operand does not have.
        compiler, ref, _, _ = self._nodes()
        bad = dataclasses.replace(
            ref, holder=UnionType((NONE, *ref.holder.members)),
            steps=(UnionStep.PASS, *ref.steps))
        self._check(compiler, bad, "of an operand holding")

    def test_source_form_against_binding_fails(self):
        # `p` is bound to the pointer variant: a plan over its storage
        # form disagrees with the binding, though its steps agree with the
        # form it records.
        compiler, _, passed, _ = self._nodes()
        bad = dataclasses.replace(passed, source_form=Form.STORAGE,
                                  steps=(UnionStep.REF,) * len(passed.steps))
        self._check(compiler, bad, "operand that holds the pointer variant")

    def test_source_form_against_field_storage_fails(self):
        # `h.u` reads the field's own storage: a plan recording it as the
        # pointer variant fails, though its steps agree with that form.
        compiler, ref, _, _ = self._nodes()
        bad = dataclasses.replace(ref, source_form=Form.BORROW,
                                  steps=(UnionStep.PASS,) * len(ref.steps))
        self._check(compiler, bad, "operand that holds the storage")

    def test_identity_conversion_fails(self):
        # `rd(p)` hands the mutable pointer variant to the read one: the same
        # plan to the mutable variant changes neither a form nor a const.
        compiler, _, passed, _ = self._nodes()
        assert passed.is_const
        self._check(compiler, dataclasses.replace(passed, is_const=False),
                    "converts nothing")

    def _stamped_ref(self):
        """The `x = h.u` field borrow of a mutable `h`, stamped as a sink
        reading it would stamp it, under the context the lowering ran
        with."""
        # The write keeps `h` mutable, so the borrow is the mutable one.
        self._SRC = type(self)._SRC.replace("    x = h.u",
                                            "    h.n += 1\n    x = h.u")
        compiler, entry, func = self._lowered()
        seen: list = []
        orig = _lower_expressions.stamp_source

        def capture(e, node, lc, *args, **kwargs):
            if not seen:
                seen.append(lc)
            return orig(e, node, lc, *args, **kwargs)
        with activate_compiler(compiler), mock.patch.object(
                _lower_expressions, "stamp_source", capture):
            fn = lower_function(func, entry.analyzer)
            ref = next(n for n in self._all(fn)
                       if isinstance(n, THIRUnionConvert)
                       and isinstance(n.value, THIRFieldAccess))
            ref = _lower_expressions.stamped(ref, seen[0])
        return compiler, entry, ref

    def test_field_borrow_is_held_borrowed(self):
        # A copy-free conversion of a field's storage is the pointer
        # variant into it: a read borrow of it plans and validates.
        compiler, entry, ref = self._stamped_ref()
        assert not ref.is_const
        assert ref.source.held is Held.BORROWED
        assert ref.source.union_borrowed
        with activate_compiler(compiler):
            plan = convert(ref, local_slot(
                ref.result_type, BindingForm.POINTER_UNION, entry.analyzer,
                const=True), entry.analyzer)
        assert not isinstance(plan, Refuse)
        read = THIRUnionConvert(
            result_type=ref.result_type, value=ref,
            steps=(UnionStep.PASS,) * len(ref.steps), holder=ref.holder,
            source_form=Form.BORROW, form=Form.BORROW, is_const=True)
        self._check(compiler, read, None)

    def test_const_pass_over_const_conversion_fails(self):
        # `rd(p)`'s read borrow passed to the read borrow again: the inner
        # conversion's pointees are const already.
        compiler, _, passed, _ = self._nodes()
        self._check(compiler, dataclasses.replace(passed, value=passed),
                    "converts nothing")

    def test_relift_write_requires_emplaced_slot(self):
        # `v = B(2)` emplaces the union storage and re-lifts it; neither
        # half without the other.
        compiler, entry, func = self._lowered()
        with activate_compiler(compiler):
            fn = lower_function(func, entry.analyzer)
        w = next(n for n in self._all(fn) if isinstance(n, THIRAssign)
                 and n.relift is SlotLift.VARIANT)
        self._check(compiler, w, None)
        self._check(compiler, dataclasses.replace(w, fill=WriteFill.WRITE),
                    "filling its slot")
        self._check(compiler, dataclasses.replace(
            w, relift=SlotLift.ADDRESS, slot_lift=None), "re-lifting by")

    def test_slot_lift_rules(self):
        compiler, _, _, decl = self._nodes()
        lift = decl.slot_lift
        self._check(compiler, dataclasses.replace(decl, slot_lift=None),
                    "without its slot lift")
        self._check(compiler, dataclasses.replace(decl, val_cpp=None),
                    "lifting a slot it does not spell")
        self._check(compiler, dataclasses.replace(
            decl, slot_lift=dataclasses.replace(
                lift, steps=(UnionStep.PASS,) * len(lift.steps))),
            "a pass step")
        other = UnionType(tuple(reversed(lift.target.members)))
        self._check(compiler, dataclasses.replace(
            decl, slot_lift=dataclasses.replace(lift, target=other)),
            "for a local declared")

    def test_relift_write_carries_slot_lift_iff_variant(self):
        # `v = B(2)` re-lifts the whole union: its lift and its relift
        # cannot disagree in either direction.
        compiler, entry, func = self._lowered()
        with activate_compiler(compiler):
            fn = lower_function(func, entry.analyzer)
        w = next(n for n in self._all(fn) if isinstance(n, THIRAssign)
                 and n.relift is SlotLift.VARIANT)
        self._check(compiler, w, None)
        self._check(compiler, dataclasses.replace(w, slot_lift=None),
                    "without its slot lift")
        self._check(compiler, dataclasses.replace(
            w, relift=SlotLift.ADDRESS), "carrying a slot lift")
        self._check(compiler, dataclasses.replace(w, slot_cpp=None),
                    "lifting a slot it does not spell")

    def test_slot_lift_check_is_render_scope_independent(self):
        # The slot lift is checked by type identity: the same lowered
        # local passes inside and outside a qualifying render scope, and
        # its target fails against another union in both.
        compiler, _, _, decl = self._nodes()
        compiler.render_env = dataclasses.replace(
            compiler.render_env, local_qualified_cpp_names={
                "__main__.A": "::tpyapp::main::A",
                "__main__.B": "::tpyapp::main::B"})
        other = UnionType(tuple(reversed(decl.slot_lift.target.members)))
        bad = dataclasses.replace(decl, slot_lift=dataclasses.replace(
            decl.slot_lift, target=other))
        self._check(compiler, decl, None)
        self._check(compiler, bad, "for a local declared")
        with qualify_shadowed_nominals():
            self._check(compiler, decl, None)
            self._check(compiler, bad, "for a local declared")

    def test_non_union_operand_fails(self):
        # A plain `A` operand under the plan of `h.u`'s `A | B`.
        compiler, ref, _, _ = self._nodes()
        a = ref.holder.members[0]
        bad = dataclasses.replace(ref, value=THIRName(
            result_type=a, name="a", form=Form.STORAGE))
        self._check(compiler, bad, "of an operand of type")

    def test_union_step_table_is_shared(self):
        # The planner and the validator read one table: every step the
        # planner may pick for a form pair is one the validator allows.
        assert UnionStep.between(True, True) == (UnionStep.PASS,)
        assert UnionStep.between(False, True) == (UnionStep.REF,)
        assert UnionStep.between(True, False) == (UnionStep.DEREF,
                                                  UnionStep.TAKE)
        assert UnionStep.between(False, False) == ()
        # A monostate passes at every pair of holder forms.
        u = UnionType((NONE, INT32))
        for sb in (False, True):
            for tb in (False, True):
                assert UnionStep.for_member(NONE, u, u, source_borrow=sb,
                                            target_borrow=tb) == (
                    UnionStep.PASS,)

    def test_slot_lift_const_against_binding_fails(self):
        compiler, _, _, decl = self._nodes()
        assert decl.binding is not None and not decl.binding.const
        self._check(compiler, dataclasses.replace(
            decl, slot_lift=dataclasses.replace(decl.slot_lift,
                                                is_const=True)),
            "a const slot lift for a mutable local")
