"""The truth test as the TPy expression CPython evaluates (`TruthTest`).

The one place that knows CPython's truth order: a class's `__bool__`
anywhere in its MRO, else its `__len__` (the result checked as a length),
else True; an Optional or a `Ptr` is present AND its payload's truth; a
union is its active member's truth. Builtin leaves (numbers, str, bytes,
containers, tuples, enums, None, `Any`, an open `T`) keep the runtime's own
test, where the C++ type carries the TPy truth.

The builder resolves nothing itself: it spells the test as TPy nodes
(`x.__bool__()`, `len_truth(x.__len__())`, `x is not None and
x.__bool__()`) and analyzes them as ordinary code, so overload choice at
the receiver's access, defaults, readonly / arity / ambiguity / consuming
checks, the declared result and the receiver's credit are the explicit
call's, published once; lowering renders the test (`TpyExpr.truth_test`,
`TpyExpr.boxed_truth`). A stored place the test may read again (a name,
`self`, a plain field path) is spelled as itself, so the call is the
explicit call on it. Any other value -- one read once, a payload a box
tests later -- is the parameter of
the test's callback, a lambda over it, whose calls credit the value it is
handed.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Callable

from ..diagnostics import AmbiguousOverloadError, SemanticError
from .overloads import OverloadAmbiguityError
from .registration import truth_result_may_be_valid
from .dead_arms import replace_child
from ..namespace import BindingKind, NameBinding
from ..parse import (TpyBinOp, TpyBoolLiteral, TpyCall, TpyCoerce, TpyExpr,
                     TpyFieldAccess, TpyLambda, TpyMethodCall, TpyName,
                     TpyNoneLiteral, TpyStrLiteral)
from ..parse.nodes import (TruthArm, TruthTest, TpyTruthRaise,
                           TpyTruthResult, TpyUnionTruth, bound_callee,
                           walk_expr_tree)
from ..prescan import expr_to_narrowing_key
from ..value_category import (is_rvalue_source, peel_coerce,
                              reads_storage_form_optional)
from ..type_def_registry import (is_bool_type,
                                 protocol_info_of)
from ..typesys import (BOOL, CallableType, NominalType, NoneType,
                       OptionalType, OwnType, PtrType, ReadonlyType,
                       RecordInfo,
                       TpyType, UnionType, VoidType, is_integer_type,
                       is_protocol_type, is_protocol_union,
                       make_fn_type, make_readonly, substitute_type_params_structural,
                       unwrap_own, unwrap_readonly, unwrap_ref_type,
                       unwrap_send_sync)
from .slot_hint import NodeBinding, SlotHint
from .receiver_calls import credit_implicit_receiver_call
from .takings import forget_takings

if TYPE_CHECKING:
    from .expressions import ExpressionAnalyzer

# The module holding the result checks the built test calls.
_HELPERS_MODULE = "tpy._core._functions"

class _Builtin:
    """The runtime's own truth test answers this leaf."""


BUILTIN = _Builtin()


class Unsupported(Exception):
    """A shape the builder does not spell yet; the reason is kept."""


def _bare(t: TpyType) -> TpyType:
    return unwrap_send_sync(unwrap_readonly(unwrap_own(unwrap_ref_type(t))))


def _is_readonly(t: TpyType) -> bool:
    return isinstance(unwrap_send_sync(unwrap_own(unwrap_ref_type(t))),
                      ReadonlyType)


