"""
TurboPython Narrowing Tracker

Centralizes type narrowing (Optional + Union) and fact invalidation on writes.
"""

from __future__ import annotations
from collections.abc import Callable, Iterable, Mapping, Set
from itertools import chain
from typing import TYPE_CHECKING

from ..typesys import (
    call_result_form,
    make_readonly, peel_slot, store_slot_type,
    TpyType, OptionalType, NoneType, VoidType, PtrType, OwnType, NominalType, AliasRef, RecursiveAliasInstanceType,
    TypeParamRef, IntLiteralType, AnyType,
    UnionType, repr_shape, readonly_access, unwrap_readonly, unwrap_qualifiers, unwrap_ref_type, make_union, narrow_union, union_none_narrow,
    is_protocol_type, is_dynamic_dispatch_inner, polymorphic_source_inner, record_owner,
    LiteralType, LiteralValue, is_any_int_type, binds_runtime_symbol,
)
from ..parse import (
    TpyExpr, TpyName, TpyBinOp, TpyFieldAccess,
    TpySubscript, SubscriptDunder, TpyNoneLiteral, TpyCall, TpyMethodCall,
    TpyIntLiteral, TpyCoerce, TpyNamedExpr,
    TpyForEach, TpyArrayLiteral, TpyTupleLiteral, TpySetLiteral,
    TpyDictLiteral, TpyStrLiteral, TpyBytesLiteral, TpyAssign,
)
from ..value_category import peel_coerce
from ..parse.nodes import (TpyFunction, TpyGeneratorExpression, as_name_read,
                           walk_expr_tree)
from .literal_utils import (
    literal_value_from_expr, fixed_int_literal_value_from_expr,
)
from .value_range import ValueRange
from ..prescan import (
    SetterStore, match_is_none, expr_to_narrowing_key, object_leaves,
    storage_spelling,
)
from ..compilation_context import require_current_compiler
from ..storage_trace import MEMBER_PATH, path_root
from ..namespace import BindingKind, NameBinding
from ..diagnostics import OPTIONAL_VALUE_TRUTHINESS_WARNING
from ..type_def_registry import (is_char_type, is_enum_type, is_int_enum_type,
                                 protocol_ancestor_at, protocol_getitem, protocol_info_of)
from .context import binds_value_copy
from .flow_facts import GuardFacts
from .dead_arms import decided_truth, truthy_operands

if TYPE_CHECKING:
    from .context import SemanticContext
    from .type_ops import TypeOperations
    from .protocols import ProtocolChecker
    # A test's (TRUE, FALSE) facts of one family: narrowings, non-null
    # pointers, or value ranges.
    _FactPair = (tuple[dict[str, TpyType], dict[str, TpyType]]
                 | tuple[set[str], set[str]]
                 | tuple[dict[str, ValueRange], dict[str, ValueRange]])


def nonempty_container_literal(expr: TpyExpr) -> bool | None:
    """Whether a container literal is non-empty; None when `expr` is not one.

    The one decoder behind both emptiness proofs -- a literal at a `for`
    head and a local whose single binding was a literal -- so the two cannot
    drift over which spellings they recognize.
    """
    if isinstance(expr, (TpyArrayLiteral, TpyTupleLiteral, TpySetLiteral)):
        return bool(expr.elements)
    if isinstance(expr, TpyDictLiteral):
        return bool(expr.keys)
    if isinstance(expr, (TpyStrLiteral, TpyBytesLiteral)):
        return bool(expr.value)
    return None


def any_isinstance_fact(check_type: TpyType) -> TpyType:
    """What `isinstance(v, P)` on an `Any` subject proves on its true path:
    `readonly[P]`, a const borrow into the cell. Readonly because the cell
    may be a copy of the caller's object (an `Any` parameter or loop binder
    is a value), so a write through it would silently miss the object
    CPython writes."""
    return make_readonly(check_type)


