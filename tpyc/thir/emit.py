"""THIR -> C++ emission for function bodies.

`emit_thir_body` writes a function body's C++ from THIR alone -- no
SemanticAnalyzer, no CodeGenContext. It reuses the existing analyzer-free leaf
helpers (`escape_cpp_name`, `expand_cpp_template`, `TpyType.to_cpp`), and its
output is pinned by the committed `expected/` snapshots.

Source comments are not this module's concern: the codegen printer echoes
each definition's Python source above the C++ signature, so no statement
inside a body carries a comment.
"""

from __future__ import annotations

import io
from contextlib import contextmanager
from dataclasses import (dataclass, field, fields as dc_fields, is_dataclass,
                         replace)
from typing import (Callable, ContextManager, Iterator, Mapping,
                    TextIO)

from ..temp_schedule import TempQueue
from ..parse.nodes import NoneUseKind, ResultForm, TryTier
from ..codegen_cpp.numeric_literals import render_float_literal_value
from ..codegen_cpp.context import (
    INDENT, CondRegion, typed_init_expression,
    any_isinstance_check, cpp_bytes_literal_owned, cpp_bytes_literal_span,
    cpp_string_literal_expr, escape_cpp_char, escape_cpp_name,
    escape_cpp_string, expand_cpp_template, loop_var_binding,
    owned_storage_binding,
    qualify_native_name,
)
from ..codegen_cpp import emit_prims
from ..cpp_names import incoming_param_name
from ..codegen_cpp.forms import LocalBinding, LoopBinding, is_plain_nonvalue
from ..type_def_registry import (
    has_view_param_form,
    is_array, is_big_int_type, is_bytes_type, is_dict,
    is_list,
    is_set, is_str_type, is_string_type, view_owned_copy_init, view_to_owned_conv,
)
from ..typesys import (NoneType, none_of_cpp, open_type_param, opt_has_value_cpp, borrow_like_cpp, call_spelling, generic_opt_trait_cpp, qualify_shadowed_nominals, pointer_trait_cpp, substitute_cpp_ret, OptionalType, TpyType, TupleType,
                       TypeParamRef, UnionType, VoidType, is_void_like_type,
                       unwrap_qualifiers, view_family_for_type)
from .source import BindingRepr, TraitAbi
from .emit_signature import ClosureSpelling, lambda_signature_cpp, nested_signature_cpp
from .frame import LeafRole
from .nodes import (binding_cpp_name, deref_hops_cpp, WriteFill, SlotLift, UnionStep, THIRUnionSlotLift, THIRRebindSlot, THIRStoragePlacement, Form, PrintForm,
    PtrSlotKind, TruthinessMode, THIRArgTemp, THIRTempRead, THIRInlineTemp, BOUND_SOURCE_READ,
    THIRLent, THIRAssert, THIRAssign, THIRBinOp,
    THIRDynCast, THIRHold,
    THIRBreak, THIRBytesLiteral, THIRCall, THIRCharLiteral, THIRWalrus,
    THIRArrayComprehension, THIRComprehensionBlock, THIRCompInsert,
    THIRGenExpr, THIRClassConstant, THIRCoerce, THIRConstructor,
    THIRContainerLiteral, THIRListRepeat, THIRContinue, THIRCloseLocal,
    THIRDelVar, THIRDelItem, THIRCtorCall, THIRConceptTest, THIREnumMember,
    THIREnumWrap, THIRErrorReturnBind, THIRErrorReturnDiscard,
    THIRErrorReturnUnwrap, THIRExpr, THIRExprStmt, THIRFieldAccess,
    THIRConsumingIter, THIRCopy, THIRForEach, THIRNode, THIRForIterProto,
    THIRForRange, THIRFormConvert, THIRUnionConvert, THIRFString, THIRFunction, THIRIf,
    THIRIdentity, THIRIfExpr, THIRIsNone, THIRSlotEmplace, THIRValueSelect,
    THIRRootSlot,
    THIRMembership, THIRStrMembership, THIRTupleMembership, THIRIsinstance,
    THIRAnyIsinstance, THIRDynIsinstance, THIRDynIsinstanceMulti,
    THIRDefaultConstruct, THIRLiteral, THIRMatch, THIRMatchArmEntry,
    THIRMatchBinding, THIRLambda, THIRMethodCall, THIRModuleVar, THIRDecayCopy,
    THIRNoneCheck, THIRMove, THIRName, THIRDynNarrowAlias, THIRNarrowAlias,
    THIRAnyNarrowAlias, THIRNestedDef, THIRNestedSignature, THIRNarrowedRead, THIRFrameNestedDef,
    THIRImportInit, THIRNoOpStmt,
    THIROptionalPtrArg, THIRParamCopy, ParamCopyKind, declares_error,
    THIRPrint, THIRPrintChain, THIRPrintArg, THIRPtrLocalDecl,
    THIRPtrLocalRebind, THIRRaise, THIRResumableReturn, THIRReturn,
    THIRFinallyDeferredReturn, DeferredPartKind, THIRStmtSeq, THIRSetItem,
    THIRSelf, THIRSliceAssign, THIRStmt,
    THIRCoroHandleMove, THIRFrameSlotWrite, THIRStrAppend, THIRStrLiteral,
    THIRStrSlice, THIRSubscript, THIRBoundCall, THIRTry, THIRRecordCopy,
    THIRBorrowTupleLiteral, THIRTupleLiteral, THIRTupleUnpack, TupleElemBind,
    THIRTruthy, THIROptViewArg, THIROwnOptRebuild, THIRUnaryNot,
    THIRUnaryArith, THIRUnionArgLift, THIRVarDecl, THIRVarargArray, THIRVarargPack,
    THIRWhile,
    THIRWith, WithTargetArm, OpenTSink, open_local_last_cpp)
from .faces import witness as _witness
from .temp_plan import THIRTempPlan, THIRTempPlacement, if_chain, validate_plan


class THIRCodeGenError(Exception):
    """A THIR node the slice's emitter does not handle reached emission.

    Lowering should make this unreachable; it firing means lowering and the
    emitter disagree on the supported set.
    """


# The parameter a tuple's one-parameter lambda binds its source to.
BOUND_TUPLE_PARAM = "__t"


class TempSink:
    """Allocates `__tmp_N` names for THIRArgTemp and renders the pending
    declarations at the statement flush point -- the emit-side seam of
    `TempState`, backed by a CodeGenContext's `temps` (duck-typed on `ctx`,
    keeping emit.py free of a CodeGenContext import). `create` delegates to
    `create_typed` -- the type is already rendered at lowering, so both
    TempState arms (`create`'s param-type render and `create_typed`'s
    explicit string) reduce to the same pending row -- and every draw comes
    from the live ctx `__tmp_N` counter, which numbers per emitted C++
    function (`TempState.function_scope`)."""

    def __init__(self, ctx) -> None:
        self._ctx = ctx
        self.plan: THIRTempPlan | None = None
        self.scope = 0
        self.statement: THIRStmt | None = None
        self._planned: TempQueue[THIRTempPlacement] = TempQueue()
        self._named: list[THIRTempPlacement] = []
        self._declared: list[THIRTempPlacement] = []
        self._initialized: set[int] = set()
        # The name each temp a further read (`THIRTempRead`) names was
        # declared under, by `THIRArgTemp.read_id`: the ids are unique in
        # the function, and a statement emitted again (a `finally` body on
        # each of its paths) declares the temp again before reading it.
        self._read_names: dict[int, str] = {}

    def bind_plan(self, plan: THIRTempPlan) -> None:
        assert self.plan is None and self.checkpoint() == (0, 0)
        self.scope = 0
        self.statement = None
        self._declared.clear()
        self._initialized.clear()
        self.plan = plan

    def finish_plan(self) -> None:
        if self.plan is not None:
            assert len(self._declared) == len(self.plan.placements)
            # A rewritten while drains arguments before its parent-scope names.
            for kind in (THIRArgTemp, THIRSlotEmplace):
                actual = [p for p in self._declared if isinstance(p.node, kind)]
                expected = [p for p in self.plan.placements if isinstance(p.node, kind)]
                assert len(actual) == len(expected)
                assert all(a is b for a, b in zip(actual, expected))
            assert len(self._initialized) == len(self.plan.placements)
            assert not self._planned.pending and not self._named and self.checkpoint() == (0, 0)
            self.plan = None

    def enter_scope(self, owner: object, role: str) -> None:
        if self.plan is not None:
            index = self.plan.scope(owner, role)
            assert index is not None and self.plan.scopes[index].parent == self.scope
            self.scope = index

    def _check_flush(self, start: int = 0, *, named: bool = True) -> None:
        if self.plan is None:
            return
        assert self.checkpoint() == (len(self._planned.pending), len(self._named))
        if named:
            for placement in self._named:
                assert isinstance(placement.node, THIRSlotEmplace)
                assert placement.declaration is self.statement and placement.scope == self.scope
                assert placement.index in self._initialized
                self._declared.append(placement)
            self._named.clear()
        for entry in self._planned.drain(start):
            placement = entry.value
            assert isinstance(placement.node, THIRArgTemp)
            assert placement.declaration is self.statement and placement.scope == self.scope
            if not entry.deferred:
                assert placement.initialization is self.statement
                assert placement.index not in self._initialized
                self._initialized.add(placement.index)
            self._declared.append(placement)

    def create(self, cpp_type: str, init_expr: str, *,
               brace_init: bool = False, movable: bool = False,
               fills_in_place: bool = False, held: bool = False,
               query: str | None = None) -> str:
        assert self.plan is None, "unplanned temporary producer"
        return self._ctx.temps.create_typed(cpp_type, init_expr,
                                            brace_init=brace_init,
                                            movable=movable,
                                            fills_in_place=fills_in_place,
                                            held=held, query=query)

    @contextmanager
    def conditional_region(self, anchor: THIRExpr | None = None) -> Iterator[CondRegion]:
        region = self._planned.begin() if self.plan is not None else None
        with self._ctx.temps.conditional_region() as rendered:
            yield rendered
        if region is not None:
            entries = self._planned.end(region)
            expected = tuple(p for p in self.plan.initializations.get(anchor, ())
                             if isinstance(p.node, THIRArgTemp))
            assert len(entries) == len(expected)
            for entry, placement in zip(entries, expected):
                assert entry.value is placement and placement.initialization is anchor
                assert placement.index not in self._initialized
                self._initialized.add(placement.index)

    @contextmanager
    def eager(self) -> Iterator[None]:
        """Temps registered inside are declared before the statement
        whatever region is open (`TempQueue.eager`): what an operand
        evaluated there holds."""
        with self._planned.eager(), self._ctx.temps.eager():
            yield

    def argument(self, expr: THIRArgTemp, init: str, plan: THIRTempPlan | None,
                 query: str | None = None) -> str:
        if plan is None:
            name = self.create(expr.cpp_type or "auto", init, brace_init=expr.brace_init,
                               movable=expr.would_bank(),
                               fills_in_place=expr.fills_in_place,
                               held=expr.held, query=query)
        else:
            placement = plan.placement(expr)
            assert self.plan is plan and isinstance(placement.node, THIRArgTemp)
            entry = self._planned.register(placement, expr.would_bank())
            assert entry.optional == placement.optional
            name = self._ctx.temps.create_typed(expr.cpp_type or "auto", init,
                                                brace_init=expr.brace_init, movable=bool(expr.movable),
                                                planned_optional=placement.optional,
                                                fills_in_place=expr.fills_in_place,
                                                held=expr.held, query=query)
        if expr.read_id is not None:
            self._read_names[expr.read_id] = name
        return name

    def name_read(self, read_id: int, cpp: str) -> None:
        """Name the reads `read_id` identifies by an expression their
        statement renders itself (a loop's step)."""
        self._read_names[read_id] = cpp

    def read(self, expr: THIRTempRead) -> str:
        """The name of the temp `expr` reads, declared by its statement
        (`held`)."""
        if expr.read_id == BOUND_SOURCE_READ:
            return BOUND_TUPLE_PARAM
        name = self._read_names.get(expr.read_id)
        if name is None:
            raise THIRCodeGenError(
                "internal error: a temp read before its declaration")
        return name

    def select_slot(self, expr: THIRSlotEmplace) -> str:
        if self.plan is None:
            return self.declare_named_auto("__select_slot", f"std::optional<{expr.cpp_type}>")
        placement = self.plan.placement(expr)
        assert isinstance(placement.node, THIRSlotEmplace) and placement.optional
        assert placement.initialization is expr
        assert placement.index not in self._initialized
        self._initialized.add(placement.index)
        self._named.append(placement)
        return self._ctx.temps.declare_named_auto("__select_slot", f"std::optional<{expr.cpp_type}>")

    def declare_named(self, name: str, cpp_type: str, *,
                      init: 'str | None' = None, suffix: str = "") -> None:
        assert self.plan is None, "unplanned named declaration"
        self._ctx.temps.declare_named(name, cpp_type, init=init, suffix=suffix)

    def declare_named_auto(self, prefix: str, cpp_type: str) -> str:
        assert self.plan is None, "unplanned named declaration"
        return self._ctx.temps.declare_named_auto(prefix, cpp_type)

    def statement_expression(self) -> None:
        """A GCC statement expression `({ ...; v; })` renders here: a
        body's expression may hold one."""

    def checkpoint(self) -> tuple[int, int]:
        return self._ctx.temps.checkpoint()

    def statement_block(self) -> ContextManager[None]:
        # The planner refuses a body holding an expression with statements
        # inside, so a block never runs under a plan.
        assert self.plan is None, "statement block under a temporary plan"
        return self._ctx.temps.statement_block()

    def enclosing_statement(self) -> ContextManager[None]:
        assert self.plan is None, "statement block under a temporary plan"
        return self._ctx.temps.enclosing_statement()

    def has_pending_since(self, checkpoint: tuple[int, ...]) -> bool:
        return self._ctx.temps.has_pending_since(checkpoint)

    def has_named_since(self, checkpoint: tuple[int, ...]) -> bool:
        return self._ctx.temps.has_named_since(checkpoint)

    def has_walrus_named_since(self, checkpoint: tuple[int, ...]) -> bool:
        return self._ctx.temps.has_walrus_named_since(checkpoint)

    def flush_since(self, out: TextIO, checkpoint: tuple[int, int],
                    indent: str) -> None:
        self._check_flush(checkpoint[0], named=False)
        self._ctx.temps.flush_since(out, checkpoint, indent)

    def flush(self, out: TextIO, indent: str) -> None:
        self._check_flush()
        self._ctx.temps.flush(out, indent)

    def flush_named(self, out: TextIO, indent: str) -> None:
        self._ctx.temps.flush_named(out, indent)

    def flush_lines(self) -> list[str]:
        self._check_flush()
        return self._ctx.temps.flush_lines()


def _emit_held(held: 'tuple[THIRArgTemp, ...]', state: '_EmitState') -> None:
    """Declare the temps a statement holds, in order, ahead of its line;
    its expression reads them by name (`THIRTempRead`)."""
    for temp in held:
        _emit_expr(temp, state)


def _is_thir_record(v: object) -> bool:
    # Every dataclass of the THIR module: the nodes and the auxiliary records
    # that hold them (a match arm, an f-string argument). A TpyType is a
    # dataclass too, but of another module, and may be cyclic.
    return is_dataclass(v) and type(v).__module__ == THIRNode.__module__


def _walk_thir(roots):
    """Every THIR node under `roots`, statements and expressions alike."""
    stack = list(roots)
    while stack:
        node = stack.pop()
        yield node
        for f in dc_fields(node):
            v = getattr(node, f.name, None)
            if isinstance(v, (list, tuple)):
                stack.extend(x for x in v if _is_thir_record(x))
            elif _is_thir_record(v):
                stack.append(v)


class UnevaluatedTemps(TempSink):
    """A TempSink for a render that C++ will never evaluate -- the operand of
    a `decltype` spelling a frame field's type. An argument temporary has no
    statement to be declared in there, so it renders as `std::declval<T&>()`
    of its own type instead: the same value category the declared temp would
    have had, so the deduced type is the one the evaluated render produces.
    A named pre-declaration (a walrus target) has no such stand-in."""

    def create(self, cpp_type: str, init_expr: str, *,
               brace_init: bool = False, movable: bool = False,
               fills_in_place: bool = False, held: bool = False,
               query: str | None = None) -> str:
        # A deduced declaration names no type to stand in for: spell what
        # it would deduce from its initializer (`auto` decays an array).
        if held:
            cpp_type = "auto&&"
        if cpp_type == "auto&&":
            cpp_type = f"std::remove_reference_t<decltype(({init_expr}))>"
        elif cpp_type == "auto":
            cpp_type = f"std::decay_t<decltype(({init_expr}))>"
        return f"std::declval<{cpp_type}&>()"

    def declare_named(self, name: str, cpp_type: str, *,
                      init: 'str | None' = None, suffix: str = "") -> None:
        raise THIRCodeGenError(
            "internal error: a named declaration inside an unevaluated render")

    def declare_named_auto(self, prefix: str, cpp_type: str) -> str:
        raise THIRCodeGenError(
            "internal error: a named declaration inside an unevaluated render")


class ModuleCounter:
    """Module-cumulative int sink for a hidden-name numbering stream
    (`__ctx_N`, `__after_else_N`, ...), backed by a named int attribute of
    the live CodeGenContext (duck-typed on `ctx` like TempSink). Unlike the
    per-function counters below (and `__tmp_N`), these streams are never
    reset, so the numbering runs continuously across the module's bodies."""

    def __init__(self, ctx, attr: str) -> None:
        self._ctx = ctx
        self._attr = attr

    def next(self) -> int:
        n = getattr(self._ctx, self._attr) + 1
        setattr(self._ctx, self._attr, n)
        return n


class IterCounter:
    """PRE-value draw counter for the `__tpy_ret_N` / `__tpy_retp_N` /
    `__after_else_N` iter stream (first id 0, unlike ModuleCounter's 1).
    The leaf seam passes a ctx-backed one so the skeleton's iter_counter
    draws and THIR draws share one stream."""

    def __init__(self) -> None:
        self._n = 0

    def draw(self) -> int:
        n = self._n
        self._n += 1
        return n


class CtxIterCounter(IterCounter):
    """IterCounter backed by the live CodeGenContext's `iter_counter` --
    the leaf seam's shared draw stream."""

    def __init__(self, ctx) -> None:
        self._ctx = ctx

    def draw(self) -> int:
        n = self._ctx.iter_counter
        self._ctx.iter_counter = n + 1
        return n


@dataclass
class _FinallyFrame:
    """One enclosing cleanup layer during body emission -- the emit-side
    `FinallyContext`. Two arms: a `with` layer renders the fixed
    `__ctx_N.__exit__(...)` call (`ctx_n`/`exc_null_arg`); a try/finally
    layer re-emits its lowered finally body (`stmts`) at every exit site,
    counters advancing per copy. `terminates` is the last-stmt raise/return
    fact -- a terminating frame stops the chain walk and the caller
    suppresses its trailing exit statement (with frames never terminate).
    `loop_depth` is the live loop-nesting count at push
    (`len(ctx.loop_else_labels)` -- every loop appends an entry, labeled or
    not), so break/continue walk
    only frames pushed inside the innermost loop body."""
    loop_depth: int
    ctx_n: int | None = None
    exc_null_arg: str = "{}"
    stmts: 'tuple[THIRStmt, ...] | None' = None
    terminates: bool = False
    # Mirrors FinallyContext.guard_name: the `bool __fin_ran_N` set right
    # before an exit-site copy so this frame's own catch skips its copy,
    # declared only where an exit site actually walked the frame -- tracked
    # by membership of the name in _EmitState.live_finally_guards.
    guard_name: 'str | None' = None


@dataclass
class _EmitState:
    """Per-function emit state. `iter_counter` reproduces `ctx.iter_counter`:
    in the eligible slice only range-`for` loops bump it, and it resets per
    function, so a counter seeded at 0 here and bumped once per loop (pre-order)
    reproduces the `__start_N`/`__stop_N` numbering exactly.

    `slot_counter` reproduces `ctx.slots` for F2d rebind-slot pointer-locals
    and reassigned borrow-tuple walruses: within the eligible slice only
    those bump it (the other `__slot_N` consumers -- unions, @dynamic -- are
    gated out), and it pre-increments per allocation just like
    `SlotState.next_slot`, which fixes the `__slot_N` numbering.
    Every rebind slot a write fills is the lowering's `THIRRebindSlot`
    (`own_slot`), named at its first fill and declared before its anchor,
    the body-level statement that carries it (`anchored_slots`).

    `temps` is the `__tmp_N` sink THIRArgTemp renders through, flushed before
    the enclosing statement line (one flush point per statement). It is
    ctx-backed: the numbering is per emitted C++ function, so a nested def
    rendered inside this body continues this body's stream."""
    temps: TempSink
    # `with_counter` numbers `__ctx_N` (ctx attr `with_counter`); `try_counter`
    # numbers the throw tier's `__after_else_N` else labels, the return
    # tier's `__except_N`/`__after_try_N`/`__err_opt_N`, and the error_return
    # unwrap temps `__try_tmp_N`/`__er_N` (ctx attr `try_except_counter` --
    # one module-cumulative stream).
    with_counter: ModuleCounter
    try_counter: ModuleCounter
    # Numbers the `__fin_ran_N` cleanup guards (ctx attr
    # `finally_guard_counter`); allocated per pushed finally frame, in push
    # order.
    finally_guard_counter: ModuleCounter
    return_cpp: 'str | None' = None
    # What the closures of the body being emitted spell their signatures
    # with. None where no closure can stand (a constant).
    closures: 'ClosureSpelling | None' = None
    temp_plan: THIRTempPlan | None = None
    # @error_return context: `declares_error` is whether the enclosing function's
    # signature declares an error (seeds bare-return `{}`, the void success
    # tail, and the propagate disposition); `try_except_label`/
    # `try_except_err_opt` are live while a return-tier try body emits (the
    # goto-except disposition + `as` capture); `in_except_tier` is the
    # enclosing handler's tier, read by the bare-raise re-raise arm.
    declares_error: bool = False
    try_except_label: 'str | None' = None
    try_except_err_opt: 'str | None' = None
    in_except_tier: 'TryTier | None' = None
    # Resumable-leaf shadow probe: the skeleton registers C++-local shadows of
    # frame fields (for-loop iter vars) in ctx.frame_field_shadows; a
    # shadowed name must not take the `(*name)` peel. The
    # leaf emitter wires this to the LIVE ctx set so a THIRName lowered with
    # deref=True (a frame-stored non-value local) renders bare exactly while
    # its shadow is in scope. None outside resumable leaves.
    frame_shadow_probe: 'Callable[[str], bool] | None' = None
    # Resumable MatchDispatch mode: the printer's arm emitter, keyed by the
    # arm's source case -- called at each scalar-tier arm-body point instead
    # of emitting the (empty) lowered body. None for sync matches.
    match_arm_hook: 'Callable[[object, int], None] | None' = None
    # Resumable leaf-return mode: renders the FULL return scaffolding
    # (done-state, Poll wrap / StopIteration, finally-chain walk) for a
    # return nested in a leaf compound -- the skeleton's `_make_async_return`
    # / `_make_generator_resumable_return` bound to the live ctx, called
    # with (the THIRResumableReturn, indent_level). None outside resumable
    # leaves.
    resumable_return_hook: 'Callable[[object, int], str] | None' = None
    # A class constant's reads of module constants, by their qualified
    # spelling (`thir.constants.lower_constant`).
    name_cpp: 'Mapping[str, str]' = field(default_factory=dict)
    iter_counter: IterCounter = field(default_factory=IterCounter)
    slot_counter: int = 0
    # Slot spelling for the module-init walk: codegen's SlotState switches the
    # prefix to `__global_slot` and every slot decl gains `static` there
    # (`slots.reset(global_scope=True)`). Only the GLOBAL_RVALUE arm reads
    # these -- top-level lowering rejects every other slot-allocating shape.
    slot_prefix: str = "__slot"
    slot_static: str = ""
    unpack_counter: int = 0
    # Function-top hoist lines (content only, no indent/newline): a @dynamic
    # rebind slot's `std::optional<slot> __slot_N;` is allocated at the reassign
    # point but its DECL text precedes the whole body
    # (`ctx.pending_hoist_decls`). `emit_thir_body` drains this before the body.
    hoist_lines: list[str] = field(default_factory=list)
    # The C++ type of the slot a declaration's default lands in, as its
    # printer wrote it: what a slot-typed None (`THIRDefaultConstruct` with
    # no `cpp_type`) renders at.
    slot_cpp: 'str | None' = None
    # False in the resumable LEAF emitter, whose leaves are scattered across
    # resume cases with no single top to drain at: a producer of
    # `hoist_lines` asserts on it so a future hoisting construct that slips
    # past lowering's defer fails LOUD at the produce site rather than
    # emitting an undeclared `__slot_N`. That emitter's frame-MEMBER bodies
    # are contiguous functions and flip it back on for their own top
    # (`_emit_body_draining_hoists`).
    hoist_drainable: bool = True
    # Each rebind slot a write filled so far: its spelling and declared
    # type (`_own_slot`), the declaration written before the slot's anchor
    # statement (`_emit_body_draining_hoists`). Keyed by the slot's
    # identity; a nested body's own top starts its own map.
    own_slot_names: dict[THIRRebindSlot, tuple[str, str]] = field(
        default_factory=dict)
    # Enclosing `with` layers, innermost last -- return/break/continue walk it
    # to render the inline `__exit__` chain (the emit-side finally stack);
    # `loop_depth` mirrors `len(ctx.loop_else_labels)` (bumped around every
    # loop body) for the break/continue frame boundary. `return_cpp` is the
    # signature's return spelling, read only by the finally-return temp.
    finally_frames: list[_FinallyFrame] = field(default_factory=list)
    # Live `bool __fin_ran_N` guard names -- the emit-side mirror of
    # CodeGenContext.live_finally_guards: a guard lands here when an exit
    # site emits its `= true`, and each frame's catch declares/tests the
    # guard only when its name is present (per-function; names are unique
    # via the module-cumulative finally_guard_counter).
    live_finally_guards: set[str] = field(default_factory=set)
    # Leaf-mode bridge to the skeleton's finally stack: push mirrors a
    # THIR finally frame as a FinallyContext (so the resumable return
    # hook's chain walk inlines the finally with the SAME guard), pop
    # removes it. None in sync emission.
    ast_finally_push: 'Callable[..., object] | None' = None
    ast_finally_pop: 'Callable[[], None] | None' = None
    loop_depth: int = 0
    # Per-function match-switch state, mirroring reset_scope's fields:
    # `match_counter` numbers `__match_subject_N` (one bump per match, the
    # iter_counter precedent -- NOT a module-cumulative sink); `switch_depth`
    # is bumped around every emitted switch and zeroed around loop bodies;
    # `loop_break_labels` holds one ""-slot per enclosing loop, lazily
    # filled with `__loop_break_{iter_counter}` by a break that must escape
    # an intervening switch, the label emitted after the loop's close brace.
    # `loop_else_labels` mirrors `ctx.loop_else_labels` -- one slot per
    # enclosing loop, `__after_else_{iter_counter}` when the loop has an
    # else clause (allocated at loop entry, BEFORE the loop draws its own
    # index) else "": a break targets the innermost slot's label so the
    # else block is skipped.
    match_counter: int = 0
    switch_depth: int = 0
    loop_break_labels: list[str] = field(default_factory=list)
    loop_else_labels: list[str] = field(default_factory=list)
    # The current statement's indent level, stamped by _emit_stmt before its
    # arms render expressions: the comprehension stmt-expr is the one
    # multi-line EXPRESSION render, and its inner lines indent relative to
    # the enclosing statement (the same role as ctx.indent_level).
    stmt_indent_level: int = 0

    def next_loop_index(self) -> int:
        return self.iter_counter.draw()

    def next_slot(self) -> int:
        self.slot_counter += 1  # pre-increment: first slot is __slot_1
        return self.slot_counter

    def global_slot(self) -> str:
        """The module-init slot spelling (`static __global_slot_N`). Every
        OTHER slot site spells a bare `__slot_N`, which at namespace scope
        would leave the global pointing at a dead frame once `__tpy_init`
        returns -- so those sites assert instead (see `assert_local_slot`).
        Lowering rejects such a body first; this is the independent backstop
        that turns a missed reject into a loud failure, not silent UB."""
        return f"{self.slot_prefix}_{self.next_slot()}"

    def assert_local_slot(self) -> None:
        assert self.slot_prefix == "__slot", (
            "a block-scoped __slot_N allocated at module scope: it needs "
            "`static __global_slot_N` lifetime (lowering should have rejected "
            "this body -- see _rejects_global_slot)")

    def next_unpack(self) -> int:
        # Reproduces ctx.unpack_counter: per-function, pre-incremented (first
        # is __tup_1); its other consumers are gate-rejected shapes.
        self.unpack_counter += 1
        return self.unpack_counter


# --- expressions ---


def _emit_literal(lit: THIRLiteral) -> str:
    v = lit.value
    if isinstance(v, bool):
        return "true" if v else "false"
    if v is None:
        # Positional: a None into a value-union slot (decl init / reassign /
        # return) is the monostate member; into a storage-form Optional slot
        # (field write / storage-Optional return) `std::nullopt`; a borrow/
        # value-form None (pointer-repr slot) `nullptr`. Set by lowering.
        if lit.none_cpp is not None:
            return lit.none_cpp
        if isinstance(lit.result_type, UnionType):
            return "std::monostate{}"
        if isinstance(lit.result_type, NoneType):
            # A unit-typed None: the STORAGE form is the monostate VALUE
            # (`identity[None](None)`'s temp init); the VALUE form keeps the
            # target-less `nullptr` (a base-init arg).
            if lit.form is Form.STORAGE:
                return "std::monostate{}"
            return "nullptr"
        return "std::nullopt" if lit.form is Form.STORAGE else "nullptr"
    if lit.spelling is not None:
        return lit.spelling
    if isinstance(v, float):
        return render_float_literal_value(v, lit.result_type)
    return str(v)


def _bind_once(temp: str | None, code: str, *, by_value: bool = False) -> str:
    """The statement that evaluates `code` once inside a statement
    expression: bound to `temp`, or run for its effects alone."""
    if temp is None:
        return f"(void)({code});"
    return f"auto{'' if by_value else '&&'} {temp} = {code};"


def _emit_hold(e: THIRHold, state: _EmitState) -> str:
    # A statement expression, not a comma: GCC's -Wsequence-point reads a
    # walrus target written in one `<<` operand and read in a later one
    # as unsequenced. A hold whose body is a hold shares its braces: the
    # inner one runs right after it whatever happens. What follows a
    # binding may read it, so the temps it banks splice after it.
    binds: list[str] = []
    named = False
    node: THIRExpr = e
    while isinstance(node, THIRHold):
        init = node.init
        code = (_conditional(lambda: _emit_expr(init, state), state)
                if named else _emit_expr(init, state))
        if node.read_id is None:
            binds.append(_bind_once(None, code))
        else:
            name = f"{node.stem}_{state.next_loop_index()}"
            state.temps.name_read(node.read_id, name)
            binds.append(f"{node.cpp_type} {name} = {code};"
                         if node.cpp_type is not None
                         else _bind_once(name, code, by_value=node.by_value))
            named = True
        node = node.body
    body = node
    code = (_conditional(lambda: _emit_expr(body, state), state)
            if named else _emit_expr(body, state))
    state.temps.statement_expression()
    return "({ " + " ".join(binds) + " " + code + "; })"


def _subject_atom(subject: THIRExpr, cpp: str) -> str:
    """An isinstance subject's render where a postfix or `&` applies to it:
    a name as it reads, any other operand parenthesized."""
    return cpp if isinstance(subject, (THIRName, THIRSelf)) else f"({cpp})"


def _conditional(render: 'Callable[[], str]', state: _EmitState) -> str:
    """`render()` of an operand evaluated only behind another test: the
    argument temps it creates bank into a region of their own, filled where
    it is evaluated (spliced before it)."""
    with state.temps.conditional_region() as region:
        code = render()
    return f"({region.prefix}{code})" if region.prefix else code