class TruthBuilder:
    """Builds and analyzes the `TruthTest` of one truth use."""

    def __init__(self, an: 'ExpressionAnalyzer') -> None:
        self.an = an
        self.ctx = an.ctx
        self.reg = an.ctx.registry

    # -- entry -----------------------------------------------------------

    def commit(self, consumer: TpyExpr, operand: TpyExpr,
               operand_type: TpyType | None, *, boxing: bool = False,
               yielded: str | None = None) -> None:
        """Build the truth test of operand `operand`, a value typed
        `operand_type`, and attach it to `consumer`, the node that tests it. `boxing`:
        the value is boxed into an `Any` and tested later through the box
        (`TpyExpr.boxed_truth`); a refused call there raises when the box is
        tested, an ambiguous one is refused. Nothing is built under a trial
        (the analysis runs again) or while a test is being built (its own
        `bool(x)` leaves are builtin). A step met again (a probe's slot,
        then the committed one) keeps the test it built: its nodes meet
        their own analysis records, as an explicit call's do. `yielded`:
        the `or` / `and` that also yields the value (a select's left
        operand), whose calls cannot consume it."""
        ctx = self.ctx
        if ctx.trial_depth or ctx.truth_building or operand_type is None:
            return
        existing = consumer.boxed_truth if boxing else consumer.truth_test
        if (existing is not None and existing.operand is operand
                and existing.source_type == unwrap_ref_type(operand_type)):
            return
        if (yielded is None and isinstance(consumer, TpyBinOp)
                and consumer.op in ("&&", "||") and operand is consumer.left):
            yielded = "or" if consumer.op == "||" else "and"
        test = (self._build(operand, operand_type, boxing=boxing,
                            yielded=yielded)
                if self.has_class_leaf(operand_type) else None)
        if existing is not None and existing.test is not None:
            def forget(e: TpyExpr) -> bool:
                if e is existing.operand:
                    return False
                forget_takings(ctx, e)
                return True
            walk_expr_tree(existing.test, forget)
        if boxing:
            consumer.boxed_truth = test
        elif test is not None or (consumer.truth_test is not None
                                  and consumer.truth_test.operand is operand):
            # A node tested as a leaf and testing its own argument
            # (`if bool(b):`) keeps the test of that argument.
            consumer.truth_test = test

    # -- classification --------------------------------------------------

    def _leaf_record(self, t: TpyType) -> RecordInfo | None:
        if not isinstance(t, NominalType) or not t.is_record:
            return None
        return self.reg.get_record_for_type(t)

    def _leaf_kind(self, t: TpyType) -> 'LeafKind':
        """How a value of leaf type `t` is tested: BUILTIN (the runtime's
        own test), ALWAYS (no truth dunder: true), a `_BuiltinBase` (a
        class inheriting a builtin's operation, run on that base), or
        (dunder, definer) for a class leaf whose truth is a call."""
        if isinstance(t, NominalType) and is_protocol_type(t):
            # A protocol value is tested by the dunder its protocol declares
            # (the conformer's, through the protocol); one declaring none
            # has its C++ type's test.
            assert self.ctx.protocols is not None
            declared = {m.name for m in self.ctx.protocols
                        .collect_protocol_methods(protocol_info_of(t))}
            if "__bool__" in declared:
                return ("__bool__", None)
            if "__len__" in declared and t.is_dynamic_protocol:
                # The adapter calls only what the protocol declares.
                return ("__len__", None)
            # A structural protocol is its conformer: the conformer's own
            # `__bool__` comes before the `__len__` the protocol declares.
            return BUILTIN
        rec = self._leaf_record(t)
        if rec is None:
            return BUILTIN
        found = self.reg.truth_definer(rec)
        if found is None:
            return BUILTIN if rec.builtin_type_key else ALWAYS
        dunder, definer, anc_type = found
        if definer.builtin_type_key:
            if rec.builtin_type_key or not self.reg.mro_holds_binding(rec):
                return BUILTIN
            # A binding deriving a builtin inherits its operation, which
            # the runtime runs on the builtin base's storage, not on the
            # host type (whose own members are not its TPy truth).
            return _BuiltinBase(self._instance_base(t, anc_type), True)
        return dunder, definer

    def _builtin_base_of(self, t: TpyType) -> TpyType | None:
        """The builtin base whose operation is class `t`'s truth (a TPy
        class deriving `list`); None for any other type."""
        rec = self._leaf_record(t)
        found = self.reg.truth_definer(rec) if rec is not None else None
        if (found is None or rec is None or rec.builtin_type_key
                or not found[1].builtin_type_key):
            return None
        return self._instance_base(t, found[2])

    def _instance_base(self, t: TpyType, base: NominalType) -> NominalType:
        # `truth_definer` spells the base in the class's own type
        # parameters; the test runs on `t`'s instantiation of it.
        return self.reg.ancestor_instance(t, base) or base

    def has_class_leaf(self, t: TpyType) -> bool:
        t = _bare(t)
        if isinstance(t, OptionalType):
            return (self.has_class_leaf(t.inner)
                    or self._builtin_base_of(_bare(t.inner)) is not None)
        if isinstance(t, PtrType):
            return self.has_class_leaf(t.pointee)
        if isinstance(t, UnionType):
            return any(self.has_class_leaf(m) for m in t.members)
        return self._leaf_kind(t) is not BUILTIN

    # -- spelling --------------------------------------------------------

    def _fresh(self, prefix: str = "__truth_") -> str:
        self.ctx.truth_formal_counter += 1
        return f"{prefix}{self.ctx.truth_formal_counter}"

    def _build(self, operand: TpyExpr, operand_type: TpyType, *,
               boxing: bool, yielded: str | None) -> TruthTest | None:
        ctx = self.ctx
        loc = operand.loc
        name = self._fresh()
        # The formal holds the value at its declared access; ownership of a
        # held temporary stays with the consuming node.
        subject_type = unwrap_own(unwrap_ref_type(operand_type))
        if (isinstance(subject_type, OptionalType)
                and isinstance(subject_type.inner, OwnType)):
            # The test reads the payload; the value stays the consumer's.
            subject_type = OptionalType(subject_type.inner.wrapped)
        if (not boxing
                and self._consumes(subject_type)
                and is_rvalue_source(ctx, peel_coerce(operand))):
            # A fresh value a consuming dunder takes: the formal owns it,
            # and the call takes it over.
            subject_type = OwnType(subject_type)
        # A box holding a pointer (a `Ptr`, a pointer-form Optional) is no
        # integer to its length read, which cannot tell the two apart: it
        # gets no `__index__` callback.
        pointer_box = False
        if boxing:
            # The box tests an Optional's or a `Ptr`'s presence itself (as
            # it reads one as a length) and hands the callback the payload,
            # at the access the boxed value has.
            ro = _is_readonly(subject_type)
            bare = _bare(subject_type)
            while isinstance(bare, (OptionalType, PtrType)):
                pointer_box = pointer_box or isinstance(bare, PtrType) or (
                    bare.uses_pointer_repr())
                inner = (bare.inner if isinstance(bare, OptionalType)
                         else bare.pointee)
                # A layer's readonly holds for what it reaches.
                ro = ro or _is_readonly(inner)
                bare = _bare(inner)
            # The box lends its payload for reading only (`any.hpp` hands
            # the callbacks `const T&`).
            subject_type = make_readonly(bare)
            if not self.has_class_leaf(subject_type):
                return None
        subject = TpyName(name, loc=loc)
        place = (_reread_place(operand)
                 if not boxing else None)
        if isinstance(place, TpyFieldAccess) and _holds_union(subject_type):
            # A union field is read once: sema narrows no field path to a
            # member.
            place = None
        # Spelled over reads of the formal, which the reads of the value
        # replace once the spelling shows how it reads it.
        reads: list[TpyName] = []

        def mk() -> TpyExpr:
            reads.append(TpyName(name, loc=loc))
            return reads[-1]

        key = (expr_to_narrowing_key(peel_coerce(operand))
               if not boxing else None)
        try:
            built = self._spell(mk, subject_type, loc, present=(
                key is not None and key in ctx.func.non_null_ptr_vars))
        except Unsupported:
            # The runtime's own test answers a union member deriving a
            # builtin.
            return None
        if built is BUILTIN:
            return None
        if (place is None and not boxing
                and yielded is None and isinstance(built, TpyExpr)
                and len(reads) == 1 and _calls_dunder(built)
                and not _holds_union_truth(built)):
            # Read once, as the receiver of the test's call: the call is the
            # explicit call on the operand itself (`mk().__bool__()`), as an
            # implicit `__call__` is.
            place = operand
            built = _substitute(built, reads, lambda: operand)
        elif place is not None and isinstance(built, TpyExpr):
            last_use = (isinstance(place, TpyName)
                        and place in ctx.all_last_uses)

            def reread() -> TpyExpr:
                read = _copy_place(place)
                if last_use:
                    # The test's read stands for the operand's own: a last
                    # use, which a consuming call takes over.
                    ctx.all_last_uses.add(read)
                return read
            built = _substitute(built, reads, reread)
        elif isinstance(subject_type, OwnType):
            # The formal's one read hands the owned value to the call.
            for read in reads:
                ctx.all_last_uses.add(read)
        result = TruthTest(subject=subject, subject_type=subject_type,
                           test=None, operand=operand, place=place,
                           source_type=unwrap_ref_type(operand_type))
        if isinstance(built, _BuiltinBase):
            result.builtin_base = built.base
            result.base_projected = built.projected
            return result
        assert isinstance(built, TpyExpr)
        for call in _leaf_calls(built):
            call.receiver_yielded = yielded
        result.test = built
        if isinstance(built, TpyBoolLiteral) and built.value:
            result.always_true = True
        if (boxing and not _calls_dunder(built)
                and not self._holds_binding(subject_type)):
            # No call to make: the box's own test of the value answers the
            # same (a present Optional, a dunderless TPy class).
            index = (self._index_callback(subject_type, loc)
                     if not pointer_box else None)
            if index is None:
                return None
            result.test = None
            result.always_true = False
            result.index_callback = index
            return result
        if place is None:
            result.callback = TpyLambda(param_names=[name], body=built,
                                        truth_callback=True, loc=loc)
        # A boxed payload and a read of a stored Optional (an element of a
        # container holding them) are handed in their storage form.
        # A box's callbacks take the form the box holds, which the
        # lowering's read of the boxed value decides (`_box_tests`).
        stored = (boxing or (place is None
                             and reads_storage_form_optional(ctx, operand)))
        self._analyze(result, boxing=boxing, stored=stored)
        if place is None and not boxing:
            self._credit(result, operand)
        if boxing:
            if not pointer_box:
                result.index_callback = self._index_callback(subject_type,
                                                             loc)
        return result

    def _consumes(self, t: TpyType) -> bool:
        """Whether class `t`'s truth dunder takes its receiver over
        (`self: Own[Self]`)."""
        kind = self._leaf_kind(_bare(t))
        return (isinstance(kind, tuple) and kind[1] is not None
                and any(fi.is_consuming
                        for fi in kind[1].get_method_overloads(kind[0])))

    def _raising_callback(self, name: str, t: TpyType, message: str,
                          loc, *, fed: bool) -> TpyLambda:
        """A callback over a `t` value that raises TypeError `message`,
        handed it in its storage form where `fed`."""
        lam = TpyLambda(param_names=[name], body=self._raise(
            None, message, loc), truth_callback=True, loc=loc)
        self._analyze_plain(lam, make_fn_type((t,), BOOL), fed=fed)
        return lam

    def _raise(self, evaluated: TpyExpr | None, message: str,
               loc) -> TpyTruthRaise:
        return TpyTruthRaise(evaluated, self._helper(
            "truth_raise", TpyStrLiteral(message, loc=loc), loc), loc=loc)

    def _holds_binding(self, t: TpyType) -> bool:
        """Whether a class `t` holds (through an Optional, a `Ptr`, a
        union) has a binding in its MRO, whose C++ type does not carry its
        TPy truth."""
        t = _bare(t)
        if isinstance(t, OptionalType):
            return self._holds_binding(t.inner)
        if isinstance(t, PtrType):
            return self._holds_binding(t.pointee)
        if isinstance(t, UnionType):
            return any(self._holds_binding(m) for m in t.members)
        rec = self._leaf_record(t)
        return rec is not None and self.reg.mro_holds_binding(rec)

    def _index_callback(self, t: TpyType, loc) -> TpyLambda | None:
        """The `__index__` call a box reads its payload's class value as an
        integer through (an Optional's payload's), as the explicit call on
        the box's readonly payload, its result checked at run time; None
        where the class defines none. A call the readonly payload cannot
        make (a `@readonly(False)` or consuming `__index__`) raises the
        TypeError the box's length read raises for it."""
        bare = _bare(t)
        if isinstance(bare, OptionalType):
            bare = _bare(bare.inner)
        rec = self._leaf_record(bare)
        if rec is None or rec.builtin_type_key or self.reg.mro_method_definer(
                rec, "__index__") is None:
            return None
        overloads = self.reg.get_method_overloads_with_parents(rec, "__index__")
        try:
            fi = self.an.calls.ranking().resolve(
                overloads, [], is_readonly_receiver=True)
        except OverloadAmbiguityError:
            return None
        formal = make_readonly(bare)
        name = self._fresh("__index_")

        def refused() -> TpyLambda:
            return self._raising_callback(
                name, formal, f"cannot call {bare}.__index__ here: it "
                f"mutates self", loc, fed=False)
        if fi is None or fi.is_consuming:
            return refused()
        result = unwrap_readonly(unwrap_own(fi.return_type))
        assert self.ctx.protocols is not None
        subst = self.ctx.protocols.type_ops.member_class_subst(fi, bare)
        if subst:
            result = substitute_type_params_structural(result, subst)
        call = TpyMethodCall(obj=TpyName(name, loc=loc), method="__index__",
                             args=[], loc=loc)
        if isinstance(result, VoidType):
            # The box reads the result as an integer (`index_result_nonzero`
            # checks it); a call with none raises after it is made.
            lam = TpyLambda(param_names=[name], body=self._raise(
                call, "__index__ returned non-int (type NoneType)", loc),
                truth_callback=True, loc=loc)
            self._analyze_plain(lam, make_fn_type((formal,), BOOL))
            return lam
        lam = TpyLambda(param_names=[name], body=call, loc=loc)
        try:
            self._analyze_plain(lam, make_fn_type((formal,), result))
        except SemanticError:
            # The readonly payload cannot make the call.
            return refused()
        return lam

    def _spell(self, mk: Callable[[], TpyExpr], t: TpyType,
               loc, *, present: bool = False
               ) -> 'TpyExpr | _Builtin | _BuiltinBase':
        """The test of a `t` value `mk()` reads. `present`: a `Ptr` value
        narrowed non-null (`non_null_ptr_vars`), whose test needs no
        guard."""
        ro = isinstance(unwrap_send_sync(unwrap_own(unwrap_ref_type(t))),
                        ReadonlyType)
        t = _bare(t)
        if isinstance(t, OptionalType):
            inner = self._spell(mk, t.inner, loc)
            if inner is BUILTIN:
                # The runtime's test of a present payload; a class deriving
                # a builtin is its base's, over the pointer to that base.
                base = self._builtin_base_of(_bare(t.inner))
                return (_BuiltinBase(base, self._holds_binding(t.inner))
                        if base is not None else BUILTIN)
            if isinstance(inner, _BuiltinBase):
                return inner
            present = TpyBinOp(mk(), "is not", TpyNoneLiteral(loc=loc), loc=loc)
            if isinstance(inner, TpyBoolLiteral) and inner.value:
                return present
            return TpyBinOp(present, "&&", inner, loc=loc)
        if isinstance(t, PtrType):
            pointee = _bare(t.pointee)
            kind = self._leaf_kind(pointee)
            known = present
            if known and kind is not ALWAYS and isinstance(kind, tuple) and (
                    not self._holds_binding(pointee)):
                # The pointee's dunder, reached through the pointer, which
                # narrowing proved non-null.
                inner = self._spell(mk, pointee, loc)
                assert isinstance(inner, TpyExpr)
                return inner
            present = TpyBinOp(mk(), "is not", TpyNoneLiteral(loc=loc), loc=loc)
            if kind is ALWAYS:
                # A pointee with no truth dunder (an opaque handle among
                # them) is never dereferenced.
                return present
            if isinstance(kind, _BuiltinBase):
                # The base's operation through the pointer, as through a
                # present Optional's.
                return kind
            if not self.has_class_leaf(pointee):
                return BUILTIN

            if self._holds_binding(pointee):
                # A binding's member through a pointer lowers only over the
                # explicit dereference, which checks it again
                # (BUGS.md#ptr-pointee-binding-call-checked).
                def deref() -> TpyExpr:
                    return TpyMethodCall(obj=mk(), method="__deref__",
                                         args=[], loc=loc)
                inner = self._spell(deref, pointee, loc)
            else:
                # The pointee's dunder, reached through the pointer as any
                # method a `Ptr` lacks (a narrowed one reads it unchecked).
                inner = self._spell(mk, pointee, loc)
            if not isinstance(inner, TpyExpr):
                # A present Optional's builtin-base payload: the runtime's
                # test of the pointee, which projects no binding's base
                # (BUGS.md#ptr-nested-optional-binding-base-truth).
                return BUILTIN
            return TpyBinOp(present, "&&", inner, loc=loc)
        if isinstance(t, UnionType):
            if is_protocol_union(t):
                # Protocol members have no alternative to tell apart: the
                # argument is its conformer, tested as one.
                return BUILTIN
            if not self.has_class_leaf(t):
                return BUILTIN
            return self._spell_union(mk, t, ro, loc)
        kind = self._leaf_kind(t)
        if kind is BUILTIN or isinstance(kind, _BuiltinBase):
            return kind
        if kind is ALWAYS:
            return TpyBoolLiteral(True, loc=loc)
        dunder, definer = kind
        return self._spell_call(mk, dunder, definer, loc)

    def _spell_union(self, mk: Callable[[], TpyExpr], t: UnionType,
                     ro: bool, loc) -> TpyExpr:
        """The active alternative's truth: an arm per member, its test over
        a formal bound to that member of the subject."""
        arms: list[TruthArm] = []
        for m in t.members:
            formal = self._fresh()
            member = make_readonly(m) if ro and not m.is_value_type() else m
            if isinstance(m, NoneType):
                arm: TpyExpr = TpyBoolLiteral(False, loc=loc)
            else:
                spelled = self._spell(lambda f=formal: TpyName(f, loc=loc),
                                      member, loc)
                if isinstance(spelled, _BuiltinBase):
                    raise Unsupported(f"union member '{m}' derives a builtin")
                # A builtin member is tested by its own (runtime) test.
                arm = (TpyName(formal, loc=loc) if spelled is BUILTIN
                       else spelled)
                assert isinstance(arm, TpyExpr)
            arms.append(TruthArm(TpyName(formal, loc=loc), member, arm))
        return TpyUnionTruth(subject=mk(), union=t, arms=arms, loc=loc)

    def _spell_call(self, mk: Callable[[], TpyExpr], dunder: str,
                    definer: "RecordInfo | None",
                    loc) -> TpyExpr:
        """The leaf's own call, its result checked as CPython checks it
        (`TpyTruthResult`). A property is read and its value called; a
        class attribute that is not callable raises. A protocol's declared
        dunder (`definer` None) is its method."""
        if definer is None or definer.get_method_overloads(dunder):
            return TpyTruthResult(TpyMethodCall(
                obj=mk(), method=dunder, args=[], loc=loc), dunder, loc=loc)
        prop = definer.properties.get(dunder)
        if prop is not None:
            got = unwrap_readonly(unwrap_own(prop.getter.return_type))
            read = TpyFieldAccess(mk(), dunder, loc=loc)
            if isinstance(got, CallableType) and not got.param_types:
                return TpyTruthResult(TpyCall(read, [], loc=loc), dunder,
                                      loc=loc)
            return self._raise(read, f"'{got}' object is not callable", loc)
        attr = next((f for f in definer.fields if f.name == dunder),
                    None) or definer.class_constants.get(dunder)
        kind = attr.type if attr is not None else "attribute"
        return self._raise(None, f"'{kind}' object is not callable", loc)

    def _helper(self, name: str, arg: TpyExpr, loc) -> TpyExpr:
        infos = self.ctx.module_functions(_HELPERS_MODULE, name)
        assert infos, f"no truth helper '{_HELPERS_MODULE}.{name}'"
        binding = NameBinding(BindingKind.FUNCTION, name, func_infos=infos)
        return TpyCall(bound_callee(binding, f"tpy.{name}", loc), [arg],
                       loc=loc)

    # -- built nodes -----------------------------------------------------

    def analyze_result(self, e: TpyTruthResult) -> TpyType:
        """Analyze a dunder call's result check (`TpyTruthResult`): the call
        as the explicit call, then the check its resolved result takes."""
        loc = e.loc
        rt = self.an.analyze_expr(e.call)
        r = unwrap_send_sync(unwrap_readonly(unwrap_own(unwrap_ref_type(rt))))
        e.checked = self._check_of(e.call, r, e.dunder, loc)
        if e.checked is not e.call:
            self.an.analyze_expr(e.checked)
        return BOOL

    def _check_of(self, call: TpyExpr, r: TpyType, dunder: str,
                  loc) -> TpyExpr:
        """The check CPython's truth test makes of dunder call `call`'s
        result `r`: a bool from `__bool__` as it is; a result that can
        never be valid raises after the call; a `__len__` result of a class
        with `__index__` (an integer class aside) is read through ONE
        `__index__` call, checked as an `__index__` result; anything else
        by the one generic runtime check of its value."""
        if isinstance(r, VoidType) or not truth_result_may_be_valid(
                self.reg, dunder, r):
            return self._raise(call, (
                "__bool__ should return bool, returned NoneType"
                if dunder == "__bool__" and isinstance(r, VoidType)
                else f"__bool__ should return bool, returned {r}"
                if dunder == "__bool__"
                else "'NoneType' object cannot be interpreted as an integer"
                if isinstance(r, VoidType)
                else f"'{r}' object cannot be interpreted as an integer"),
                loc)
        if dunder == "__bool__":
            return (call if is_bool_type(r)
                    else self._helper("bool_result", call, loc))
        if dunder == "__len__" and self._index_class(r):
            return TpyTruthResult(TpyMethodCall(
                obj=call, method="__index__", args=[], loc=loc),
                "__index__", loc=loc)
        return self._helper(
            "len_truth" if dunder == "__len__" else "index_truth", call, loc)

    def _index_class(self, r: TpyType) -> bool:
        """Whether result type `r` is a class read as an integer through its
        `__index__` -- not an integer, nor a class deriving one, whose
        integer value comes first."""
        rec = self._leaf_record(r)
        return (rec is not None and not rec.builtin_type_key
                and not any(is_integer_type(t)
                            for t, _ in self.reg.iter_mro_entries(rec))
                and self.reg.mro_method_definer(rec, "__index__") is not None)

    def analyze_union(self, e: TpyUnionTruth) -> TpyType:
        """Analyze a union's truth (`TpyUnionTruth`): its subject, then each
        arm over a formal bound to its member, whose calls are calls on the
        subject's storage."""
        an, ctx = self.an, self.ctx
        an.analyze_expr(e.subject)
        ns = ctx.func.current_ns
        for arm in e.arms:
            with an.scopes.block_scope() as scope:
                scope.define(arm.formal.name, arm.member)
                if ns is not None:
                    ns.bind_variable(arm.formal.name, arm.member)
                ctx.func.definitely_assigned.add(arm.formal.name)
                an.analyze_expr(arm.test)
            for call in _leaf_calls(arm.test, {arm.formal.name}):
                fi = call.resolved_function_info
                if fi is None:
                    continue
                if fi.is_consuming:
                    raise ctx.error(
                        f"Cannot test the truth of '{e.union}': the "
                        f"{call.method} of its member '{arm.member}' "
                        f"consumes self, which a union's member cannot "
                        f"give up", e)
                credit_implicit_receiver_call(
                    ctx, e.subject, ctx.get_expr_type(call.obj), fi,
                    call.method, e, record=False)
        return BOOL

    # -- analysis --------------------------------------------------------

    def _analyze(self, result: TruthTest, *, boxing: bool,
                 stored: bool) -> None:
        """Analyze `result.test` as ordinary code over its subject: its
        diagnostics and effects are the explicit call's. A value that is
        not a stored place is the parameter of the test's callback, a
        lambda over it (an element's fed by its iterable). Through a box
        the call's refusal is the box's TypeError when tested; an
        ambiguous call is refused there too."""
        ctx, an = self.ctx, self.an
        test = result.test
        assert test is not None
        ctx.truth_building = True
        try:
            try:
                if result.callback is None:
                    an.analyze_expr(test)
                else:
                    fn = make_fn_type((result.subject_type,), BOOL)
                    an._analyze_lambda_with_fn_hint(
                        result.callback, SlotHint(fn, binding=NodeBinding(
                            result.callback,
                            fed=frozenset({0}) if stored else frozenset())))
            except AmbiguousOverloadError:
                raise
            except SemanticError as e:
                if not boxing:
                    raise
                self._box_raises(result, stored, f"cannot test the truth of "
                                 f"'{_bare(result.subject_type)}': "
                                 f"{e.message}")
                return
        finally:
            ctx.truth_building = False
        if boxing:
            consumed = next((c for c in _leaf_calls(test)
                             if c.resolved_function_info is not None
                             and c.resolved_function_info.is_consuming),
                            None)
            if consumed is not None:
                self._box_raises(
                    result, stored, f"cannot test the truth of "
                    f"'{_bare(result.subject_type)}' through a box: its "
                    f"{consumed.method} consumes self")

    def _box_raises(self, result: TruthTest, stored: bool,
                    message: str) -> None:
        """The box's test of `result`'s payload raises TypeError `message`:
        the call its class refuses is not made."""
        loc = result.subject.loc
        result.test = None
        result.always_true = False
        result.callback = self._raising_callback(
            result.subject.name, result.subject_type, message, loc,
            fed=stored)

    def _analyze_plain(self, e: TpyExpr, fn: 'TpyType | None' = None, *,
                       fed: bool = False) -> None:
        """Analyze a built helper call, or with `fn` a built lambda at that
        callable type (`fed`: handed its argument in its storage form)."""
        ctx = self.ctx
        ctx.truth_building = True
        try:
            if fn is None:
                self.an.analyze_expr(e)
            else:
                assert isinstance(e, TpyLambda)
                self.an._analyze_lambda_with_fn_hint(e, SlotHint(
                    fn, binding=NodeBinding(
                        e, fed=frozenset({0}) if fed else frozenset())))
        finally:
            ctx.truth_building = False

    def _credit(self, result: TruthTest, operand: TpyExpr) -> None:
        """The calls the test makes on its formal (and on a union arm's
        member of it) are made on the value it holds: each credits the
        operand, as the explicit call on it would."""
        if result.callback is None:
            return
        body = result.callback.body
        names = {result.subject.name} | _arm_formals(body)
        for call in _leaf_calls(body, names):
            fi = call.resolved_function_info
            if fi is None:
                continue
            leaf_t = self.ctx.get_expr_type(call.obj)
            credit_implicit_receiver_call(self.ctx, operand, leaf_t, fi,
                                          call.method, operand, record=False)


