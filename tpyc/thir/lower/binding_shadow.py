"""The binding table's shadow checks: with a collector on
`bindings.SHADOW_SINK`, a name read and `binding_of`'s record are compared
against what the lowering knows of the name apart from the table -- the
walk's `declared`, the closure locals, the read's own type, the parameter
list and the prescan -- and each first declaration's form from sema's
facts (`bindings.local_form`) against its ladder record's. They decide
nothing and raise nothing: a lowering run with the sink set emits the same
C++ as one without.
"""

from __future__ import annotations

from ...typesys import (OptionalType, TpyType, UnionType, unwrap_readonly, peel_slot,
                        unwrap_send_sync)
from ..source import BindingConstruct as BC
from ..source import BindingForm as F
from ..source import BindingRepr
from . import bindings
from .bindings import (FORM_SITES, BindingTable, _qualname, loc_of,
                       project_held, read_type, shadow_emit)
from .context import _LowerCtx
from .predicates import _resolved_bytes_value, _resolved_str_value


# Where a first declaration's or a walrus first binding's name lives, by
# the (form, construct) the planner's declaration ladder records: several
# constructs are ONE form whose source a conversion reaches differently
# (an address taken, an Optional lifted, a fresh value materialized into
# a slot). The `LocalBinding` the borrow-local rows come from is noted
# where it is not the construct's own name. `bindings.local_form`
# computes the same form from sema's facts; `check_records` compares the
# two.
FORM_OF_CONSTRUCT: dict[tuple[F, 'BC | None'], F] = {
    # The type's own C++ (a value local), or no form (the site refuses).
    (F.NONE, None): F.NONE,
    (F.VALUE, None): F.VALUE,
    (F.VALUE_OPT, None): F.VALUE_OPT,
    (F.OWNED_SLOT, None): F.OWNED_SLOT,
    (F.BORROW_TUPLE, None): F.BORROW_TUPLE,
    # The object itself.
    (F.VALUE, BC.NO_INIT_VALUE): F.VALUE,
    (F.VALUE, BC.ER_BIND): F.VALUE,
    (F.VALUE, BC.DYN_OWN_ERASED): F.VALUE,
    (F.VALUE, BC.COMPREHENSION): F.VALUE,
    (F.VALUE, BC.TPARAM_CALL): F.VALUE,
    (F.VALUE, BC.ITERATOR_OBJECT): F.VALUE,
    (F.VALUE, BC.TUPLE_LITERAL_WIDE): F.VALUE,
    (F.VALUE, BC.OWNED): F.VALUE,
    # `T&` (LocalBinding.REF_ALIAS).
    (F.REFERENCE, BC.REF_ALIAS): F.REFERENCE,
    # `T*`: an lvalue's address (LocalBinding.POINTER), a fresh value's
    # slot (REBIND_SLOT, RECORD_SLOT, RECORD_HOISTED_SLOT, CONTAINER_SLOT;
    # LocalBinding.OPT_PTR_SLOT's OPT_PTR and OPT_STORAGE_CALL), a lifted
    # storage Optional or a lent `T*` (LocalBinding.OPTIONAL_TO_PTR), null
    # (NO_INIT_OPT_PTR), an error-return unwrap, an open result's slot.
    (F.POINTER, BC.NO_INIT_OPT_PTR): F.POINTER,
    (F.POINTER, BC.ER_ALIAS): F.POINTER,
    (F.POINTER, BC.ER_BIND): F.POINTER,
    (F.POINTER, BC.RECORD_SLOT): F.POINTER,
    (F.POINTER, BC.RECORD_HOISTED_SLOT): F.POINTER,
    (F.POINTER, BC.CONTAINER_SLOT): F.POINTER,
    (F.POINTER, BC.POINTER): F.POINTER,
    (F.POINTER, BC.REBIND_SLOT): F.POINTER,
    (F.POINTER, BC.OPTIONAL_TO_PTR): F.POINTER,
    (F.POINTER, BC.OPT_STORAGE_CALL): F.POINTER,
    (F.POINTER, BC.OPT_PTR): F.POINTER,
    (F.POINTER, BC.OPEN_RESULT): F.POINTER,
    # `::tpy::Union<A*, B*>`: a borrow-form source copied, a storage union
    # lifted, a fresh union materialized into a slot.
    (F.POINTER_UNION, BC.PTR_VARIANT): F.POINTER_UNION,
    (F.POINTER_UNION, BC.PTR_VARIANT_SLOT): F.POINTER_UNION,
    # A value-repr Optional.
    (F.VALUE_OPT, BC.OPTVIEW_SHIM): F.VALUE_OPT,
    (F.VALUE_OPT, BC.OPT_RECORD_CALL): F.VALUE_OPT,
    (F.VALUE_OPT, BC.VALUE_OPT): F.VALUE_OPT,
    (F.VALUE_OPT, BC.OPT_VALUE_RECORD): F.VALUE_OPT,
    # An owned `std::optional<T>` slot.
    (F.OWNED_SLOT, BC.CLOSED_FRAME): F.OWNED_SLOT,
    # A tuple in storage form: aliased, an owning call's result, a
    # literal's layout, Own elements.
    (F.STORAGE_TUPLE, BC.OWN_ELEM_TUPLE): F.STORAGE_TUPLE,
    (F.STORAGE_TUPLE, BC.STORAGE_TUPLE_ALIAS): F.STORAGE_TUPLE,
    (F.STORAGE_TUPLE, BC.STORAGE_TUPLE_CHAIN): F.STORAGE_TUPLE,
    (F.STORAGE_TUPLE, BC.STORAGE_CALL_TUPLE): F.STORAGE_TUPLE,
    (F.STORAGE_TUPLE, BC.TUPLE_LITERAL_WIDE): F.STORAGE_TUPLE,
    (F.STORAGE_TUPLE, BC.TUPLE_LITERAL_RECORD): F.STORAGE_TUPLE,
    # `std::tuple<.., T*>`: rebound over owning slots, a copy or alias of
    # a borrow tuple, a REF-capture literal.
    (F.BORROW_TUPLE, BC.BTUPLE_REBOUND): F.BORROW_TUPLE,
    (F.BORROW_TUPLE, BC.BTUPLE_ALIAS): F.BORROW_TUPLE,
    (F.BORROW_TUPLE, BC.BTUPLE_REF_ALIAS): F.BORROW_TUPLE,
    (F.BORROW_TUPLE, BC.BTUPLE_INLINE_ARMS): F.BORROW_TUPLE,
    (F.BORROW_TUPLE, BC.BTUPLE_LITERAL): F.BORROW_TUPLE,
    (F.OPT_BORROW_TUPLE, BC.OPT_BTUPLE): F.OPT_BORROW_TUPLE,
    # A `@dynamic` local behind its base pointer, or its coroutine frame.
    (F.DYN, BC.DYN): F.DYN,
    (F.DYN, BC.CORO_FRAME_LOCAL): F.DYN,
}