def _emit_binop(e: THIRBinOp, state: _EmitState) -> str:
    # Apply the operand wrappers, expand the operator's cpp_template, swap
    # the checked div/mod
    # helper when the divisor is proven non-zero, and paren-wrap the result.
    # Comparisons reuse this path (their dunder carries a `{self} OP {0}`
    # template), so the same code emits both arithmetic and comparison binops.
    left = _emit_expr(e.left, state)
    if e.resolved is None and e.op in ("&&", "||"):
        # The RHS runs only when the LHS does not short-circuit: its
        # deferred temps bank into a conditional region and splice ahead of
        # the operand -- the `({prefix}{right})` wrap.
        with _lazy_region(state, e.right) as _rhs_region:
            right = _emit_expr(e.right, state)
    else:
        _rhs_region = None
        right = _emit_expr(e.right, state)
    # Post-generation operand casts (int-enum underlying / mixed BigInt-float),
    # applied before the wrapper/template expansion.
    if e.left_cast is not None:
        left = e.left_cast.format(left)
    if e.right_cast is not None:
        right = e.right_cast.format(right)
    if _rhs_region is not None and _rhs_region.prefix:
        right = f"({_rhs_region.prefix}{right})"
    if e.template_override is not None:
        # The rebuilt fixed-int literal arm over the target-typed operands:
        # plain template expansion, no wrappers, no parens, no divisor swap.
        return _expand_op_template(e.template_override, e.result_type,
                                   left, right)
    rb = e.resolved
    if rb is None:
        # Derived comparison (`<= > >= !=`) or logical `&&`/`||` (incl. the
        # chained-compare pair fold): bare C++ operator, no template.
        return f"({left} {e.op} {right})" if e.paren_wrap else f"{left} {e.op} {right}"
    wl = rb.left_wrapper.replace("{self}", left).replace("{expr}", left)
    wr = rb.right_wrapper.replace("{self}", right).replace("{expr}", right)
    if rb.is_reverse:
        wl, wr = wr, wl
    if rb.method.cpp_template:
        result = _expand_op_template(rb.method.cpp_template,
                                     rb.method.return_type, wl, wr)
    else:
        # A @native free-function dunder (list `+` -> `::tpy::list_concat`):
        # the free function takes both operands as arguments. The gate
        # admits a template-less rb only in this shape.
        result = (f"{qualify_native_name(call_spelling(rb.method).text)}"
                  f"({wl}, {wr})")
    if e.divisor_non_zero:
        result = result.replace("div_check", "div_floor").replace("mod_check", "mod_floor")
    if e.op == "!=" and rb.method.name == "__eq__":
        # `!=` resolved via `__eq__` derives by negation -- `(!(...))`.
        return f"(!({result}))"
    return f"({result})" if e.paren_wrap else result


def _emit_call(e: THIRCall, state: _EmitState) -> str:
    if e.cpp_template is not None:
        # A scalar type-constructor call: expand the (sema-substituted,
        # positional-only) __init__ template over the args with no receiver.
        return expand_cpp_template(e.cpp_template, None,
                                   *[_emit_expr(a, state) for a in e.args])
    args = ", ".join(_emit_expr(a, state) for a in e.args)
    if e.callee_expr is not None:
        # A computed callable: the callee renders parenthesized ahead of the
        # arg list (`(make_adder(10))(5)`, `(::tpy::__getitem__(fns, 0))(100)`).
        # A checked callee is already a postfix call (`::tpy::none_call(h.cb)`)
        # and a narrowed field read its own `(*h.cb)`.
        callee = _emit_expr(e.callee_expr, state)
        if (isinstance(e.callee_expr, THIRNoneCheck)
                or (isinstance(e.callee_expr, THIRFieldAccess)
                    and e.callee_expr.narrowed_deref)):
            return f"{callee}({args})"
        return f"({callee})({args})"
    if e.native_name is not None:
        # A @native free-function builtin (e.g. `len(c)` -> `::tpy::__len__(c)`):
        # dispatch on the resolved symbol.
        return f"{qualify_native_name(e.native_name)}({args})"
    # A generic TPy callee's explicit template-arg list (pre-rendered at
    # lowering): `callee<T1, T2>(args)` over the plain / imported spelling.
    targs = (f"<{', '.join(e.template_args_cpp)}>"
             if e.template_args_cpp else "")
    if e.callee_cpp is not None:
        # The pre-rendered absolute spelling of a namespace-scope callee,
        # same-module or cross-module alike (`free_callee_cpp`), plus the raw
        # symbol of a C-linkage callee. Every call to a module-level function
        # carries one: a qualified-id disables ADL, which would otherwise let
        # a same-named `std::`/`::tpy::` template win the overload set.
        return f"{e.callee_cpp}{targs}({args})"
    # The bare tail, reachable only for the `"local"` callee kind -- a C++
    # LOCAL no namespace can name (a nested def's lambda, a `Callable`/`Fn`
    # value). No arm routes a runtime symbol through `callee`.
    return f"{escape_cpp_name(e.callee)}{targs}({args})"


def _emit_union_arg_lift(e: THIRUnionArgLift, state: _EmitState) -> str:
    # The temp-free pointer-variant arms: the monostate member for a None
    # literal and the address-of lift for a member-typed name (deref prepends
    # the pointer-local/receiver `(*...)`). variant_cpp was fixed at lowering
    # (const-pointee spelling for a deep-const slot).
    if e.value is None:
        return f"{e.variant_cpp}{{std::monostate{{}}}}"
    inner = _emit_expr(e.value, state)
    if e.deref:
        inner = f"(*{inner})"
    return f"{e.variant_cpp}{{&({inner})}}"


def _emit_ctor_call(e: THIRCtorCall, state: _EmitState) -> str:
    # The record-construction render: the RAW source name (same-module) or
    # the qualified `::ns::Name` spelling (imported record), decided at
    # lowering, over the lowering-admitted args. @native_c PODs take the
    # aggregate `{args}` init.
    args = ", ".join(_emit_expr(a, state) for a in e.args)
    if e.brace_init:
        return f"{e.type_cpp}{{{args}}}"
    return f"{e.type_cpp}({args})"


def _emit_method_call(e: THIRMethodCall, state: _EmitState) -> str:
    # Three dispatch arms for a receiver call, in order: cpp_template
    # expansion, @native free-function symbol (receiver prepended), plain
    # member call. The member accessor is `->` only for a user-record
    # pointer-local receiver (`is_arrow`); container receivers are pinned to
    # bare names.
    recv = _emit_expr(e.receiver, state)
    arrow = e.is_arrow
    if e.move_receiver:
        # Consuming method: the rvalue-qualified call moves the receiver.
        # A pointer-local receiver
        # moves its DEREF (`std::move(*w).take()` -- the arrow folds into
        # the deref, so the member access is `.`).
        if arrow:
            recv = f"std::move(*{recv})"
            arrow = False
        else:
            recv = f"std::move({recv})"
    args = [_emit_expr(a, state) for a in e.args]
    bound = e.binding
    mtargs = (f"<{', '.join(e.method_targs_cpp)}>"
              if e.method_targs_cpp else "")
    if e.cpp_template is not None or e.native_function_name is not None:
        return _emit_bound_call(bound, recv, args, ret=e.result_type)
    if e.deref_chain:
        return _emit_bound_call(
            bound, recv + deref_hops_cpp(e.is_arrow, e.deref_chain), args)
    if e.qualifier is not None:
        bound = replace(bound, method_cpp=e.qualifier.member_cpp(e.method_cpp, e.method_targs_cpp))
        mtargs = ""
    return _emit_bound_call(bound, recv, args, arrow=arrow, mtargs=mtargs)


def _expand_op_template(template: str, ret: 'TpyType | None', recv,
                        *args: str) -> str:
    """An operator's or method's `@cpp_template` over its rendered operands,
    `{cpp}` spelled as the operation's return type `ret` -- the one place
    the emitter substitutes it, for binary and unary operators and method
    calls alike."""
    if ret is not None:
        template = substitute_cpp_ret(template, unwrap_qualifiers(ret))
    return expand_cpp_template(template, recv, *args)


def _emit_bound_call(b: THIRBoundCall, recv: str, args: list[str], *,
                     arrow: bool = False, mtargs: str = "",
                     ret: 'TpyType | None' = None) -> str:
    if b.cpp_template is not None:
        return _expand_op_template(b.cpp_template, ret, recv, *args)
    if b.native_function_name is not None:
        return f"{qualify_native_name(b.native_function_name)}({', '.join([recv, *args])})"
    return (f"{recv}{'->' if arrow else '.'}"
            f"{b.method_cpp}{mtargs}({', '.join(args)})")


def bound_call_cpp(b: THIRBoundCall, recv: str, args: list[str], *,
                   ret: 'TpyType | None' = None) -> str:
    """The C++ of a call bound to a resolved stub, over already-rendered
    operands -- for a caller outside a lowered body that renders the same
    call a body would."""
    return _emit_bound_call(b, recv, args, ret=ret)


def _emit_index_return(buf: io.StringIO, element: 'THIRExpr',
                       state: _EmitState, ind: str) -> None:
    """An Array comprehension's per-index lambda returning `element`, the
    temps it registers declared in the lambda before the `return`, so each
    index builds and destroys its own (`auto __tmp_N = i;` ahead of
    `Box(std::move(__tmp_N))`)."""
    cp_el = state.temps.checkpoint()
    elem_s = _emit_expr(element, state)
    state.temps.flush_since(buf, cp_el, ind)
    buf.write(f"{ind}return {elem_s};\n")


def _emit_array_comprehension(e: 'THIRArrayComprehension',
                              state: _EmitState) -> str:
    """The Array-demoted comprehension: a `::tpy::array_from_index` call, no
    loop. Inner lines indent relative to the enclosing statement
    (`state.stmt_indent_level`); the first line renders inline after `= `."""
    stmt_ind = INDENT * state.stmt_indent_level
    ind1 = stmt_ind + INDENT
    ind2 = ind1 + INDENT
    cpp_var = escape_cpp_name(e.var)
    if e.arm == "range":
        # Sema proved literal bounds, so start/step inline as index
        # arithmetic inside the per-index lambda; no `({` prelude, no
        # reserve.
        n = state.next_loop_index()
        idx = f"{e.counter_cpp}(__i_{n})"
        if e.range_start is None:
            var_init = idx
        elif e.range_step is None:
            var_init = f"{_emit_expr(e.range_start, state)} + {idx}"
        else:
            var_init = (f"{_emit_expr(e.range_start, state)} + {idx} * "
                        f"({_emit_expr(e.range_step, state)})")
        buf = io.StringIO()
        buf.write(f"::tpy::array_from_index<{e.array_elem_cpp}, "
                  f"{e.array_size_cpp}>("
                  f"[&](std::size_t __i_{n}) -> {e.array_elem_cpp} {{\n")
        buf.write(f"{ind1}{e.counter_cpp} {cpp_var} = {var_init};\n")
        _emit_index_return(buf, e.element, state, ind1)
        buf.write(f"{stmt_ind}}})")
        return buf.getvalue()
    assert e.arm == "source", e.arm
    # A `({...})` prelude borrows the sized source once (lvalue verdict) and
    # the per-index lambda indexes it (`__obj_N[__i_N]`). The loop-var
    # binding is the shared non-const `loop_var_binding` (value copy /
    # `auto&&` borrow, split on whether the element is a value type).
    n = state.next_loop_index()
    obj = f"__obj_{n}"
    binding_kw = "auto&" if e.iterable_lvalue else "auto"
    state.temps.statement_expression()
    buf = io.StringIO()
    buf.write("({\n")
    buf.write(f"{ind1}{binding_kw} {obj} = {_emit_expr(e.iterable, state)};\n")
    buf.write(f"{ind1}::tpy::array_from_index<{e.array_elem_cpp}, "
              f"{e.array_size_cpp}>("
              f"[&](std::size_t __i_{n}) -> {e.array_elem_cpp} {{\n")
    if e.head is not None:
        # The clause variable is the indexed element, which the clause's
        # head unpacks as a for head unpacks its step.
        buf.write(f"{ind2}auto& {cpp_var} = {obj}[__i_{n}];\n")
        level = state.stmt_indent_level
        try:
            _emit_stmts(buf, (e.head,), level + 2, state)
        finally:
            state.stmt_indent_level = level
    else:
        elem = f"{obj}[__i_{n}]"
        loop_binding = e.binding.loop_binding
        if loop_binding in (LoopBinding.OWNED, LoopBinding.OWNED_STORAGE):
            # The array is built by index from a container the prelude
            # borrows, so an owned element is always a copy of the indexed
            # one, declared in storage of its own.
            lines = [owned_storage_binding(e.elem_type, cpp_var, elem)]
        else:
            lines = loop_var_binding(loop_binding, e.elem_type, cpp_var,
                                     elem, deduced_borrow=e.deduced_borrow)
        for line in lines:
            buf.write(f"{ind2}{line}\n")
    _emit_index_return(buf, e.element, state, ind2)
    buf.write(f"{ind1}}});\n")
    buf.write(f"{stmt_ind}}})")
    return buf.getvalue()


def _emit_comprehension_block(e: 'THIRComprehensionBlock',
                              state: _EmitState) -> str:
    """The statement-expression around a comprehension body. It renders
    inline after the enclosing statement's `= `, so the first line is a bare
    `({` and the body indents one level past that statement."""
    if isinstance(state.temps, UnevaluatedTemps):
        # A `decltype` operand admits no statements: the block's value
        # stands in by its type.
        return f"std::declval<{e.container_cpp}>()"
    level = state.stmt_indent_level
    ind1 = INDENT * (level + 1)
    state.temps.statement_expression()
    buf = io.StringIO()
    buf.write("({\n")
    buf.write(f"{ind1}{e.container_cpp} __result;\n")
    try:
        with state.temps.statement_block():
            _emit_stmts(buf, e.body, level + 1, state)
    finally:
        # The body's statements restamp the level; the enclosing statement
        # may render more after this expression.
        state.stmt_indent_level = level
    buf.write(f"{ind1}std::move(__result);\n")
    buf.write(f"{INDENT * level}}})")
    return buf.getvalue()


def _emit_comp_insert(out: TextIO, stmt: THIRCompInsert, indent: str,
                      state: _EmitState) -> None:
    if stmt.key_first:
        key_s = _emit_expr(stmt.key, state)
        state.temps.flush(out, indent)
        dk = f"__dk_{state.next_unpack()}"
        out.write(f"{indent}auto {dk} = {key_s};\n")
        call = (f"insert_or_assign(std::move({dk}), "
                f"{_emit_expr(stmt.value, state)})")
    elif stmt.kind == "dict":
        call = (f"insert_or_assign({_emit_expr(stmt.key, state)}, "
                f"{_emit_expr(stmt.value, state)})")
    else:
        method = "push_back" if stmt.kind == "list" else "insert"
        call = f"{method}({_emit_expr(stmt.element, state)})"
    state.temps.flush(out, indent)
    out.write(f"{indent}__result.{call};\n")


def _emit_genexpr(e: 'THIRGenExpr', state: _EmitState) -> str:
    """A generator expression's creation: the frame factory over the source
    and the captured names. An OWNED source goes in as a factory the frame
    calls to build it in place (see THIRGenExpr)."""
    caps = "".join(f", {_emit_expr(c, state)}" for c in e.frame_captures)
    if e.range_args:
        bounds = ", ".join(_emit_expr(a, state) for a in e.range_args)
        return f"{e.frame_factory_cpp}({bounds}{caps})"
    src = _emit_expr(e.iterable, state)
    if e.owned_source:
        return (f"{e.frame_factory_cpp}(std::in_place, "
                f"[&]() {{ return {src}; }}{caps})")
    return f"{e.frame_factory_cpp}({src}{caps})"



def _emit_vararg_pack(e: 'THIRVarargPack', state: _EmitState) -> str:
    # A sole `*expr` unpack forwards the container directly (span source) or
    # through a borrowed span, the empty pack takes the nullary ctor, and the
    # per-arg form reads the argument temp holding its array.
    if e.star_source is not None:
        inner = _emit_expr(e.star_source, state)
        if e.span_fn is None:
            return f"::tpy::varargs<{e.elem_cpp}>({inner})"
        return f"::tpy::varargs<{e.elem_cpp}>(::tpy::{e.span_fn}({inner}))"
    if e.array is None:
        return f"::tpy::varargs<{e.elem_cpp}>()"
    return f"::tpy::varargs<{e.elem_cpp}>({_emit_expr(e.array, state)})"


def _emit_vararg_array(e: THIRVarargArray, state: _EmitState) -> str:
    # The brace initializer of the temp holding the array.
    return ", ".join(f"&{_emit_expr(a, state)}" if e.is_ref
                     else _emit_expr(a, state) for a in e.elements)


def _emit_container_literal(e: THIRContainerLiteral, state: _EmitState) -> str:
    # Dispatch on the resolved container family. list/Array brace-inits are
    # consumed
    # by the spelled decl type; dict/set spell their runtime container
    # constructor; `make_container` picks the reserve+emplace helpers (const
    # std::initializer_list elements would copy a std::move / cannot hold a
    # non-copyable element).
    t = unwrap_qualifiers(e.result_type)
    # The element types are element positions: their storage form.
    if is_dict(t):
        k_cpp = t.type_args[0].to_cpp()
        v_cpp = t.type_args[1].to_cpp()
        if not e.elements:
            return f"::tpy::ordered_map<{k_cpp}, {v_cpp}>()"
        pairs = [(_emit_expr(k, state), _emit_expr(v, state))
                 for k, v in zip(e.elements, e.values)]
        if e.make_container:
            flat = ", ".join(f"{k}, {v}" for k, v in pairs)
            return f"::tpy::make_ordered_map<{k_cpp}, {v_cpp}>({flat})"
        braces = ", ".join(f"{{{k}, {v}}}" for k, v in pairs)
        return f"::tpy::ordered_map<{k_cpp}, {v_cpp}>({{{braces}}})"
    if is_set(t):
        cpp_elem = t.type_args[0].to_cpp()
        if not e.elements:
            return f"::tpy::ordered_set<{cpp_elem}>()"
        elems = ", ".join(_emit_expr(x, state) for x in e.elements)
        if e.make_container:
            return f"::tpy::make_ordered_set<{cpp_elem}>({elems})"
        return f"::tpy::ordered_set<{cpp_elem}>({{{elems}}})"
    # An empty list literal spells its type (a bare `{}` would be ambiguous
    # against a T* assignment) unless the lowering marked the position one
    # where the enclosing brace deduces it; an empty Array is gated out at
    # eligibility.
    if not e.elements and is_list(t):
        return "{}" if e.bare_empty else f"{t.to_cpp()}{{}}"
    elems = ", ".join(_emit_expr(x, state) for x in e.elements)
    if e.make_container:
        return f"::tpy::make_vector<{e.elem_cpp}>({elems})"
    literal = f"{{{elems}}}"
    # A std::array of a brace-initialised aggregate element (a nested list)
    # needs the extra std::array brace level so each element copy-list-inits
    # cleanly (only a demoted Array threads a container element target).
    if is_array(t):
        args = getattr(t, "type_args", None)
        et = args[0] if args else None
        if isinstance(et, TpyType) and (is_list(et) or is_array(et)):
            literal = f"{{{literal}}}"
    if e.typed_brace_cpp is not None and literal.startswith("{"):
        # typed_brace_init: self-describe a bare brace-init so it can bind to
        # a template parameter (dict-comp insert_or_assign value).
        return f"{e.typed_brace_cpp}{literal}"
    return literal


def _emit_list_repeat(e: THIRListRepeat, state: _EmitState) -> str:
    """`[elems] * count`. Elements render before the array counter draws and
    before the count, so a counter drawn by an element numbers ahead of
    both."""
    if is_array(unwrap_qualifiers(e.result_type)):
        # Aggregate build: evaluate the element(s) once, then array_from_index
        # copies each slot (from_range's array branch would default-construct N
        # spurious times). One `iter_counter` draw for `__rep_N`.
        rendered = [_emit_expr(x, state) for x in e.elements]
        n = state.next_loop_index()
        k = len(rendered)
        stmt_ind = INDENT * state.stmt_indent_level
        ind1 = stmt_ind + INDENT
        state.temps.statement_expression()
        buf = io.StringIO()
        buf.write("({\n")
        if k == 1:
            buf.write(f"{ind1}{e.elem_cpp} __rep_{n} = {rendered[0]};\n")
            lam = f"[&](std::size_t) -> {e.elem_cpp} {{ return __rep_{n}; }}"
        else:
            buf.write(f"{ind1}std::array<{e.elem_cpp}, {k}> "
                      f"__rep_{n}{{{', '.join(rendered)}}};\n")
            lam = (f"[&](std::size_t __i_{n}) -> {e.elem_cpp} "
                   f"{{ return __rep_{n}[__i_{n} % {k}]; }}")
        buf.write(f"{ind1}::tpy::array_from_index<{e.elem_cpp}, "
                  f"{e.array_size_cpp}>({lam});\n")
        buf.write(f"{stmt_ind}}})")
        return buf.getvalue()
    elems = ", ".join(_emit_expr(x, state) for x in e.elements)
    count = _emit_expr(e.count, state)
    if e.count_bigint:
        # repeat_range's count is int32_t; a BigInt count checks-converts.
        count = f"{count}.to_fixed_check<int32_t>()"
    range_expr = f"::tpy::repeat_range<{e.elem_cpp}>({count}, {{{elems}}})"
    if e.lazy:
        # Unmaterialized: the range object IS the value.
        return range_expr
    return f"::tpy::from_range<{e.result_cpp}>({range_expr})"


def _emit_none_check(e: THIRNoneCheck, state: _EmitState) -> str:
    """`::tpy::none_attr(p, "x")` / `none_item(xs)` / `none_operand(...)` /
    `none_call(h.cb)`: the runtime builds CPython's message from the short
    arguments sema recorded."""
    value = _emit_expr(e.value, state)
    use = e.use
    if use.kind is NoneUseKind.ATTR:
        return f"::tpy::none_attr({value}, {_cpp_str(use.attr)})"
    if use.kind is NoneUseKind.SUBSCRIPT:
        return f"::tpy::none_item({value})"
    if use.kind is NoneUseKind.CALL:
        return f"::tpy::none_call({value})"
    op = _cpp_str(use.op)
    if use.other is None:
        return f"::tpy::none_operand({op}, {value})"
    other = _cpp_str(use.other)
    if use.none_left:
        return f"::tpy::none_operand({value}, {op}, {other})"
    return f"::tpy::none_operand({other}, {op}, {value})"


def _cpp_str(text: 'str | None') -> str:
    return f'"{escape_cpp_string(text or "")}"'


def _emit_field_access(e: THIRFieldAccess, state: _EmitState) -> str:
    recv = _emit_expr(e.receiver, state)
    if isinstance(e.receiver, THIRUnaryArith):
        # A member access binds tighter than a prefix operator, whose render
        # carries no parentheses of its own: `(-(h)).a`.
        recv = f"({recv})"
    if e.deref_chain:
        base = (recv + deref_hops_cpp(e.is_arrow, e.deref_chain)
                + f".{e.field_cpp}")
        return f"(*{base})" if e.narrowed_deref else base
    base = f"{recv}{'->' if e.is_arrow else '.'}{e.field_cpp}"
    # Sema-narrowed Optional field: the storage stays std::optional<T>, so the
    # value read unwraps unconditionally.
    return f"(*{base})" if e.narrowed_deref else base


def _emit_subscript(e: THIRSubscript, state: _EmitState) -> str:
    recv = _emit_expr(e.receiver, state)
    if isinstance(unwrap_qualifiers(e.receiver.result_type), TupleType):
        # Tuple element read: the index is a normalized compile-time constant (a
        # THIRLiteral), so the C++ template argument is a bare non-negative
        # int (a value-scalar element, no lift).
        if not isinstance(e.index, THIRLiteral):
            raise THIRCodeGenError("tuple subscript index is not a THIRLiteral")
        get = f"std::get<{e.index.value}>({recv})"
        if e.elem_ref:
            # Generic val_or_ptr slot: read as a usable value/reference.
            get = f"::tpy::tuple_elem_ref({get})"
        if e.step_elem:
            get = f"::tpy::unwrap_ref({get})"
        return f"(*{get})" if e.deref else get
    # Container index/key lookup, rendered by the stamped variant: its
    # unchecked twin for an index proven in range, else its own binding. A
    # runtime-BigInt index arrives converted at the variant's key parameter
    # (sema's checked narrow, a `.to_fixed_check<int32_t>()` THIRCoerce).
    idx = _emit_expr(e.index, state)
    if e.record_getitem:
        # User-record operator[]: bare, no size_t cast (the operator takes the
        # user's declared key type).
        return f"{recv}[{idx}]"
    if e.bounds_safe and e.unchecked_getitem is not None:
        return _emit_bound_call(e.unchecked_getitem, recv, [idx])
    if e.bound_getitem is None:
        raise THIRCodeGenError("container subscript read without its "
                               "__getitem__ binding")
    return _emit_bound_call(e.bound_getitem, recv, [idx])


def _emit_fstring(e: THIRFString, state: _EmitState) -> str:
    # Assembled as a pure string function (the per-arg type dispatch is
    # already carried as wrap templates):
    # a pure-literal f-string renders as a std::string of the joined segments;
    # an interpolated one as std::format over the brace-escaped format string.
    # A literal segment embedding a NUL byte takes the explicit-length arms --
    # the const char* std::string ctor / std::format's consteval string_view
    # ctor would truncate via strlen.
    fmt_parts: list[str] = []
    raw_parts: list[str] = []  # without brace-escaping, for the pure-literal path
    raw_value = ""  # original (unescaped) literal content, for NUL detection
    decoded_fmt_parts: list[str] = []  # runtime view of the fmt string (NUL length)
    args: list[str] = []
    all_literal = True
    for part in e.parts:
        if isinstance(part, str):
            escaped = escape_cpp_string(part)
            raw_parts.append(escaped)
            raw_value += part
            fmt_parts.append(escaped.replace("{", "{{").replace("}", "}}"))
            decoded_fmt_parts.append(part.replace("{", "{{").replace("}", "}}"))
        else:
            all_literal = False
            # A constant format spec splices into the placeholder verbatim
            # (never brace-escaped or C++-escaped), in both the source and
            # runtime-length views.
            placeholder = ("{}" if part.format_spec is None
                           else "{:" + part.format_spec + "}")
            fmt_parts.append(placeholder)
            decoded_fmt_parts.append(placeholder)
            inner = _emit_expr(part.expr, state)
            args.append(inner if part.wrap is None
                        else expand_cpp_template(part.wrap, None, inner))
    if all_literal:
        joined = "".join(raw_parts)
        if "\x00" in raw_value:
            nbytes = len(raw_value.encode("utf-8"))
            return f'std::string("{joined}", {nbytes})'
        return f'std::string("{joined}")'
    fmt_str = "".join(fmt_parts)
    args_str = ", ".join(args)
    if "\x00" in raw_value:
        nbytes = len("".join(decoded_fmt_parts).encode("utf-8"))
        return (f'std::vformat(std::string_view{{"{fmt_str}", {nbytes}}}, '
                f'std::make_format_args({args_str}))')
    return f'std::format("{fmt_str}", {args_str})'


def _emit_str_slice(e: THIRStrSlice, state: _EmitState) -> str:
    # The slice arm: the resolved __getitem__ @cpp_template expanded over the
    # receiver and the slice argument -- a slice-typed variable index rendered
    # bare, or a BasicSlice/Slice initializer (stepped per the source syntax);
    # an absent bound renders std::nullopt.
    if e.index is not None:
        return expand_cpp_template(e.cpp_template, _emit_expr(e.receiver, state),
                                   _emit_expr(e.index, state))
    lo = _emit_expr(e.lower, state) if e.lower is not None else "std::nullopt"
    hi = _emit_expr(e.upper, state) if e.upper is not None else "std::nullopt"
    if e.stepped:
        step = _emit_expr(e.step, state) if e.step is not None else "std::nullopt"
        slice_arg = f"::tpy::Slice{{{lo}, {hi}, {step}}}"
    else:
        slice_arg = f"::tpy::BasicSlice{{{lo}, {hi}}}"
    return expand_cpp_template(e.cpp_template, _emit_expr(e.receiver, state), slice_arg)


def _union_plan_cpp(t: UnionType, steps: 'tuple[UnionStep, ...]') -> str:
    """The `::tpy::uc` plan spelling of `steps` over union `t`'s members: a
    uniform plan (`ref_all`, ...) where every alternative takes one op and
    none is a monostate, else one step per alternative."""
    ops = {st.value for st in steps}
    if len(ops) == 1 and not any(is_void_like_type(m) for m in t.members):
        return f"::tpy::uc::{ops.pop()}_all"
    return ("::tpy::uc::steps<"
            + ", ".join(f"::tpy::uc::{st.value}<{i}>"
                        for i, st in enumerate(steps)) + ">")


def _union_convert_target_cpp(t: UnionType, form: Form, is_const: bool) -> str:
    """The holder a union conversion builds: the pointer variant (its
    const-pointee spelling for a read borrow) or the storage union. Spelled
    fully qualified: it is the one type a body spells at a conversion, and
    a parameter or local of the body may carry a member's name."""
    with qualify_shadowed_nominals(scalars=True):
        if form is Form.BORROW:
            return (t.to_cpp_const_ptr_variant() if is_const
                    else t.to_cpp_ptr_variant())
        return t.to_cpp()


def _union_convert_cpp(t: UnionType, form: Form, is_const: bool,
                       holder: UnionType, steps: 'tuple[UnionStep, ...]',
                       operand: str) -> str:
    """`::tpy::union_convert<Target, Plan>(operand)`: the one render of a
    union conversion, its steps indexing the source's `holder`."""
    target = _union_convert_target_cpp(t, form, is_const)
    return (f"::tpy::union_convert<{target}, "
            f"{_union_plan_cpp(holder, steps)}>({operand})")


def _slot_lift_cpp(lift: 'THIRUnionSlotLift | None', slot: str) -> str:
    """A pointer-variant local's borrow of its storage slot `slot`."""
    if lift is None:
        raise THIRCodeGenError("a union slot local carries no slot lift")
    t = unwrap_qualifiers(lift.target)
    return _union_convert_cpp(t, Form.BORROW, lift.is_const, t, lift.steps,
                              slot)


def _emit_union_convert(e: THIRUnionConvert, state: _EmitState) -> str:
    # The steps index the source's holder, whose alternatives a narrowed
    # read keeps beyond the target's.
    return _union_convert_cpp(unwrap_qualifiers(e.result_type), e.form,
                              e.is_const, e.holder, e.steps,
                              _emit_expr(e.value, state))


def _emit_form_convert(e: THIRFormConvert, state: _EmitState) -> str:
    # Form lifts in both directions. optional_to_ptr's const overload is
    # auto-selected by the optional's own const-ness, so is_const here is
    # carried for other families, not the rendered helper. A pairing no arm
    # below covers is a THIRCodeGenError, not a silent passthrough.
    inner = _emit_expr(e.value, state)
    t = unwrap_qualifiers(e.result_type)
    if e.from_fresh:
        # A fresh optional held for a generic `T | None` parameter: the
        # trait form points into it or takes its value, as a fresh trait
        # local's first binding does.
        return (f"::tpy::opt_from_fresh<{generic_opt_trait_cpp(t, e.is_const)}>"
                f"({inner})")
    if e.form is Form.BORROW:
        # An open `T` into an open `T | None` parameter or a tuple element's
        # `val_or_ptr_t<T>`: the instantiation decides the value or the
        # address-of.
        spelled = (pointer_trait_cpp(e.trait.value, e.is_const)
                   if e.trait is not None else None)
        arg_t = (unwrap_qualifiers(t.inner)
                 if e.trait is TraitAbi.OPT_VAL_OR_PTR and isinstance(t, OptionalType)
                 else t if e.trait is TraitAbi.VAL_OR_PTR and isinstance(t, TypeParamRef)
                 else None)
        if spelled is not None and arg_t is not None:
            if e.open_t_handoff:
                inner = OpenTSink.PASS.render(arg_t.to_cpp_tag(), inner,
                                              last=e.open_t_last,
                                              slot_last=e.open_slot_last,
                                              handoff=True)
            elif e.open_t_last:
                inner = OpenTSink.PASS.render(arg_t.to_cpp_tag(), inner,
                                              last=True,
                                              slot_last=e.open_slot_last)
            elif e.open_slot_last:
                inner = open_local_last_cpp(arg_t.to_cpp_tag(), inner)
            return f"::tpy::to_val_or_ptr<{spelled}<{arg_t.to_cpp_tag()}>>({inner})"
        # F1 Optional[ref] read: `std::optional<T>` lvalue -> `T*`.
        if isinstance(t, OptionalType):
            return f"::tpy::optional_to_ptr({inner})"
        # An owned str / bytes buffer -> its family's view (the parameter
        # form a concrete str / bytes parameter takes).
        if has_view_param_form(t):
            return f"{t.to_cpp_param_type()}({inner})"
        # F2a plain non-value lvalue -> reseatable `T*` pointer-local: address-of.
        if is_plain_nonvalue(t):
            return f"&({inner})"
    elif e.form is Form.STORAGE:
        if e.trait is TraitAbi.YIELD_SLOT and e.open_slot_last:
            # An open-result local's last use (`open_slot_last`): the step
            # converts from what `open_local_last` hands it.
            return open_local_last_cpp(t.to_cpp_tag(), inner)
        if e.trait is TraitAbi.YIELD_SLOT:
            # A frame local at its last use into an open-`T` yield slot: the
            # instantiation moves a value in or lends a reference.
            elem = f"const {t.to_cpp_tag()}" if e.is_const else t.to_cpp_tag()
            return f"::tpy::yield_from_local<{elem}>({inner})"
        if e.base_copy:
            # `move`: the value is an rvalue the base part moves out of.
            ref = "&&" if e.move else "&"
            const = "" if e.move else "const "
            return f"static_cast<{const}{t.to_cpp()}{ref}>({inner})"
        # borrow `T*` -> storage `std::optional<T>` (write/return direction). An
        # owned source at last use moves (`ptr_to_optional_move`, F2e); a
        # non-owning borrow copies (`ptr_to_optional`, F2b/F2c). `move` is set
        # by lowering from the `movable_locals` + last-use facts.
        if isinstance(t, OptionalType):
            if t.uses_generic_param_trait():
                # A generic `T | None` slot -- the storage Optional, or the
                # trait form a result or local holds (`trait`): the source
                # may be either form, so the lift is the runtime helper that
                # converts both.
                helper = ("to_opt_form_move" if e.move
                          else "to_opt_form")
                dest = (generic_opt_trait_cpp(t, e.is_const)
                        if e.trait is TraitAbi.OPT_VAL_OR_PTR else t.to_cpp())
                return f"::tpy::{helper}<{dest}>({inner})"
            helper = "ptr_to_optional_move" if e.move else "ptr_to_optional"
            return f"::tpy::{helper}({inner})"
        # S1/S6 str+bytes slices: a view-form source (string_view / span) into
        # an owned storage sink (decl init / return) copies via the family's
        # owned constructor -- `std::string(x)` / `::tpy::Bytes(x)` -- the
        # view->owned construction being explicit, spelled through the shared
        # `view_to_owned_conv` helper. The materializing str-family coercions
        # (strview_to_str / str_to_string / strview_to_string) lower here too:
        # the cross-type respelling is family-internal, the emit identical --
        # `String` is the same owned std::string spelled as a distinct type.
        # An explicit `materialize` (set at lowering, where the view-vs-object
        # meaning is decided) overrides the family derivation -- bytearray's
        # view copy takes this branch only via the explicit True (see the
        # node docstring); an explicit False falls through to the object
        # move/copy arm below.
        if e.materialize is True or (e.materialize is None
                                     and (is_str_type(t) or is_string_type(t)
                                          or is_bytes_type(t))):
            return f"{view_to_owned_conv(t)}({inner})"
        # An open-`T` storage sink: the value arrives in the instantiation's
        # PARAMETER form, which for `str` / `bytes` is a view over the storage
        # form the sink spells, so the construction is explicit and keyed on
        # `T` alone. `param_to_return` is the return sink's sibling -- it must
        # not copy at a reference-typed instantiation, where `val_or_ref_t<T>`
        # is `T&`. An `Own[T]` param at its last use MOVES instead
        # (`own_param_t<T>` is already the storage form).
        if isinstance(t, TypeParamRef):
            if e.move:
                return f"std::move({inner})"
            return e.open_t_sink.render(t.to_cpp_tag(), inner, e.open_t_last,
                                        e.open_slot_last,
                                        handoff=e.open_t_handoff)
        # A plain non-value record/container slot (a field write / MIL cell):
        # the storage sink consumes the source directly -- `std::move(v)` for
        # an owned source at its last use, the bare render (a copy) otherwise.
        # The record sibling of the TypeParamRef arm; both spell inline with
        # no runtime helper.
        if is_plain_nonvalue(t):
            return f"std::move({inner})" if e.move else inner
    raise THIRCodeGenError(
        f"unhandled THIRFormConvert: {type(t).__name__} {e.value.form}->{e.form}")