class NarrowingTracker:
    """Centralized type narrowing flow analysis.

    Operates on ctx.func.narrowed_types without owning it.
    """

    def __init__(
        self,
        ctx: SemanticContext,
        type_ops: TypeOperations,
        protocols: ProtocolChecker,
    ):
        self.ctx = ctx
        self.type_ops = type_ops
        self.protocols = protocols
        # (namespace, flag) memo for _module_has_rebindable_globals.
        self._rebindable_globals_cache: 'tuple[object, bool] | None' = None

    # -- Name-based narrowing -------------------------------------------

    def narrow_name_type(self, name: str, typ: TpyType) -> TpyType:
        """Narrow Optional/Union name type using flow facts."""
        return self.ctx.func.narrowed_types.get(name, typ)

    def declared_type_for_name(self, name: str) -> TpyType | None:
        """Get a variable's declared type (without applying flow narrowing).

        Strips Ref -- declared types reflect the user's annotation, not
        the internal reference-provenance wrapper.
        """
        if self.ctx.func.current_ns:
            binding = self.ctx.func.current_ns.lookup(name)
            if (isinstance(binding, NameBinding)
                    and binding.kind == BindingKind.VARIABLE):
                return self._inspected(unwrap_ref_type(binding.type))
        typ = self.ctx.func.current_scope.bound_type(name)
        return self._inspected(unwrap_ref_type(typ)) if typ is not None else None

    def _inspected(self, typ: TpyType) -> TpyType:
        """A binding's type as a reader that only inspects it sees it: a
        list literal whose element is not decided yet shows the element
        known so far. This lookup is no use, so it settles nothing."""
        lc = self.pend.list_cells(typ)
        return self.pend.so_far(typ, lc) if lc is not None else typ

    def _resolve_field_path_type(self, key: str) -> TpyType | None:
        """Resolve the declared type for a dotted field path like 'obj.field' or 'obj.a.b'."""
        parts = key.split(".")
        if len(parts) < 2:
            return None
        expr: TpyExpr = TpyName(parts[0])
        for field in parts[1:]:
            expr = TpyFieldAccess(expr, field)
        return self.declared_type_for_expr(expr)

    def effective_union_type(self, name: str) -> TpyType | None:
        """Get effective type for isinstance/narrowing, falling through assignment narrowing.

        If the variable is narrowed to a concrete (non-union) type by assignment
        narrowing, returns the declared union type instead, since isinstance and
        `leaf_facts` needs the full union to compute branch facts.
        """
        effective = self.ctx.func.narrowed_types.get(name)
        if effective is None:
            effective = self.declared_type_for_name(name)
        # Strip Own[T] -- narrowing operates on the underlying type
        if isinstance(effective, OwnType):
            effective = effective.wrapped
        if not isinstance(effective, UnionType):
            declared = self.declared_type_for_name(name)
            if declared is not None:
                inner = unwrap_readonly(declared)
                if isinstance(inner, OwnType):
                    inner = inner.wrapped
                if isinstance(inner, UnionType):
                    return inner
        # Expand recursive union alias placeholder to underlying UnionType
        # (e.g. after Optional narrowing: Tree | None -> Tree -> int | list[Tree]).
        # `AliasRef` is the parser-emitted self-reference inside a
        # recursive alias body; expand by looking the alias up.
        if isinstance(effective, AliasRef):
            alias = self.ctx.registry.resolve_alias_ref(effective)
            if alias is not None:
                return alias
        if isinstance(effective, RecursiveAliasInstanceType):
            substituted = effective.substituted_body()
            if isinstance(substituted, UnionType):
                return substituted
        return effective

    # -- Declared type resolution for expressions ------------------------

    def declared_type_for_expr(self, expr: TpyExpr,
                               root: TpyType | None = None) -> TpyType | None:
        """Get declared type for identity-capable expressions without flow narrowing.
        `root`: the type of the name the path starts at, where that name is
        bound in another scope or not bound yet."""
        # A rebinding walrus's value is a read of its name.
        expr = as_name_read(expr)
        if isinstance(expr, TpyName):
            if root is not None:
                return root
            return self.declared_type_for_name(expr.name)
        if isinstance(expr, TpyFieldAccess):
            obj_type = self.declared_type_for_expr(expr.obj, root)
            if obj_type is None:
                return None
            actual_type = unwrap_readonly(unwrap_ref_type(obj_type))
            if isinstance(actual_type, PtrType):
                actual_type = actual_type.pointee
            elif isinstance(actual_type, OwnType):
                actual_type = actual_type.wrapped
            elif isinstance(actual_type, OptionalType):
                if actual_type.inner.is_value_type():
                    return None
                actual_type = actual_type.inner

            if isinstance(actual_type, NominalType) and actual_type.is_record:
                record = self.ctx.registry.get_record_for_type(actual_type)
                if not record:
                    return None
                type_subst = self.type_ops.build_type_substitution(actual_type)
                # FIELDS only: a `@property` path is not narrowable storage
                # (see `expr_to_narrowing_key`), so resolving one here would
                # file a fact no read can safely use.
                field_info = self.protocols.lookup_record_field(record, expr.field)
                if field_info is None:
                    return None
                return self.type_ops.field_type_at(field_info.type, type_subst)

            if isinstance(actual_type, TypeParamRef):
                bound = self.type_ops.get_type_param_bound(actual_type)
                if bound is not None and is_protocol_type(bound):
                    protocol_info = protocol_info_of(bound)
                    if protocol_info:
                        for field_name, field_type in protocol_info.fields or []:
                            if field_name == expr.field:
                                type_subst: dict[str, TpyType] = {"Self": actual_type}
                                if protocol_info.type_params and bound.type_args:
                                    type_subst.update(dict(zip(protocol_info.type_params, bound.type_args)))
                                return self.type_ops.substitute_types(field_type, type_subst)
            return None
        if isinstance(expr, TpySubscript):
            obj_type = self.declared_type_for_expr(expr.obj, root)
            if obj_type is None:
                return None
            actual_type = unwrap_readonly(obj_type)
            if isinstance(actual_type, OptionalType):
                if actual_type.inner.is_value_type():
                    return None
                actual_type = actual_type.inner
            if is_protocol_type(actual_type):
                return self._get_protocol_getitem_type(actual_type)
            # The slot the subscript's dunder call reads or writes.
            setter = expr.dunder(SubscriptDunder.SET)
            if setter is not None:
                return store_slot_type(setter)
            getter = expr.dunder(SubscriptDunder.GET)
            if getter is not None:
                return getter.return_type
            return actual_type.get_element_type()
        return None

    def _get_protocol_getitem_type(self, protocol: NominalType) -> TpyType | None:
        """Get __getitem__ return type for a protocol (returns None on failure)."""
        found = protocol_getitem(protocol)
        if found is None:
            return None
        method_sig, protocol_info = found
        if protocol_info.type_params and protocol.type_args:
            return call_result_form(self.type_ops.substitute_types(
                method_sig.return_type, dict(zip(protocol_info.type_params, protocol.type_args))))
        return method_sig.return_type

    # -- Condition fact extraction --------------------------------------

    @staticmethod
    def _is_optional_type(typ: TpyType | None) -> bool:
        """Check if type has the Optional shape (`repr_shape`)."""
        return typ is not None and isinstance(repr_shape(typ), OptionalType)

    @staticmethod
    def _optional_inner_type(typ: TpyType) -> TpyType:
        """The inner type of an Optional-shaped type, readonly when the
        Optional is."""
        inner = repr_shape(typ).inner
        return make_readonly(inner) if readonly_access(typ) else inner

    def _effective_type_for_key(self, key: str) -> TpyType | None:
        """Get the effective type for a narrowing key (name or dotted path)."""
        effective = self.ctx.func.narrowed_types.get(key)
        if effective is not None:
            return effective
        if "." in key:
            return self._resolve_field_path_type(key)
        result = self.declared_type_for_name(key)
        # Strip Own[T] -- narrowing operates on the underlying type
        if isinstance(result, OwnType):
            result = result.wrapped
        return result

    # -- Type narrowing (isinstance, is None, truthiness) ---------------

    def _isinstance_facts(
        self, expr: TpyExpr,
    ) -> tuple[dict[str, TpyType], dict[str, TpyType], frozenset[str]]:
        """Extract (true_facts, false_facts, member keys) for type
        narrowing; the member keys are those narrowed from a union to one of
        its members (`NarrowFacts.members`).

        Handles isinstance checks (union), is/is not None (union + optional),
        and truthiness (optional).
        """
        if isinstance(expr, TpyCall) and expr.isinstance_var is not None and expr.isinstance_type is not None:
            name = expr.isinstance_var
            check_type = expr.isinstance_type
            effective = self.effective_union_type(name)
            # Any narrowing (D15): the false branch keeps the original Any.
            if isinstance(effective, AnyType):
                return {name: any_isinstance_fact(check_type)}, {}, frozenset()
            if isinstance(effective, UnionType):
                # Tuple form isinstance(x, (A, B)) packs check types as a union.
                check_members = (tuple(check_type.members)
                                 if isinstance(check_type, UnionType)
                                 else (check_type,))
                remaining = [m for m in effective.members if m not in check_members]
                false_type = (narrow_union(effective, remaining) if remaining else check_type)
                return ({name: check_type}, {name: false_type},
                        frozenset((name,)))
            # Optional[Protocol] isinstance narrows to the inner protocol type.
            # Exception: a @dynamic protocol inner with a concrete-class check
            # type is a runtime subclass dispatch -- fall through to the
            # polymorphic branch below so it narrows to the subclass (Dog),
            # not the bare protocol (Pet).
            if self._is_optional_type(effective):
                inner = self._optional_inner_type(effective)
                if is_protocol_type(inner) and not (
                        is_dynamic_dispatch_inner(inner, self.ctx.registry)
                        and isinstance(check_type, NominalType)
                        and not is_protocol_type(check_type)):
                    return {name: inner}, {}, frozenset()
            # Optional[Polymorphic class] or post-`is not None`-narrowed
            # polymorphic class: isinstance(x, Subclass) narrows to Subclass.
            # Codegen emits a dynamic_cast'd reference at branch entry and
            # routes downstream reads through it (cast-and-cache).
            if (polymorphic_source_inner(effective, self.ctx.registry) is not None
                    and isinstance(check_type, NominalType)):
                return {name: check_type}, {}, frozenset()
            # Bare-protocol isinstance: narrowing to a *child* protocol
            # (e.g. Iterable[T] -> NativeIterable[T]) lets downstream codegen
            # (for-loop dispatch, `in` operator) see the refined protocol via
            # protocol_narrowings. Only narrow when the check protocol
            # inherits from the declared one -- otherwise the source's
            # interface is lost (e.g. Sequence[T] -> Hashable would drop
            # __len__ from sema's view, even though both constraints hold
            # in the C++ `if constexpr` branch).
            if (expr.isinstance_is_protocol
                    and is_protocol_type(effective) and is_protocol_type(check_type)
                    and protocol_ancestor_at(check_type, effective) is not None):
                return {name: check_type}, {}, frozenset()

        # is None / is not None on union or optional types
        match = match_is_none(expr)
        if match is not None:
            key, is_not_none = match
            effective = self._effective_type_for_key(key)
            if isinstance(effective, UnionType) and effective.has_none_member():
                non_none_type, none_type = union_none_narrow(effective)
                members = frozenset((key,))
                if is_not_none:
                    return {key: non_none_type}, {key: none_type}, members
                else:
                    return {key: none_type}, {key: non_none_type}, members
            if self._is_optional_type(effective):
                inner_type = self._optional_inner_type(effective)
                if is_not_none:
                    return {key: inner_type}, {}, frozenset()
                else:
                    return {}, {key: inner_type}, frozenset()

        # Truthiness on Optional: `if x:` / `if obj.field:` / `if (x := get()):` narrows
        if isinstance(expr, (TpyName, TpyFieldAccess, TpyNamedExpr)):
            key = expr_to_narrowing_key(expr)
            if key is not None:
                effective = self._effective_type_for_key(key)
                if self._is_optional_type(effective):
                    inner_type = self._optional_inner_type(effective)
                    return {key: inner_type}, {}, frozenset()

        # Equality narrowing on Literal types: `if mode == "rb":`
        if isinstance(expr, TpyBinOp) and expr.op in ("==", "!="):
            facts = self._literal_equality_facts(expr)
            if facts is not None:
                return (*facts, frozenset())

        return {}, {}, frozenset()

    def _literal_equality_facts(
        self, expr: TpyBinOp,
    ) -> tuple[dict[str, TpyType], dict[str, TpyType]] | None:
        """Extract narrowing facts for `x == lit` / `lit == x` on LiteralType vars."""
        key: str | None = None
        lit_val: LiteralValue | None = None
        # Try both directions: `x == "rb"` and `"rb" == x`
        for var_side, lit_side in [(expr.left, expr.right), (expr.right, expr.left)]:
            k = expr_to_narrowing_key(var_side)
            if k is None:
                continue
            lv = literal_value_from_expr(lit_side)
            if lv is not None:
                key, lit_val = k, lv
                break
        if key is None or lit_val is None:
            return None
        effective = self._effective_type_for_key(key)
        if not isinstance(effective, LiteralType):
            return None
        if lit_val not in effective.values:
            return None
        true_type = effective.narrowed((lit_val,))
        remaining = tuple(v for v in effective.values if v != lit_val)
        false_type = (effective.narrowed(remaining)
                      if remaining else effective.base_type)
        if expr.op == "==":
            return {key: true_type}, {key: false_type}
        else:
            return {key: false_type}, {key: true_type}

    def _condition_contains_call(self, expr: TpyExpr) -> bool:
        """True when the condition subtree contains any fact-invalidating
        call -- the same trigger set as the sequential call-site kill,
        minus the pure narrowing primitives (isinstance/len), which ARE
        the condition's fact source and rebind nothing. Their arguments
        still walk (a nested user call inside them kills)."""
        found = False

        def visit(node: TpyExpr) -> bool:
            nonlocal found
            if (isinstance(node, TpyMethodCall)
                    or (isinstance(node, TpyCall)
                        and node.isinstance_type is None
                        and not self.ctx.calls_builtin(node, "isinstance")
                        and not self.ctx.calls_builtin(node, "len"))
                    # A membership test calling a TPy `__contains__`, and a
                    # pull of an iteration source running TPy code, are calls
                    # no node kind shows.
                    or (isinstance(node, TpyBinOp)
                        and node.contains_call is not None
                        and not binds_runtime_symbol(
                            node.contains_call.resolved_function_info))
                    or node.pull_runs_code):
                found = True
            return not found

        walk_expr_tree(expr, visit)
        return found

    def _read_after_value(self, test: TpyExpr) -> set[str]:
        """The walrus targets `test` reads as an operand (the tested value
        itself, a comparison side, an `isinstance` argument) with no call
        in an operand evaluated after it: their facts are about the value
        the walrus stored, whatever its value's calls rebound."""
        test = peel_coerce(test)
        if isinstance(test, TpyBinOp):
            operands = [test.left, test.right]
        elif isinstance(test, TpyCall):
            operands = list(test.args)
        else:
            operands = [test]
        out: set[str] = set()
        for i, operand in enumerate(operands):
            operand = peel_coerce(operand)
            # A declaring walrus; a rebinding one is a read of its name.
            if (isinstance(operand, TpyNamedExpr) and operand.binding is None
                    and not any(
                    self._condition_contains_call(later)
                    for later in operands[i + 1:])):
                out.add(operand.target)
        return out

    def _strip_call_unstable(self, pair, condition: TpyExpr):
        """Drop a test's facts a call inside the SAME test may falsify.

        A test's operands are read before a call among them runs (`i < f()`
        reads `i`, then `f` may rebind it), so the fact the comparison
        proves may be about the old value. Any fact rooted at a
        closure-written name or a rebindable value-type global is dropped
        when a call shares the test (mirrors the call-site kill), as is one
        a closure's write through captured storage reaches.
        """
        t, f = pair
        if not t and not f:
            return pair
        func = self.ctx.func
        check_globals = self._module_has_rebindable_globals()
        paths = func.closure_mutated_paths
        written = func.closure_mutated_receivers | paths.keys()
        frame_written = genexpr_written_names(condition)
        if (not func.closure_written_names and not written
                and not check_globals and not frame_written):
            return pair
        if not frame_written and not self._condition_contains_call(condition):
            return pair
        rel = func.in_place_writes

        def reached_in(facts) -> set[str]:
            out: set[str] = set()
            for key in func.closure_mutated_receivers:
                out |= rel.affected_facts(key, facts, own=False,
                                          is_copy=self.holds_copy)
            typed = isinstance(facts, dict)
            for key, keeps in paths.items():
                # A pointer null-fact set has no type to compare `keeps`
                # with: every store may null it.
                out |= self.narrowing_kills(
                    key, facts, own=True, keeps=keeps if typed else None,
                    facts=facts if typed else None)
            return out

        reached_t = reached_in(t) if written else set()
        reached_f = reached_in(f) if written else set()

        # A walrus the test reads as an operand is read after everything its
        # value ran: the fact keyed on its target holds unless an operand
        # read after it runs code.
        read_after = self._read_after_value(condition)

        def stable(key: str, reached: set[str]) -> bool:
            if key in reached:
                return False
            root = key.split(".")[0]
            if root in read_after:
                return True
            if root in func.closure_written_names or root in frame_written:
                return False
            return not (check_globals and self.is_rebindable_global(root))

        def len_stable(v: object) -> bool:
            hi = getattr(v, "hi_len_of", None)
            return hi is None or not any(
                hi == w or rel.may_share(hi, w) for w in written)

        if isinstance(t, dict):
            return ({k: v for k, v in t.items()
                     if stable(k, reached_t) and len_stable(v)},
                    {k: v for k, v in f.items()
                     if stable(k, reached_f) and len_stable(v)})
        return ({k for k in t if stable(k, reached_t)},
                {k for k in f if stable(k, reached_f)})

    def _ptr_null_facts(
        self, expr: TpyExpr,
    ) -> tuple[set[str], set[str]]:
        match = match_is_none(expr)
        if match is not None:
            key, is_not_none = match
            if "." in key:
                declared = self._resolve_field_path_type(key)
            else:
                declared = self.declared_type_for_name(key)
            if isinstance(declared, PtrType):
                if is_not_none:
                    return {key}, set()
                else:
                    return set(), {key}

        return set(), set()

    # -- Integer range facts from conditions ----------------------------

    def condition_provably_true(
            self, condition: TpyExpr,
            ran: Callable[[TpyExpr], None]) -> bool:
        """Whether `condition` holds on entry given the value ranges proven
        so far: a `True` literal, a conjunction or disjunction of such, or
        an integer comparison the operand ranges decide (`i = 0; while
        i < 3`). A while head's answer to "does the body run at least
        once" -- what lets a body-bound name count as assigned after the
        loop without a runtime check. The operands are read in the order
        they run: `ran(operand)` applies what one may write before the
        next is read."""
        return decided_truth(self, condition, ran, ranges=True) is True

    def for_head_provably_runs(self, stmt: TpyForEach) -> bool:
        """Whether this `for` head provably runs the body at least once.

        The `for` counterpart of `condition_provably_true`, and the same
        question: may a name the body binds count as assigned after the
        loop. Every `for` head asks it here -- the enum and `async for`
        heads included, so that no arm carries an answer of its own.
        Proven for a `range` whose bounds the value ranges decide (step sign
        included), a non-empty literal at the head, a local whose only
        binding so far is a non-empty container literal, and a TPy enum
        (which always has at least one member). Anything else -- a
        parameter, a call result, an unnarrowed bound -- is taken as
        possibly empty, and nothing at all proves an async iterator yields.

        Whether the loop RUNS is the only question here: a set / dict /
        bytes literal at the head proves it like any other, even though the
        lowering cannot yet hoist a body local out of those heads
        (`BUGS.md#hoisted-local-over-set-dict-literal-head-unlowered`) and
        the read then takes that reject instead. A tuple literal has no arm
        because iterating a tuple is rejected at the head itself.
        """
        if stmt.is_async:
            return False
        if stmt.enum_iterable is not None:
            return True
        return self.source_provably_nonempty(stmt.iterable)

    def source_provably_nonempty(self, source: TpyExpr) -> bool:
        """Whether iterating `source` (a `for` head's, a comprehension
        clause's) provably yields at least once: `for_head_provably_runs`
        past the heads only a `for` statement has."""
        expr = peel_coerce(source)
        # A tuple literal has no arm HERE because iterating a tuple is
        # rejected at the head itself, so the shared predicate's answer for
        # it must not be taken.
        if not isinstance(expr, TpyTupleLiteral):
            nonempty = nonempty_container_literal(expr)
            if nonempty is not None:
                return nonempty
        if self.ctx.calls_builtin(expr, "range"):
            return self._range_call_nonempty(expr)
        if isinstance(expr, TpyName):
            return self._name_bound_to_nonempty_literal(expr.name)
        return False

    def _range_call_nonempty(self, call: TpyCall) -> bool:
        """Whether `range(...)` provably yields at least one value."""
        args = [peel_coerce(a) for a in call.args]
        if len(args) == 1:
            stop = self._range_arg_range(args[0])
            start: ValueRange | None = ValueRange.from_literal(0)
            step = 1
        elif len(args) in (2, 3):
            start = self._range_arg_range(args[0])
            stop = self._range_arg_range(args[1])
            if len(args) == 2:
                step = 1
            else:
                # A non-literal step could be either sign, so neither
                # direction of the emptiness test is decidable.
                literal_step = fixed_int_literal_value_from_expr(args[2])
                if literal_step is None or literal_step == 0:
                    return False
                step = literal_step
        else:
            return False
        if start is None or stop is None:
            return False
        if step > 0:
            return stop.compare(">", start) is True
        return stop.compare("<", start) is True

    def _range_arg_range(self, expr: TpyExpr) -> ValueRange | None:
        """Value range of a `range()` bound: a signed integer literal, or
        whatever the narrowing engine already proved about a name.

        This is a second decoder of a `range()` argument beside
        `_track_for_range_facts`, and the two do not recognize the same
        spellings (`BUGS.md#range-literal-bound-arm-unreached`).
        """
        literal = fixed_int_literal_value_from_expr(expr)
        if literal is not None:
            return ValueRange.from_literal(literal)
        return self._operand_range(expr)

    def _name_bound_to_nonempty_literal(self, name: str) -> bool:
        """Whether `name`'s only binding so far is a non-empty container
        literal -- `items = [10, 20, 30]` ahead of `for x in items`.

        Reads the write history the local-type deduction already records;
        two writes (or one that is not a literal) decide nothing. A
        mutation that empties the container between the binding and the
        loop is NOT seen, so the proof can be wrong
        (`BUGS.md#literal-bound-local-proof-ignores-mutation`).
        """
        writes = self.ctx.func.write_history.get(name)
        if not writes or len(writes) != 1:
            return False
        _, rhs, _stmt = writes[0]
        return nonempty_container_literal(peel_coerce(rhs)) is True

    def _operand_range(self, expr: TpyExpr) -> ValueRange | None:
        literal_val = self._extract_int_literal(expr)
        if literal_val is not None:
            return ValueRange.from_literal(literal_val)
        if isinstance(expr, TpyName) and self._is_integer_typed(expr):
            return self.ctx.func.value_ranges.get(expr.name)
        return None

    def comparison_truth(self, expr: TpyBinOp) -> bool | None:
        """An integer compare the operands' value ranges decide."""
        left = self._operand_range(expr.left)
        right = self._operand_range(expr.right)
        if left is None or right is None:
            return None
        return left.compare(expr.op, right)

    def leaf_facts(self, test: TpyExpr) -> tuple[GuardFacts, GuardFacts]:
        """What one test proves on its TRUE / FALSE path, read off its
        syntax after it was analyzed: an `isinstance`, a None test, a
        truthiness or literal test, a comparison. A test is what the
        condition walk (`ExpressionAnalyzer.branch_states`) does not split
        further; the facts of `a and b` are the states the walk reaches."""
        def stripped(pair: _FactPair) -> _FactPair:
            return self._strip_call_unstable(pair, test)
        t_types, f_types, members = self._isinstance_facts(test)
        t_types, f_types = stripped((t_types, f_types))
        t_ptrs, f_ptrs = stripped(self._ptr_null_facts(test))
        t_ranges, f_ranges = stripped(self._range_facts(test))
        return (GuardFacts(t_types, frozenset(t_ptrs), t_ranges, members),
                GuardFacts(f_types, frozenset(f_ptrs), f_ranges, members))

    def _range_facts(
        self, expr: TpyExpr,
    ) -> tuple[dict[str, ValueRange], dict[str, ValueRange]]:
        if isinstance(expr, TpyBinOp):
            return self._comparison_range_facts(expr)
        return {}, {}

    def _is_integer_typed(self, expr: TpyExpr) -> bool:
        """Check if an expression has an integer type (fixed-width or BigInt)."""
        typ = self.ctx.get_expr_type(expr)
        if typ is None:
            return False
        return is_any_int_type(typ)

    def _comparison_range_facts(
        self, expr: TpyBinOp,
    ) -> tuple[dict[str, ValueRange], dict[str, ValueRange]]:
        """Extract range facts from a single comparison (==, !=, <, <=, >, >=)."""
        op = expr.op
        if op not in ("==", "!=", "<", "<=", ">", ">="):
            return {}, {}

        left, right = expr.left, expr.right

        # Normalize: put the variable name on the left side
        name: str | None = None
        other: TpyExpr | None = None

        if isinstance(left, TpyName) and self._is_integer_typed(left):
            name = left.name
            other = right
        elif isinstance(right, TpyName) and self._is_integer_typed(right):
            name = right.name
            other = left
            # Flip the operator: x < 5 becomes 5 > x
            op = {"<": ">", "<=": ">=", ">": "<", ">=": "<=",
                  "==": "==", "!=": "!="}[op]

        if name is None or other is None:
            return {}, {}

        # Determine what 'other' is: literal, len() call, or unknown
        literal_val = self._extract_int_literal(other)
        len_of = self._extract_len_of(other)

        existing = self.ctx.func.value_ranges.get(name, ValueRange())

        if op == "!=":
            if literal_val == 0:
                return {name: existing.with_non_zero()}, {}
            return {}, {}

        if op == "==":
            if literal_val is not None:
                false_facts: dict[str, ValueRange] = {}
                if literal_val == 0:
                    false_facts = {name: existing.with_non_zero()}
                return {name: ValueRange.from_literal(literal_val)}, false_facts
            return {}, {}

        if op == ">":
            if literal_val is not None:
                nz = literal_val >= 0
                r = existing.with_lo(literal_val + 1)
                if nz:
                    r = r.with_non_zero()
                return {name: r}, {name: existing.with_hi(literal_val)}
            return {}, {}

        if op == ">=":
            if literal_val is not None:
                nz = literal_val > 0
                r = existing.with_lo(literal_val)
                if nz:
                    r = r.with_non_zero()
                return {name: r}, {name: existing.with_hi(literal_val - 1)}
            return {}, {}

        if op == "<":
            if literal_val is not None:
                return (
                    {name: existing.with_hi(literal_val - 1)},
                    {name: existing.with_lo(literal_val)},
                )
            if len_of is not None:
                return (
                    {name: existing.with_hi_len_of(len_of)},
                    {},
                )
            return {}, {}

        if op == "<=":
            if literal_val is not None:
                return (
                    {name: existing.with_hi(literal_val)},
                    {name: existing.with_lo(literal_val + 1)},
                )
            return {}, {}

        return {}, {}

    def _extract_int_literal(self, expr: TpyExpr) -> int | None:
        """Extract a concrete integer value from an expression."""
        if isinstance(expr, TpyIntLiteral):
            return expr.value
        return None

    def _extract_len_of(self, expr: TpyExpr) -> str | None:
        """Extract container name from len(container) call."""
        if (self.ctx.calls_builtin(expr, "len")
                and len(expr.args) == 1 and isinstance(expr.args[0], TpyName)):
            return expr.args[0].name
        return None

    # -- Truthiness warnings -------------------------------------------

    def _truthy_operand_type(self, operand: TpyExpr) -> TpyType | None:
        """The type a truthiness operand is tested at.

        A narrowable STORAGE spelling -- a name, a field path -- is asked at
        its DECLARED type: the operand may already be narrowed here, and what
        the warning is about is what the declaration admits. Nothing else has
        a declaration to ask, so its analysed expression type is the answer.
        """
        key = expr_to_narrowing_key(operand)
        if key is not None:
            return (self._resolve_field_path_type(key) if "." in key
                    else self.declared_type_for_name(key))
        return self.ctx.expr_types.get(operand)

    def condition_truthy_value_optional_names(self, condition: TpyExpr) -> set[str]:
        """Get value-optionals used via truthiness in a condition."""
        result: set[str] = set()
        for operand in truthy_operands(condition):
            declared = self._truthy_operand_type(operand)
            inner = unwrap_readonly(declared) if declared else None
            if not (isinstance(inner, OptionalType)
                    and inner.inner.is_value_type()):
                continue
            payload = inner.inner
            # A char (a one-character str) and a plain Enum member are always
            # true: the test excludes None only.
            if is_char_type(payload) or (is_enum_type(payload)
                                         and not is_int_enum_type(payload)):
                continue
            name = storage_spelling(operand)
            if name is not None:
                result.add(name)
        return result

    def warn_truthy_value_optionals(self, condition: TpyExpr) -> None:
        """Warn when truthiness narrows optional value-typed variables."""
        names = self.condition_truthy_value_optional_names(condition)
        for name in sorted(names):
            self.ctx.warning(
                f"{OPTIONAL_VALUE_TRUTHINESS_WARNING} (variable '{name}')",
                condition,
            )

    # -- Fact invalidation on writes/calls -----------------------------

    def update_after_write(
        self,
        name: str,
        target_type: TpyType,
        rhs_type: TpyType | None = None,
        rhs_expr: TpyExpr | None = None,
    ) -> None:
        """Update flow facts after assigning/writing a variable."""
        self.ctx.func.narrowed_types.pop(name, None)
        # Invalidate field narrowing facts rooted at this variable
        self._invalidate_field_facts(name)
        # Invalidate integer range facts for this variable
        self.ctx.func.value_ranges.pop(name, None)
        # Invalidate symbolic bounds referencing this variable's length
        self._invalidate_len_ranges(name)
        # Set range fact for integer literal assignments (e.g. i = 0, i: int32 = 0).
        # Unwrap one level of TpyCoerce (typed annotations wrap the literal in a coerce node).
        rhs_inner = rhs_expr.expr if isinstance(rhs_expr, TpyCoerce) else rhs_expr
        if isinstance(rhs_inner, TpyIntLiteral):
            self.ctx.func.value_ranges[name] = ValueRange.from_literal(rhs_inner.value)
        # For Optional targets, re-narrow if RHS is provably non-None
        if not self._is_optional_type(target_type):
            return
        if rhs_type is None:
            return
        # Peel readonly/own/ref wrappers on the RHS to mirror the LHS unwrap
        # above -- a readonly Optional field read produces an Optional under
        # a wrapper, and that's still possibly-None.
        if self._may_be_none(rhs_type) or isinstance(rhs_expr, TpyNoneLiteral):
            return
        self.ctx.func.narrowed_types[name] = self._optional_inner_type(target_type)

    def forget(self, name: str) -> None:
        """Drop every flow fact about `name`, as a write of an unknown value
        into it does."""
        func = self.ctx.func
        func.narrowed_types.pop(name, None)
        self._invalidate_field_facts(name)
        func.non_null_ptr_vars.discard(name)
        func.value_ranges.pop(name, None)
        self._invalidate_len_ranges(name)

    def holds_copy(self, name: str) -> bool:
        """Whether `name` is a local or parameter of a value type, holding
        its own copy of what it was bound from. A name with no type yet
        answers False: it may be an alias."""
        scope = self.ctx.func.current_scope
        return scope is not None and binds_value_copy(scope.bound_type(name))

    def store_keeps(self, target_type: TpyType | None,
                    rhs_type: TpyType | None,
                    rhs_expr: TpyExpr | None) -> TpyType | None:
        """The slot's non-None type when storing `rhs_expr` into a slot of
        `target_type` cannot write None; None when it may, or when either
        type is unknown."""
        if target_type is None or rhs_type is None:
            return None
        if not isinstance(unwrap_readonly(target_type), OptionalType):
            return None
        if isinstance(rhs_expr, TpyNoneLiteral) or self._may_be_none(rhs_type):
            return None
        return self._optional_inner_type(target_type)

    def stores_keep(self, stores: Iterable[TpyAssign | None]) -> TpyType | None:
        """`store_keeps` over every store to one slot (None: a `del` or an
        augmented store): the type all of them keep, else None. A store
        not analysed yet has no expression types, so it yields None
        (counts as possibly None)."""
        keeps = None
        for s in stores:
            k = (None if s is None else self.store_keeps(
                self.ctx.get_expr_type(s.target),
                self.ctx.get_expr_type(peel_coerce(s.value)), s.value))
            if k is None or (keeps is not None and k != keeps):
                return None
            keeps = k
        return keeps

    def may_run_setter(self, store: SetterStore, rebound: Set[str],
                       head: tuple[str, TpyType] | None = None) -> bool:
        """Whether `store` runs a property setter. A loop is entered before
        its body is analyzed: there a class counts when it has a setter of
        that name and is the receiver's class, or a subclass the receiver
        may be narrowed to. A receiver of no known class may be of any class
        the module can name. `rebound`: the names the code that may run the
        store binds; `head`: `FactKills.head`."""
        target = store.target
        if self.ctx.get_expr_type(target) is not None:
            return target.resolved_property is not None
        seen = require_current_compiler().store_classes_seen_by(
            self.ctx.cpp_module_name)
        classes = seen.setters.get(target.field)
        if classes is None:
            return False
        receiver = self._store_receiver_type(store, rebound, head)
        return receiver is None or self._may_have_setter(
            receiver, target.field, classes, seen.derefs)

    def _may_have_setter(self, receiver: TpyType, name: str,
                         classes: list[NominalType],
                         derefs: list[NominalType]) -> bool:
        """Whether a store to `name` through a `receiver` may land on one of
        `classes`, at any class the lookup of the field passes: a union's
        members, what a `Ptr` or another `__deref__` reaches, that of a
        subclass the receiver may be narrowed to (one of `derefs`)
        included."""
        registry = self.ctx.registry
        todo = [receiver]
        seen: set[TpyType] = set()
        while todo:
            t = peel_slot(todo.pop())
            if t in seen:
                continue
            seen.add(t)
            if isinstance(t, OptionalType):
                todo.append(t.inner)
                continue
            if isinstance(t, UnionType):
                todo += t.members
                continue
            record = registry.receiver_record(t)
            if record is None:
                return True
            owner = record_owner(record)
            if owner in classes:
                return True
            if polymorphic_source_inner(t, registry) is not None:
                # An `isinstance` narrows no other receiver.
                if any(registry.is_subclass_of(c, owner) for c in classes):
                    return True
                todo += [d for d in derefs if registry.is_subclass_of(d, owner)]
            target = self.type_ops.get_deref_target_type(t)
            if target is not None and self.protocols.lookup_record_field(
                    record, name) is None:
                todo.append(target)
        return False

    def _store_receiver_type(self, store: SetterStore, rebound: Set[str],
                             head: tuple[str, TpyType] | None
                             ) -> TpyType | None:
        """The type `store`'s receiver has wherever it runs, None when
        unknown. A name that is not in `rebound` holds the object it holds
        here, which can only be narrowed further. One that is may have a type
        of its own at that binding. A nested def's own name is read in that
        def: a parameter there has a type."""
        obj = as_name_read(store.target.obj)
        root = path_root(obj, MEMBER_PATH)
        if root is None:
            return None
        if store.closure is not None:
            func = store.closure.func
            param = dict(func.params).get(root)
            if param is None or root in self.ctx.bound_names(func.body):
                return None
            return self._store_path_type(
                obj, self.type_ops.resolve_type(param))
        func = self.ctx.func
        if root in rebound:
            return None
        if head is not None and root == head[0]:
            return self._store_path_type(obj, head[1])
        if (isinstance(obj, TpyName)
                # The setter itself may rebind these.
                and root not in func.closure_written_names
                and not self.is_rebindable_global(root)):
            narrowed = func.narrowed_types.get(root)
            if narrowed is not None:
                return narrowed
        return self._store_path_type(obj)

    def _store_path_type(self, obj: TpyExpr, root: TpyType | None = None
                         ) -> TpyType | None:
        """`declared_type_for_expr` of a path a store not analyzed yet goes
        through; None when an `isinstance` before the store may narrow an
        object on the way, to a subclass that declares the next field anew."""
        owner = obj
        while isinstance(owner, (TpyFieldAccess, TpySubscript)):
            owner = as_name_read(owner.obj)
            typ = self.declared_type_for_expr(owner, root)
            if typ is None or polymorphic_source_inner(
                    peel_slot(typ), self.ctx.registry) is not None:
                return None
        return self.declared_type_for_expr(obj, root)

    def narrowing_kills(self, key: str, keys: Iterable[str], *, own: bool,
                        keeps: TpyType | None = None,
                        facts: Mapping[str, TpyType] | None = None
                        ) -> set[str]:
        """The narrowing facts among `keys` a write at `key` falsifies under
        every spelling of it (`InPlaceWrites.affected_facts`). A store that
        cannot write None (`keeps`: the slot's non-None type) leaves a fact
        on the slot saying exactly that, and kills what lay beneath it.
        `facts` types the keys (default: the live narrowed types)."""
        rel = self.ctx.func.in_place_writes
        hit = rel.affected_facts(key, keys, own=own, is_copy=self.holds_copy)
        if keeps is None or not hit:
            return hit
        beneath = rel.affected_facts(key, hit, own=False,
                                     is_copy=self.holds_copy)
        narrowed = self.ctx.func.narrowed_types if facts is None else facts
        return {k for k in hit if k in beneath or narrowed.get(k) != keeps}

    def _kill_written(self, key: str, *, own: bool,
                      keeps: TpyType | None = None) -> None:
        """Drop the field facts a write at `key` (a name or a field path)
        reaches (`narrowing_kills`)."""
        func = self.ctx.func
        rel = func.in_place_writes
        for k in self.narrowing_kills(key, list(func.narrowed_types),
                                      own=own, keeps=keeps):
            del func.narrowed_types[k]
        # A deref earlier in the same statement (`o.p = q if o.p.x else o.p`
        # reads `o.p`) queues its fact for the statement's end, past this
        # write.
        for facts in (func.non_null_ptr_vars, func.pending_non_null_ptr_vars):
            for k in rel.affected_facts(key, facts, own=own,
                                        is_copy=self.holds_copy):
                facts.discard(k)

    def _invalidate_field_facts(self, name: str) -> None:
        """Remove the field facts beneath the object `name` (a name or a
        field path) holds, under every spelling of that object."""
        self._kill_written(name, own=False)

    def invalidate_for_code_run(
            self, call: TpyCall | TpyMethodCall | None = None) -> None:
        """Kill what running TPy code may falsify: the fields of what `call`
        hands the callee (its receiver and arguments), then what any call
        may rebind. An iteration step that runs TPy code passes no call."""
        if isinstance(call, TpyMethodCall):
            self.invalidate_field_facts_for_method_call(call)
        elif call is not None:
            self.invalidate_field_facts_for_call(call)
        self.invalidate_closure_written_facts()

    def invalidate_closure_written_facts(self) -> None:
        """Kill facts a call may falsify: closure-rebindable names and
        value-type module globals.

        Called at every call site: sema cannot know which call invokes a
        closure (directly, via a local binding, or through another callee),
        so any call may run `nonlocal x; x = ...` and falsify x's facts.
        The same holds for value-type module globals -- any callee may run
        `global g; g = ...`. Non-value globals are exempt: reassigning one
        from a function is rejected outright, so their facts cannot go
        stale across a call.
        """
        stale = set(self.ctx.func.closure_written_names)
        func = self.ctx.func
        # Roots-scan only when the module can have a rebindable global at
        # all and any facts exist -- keeps the per-call cost at the old
        # O(closure_written_names) for the common case.
        if (self._module_has_rebindable_globals()
                and (func.narrowed_types or func.non_null_ptr_vars
                     or func.value_ranges)):
            roots = {k.split(".")[0] for k in func.narrowed_types}
            roots.update(func.non_null_ptr_vars)
            roots.update(func.value_ranges)
            for name in roots - stale:
                if self.is_rebindable_global(name):
                    stale.add(name)
        for name in stale:
            self.forget(name)
        if func.closure_mutated_receivers or func.closure_mutated_paths:
            self._invalidate_closure_writes()

    def _invalidate_closure_writes(self) -> None:
        """Kill the facts a closure's writes through captured storage may
        falsify: beneath a receiver (its own narrowing stays, a call cannot
        rebind it), and at and beneath a stored path as its stores do (all
        of them keeping the slot non-None: beneath only), under every
        spelling the may-hold relation gives."""
        func = self.ctx.func
        rel = func.in_place_writes
        for key, own, keeps in chain(
                ((r, False, None) for r in func.closure_mutated_receivers),
                ((p, True, k) for p, k in func.closure_mutated_paths.items())):
            self._kill_written(key, own=own, keeps=keeps)
            for k in rel.affected_facts(key, func.value_ranges, own=own,
                                        is_copy=self.holds_copy):
                del func.value_ranges[k]
            self._invalidate_len_ranges(key)

    def invalidate_suspension_facts(self) -> None:
        """Kill facts a suspension may falsify: while a resumable frame is
        suspended (yield / await / the awaits inside `async for` and
        `async with`), arbitrary caller code runs before resume, so any
        storage reachable from outside the frame can be mutated.

        Plain-name facts survive -- params and locals are frame-private
        bindings (a pointer value or value copy the caller cannot rebind)
        -- except the closure/rebindable-global set, which the call-site
        kill already models; reuse it. Everything rooted in shared storage
        dies: field-path facts (the caller may hold the object) and
        len-symbolic ranges (the container may shrink, and a stale
        bound elides a needed bounds check).
        """
        self.invalidate_closure_written_facts()
        func = self.ctx.func
        here = func.current_function
        if isinstance(here, TpyFunction) and here.is_genexpr:
            # A generator expression's captures are no frame-private
            # bindings: each is the enclosing variable, which the code that
            # runs while the frame is suspended may rebind.
            for name in here.capture_params:
                self.forget(name)
        for k in [k for k in func.narrowed_types if "." in k]:
            del func.narrowed_types[k]
        for k in [k for k in func.non_null_ptr_vars if "." in k]:
            func.non_null_ptr_vars.discard(k)
        for k in [k for k, v in func.value_ranges.items()
                  if "." in k or v.hi_len_of is not None]:
            del func.value_ranges[k]

    def _module_has_rebindable_globals(self) -> bool:
        """True when the module namespace has any value-type VARIABLE
        binding -- the precondition for any per-name rebindable check to
        succeed. Cached per namespace so the per-call kill can skip its
        roots-scan in modules without such globals."""
        gns = self.ctx.global_ns
        if gns is None:
            return False
        cached = self._rebindable_globals_cache
        if cached is not None and cached[0] is gns:
            return cached[1]
        has = any(
            b.kind == BindingKind.VARIABLE and b.type is not None
            and unwrap_ref_type(b.type).is_value_type()
            for b in gns.all_bindings().values())
        self._rebindable_globals_cache = (gns, has)
        return has

    def is_rebindable_global(self, name: str) -> bool:
        """True for a module global a callee could rebind via `global g`:
        a VARIABLE binding of value type in the module namespace that `name`
        reads here (`SemanticContext.reads_module_slot`: no parameter or
        local shadows it). In the module's own statements only a global some
        function rebinds counts: nothing else runs code that rebinds it."""
        gns = self.ctx.global_ns
        if gns is None or not self.ctx.reads_module_slot(name):
            return False
        binding = gns.lookup_local(name)
        if binding is None or binding.kind != BindingKind.VARIABLE:
            return False
        if self.ctx.is_top_level and name not in self.ctx.rebound_globals:
            return False
        t = unwrap_ref_type(binding.type) if binding.type else None
        return t is not None and t.is_value_type()

    def invalidate_for_field_write(self, target: TpyExpr,
                                   target_type: TpyType | None,
                                   rhs_type: TpyType | None,
                                   rhs_expr: TpyExpr) -> None:
        """Invalidate the facts a store to the field `target` falsifies,
        under every spelling of the slot: what lay beneath it, and its own
        facts except, when the stored value cannot be None, those saying
        only that. A store never creates a fact the slot did not have; a
        stronger one at the written key weakens to non-None."""
        full_key = expr_to_narrowing_key(target)
        if full_key is None or "." not in full_key:
            return
        held = self.ctx.func.narrowed_types.get(full_key)
        keeps = self.store_keeps(target_type, rhs_type, rhs_expr)
        self._kill_written(full_key, own=True, keeps=keeps)
        if keeps is not None and held is not None and not self._may_be_none(held):
            self.ctx.func.narrowed_types[full_key] = keeps

    @staticmethod
    def _may_be_none(typ: TpyType) -> bool:
        # Every wrapper, in any nesting (`Own[readonly[X | None]]`).
        t = unwrap_qualifiers(typ)
        while (u := unwrap_qualifiers(t)) is not t:
            t = u
        return (isinstance(t, (NoneType, OptionalType))
                or (isinstance(t, UnionType) and t.has_none_member()))

    def _invalidate_len_ranges(self, name: str) -> None:
        """Remove range facts whose symbolic bound references the length of
        an object `name` (a name or a field path) may share."""
        rel = self.ctx.func.in_place_writes
        stale = [k for k, v in self.ctx.func.value_ranges.items()
                 if v.hi_len_of is not None
                 and (v.hi_len_of == name or rel.may_share(v.hi_len_of, name))]
        for k in stale:
            del self.ctx.func.value_ranges[k]

    def invalidate_field_facts_for_call(self, call: TpyCall | TpyMethodCall) -> None:
        """Invalidate field facts for arguments passed by mutable reference.

        When a non-value-type object is passed to a function, the callee receives
        a mutable reference and may modify any field, so field narrowing facts
        for that object are no longer reliable. Every object an argument may
        evaluate to counts (`clear(a if c else b)`, `clear(a.inner)`).
        """
        args = list(call.args) + list((getattr(call, 'kwargs', None) or {}).values())
        for arg in args:
            for key, leaf in object_leaves(arg):
                arg_type = self.ctx.get_expr_type(leaf)
                if arg_type is None:
                    continue
                inner = unwrap_readonly(arg_type)
                if inner.is_value_type():
                    continue
                self._invalidate_field_facts(key)
                self._invalidate_len_ranges(key)

    def invalidate_field_facts_for_method_call(self, call: TpyMethodCall) -> None:
        """Invalidate field narrowing facts after a method call.

        The receiver object is passed as mutable self, so any field could be mutated.
        Also invalidates symbolic len-based range facts for the receiver (the method
        may change the container's length, e.g. pop/clear/insert).
        Also invalidates for any non-value-type arguments.
        """
        if not call.is_static_call:
            for key, _ in object_leaves(call.obj):
                self._invalidate_field_facts(key)
                self._invalidate_len_ranges(key)
        self.invalidate_field_facts_for_call(call)


# -- Module-level helpers for range fact dict operations ------------------

def genexpr_written_names(expr: TpyExpr) -> set[str]:
    """The enclosing variables the generator expressions created in `expr`
    write (`TpyFunction.genexpr_nonlocals` / `genexpr_globals`)."""
    out: set[str] = set()

    def visit(node: TpyExpr) -> bool:
        if isinstance(node, TpyGeneratorExpression) and node.frame_func is not None:
            out.update(node.frame_func.genexpr_nonlocals)
            out.update(node.frame_func.genexpr_globals)
        return True

    walk_expr_tree(expr, visit)
    return out