def mapped_form(rec: BindingRepr) -> 'F | None':
    """`FORM_OF_CONSTRUCT` of a record; None for a pair it lacks. Four
    records name their form beside `form`: a declaration with no form of
    its own is the object (VALUE; at a walrus NONE refuses), a
    try-hoist slot of a value-repr Optional holds it (`value_opt`), a
    second name for an owning element parameter is a forwarding
    reference (`owning_alias`), and a rebound walrus's owned slot is read
    through the pointer aiming at it (`reads_as_pointer`)."""
    form = FORM_OF_CONSTRUCT.get((rec.form, rec.construct))
    if form is F.NONE and rec.site_kind == "decl":
        return F.VALUE
    if form is F.VALUE and rec.value_opt is not None:
        return F.VALUE_OPT
    if form is F.VALUE and rec.owning_alias:
        return F.REFERENCE
    if form is F.OWNED_SLOT and rec.reads_as_pointer:
        return F.POINTER
    return form


def check_records(lc: _LowerCtx, table: BindingTable) -> None:
    """A body's records as `bindings.install` plans them: each first
    declaration's and walrus's form fact against its ladder record, each
    pointer record's `fresh_only` against its ownership."""
    for rec in table.records():
        # A lambda's parameter is a parameter: it owns nothing it is handed.
        if rec.reads_as_pointer and rec.site_kind not in (
                "param", "lambda", "receiver", "global", "module_global",
                "const"):
            _check_fresh_only(lc, rec)
        if rec.site_kind in FORM_SITES and not rec.refinements:
            _check_form(lc, rec)


def _check_fresh_only(lc: _LowerCtx, rec: BindingRepr) -> None:
    """`fresh_only` (read at `del`) against what the planner resolved the
    binding owns at its site (`fact_owns`) and the slot verdict
    (`rebind_slot`)."""
    sink = bindings.SHADOW_SINK
    sink.append((f"_stat:fresh_only={rec.fresh_only}:own={rec.fact_owns}"
                 f":rebind_slot={rec.rebind_slot}", "", "", "", ""))
    if rec.fact_owns is not None and rec.fresh_only != rec.fact_owns:
        shadow_emit(lc, f"fresh_only:{rec.fresh_only}:own={rec.fact_owns}:"
                        f"{rec.label}", rec.name, loc_of(rec.site))


def _check_form(lc: _LowerCtx, rec: BindingRepr) -> None:
    """The form fact (`fact_form`) against the form the ladder record maps
    to (`mapped_form`)."""
    sink = bindings.SHADOW_SINK
    sink.append(("_stat:forms", "", "", "", ""))
    have = mapped_form(rec)
    loc = loc_of(rec.site)
    if have is None:
        sink.append((f"form_unmapped:{rec.label}", _qualname(lc), rec.name,
                     loc, ""))
    elif have is not rec.fact_form:
        fact = rec.fact_form.value if rec.fact_form is not None else "?"
        sink.append((f"form:{rec.label}->{fact}", _qualname(lc), rec.name,
                     loc, f"type={rec.type} owns={rec.owns} "
                          f"rebind_slot={rec.rebind_slot}"))
    else:
        sink.append(("_stat:forms_agree", "", "", "", ""))