class _BuiltinBase:
    """A class inheriting builtin `base`'s truth operation; `projected`:
    run on the base's storage (a binding's host type has members of its
    own), else on the class's value itself."""

    def __init__(self, base: TpyType, projected: bool) -> None:
        self.base = base
        self.projected = projected


class _Always:
    """A class with no truth dunder: its values are true."""


ALWAYS = _Always()

# How one leaf type is tested (`TruthBuilder._leaf_kind`).
LeafKind = ('_Builtin | _Always | _BuiltinBase'
            ' | tuple[str, RecordInfo | None]')


def _holds_union(t: TpyType) -> bool:
    t = _bare(t)
    if isinstance(t, OptionalType):
        return _holds_union(t.inner)
    return isinstance(t, UnionType)


def _substitute(built: TpyExpr, reads: 'list[TpyName]',
                make: 'Callable[[], TpyExpr]') -> TpyExpr:
    """`built` with each formal read in `reads` replaced by a `make()`."""
    for read in reads:
        new = make()
        if built is read:
            built = new
        elif not replace_child(built, read, new):
            raise AssertionError("Internal error: truth test read not found")
    return built


def _copy_place(e: TpyExpr) -> TpyExpr:
    """A fresh spelling of stored place `e` (`_reread_place`), analyzed
    again as the explicit call's receiver."""
    e = peel_coerce(e)
    if isinstance(e, TpyName):
        return TpyName(e.name, loc=e.loc)
    assert isinstance(e, TpyFieldAccess)
    return TpyFieldAccess(_copy_place(e.obj), e.field, loc=e.loc)