def _emit_lent(lent: THIRLent, holder: str, state: _EmitState, *,
               deref: bool = True) -> str:
    """A held tuple lent element by element, its read named by the
    holder's spelling: through the pointer or iterator `holder` (`deref`),
    else the holder's own expression."""
    state.temps.name_read(lent.read_id, f"(*{holder})" if deref else holder)
    return _emit_expr(lent.lent, state)


def _tuple_literal_cpp(e: THIRTupleLiteral, state: _EmitState) -> str:
    """The spelled tuple render (`std::tuple<...>{e1, e2}`): the slot's
    borrow form where the literal spells one (`spelled`), else its storage
    `result_type`. A single-element tuple parenthesizes instead (GCC
    brace-init ambiguity with std::tuple constructors in C++23)."""
    elems = ", ".join(_emit_expr(x, state) for x in e.elements)
    if e.spelled is not None:
        t = unwrap_qualifiers(e.spelled)
        cpp_type = t.to_cpp_return_const() if e.spelled_const else t.to_cpp_return()
    else:
        cpp_type = unwrap_qualifiers(e.result_type).to_cpp()
    if len(e.elements) == 1:
        return f"{cpp_type}({elems})"
    return f"{cpp_type}{{{elems}}}"


def _slot_decl(state: '_EmitState', slot_cpp: str) -> tuple[str, str]:
    """A fresh rebind slot's spelling and declared type,
    `static __global_slot_N` at module scope."""
    slot = f"{state.slot_prefix}_{state.next_slot()}"
    return slot, f"{state.slot_static}std::optional<{slot_cpp}>"


def _own_slot(state: '_EmitState', own_slot: 'THIRRebindSlot | None') -> str:
    """The spelling of the slot a write fills (`own_slot`), named at its
    first fill; its body declares it before its anchor statement."""
    assert own_slot is not None, "a slot write the lowering never stamped"
    named = state.own_slot_names.get(own_slot)
    if named is not None:
        return named[0]
    assert state.hoist_drainable, (
        "an OWN rebind slot reached a non-draining leaf emitter")
    named = state.own_slot_names[own_slot] = _slot_decl(state, own_slot.cpp)
    return named[0]


def _rvalue_reseat_expr(name: str, val_cpp: str, state: '_EmitState', *,
                        fill: 'WriteFill | None', own_cpp: 'str | None' = None,
                        own_slot: 'THIRRebindSlot | None' = None,
                        frame_slot: 'str | None' = None) -> str:
    """The expression of an rvalue reseat of pointer-local `name`: into a
    slot private to the site -- `frame_slot`, the resumable frame field the
    prescan reserved for it, else the one the write's `own_slot_cpp`
    (`own_cpp`) asks for -- or, with neither, in place through the
    pointer."""
    slot = frame_slot
    if slot is None:
        if own_cpp is None:
            return f"(*{name}) = {val_cpp}"
        slot = _own_slot(state, own_slot)
    return f"{name} = {own_slot_fill(slot, val_cpp, fill)}"


def _rvalue_reseat(out: TextIO, indent: str, name: str, val_cpp: str,
                   state: '_EmitState', *, fill: 'WriteFill | None',
                   own_cpp: 'str | None' = None,
                   own_slot: 'THIRRebindSlot | None' = None,
                   frame_slot: 'str | None' = None) -> None:
    """`_rvalue_reseat_expr` as a statement."""
    write = _rvalue_reseat_expr(name, val_cpp, state, fill=fill,
                                own_cpp=own_cpp, own_slot=own_slot,
                                frame_slot=frame_slot)
    out.write(f"{indent}{write};\n")


def binding_write_parts(
        stmt: 'THIRPtrLocalRebind | THIRAssign | THIRStrAppend',
        state: '_EmitState') -> list[str]:
    """The write of a binding (`p = src`, re-pointing, refilling a slot) as
    the expressions it evaluates in order: one statement each in a body, the
    comma-joined operands of a walrus that is the same write
    (`THIRWalrus.write`). Its value renders, with any temporaries it
    registers, before the caller flushes them. Only a write that declares a
    local of its own (`declares_local`) has no expression form."""
    if isinstance(stmt, THIRStrAppend):
        # `t += v` -- the str in-place append (the `+=` statement and the
        # `x = x + y` peephole share it); a str-FIELD append writes its
        # lowered lvalue (`recv.field += v`).
        tgt = (_emit_expr(stmt.target_expr, state)
               if stmt.target_expr is not None
               else binding_cpp_name(stmt.target, stmt.binding))
        return [f"{tgt} += {_emit_expr(stmt.value, state)}"]
    if isinstance(stmt, THIRPtrLocalRebind):
        name = binding_cpp_name(stmt.name, stmt.binding)
        if stmt.kind is PtrSlotKind.FRAME_RVALUE:
            # Resumable frame-field slot reseat: emplace-assign the field
            # and re-point the pointer in one expression
            # (`saved = &*(__ptr_slot_fN = Point(9));`, over the prescanned
            # frame field).
            value_cpp = _emit_expr(stmt.value, state)
            if stmt.open_reseat is not None:
                return [f"::tpy::reseat_result<{stmt.open_reseat}>("
                        f"{name}, {stmt.val_cpp}, {value_cpp})"]
            return [_rvalue_reseat_expr(name, value_cpp, state,
                                        fill=stmt.fill,
                                        frame_slot=stmt.val_cpp)]
        if stmt.kind is PtrSlotKind.DYN_PROTOCOL:
            # @dynamic rebind: a FRESH hoisted optional slot per reseat (a
            # distinct concrete/adapter type per target). `val_cpp` carries
            # the slot (concrete/adapter) spelling. At module-init scope the
            # slot spells `static std::optional<T> __global_slot_N;`, so
            # protocol GLOBALS share this arm.
            slot, val_cpp = _dyn_hoisted_slot(stmt.val_cpp, stmt.value, state)
            return [f"{slot}.emplace({val_cpp})", f"{name} = &*{slot}"]
        if stmt.kind is PtrSlotKind.DYN_PROTOCOL_ERASED:
            # `p2 = p1` where p1 is already erased: re-alias, no slot (the deref'd
            # source renders its own parens).
            return [f"{name} = &{_emit_expr(stmt.value, state)}"]
        if stmt.kind is PtrSlotKind.PTR_ADDR:
            # The returned lvalue can borrow backing declared before this write.
            value_cpp = _emit_expr(stmt.value, state)
            # An element a tuple holds as a pointer is already the address.
            addr = (value_cpp if stmt.value.reads_raw_pointer
                    else f"&({value_cpp})")
            return [f"{name} = {addr}"]
        if stmt.kind is PtrSlotKind.GLOBAL_HOIST_RVALUE:
            # Write of a HOISTED pointer-slot global: the slot is
            # re-assignable, so it rides the hoist lines as a
            # `static std::optional<T> __global_slot_N;` and the write lifts
            # through it. No assert_local_slot -- the hoist line spells the
            # scope's own prefix + static, like RECORD_HOISTED. The first
            # write and every OWN reseat allocate a slot of their own; an
            # IN_PLACE reseat writes through the pointer.
            val_cpp = _emit_expr(stmt.value, state)
            _witness("top_level.global_hoist_slot")
            return [_rvalue_reseat_expr(name, val_cpp, state,
                                        fill=stmt.fill,
                                        own_cpp=stmt.own_slot_cpp,
                                        own_slot=stmt.own_slot)]
        if stmt.kind is PtrSlotKind.GLOBAL_NULL:
            _witness("top_level.global_null")
            return [f"{name} = nullptr"]
        if stmt.kind is PtrSlotKind.GLOBAL_PTR_COPY:
            # Source is another pointer-slot global: already a `T*`, so the
            # write copies the raw pointer (NOT the value-position deref).
            _witness("top_level.global_ptr_copy")
            return [f"{name} = {stmt.value.name_cpp}"]
        if stmt.kind is PtrSlotKind.GLOBAL_REBIND:
            # Later rvalue write of a pointer-slot global: IN_PLACE writes
            # through the pointer into whichever static slot it aims at;
            # OWN takes a static slot of its own. A slot whose type the
            # lowering could not spell (`static auto`, the structural-
            # protocol iterator flavor) has no OWN form and writes in place.
            val_cpp = _emit_expr(stmt.value, state)
            _witness("top_level.global_slot_reuse")
            return [_rvalue_reseat_expr(name, val_cpp, state,
                                        fill=stmt.fill,
                                        own_cpp=stmt.own_slot_cpp,
                                        own_slot=stmt.own_slot)]
        raise THIRCodeGenError(f"unhandled pointer-local write {stmt.kind}")
    # A THIRAssign: target is a THIRName (`x = ...`) or, for F2b, a
    # THIRFieldAccess (`recv.field = ...` / `recv->field = ...`); _emit_expr
    # renders both. An F2d rebind-slot pointer-local reseat reuses its
    # optional slot: `p = &*::tpy::slot_write(__slot_N, <rvalue>);`.
    if (stmt.fill is WriteFill.WRITE and stmt.rebind_storage is None
            and isinstance(stmt.target, THIRName)):
        # A hoisted owning optional (`optional_storage_write`): the
        # helper assigns an assignable payload, rebuilds one without.
        v = _emit_expr(stmt.value, state)
        return [_slot_write_cpp(stmt.target.name_cpp, v, stmt.fill)]
    if stmt.btuple_lent is not None and isinstance(stmt.target, THIRName):
        # Owning-call reseat of a nullable borrow-tuple local: emplace
        # into the binding's owning slot, then take the payload lent
        # element by element under the optional spelling.
        v = _emit_expr(stmt.value, state)
        slot = _own_slot(state, stmt.own_slot)
        _witness("btuple.reseat_emplace_emit")
        return [f"{slot}.emplace({v})",
                f"{stmt.target.name_cpp} = "
                f"{stmt.btuple_opt_cpp}"
                f"{{{_emit_lent(stmt.btuple_lent, slot, state)}}}"]
    if stmt.fill is not None and stmt.rebind_storage is not None:
        return _fresh_write_parts(stmt, state)
    if stmt.rebind_storage is not None:
        # Rvalue reseat of a pointer-local: sema's alias-rebind verdict
        # picks the storage. IN_PLACE destroys the superseded object
        # here (CPython's drop point); OWN keeps it alive for the loan
        # that still points at it.
        assert isinstance(stmt.target, THIRName)
        value_cpp = _emit_expr(stmt.value, state)
        if stmt.open_reseat is not None:
            # An open-`T` result: a reference instantiation's re-points the
            # local, a by-value one's lands in the slot it points at.
            slot = _own_slot(state, stmt.own_slot)
            return [f"::tpy::reseat_result<{stmt.open_reseat}>("
                    f"{stmt.target.name_cpp}, {slot}, "
                    f"{value_cpp})"]
        return [_rvalue_reseat_expr(stmt.target.name_cpp,
                                    value_cpp, state, fill=stmt.fill,
                                    own_cpp=stmt.own_slot_cpp,
                                    own_slot=stmt.own_slot)]
    # Receiver eval (class-constant writes) renders first, then the
    # value (its arg temps flush before the line); targets are
    # names/field lvalues that never register temps.
    _emit_held(stmt.held, state)
    recv_cpp = (_emit_expr(stmt.recv_eval, state)
                if stmt.recv_eval is not None else None)
    target_cpp = _emit_expr(stmt.target, state)
    value_cpp = _emit_expr(stmt.value, state)
    parts = []
    if recv_cpp is not None:
        if stmt.recv_wrap is not None:
            recv_cpp = stmt.recv_wrap.format(recv_cpp)
        parts.append(recv_cpp)
    parts.append(f"{target_cpp} = {value_cpp}")
    return parts


def _fresh_write_parts(stmt: 'THIRAssign', state: '_EmitState') -> list[str]:
    """A pointer-family local's write through storage of its own
    (`THIRAssign.fill`): the storage takes the value as its fill says, and
    the local re-points at what it holds (`relift`)."""
    assert isinstance(stmt.target, THIRName)
    name = stmt.target.name_cpp
    value_cpp = _emit_expr(stmt.value, state)
    if stmt.writes_in_place:
        return [f"(*{name}) = {value_cpp}"]
    if stmt.inline_slot:
        # Declared at the write, in the write's own block.
        n = state.assert_local_slot() or state.next_slot()
        return [f"{stmt.slot_cpp} __slot_{n} = {value_cpp}",
                f"{name} = {_slot_lift_cpp(stmt.slot_lift, f'__slot_{n}')}"]
    slot = (stmt.frame_slot if stmt.frame_slot is not None
            else _own_slot(state, stmt.own_slot))
    if stmt.fill is WriteFill.EMPLACE:
        assert stmt.relift is SlotLift.VARIANT
        return [f"{slot}.emplace({value_cpp})",
                f"{name} = {_slot_lift_cpp(stmt.slot_lift, f'*{slot}')}"]
    if stmt.relift is SlotLift.OPTIONAL:
        return [f"{name} = ::tpy::optional_to_ptr("
                f"{_slot_write_cpp(slot, value_cpp, stmt.fill)})"]
    if stmt.relift is SlotLift.OPT_TRAIT:
        return [f"::tpy::opt_write_fresh({name}, {slot}, {value_cpp})"]
    return [f"{name} = {own_slot_fill(slot, value_cpp, stmt.fill)}"]


def _emit_slot_pointer(out: TextIO, indent: str, cpp: str, name: str,
                       val_cpp: str, state: '_EmitState', *,
                       hoisted: bool = False, const: bool = False,
                       fill: 'WriteFill | None' = None) -> None:
    """The first binding of a rebound reference local: its object lands in
    a slot of its own, which the pointer aims at -- `T __slot_N = v;` and
    `T* name = &__slot_N;` -- so a rebind re-points the pointer and an
    alias keeps the object. A `hoisted` slot is declared at the body's top
    (an alias of it is kept across loop passes) and each pass refills it
    (`T* name = &*::tpy::slot_write(__slot_N, v);`)."""
    cpfx = "const " if const else ""
    if hoisted:
        n = state.next_slot()
        assert state.hoist_drainable, (
            "a hoisted slot reached a non-draining leaf emitter")
        state.hoist_lines.append(
            f"{state.slot_static}std::optional<{cpp}> "
            f"{state.slot_prefix}_{n};")
        fill_cpp = own_slot_fill(f"{state.slot_prefix}_{n}", val_cpp, fill)
        out.write(f"{indent}{cpfx}{cpp}* {name} = {fill_cpp};\n")
        return
    state.assert_local_slot()
    n = state.next_slot()
    out.write(f"{indent}{cpp} __slot_{n} = {val_cpp};\n")
    out.write(f"{indent}{cpfx}{cpp}* {name} = &__slot_{n};\n")


def frame_with_pointer_bind(target: str, enter_cpp: str,
                            field: 'str | None',
                            fill: 'WriteFill | None') -> str:
    """The bind of a pointer-form frame `with ... as` target: a by-value
    `__enter__()` result written into the item's own frame `field` (the
    ptr-slot prescan's) as `fill` says, a lent one aimed at (REPOINT)."""
    value = (own_slot_fill(field, enter_cpp, fill)
             if fill is not WriteFill.REPOINT else f"&({enter_cpp})")
    return f"{target} = {value};"


def _dyn_hoisted_slot(slot_cpp: str, value: 'THIRExpr',
                      state: '_EmitState') -> tuple[str, str]:
    """A @dynamic binding's own `std::optional<slot_cpp>` slot, declared at
    the body's top (drawn before the value renders), and the value's C++."""
    n = state.next_slot()
    val_cpp = _emit_expr(value, state)
    # Backstop: this hoist has no drain point in a leaf emitter; lowering
    # defers generator/async bodies, so reaching here undrainable is a bug.
    assert state.hoist_drainable, (
        "a @dynamic slot hoist reached a non-draining leaf emitter")
    slot = f"{state.slot_prefix}_{n}"
    state.hoist_lines.append(
        f"{state.slot_static}std::optional<{slot_cpp}> {slot};")
    return slot, val_cpp


def own_slot_fill(slot: str, val_cpp: str, fill: 'WriteFill | None') -> str:
    """The address of `val_cpp` landed in an OWN reseat's `slot`, which a
    rebound pointer local re-points at."""
    return f"&*{_slot_write_cpp(slot, val_cpp, fill)}"


def _slot_write_cpp(slot: str, val_cpp: str, fill: 'WriteFill | None') -> str:
    """`val_cpp` written into owning optional `slot` as its decided fill:
    through `::tpy::slot_write`, or a bare brace's assignment."""
    assert fill in (WriteFill.WRITE, WriteFill.ASSIGN), fill
    if fill is WriteFill.ASSIGN:
        return f"({slot} = {val_cpp})"
    return f"::tpy::slot_write({slot}, {val_cpp})"


def _emit_hoist_decls(out: TextIO, indent: str, stmt: THIRStmt,
                      state: '_EmitState') -> None:
    """A compound statement's hoisted predeclarations."""
    for decl in stmt.hoist_decls:
        out.write(f"{indent}{decl.cpp_type} {decl.cpp_name}{decl.init};\n")


def _emit_tuple_target(out: TextIO, indent: str, stmt: THIRTupleUnpack,
                       tmp: str, state: '_EmitState') -> None:
    """The element writes of a tuple-target unpack, after its holder line:
    each owned element is the scalar reference local at this site, so the
    first binding gives it the site's slot and a later one reseats the
    element pointer as `_rvalue_reseat` does a scalar's."""
    assert stmt.tuple_target is not None
    name = _emit_expr(stmt.tuple_target, state)
    inits: list[str] = []
    for t in stmt.elem_targets:
        get = f"std::get<{t.index}>({tmp})"
        lhs = f"std::get<{t.index}>({name})"
        if t.bind is TupleElemBind.OWNED and t.storage is None:
            assert t.slot_cpp is not None
            slot = state.global_slot()
            out.write(f"{indent}{state.slot_static}{t.slot_cpp} {slot} = "
                      f"std::move({get});\n")
            value = f"&{slot}"
        elif t.bind is TupleElemBind.OWNED:
            _rvalue_reseat(out, indent, lhs, f"std::move({get})", state,
                           fill=t.fill, own_cpp=t.own_slot_cpp,
                           own_slot=t.own_slot, frame_slot=t.field)
            continue
        elif t.bind is TupleElemBind.BORROW:
            value = get
        else:
            value = f"std::move({get})"
        if stmt.tuple_decl_cpp is not None:
            inits.append(value)
        else:
            out.write(f"{indent}{lhs} = {value};\n")
    if stmt.tuple_decl_cpp is not None:
        out.write(f"{indent}{stmt.tuple_decl_cpp} {name}{{{', '.join(inits)}}};\n")


def _emit_expr(e: THIRExpr, state: _EmitState) -> str:
    if e.qualified_spelling:
        with qualify_shadowed_nominals(scalars=True):
            return _emit_expr_node(e, state)
    return _emit_expr_node(e, state)