def check_read(e, node, lc, declared) -> None:
    """A named THIRName read: the record's scope against `declared` and the
    closure locals, and the record's held under its declared type against
    the read's."""
    sink = bindings.SHADOW_SINK
    if sink is None:
        return
    name = node.name
    key, _scope = lc.cursor
    loc = loc_of(e)
    sink.append(("_stat:reads", "", "", "", ""))
    rec = lc.lookup_binding(name)
    if rec is None:
        if name in declared:
            shadow_emit(lc, "unplanned", name, loc, type(key).__name__)
        return
    if not rec.nested_def and name not in declared and node.cpp is None:
        shadow_emit(lc, "wrong_scope:record_not_declared", name, loc,
                    rec.label)
    pn = lc.prescan.param_names
    if node.cpp is not None:
        return
    an = lc.analyzer
    ov = lc.prescan.owned_viewfam_params
    # A narrowed read is held as its occurrence's type, a per-read fact the
    # record does not carry; any other read is held as the record says.
    narrowed = narrowed_read(rec.type, node.result_type)
    if _view_axis_split(rec.type, node.result_type, an):
        # The view / owned axis follows the read's type: a str / bytes
        # record whose declaration resolved the other way
        # (BUGS.md#str-rebind-after-block-local-owns) is counted, not a
        # disagreement.
        sink.append(("_stat:view_axis_split", "", "", "", ""))
        narrowed = True
    if narrowed:
        return
    for deref, label in ((False, "whole"), (True, "unwrapped")):
        mine = project_held(rec, node.result_type, deref, an, pn, ov)
        static = project_held(rec, read_type(rec.type), deref, an, pn, ov)
        if static is not mine:
            shadow_emit(lc, f"held_type:{label}:{mine.name}/{static.name}",
                        name, loc, rec.label)


def check_binding(e, rec, lc, declared) -> None:
    """`binding_of`'s record against what the parameter list and the
    prescan say of the name: the fields a conversion reads off
    `Source.binding`."""
    if bindings.SHADOW_SINK is None:
        return
    name = e.name
    loc = loc_of(e)
    param_t = next((t for n, t in lc.params if n == name), None)
    if param_t is not None and not isinstance(param_t, TpyType):
        param_t = None
    want = {"param_type": param_t,
            "is_param": name in lc.prescan.param_names}
    # The prescan names the pointer-slot GLOBALS; a local record that
    # shadows one (a comprehension variable in module init) is none.
    if rec.site_kind in ("global", "module_global"):
        want["global_slot"] = name in lc.prescan.global_slots
    for fld, v in want.items():
        have = getattr(rec, fld)
        same = (have == v) if fld == "param_type" \
            else bool(have) == bool(v)
        if not same:
            shadow_emit(lc, f"binding:{fld}", name, loc,
                        f"expected={v}:{type(v).__name__} "
                        f"actual={have}:{type(have).__name__} row={rec.label}")


def _view_axis_split(binding_type: TpyType | None,
                     read_t: TpyType | None, analyzer) -> bool:
    """A str / bytes binding whose declared type and read type resolve to
    different sides of the view / owned split."""
    for resolve in (_resolved_str_value, _resolved_bytes_value):
        b = resolve(read_type(binding_type), analyzer)
        r = resolve(read_t, analyzer)
        if b is not None and r is not None:
            return b != r
    return False


def narrowed_read(binding_type: TpyType | None,
                  read_t: TpyType | None) -> bool:
    """Whether a read of a binding of `binding_type`, at its occurrence's
    type `read_t` (sema's), is narrowed out of the Optional or union the
    binding holds."""
    if binding_type is None or read_t is None:
        return False
    b = unwrap_readonly(unwrap_send_sync(binding_type))
    r = unwrap_readonly(unwrap_send_sync(read_t))
    return b != r and isinstance(b, (OptionalType, UnionType))


def narrowed_from_optional(binding_type: TpyType | None,
                           read_t: TpyType | None) -> bool:
    """`narrowed_read` to the payload of an Optional binding: the read is
    no Optional at all, however it is held (`Own`, readonly)."""
    return (narrowed_read(binding_type, read_t)
            and isinstance(unwrap_readonly(unwrap_send_sync(binding_type)),
                           OptionalType)
            and not isinstance(peel_slot(read_t), OptionalType))


__all__ = ["check_read", "check_binding", "check_fresh", "check_records",
           "narrowed_read", "narrowed_from_optional",
           "FORM_OF_CONSTRUCT", "mapped_form"]