def _reread_place(e: TpyExpr) -> TpyExpr | None:
    """`e` when it is a stored place a test may read again: a name, or a
    plain field path over one (a property read is a call, an unproven
    Optional receiver a check)."""
    while isinstance(e, TpyCoerce):
        e = e.expr
    if isinstance(e, TpyName):
        return e
    if isinstance(e, TpyFieldAccess):
        if (e.deref_depth or e.dyn_getattr_call is not None
                or e.resolved_property is not None
                or e.class_constant_owner is not None
                or e.module_var_access is not None
                or e.enum_member_of is not None
                or e.none_use is not None):
            return None
        return e if _reread_place(e.obj) is not None else None
    return None


def _calls_dunder(e: TpyExpr) -> bool:
    """Whether built test `e` calls a truth dunder anywhere (a pointee's,
    a union member's included), or raises where CPython does."""
    return (isinstance(e, (TpyTruthResult, TpyTruthRaise))
            or any(_calls_dunder(c) for c in e.children()))


def _arm_formals(e: TpyExpr) -> set[str]:
    """The formals of the union arms in built test `e`."""
    found: set[str] = set()
    if isinstance(e, TpyUnionTruth):
        found.update(a.formal.name for a in e.arms)
    for c in e.children():
        found |= _arm_formals(c)
    return found


def _receiver_root(e: TpyExpr) -> TpyExpr:
    """The formal a dunder call's receiver reads: itself, or the pointer
    a `__deref__()` call reads through."""
    while isinstance(e, TpyMethodCall) and e.method == "__deref__":
        e = e.obj
    return e


def _leaf_calls(e: TpyExpr,
                names: 'set[str] | None' = None) -> list[TpyMethodCall]:
    """The truth dunder calls of a built test, in order, on a formal (one
    of `names`, when given) or a pointee read through one."""
    found: list[TpyMethodCall] = []
    if (isinstance(e, TpyMethodCall)
            and e.method in ("__bool__", "__len__", "__index__")):
        root = _receiver_root(e.obj)
        if isinstance(root, TpyName) and (names is None
                                          or root.name in names):
            found.append(e)
    for c in e.children():
        found.extend(_leaf_calls(c, names))
    return found


def _holds_union_truth(e: TpyExpr) -> bool:
    """Whether built test `e` dispatches on a union's member."""
    return isinstance(e, TpyUnionTruth) or any(
        _holds_union_truth(c) for c in e.children())