def _emit_expr_node(e: THIRExpr, state: _EmitState) -> str:
    if isinstance(e, THIRName):
        # `deref`: a pointer-local read in a value position (a record call
        # arg) renders `(*p)`. A pre-spelled native/imported global (`cpp`)
        # renders verbatim -- `qualify_native_name` / `imported_variable_cpp`
        # output is already spelled, never escaped.
        name = (e.cpp if e.cpp is not None
                else state.name_cpp.get(e.name) or e.name_cpp)
        if (e.deref and state.frame_shadow_probe is not None
                and state.frame_shadow_probe(e.name)):
            return name
        return f"(*{name})" if e.deref else name
    if isinstance(e, THIRSelf):
        return f"(*{e.cpp})" if e.deref else e.cpp
    if isinstance(e, THIRLiteral):
        return _emit_literal(e)
    if isinstance(e, THIRDefaultConstruct):
        if e.none:
            if e.cpp_type is None:
                if state.slot_cpp is None:
                    raise THIRCodeGenError(
                        "internal error: the None of a slot rendered with no "
                        "slot type given")
                return none_of_cpp(state.slot_cpp)
            return none_of_cpp(e.cpp_type)
        return f"{e.cpp_type}{{}}"
    if isinstance(e, THIRStrLiteral):
        lit = cpp_string_literal_expr(e.value)
        # The view over the literal's static storage, where the position
        # needs the literal typed (a C string literal carries its NUL, which
        # the view trims).
        return f"std::string_view({lit})" if e.form is Form.BORROW else lit
    if isinstance(e, THIRBytesLiteral):
        # The owned/view verdict was decided at lowering from the sink and
        # rides the form tag (see the node's doc); an empty view literal
        # spells the bare `::tpy::BytesView{}`.
        if e.form is Form.STORAGE:
            return cpp_bytes_literal_owned(e.value)
        if not e.value:
            return "::tpy::BytesView{}"
        return cpp_bytes_literal_span(e.value)
    if isinstance(e, THIRFString):
        return _emit_fstring(e, state)
    if isinstance(e, THIRCharLiteral):
        # A char-targeted str literal (compare operand opposite a char, a
        # char-annotated decl init, a char-slot call arg).
        return f"'{escape_cpp_char(e.value)}'"
    if isinstance(e, THIRWalrus) and e.write is not None:
        # The plain assignment's write, as the operands of a comma
        # expression, then the value read back out; a first binding
        # pre-declares the local it writes.
        if e.cpp_type is not None:
            state.temps.declare_named(e.cpp_name, e.cpp_type, init=e.init,
                                      suffix=e.placeholder)
        parts = binding_write_parts(e.write, state)
        if e.write_is_read and len(parts) == 1:
            # The assignment expression already evaluates to the read.
            return f"({parts[0]})"
        if e.read is not None:
            parts.append(_emit_expr(e.read, state))
        else:
            parts.append(f"*{e.cpp_name}" if e.tail == "deref"
                         else e.cpp_name)
        return "(" + ", ".join(parts) + ")"
    if isinstance(e, THIRWalrus):
        # The per-class walrus render (see the node doc); the first binding
        # registers its `type name[ = init];` pre-decl on the sink's named
        # row, which the enclosing statement / loop-head / lambda flush
        # places.
        if e.cpp_type is not None:
            state.temps.declare_named(e.cpp_name, e.cpp_type, init=e.init,
                                      suffix=e.placeholder)
        v = _emit_expr(e.value, state)
        if e.emplace_cpp is not None:
            # frame_slot<T> write: a bare brace-init needs its type prefix to
            # bind to emplace's forwarding ref (`typed_brace_init`, shared
            # with the frame-slot statement write).
            if v.startswith("{"):
                v = f"{e.emplace_cpp}{v}"
            return f"{e.cpp_name}.emplace({v})"
        if e.slot_cpp is not None:
            # Reassigned borrow-tuple: the binding's one owning slot, filled
            # and then lent element by element.
            slot = _own_slot(state, e.own_slot)
            v = f"({slot}.emplace({v}), {_emit_lent(e.lent, slot, state)})"
        if e.fill_cpp is not None:
            v = own_slot_fill(_own_slot(state, e.own_slot), v, e.fill)
        elif e.fill is WriteFill.WRITE:
            # The walrus's own owning optional, written through the helper.
            write = _slot_write_cpp(e.cpp_name, v, e.fill)
            if e.tail == "deref":
                return f"({write}, *{e.cpp_name})"
            return f"({write})"
        if e.addr_of:
            v = f"&({v})"
        if e.tail == "deref":
            return f"({e.cpp_name} = {v}, *{e.cpp_name})"
        if e.tail == "name":
            return f"({e.cpp_name} = {v}, {e.cpp_name})"
        return f"({e.cpp_name} = {v})"
    if isinstance(e, THIRIsinstance):
        # Over value/pointer variants: one
        # holds_alternative per check member, OR-joined and parenthesized for
        # the multi-member (tuple / inline-union) form.
        variant = _emit_expr(e.subject, state)
        if e.wrapper:
            variant = f"{_subject_atom(e.subject, variant)}.value"
        if e.alt_index is not None:
            return f"({_subject_atom(e.subject, variant)}.index() == {e.alt_index})"
        if len(e.member_cpps) == 1:
            return f"std::holds_alternative<{e.member_cpps[0]}>({variant})"
        return f"::tpy::holds_any<{', '.join(e.member_cpps)}>({variant})"
    if isinstance(e, THIRDynCast):
        arg = _emit_expr(e.subject, state)
        if e.address_of:
            arg = "&" + _subject_atom(e.subject, arg)
        return e.cpp_template.replace("{0}", arg)
    if isinstance(e, THIRDynIsinstance):
        # The C++17 if-init form: the whole `init; cond` sits inside the if's
        # own parens (the `{init_clause}{cond}` composition).
        return (f"{e.decl_cpp} {e.ptr_local} = {_emit_expr(e.cast, state)}; "
                f"({e.ptr_local} != nullptr)")
    if isinstance(e, THIRDynIsinstanceMulti):
        return (f"::tpy::isinstance_any_of<{', '.join(e.member_cpps)}>"
                f"({_emit_expr(e.subject, state)})")
    if isinstance(e, THIRAnyIsinstance):
        # The shared composition (any_isinstance_check) -- one spelling for
        # every Any-typed isinstance check.
        subject = _emit_expr(e.subject, state)
        if len(e.member_cpps) == 1:
            subject = _subject_atom(e.subject, subject)
        return any_isinstance_check(subject, e.member_cpps)
    if isinstance(e, THIRNarrowedRead):
        # A compound-condition read of the narrowed subject: the bare get, no
        # alias yet -- the ptr-variant deref parenthesizes for member access.
        get = (f"std::get<{e.alt_index}>({e.variant_cpp})"
               if e.alt_index is not None
               else f"std::get<{e.member_cpp}>({e.variant_cpp})")
        return f"(*{get})" if e.member_pointer else get
    if isinstance(e, THIRFieldAccess):
        if e.as_lvalue:
            return f"::tpy::as_lvalue({_emit_field_access(e, state)})"
        return _emit_field_access(e, state)
    if isinstance(e, THIRSubscript):
        return _emit_subscript(e, state)
    if isinstance(e, THIRNoneCheck):
        return _emit_none_check(e, state)
    if isinstance(e, THIRStrSlice):
        return _emit_str_slice(e, state)
    if isinstance(e, THIRFormConvert):
        return _emit_form_convert(e, state)
    if isinstance(e, THIRUnionConvert):
        return _emit_union_convert(e, state)
    if isinstance(e, THIRBinOp):
        return _emit_binop(e, state)
    if isinstance(e, THIRHold):
        return _emit_hold(e, state)
    if isinstance(e, THIRUnaryNot):
        # The `!` arm over a bool operand, whose truthiness render is the
        # plain value render. A pointer-repr Optional borrow name's truthiness
        # render is the bare `T*`, so the same wrap serves `not p` too.
        return f"(!({_emit_expr(e.operand, state)}))"
    if isinstance(e, THIRUnaryArith):
        # The resolved-dunder tail: expand the operator template
        # (`{self}` = operand) -- neg/pos/invert, checked or bare per the
        # method's own template.
        return _expand_op_template(e.cpp_template, e.result_type,
                                   _emit_expr(e.operand, state))
    if isinstance(e, THIRMembership):
        # The resolved_contains arm: `(recv.contains(needle))`, the
        # negation wrapping the already-parenthesized find expr.
        if e.free_function:
            # A runtime free function: `[!]fn(recv, needle)`, the bare
            # `::tpy::seq_contains` when none was resolved. ONE spelling for
            # every needle kind: the sequence helper's own legs decide whether
            # identity is observable, so an open-`T` needle gets the right
            # answer at each instantiation.
            fn = (qualify_native_name(e.method_cpp) if e.method_cpp
                  else "::tpy::seq_contains")
            call = (f"{fn}({_emit_expr(e.receiver, state)}, "
                    f"{_emit_expr(e.needle, state)})")
            return f"!{call}" if e.negate else call
        if e.iter_loop:
            # The universal `__iter__`+`__next__` statement-expression loop
            # (no `__contains__`, not native-iterable); negation a `!` prefix.
            # The needle is the read of the hold around it.
            lhs = _emit_expr(e.needle, state)
            recv = _emit_expr(e.receiver, state)
            state.temps.statement_expression()
            loop = (f"({{ auto&& __itr = ::tpy::__iter__({recv}); "
                    f"bool __found = false; "
                    f"for (;;) {{ auto __r = __itr.__next__(); "
                    f"if (!__r.has_value()) break; "
                    f"if (::tpy::unwrap_ref(*__r) == {lhs}) "
                    f"{{ __found = true; break; }} }} "
                    f"__found; }})")
            return f"!{loop}" if e.negate else loop
        inner = (f"({_emit_expr(e.receiver, state)}.{e.method_cpp}"
                 f"({_emit_expr(e.needle, state)}))")
        return f"(!{inner})" if e.negate else inner
    if isinstance(e, THIRStrMembership):
        # The str `.find()` arm: `(s.find(needle) != npos)`, or
        # `== npos` for `not in`. A str-literal receiver wraps in string_view
        # (C string literals lack `.find`).
        recv = _emit_expr(e.receiver, state)
        if e.wrap_receiver_sv:
            recv = f"std::string_view({recv})"
        op = "==" if e.negate else "!="
        needle = _emit_expr(e.needle, state)
        return f"({recv}.find({needle}) {op} std::string::npos)"
    if isinstance(e, THIRTupleMembership):
        # The tuple-literal `in` arm: an OR-chain of `==` compares.
        left = _emit_expr(e.left, state)
        elems = [_emit_expr(el, state) for el in e.elements]
        conditions = [f"({left} == {el})" for el in elems]
        joined = " || ".join(conditions) if conditions else "false"
        if e.negate:
            return f"(!({joined}))" if len(conditions) > 1 else f"(!{conditions[0]})"
        return f"({joined})"
    if isinstance(e, THIRValueSelect):
        # Value-position and/or: the LHS renders (and hoists) FIRST, so it
        # takes the lower temp numbers; the RHS render sits inside the ternary
        # branch (its EVALUATION is lazy at runtime -- an RHS-nested temp would
        # hoist above the ternary, but no admitted RHS shape carries one).
        if e.truth is not None:
            # The test evaluates the held operand; the chosen arm reads it
            # again (`lhs_held`).
            truthy = _emit_expr(e.truth, state)
            lhs_again = _emit_expr(e.lhs_held if e.lhs_held is not None
                                   else e.lhs, state)
        else:
            lhs_r = _emit_expr(e.lhs, state)
            lhs_again = (lhs_r if e.lhs_held is None
                         else _emit_expr(e.lhs_held, state))
            # An always-true LHS is already evaluated (a bare name or the
            # hoisted temp), so the fold keeps the bare literal -- unlike
            # THIRTruthy's operand-effect wrap.
            truthy = "true" if e.always_true else lhs_r
        # The RHS evaluates lazily inside its branch: deferred temps bank
        # into the region and splice ahead of the operand.
        with _lazy_region(state, e.rhs) as _rhs_region:
            rhs_r = _emit_expr(e.rhs, state)
        if e.rhs_sv:
            rhs_r = f"std::string_view({rhs_r})"
        lhs_b = f"{e.lhs_cast}({lhs_again})" if e.lhs_cast else lhs_again
        if e.lhs_move:
            lhs_b = f"std::move({lhs_b})"
        rhs_b = f"{e.rhs_cast}({rhs_r})" if e.rhs_cast else rhs_r
        if _rhs_region.prefix:
            rhs_b = f"({_rhs_region.prefix}{rhs_b})"
        if e.op == "||":
            return f"({truthy} ? {lhs_b} : {rhs_b})"
        return f"({truthy} ? {rhs_b} : {lhs_b})"
    if isinstance(e, THIRIsNone):
        inner = _emit_expr(e.operand, state)
        if e.any_typeid:
            # D15 typeid probe: the Any cell stores None as std::monostate.
            check = (f"({inner}.value.has_value() && "
                     f"{inner}.value.type() == typeid(std::monostate))")
            return f"(!{check})" if e.negate else check
        if e.trait_repr or e.tests_held_none:
            # A generic `T | None` slot, or an optional of a wrapper that can
            # hold None: the form-neutral runtime reader.
            check = opt_has_value_cpp(inner)
            return f"({check})" if e.negate else f"(!{check})"
        if e.value_repr:
            # `std::optional<T>` param: `is None` -> `(!p.has_value())`,
            # `is not None` -> `(p.has_value())`.
            return f"({inner}.has_value())" if e.negate else f"(!{inner}.has_value())"
        if e.union_monostate and e.nested_none:
            # An alternative that is itself None (a wrapper or optional
            # holding None) answers too.
            check = f"::tpy::value_is_none({inner})"
            return f"(!{check})" if e.negate else f"({check})"
        if e.union_monostate:
            # Union binding: the monostate holds test.
            # A wrapper binding reads the variant through `.value`
            # (VariantAccess.variant_expr's wrapper indirection).
            if e.union_wrapper:
                inner = f"{inner}.value"
            check = f"std::holds_alternative<std::monostate>({inner})"
            return f"(!{check})" if e.negate else f"({check})"
        op = "!=" if e.negate else "=="
        return f"({inner} {op} nullptr)"
    if isinstance(e, THIRIdentity):
        fn = "same_object_checked" if e.checked else "same_object"
        check = (f"::tpy::{fn}({_emit_expr(e.left, state)}, "
                 f"{_emit_expr(e.right, state)})")
        return f"(!{check})" if e.negate else check
    if isinstance(e, THIRTruthy):
        if e.mode is TruthinessMode.ALWAYS_TRUE:
            return f"(static_cast<void>({_emit_expr(e.operand, state)}), true)"
        inner = _emit_expr(e.operand, state)
        if e.deref:
            inner = f"(*{inner})"
        # Every mode lowering still tells apart is one runtime test.
        return f"::tpy::truthy({inner})"
    if isinstance(e, THIROptViewArg):
        # `_maybe_convert_opt_view_param`'s same-TPy-type ARG split: the
        # borrow-form `optional<view>` param -> the owned-storage
        # `optional<owned>` slot. The owned copy spelling keys on the view
        # FAMILY's owned type (`std::string` for str, incl. a `StrView` inner
        # whose family owned_type is still `str`), through
        # `view_to_owned_conv(family.owned_type)`.
        n = escape_cpp_name(e.name)
        fam = view_family_for_type(e.result_type.inner)
        conv = view_to_owned_conv(fam.owned_type)
        split = f"{n} ? std::make_optional({conv}(*{n})) : std::nullopt"
        return f"std::move({split})" if e.moved else split
    if isinstance(e, THIROwnOptRebuild):
        n = escape_cpp_name(e.name)
        return (f"{n} ? std::optional<{e.inner_cpp}>(std::move(*{n}))"
                f" : std::nullopt")
    if isinstance(e, THIRIfExpr):
        # Arm targets and the mixed-arm str wraps were decided at lowering.
        # Each arm evaluates only when chosen, so its deferred temps bank into
        # a per-arm region and splice ahead of the arm render (an empty prefix
        # concatenates as a no-op).
        cond_cpp = _emit_expr(e.cond, state)
        with _lazy_region(state, e.then) as _then_region:
            then_cpp = _emit_expr(e.then, state)
        with _lazy_region(state, e.orelse) as _else_region:
            else_cpp = _emit_expr(e.orelse, state)
        return (f"(({cond_cpp}) ? "
                f"({_then_region.prefix}{then_cpp}) : "
                f"({_else_region.prefix}{else_cpp}))")
    if isinstance(e, (THIRCall, THIRMethodCall)):
        call = (_emit_call(e, state) if isinstance(e, THIRCall)
                else _emit_method_call(e, state))
        if e.result_form is ResultForm.BORROW:
            # The caller holds the result by reference; a callee whose C++
            # hands back a value would leave that reference on a temporary,
            # so the build checks the result is one.
            return f"::tpy::assert_lent({call})"
        return call
    if isinstance(e, THIRUnionArgLift):
        return _emit_union_arg_lift(e, state)
    if isinstance(e, THIRCtorCall):
        return _emit_ctor_call(e, state)
    if isinstance(e, THIRVarargPack):
        return _emit_vararg_pack(e, state)
    if isinstance(e, THIRVarargArray):
        return _emit_vararg_array(e, state)
    if isinstance(e, THIRRootSlot):
        if e.fill is WriteFill.DIRECT:
            args = ", ".join(_emit_expr(a, state) for a in e.value.args)
        else:
            args = _emit_expr(e.value, state)
        return f"{e.name}.emplace({args})"
    if isinstance(e, THIRSlotEmplace):
        # The slot is a NAMED decl, so it hoists to the statement even inside
        # a conditional region; only the emplace runs with the operand.
        value_cpp = _emit_expr(e.value, state)
        slot = state.temps.select_slot(e)
        return f"{slot}.emplace({value_cpp})"
    if isinstance(e, THIRArgTemp):
        # Register the hoisted decl with the sink and read the real __tmp_N
        # here; args render left-to-right, so temps are created in argument
        # order. The pending decl flushes before the statement line.
        query = None
        if e.deduces_type and isinstance(e.init, THIRErrorReturnUnwrap):
            # The unwrap's error `return` cannot sit in the type query's
            # lambda: the query reads the call alone.
            call_cpp = _emit_expr(e.init.call, state)
            init_cpp = _er_unwrap_cpp(e.init, call_cpp, state)
            query = f"::tpy::unwrapped_t_of({call_cpp})"
        elif e.binds_eagerly:
            # Declared before its statement, it holds every temp it reads
            # there too, never one banked into the region it sits in.
            with state.temps.eager():
                init_cpp = _emit_expr(e.init, state)
        else:
            init_cpp = _emit_expr(e.init, state)
            if e.deduces_type:
                query = init_cpp
        if (e.frame_holder is not None
                and not isinstance(state.temps, UnevaluatedTemps)):
            # A frame holder is filled where the argument is evaluated.
            name = (f"{e.frame_holder.name}.emplace("
                    f"{typed_init_expression(e.frame_holder.cpp_type, init_cpp, e.brace_init)})")
        else:
            name = state.temps.argument(e, init_cpp, state.temp_plan, query)
        if e.move:
            return f"std::move({name})"
        return f"&({name})" if e.addr_of else name
    if isinstance(e, THIRTempRead):
        return state.temps.read(e)
    if isinstance(e, THIRInlineTemp):
        inner = _emit_expr(e.value, state)
        if e.cpp_type is not None:
            inner = (f"{e.cpp_type}{{{inner}}}" if e.brace_init
                     else f"{e.cpp_type}({inner})")
        if e.mutable or e.addr_of:
            inner = f"::tpy::as_mut_lvalue({inner})"
        return f"&{inner}" if e.addr_of else inner
    if isinstance(e, THIRCopy):
        value = _emit_expr(e.value, state)
        if e.as_lvalue:
            value = f"::tpy::as_lvalue({value})"
        return f"{e.cpp_type}({value})"
    if isinstance(e, THIRConsumingIter):
        return f"::tpy::own_iter({_emit_expr(e.value, state)})"
    if isinstance(e, THIRMove):
        return f"std::move({_emit_expr(e.value, state)})"
    if isinstance(e, THIRDecayCopy):
        return f"auto({_emit_expr(e.value, state)})"
    if isinstance(e, THIRLambda):
        assert state.closures is not None
        with state.closures.naming.scope():
            params, ret_cpp = lambda_signature_cpp(
                e.params, e.result, state.closures.render)
        # The closure body is its own statement: the temporaries it hoists
        # are declared inside it, never at the enclosing statement.
        with state.temps.statement_block():
            body = _emit_expr(e.body, state)
            prelude = "".join(f"{line} " for line in state.temps.flush_lines())
        spec = " mutable" if e.mutable else ""
        if ret_cpp is None:
            return f"{e.capture_cpp}({params}){spec} {{ {prelude}{body}; }}"
        return (f"{e.capture_cpp}({params}){spec} -> {ret_cpp} "
                f"{{ {prelude}return {body}; }}")
    if isinstance(e, THIRPrintChain):
        # The void-lambda body chain: the plain-print segments (default
        # sep/end literals), no sink/`;` -- the enclosing lambda adds those.
        return _print_chain("std::cout", e.args,
                            [_emit_print_arg(a, state) for a in e.args],
                            '" "', '"\\n"')
    if isinstance(e, THIROptionalPtrArg):
        if e.value is None:
            return "nullptr"
        inner = _emit_expr(e.value, state)
        if e.lift:
            return f"::tpy::optional_to_ptr({inner})"
        return f"&({inner})" if e.addr_of else inner
    if isinstance(e, THIRClassConstant):
        if e.recv_eval is not None:
            # Effectful / runtime-checked instance receiver: evaluate it,
            # discard, yield the static (`({ static_cast<void>(recv);
            # C::LIMIT; })` / `({ ::tpy::none_attr(c, "LIMIT"); C::LIMIT; })`).
            recv = _emit_expr(e.recv_eval, state)
            if e.recv_wrap is not None:
                recv = e.recv_wrap.format(recv)
            state.temps.statement_expression()
            return f"({{ {recv}; {e.cpp}; }})"
        return e.cpp
    if isinstance(e, THIRConceptTest):
        _witness("if.constexpr_concept")
        return e.cpp
    if isinstance(e, (THIREnumMember, THIRModuleVar)):
        return e.cpp
    if isinstance(e, THIREnumWrap):
        return e.wrap.format(_emit_expr(e.operand, state))
    if isinstance(e, THIRContainerLiteral):
        return _emit_container_literal(e, state)
    if isinstance(e, THIRListRepeat):
        return _emit_list_repeat(e, state)
    if isinstance(e, THIRTupleLiteral):
        if e.bound is not None:
            # The source is evaluated where it is written, once, and lives
            # to the end of the full expression; the lambda's parameter
            # names it for the element reads. Captureless: the body reads
            # nothing else, and a class-scope `decltype` (a frame field's
            # type) admits no capture-default. Forced inline so an -O0
            # build does not pay a call per conversion either.
            init_cpp = _emit_expr(e.bound, state)
            return ("[] TPY_ALWAYS_INLINE_ATTR "
                    f"(auto&& {BOUND_TUPLE_PARAM}) {{ return "
                    f"{_tuple_literal_cpp(e, state)}; }}({init_cpp})")
        return _tuple_literal_cpp(e, state)
    if isinstance(e, THIRBorrowTupleLiteral):
        # The borrow-slot render: the spelled slot type + per-element bare,
        # `&(...)` lift, or `{0}` wrap template (the generic to_val_or_ptr
        # elements). Single-element parenthesizes like the value arm.
        wraps = e.elem_wraps or (None,) * len(e.elements)
        elems = ", ".join(
            w.format(_emit_expr(x, state)) if w is not None
            else f"&({_emit_expr(x, state)})" if lift
            else _emit_expr(x, state)
            for x, lift, w in zip(e.elements, e.addr_of, wraps))
        if len(e.elements) == 1:
            return f"{e.spelled_cpp}({elems})"
        return f"{e.spelled_cpp}{{{elems}}}"
    if isinstance(e, THIRRecordCopy):
        # `copy(x)` of a record: the explicit copy-ctor call `T(x)`.
        return f"{e.cpp_type}({_emit_expr(e.value, state)})"
    if isinstance(e, THIRArrayComprehension):
        return _emit_array_comprehension(e, state)
    if isinstance(e, THIRComprehensionBlock):
        return _emit_comprehension_block(e, state)
    if isinstance(e, THIRGenExpr):
        return _emit_genexpr(e, state)
    if isinstance(e, THIRCoerce):
        # Passthrough coercions render the inner expression in the target
        # type's context (int/float literal coercions, the identity str-family
        # positions); the scalar-cast family formats the inner render through
        # the `{0}` wrap computed at lowering (`static_cast<float>(x)` etc.).
        inner = _emit_expr(e.expr, state)
        if e.wrap is not None:
            return e.wrap.format(inner, *(_emit_expr(o, state)
                                          for o in e.operands))
        return inner
    if isinstance(e, THIRErrorReturnUnwrap):
        return _er_unwrap_cpp(e, _emit_expr(e.call, state), state)
    raise THIRCodeGenError(f"unhandled THIR expr: {type(e).__name__}")


def _er_unwrap_cpp(e: THIRErrorReturnUnwrap, call_cpp: str,
                   state: _EmitState) -> str:
    """The unwrap `e` over its rendered call. The call renders first, THEN
    the counter draws, so nested unwraps in arguments number lower than
    their host."""
    state.temps.statement_expression()
    tmp = f"__er_{state.try_counter.next()}"
    check = _er_check_inline(tmp, state)
    if e.value_form:
        _witness("er.unwrap")
        return (f"({{ auto {tmp} = {call_cpp}; {check} "
                f"::tpy::unwrap_ref_move(*{tmp}); }})")
    # A lent result, or an open `T` one: the statement expression hands its
    # slot out, since a value payload lives in the slot and would die with
    # the block.
    _witness("er.unwrap_ptr")
    return (f"::tpy::unwrap_step(({{ auto {tmp} = {call_cpp}; {check} "
            f"std::move(*{tmp}); }}))")


# --- statements ---


def _emit_if(out: TextIO, stmt: THIRIf, indent_level: int, state: _EmitState) -> None:
    # The outer `// if ...:` comment is emitted by the caller (_emit_stmts).
    # Flatten the elif chain into `} else if (...)`.
    indent = INDENT * indent_level
    body_indent = INDENT * (indent_level + 1)
    # Hoisted predecls precede the whole chain (`_emit_branch_decls`).
    _emit_hoist_decls(out, indent, stmt, state)
    chain = if_chain(stmt)
    # An elif condition that registers temps abandons the flat `} else if`
    # chain: the temps have no legal spot between `}` and `else`, so the
    # remainder nests in an `} else {` block with the decls flushed inside
    # -- the probe-then-nest arm, which renders the condition once so the
    # `__tmp_N` names it registers are the ones emitted.
    extra_closes: list[str] = []
    parent_scope = state.temps.scope if state.temp_plan is not None else 0
    for i, node in enumerate(chain):
        if state.temp_plan is not None:
            state.temps.statement = node
        # Per-node keyword choice: a protocol-isinstance condition compiles
        # `if constexpr`.
        if_kw = "if constexpr" if node.is_constexpr else "if"
        # A decided test that runs code: the C++ compiler cannot see that its
        # ruled-out side is dead (a live `return` would leave the function
        # end reachable to it), so the test runs for its effects and the
        # live arm follows as a plain block.
        effects_only = _runs_for_effects(node)
        if i == 0:
            cond = _emit_expr(node.condition, state)
            state.temps.flush(out, indent)
            if effects_only:
                _emit_decided_if(out, node, cond, indent_level, state)
                break
            out.write(f"{indent}{if_kw} ({cond}) {{\n")
        else:
            cp = state.temps.checkpoint()
            cond = _emit_expr(node.condition, state)
            nested = state.temps.has_pending_since(cp) or state.temps.has_named_since(cp)
            if state.temp_plan is not None:
                planned = state.temp_plan.scope(node, "condition") is not None
                assert planned == nested, "temporary plan and elif placement disagree"
                nested = planned
            if effects_only:
                if nested and state.temp_plan is not None:
                    state.temps.enter_scope(node, "condition")
                out.write(f"{indent}}} else {{\n")
                state.temps.flush(out, indent + INDENT)
                _emit_decided_if(out, node, cond, indent_level + 1, state)
                break
            if nested:
                if state.temp_plan is not None:
                    state.temps.enter_scope(node, "condition")
                out.write(f"{indent}}} else {{\n")
                extra_closes.append(indent)
                indent_level += 1
                indent = INDENT * indent_level
                body_indent = INDENT * (indent_level + 1)
                state.temps.flush(out, indent)
                out.write(f"{indent}{if_kw} ({cond}) {{\n")
            else:
                out.write(f"{indent}}} else {if_kw} ({cond}) {{\n")
        _emit_stmts(out, node.then_body, indent_level + 1, state, scope_owner=node, scope_role="then")
    else:
        last = chain[-1]
        if last.else_body:
            out.write(f"{indent}}} else {{\n")
            _emit_stmts(out, last.else_body, indent_level + 1, state, scope_owner=last, scope_role="else")
    if not (effects_only and i == 0):
        out.write(f"{indent}}}\n")
    for ind in reversed(extra_closes):
        out.write(f"{ind}}}\n")
    if state.temp_plan is not None:
        state.temps.scope = parent_scope


def _runs_for_effects(node: THIRIf) -> bool:
    """A decided `if` whose test did not fold to a literal."""
    cond = node.condition
    return (node.decided is not None and not node.is_constexpr
            and not (isinstance(cond, THIRLiteral) and isinstance(cond.value, bool)))


def _emit_decided_if(out: TextIO, node: THIRIf, cond: str, indent_level: int,
                     state: _EmitState) -> None:
    """`node`'s test evaluated once, for its effects, then its live arm as a
    block (none for a decided-False test without an `else`)."""
    indent = INDENT * indent_level
    out.write(f"{indent}(void)({cond});\n")
    live, role = ((node.then_body, "then") if node.decided
                  else (node.else_body, "else"))
    if live:
        out.write(f"{indent}{{\n")
        _emit_stmts(out, live, indent_level + 1, state, scope_owner=node, scope_role=role)
        out.write(f"{indent}}}\n")


def _push_loop_frame(state: _EmitState, has_else: bool = False) -> int:
    # The loop-entry bracketing shared by every loop shape: the else label
    # drawn from iter_counter FIRST (before the loop draws its own index),
    # one empty loop-break slot per loop, and a zeroed switch depth (a switch
    # OUTSIDE the loop must not reroute a break INSIDE it). Returns the saved
    # depth for _pop_loop_frame.
    label = ""
    if has_else:
        label = f"__after_else_{state.iter_counter.draw()}"
    state.loop_else_labels.append(label)
    state.loop_break_labels.append("")
    saved = state.switch_depth
    state.switch_depth = 0
    return saved


def _pop_loop_frame(out: TextIO, indent: str, state: _EmitState,
                    saved_depth: int, orelse: 'tuple[THIRStmt, ...]' = (),
                    indent_level: int = 0, *, scope_owner: THIRStmt | None = None) -> None:
    # The loop-exit half: restore the switch depth, emit the else block (a
    # bare `{...}` + its `__after_else_N:;` label -- run on normal completion,
    # jumped past by a break), then place the lazily allocated
    # `__loop_break_N:;` label. The else body emits AFTER the loop frames
    # pop, so a break inside it targets the enclosing loop.
    state.switch_depth = saved_depth
    else_label = state.loop_else_labels.pop()
    break_label = state.loop_break_labels.pop()
    if else_label:
        out.write(f"{indent}{{\n")
        _emit_stmts(out, orelse, indent_level + 1, state, scope_owner=scope_owner, scope_role="else")
        out.write(f"{indent}}}\n")
        out.write(f"{indent}{else_label}:;\n")
    if break_label:
        out.write(f"{indent}{break_label}:;\n")


def _emit_body_draining_hoists(out: TextIO, stmts, indent_level: int,
                               state: _EmitState, *,
                               own_top: bool = False,
                               witness: 'str | None' = None) -> None:
    """Emit the body `stmts`, writing the hoist lines they produce AHEAD of
    them, and each rebind slot a write fills immediately before the
    body-level statement that anchors it (`THIRStmt.anchored_slots`).

    A hoist line is a declaration with no statement position of its own (a
    kept `with` manager, a RECORD_HOISTED pre-decl, a @dynamic rebind
    slot), so it can only land at the top of a body -- which means the
    statements have to be buffered first. A rebind slot is named where it
    is first filled, so its anchor's text is buffered too. Every emitter
    with a real top shares this, and no other emitter may produce either
    (`hoist_drainable`).

    `own_top` is for a body NESTED in another one -- a nested def's lambda or
    its frame-member function. Its hoists must land inside ITS braces: the
    enclosing prologue is out of reach behind the lambda's capture list, and
    is a different function entirely for the member.
    """
    if own_top:
        saved_lines = state.hoist_lines
        saved_drainable = state.hoist_drainable
        saved_slots = state.own_slot_names
        state.hoist_lines = []
        state.hoist_drainable = True
        state.own_slot_names = {}
    indent = INDENT * indent_level
    texts: list[str] = []
    try:
        for stmt in stmts:
            buf = io.StringIO()
            _emit_stmts(buf, (stmt,), indent_level, state)
            texts.append(buf.getvalue())
        if witness is not None and state.hoist_lines:
            _witness(witness)
        for content in state.hoist_lines:
            out.write(f"{indent}{content}\n")
        declared = 0
        for stmt, text in zip(stmts, texts):
            for slot in stmt.anchored_slots:
                named = state.own_slot_names.get(slot)
                assert named is not None, (
                    "a rebind slot anchored where no emitted write fills it")
                out.write(f"{indent}{named[1]} {named[0]};\n")
                declared += 1
            out.write(text)
        assert declared == len(state.own_slot_names), (
            "a rebind slot filled outside the statement that anchors it")
    finally:
        if own_top:
            state.hoist_lines = saved_lines
            state.hoist_drainable = saved_drainable
            state.own_slot_names = saved_slots


def _param_copy_cpp(stmt: THIRParamCopy, state: _EmitState) -> str:
    """The declaration of a rebound parameter's owned copy."""
    assert state.closures is not None
    src = incoming_param_name(stmt.name)
    with state.closures.naming.scope():
        if stmt.kind is ParamCopyKind.OPEN_STORAGE:
            open_t = open_type_param(stmt.type)
            assert open_t is not None
            # Nothing reads the incoming storage after it: a slot holding a
            # value moves.
            init = OpenTSink.STORAGE.render(open_t.to_cpp_tag(), src, handoff=True)
        elif stmt.kind is ParamCopyKind.VIEW:
            init = view_owned_copy_init(stmt.type, src)
        else:
            init = src
        return f"{stmt.type.to_cpp()} {escape_cpp_name(stmt.name)} = {init};"


@contextmanager
def _nested_function_state(state: _EmitState, signature: THIRNestedSignature,
                           return_cpp: 'str | None') -> 'Iterator[None]':
    """The state a nested def's body -- a closure's or a frame member's --
    is emitted under. It is a function of its own: a return inside it does
    not walk the enclosing finally chain, its finally-return temps are
    declared `return_cpp` (`auto` at None),
    and no loop, switch, handler or goto target around it is live. Its
    errors are its own declaration's, so a bare `return` does not take the
    enclosing function's `return {};`. Name counters continue across it."""
    saved = (state.finally_frames, state.return_cpp, state.loop_depth,
             state.switch_depth, state.loop_break_labels,
             state.loop_else_labels, state.declares_error,
             state.try_except_label, state.try_except_err_opt,
             state.in_except_tier)
    state.finally_frames = []
    state.return_cpp = return_cpp
    state.loop_depth = 0
    state.switch_depth = 0
    state.loop_break_labels = []
    state.loop_else_labels = []
    state.declares_error = declares_error(signature)
    state.try_except_label = None
    state.try_except_err_opt = None
    state.in_except_tier = None
    try:
        yield
    finally:
        (state.finally_frames, state.return_cpp, state.loop_depth,
         state.switch_depth, state.loop_break_labels,
         state.loop_else_labels, state.declares_error,
         state.try_except_label, state.try_except_err_opt,
         state.in_except_tier) = saved


def _emit_nested_def(out: TextIO, stmt: THIRNestedDef, indent_level: int,
                     state: _EmitState) -> None:
    # A nested def emits as a lambda: its capture list spelled at lowering,
    # its parameters and result here from their declarations, body one level
    # deeper, under a function state of its own.
    indent = INDENT * indent_level
    assert state.closures is not None
    with state.closures.naming.scope():
        params, ret_cpp = nested_signature_cpp(stmt.signature, state.closures.render)
    ret = f" -> {ret_cpp}" if ret_cpp is not None else ""
    spec = " mutable" if stmt.mutable else ""
    out.write(f"{indent}auto {stmt.name} = {stmt.capture_cpp}"
              f"({params}){spec}{ret} {{\n")
    for line in stmt.capture_prologue:
        out.write(f"{INDENT * (indent_level + 1)}{line}\n")
    with _nested_function_state(state, stmt.signature, ret_cpp):
        # No trailing-comment emission for a lambda body, so a comment after
        # its last statement stays OUTSIDE the closing brace.
        _emit_body_draining_hoists(out, stmt.body, indent_level + 1, state,
                                   own_top=True,
                                   witness="stmt.nested_def_hoist")
    out.write(f"{indent}}};\n")


def _emit_while(out: TextIO, stmt: THIRWhile, indent_level: int, state: _EmitState) -> None:
    # The `// while ...:` comment is emitted by the caller (_emit_stmts).
    indent = INDENT * indent_level
    _emit_hoist_decls(out, indent, stmt, state)
    saved_depth = _push_loop_frame(state, has_else=bool(stmt.orelse))
    # The restructured head: anonymous cond temps re-evaluate
    # per iteration, so they live in the loop head behind `while (true)` with
    # an inverted break -- a pre-loop flush would freeze a stale snapshot.
    # Lowering rejects the mixed walrus+temps shape, so a walrus pre-decl here
    # only ever rides the plain flush (before the loop, where it stays
    # visible after it).
    cond_checkpoint = state.temps.checkpoint()
    parent_scope = state.temps.scope if state.temp_plan is not None else 0
    cond = _emit_expr(stmt.condition, state)
    repeated = state.temps.has_pending_since(cond_checkpoint)
    if state.temp_plan is not None:
        planned = state.temp_plan.scope(stmt, "iteration") is not None
        assert planned == repeated, "temporary plan and while placement disagree"
        repeated = planned
    # A head decided True that runs code: the C++ compiler cannot see that
    # it never fails (a `return` in the body would leave the function end
    # reachable to it), so it runs for its effects before every pass.
    effects_only = (stmt.decided is True
                    and not (isinstance(stmt.condition, THIRLiteral)
                             and isinstance(stmt.condition.value, bool)))
    head_test = (f"(void)({cond});" if effects_only
                 else f"if (!({cond})) break;")
    if repeated:
        if state.temp_plan is not None:
            state.temps.enter_scope(stmt, "iteration")
        # Sink-side guard for the lowering-side mixed reject: an in-head
        # temp next to a pre-loop-flushed walrus pre-decl would be the
        # stale-read hazard _while_head_refused exists to exclude.
        assert not state.temps.has_walrus_named_since(cond_checkpoint), (
            "mixed walrus + temps while cond reached the restructured head")
        cond_temps = io.StringIO()
        state.temps.flush_since(cond_temps, cond_checkpoint, indent + INDENT)
        if state.temp_plan is not None:
            state.temps.scope = parent_scope
        state.temps.flush(out, indent)
        if state.temp_plan is not None:
            state.temps.enter_scope(stmt, "iteration")
        out.write(f"{indent}while (true) {{\n")
        out.write(cond_temps.getvalue())
        out.write(f"{indent}{INDENT}{head_test}\n")
    elif effects_only:
        state.temps.flush(out, indent)
        out.write(f"{indent}while (true) {{\n")
        out.write(f"{indent}{INDENT}{head_test}\n")
    else:
        state.temps.flush(out, indent)
        out.write(f"{indent}while ({cond}) {{\n")
    state.loop_depth += 1
    _emit_stmts(out, stmt.body, indent_level + 1, state,
                scope_owner=None if repeated else stmt, scope_role="loop")
    state.loop_depth -= 1
    out.write(f"{indent}}}\n")
    if state.temp_plan is not None:
        state.temps.scope = parent_scope
    _pop_loop_frame(out, indent, state, saved_depth, stmt.orelse, indent_level, scope_owner=stmt)


def _emit_loop_source(stmt: 'THIRForRange | THIRForEach | THIRForIterProto',
                      e: THIRExpr, state: _EmitState) -> str:
    if not stmt.source_in_enclosing:
        return _emit_expr(e, state)
    with state.temps.enclosing_statement():
        return _emit_expr(e, state)


def _emit_range_reserve(out: TextIO, indent: str, target: str, start: str,
                        stop: str, *, plain_start: bool, bigint: bool) -> None:
    # An empty or negative trip count reserves nothing; a BigInt count too
    # large for size_t is left to grow.
    if plain_start:
        if bigint:
            out.write(f"{indent}{{ size_t __sz; if ({stop}.to_size_checked"
                      f"(__sz)) {target}.reserve(__sz); }}\n")
        else:
            out.write(f"{indent}if ({stop} > 0) {target}.reserve("
                      f"static_cast<size_t>({stop}));\n")
    elif bigint:
        out.write(f"{indent}if ({stop} > {start}) {{ size_t __sz; "
                  f"if (({stop} - {start}).to_size_checked(__sz)) "
                  f"{target}.reserve(__sz); }}\n")
    else:
        out.write(f"{indent}if ({stop} > {start}) {target}.reserve("
                  f"static_cast<size_t>({stop} - {start}));\n")


def _emit_for_range(out: TextIO, stmt: THIRForRange, indent_level: int,
                    state: _EmitState) -> None:
    # Grab the loop index BEFORE the body so nested loops number after this
    # one. Non-literal bounds are
    # captured once into `__start_N`/`__stop_N` temps -- Python's range() reads
    # its args at call time, but the C++ condition re-reads each iteration.
    indent = INDENT * indent_level
    _emit_hoist_decls(out, indent, stmt, state)
    saved_depth = _push_loop_frame(state, has_else=bool(stmt.orelse))
    n = state.next_loop_index()
    cpp_elem = stmt.elem_type.to_cpp()
    var = binding_cpp_name(stmt.var, stmt.binding)
    # Keep target writes and post-loop values independent of induction.
    separate_target = stmt.hoist_loop_var or stmt.target_written
    counter = f"__range_{n}" if separate_target else var
    # Each bound's arg temps are declared right ahead of that bound's own
    # capture, so start, stop and step evaluate in source order.
    start_cpp = "0"
    if stmt.start is not None:
        start_cpp = _emit_loop_source(stmt, stmt.start, state)
        state.temps.flush(out, indent)
        if not stmt.start_is_literal:
            out.write(f"{indent}{cpp_elem} __start_{n} = {start_cpp};\n")
            start_cpp = f"__start_{n}"
    stop_cpp = _emit_loop_source(stmt, stmt.stop, state)
    state.temps.flush(out, indent)
    if not stmt.stop_is_literal:
        out.write(f"{indent}{cpp_elem} __stop_{n} = {stop_cpp};\n")
        stop_cpp = f"__stop_{n}"
    if stmt.presize is not None:
        assert stmt.step_kind == "plus_one", "presize needs a unit step"
        _emit_range_reserve(out, indent, stmt.presize, start_cpp, stop_cpp,
                            plain_start=stmt.start is None,
                            bigint=is_big_int_type(stmt.elem_type))
    # The step arms. The unit steps are the plain ascending / descending
    # loop; the non-unit literal / variable steps add an upfront
    # range_check_overflow, which is fixed-int only -- a BigInt counter
    # cannot overflow, so its arms skip the check -- and, for a variable
    # step, a `__step_N` capture with a nonzero check and a ternary
    # direction condition.
    if stmt.step_kind == "plus_one":
        out.write(f"{indent}for ({cpp_elem} {counter} = {start_cpp}; "
                  f"{counter} < {stop_cpp}; ++{counter}) {{\n")
    elif stmt.step_kind == "unit_neg":
        out.write(f"{indent}for ({cpp_elem} {counter} = {start_cpp}; "
                  f"{counter} > {stop_cpp}; --{counter}) {{\n")
    elif stmt.step_kind in ("literal_pos", "literal_neg"):
        step_cpp = _emit_loop_source(stmt, stmt.step, state)
        if is_big_int_type(stmt.elem_type):
            # A BigInt counter's literal step captures into a `__step_N`
            # temp and skips the overflow check (fixed-int only).
            out.write(f"{indent}{cpp_elem} __step_{n} = {step_cpp};\n")
            step_cpp = f"__step_{n}"
        else:
            out.write(f"{indent}::tpy::range_check_overflow<{cpp_elem}>("
                      f"{start_cpp}, {stop_cpp}, {step_cpp});\n")
        cmp = "<" if stmt.step_kind == "literal_pos" else ">"
        out.write(f"{indent}for ({cpp_elem} {counter} = {start_cpp}; "
                  f"{counter} {cmp} {stop_cpp}; {counter} += {step_cpp}) {{\n")
    else:  # variable
        step_cpp = _emit_loop_source(stmt, stmt.step, state)
        state.temps.flush(out, indent)
        out.write(f"{indent}{cpp_elem} __step_{n} = {step_cpp};\n")
        out.write(f"{indent}::tpy::range_check_step_nonzero(__step_{n});\n")
        if not is_big_int_type(stmt.elem_type):
            # An arbitrary-precision counter cannot overflow, so the check
            # is fixed-int only -- same split as the literal-step arms.
            out.write(f"{indent}::tpy::range_check_overflow<{cpp_elem}>("
                      f"{start_cpp}, {stop_cpp}, __step_{n});\n")
        out.write(f"{indent}for ({cpp_elem} {counter} = {start_cpp}; "
                  f"__step_{n} > 0 ? {counter} < {stop_cpp} : {counter} > {stop_cpp}; "
                  f"{counter} += __step_{n}) {{\n")
    if stmt.hoist_loop_var:
        out.write(f"{INDENT * (indent_level + 1)}{var} = {counter};\n")
    elif stmt.target_written:
        out.write(f"{INDENT * (indent_level + 1)}{cpp_elem} {var} = {counter};\n")
    parent_scope = state.temps.scope if state.temp_plan is not None else None
    if state.temp_plan is not None:
        state.temps.enter_scope(stmt, "counter")
    state.loop_depth += 1
    _emit_stmts(out, stmt.body, indent_level + 1, state, scope_owner=stmt, scope_role="loop")
    state.loop_depth -= 1
    out.write(f"{indent}}}\n")
    if state.temp_plan is not None:
        state.temps.scope = parent_scope
    _pop_loop_frame(out, indent, state, saved_depth, stmt.orelse, indent_level, scope_owner=stmt)


def _loop_owned_slot(stmt: 'THIRForEach | THIRForIterProto',
                     n: int) -> 'str | None':
    """The name of the step an owning loop's variable points at when the
    body rebinds it (its record's `rebind_slot`), else None."""
    return f"__own_{n}" if stmt.binding.rebind_slot else None


def _write_lines(out: TextIO, indent: str, lines: list[str]) -> None:
    for line in lines:
        out.write(f"{indent}{line}\n")


def _emit_for_each(out: TextIO, stmt: THIRForEach, indent_level: int,
                   state: _EmitState) -> None:
    # The begin/end loop over an element off an lvalue name container: grab the
    # loop index before the body (nested loops number after this one), capture the
    # container -- `auto&` for an lvalue, owning `auto` for an rvalue (a
    # str-returning or Own-container-returning call: the temporary must outlive
    # the loop) -- then the loop-var binding via the
    # shared loop_var_binding (a scalar is a typed copy; a record is a borrow
    # alias -- auto&& / const auto&, so the const flag is threaded through,
    # not hardcoded).
    indent = INDENT * indent_level
    _emit_hoist_decls(out, indent, stmt, state)
    saved_depth = _push_loop_frame(state, has_else=bool(stmt.orelse))
    n = state.next_loop_index()
    obj, beg, end = f"__obj_{n}", f"__beg_{n}", f"__end_{n}"
    binding_kw = "auto&" if stmt.iterable_lvalue else "auto"
    iterable_cpp = _emit_loop_source(stmt, stmt.iterable, state)
    if stmt.str_literal_iterable:
        iterable_cpp = f"std::string_view({iterable_cpp})"
    # The source's arg temps (the fresh arguments the head keeps) are
    # declared ahead of its one capture, in a scope of the loop's own, so
    # they live until the whole statement ends.
    scoped = stmt.head_scope
    outer_indent = indent
    parent_scope = state.temps.scope
    if scoped:
        # A name the head binds (a walrus target) outlives the statement.
        state.temps.flush_named(out, indent)
        out.write(f"{indent}{{\n")
        indent_level += 1
        indent = INDENT * indent_level
        if state.temp_plan is not None:
            state.temps.enter_scope(stmt, "head")
    state.temps.flush(out, indent)
    if stmt.frame_src_field is not None:
        # A fresh source whose elements this body binds into borrowing frame
        # storage: the frame owns the source so those bindings stay valid
        # past the state block.
        held = stmt.frame_src_field.name
        emplace = emit_prims.for_src_emplace(held, iterable_cpp)
        out.write(f"{indent}{emplace}\n")
        obj = f"(*{held})"
    else:
        out.write(f"{indent}{binding_kw} {obj} = {iterable_cpp};\n")
    if stmt.presize is not None:
        if stmt.presize_if_sized:
            out.write(f"{indent}::tpy::reserve_if_sized({stmt.presize}, "
                      f"{obj});\n")
        else:
            out.write(f"{indent}{stmt.presize}.reserve("
                      f"static_cast<std::size_t>({obj}.size()));\n")
    if isinstance(stmt.iterable, THIRConsumingIter):
        # A consuming iterator is stepped through its own begin/end when it
        # offers them, else through its `__next__`.
        rng = f"__rng_{n}"
        out.write(f"{indent}auto&& {rng} = ::tpy::step_range({obj});\n")
        obj = rng
    out.write(f"{indent}auto {beg} = {obj}.begin();\n")
    out.write(f"{indent}auto {end} = {obj}.end();\n")
    out.write(f"{indent}for (; {beg} != {end}; ++{beg}) {{\n")
    inner = INDENT * (indent_level + 1)
    step = f"*{beg}"
    if stmt.hoisted_step is not None:
        step = _emit_lent(stmt.hoisted_step, beg, state)
    binding = loop_var_binding(stmt.binding.loop_binding, stmt.elem_type,
                              binding_cpp_name(stmt.var, stmt.binding), step,
                              owned_step_expr=f"::tpy::take_elem({beg})",
                              owned_slot=_loop_owned_slot(stmt, n),
                              deduced_borrow=stmt.deduced_borrow)
    _write_lines(out, inner, binding)
    state.loop_depth += 1
    _emit_stmts(out, stmt.body, indent_level + 1, state, scope_owner=stmt, scope_role="loop")
    state.loop_depth -= 1
    out.write(f"{indent}}}\n")
    _pop_loop_frame(out, indent, state, saved_depth, stmt.orelse, indent_level, scope_owner=stmt)
    if scoped:
        out.write(f"{outer_indent}}}\n")
        state.temps.scope = parent_scope


def _emit_for_iter_proto(out: TextIO, stmt: THIRForIterProto,
                         indent_level: int, state: _EmitState) -> None:
    # The direct-`__next__` loop (the universal ::tpy::__iter__ default): the
    # iterable renders BEFORE the brace scope opens, so its arg temps flush
    # inside the scope, the source captures `auto&` (lvalue) /
    # owning `auto` (rvalue, brace-scoped so the temp dies at loop exit like
    # CPython's refcount drop), and the src/itr and __r indices are two
    # consecutive per-function loop-index draws.
    indent = INDENT * indent_level
    _emit_hoist_decls(out, indent, stmt, state)
    saved_depth = _push_loop_frame(state, has_else=bool(stmt.orelse))
    it_cpp = _emit_loop_source(stmt, stmt.iterable, state)
    n = state.next_loop_index()
    src, itr = f"__src_{n}", f"__itr_{n}"
    outer = indent
    lvl = indent_level
    # An lvalue source opens the scope too when the head keeps a fresh
    # argument, so the argument lives until the loop ends.
    scoped = not stmt.iterable_lvalue or stmt.head_scope
    parent_scope = state.temps.scope
    if scoped:
        state.temps.flush_named(out, indent)
        out.write(f"{indent}{{\n")
        lvl += 1
        indent = INDENT * lvl
        if state.temp_plan is not None:
            state.temps.enter_scope(stmt, "head")
    state.temps.flush(out, indent)
    binding_kw = "auto&" if stmt.iterable_lvalue else "auto"
    if stmt.frame_src_field is not None:
        # A fresh source the frame owns (see THIRForEach): the loop's own
        # capture binds the slot instead of a block-local copy that dies with
        # the state block.
        held = stmt.frame_src_field.name
        emplace = emit_prims.for_src_emplace(held, it_cpp)
        out.write(f"{indent}{emplace}\n")
        out.write(f"{indent}auto& {src} = (*{held});\n")
    else:
        out.write(f"{indent}{binding_kw} {src} = {it_cpp};\n")
    if stmt.owning_source:
        out.write(f"{indent}auto&& {itr} = ::tpy::handover_iter<decltype({it_cpp})>({src});\n")
    else:
        out.write(f"{indent}auto&& {itr} = ::tpy::__iter__({src});\n")
    r_n = state.next_loop_index()
    r = f"__r_{r_n}"
    out.write(f"{indent}for (;;) {{\n")
    inner = INDENT * (lvl + 1)
    out.write(f"{inner}auto {r} = {itr}.__next__();\n")
    out.write(f"{inner}if (!{r}.has_value()) break;\n")
    binding = loop_var_binding(stmt.binding.loop_binding, stmt.elem_type,
                               binding_cpp_name(stmt.var, stmt.binding),
                               f"::tpy::unwrap_ref(*{r})",
                               owned_step_expr=f"::tpy::own_bind(*{r})",
                               owned_slot=_loop_owned_slot(stmt, r_n),
                               deduced_borrow=stmt.deduced_borrow)
    _write_lines(out, inner, binding)
    state.loop_depth += 1
    _emit_stmts(out, stmt.body, lvl + 1, state, scope_owner=stmt, scope_role="loop")
    state.loop_depth -= 1
    out.write(f"{indent}}}\n")
    # The else runs inside the statement's scope: what the head keeps lives
    # until the whole statement ends.
    _pop_loop_frame(out, indent, state, saved_depth, stmt.orelse, lvl, scope_owner=stmt)
    if scoped:
        out.write(f"{outer}}}\n")
        state.temps.scope = parent_scope


def _emit_finally_chain(out: TextIO, indent: str, state: _EmitState,
                        stop_at: int = 0) -> bool:
    # Mirrors _emit_finally_chain: render each frame's cleanup innermost-first
    # down to stop_at (exclusive). A stmt frame emits with itself (and
    # everything above) popped, so a return/break/continue inside the finally
    # body walks the OUTER frames only; the stack is restored on exit.
    # Returns True when a frame
    # terminates (its finally body ends in raise/return) -- the caller must
    # suppress its own trailing exit statement, control already left.
    snapshot = list(state.finally_frames)
    terminated = False
    try:
        while len(state.finally_frames) > stop_at:
            fr = state.finally_frames.pop()
            # Set before the copy: a copy that raises must not be re-run by
            # its own frame's catch. Outer frames' guards stay false, so
            # their cleanup still runs -- Python's unwind semantics.
            if fr.guard_name is not None:
                state.live_finally_guards.add(fr.guard_name)
                out.write(f"{indent}{fr.guard_name} = true;\n")
            if fr.stmts is not None:
                _emit_stmts(out, fr.stmts, len(indent) // len(INDENT), state)
            else:
                out.write(f"{indent}__ctx_{fr.ctx_n}.__exit__({{}}, "
                          f"{fr.exc_null_arg}, {{}});\n")
            if fr.terminates:
                terminated = True
                break
    finally:
        state.finally_frames[:] = snapshot
    return terminated


def _witness_chain(kind: str, state: _EmitState, stop_at: int) -> None:
    # Face the walked segment by frame arm, so with/try zero-witness
    # reporting stays honest when both kinds of frame are live.
    seg = state.finally_frames[stop_at:]
    if any(fr.stmts is None for fr in seg):
        _witness(f"with.finally_{kind}")
    if any(fr.stmts is not None for fr in seg):
        _witness(f"try.finally_{kind}")


def _emit_raised_object(out: TextIO, indent: str, stmt: THIRRaise,
                        state: _EmitState) -> None:
    """A raise of an object (`THIRRaise`): the construction or value, or
    the type form's default-built class."""
    # Render the object first (a construction may register arg temps),
    # then flush the `__tmp_N` decls ahead of the raising line.
    obj = (_emit_expr(stmt.raise_expr, state)
           if stmt.raise_expr is not None else f"{stmt.cpp_type}{{}}")
    state.temps.flush(out, indent)
    if stmt.return_tier:
        _witness("er.raise_args" if stmt.raise_expr is not None
                 else "er.raise")
        value_cpp = f"::tpy::make_unexpected({obj})"
        if _staged_exit(stmt.staged, state):
            _emit_finally_return(out, value_cpp, indent, state)
        else:
            out.write(f"{indent}return {value_cpp};\n")
    elif stmt.via_virtual:
        chain = (deref_hops_cpp(False, stmt.deref_depth)
                 if stmt.deref_depth else "")
        out.write(f"{indent}{obj}{chain}.__raise__();\n")
    else:
        out.write(f"{indent}throw {obj};\n")


def _emit_finally_return(out: TextIO, value_cpp: 'str | None', indent: str,
                         state: _EmitState) -> None:
    # Mirrors _make_return's finally-chain arm: the value lands in a
    # signature-typed temp BEFORE the chain runs (Python evaluates the return
    # expression first -- and still evaluates it when a terminating finally
    # overrides the return: the [[maybe_unused]] decl + suppressed trailing
    # return). The temp draws from the per-function iter_counter; the chain
    # buffers first so its own counter bumps land between the temp's
    # allocation and the decl's write. `value_cpp` is the already-rendered
    # (and temp-flushed) return value, None for a bare `return;` -- callers
    # render it first, so its own counter draws precede the temp's.
    _witness_chain("return", state, 0)
    if value_cpp is None:
        if _emit_finally_chain(out, indent, state):
            _witness("try.chain_terminated")
        else:
            out.write(f"{indent}return;\n")
        return
    tmp = f"__tpy_ret_{state.iter_counter.draw()}"
    ret_cpp = state.return_cpp or "auto"
    chain = io.StringIO()
    terminated = _emit_finally_chain(chain, indent, state)
    maybe_unused = "[[maybe_unused]] " if terminated else ""
    out.write(f"{indent}{maybe_unused}{ret_cpp} {tmp} = {value_cpp};\n")
    out.write(chain.getvalue())
    if terminated:
        _witness("try.chain_terminated")
    else:
        out.write(f"{indent}return {tmp};\n")


def _deferred_return_capture(stmt: THIRFinallyDeferredReturn,
                             state: _EmitState) -> 'tuple[list[str], str]':
    """(capture declarations, materialize expression) for a finally-deferred
    return, shared by the sync statement emit and the resumable frame's leaf
    seam: the declarations go before the finally chain, the expression is
    the value returned after it. A member's argument temps are left for the
    caller to flush ahead of the declarations (sync path only: the validator
    keeps them out of a frame's recipe).

    Each member's render comes before its own name draw, so the counter draws
    stay in source order; all of them happen before the finally chain
    renders, which is where the chain's own draws belong."""
    if stmt.tuple_cpp is not None:
        lines: list[str] = []
        return lines, _deferred_tuple_build(stmt.tuple_cpp, stmt.tuple_parts,
                                            lines, state)
    assert stmt.capture is not None
    base = _emit_expr(stmt.capture, state)
    ptr = f"__tpy_retp_{state.iter_counter.draw()}"
    if stmt.optional_move:
        return ([f"auto* {ptr} = {base};"],
                f"::tpy::ptr_to_optional_move({ptr})")
    lvalue = f"(*{base})" if stmt.indirect else base
    if stmt.materialize is not None:
        assert stmt.read_id is not None
        state.temps.name_read(stmt.read_id, f"(*{ptr})")
        return ([f"auto* {ptr} = &({lvalue});"],
                _emit_expr(stmt.materialize, state))
    if stmt.open_t is not None:
        return ([f"auto* {ptr} = &({lvalue});"],
                f"::tpy::param_to_return_last<{stmt.open_t}>(*{ptr})")
    return [f"auto* {ptr} = &({lvalue});"], f"std::move(*{ptr})"


def _deferred_tuple_build(cpp_type: str, parts, lines: list[str],
                          state: _EmitState) -> str:
    """Append each member's pre-chain declaration to `lines` and return the
    post-chain rebuild of the tuple."""
    members: list[str] = []
    for part in parts:
        if part.kind is DeferredPartKind.TUPLE:
            members.append(_deferred_tuple_build(part.cpp_type, part.parts,
                                                 lines, state))
        elif part.kind is DeferredPartKind.INLINE:
            members.append(_emit_expr(part.expr, state))
        elif part.kind is DeferredPartKind.CAPTURE:
            base = _emit_expr(part.expr, state)
            ptr = f"__tpy_retp_{state.iter_counter.draw()}"
            lvalue = f"(*{base})" if part.indirect else base
            lines.append(f"auto* {ptr} = &({lvalue});")
            members.append(f"std::move(*{ptr})" if part.move else f"(*{ptr})")
        else:
            val = _emit_expr(part.expr, state)
            if part.wrap is not None:
                val = part.wrap.format(val)
            tmp = f"__tpy_rete_{state.iter_counter.draw()}"
            lines.append(f"{part.cpp_type} {tmp} = {val};")
            members.append(f"std::move({tmp})" if part.move else tmp)
    joined = ", ".join(members)
    if len(members) == 1:
        return f"{cpp_type}({joined})"
    return f"{cpp_type}{{{joined}}}"


def _er_check_inline(tmp: str, state: _EmitState) -> str:
    # The one-line has_value check of the expression-level unwrap, in its
    # three dispositions. The propagate arm deliberately does NOT walk finally
    # frames -- the expression-level unwrap returns directly, unlike the
    # statement-level check below. Preserved, not endorsed.
    if state.try_except_label:
        if state.try_except_err_opt:
            return (f"if (!{tmp}.has_value()) {{ "
                    f"{state.try_except_err_opt} = std::move({tmp}.error()); "
                    f"goto {state.try_except_label}; }}")
        return f"if (!{tmp}.has_value()) goto {state.try_except_label};"
    if state.declares_error:
        # `tmp` dies at this return, so the error is moved out of it: no copy
        # of its payload per frame, and a non-copyable error propagates.
        return (f"if (!{tmp}.has_value()) "
                f"return ::tpy::make_unexpected(std::move({tmp}.error()));")
    return (f"if (!{tmp}.has_value()) "
            f'::tpy::tpy_panic("unhandled error return");')


def _staged_exit(staged: bool, state: _EmitState) -> bool:
    """An exit's lowering verdict that it runs a finally / `__exit__`
    chain first (`THIRReturn.staged`), checked against the chain this
    emit holds: the two are one fact."""
    assert staged == bool(state.finally_frames), (
        "an exit's staged verdict disagrees with the live finally chain")
    return staged


def _er_check_stmt(tmp: str, indent: str, state: _EmitState,
                   staged: bool) -> str:
    # The statement-block check line(s): the goto disposition (in a
    # return-tier try), the propagate disposition (in an @error_return body;
    # finally-aware -- active finally bodies run before the unexpected value
    # returns), or the top-level panic.
    if state.try_except_label:
        if state.try_except_err_opt:
            return (f"{indent}if (!{tmp}.has_value()) "
                    f"{{ {state.try_except_err_opt} = "
                    f"std::move({tmp}.error()); "
                    f"goto {state.try_except_label}; }}\n")
        return (f"{indent}if (!{tmp}.has_value()) "
                f"goto {state.try_except_label};\n")
    if state.declares_error:
        if not _staged_exit(staged, state):
            return (f"{indent}if (!{tmp}.has_value()) "
                    f"return ::tpy::make_unexpected(std::move({tmp}.error()));\n")
        body = io.StringIO()
        _emit_finally_return(
            body, f"::tpy::make_unexpected(std::move({tmp}.error()))",
            indent + INDENT, state)
        return (f"{indent}if (!{tmp}.has_value()) {{\n"
                f"{body.getvalue()}{indent}}}\n")
    return (f"{indent}if (!{tmp}.has_value()) "
            f'::tpy::tpy_panic("unhandled error return");\n')


def _emit_loop_exit(out: TextIO, indent: str, state: _EmitState,
                    *, is_break: bool) -> None:
    # Only frames pushed inside the innermost active loop body run (the first
    # index whose loop_depth >= the live loop count -- the stack is monotone
    # non-decreasing in loop_depth). A terminating finally suppresses the tail
    # -- control already left through it. A break out of an else-loop jumps
    # its `__after_else_N` label, which also escapes any intervening match
    # switch, so it precedes the switch reroute. The break tail otherwise
    # routes around an intervening match switch via the loop's
    # lazily-allocated `__loop_break_N` label (a bare `break;` would exit the
    # switch). C++ `continue` passes through a switch to the enclosing loop,
    # so the continue tail never reroutes.
    boundary = len(state.finally_frames)
    for i, fr in enumerate(state.finally_frames):
        if fr.loop_depth >= state.loop_depth:
            boundary = i
            break
    if boundary < len(state.finally_frames):
        _witness_chain("loop_exit", state, boundary)
    if _emit_finally_chain(out, indent, state, stop_at=boundary):
        _witness("try.chain_terminated")
        return
    if is_break and state.loop_else_labels and state.loop_else_labels[-1]:
        _witness("loop.break_else_goto")
        out.write(f"{indent}goto {state.loop_else_labels[-1]};\n")
        return
    if is_break and state.switch_depth > 0 and state.loop_break_labels:
        if not state.loop_break_labels[-1]:
            state.loop_break_labels[-1] = (
                f"__loop_break_{state.iter_counter.draw()}")
        _witness("match.loop_break_goto")
        out.write(f"{indent}goto {state.loop_break_labels[-1]};\n")
        return
    out.write(f"{indent}break;\n" if is_break else f"{indent}continue;\n")


def _emit_with(out: TextIO, stmt: THIRWith, indent_level: int,
               state: _EmitState) -> None:
    if not stmt.head_scope:
        _emit_with_items(out, stmt, indent_level, state)
        return
    # The scope the head's temporaries live in until the statement ends;
    # what the statement declares for after it (its pre-declarations, a
    # name a head binds) stays outside. A head binds such a name as its
    # item renders, after the scope's first lines are written: the scope's
    # lines are buffered and the names written ahead of them.
    indent = INDENT * indent_level
    _emit_hoist_decls(out, indent, stmt, state)
    scoped = io.StringIO()
    rebound: list[tuple[str, str]] = []
    _emit_with_items(scoped, replace(stmt, hoist_decls=()), indent_level + 1,
                     state, names_out=(out, indent), rebound=rebound)
    out.write(f"{indent}{{\n")
    out.write(scoped.getvalue())
    out.write(f"{indent}}}\n")
    for target, ptr in rebound:
        out.write(f"{indent}auto& {target} = *{ptr};\n")


def _emit_with_items(out: TextIO, stmt: THIRWith, indent_level: int,
                     state: _EmitState, *,
                     names_out: 'tuple[TextIO, str] | None' = None,
                     rebound: 'list[tuple[str, str]] | None' = None) -> None:
    # See THIRWith for the shape: per-item header lines, then one try/catch
    # layer per manager, closed innermost-first so the innermost __exit__ runs
    # first. The header flush is a no-op in the slice -- temp-registering
    # manager expressions are gate-rejected. Hoisted predecls render first.
    indent = INDENT * indent_level
    _emit_hoist_decls(out, indent, stmt, state)
    state.temps.flush(out, indent)
    ctx_ids: list[int] = []
    for item in stmt.items:
        n = state.with_counter.next()
        ctx_ids.append(n)
        ctx_cpp = _emit_expr(item.ctx_expr, state)
        # A fresh argument the manager keeps flushes before its line, in
        # the with's own scope; a name it binds, before that scope.
        if names_out is not None:
            state.temps.flush_named(*names_out)
        state.temps.flush(out, indent)
        if item.deref_manager:
            ctx_cpp = f"*({ctx_cpp})"
        ctx_bind = "auto&" if item.manager_borrowed else "auto"
        if item.frame_ctx is not None:
            # Resumable leaf owned manager with a frame home: the target's
            # frame field aliases `__enter__()`'s result, so the manager
            # lives in the skeleton-declared `__with_ctx_<K>` field and
            # `__ctx_N` binds through it (the frame_ctx arm).
            assert item.manager_fill is WriteFill.EMPLACE, item.manager_fill
            out.write(f"{indent}{item.frame_ctx.name}"
                      f".emplace({ctx_cpp});\n")
            out.write(f"{indent}auto& __ctx_{n} = "
                      f"(*{item.frame_ctx.name});\n")
        else:
            out.write(f"{indent}{ctx_bind} __ctx_{n} = {ctx_cpp};\n")
        target = (binding_cpp_name(item.target, item.binding)
                  if item.target is not None else None)
        if item.target_arm is WithTargetArm.VALUE:
            out.write(f"{indent}auto {target} = __ctx_{n}.__enter__();\n")
        elif item.target_arm is WithTargetArm.REF:
            out.write(f"{indent}auto& {target} = __ctx_{n}.__enter__();\n")
        elif item.target_arm is WithTargetArm.SCOPED_REF:
            assert names_out is not None and rebound is not None
            ptr = f"__with_target_{n}"
            names_out[0].write(
                f"{names_out[1]}{item.target_cpp}* {ptr} = nullptr;\n")
            rebound.append((target, ptr))
            out.write(f"{indent}auto& {target} = __ctx_{n}.__enter__();\n")
            out.write(f"{indent}{ptr} = &{target};\n")
        elif item.target_arm is WithTargetArm.PTR_DECL:
            out.write(f"{indent}{item.target_cpp}* {target} = "
                      f"&(__ctx_{n}.__enter__());\n")
        elif item.target_arm is WithTargetArm.ASSIGN_PTR:
            out.write(f"{indent}{target} = &(__ctx_{n}.__enter__());\n")
        elif item.target_arm is WithTargetArm.ASSIGN:
            out.write(f"{indent}{target} = __ctx_{n}.__enter__();\n")
        elif item.target_arm is WithTargetArm.FRAME_SLOT:
            assert item.target_fill is WriteFill.EMPLACE, item.target_fill
            out.write(f"{indent}{target}"
                      f".emplace(__ctx_{n}.__enter__());\n")
        elif item.target_arm is WithTargetArm.FRAME_FIELD:
            out.write(f"{indent}{target} = __ctx_{n}.__enter__();\n")
        elif item.target_arm is WithTargetArm.FRAME_POINTER:
            out.write(f"{indent}" + frame_with_pointer_bind(
                target, f"__ctx_{n}.__enter__()",
                item.target_field.name if item.target_field is not None
                else None, item.target_fill)
                + "\n")
        else:
            out.write(f"{indent}__ctx_{n}.__enter__();\n")
    # Per-layer terminates: the innermost layer carries body_terminates; once
    # an inner layer may suppress, every layer outside it can fall through.
    layer_term = [False] * len(stmt.items)
    t = stmt.body_terminates
    for k in range(len(stmt.items) - 1, -1, -1):
        layer_term[k] = t
        if stmt.items[k].can_suppress:
            t = False
    frames: list[_FinallyFrame] = []
    for k, (n, item) in enumerate(zip(ctx_ids, stmt.items)):
        fr = _FinallyFrame(
            ctx_n=n,
            exc_null_arg="nullptr" if item.takes_exc_val else "{}",
            loop_depth=state.loop_depth,
            guard_name=f"__fin_ran_{state.finally_guard_counter.next()}")
        frames.append(fr)
        state.finally_frames.append(fr)
    # Buffered so the exit sites inside the body settle each layer's guard
    # liveness before that layer's `try {` (and its decl) is written.
    body_buf = io.StringIO()
    _emit_stmts(body_buf, stmt.body, indent_level + len(stmt.items), state)
    for k in range(len(stmt.items)):
        g = (frames[k].guard_name
             if frames[k].guard_name in state.live_finally_guards else None)
        if g is not None:
            out.write(f"{INDENT * (indent_level + k)}bool {g} = false;\n")
        out.write(f"{INDENT * (indent_level + k)}try {{\n")
    out.write(body_buf.getvalue())
    for k in range(len(stmt.items) - 1, -1, -1):
        n, item = ctx_ids[k], stmt.items[k]
        ind = INDENT * (indent_level + k)
        body_ind = INDENT * (indent_level + k + 1)
        exc_null = "nullptr" if item.takes_exc_val else "{}"
        # The fall-through __exit__ copy sits after the catches, so a
        # throwing __exit__ isn't re-run by this layer's own catch-all.
        needs_after_label = item.can_suppress and not layer_term[k]
        guard = (frames[k].guard_name
                 if frames[k].guard_name in state.live_finally_guards else None)
        if not layer_term[k]:
            out.write(f"{body_ind}goto __with_exit_{n};\n")
        # Popped before the catch arms (the catches are fixed strings;
        # nothing walks the stack).
        state.finally_frames.pop()
        if item.can_suppress or item.takes_exc_val:
            exc_obj = f"&__exc_{n}" if item.takes_exc_val else "{}"
            out.write(f"{ind}}} catch (::tpy::BaseException& __exc_{n}) {{\n")
            # An exit-site __exit__ that raised IS the cleanup's own
            # exception: never re-call __exit__ with it, and never offer it
            # to __exit__ for suppression.
            if guard is not None:
                out.write(f"{body_ind}if ({guard}) throw;\n")
            if item.can_suppress:
                out.write(f"{body_ind}if (!__ctx_{n}.__exit__({{}}, "
                          f"{exc_obj}, {{}})) throw;\n")
                if needs_after_label:
                    out.write(f"{body_ind}goto __with_after_{n};\n")
            else:
                out.write(f"{body_ind}__ctx_{n}.__exit__({{}}, "
                          f"{exc_obj}, {{}});\n")
                out.write(f"{body_ind}throw;\n")
        out.write(f"{ind}}} catch (...) {{\n")
        if guard is not None:
            out.write(f"{body_ind}if ({guard}) throw;\n")
        out.write(f"{body_ind}__ctx_{n}.__exit__({{}}, {exc_null}, {{}});\n")
        out.write(f"{body_ind}throw;\n")
        out.write(f"{ind}}}\n")
        if not layer_term[k]:
            out.write(f"{ind}__with_exit_{n}:\n")
            out.write(f"{ind}__ctx_{n}.__exit__({{}}, {exc_null}, {{}});\n")
        if needs_after_label:
            out.write(f"{ind}__with_after_{n}:;\n")


def _emit_frame_wrapped(out: TextIO, inner_level: int, state: _EmitState,
                        stmt: THIRTry, emit_body) -> None:
    # The unified try/finally shape: the finally frame sits on the
    # stack while the body emits; the catch-path and normal-path copies emit
    # with the frame popped, so nested exits redirect through OUTER frames
    # only. `stmt.body_terminates` is the terminates fact of whatever the
    # frame wraps (see THIRTry) and elides the normal-path copy. The body
    # emits into a buffer first: an exit site inside it decides whether the
    # frame's guard is needed, which has to be declared before the `try {`.
    inner = INDENT * inner_level
    ast_fctx = None
    if state.ast_finally_push is not None:
        # Leaf mode: mirror this frame onto the skeleton's finally stack so
        # the resumable return hook's chain walk inlines the finally with the
        # SAME guard -- that push allocates the guard from the shared counter
        # and we reuse its name.
        def _fin_writer(w, ind, _stmts=stmt.finally_body):
            _emit_stmts(w, _stmts, len(ind) // len(INDENT), state)
        ast_fctx = state.ast_finally_push(_fin_writer,
                                          stmt.finally_terminates)
        guard_name = ast_fctx.guard_name
    else:
        guard_name = f"__fin_ran_{state.finally_guard_counter.next()}"
    fr = _FinallyFrame(
        loop_depth=state.loop_depth,
        stmts=stmt.finally_body,
        terminates=stmt.finally_terminates,
        guard_name=guard_name)
    state.finally_frames.append(fr)
    body_buf = io.StringIO()
    try:
        emit_body(body_buf, inner_level + 1)
    finally:
        if ast_fctx is not None:
            state.ast_finally_pop()
    guard = (fr.guard_name
             if fr.guard_name in state.live_finally_guards else None)
    if guard is not None:
        out.write(f"{inner}bool {guard} = false;\n")
    out.write(f"{inner}try {{\n")
    out.write(body_buf.getvalue())
    out.write(f"{inner}}} catch (...) {{\n")
    state.finally_frames.pop()
    if guard is not None:
        out.write(f"{INDENT * (inner_level + 1)}if (!{guard}) {{\n")
        _emit_stmts(out, stmt.finally_body, inner_level + 2, state)
        out.write(f"{INDENT * (inner_level + 1)}}}\n")
        # Always rethrow behind a guard: the guarded-true path carries the
        # exit-site copy's own exception, which must propagate even when the
        # finally body itself terminates.
        out.write(f"{INDENT * (inner_level + 1)}throw;\n")
    else:
        _emit_stmts(out, stmt.finally_body, inner_level + 1, state)
        if not stmt.finally_terminates:
            out.write(f"{INDENT * (inner_level + 1)}throw;\n")
    out.write(f"{inner}}}\n")
    if not stmt.body_terminates:
        _emit_stmts(out, stmt.finally_body, inner_level, state)


def _emit_try_except(out: TextIO, stmt: THIRTry, level: int,
                     state: _EmitState) -> None:
    # The throw-tier try: the C++ try, one catch arm per handler (headers
    # pre-rendered at lowering; the catch parameter IS the as-binding, under
    # its own C++ name), else jumping past via the goto label drawn from the
    # module-cumulative try_except_counter sink. Handlers close with `}` and
    # the next header appends ` catch ... {` on the same line, the final `}`
    # taking the newline.
    ind = INDENT * level
    label = ""
    if stmt.else_body:
        label = f"__after_else_{state.try_counter.next()}"
    out.write(f"{ind}try {{\n")
    _emit_stmts(out, stmt.try_body, level + 1, state)
    out.write(f"{ind}}}")
    for h in stmt.handlers:
        if h.cpp_type is None:
            out.write(" catch (...) {\n")
        elif h.binding:
            # The bound exception is an ordinary variable the handler may
            # write or pass to a mutable parameter.
            out.write(f" catch ({h.cpp_type}& {h.binding_cpp}) {{\n")
        else:
            out.write(f" catch (const {h.cpp_type}&) {{\n")
        # A bare `raise` in a throw-tier handler re-throws even when the
        # handler sits inside a return-tier handler body (ctx.in_except_tier
        # is reassigned per handler emit).
        prev_tier = state.in_except_tier
        state.in_except_tier = TryTier.THROW
        _emit_stmts(out, h.body, level + 1, state)
        state.in_except_tier = prev_tier
        if stmt.else_body:
            out.write(f"{INDENT * (level + 1)}goto {label};\n")
        out.write(f"{ind}}}")
    out.write("\n")
    if stmt.else_body:
        # Braced so the handlers' goto past it crosses no declaration.
        out.write(f"{ind}// else:\n")
        out.write(f"{ind}{{\n")
        _emit_stmts(out, stmt.else_body, level + 1, state)
        out.write(f"{ind}}}\n")
        out.write(f"{ind}{label}:;\n")


def _emit_try_return(out: TextIO, stmt: THIRTry, inner_level: int,
                     state: _EmitState) -> None:
    # The return tier (see THIRTry): the counter draws first, the optional
    # `__err_opt_N` capture decl, then the goto-dispatch body -- wrapped in
    # the finally frame when a finally is present. The label is live only
    # while the TRY body emits (restored before the else body), while err_opt
    # stays set until the whole statement closes (the bare-raise re-raise in
    # the handler reads it).
    inner = INDENT * inner_level
    h = stmt.handlers[0]
    n = state.try_counter.next()
    except_label = f"__except_{n}"
    after_label = f"__after_try_{n}"
    err_opt_var: 'str | None' = None
    prev_err_opt = state.try_except_err_opt
    if h.binding:
        err_opt_var = f"__err_opt_{n}"
        out.write(f"{inner}std::optional<{stmt.err_opt_cpp}> "
                  f"{err_opt_var};\n")
        state.try_except_err_opt = err_opt_var
        _witness("er.try_binding")

    def emit_try_except(o: TextIO, level: int) -> None:
        body_indent = INDENT * level
        prev_label = state.try_except_label
        state.try_except_label = except_label
        _emit_stmts(o, stmt.try_body, level, state)
        state.try_except_label = prev_label
        if stmt.else_body:
            # Braced so the try body's goto to the handler crosses no
            # declaration.
            o.write(f"{body_indent}// else:\n")
            o.write(f"{body_indent}{{\n")
            _emit_stmts(o, stmt.else_body, level + 1, state)
            o.write(f"{body_indent}}}\n")
        o.write(f"{body_indent}goto {after_label};\n")
        exc_display = h.source_display or "..."
        o.write(f"{body_indent}// except {exc_display}:\n")
        o.write(f"{body_indent}{except_label}:;\n")
        prev_tier = state.in_except_tier
        state.in_except_tier = TryTier.RETURN
        if h.binding and err_opt_var:
            o.write(f"{body_indent}{{\n")
            o.write(f"{INDENT * (level + 1)}auto& {h.binding_cpp} = "
                    f"*{err_opt_var};\n")
            _emit_stmts(o, h.body, level + 1, state)
            o.write(f"{body_indent}}}\n")
        else:
            _emit_stmts(o, h.body, level, state)
        state.in_except_tier = prev_tier
        o.write(f"{body_indent}{after_label}:;\n")

    _witness("er.try_return")
    if stmt.finally_body:
        _emit_frame_wrapped(out, inner_level, state, stmt, emit_try_except)
    else:
        emit_try_except(out, inner_level)
    state.try_except_err_opt = prev_err_opt


def _emit_try(out: TextIO, stmt: THIRTry, indent_level: int,
              state: _EmitState) -> None:
    # Dispatch over the routed tiers (see THIRTry). The hoisted predecls
    # render first.
    indent = INDENT * indent_level
    _emit_hoist_decls(out, indent, stmt, state)
    out.write(f"{indent}{{\n")
    inner_level = indent_level + 1
    if stmt.tier is TryTier.FINALLY_ONLY:
        _emit_frame_wrapped(
            out, inner_level, state, stmt,
            lambda o, lvl: _emit_stmts(o, stmt.try_body, lvl, state))
    elif stmt.tier is TryTier.RETURN:
        _emit_try_return(out, stmt, inner_level, state)
    elif stmt.finally_body:
        _emit_frame_wrapped(
            out, inner_level, state, stmt,
            lambda o, lvl: _emit_try_except(o, stmt, lvl, state))
    else:
        _emit_try_except(out, stmt, inner_level, state)
    out.write(f"{indent}}}\n")



def _emit_match_arm_body(out: 'TextIO', entry, lvl: int,
                         state: '_EmitState') -> None:
    """One scalar-tier arm-body point. In resumable dispatch-hook mode the
    body is a BB chain the skeleton walks -- call its arm hook with the
    case's body key; sync matches emit the lowered body."""
    if state.match_arm_hook is not None and entry.arm_case is not None:
        state.match_arm_hook(entry.arm_case, lvl)
        return
    _emit_stmts(out, entry.body, lvl, state)


def _emit_match(out: TextIO, stmt: THIRMatch, indent_level: int,
                state: _EmitState) -> None:
    # The scalar tiers (see THIRMatch): the hoisted predecls, the numbered
    # subject binding, then the tier body. ONE counter draw per match
    # (subject + inner names off a single bump; the inner name is an
    # Optional-tier concern); the guarded tiers' second draw is
    # gate-rejected.
    indent = INDENT * indent_level
    _emit_hoist_decls(out, indent, stmt, state)
    state.match_counter += 1
    subject = f"__match_subject_{state.match_counter}"
    if stmt.subject is None:
        # A `None` subject: nothing to bind, its effects run here.
        if stmt.subject_effect is not None:
            _emit_stmt(out, stmt.subject_effect, indent_level, state)
    else:
        binding = "auto&" if stmt.subject_ref else "auto"
        subject_cpp = _emit_expr(stmt.subject, state)
        if stmt.head_scope:
            # The subject's temporaries live in a scope of the statement's
            # own until it ends; a name the subject binds, outside it.
            state.temps.flush_named(out, indent)
            out.write(f"{indent}{{\n")
            outer_indent, indent_level = indent, indent_level + 1
            indent = INDENT * indent_level
        # Subject arg temps flush before the bind line; admitted subjects
        # rarely carry any, but a call-rooted rvalue subject can.
        state.temps.flush(out, indent)
        out.write(f"{indent}{binding} {subject} = {subject_cpp};\n")
    if stmt.strategy == "if_elif":
        _emit_match_if_elif(out, stmt, indent_level, state, subject)
    elif stmt.strategy == "if_elif_guarded":
        _emit_match_if_elif_guarded(out, stmt, indent_level, state, subject)
    elif stmt.strategy == "switch_union":
        _emit_match_switch_union(out, stmt, indent_level, state, subject)
    elif stmt.strategy == "guarded_union":
        _emit_match_guarded_union(out, stmt, indent_level, state, subject)
    elif stmt.strategy == "if_elif_record":
        _emit_match_if_elif_record(out, stmt, indent_level, state, subject)
    elif stmt.strategy == "guarded_record":
        _emit_match_guarded_record(out, stmt, indent_level, state, subject)
    elif stmt.strategy == "optional_partition":
        _emit_match_optional(out, stmt, indent_level, state, subject)
    elif stmt.strategy == "if_elif_optional":
        _emit_match_if_elif_optional(out, stmt, indent_level, state, subject)
    elif stmt.strategy == "if_elif_optional_guarded":
        _emit_match_if_elif_optional_guarded(out, stmt, indent_level, state,
                                             subject)
    elif stmt.strategy == "switch_str":
        _emit_match_switch_str(out, stmt, indent_level, state, subject)
    elif stmt.strategy == "poly_if_elif":
        _emit_match_poly_if_elif(out, stmt, indent_level, state, subject)
    elif stmt.strategy == "poly_guarded":
        _emit_match_poly_guarded(out, stmt, indent_level, state, subject)
    else:
        _emit_match_switch(out, stmt, indent_level, state, subject)
    if stmt.emit_unreachable:
        out.write(f"{indent}::std::unreachable();\n")
    if stmt.subject is not None and stmt.head_scope:
        out.write(f"{outer_indent}}}\n")


def _emit_match_binding(out: TextIO, binding: 'THIRMatchBinding | None',
                        subject: str, inner: str,
                        bases: 'dict[str, str] | None' = None) -> None:
    # The value-subject binding arms, mode folded at lowering (see
    # THIRMatchBinding); the arm block's first line, before the body. A
    # field capture composes the `.field` accessor onto the base spelling.
    # Nested rows: `base_name` swaps the base for a previously-bound name
    # (recorded in `bases`); mode 'field_alias' draws a
    # `__field_{parent}_{field}` temp, its name derived from the runtime base
    # spelling.
    if binding is None:
        return
    base = subject
    if binding.base_name is not None:
        assert bases is not None and binding.base_name in bases, \
            "match binding references an unbound base name"
        base = bases[binding.base_name]
    rhs = f"{binding.subject_prefix}{base}{binding.subject_suffix}"
    if binding.mode == "field_alias":
        parent = f"{base}{binding.alias_path}"
        parent_sfx = parent.replace(".", "_").replace("*", "").lstrip("_")
        temp = f"__field_{parent_sfx}_{binding.name}"
        out.write(f"{inner}auto& {temp} = {rhs};\n")
        if bases is not None:
            bases[binding.name] = temp
        return
    name = binding_cpp_name(binding.name, binding.binding)
    if bases is not None:
        bases[binding.name] = name
    if binding.mode == "assign":
        out.write(f"{inner}{name} = {rhs};\n")
    elif binding.mode == "assign_addr":
        out.write(f"{inner}{name} = &({rhs});\n")
    elif binding.mode == "assign_move":
        if binding.fill is WriteFill.WRITE:
            out.write(f"{inner}" + _slot_write_cpp(
                name, f"std::move({rhs})", binding.fill) + ";\n")
        else:
            out.write(f"{inner}{name} = std::move({rhs});\n")
    elif binding.mode == "frame_emplace":
        # Resumable dispatch-hook capture into a frame_slot local: the
        # slot's emplace copy, a frame-resident bind.
        out.write(f"{inner}{name}.emplace({rhs});\n")
    elif binding.mode == "copy":
        out.write(f"{inner}auto {name} = {rhs};\n")
    else:
        # A capture const by its record is spelled const: the subject the
        # alias reads may be mutable storage holding a readonly value.
        rec = binding.binding
        const = "const " if rec is not None and rec.const else ""
        out.write(f"{inner}{const}auto& {name} = {rhs};\n")


def _emit_match_whole_bindings(out: TextIO, entry: THIRMatchArmEntry,
                               subject: str, inner: str,
                               case_var: 'str | None' = None) -> None:
    # The arm's whole-subject binding lines, in source order: the `as`
    # target last (`case x as y:` renders `x = ...;` then `y = ...;`). Every
    # tier binds through here, including the tiers that still reject the
    # two-binding arm, so admitting `case x as y:` on one of them cannot
    # silently drop the first name.
    #
    # `case_var` is the rhs a `from_case_var` binding reads -- the tier's
    # extracted alias (`__case_i`, the Optional deref). A tier with no such
    # alias passes none and every binding reads the subject.
    for b in (*entry.pre_bindings,
              *((entry.binding,) if entry.binding is not None else ())):
        rhs = (case_var if case_var is not None and b.from_case_var
               else subject)
        _emit_match_binding(out, b, rhs, inner)


def _emit_match_switch(out: TextIO, stmt: THIRMatch, indent_level: int,
                       state: _EmitState, subject: str) -> None:
    # _emit_switch_groups: the default-goto label draws its counter bump
    # before the switch head; per group the arm comment (the FIRST entry's
    # loc), the case label(s), then either the single-unguarded short path
    # (binding, body one level in) or the guard chain (every entry's
    # binding first, deduped by name, then `if (g) { ... } else if ... }
    # else { ... }` with bodies two levels in; an all-guarded labeled group
    # ends the chain with `} else { goto __match_default_N; }`). A group
    # closes with `break;` unless every path through it terminates (an
    # all-guarded group keeps it: a taken guard body MAY reach it). The
    # always-match group was placed last at lowering.
    indent = INDENT * indent_level
    inner = INDENT * (indent_level + 1)
    default_label = None
    if stmt.default_goto:
        state.match_counter += 1
        default_label = f"__match_default_{state.match_counter}"
    out.write(f"{indent}switch ({subject}) {{\n")
    state.switch_depth += 1
    for arm in stmt.arms:
        if not arm.labels:
            if default_label is not None:
                out.write(f"{indent}default: {default_label}: {{\n")
            else:
                out.write(f"{indent}default: {{\n")
        elif len(arm.labels) == 1:
            out.write(f"{indent}case {arm.labels[0]}: {{\n")
        else:
            for label in arm.labels:
                out.write(f"{indent}case {label}:\n")
            out.write(f"{indent}{{\n")
        if len(arm.entries) == 1 and arm.entries[0].guard is None:
            entry = arm.entries[0]
            _emit_match_whole_bindings(out, entry, subject, inner)
            _emit_match_arm_body(out, entry, indent_level + 1, state)
        else:
            emitted: set[str] = set()
            for entry in arm.entries:
                for b in (*entry.pre_bindings,
                          *((entry.binding,) if entry.binding is not None
                            else ())):
                    if b.name in emitted:
                        continue
                    _emit_match_binding(out, b, subject, inner)
                    emitted.add(b.name)
            has_unguarded = any(e.guard is None for e in arm.entries)
            # Every guard of the chain is tested before its `if` opens:
            # the first whenever the arm is reached, the rest behind it.
            guards = [_match_guard(out, e.guard, state, inner,
                                   behind=k > 0)
                      for k, e in enumerate(e for e in arm.entries
                                            if e.guard is not None)]
            if_opened = False
            for entry in arm.entries:
                if entry.guard is not None:
                    keyword = "if" if not if_opened else "} else if"
                    if_opened = True
                    out.write(f"{inner}{keyword} ({guards.pop(0)}) {{\n")
                else:
                    out.write(f"{inner}}} else {{\n")
                _emit_match_arm_body(out, entry, indent_level + 2, state)
            # The fallback is the chain's last `else`: a statement after the
            # chain would also run once a taken guard body falls off its end.
            if (not has_unguarded and default_label is not None
                    and arm.labels):
                out.write(f"{inner}}} else {{\n")
                out.write(f"{inner}{INDENT}goto {default_label};\n")
            out.write(f"{inner}}}\n")
        # A group whose every path terminates never reaches its `break;`
        # (the unguarded entry, when present, is the chain's last `else`).
        if not (any(e.guard is None for e in arm.entries)
                and all(e.body_terminates for e in arm.entries)):
            out.write(f"{inner}break;\n")
        out.write(f"{indent}}}\n")
    if stmt.synthetic_default:
        out.write(f"{indent}default: break;\n")
    state.switch_depth -= 1
    out.write(f"{indent}}}\n")


def _emit_match_switch_union(out: TextIO, stmt: THIRMatch, indent_level: int,
                             state: _EmitState, subject: str) -> None:
    # The union switch tier: `switch (subject.index())`, arms in SOURCE
    # order (`default:` emits in place -- no regrouping), numeric variant-
    # index case labels, the `__case_{i}` extraction alias when sema
    # narrowing drew one (`auto& __case_i = [*]std::get<idx>(subject);`),
    # the `as` binding against the alias (or the composed get), stacked
    # index labels for binding-free or-patterns, and a `break;` per arm
    # whose body does not terminate. A wrapper subject dispatches through
    # its `.value` variant member (both the switch head and the get
    # positions).
    indent = INDENT * indent_level
    inner = INDENT * (indent_level + 1)
    variant = f"{subject}.value" if stmt.wrapper_value else subject
    out.write(f"{indent}switch ({variant}.index()) {{\n")
    state.switch_depth += 1
    for arm in stmt.arms:
        entry = arm.entries[0]
        if not arm.labels:
            out.write(f"{indent}default: {{\n")
        elif len(arm.labels) == 1:
            out.write(f"{indent}case {arm.labels[0]}: {{\n")
        else:
            for label in arm.labels:
                out.write(f"{indent}case {label}:\n")
            out.write(f"{indent}{{\n")
        get = None
        if entry.variant_index is not None:
            deref = "*" if _member_pointer(stmt, entry.variant_index) else ""
            get = f"{deref}std::get<{entry.variant_index}>({variant})"
        if entry.case_alias is not None:
            out.write(f"{inner}auto& {entry.case_alias} = {get};\n")
        bases: dict[str, str] = {}
        for fb in entry.field_bindings:
            # Keyword captures always draw the alias, so the base is it.
            _emit_match_binding(out, fb, entry.case_alias, inner, bases)
        _emit_match_whole_bindings(out, entry, subject, inner,
                                   entry.case_alias or get)
        _emit_match_arm_body(out, entry, indent_level + 1, state)
        if not entry.body_terminates:
            out.write(f"{inner}break;\n")
        out.write(f"{indent}}}\n")
    state.switch_depth -= 1
    out.write(f"{indent}}}\n")


def _member_pointer(stmt: THIRMatch, index: int) -> bool:
    return bool(stmt.member_pointers) and stmt.member_pointers[index]


class _MatchEnd:
    """The goto tiers' `__match_end_N` label. An arm whose body terminates
    never reaches its goto, so none is written; the label is written only
    when some goto targets it (an unused label is a -Wunused-label)."""

    def __init__(self, label: str) -> None:
        self.label = label
        self.used = False

    def goto(self, out: TextIO, at: str, entry: THIRMatchArmEntry) -> None:
        if entry.body_terminates:
            return
        self.used = True
        out.write(f"{at}goto {self.label};\n")

    def close(self, out: TextIO, at: str) -> None:
        if self.used:
            out.write(f"{at}{self.label}:;\n")


def _emit_match_guarded_union(out: TextIO, stmt: THIRMatch,
                              indent_level: int, state: _EmitState,
                              subject: str) -> None:
    # The guarded union tier: the end label draws the second per-function
    # counter bump BEFORE the switch;
    # per index group the case label, the once-per-block `__case_{idx}`
    # extraction (when any class entry drew it), then each entry -- its
    # source comment at INNER indent (unlike the unguarded tiers' case
    # indent), an extra `{ }` scope when the group has >1 entries (name
    # collisions between arms), the binding (capture/as -- vs the subject
    # for always-match entries, vs the alias for class entries), the guard
    # as `if (guard) { <body> goto end; }` one level deeper, or the
    # unguarded `<body> goto end;` inline; `break;` closes each block
    # unless its last entry is unconditional with a terminating body. The
    # trailing end label writes UNINDENTED, at column 0.
    indent = INDENT * indent_level
    inner = INDENT * (indent_level + 1)
    inner2 = INDENT * (indent_level + 2)
    state.match_counter += 1
    end = _MatchEnd(f"__match_end_{state.match_counter}")
    # A wrapper subject dispatches through its `.value` variant member
    # (both the switch head and the get positions), like the unguarded tier.
    variant = f"{subject}.value" if stmt.wrapper_value else subject
    out.write(f"{indent}switch ({variant}.index()) {{\n")
    state.switch_depth += 1
    for arm in stmt.arms:
        alias_entry = next((e for e in arm.entries
                            if e.case_alias is not None), None)
        alias = alias_entry.case_alias if alias_entry is not None else None
        if not arm.labels:
            out.write(f"{indent}default: {{\n")
        else:
            out.write(f"{indent}case {arm.labels[0]}: {{\n")
            if alias is not None:
                deref = ("*" if _member_pointer(stmt, alias_entry.variant_index)
                         else "")
                out.write(f"{inner}auto& {alias} = "
                          f"{deref}std::get<{arm.labels[0]}>({variant});\n")
        use_scope = len(arm.entries) > 1
        bind_indent = inner2 if use_scope else inner
        for entry in arm.entries:
            if use_scope:
                out.write(f"{inner}{{\n")
            bases: dict[str, str] = {}
            if not entry.field_conds:
                # No field conditions: bindings precede the guard (it may
                # read them). With conditions they move INSIDE the if block
                # below.
                for fb in entry.field_bindings:
                    _emit_match_binding(out, fb, alias, bind_indent, bases)
                _emit_match_whole_bindings(out, entry, subject, bind_indent,
                                           alias)
            if entry.field_conds or entry.guard is not None:
                cond_parts = [f"{pre}{alias}{suf}"
                              for pre, suf in entry.field_conds]
                if entry.guard is not None:
                    cond_parts.append(_match_guard(
                        out, entry.guard, state, bind_indent,
                        behind=bool(cond_parts)))
                out.write(f"{bind_indent}if "
                          f"({' && '.join(cond_parts)}) {{\n")
                lvl = indent_level + (3 if use_scope else 2)
                if entry.field_conds:
                    body_indent = INDENT * lvl
                    for fb in entry.field_bindings:
                        _emit_match_binding(out, fb, alias, body_indent,
                                            bases)
                    _emit_match_whole_bindings(out, entry, subject,
                                               body_indent, alias)
                _emit_match_arm_body(out, entry, lvl, state)
                end.goto(out, INDENT * lvl, entry)
                out.write(f"{bind_indent}}}\n")
            else:
                lvl = indent_level + (2 if use_scope else 1)
                _emit_match_arm_body(out, entry, lvl, state)
                end.goto(out, INDENT * lvl, entry)
            if use_scope:
                out.write(f"{inner}}}\n")
        last = arm.entries[-1]
        if not (last.guard is None and not last.field_conds
                and last.body_terminates):
            out.write(f"{inner}break;\n")
        out.write(f"{indent}}}\n")
    state.switch_depth -= 1
    out.write(f"{indent}}}\n")
    end.close(out, "")


def _emit_poly_whole_binding(out: TextIO, entry: THIRMatchArmEntry,
                             subject: str, at: str) -> None:
    # The whole-subject capture/`as` bindings: vs the `__case_i` alias for a
    # class arm (`from_case_var`), vs the subject otherwise.
    _emit_match_whole_bindings(out, entry, subject, at, entry.case_alias)


def _emit_match_poly_if_elif(out: TextIO, stmt: THIRMatch,
                             indent_level: int, state: _EmitState,
                             subject: str) -> None:
    # The polymorphic chain: per class arm the C++17 if-init cast
    # (poly_cast composed around the subject), the `__case_i` ref line,
    # field bindings + the `as` binding against the alias, the body one
    # level in; or-arms the ||-joined null tests; the always-match arm the
    # chain's `{` / `} else {`. One trailing `}` closes the chain (also for
    # a non-exhaustive chain with no else arm).
    indent = INDENT * indent_level
    inner = INDENT * (indent_level + 1)
    for i, arm in enumerate(stmt.arms):
        entry = arm.entries[0]
        if entry.poly_cast is not None:
            keyword = "if" if i == 0 else "} else if"
            pre, suf = entry.poly_cast
            out.write(f"{indent}{keyword} ({pre}{subject}{suf}) {{\n")
            out.write(f"{inner}{entry.poly_ref_decl}\n")
            for fb in entry.field_bindings:
                _emit_match_binding(out, fb, entry.case_alias, inner)
            _emit_poly_whole_binding(out, entry, subject, inner)
        elif entry.poly_or_conds is not None:
            keyword = "if" if i == 0 else "} else if"
            cond = " || ".join(f"{p}{subject}{s}"
                               for p, s in entry.poly_or_conds)
            out.write(f"{indent}{keyword} ({cond}) {{\n")
            _emit_poly_whole_binding(out, entry, subject, inner)
        else:
            out.write(f"{indent}{{\n" if i == 0 else f"{indent}}} else {{\n")
            _emit_poly_whole_binding(out, entry, subject, inner)
        _emit_stmts(out, entry.body, indent_level + 1, state)
    if stmt.arms:
        out.write(f"{indent}}}\n")


def _emit_match_poly_guarded(out: TextIO, stmt: THIRMatch,
                             indent_level: int, state: _EmitState,
                             subject: str) -> None:
    # The guarded polymorphic chain: the end label draws the second counter
    # bump; class arms are standalone
    # `if (cast) {` blocks -- alias + bindings first, then the field-cond /
    # guard `if` gating body + `goto end` (or the inline body + goto when
    # unconditional); or-arms AND the guard into the block condition;
    # always-match arms bind at the OUTER indent, a guarded one gates the
    # body, an unguarded one is a bare block with NO goto (it falls through
    # to the label). The end label writes INDENTED (unlike the
    # guarded-union tier's column-0 write).
    indent = INDENT * indent_level
    inner = INDENT * (indent_level + 1)
    state.match_counter += 1
    end = _MatchEnd(f"__match_end_{state.match_counter}")
    for arm in stmt.arms:
        entry = arm.entries[0]
        if entry.poly_cast is not None:
            pre, suf = entry.poly_cast
            out.write(f"{indent}if ({pre}{subject}{suf}) {{\n")
            out.write(f"{inner}{entry.poly_ref_decl}\n")
            for fb in entry.field_bindings:
                _emit_match_binding(out, fb, entry.case_alias, inner)
            _emit_poly_whole_binding(out, entry, subject, inner)
            cond_parts = [f"{p}{entry.case_alias}{s}"
                          for p, s in entry.field_conds]
            if entry.guard is not None:
                cond_parts.append(_match_guard(out, entry.guard, state, inner,
                                               behind=bool(cond_parts)))
            if cond_parts:
                out.write(f"{inner}if ({' && '.join(cond_parts)}) {{\n")
                _emit_stmts(out, entry.body, indent_level + 2, state)
                end.goto(out, f"{inner}    ", entry)
                out.write(f"{inner}}}\n")
            else:
                _emit_stmts(out, entry.body, indent_level + 1, state)
                end.goto(out, inner, entry)
            out.write(f"{indent}}}\n")
        elif entry.poly_or_conds is not None:
            cond = " || ".join(f"{p}{subject}{s}"
                               for p, s in entry.poly_or_conds)
            if entry.guard is not None:
                guard = _match_guard(out, entry.guard, state, indent,
                                     behind=True)
                cond = f"({cond}) && {guard}"
            out.write(f"{indent}if ({cond}) {{\n")
            _emit_poly_whole_binding(out, entry, subject, inner)
            _emit_stmts(out, entry.body, indent_level + 1, state)
            end.goto(out, inner, entry)
            out.write(f"{indent}}}\n")
        else:
            _emit_poly_whole_binding(out, entry, subject, indent)
            if entry.guard is not None:
                cond = _match_guard(out, entry.guard, state, indent,
                                    behind=False)
                out.write(f"{indent}if ({cond}) {{\n")
                _emit_stmts(out, entry.body, indent_level + 1, state)
                end.goto(out, inner, entry)
                out.write(f"{indent}}}\n")
            else:
                out.write(f"{indent}{{\n")
                _emit_stmts(out, entry.body, indent_level + 1, state)
                out.write(f"{indent}}}\n")
    end.close(out, indent)


def _emit_match_optional(out: TextIO, stmt: THIRMatch, indent_level: int,
                         state: _EmitState, subject: str) -> None:
    # The optimized-Optional tier over the pointer-repr subject slice (see
    # THIRMatch.none_entry): the None arm's comment at the OUTER indent, then
    # `if (subj == nullptr) { <none body> } else {` (or the bare
    # `if (subj != nullptr) {` when no None arm exists), the
    # `__match_inner_N` deref alias, and the single always-match inner block
    # -- `_emit_optional_inner_record`'s no-field `{` ... `}` (comment at the
    # else level, binding vs the alias, body two levels in). The inner name
    # must snapshot the subject's counter draw BEFORE the None body emits: a
    # nested match in there bumps the counter, and each match's names are
    # saved and restored around it. No switch, so no switch_depth
    # bracket -- a `break` in an arm body exits the loop directly.
    indent = INDENT * indent_level
    inner = INDENT * (indent_level + 1)
    inner2 = INDENT * (indent_level + 2)
    inner_name = f"__match_inner_{state.match_counter}"
    if stmt.none_trait_repr:
        null_cond = opt_has_value_cpp(subject, negate=True)
        has_value_cond = opt_has_value_cpp(subject)
    elif stmt.none_value_repr:
        null_cond = f"!{subject}.has_value()"
        has_value_cond = f"{subject}.has_value()"
    else:
        null_cond = f"{subject} == nullptr"
        has_value_cond = f"{subject} != nullptr"
    if stmt.none_entry is not None:
        out.write(f"{indent}if ({null_cond}) {{\n")
        _emit_match_arm_body(out, stmt.none_entry, indent_level + 1, state)
        out.write(f"{indent}}} else {{\n")
    else:
        out.write(f"{indent}if ({has_value_cond}) {{\n")
    out.write(f"{inner}auto& {inner_name} = (*{subject});\n")
    if stmt.inner_strategy is None:
        entry = stmt.arms[0].entries[0]
        out.write(f"{inner}{{\n")
        _emit_match_whole_bindings(out, entry, inner_name, inner2)
        _emit_stmts(out, entry.body, indent_level + 2, state)
        out.write(f"{inner}}}\n")
    elif stmt.inner_strategy == "if_elif":
        _emit_match_if_elif(out, stmt, indent_level + 1, state, inner_name,
                            paren_or=False)
    elif stmt.inner_strategy == "if_elif_record":
        # The inner record shape is the record tier's unguarded chain over
        # the deref alias, one level in (guarded/true-alt shapes are
        # gate-rejected), so the record chain emitter is reused verbatim.
        _emit_match_if_elif_record(out, stmt, indent_level + 1, state,
                                   inner_name)
    else:  # switch_enum / switch_primitive over the inner alias
        _emit_match_switch(out, stmt, indent_level + 1, state, inner_name)
    out.write(f"{indent}}}\n")


def _opt_chain_cond(opt_conds, subject: str) -> str:
    # The Optional condition join: per group the (prefix, suffix) pieces
    # composed around the subject and &&-joined; groups ||-joined, or-pattern
    # alternatives parenthesized (the bare null alternative is not).
    parts = []
    for paren, pieces in opt_conds:
        rendered = " && ".join(f"{pre}{subject}{suf}" for pre, suf in pieces)
        parts.append(f"({rendered})" if paren else rendered)
    return " || ".join(parts)


def _emit_match_opt_arm_bindings(out: TextIO, entry: THIRMatchArmEntry,
                                 subject: str, inner: str) -> None:
    # The Optional arm bindings: class-arm field captures
    # against the `(*subj)` deref, then the whole-subject capture/`as`
    # binding -- the deref for a value-side binding (from_case_var), the
    # full Optional for sema's binds_full_optional.
    deref = f"(*{subject})"
    for fb in entry.field_bindings:
        _emit_match_binding(out, fb, deref, inner)
    _emit_match_whole_bindings(out, entry, subject, inner, deref)


def _emit_match_if_elif_optional(out: TextIO, stmt: THIRMatch,
                                 indent_level: int, state: _EmitState,
                                 subject: str) -> None:
    # The Optional chain, unguarded, arms in source order:
    # per arm the comment, `if (cond) {` / `} else if (cond) {` off the
    # pre-rendered opt_conds (the always-match arm is `{` / `} else {`),
    # the bindings, the body one level in; one closing brace ends the chain.
    indent = INDENT * indent_level
    inner = INDENT * (indent_level + 1)
    for i, arm in enumerate(stmt.arms):
        entry = arm.entries[0]
        if entry.opt_conds is None:
            out.write(f"{indent}{{\n" if i == 0 else f"{indent}}} else {{\n")
        else:
            cond = _opt_chain_cond(entry.opt_conds, subject)
            keyword = "if" if i == 0 else "} else if"
            out.write(f"{indent}{keyword} ({cond}) {{\n")
        _emit_match_opt_arm_bindings(out, entry, subject, inner)
        _emit_match_arm_body(out, entry, indent_level + 1, state)
    if stmt.arms:
        out.write(f"{indent}}}\n")


def _match_guard(out: TextIO, guard: THIRExpr, state: _EmitState,
                 indent: str, *, behind: bool) -> str:
    """A match guard's test. Its argument temps are declared before the
    `if` that tests it (at `indent`), as an `if` condition's are -- banked
    where the guard runs only behind another test (`behind`: a pattern's
    condition it is `&&`-joined to, an earlier arm's `if` of a chain), so
    they are evaluated only when it is."""
    cond = (_conditional(lambda: _emit_expr(guard, state), state) if behind
            else _emit_expr(guard, state))
    state.temps.flush(out, indent)
    return cond


def _emit_match_goto_tail(out: TextIO, entry, indent_level: int,
                          state: _EmitState, end: '_MatchEnd') -> None:
    # The guarded arm tail: inside an opened arm block (bindings already
    # emitted), the guard as `if (guard) { <body> goto end; }` two levels
    # in, or the unguarded body + goto one level; closes the block.
    indent = INDENT * indent_level
    inner = INDENT * (indent_level + 1)
    if entry.guard is not None:
        cond = _match_guard(out, entry.guard, state, inner, behind=False)
        out.write(f"{inner}if ({cond}) {{\n")
        _emit_match_arm_body(out, entry, indent_level + 2, state)
        end.goto(out, INDENT * (indent_level + 2), entry)
        out.write(f"{inner}}}\n")
    else:
        _emit_match_arm_body(out, entry, indent_level + 1, state)
        end.goto(out, inner, entry)
    out.write(f"{indent}}}\n")


def _emit_match_if_elif_optional_guarded(out: TextIO, stmt: THIRMatch,
                                         indent_level: int,
                                         state: _EmitState,
                                         subject: str) -> None:
    # The guarded Optional chain's standalone-if + goto shape (the
    # end label draws the second per-function counter bump): each arm opens
    # its own `if (cond) {` (bare `{` for an always-match arm), binds, then
    # the goto tail. The label line closes the match at the arm indent.
    indent = INDENT * indent_level
    inner = INDENT * (indent_level + 1)
    state.match_counter += 1
    end = _MatchEnd(f"__match_end_{state.match_counter}")
    for arm in stmt.arms:
        entry = arm.entries[0]
        if entry.opt_conds is None:
            out.write(f"{indent}{{\n")
        else:
            cond = _opt_chain_cond(entry.opt_conds, subject)
            out.write(f"{indent}if ({cond}) {{\n")
        _emit_match_opt_arm_bindings(out, entry, subject, inner)
        _emit_match_goto_tail(out, entry, indent_level, state, end)
    end.close(out, indent)


def _emit_match_switch_str(out: TextIO, stmt: THIRMatch, indent_level: int,
                           state: _EmitState, subject: str) -> None:
    # The str switch tier: the end label draws the second per-function
    # counter bump; the guarded-literal prefix arms (standalone `if (cond)
    # {` + binding + goto tail, source order); the discriminator switch --
    # `switch (subj.size())` for 'length', or `switch (static_cast<unsigned
    # char>(subj[i]))` inside a `size() >= i+1` guard for 'char_at' (one
    # extra indent level); per bucket the pre-rendered case label, per
    # entry the comment + `if (subj == "lit") {` + binding + body + goto +
    # close, then the unconditional `break;`; no `default:`. The trailing
    # wildcard/capture arms are bare blocks with the goto tail. The
    # switch_depth bracket wraps only the switch, so a loop `break` in a
    # bucket body renders the goto escape while prefix/trailing bodies
    # break the loop directly.
    indent = INDENT * indent_level
    inner = INDENT * (indent_level + 1)
    state.match_counter += 1
    end = _MatchEnd(f"__match_end_{state.match_counter}")
    for entry in stmt.str_guarded:
        cond = _opt_chain_cond(entry.opt_conds, subject)
        out.write(f"{indent}if ({cond}) {{\n")
        _emit_match_whole_bindings(out, entry, subject, inner)
        _emit_match_goto_tail(out, entry, indent_level, state, end)
    if stmt.str_disc_kind == "char_at":
        out.write(f"{indent}if ({subject}.size() >= "
                  f"{stmt.str_disc_param + 1}) {{\n")
        sw_level = indent_level + 1
        out.write(f"{inner}switch (static_cast<unsigned char>"
                  f"({subject}[{stmt.str_disc_param}])) {{\n")
    else:
        sw_level = indent_level
        out.write(f"{indent}switch ({subject}.size()) {{\n")
    sw_indent = INDENT * sw_level
    sw_inner = INDENT * (sw_level + 1)
    sw_deep = INDENT * (sw_level + 2)
    state.switch_depth += 1
    for arm in stmt.arms:
        out.write(f"{sw_indent}case {arm.labels[0]}: {{\n")
        for entry in arm.entries:
            cond = _opt_chain_cond(entry.opt_conds, subject)
            out.write(f"{sw_inner}if ({cond}) {{\n")
            _emit_match_whole_bindings(out, entry, subject, sw_deep)
            _emit_match_arm_body(out, entry, sw_level + 2, state)
            end.goto(out, sw_deep, entry)
            out.write(f"{sw_inner}}}\n")
        out.write(f"{sw_inner}break;\n")
        out.write(f"{sw_indent}}}\n")
    state.switch_depth -= 1
    out.write(f"{sw_indent}}}\n")
    if stmt.str_disc_kind == "char_at":
        out.write(f"{indent}}}\n")
    for entry in stmt.str_trailing:
        out.write(f"{indent}{{\n")
        _emit_match_whole_bindings(out, entry, subject, inner)
        _emit_match_goto_tail(out, entry, indent_level, state, end)
    end.close(out, indent)


def _emit_match_if_elif(out: TextIO, stmt: THIRMatch, indent_level: int,
                        state: _EmitState, subject: str,
                        paren_or: bool = True) -> None:
    # The scalar chain, unguarded, arms in source order: per arm the
    # comment, then `if (cond) {` / `} else if (cond) {` (the wildcard arm is
    # `{` / `} else {`), the body one level in; one closing brace ends the
    # chain. Conditions compose `{subject} == {rhs}` per pre-rendered
    # alternative, or-patterns ||-joined in parens (a single alternative
    # stays bare). No break, no default,
    # no switch_depth: a chain is not a switch, so `break` inside an arm
    # exits the loop directly like any if body.
    indent = INDENT * indent_level
    inner = INDENT * (indent_level + 1)
    # Each guard runs behind its arm's test, and is tested before the
    # chain opens.
    guards = [None if arm.entries[0].guard is None or not arm.labels
              else _match_guard(out, arm.entries[0].guard, state, indent,
                                behind=True)
              for arm in stmt.arms]
    for i, arm in enumerate(stmt.arms):
        entry = arm.entries[0]
        if not arm.labels:
            out.write(f"{indent}{{\n" if i == 0 else f"{indent}}} else {{\n")
        else:
            conds = [f"{subject} == {rhs}" for rhs in arm.labels]
            # The Optional inner chain joins or-alternatives bare; the
            # top-level chain wraps them in parens.
            joined = " || ".join(conds)
            cond = (conds[0] if len(conds) == 1
                    else joined if not paren_or else f"({joined})")
            if entry.guard is not None:
                # A guard on a chain arm folds into its condition: there is no
                # per-arm block to fall out of, so the guard has to gate the
                # arm's own test. Lowering admits this only for a labelled,
                # binding-free arm. An or-group must be parenthesized here
                # even where the bare join is the tier's spelling -- `&&`
                # binds tighter than `||`.
                gated = f"({joined})" if len(conds) > 1 else cond
                cond = f"{gated} && {guards[i]}"
            keyword = "if" if i == 0 else "} else if"
            out.write(f"{indent}{keyword} ({cond}) {{\n")
        _emit_match_whole_bindings(out, entry, subject, inner)
        _emit_match_arm_body(out, entry, indent_level + 1, state)
    if stmt.arms:
        out.write(f"{indent}}}\n")


def _emit_match_if_elif_guarded(out: TextIO, stmt: THIRMatch,
                                indent_level: int, state: _EmitState,
                                subject: str) -> None:
    # The guarded scalar chain's standalone-if + goto shape: the end label
    # draws the SECOND per-function counter bump (the subject took the
    # first); each arm is its own `if (cond) {` (bare `{` for an
    # always-match arm) so a failed guard falls out of the block to the
    # next arm; the guarded body + goto sit two levels in (inside the guard
    # if), the unguarded one level. The label line closes the match.
    indent = INDENT * indent_level
    inner = INDENT * (indent_level + 1)
    state.match_counter += 1
    end = _MatchEnd(f"__match_end_{state.match_counter}")
    for arm in stmt.arms:
        entry = arm.entries[0]
        if not arm.labels:
            out.write(f"{indent}{{\n")
        else:
            conds = [f"{subject} == {rhs}" for rhs in arm.labels]
            cond = conds[0] if len(conds) == 1 else "(" + " || ".join(conds) + ")"
            out.write(f"{indent}if ({cond}) {{\n")
        _emit_match_whole_bindings(out, entry, subject, inner)
        if entry.guard is not None:
            cond = _match_guard(out, entry.guard, state, inner, behind=False)
            out.write(f"{inner}if ({cond}) {{\n")
            _emit_match_arm_body(out, entry, indent_level + 2, state)
            end.goto(out, INDENT * (indent_level + 2), entry)
            out.write(f"{inner}}}\n")
        else:
            _emit_match_arm_body(out, entry, indent_level + 1, state)
            end.goto(out, inner, entry)
        out.write(f"{indent}}}\n")
    end.close(out, indent)


def _record_or_cond(or_conds, subject: str) -> str:
    # The or-branches' or_parts join: each alternative's conds &&-joined in
    # parens (empty alternatives were skipped at lowering), ||-joined.
    parts = ["(" + " && ".join(f"{pre}{subject}{suf}" for pre, suf in grp)
             + ")" for grp in or_conds]
    return " || ".join(parts)


def _emit_match_if_elif_record(out: TextIO, stmt: THIRMatch,
                               indent_level: int, state: _EmitState,
                               subject: str) -> None:
    # The record chain, unguarded, arms in source order: a
    # class arm's field conditions &&-join into `if (...)` / `} else if
    # (...)` (condition-free class arms and wildcards open bare `{` / `}
    # else {`), then the field capture bindings, the whole-subject
    # capture/`as` binding, and the body one level in; an or-pattern arm
    # renders its ||-joined alternative groups, then the same whole-subject
    # binding (its alternatives all match the one subject, so there is one
    # thing to bind).
    # One closing brace ends the chain (the gate keeps the always-match
    # arm last, so no `} else { ... } else if` can arise).
    indent = INDENT * indent_level
    inner = INDENT * (indent_level + 1)
    for i, arm in enumerate(stmt.arms):
        entry = arm.entries[0]
        keyword = "if" if i == 0 else "} else if"
        if entry.or_conds is not None:
            if entry.or_conds:
                cond = _record_or_cond(entry.or_conds, subject)
                out.write(f"{indent}{keyword} ({cond}) {{\n")
            else:
                out.write(f"{indent}{{\n" if i == 0
                          else f"{indent}}} else {{\n")
            _emit_match_whole_bindings(out, entry, subject, inner)
            _emit_match_arm_body(out, entry, indent_level + 1, state)
            continue
        conds = [f"{pre}{subject}{suf}" for pre, suf in entry.field_conds]
        if conds:
            out.write(f"{indent}{keyword} ({' && '.join(conds)}) {{\n")
        else:
            out.write(f"{indent}{{\n" if i == 0
                      else f"{indent}}} else {{\n")
        bases: dict[str, str] = {}
        for fb in entry.field_bindings:
            _emit_match_binding(out, fb, subject, inner, bases)
        _emit_match_whole_bindings(out, entry, subject, inner)
        _emit_match_arm_body(out, entry, indent_level + 1, state)
    if stmt.arms:
        out.write(f"{indent}}}\n")


def _emit_match_guarded_record(out: TextIO, stmt: THIRMatch,
                               indent_level: int, state: _EmitState,
                               subject: str) -> None:
    # The guarded record chain's standalone-if + goto shape (the end label
    # draws the second per-function counter bump): a class/wildcard arm
    # opens `if (conds) {` (bare `{` without conditions), binds its fields
    # and whole-subject name, then nests the guard as `if (guard) { <body>
    # goto end; }` two levels in (unguarded: body + goto one level). An
    # or-pattern arm composes the guard INTO the block condition
    # (`(conds) && guard`, or the bare guard when its groups collapsed
    # empty) with its whole-subject binding and the body + goto one level in
    # regardless -- lowering keeps a GUARDED or-arm binding out, since the
    # composed condition would run ahead of the line it reads.
    indent = INDENT * indent_level
    inner = INDENT * (indent_level + 1)
    state.match_counter += 1
    end = _MatchEnd(f"__match_end_{state.match_counter}")
    for arm in stmt.arms:
        entry = arm.entries[0]
        if entry.or_conds is not None:
            if entry.or_conds:
                cond = _record_or_cond(entry.or_conds, subject)
                if entry.guard is not None:
                    guard = _match_guard(out, entry.guard, state, indent,
                                         behind=True)
                    cond = f"({cond}) && {guard}"
                out.write(f"{indent}if ({cond}) {{\n")
            elif entry.guard is not None:
                cond = _match_guard(out, entry.guard, state, indent,
                                    behind=False)
                out.write(f"{indent}if ({cond}) {{\n")
            else:
                out.write(f"{indent}{{\n")
            _emit_match_whole_bindings(out, entry, subject, inner)
            _emit_match_arm_body(out, entry, indent_level + 1, state)
            end.goto(out, inner, entry)
            out.write(f"{indent}}}\n")
            continue
        conds = [f"{pre}{subject}{suf}" for pre, suf in entry.field_conds]
        if conds:
            out.write(f"{indent}if ({' && '.join(conds)}) {{\n")
        else:
            out.write(f"{indent}{{\n")
        bases: dict[str, str] = {}
        for fb in entry.field_bindings:
            _emit_match_binding(out, fb, subject, inner, bases)
        _emit_match_whole_bindings(out, entry, subject, inner)
        if entry.guard is not None:
            cond = _match_guard(out, entry.guard, state, inner, behind=False)
            out.write(f"{inner}if ({cond}) {{\n")
            _emit_match_arm_body(out, entry, indent_level + 2, state)
            end.goto(out, INDENT * (indent_level + 2), entry)
            out.write(f"{inner}}}\n")
        else:
            _emit_match_arm_body(out, entry, indent_level + 1, state)
            end.goto(out, inner, entry)
        out.write(f"{indent}}}\n")
    end.close(out, indent)


def _emit_stmt(out: TextIO, stmt: THIRStmt, indent_level: int, state: _EmitState) -> None:
    if (isinstance(stmt, (THIRExprStmt, THIRSetItem, THIRAssign, THIRRaise))
            and stmt.held):
        # A held value lives as long as the statement's temporaries would:
        # the block ends it right after the statement.
        indent = INDENT * indent_level
        out.write(f"{indent}{{\n")
        _emit_stmt_line(out, stmt, indent_level + 1, state)
        out.write(f"{indent}}}\n")
        return
    _emit_stmt_line(out, stmt, indent_level, state)


def _emit_stmt_line(out: TextIO, stmt: THIRStmt, indent_level: int,
                    state: _EmitState) -> None:
    indent = INDENT * indent_level
    state.stmt_indent_level = indent_level
    if isinstance(stmt, THIRVarDecl):
        assert stmt.storage_placement in (None, THIRStoragePlacement.SCOPE)
        name = binding_cpp_name(stmt.name, stmt.binding)
        if stmt.cpp_local_representation is LocalBinding.REBIND_SLOT:
            # F2d rvalue pointer-local: a direct init slot holding the value,
            # aliased by a reseatable pointer. Each rvalue reseat decides its
            # own storage (THIRAssign.rebind_storage).
            init_cpp = _emit_expr(stmt.init, state)
            state.temps.flush(out, indent)
            _emit_slot_pointer(out, indent, stmt.cpp_type, name, init_cpp,
                               state, const=stmt.is_const)
        elif stmt.cpp_local_representation is LocalBinding.STORAGE_TUPLE_ALIAS:
            # F3 storage-tuple alias: `auto&& name = <lvalue storage tuple>` binds a
            # forwarding reference to the source's storage (no spelled type). Reads
            # off it are lent element by element at borrow boundaries.
            out.write(f"{indent}auto&& {name} = {_emit_expr(stmt.init, state)};\n")
        elif stmt.cpp_local_representation is LocalBinding.PTR_VARIANT:
            # F4 U2 pointer-variant local: cpp_type carries the full (possibly
            # const-pointee) variant spelling -- no sigil, no const prefix.
            init_cpp = _emit_expr(stmt.init, state)
            state.temps.flush(out, indent)
            out.write(f"{indent}{stmt.cpp_type} {name} = {init_cpp};\n")
        elif stmt.cpp_local_representation is not None:
            # Non-value borrow local. cpp_type is already the pointee record (the
            # optional's inner for OPTIONAL_TO_PTR, not the optional itself), so
            # the sigil alone distinguishes the `T&` alias from the `T*`.
            const_pfx = "const " if stmt.is_const else ""
            sigil = ("&" if stmt.cpp_local_representation is LocalBinding.REF_ALIAS
                     else "*")
            # Render before flushing: a container-select init hoists its
            # non-name LHS as an `auto&& __tmp_N` line that must precede
            # the alias decl (the statement's temp flush point).
            init_cpp = _emit_expr(stmt.init, state)
            state.temps.flush(out, indent)
            if stmt.deduced_borrow is not None:
                # The type the `auto&` / `auto*` deduces, const as the
                # borrow form is.
                deduced = (f"decltype(({init_cpp}))&&" if sigil == "&"
                           else f"decltype({init_cpp})")
                out.write(f"{indent}"
                          f"{borrow_like_cpp(stmt.deduced_borrow, deduced)} "
                          f"{name} = {init_cpp};\n")
            else:
                out.write(f"{indent}{const_pfx}{stmt.cpp_type}{sigil} {name} = "
                          f"{init_cpp};\n")
        elif stmt.init is None:
            cpp = stmt.cpp_type if stmt.cpp_type is not None \
                else stmt.resolved_type.to_cpp()
            # An init-less decl is a slot declared before its first value.
            out.write(f"{indent}{cpp} {name}{stmt.placeholder};\n")
        elif stmt.btuple_slot_cpp is not None:
            # Nullable borrow-tuple decl off an owning call: the rvalue
            # emplaces into the binding's owning slot (`own_slot`), which the
            # local aliases through the optional spelling (cpp_type IS that
            # spelling). Init renders before the slot draws its number (the
            # init's own counter draws come first); the local takes the
            # filled payload lent element by element.
            assert stmt.btuple_lent is not None
            init_cpp = _emit_expr(stmt.init, state)
            state.temps.flush(out, indent)
            slot = _own_slot(state, stmt.own_slot)
            out.write(f"{indent}{slot}.emplace({init_cpp});\n")
            out.write(
                f"{indent}{stmt.cpp_type} {name} = {stmt.cpp_type}"
                f"{{{_emit_lent(stmt.btuple_lent, slot, state)}}};\n")
        else:
            # Render before flushing: the init may register arg temps, whose
            # decls flush between the source comment and the statement line.
            # cpp_type (when set at lowering -- enum decls) overrides the
            # bare to_cpp() spelling.
            cpp_type = stmt.cpp_type if stmt.cpp_type is not None \
                else stmt.resolved_type.to_cpp()
            init_cpp = _emit_expr(stmt.init, state)
            state.temps.flush(out, indent)
            out.write(f"{indent}{cpp_type} {name} = {init_cpp};\n")
    elif isinstance(stmt, THIRPtrLocalDecl):
        if stmt.storage_placement is not None:
            assert ((stmt.storage_placement is THIRStoragePlacement.SCOPE
                     and stmt.kind in (PtrSlotKind.OPT_RVALUE, PtrSlotKind.RECORD_RVALUE))
                    or (stmt.storage_placement is THIRStoragePlacement.BODY
                        and stmt.kind is PtrSlotKind.RECORD_HOISTED))
        # Slot-hoist pointer-repr locals. Slot NUMBERING follows a fixed
        # allocation order: the OPT kinds allocate the init slot before the
        # rebind slot; the UNION rvalue kind allocates the value slot before
        # the rebind slot but EMITS the rebind pre-decl line first.
        name = binding_cpp_name(stmt.name, stmt.binding)
        # `const T*` only on the pointer line; the rebind `std::optional<T>`
        # slot backing a reseat stays non-const.
        cpfx = "const " if stmt.is_const else ""
        if stmt.kind is PtrSlotKind.OPT_NONE:
            out.write(f"{indent}{cpfx}{stmt.cpp_type}* {name} = nullptr;\n")
        elif stmt.kind in (PtrSlotKind.OPT_RVALUE, PtrSlotKind.RECORD_RVALUE):
            # RECORD_RVALUE (the escape-hoist plain-record flavor) shares the
            # render exactly: `T __slot_N = init;` + `T* name = &__slot_N;`.
            init_cpp = _emit_expr(stmt.init, state)
            # The decl is a flush position: an init's arg temps print before
            # the slot line (the statement-level drain).
            state.temps.flush(out, indent)
            _emit_slot_pointer(out, indent, stmt.cpp_type, name, init_cpp,
                               state, const=stmt.is_const)
        elif stmt.kind is PtrSlotKind.OPT_PROTO_RVALUE:
            # Optional[@dynamic P] local from a conformer rvalue: the slot
            # spells the rvalue's class (val_cpp; `auto` for a structural
            # conformer) and the pointer line deduces.
            init_cpp = _emit_expr(stmt.init, state)
            state.temps.flush(out, indent)
            init_slot = (state.assert_local_slot() or state.next_slot())
            out.write(f"{indent}{stmt.val_cpp} __slot_{init_slot} = "
                      f"{init_cpp};\n")
            out.write(f"{indent}{cpfx}auto* {name} = &__slot_{init_slot};\n")
        elif stmt.kind is PtrSlotKind.GLOBAL_RVALUE:
            # Module-init global init: the name is pre-declared at namespace
            # scope, so only the `static` slot carries a type.
            init_cpp = _emit_expr(stmt.init, state)
            state.temps.flush(out, indent)
            slot = state.global_slot()
            _gs_static = "" if stmt.branch_scope else state.slot_static
            out.write(f"{indent}{_gs_static}{stmt.cpp_type} {slot} = "
                      f"{init_cpp};\n")
            out.write(f"{indent}{name} = &{slot};\n")
            _witness("top_level.global_slot")
        elif stmt.kind is PtrSlotKind.RECORD_HOISTED:
            # Hoisted record pointer-local: the `std::optional<T>` slot
            # pre-decl rides the function-top hoist lines; the decl statement
            # re-emplaces per execution and re-points the alias
            # (`T* x = &*::tpy::slot_write(__slot_N, init);`).
            init_cpp = _emit_expr(stmt.init, state)
            # The hoist line spells the scope's own prefix + static, so the
            # module-scope flavor is lifetime-safe.
            _emit_slot_pointer(out, indent, stmt.cpp_type, name, init_cpp,
                               state, hoisted=True, const=stmt.is_const,
                               fill=stmt.fill)
        elif stmt.kind is PtrSlotKind.UNION_RVALUE:
            init_cpp = _emit_expr(stmt.init, state)
            # Flush position, like the plain-decl arms: a member-ctor init's
            # value-union arg temps print before the `__slot_N` line
            # (`std::variant<...> __tmp_1 = "world";` then the slot).
            state.temps.flush(out, indent)
            slot = (state.assert_local_slot() or state.next_slot())
            out.write(f"{indent}{stmt.val_cpp} __slot_{slot} = {init_cpp};\n")
            out.write(f"{indent}{stmt.cpp_type} {name} = "
                      f"{_slot_lift_cpp(stmt.slot_lift, f'__slot_{slot}')};\n")
        elif (stmt.kind is PtrSlotKind.DYN_PROTOCOL
              and stmt.branch_scope):
            # A block-local @dynamic local: the rebind's function-top slot,
            # so an alias of it kept outside the block stays valid.
            slot, init_cpp = _dyn_hoisted_slot(stmt.cpp_type, stmt.init,
                                               state)
            out.write(f"{indent}{slot}.emplace({init_cpp});\n")
            out.write(f"{indent}{stmt.base_cpp}* {name} = &*{slot};\n")
        elif stmt.kind is PtrSlotKind.DYN_PROTOCOL:
            # @dynamic protocol local: a concrete/adapter slot brace-inited from
            # the init, aliased by a protocol Base* pointer (the non-erased
            # arm). Draw the slot BEFORE emitting the init, so the numbering
            # stays aligned even if an init ever consumes a slot of its own.
            init_slot = (state.assert_local_slot() or state.next_slot())
            init_cpp = _emit_expr(stmt.init, state)
            out.write(f"{indent}{stmt.cpp_type} __slot_{init_slot}"
                      f"{{{init_cpp}}};\n")
            out.write(f"{indent}{stmt.base_cpp}* {name} = "
                      f"&__slot_{init_slot};\n")
        elif stmt.kind is PtrSlotKind.DYN_PROTOCOL_ERASED:
            # `p2: P = p1` -- alias the same erased object (no slot). The deref'd
            # source already renders its own `(*p1)` parens, so this is a
            # bare `&{expr}`.
            out.write(f"{indent}{stmt.base_cpp}* {name} = "
                      f"&{_emit_expr(stmt.init, state)};\n")
        elif stmt.kind is PtrSlotKind.OPT_STORAGE_CALL:
            # Own-declared optional-returning call init: the storage
            # optional materializes in a slot, the binding lifts the
            # pointer (`std::optional<T> __slot_N = make_some();`
            # `T* s = ::tpy::optional_to_ptr(__slot_N);`). A reseat takes
            # a slot of its own (the pointer write's REBIND_STORAGE row).
            init_slot = (state.assert_local_slot() or state.next_slot())
            init_cpp = _emit_expr(stmt.init, state)
            if stmt.opt_trait_cpp is not None:
                state.temps.flush(out, indent)
            out.write(f"{indent}std::optional<{stmt.cpp_type}> "
                      f"__slot_{init_slot} = {init_cpp};\n")
            if stmt.opt_trait_cpp is not None:
                # The trait spelling carries its own const (`opt_val_or_cptr_t`).
                assert not stmt.is_const, stmt
                out.write(f"{indent}{stmt.opt_trait_cpp} {name} = "
                          f"::tpy::opt_from_fresh<{stmt.opt_trait_cpp}>"
                          f"(__slot_{init_slot});\n")
            else:
                out.write(f"{indent}{cpfx}{stmt.cpp_type}* {name} = "
                          f"::tpy::optional_to_ptr(__slot_{init_slot});\n")
        elif stmt.kind is PtrSlotKind.PTR_ADDR and stmt.open_t is not None:
            # A local holding an open `T` result: the instantiation decides
            # between pointing at the source and holding it in the slot.
            init_cpp = _emit_expr(stmt.init, state)
            state.temps.flush(out, indent)
            init_slot = (state.assert_local_slot() or state.next_slot())
            out.write(f"{indent}std::optional<{stmt.cpp_type}> "
                      f"__slot_{init_slot};\n")
            out.write(f"{indent}{cpfx}{stmt.ptr_cpp or stmt.cpp_type}* {name} = "
                      f"::tpy::init_result<{stmt.open_t}>("
                      f"__slot_{init_slot}, {init_cpp});\n")
        elif stmt.kind is PtrSlotKind.PTR_ADDR:
            # Address-of an existing lvalue -- the decl itself takes no slot
            # (the decl twin of the PTR_ADDR reseat).
            init_cpp = _emit_expr(stmt.init, state)
            state.temps.flush(out, indent)
            # An element a tuple holds as a pointer is already the address.
            addr = (init_cpp if stmt.init.reads_raw_pointer
                    else f"&({init_cpp})")
            out.write(f"{indent}{cpfx}{stmt.cpp_type}* {name} = {addr};\n")
        else:  # PtrSlotKind.UNION_ADDR
            init_cpp = _emit_expr(stmt.init, state)
            out.write(f"{indent}{stmt.cpp_type} {name}{{&({init_cpp})}};\n")
    elif isinstance(stmt, (THIRPtrLocalRebind, THIRAssign, THIRStrAppend)):
        parts = binding_write_parts(stmt, state)
        state.temps.flush(out, indent)
        for part in parts:
            out.write(f"{indent}{part};\n")
    elif isinstance(stmt, THIRSetItem):
        # The subscript write (and the aug-assign subscript form, whose
        # synthetic binop value arrives pre-built): the stamped setter's
        # binding, or its unchecked twin for an index proven in range.
        _emit_held(stmt.held, state)
        value_cpp = _emit_expr(stmt.value, state)
        recv_cpp = _emit_expr(stmt.target.receiver, state)
        idx_cpp = _emit_expr(stmt.target.index, state)
        state.temps.flush(out, indent)
        setter = (stmt.unchecked_setter
                  if stmt.target.bounds_safe
                  and stmt.unchecked_setter is not None else stmt.setter)
        out.write(f"{indent}"
                  f"{_emit_bound_call(setter, recv_cpp, [idx_cpp, value_cpp])}"
                  f";\n")
    elif isinstance(stmt, THIRSliceAssign):
        # The resolved slice __setitem__ @native free-function
        # (list_set_slice / list_set_stepped_slice) over the
        # receiver, the slice initializer (like _emit_str_slice's bound arm),
        # and the RHS. A non-empty array-literal RHS wears the std::vector<E>{...}
        # type prefix the checked helper needs to deduce its Range.
        recv_cpp = _emit_expr(stmt.receiver, state)
        lo = _emit_expr(stmt.lower, state) if stmt.lower is not None else "std::nullopt"
        hi = _emit_expr(stmt.upper, state) if stmt.upper is not None else "std::nullopt"
        if stmt.stepped:
            step = (_emit_expr(stmt.step, state)
                    if stmt.step is not None else "std::nullopt")
            slice_arg = f"::tpy::Slice{{{lo}, {hi}, {step}}}"
        else:
            slice_arg = f"::tpy::BasicSlice{{{lo}, {hi}}}"
        value_cpp = _emit_expr(stmt.value, state)
        if stmt.value_vector_cpp is not None:
            value_cpp = f"std::vector<{stmt.value_vector_cpp}>{value_cpp}"
        state.temps.flush(out, indent)
        out.write(f"{indent}{qualify_native_name(stmt.native_name)}"
                  f"({recv_cpp}, {slice_arg}, {value_cpp});\n")
    elif isinstance(stmt, THIRFrameSlotWrite):
        # `name.emplace(value);` -- a resumable frame_slot local write (R1c).
        # Render the value first so its arg temps flush before the line
        # (one flush point per write). A
        # brace-init value takes the typed_brace_init type prefix so it binds
        # to emplace's forwarding ref (a record-ctor value is self-describing).
        value_cpp = _emit_expr(stmt.value, state)
        if value_cpp.startswith("{") and stmt.cpp_type is not None:
            value_cpp = f"{stmt.cpp_type}{value_cpp}"
        state.temps.flush(out, indent)
        out.write(f"{indent}{binding_cpp_name(stmt.name, stmt.binding)}"
                  f".emplace({value_cpp});\n")
    elif isinstance(stmt, THIRCoroHandleMove):
        # The NAME-source coro-handle write's two-line pair.
        tgt = binding_cpp_name(stmt.target, stmt.binding)
        src = THIRName.spell(stmt.source, None)
        out.write(f"{indent}{tgt}.emplace(std::move(*{src}));\n")
        out.write(f"{indent}{src}.reset();\n")
    elif isinstance(stmt, THIRNarrowAlias):
        # The isinstance-narrowing extraction's variant arm
        # (VariantAccess.get_by_type with lvalue=True: the ptr-variant deref
        # carries no outer parens).
        qualifier = "const auto&" if stmt.const_ref else "auto&"
        deref = "*" if stmt.member_pointer else ""
        out.write(f"{indent}{qualifier} {stmt.alias} = {deref}"
                  f"std::get<{stmt.member_cpp}>({stmt.variant_cpp});\n")
    elif isinstance(stmt, THIRDynNarrowAlias):
        # The polymorphic cast-and-cache extraction: explicit type + `*`
        # deref of the cast.
        const_pfx = "const " if stmt.is_const else ""
        out.write(f"{indent}{const_pfx}{stmt.member_cpp}& {stmt.alias} = "
                  f"*{_emit_expr(stmt.cast, state)};\n")
    elif isinstance(stmt, THIRAnyNarrowAlias):
        # The Any-narrowing extraction: explicit type, not auto&.
        const_pfx = "const " if stmt.is_const else ""
        out.write(f"{indent}{const_pfx}{stmt.member_cpp}& {stmt.alias} = "
                  f"std::any_cast<{const_pfx}{stmt.member_cpp}&>"
                  f"({stmt.subject_cpp}.value);\n")
    elif isinstance(stmt, THIRAssert):
        if stmt.always_holds:
            return
        # The narrowing alias (if any) follows as its own THIRNarrowAlias.
        if stmt.message is None:
            throw = "::tpy::raise_assertion_error()"
        elif isinstance(stmt.message, str):
            msg = stmt.message.replace("\\", "\\\\").replace('"', '\\"')
            throw = f'::tpy::raise_assertion_error("{msg}")'
        else:
            throw = None
        if (stmt.fold_constant and isinstance(stmt.condition, THIRLiteral)
                and stmt.condition.value in (False, None)):
            if throw is None:
                throw = ("::tpy::raise_assertion_error("
                         f"{_emit_expr(stmt.message, state)})")
                state.temps.flush(out, indent)
            out.write(f"{indent}{throw};\n")
        else:
            # The condition's argument temps (an operand it holds once)
            # are declared before the test, as an `if` condition's are.
            cond = _emit_expr(stmt.condition, state)
            state.temps.flush(out, indent)
            if throw is not None:
                out.write(f"{indent}if (!({cond})) {throw};\n")
                return
            out.write(f"{indent}if (!({cond})) {{\n")
            inner = indent + INDENT
            message = _emit_expr(stmt.message, state)
            state.temps.flush(out, inner)
            out.write(f"{inner}::tpy::raise_assertion_error({message});\n")
            out.write(f"{indent}}}\n")
    elif isinstance(stmt, THIRReturn):
        # A bare `return` in an @error_return body constructs the success
        # value: `return {};`.
        if stmt.value is None:
            value_cpp = "{}" if state.declares_error else None
            if value_cpp is not None:
                _witness("er.bare_return")
        else:
            value = stmt.value
            if (isinstance(value, THIRFormConvert)
                    and value.open_t_sink is OpenTSink.FRESH_RETURN):
                # The check as a statement of its own: the operand stays the
                # `return`'s own expression, so a named local still moves
                # (or is elided) as `return y;` does.
                check = OpenTSink.fresh_return_check(
                    value.result_type.to_cpp_tag())
                out.write(f"{indent}{check};\n")
                value = value.value
            value_cpp = _emit_expr(value, state)
            state.temps.flush(out, indent)
        if _staged_exit(stmt.staged, state):
            _emit_finally_return(out, value_cpp, indent, state)
        elif value_cpp is None:
            out.write(f"{indent}return;\n")
        else:
            out.write(f"{indent}return {value_cpp};\n")
    elif isinstance(stmt, THIRFinallyDeferredReturn):
        # The pointer capture binds BEFORE the chain, the materialize move
        # runs after it, and a
        # terminating finally keeps the [[maybe_unused]] capture -- Python
        # still evaluates the return expression it then overrides.
        _witness_chain("return", state, 0)
        captures, materialize = _deferred_return_capture(stmt, state)
        # All members' argument temps land ahead of every capture, where the
        # eager render places them: evaluation order stays what it was.
        state.temps.flush(out, indent)
        chain = io.StringIO()
        terminated = _emit_finally_chain(chain, indent, state)
        maybe_unused = "[[maybe_unused]] " if terminated else ""
        for line in captures:
            out.write(f"{indent}{maybe_unused}{line}\n")
        out.write(chain.getvalue())
        if terminated:
            _witness("try.chain_terminated")
        else:
            out.write(f"{indent}return {materialize};\n")
    elif isinstance(stmt, THIRIf):
        _emit_if(out, stmt, indent_level, state)
    elif isinstance(stmt, THIRWhile):
        _emit_while(out, stmt, indent_level, state)
    elif isinstance(stmt, THIRNestedDef):
        _emit_nested_def(out, stmt, indent_level, state)
    elif isinstance(stmt, THIRForRange):
        _emit_for_range(out, stmt, indent_level, state)
    elif isinstance(stmt, THIRForEach):
        _emit_for_each(out, stmt, indent_level, state)
    elif isinstance(stmt, THIRForIterProto):
        _emit_for_iter_proto(out, stmt, indent_level, state)
    elif isinstance(stmt, THIRCompInsert):
        _emit_comp_insert(out, stmt, indent, state)
    elif isinstance(stmt, THIRWith):
        _emit_with(out, stmt, indent_level, state)
    elif isinstance(stmt, THIRTry):
        _emit_try(out, stmt, indent_level, state)
    elif isinstance(stmt, THIRMatch):
        _emit_match(out, stmt, indent_level, state)
    elif isinstance(stmt, THIRPrint):
        _emit_print(out, stmt, indent_level, state)
    elif isinstance(stmt, THIRExprStmt):
        _emit_held(stmt.held, state)
        expr_cpp = _emit_expr(stmt.expr, state)
        state.temps.flush(out, indent)
        if stmt.void_cast:
            out.write(f"{indent}(void)({expr_cpp});\n")
        else:
            out.write(f"{indent}{expr_cpp};\n")
    elif isinstance(stmt, THIRTupleUnpack) and stmt.per_target:
        # The holder line, then each target's own write, its element read
        # naming the holder or the source place.
        if stmt.holder is not None:
            tmp = f"__tup_{state.next_unpack()}"
            src = _emit_expr(stmt.holder, state)
            state.temps.flush(out, indent)
            decl = "auto&&" if stmt.holder_ref else "auto"
            out.write(f"{indent}{decl} {tmp} = {src};\n")
            state.temps.name_read(stmt.holder_read, tmp)
        _emit_stmts(out, stmt.writes, indent_level, state)
    elif isinstance(stmt, THIRTupleUnpack):
        # A tuple target: the right-hand side held once, then each element
        # lands in the pointer tuple the local is.
        tmp = f"__tup_{state.next_unpack()}"
        src = _emit_expr(stmt.source_expr, state)
        state.temps.flush(out, indent)
        out.write(f"{indent}auto {tmp} = {src};\n")
        _emit_tuple_target(out, indent, stmt, tmp, state)
    elif isinstance(stmt, THIRBreak):
        _emit_loop_exit(out, indent, state, is_break=True)
    elif isinstance(stmt, THIRContinue):
        _emit_loop_exit(out, indent, state, is_break=False)
    elif isinstance(stmt, THIRRaise):
        # Throw-tier arms never walk the finally-frame stack -- the throw
        # propagates through the emitted catch(...) arms, which run the
        # finally bodies. The return-tier arms are RETURNS (make_unexpected),
        # so they take the finally-aware return shape like THIRReturn.
        if stmt.raise_expr is None and stmt.cpp_type is None:
            if state.in_except_tier is TryTier.RETURN:
                # Bare re-raise inside a return-tier handler: re-return the
                # captured error.
                assert state.try_except_err_opt is not None, \
                    "return-tier re-raise without a live error capture"
                _witness("er.reraise")
                value_cpp = ("::tpy::make_unexpected("
                             f"std::move(*{state.try_except_err_opt}))")
                if _staged_exit(stmt.staged, state):
                    _emit_finally_return(out, value_cpp, indent, state)
                else:
                    out.write(f"{indent}return {value_cpp};\n")
            else:
                out.write(f"{indent}throw;\n")
        else:
            if stmt.held:
                _emit_held(stmt.held, state)
                state.temps.flush(out, indent)
            if stmt.cause is not None:
                _emit_stmts(out, (stmt.cause,), indent_level, state)
            _emit_raised_object(out, indent, stmt, state)
    elif isinstance(stmt, THIRErrorReturnBind):
        # The bind form: the counter draws BEFORE the call renders, so a
        # nested unwrap in an argument gets the higher number.
        n = state.try_counter.next()
        tmp = f"__try_tmp_{n}"
        call_cpp = _emit_expr(stmt.call, state)
        state.temps.flush(out, indent)
        name = binding_cpp_name(stmt.name, stmt.binding)
        inner = indent + INDENT
        if stmt.decl_cpp is not None \
                and not (stmt.ptr_rebind or stmt.alias_bind):
            # Initialized from the checked value: a declaration ahead of the
            # check would default-construct the local first.
            out.write(f"{indent}{stmt.decl_cpp} {name} = ({{\n")
            out.write(f"{inner}auto {tmp} = {call_cpp};\n")
            out.write(_er_check_stmt(tmp, inner, state, stmt.staged))
            out.write(f"{inner}::tpy::unwrap_ref_move(*{tmp});\n")
            out.write(f"{indent}}});\n")
            _witness("er.bind")
            return
        if stmt.decl_cpp is not None:
            out.write(f"{indent}{stmt.decl_cpp} {name};\n")
        out.write(f"{indent}{{\n")
        out.write(f"{inner}auto {tmp} = {call_cpp};\n")
        out.write(_er_check_stmt(tmp, inner, state, stmt.staged))
        if stmt.target is not None:
            tgt_cpp = _emit_expr(stmt.target, state)
            out.write(f"{inner}{tgt_cpp} = "
                      f"::tpy::unwrap_ref_move(*{tmp});\n")
            _witness("er.bind_field_target")
        elif stmt.ptr_rebind:
            if stmt.own_slot_cpp is None and stmt.frame_slot is None:
                out.write(f"{inner}(*{name}) = "
                          f"::tpy::unwrap_ref_move(*{tmp});\n")
            elif stmt.open_reseat is not None:
                slot = (stmt.frame_slot if stmt.frame_slot is not None
                        else _own_slot(state, stmt.own_slot))
                out.write(f"{inner}::tpy::reseat_result<{stmt.open_reseat}>("
                          f"{name}, {slot}, "
                          f"::tpy::unwrap_ref_move(*{tmp}));\n")
            else:
                slot = _own_slot(state, stmt.own_slot)
                fill = own_slot_fill(slot, f"::tpy::unwrap_ref_move(*{tmp})",
                                     stmt.fill)
                out.write(f"{inner}{name} = {fill};\n")
            _witness("er.bind_ptr_rebind")
        elif stmt.alias_bind:
            out.write(f"{inner}{name} = &(::tpy::unwrap_ref(*{tmp}));\n")
            _witness("er.bind_alias")
        elif stmt.fill is WriteFill.WRITE:
            out.write(f"{inner}" + _slot_write_cpp(
                name, f"::tpy::unwrap_ref_move(*{tmp})", stmt.fill) + ";\n")
        else:
            assert stmt.fill is WriteFill.ASSIGN, stmt.fill
            out.write(f"{inner}{name} = ::tpy::unwrap_ref_move(*{tmp});\n")
        out.write(f"{indent}}}\n")
        _witness("er.bind")
    elif isinstance(stmt, THIRErrorReturnDiscard):
        # The discard form, reached through the expr-stmt position: the call
        # renders BEFORE the counter draws, the reverse of the bind form.
        call_cpp = _emit_expr(stmt.call, state)
        state.temps.flush(out, indent)
        n = state.try_counter.next()
        tmp = f"__try_tmp_{n}"
        inner = indent + INDENT
        out.write(f"{indent}{{\n")
        out.write(f"{inner}auto {tmp} = {call_cpp};\n")
        out.write(_er_check_stmt(tmp, inner, state, stmt.staged))
        out.write(f"{indent}}}\n")
        _witness("er.discard")
    elif isinstance(stmt, THIRParamCopy):
        out.write(f"{indent}{_param_copy_cpp(stmt, state)}\n")
    elif isinstance(stmt, THIRDelVar):
        # `{ auto __del_sink = std::move(name); }` per sunk name -- the value
        # moves into a block-scoped temp destroyed immediately (early release).
        for name, deref, nullable in stmt.sinks:
            sigil = "*" if deref else ""
            guard = f"if ({name}) " if nullable else ""
            out.write(f"{indent}{guard}{{ auto __del_sink = "
                      f"std::move({sigil}{name}); }}\n")
    elif isinstance(stmt, THIRCloseLocal):
        for name in stmt.names:
            out.write(f"{indent}{name}.reset();\n")
    elif isinstance(stmt, THIRDelItem):
        # One `__delitem__` call line per target, in source order.
        for call in stmt.calls:
            call_cpp = _emit_expr(call, state)
            state.temps.flush(out, indent)
            out.write(f"{indent}{call_cpp};\n")
    elif isinstance(stmt, THIRStmtSeq):
        _emit_stmts(out, stmt.stmts, indent_level, state)
    elif isinstance(stmt, THIRResumableReturn):
        # Scaffolding is printer emission in every position: the hook hands
        # this node to `_make_async_return` /
        # `_make_generator_resumable_return`, which render its value and
        # deferred recipe from it.
        if state.resumable_return_hook is None:
            raise THIRCodeGenError(
                "THIRResumableReturn outside resumable leaf emission")
        # The maker flushes the value's temporaries ahead of the line that
        # renders it, inside the code it hands back.
        out.write(state.resumable_return_hook(stmt, indent_level))
    elif isinstance(stmt, THIRFrameNestedDef):
        # The member itself is scaffolding-emitted; the statement position
        # keeps only the marker line under its source comment.
        out.write(f"{indent}// def {stmt.name}: frame member\n")
    elif isinstance(stmt, THIRImportInit):
        _witness("top_level.import_init")
        for call in stmt.calls:
            out.write(f"{indent}{call}();\n")
    elif isinstance(stmt, THIRNoOpStmt):
        pass  # no code
    else:
        raise THIRCodeGenError(f"unhandled THIR stmt: {type(stmt).__name__}")


def _emit_print_arg(a: THIRPrintArg, state: _EmitState) -> str:
    inner = _emit_expr(a.expr, state)
    if a.print_form is PrintForm.EACH:
        elem = a.star_elem
        assert elem is not None, "a star print segment carries its element wrap"
        if elem.print_form is PrintForm.RAW and not elem.deref:
            return f"::tpy::PrintEach({inner})"
        return (f"::tpy::PrintEach({inner}, [](std::ostream& __os, "
                f"const auto& __e) {{ __os << {_emit_print_arg(elem, state)}; }})")
    if a.deref:
        inner = f"(*{inner})"
    if a.print_form is PrintForm.BOOL:
        return f"::tpy::print_bool({inner})"
    if a.print_form is PrintForm.FLOAT:
        return f"::tpy::print_float({inner})"
    if a.print_form is PrintForm.FLOAT32:
        return f"::tpy::print_float(static_cast<double>({inner}))"
    if a.print_form is PrintForm.INT8:
        return f"static_cast<int>({inner})"
    if a.print_form is PrintForm.STR:
        return f"::tpy::__str__({inner})"
    if a.print_form is PrintForm.BYTES:
        return f"::tpy::BytesPrinter({inner})"
    if a.print_form is PrintForm.LIST:
        return f"::tpy::ListPrinter({inner})"
    if a.print_form is PrintForm.SET:
        return f"::tpy::SetPrinter({inner})"
    if a.print_form is PrintForm.DICT:
        return f"::tpy::DictPrinter({inner})"
    if a.print_form is PrintForm.TUPLE:
        return f"::tpy::TuplePrinter({inner})"
    if a.print_form is PrintForm.VARARGS:
        return f"::tpy::VarargsPrinter({inner})"
    if a.print_form is PrintForm.VALUE_GENERIC:
        return f"::tpy::ValuePrinter({inner})"
    if a.print_form is PrintForm.BYTEARRAY:
        return f"::tpy::ByteArrayPrinter({inner})"
    if a.print_form is PrintForm.OPT_VAL:
        return f"::tpy::print_optional_val({inner})"
    if a.print_form is PrintForm.OPT_VAL_FMT:
        return (f"::tpy::print_optional_val<{a.opt_fmt_cpp}, "
                f"{a.opt_inner_cpp}>({inner})")
    if a.print_form is PrintForm.OPT_PTR:
        return f"::tpy::print_optional({inner})"
    if a.print_form is PrintForm.OPT_PTR_FMT:
        return (f"::tpy::print_optional<{a.opt_fmt_cpp}, "
                f"{a.opt_inner_cpp}>({inner})")
    return inner


def _print_chain_token(expr, value, state: _EmitState) -> 'str | None':
    """One print chain token: a runtime kwarg renders as its expression, a
    literal via cpp_string_literal_expr, an empty/suppressed one skips (None).
    The " "/"\\n" defaults ride the value slot too, spelled by the same
    helper."""
    if expr is not None:
        return _emit_expr(expr, state)
    if value is None:
        return None
    return cpp_string_literal_expr(value)


def _print_chain(sink: str, args: 'tuple[THIRPrintArg, ...]',
                 arg_cpps: 'list[str]', sep_token: 'str | None',
                 end_token: 'str | None', *, flush: bool = False) -> str:
    """The `<<` chain shared by the print statement and the void-lambda
    THIRPrintChain body, so the two renders cannot drift. Args arrive
    already rendered: CPython evaluates the positional arguments before the
    keyword values, and a kwarg temp is created where its expression
    renders. A chain with a `*xs` segment cannot place its separators
    statically -- whether one precedes an item depends on whether anything
    was written before it -- so it streams through `::tpy::PrintJoin`, whose
    one written-flag spans every segment. The chain always ends in the
    check_signals manipulator (after the flush, when there is one): print is
    a Ctrl-C check point, and only a chain token can follow the lambda-body
    form."""
    parts: list[str] = []
    if any(a.print_form is PrintForm.EACH for a in args):
        sep = sep_token if sep_token is not None else '""'
        parts.append(f"::tpy::PrintJoin({sink}, {sep})")
        parts.extend(arg_cpps)
        parts.append("::tpy::print_join_end")
    else:
        parts.append(sink)
        for i, a in enumerate(arg_cpps):
            if i > 0 and sep_token is not None:
                parts.append(sep_token)
            parts.append(a)
    if end_token is not None:
        parts.append(end_token)
    if flush:
        parts.append("std::flush")
    parts.append("::tpy::check_signals")
    return " << ".join(parts)


def _emit_print(out: TextIO, stmt: THIRPrint, indent_level: int,
                state: _EmitState) -> None:
    # The cout-sink path: `std::cout << a0 << SEP << a1 << ... << END
    # << ::tpy::check_signals;`. Default sep=" " between args, end="\n";
    # empty print() is just the newline.
    indent = INDENT * indent_level
    # Render order is evaluation order for the hoisted kwarg temps, and
    # CPython evaluates the positional args first, then the keywords in
    # source order (the lowering rejects a source that spells end= ahead of
    # an evaluated sep=).
    arg_cpps = [_emit_print_arg(a, state) for a in stmt.args]
    sep_token = _print_chain_token(stmt.sep_expr, stmt.sep_value, state)
    end_token = _print_chain_token(stmt.end_expr, stmt.end_value, state)
    # Args render first: their hoisted temps flush before the cout line.
    state.temps.flush(out, indent)
    sink = ("std::cout" if stmt.sink_expr is None
            else f"::tpy::as_ostream({_emit_expr(stmt.sink_expr, state)})")
    chain = _print_chain(sink, stmt.args, arg_cpps, sep_token, end_token,
                         flush=stmt.flush)
    out.write(f"{indent}{chain};\n")


def _lazy_region(state: _EmitState, anchor: THIRExpr) -> ContextManager[CondRegion]:
    return (state.temps.conditional_region(anchor) if state.temp_plan is not None
            else state.temps.conditional_region())


def _emit_stmts(out: TextIO, stmts, indent_level: int, state: _EmitState, *,
                scope_owner: object | None = None, scope_role: str = "") -> None:
    if state.temp_plan is None:
        for stmt in stmts:
            _emit_stmt(out, stmt, indent_level, state)
        return
    saved_scope, saved_statement = state.temps.scope, state.temps.statement
    if scope_owner is not None:
        state.temps.enter_scope(scope_owner, scope_role)
    try:
        for stmt in stmts:
            state.temps.statement = stmt
            _emit_stmt(out, stmt, indent_level, state)
    finally:
        state.temps.scope, state.temps.statement = saved_scope, saved_statement


def emit_thir_body(out: TextIO, fn: THIRFunction, indent_level: int = 1,
                   *, temps: TempSink,
                   with_counter: ModuleCounter,
                   try_counter: ModuleCounter,
                   finally_guard_counter: ModuleCounter,
                   return_cpp: 'str | None' = None,
                   closures: 'ClosureSpelling | None' = None,
                   global_scope: bool = False) -> None:
    """Emit `fn`'s body statements (no signature, no braces) at `indent_level`.

    `temps` is the `__tmp_N` sink (numbered per C++ function by the
    caller's `TempState.function_scope`), `with_counter` the `__ctx_N`
    sink, `try_counter` the try/error_return label+temp sink, and
    `finally_guard_counter` the `__fin_ran_N` cleanup-guard sink -- the
    last three module-cumulative and ctx-backed, so their numbering runs
    continuously across the module's bodies. `return_cpp` is the signature's
    return spelling, read only by the finally-chain return temp decl.
    `closures` is what its closures' signatures are printed with. `global_scope` emits the module-init body
    (`__tpy_init`), whose slots spell `static __global_slot_N`."""
    if fn.temp_plan is not None:
        validate_plan(fn.body, fn.temp_plan)
    state = _EmitState(temps=temps,
                       with_counter=with_counter,
                       try_counter=try_counter,
                       finally_guard_counter=finally_guard_counter,
                       return_cpp=return_cpp,
                       closures=closures,
                       declares_error=declares_error(fn.signature),
                       slot_prefix=("__global_slot" if global_scope
                                    else "__slot"),
                       slot_static=("static " if global_scope else ""))
    state.temp_plan = fn.temp_plan
    if fn.temp_plan is not None:
        temps.bind_plan(fn.temp_plan)
    _emit_body_draining_hoists(out, fn.body, indent_level, state)
    if fn.temp_plan is not None:
        temps.finish_plan()
    # Void @error_return functions return `{}` at the end -- the implicit
    # success value. A body that already terminates on every path (the
    # same fact sema uses to skip the implicit return) would make it a
    # dead second return.
    if (state.declares_error and isinstance(fn.return_type, VoidType)
            and not fn.body_terminates):
        out.write(f"{INDENT * indent_level}return {{}};\n")
        _witness("er.void_tail")


def emit_thir_constructor_tail(out: TextIO, ctor: THIRConstructor,
                               *, temps: TempSink,
                               with_counter: ModuleCounter,
                               try_counter: ModuleCounter,
                               finally_guard_counter: ModuleCounter,
                               closures: 'ClosureSpelling | None' = None,
                               body_indent_level: int = 2) -> None:
    """Emit a constructor's member-init-list + body tail (the ` : f(v)... {}` that
    follows the signature). The signature itself is written by the record
    skeleton before this is called. A pure-MIL constructor has an empty
    `body`, so this emits ` {}` (or
    ` : inits {}`). MIL / base-init cells have no flush point, so arg temps
    never lower there (gate + validator enforced); the body shares the
    statement machinery and its sink. ``body_indent_level`` is 2 for an
    in-struct definition, 1 for an out-of-line one at namespace scope."""
    state = _EmitState(temps=temps,
                       with_counter=with_counter,
                       try_counter=try_counter,
                       finally_guard_counter=finally_guard_counter,
                       closures=closures)
    inits = [f"{bi.base_cpp}({', '.join(_emit_expr(a, state) for a in bi.args)})"
             for bi in ctor.base_inits]
    inits.extend(
        f"{mi.field_cpp}(std::move({_emit_expr(mi.value, state)}))" if mi.move
        else f"{mi.field_cpp}({_emit_expr(mi.value, state)})"
        for mi in ctor.mil_inits)
    out.write(emit_prims.member_init_list(
        inits, INDENT * (body_indent_level - 1)))
    if ctor.temp_plan is not None:
        validate_plan(ctor.body, ctor.temp_plan)
    state.temp_plan = ctor.temp_plan
    if ctor.temp_plan is not None:
        temps.bind_plan(ctor.temp_plan)
    if ctor.body:
        out.write(" {\n")
        # The ctor body shares the hoisting arms (a @dynamic rebind slot), so
        # its `std::optional<slot>` lands at the body top like any other
        # body's (else the `__slot_N.emplace` references an undeclared slot).
        _emit_body_draining_hoists(out, ctor.body, body_indent_level, state)
        out.write(f"{INDENT * (body_indent_level - 1)}}}\n")
    else:
        out.write(" {}\n")
    if ctor.temp_plan is not None:
        temps.finish_plan()


# The leaf slots holding a statement of the frame body (a loop the frame
# holds the source of sits in one).
_LEAF_STMT_ROLES = frozenset({LeafRole.STMT, LeafRole.RAISE,
                              LeafRole.FINALLY_STMT})


class ResumableLeafEmitter:
    """Per-routed-body leaf renderer driven by the shared resumable-frame
    printer (`gen_async`). One instance per routed body holds one
    `_EmitState`, so per-function streams (rebind slots, `__tup_N`) behave
    as one body across leaf calls while the `__tmp_N` and module-cumulative
    streams come from the ctx-backed sinks -- the same contract as `emit_thir_body`.

    The printer renders each position from the leaf the lowering published
    for the frame slot it holds (`THIRResumableLeaves.leaves`); a missing
    leaf means the lowering and the printer disagree on the routed body's
    shape -- a hard error, never silently skipped."""

    def __init__(self, leaves, *, temps: 'TempSink',
                 with_counter: 'ModuleCounter',
                 try_counter: 'ModuleCounter',
                 finally_guard_counter: 'ModuleCounter',
                 return_cpp: 'str | None' = None,
                 closures: 'ClosureSpelling | None' = None,
                 frame_shadow_probe: 'Callable[[str], bool] | None' = None,
                 resumable_return_hook: 'Callable[[object, int], str] | None'
                 = None,
                 live_finally_guards: 'set[str] | None' = None,
                 ast_finally_push=None, ast_finally_pop=None,
                 iter_counter: 'IterCounter | None' = None,
                 ) -> None:
        self._leaves = leaves
        self._state = _EmitState(temps=temps,
                                 with_counter=with_counter,
                                 try_counter=try_counter,
                                 finally_guard_counter=finally_guard_counter,
                                 return_cpp=return_cpp,
                                 closures=closures,
                                 frame_shadow_probe=frame_shadow_probe,
                                 resumable_return_hook=resumable_return_hook,
                                 hoist_drainable=False)
        if live_finally_guards is not None:
            # Share the CTX's live-guard set: hook-side exit sites (the
            # skeleton's _emit_finally_chain) and THIR's guard decls must
            # see one liveness truth (names are unique via the shared
            # counter).
            self._state.live_finally_guards = live_finally_guards
        self._state.ast_finally_push = ast_finally_push
        self._state.ast_finally_pop = ast_finally_pop
        if iter_counter is not None:
            self._state.iter_counter = iter_counter
        self._held_loops: 'dict[object, THIRStmt] | None' = None

    def leaf(self, slot):
        """The lowering published for `slot`."""
        table = self._leaves.leaves
        if slot is None or slot not in table:
            what = "slot" if slot is None else slot.role.value
            raise THIRCodeGenError(
                f"resumable seam: routed body has no lowered {what} "
                "(lowering/seam disagreement)")
        return table[slot]

    @property
    def narrow_aliases(self) -> 'Mapping[str, str]':
        """The lowered spelling of each narrowing subject's resume-case
        extraction alias -- the skeleton declares under these names so the
        leaves' reads of the same alias resolve."""
        return self._leaves.narrow_aliases

    @property
    def published(self) -> 'THIRResumableLeaves':
        """The leaves publication the printer renders from, with the
        source-derived verdicts it reads at their slots."""
        return self._leaves

    def emit_leaf_stmt(self, out: TextIO, slot, indent_level: int) -> None:
        """Emit one leaf statement (a block's, a raise terminator's, a
        finally helper's), source comment included -- the seam the printer
        calls at each leaf-statement position."""
        _emit_stmts(out, (self.leaf(slot),), indent_level, self._state)

    def leaf_emits_nothing(self, slot) -> bool:
        """A leaf statement that lowered to no code (`pass`, a docstring)."""
        return isinstance(self.leaf(slot), THIRNoOpStmt)

    def _held_leaf_loops(self) -> 'dict[object, THIRStmt]':
        """The leaf `for` loops whose source the frame holds, by the holder
        that holds it; one walk of the body's leaves, shared by every alias
        render."""
        if self._held_loops is None:
            stmts = [leaf for slot, leaf in self._leaves.leaves.items()
                     if slot.role in _LEAF_STMT_ROLES]
            self._held_loops = {
                n.frame_src_field: n
                for n in _walk_thir(stmts)
                if isinstance(n, (THIRForEach, THIRForIterProto))
                and n.frame_src_field is not None}
        return self._held_loops

    def render_unevaluated(self, node: THIRExpr, temps: 'TempSink') -> str:
        """Render `node` under the unevaluated sink `temps`: what a frame
        struct's `decltype` spells a member's type off."""
        saved = self._state.temps
        self._state.temps = temps
        try:
            return _emit_expr(node, self._state)
        finally:
            self._state.temps = saved

    def render_for_source(self, iterable, *, temps: 'TempSink',
                          frame_src_field=None) -> str:
        """The render of a `for` head's iterable, as the loop's own setup
        will spell it -- what the frame struct puts under `decltype` to
        spell the loop's fields. A loop the frame decomposed renders its
        setup's source slot (`iterable`); one that stays inside a leaf is
        found by the frame holder it was given, wherever in the leaf's tree
        it sits. `temps` is the sink for this one render, an unevaluated
        one at the struct."""
        leaf = None
        if iterable is not None:
            node = self.leaf(iterable)
        else:
            leaf = self._held_leaf_loops().get(frame_src_field)
            if leaf is None:
                raise THIRCodeGenError(
                    "resumable seam: routed body has no lowered for-loop "
                    f"holding {frame_src_field.name} "
                    "(lowering/seam disagreement)")
            node = leaf.iterable
        saved = self._state.temps
        self._state.temps = temps
        try:
            cpp = _emit_expr(node, self._state)
        finally:
            self._state.temps = saved
        if leaf is not None and getattr(leaf, "str_literal_iterable", False):
            cpp = f"std::string_view({cpp})"
        return cpp

    def render_expr(self, slot, *, indent: 'str | None' = None) -> str:
        """Render an expression position -- a branch condition, a header
        expression, an await operand or receiver, a yield value; arg temps
        queue on the shared ctx sink and flush at the printer's flush point
        where the position has one. `indent`: the line the render sits on,
        which a statement-expression inside it (a comprehension) indents
        from."""
        if indent is not None:
            self._state.stmt_indent_level = len(indent) // len(INDENT)
        return _emit_expr(self.leaf(slot), self._state)

    def render_await_args(self, slot, *,
                          temps: 'TempSink | None' = None) -> 'list[str]':
        """Render a suspension's sub-coro emplace arguments. `temps` is the
        sink for this one render where it is not the statement's: an
        unevaluated one at the struct's `decltype`."""
        args = self.leaf(slot)
        if temps is None:
            return [_emit_expr(a, self._state) for a in args]
        saved = self._state.temps
        self._state.temps = temps
        try:
            return [_emit_expr(a, self._state) for a in args]
        finally:
            self._state.temps = saved

    def render_return_value(self, ret) -> str:
        """Render a return's lowered value (`THIRResumableReturn.value`) for
        `_make_async_return`'s scaffolding (the ret-tmp init / pending-slot
        store). The lowering decided its move, as a sync return's."""
        node = ret.value
        if node is None:
            raise THIRCodeGenError(
                "resumable seam: routed body has no lowered return value "
                "(lowering/seam disagreement)")
        return _emit_expr(node, self._state)

    def render_deferred_return(self, ret) -> 'tuple[list[str], str]':
        """The (capture declarations, materialize expression) pair the
        frame's return scaffolding binds around its inline finally chain, for
        a sema-stamped finally-deferred return (`THIRResumableReturn`
        with a `deferred` recipe)."""
        return _deferred_return_capture(ret.deferred, self._state)

    def emit_nested_def_body(self, out: TextIO, slot,
                             indent_level: int, signature: THIRNestedSignature) -> None:
        """Emit a frame nested def's MEMBER body -- the seam
        `gen_coro_finally_top_def` calls for it. The
        signature/struct-decl lines stay printer; the body statements were
        lowered under the member scope at frame lowering.

        Unlike the frame BODY, whose leaves are scattered across resume cases
        with no single top, the member is one contiguous function: it has a
        top of its own, so it drains its own hoists there (`own_top`) and the
        hoisting arms are open to it. Each call of the member then gets its
        own slots, since they are its locals. A value it returns through a
        `finally` is held as `auto`, which copies a borrowed one
        (BUGS.md#frame-member-finally-return-copies-borrow)."""
        with _nested_function_state(self._state, signature, None):
            _emit_body_draining_hoists(out, self.leaf(slot), indent_level,
                                       self._state, own_top=True)

    def render_loop_step(self, slot, step_cpp: str) -> str:
        """Render a borrow-form tuple loop var's step lent element by
        element, over the step the printer holds as `step_cpp`."""
        return _emit_lent(self.leaf(slot), step_cpp, self._state, deref=False)

    def emit_match_dispatch(self, out: TextIO, slot,
                            indent_level: int,
                            arm_hook: 'Callable[[object, int], None]') -> None:
        """Emit a MatchDispatch's whole type-aware dispatch (subject +
        labels + guards) through THIR's match tiers -- the seam the printer
        calls for a match inside a resumable frame. `arm_hook` is the
        printer's arm emitter keyed by the arm's source case; it fires at each
        arm-body point, so arm bodies stay BB chains in the state
        machine."""
        node = self.leaf(slot)
        prev = self._state.match_arm_hook
        self._state.match_arm_hook = arm_hook
        try:
            # Direct tier emit: the skeleton calls this without a statement
            # wrapper, so no leading statement comment here either.
            _emit_match(out, node, indent_level, self._state)
        finally:
            self._state.match_arm_hook = prev
