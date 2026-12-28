"""Shared shape validation for the CPython `@export` boundary.

Two homes reject the method/dunder shapes the extension glue cannot emit:
the exposed-class dunder validator (sema_validators.py) and the
exposed-class body/free-function validator (module_validators.py). They
must agree on WHICH decorator, kind, and argument forms don't cross --
when the two implementations drifted, an `async` dunder slipped the home
missing the async check and an `@error_return` method slipped the home
missing the error-return check, each reaching codegen and failing the
`.so` build with an opaque C++ template error instead of a located
diagnostic. Detection lives here so the set can't diverge; each home
keeps its own message prefix (`exposed class 'R':` vs `@export class 'R':`).

The supported-dunder catalog derives from the same `modules/defs.py`
operator tables the codegen slot emitter (`extension.py` beside this file)
derives from, so the validator's supported set stays in lockstep with what
codegen actually emits.
"""
from typing import TYPE_CHECKING
from ..modules import (
    BINOP_TO_METHOD, BINOP_TO_RMETHOD, AUGOP_TO_IMETHOD, UNARYOP_TO_METHOD,
)
from ..parse.nodes import (
    TpyFieldAccess, TpyName, TpyReturn, walk_body_stmts,
    is_docstring, is_none_return,
)
from ..type_def_registry import (
    _boundary_inner, boundary_optional_inner, boundary_optional_is_pointer,
    boundary_type_name, is_function_boundary_marshallable)
from ..typesys import NominalType, OwnType, ReadonlyType
from ..value_category import peel_coerce

if TYPE_CHECKING:
    from ..parse.nodes import TpyExpr, TpyFunction, TpyRecord
    from ..typesys import FunctionInfo, ParamInfo, RecordInfo, TpyType

# The 6 rich-comparison dunders share BINOP_TO_METHOD with the 12 binary
# arithmetic ops but are semantically distinct (one shared richcompare slot,
# operand pinned to the record's own type), so they are named directly and
# subtracted out; every other set is derived from the defs.py tables.
EXPORT_CLASS_REPR_STR_DUNDERS = frozenset({"__repr__", "__str__"})
EXPORT_CLASS_COMPARE_DUNDERS = frozenset(
    {"__eq__", "__ne__", "__lt__", "__le__", "__gt__", "__ge__"})
EXPORT_CLASS_BINARY_ARITH_DUNDERS = (
    frozenset(BINOP_TO_METHOD.values()) - EXPORT_CLASS_COMPARE_DUNDERS)
EXPORT_CLASS_REFLECTED_ARITH_DUNDERS = frozenset(BINOP_TO_RMETHOD.values())
EXPORT_CLASS_UNARY_ARITH_DUNDERS = frozenset(UNARYOP_TO_METHOD.values())
EXPORT_CLASS_INPLACE_ARITH_DUNDERS = frozenset(AUGOP_TO_IMETHOD.values())
EXPORT_CLASS_ARITH_DUNDERS = (
    EXPORT_CLASS_BINARY_ARITH_DUNDERS | EXPORT_CLASS_REFLECTED_ARITH_DUNDERS
    | EXPORT_CLASS_UNARY_ARITH_DUNDERS | EXPORT_CLASS_INPLACE_ARITH_DUNDERS)
EXPORT_CLASS_LEN_DUNDERS = frozenset({"__len__"})
EXPORT_CLASS_GETITEM_DUNDERS = frozenset({"__getitem__"})
EXPORT_CLASS_SETITEM_DUNDERS = frozenset({"__setitem__"})
EXPORT_CLASS_DELITEM_DUNDERS = frozenset({"__delitem__"})
EXPORT_CLASS_CONTAINS_DUNDERS = frozenset({"__contains__"})
EXPORT_CLASS_ITER_DUNDERS = frozenset({"__iter__"})
EXPORT_CLASS_NEXT_DUNDERS = frozenset({"__next__"})
EXPORT_CLASS_CONTAINER_DUNDERS = (
    EXPORT_CLASS_LEN_DUNDERS | EXPORT_CLASS_GETITEM_DUNDERS
    | EXPORT_CLASS_SETITEM_DUNDERS | EXPORT_CLASS_DELITEM_DUNDERS
    | EXPORT_CLASS_CONTAINS_DUNDERS | EXPORT_CLASS_ITER_DUNDERS
    | EXPORT_CLASS_NEXT_DUNDERS)
EXPORT_CLASS_SUPPORTED_DUNDERS = (
    EXPORT_CLASS_REPR_STR_DUNDERS | EXPORT_CLASS_COMPARE_DUNDERS
    | {"__hash__"} | EXPORT_CLASS_ARITH_DUNDERS
    | EXPORT_CLASS_CONTAINER_DUNDERS)


def callable_docstring(fn: 'TpyFunction | None') -> 'str | None':
    """A function/method's `__doc__` text -- the leading bare string literal
    of its body, the same form every other consumer skips via `is_docstring`.
    """
    if fn is None or not fn.body or not is_docstring(fn.body[0]):
        return None
    return fn.body[0].expr.value


def is_dunder(name: str) -> bool:
    """A `__x__` name. Every dunder is excluded from the exposed class's
    method table: the supported ones become type slots, and an unsupported
    one does not cross at all (already its own warning)."""
    return name.startswith("__") and name.endswith("__")


def slot_wired_dunder(name: str) -> bool:
    """Whether this dunder crosses as a TYPE SLOT -- a bare function pointer
    with no doc field, so its docstring cannot cross and CPython substitutes
    its own generic text.

    Keyed on the catalog the glue actually emits slots for, NOT on "is a
    dunder": an UNSUPPORTED dunder does not reach the host at all, so saying
    "its docstring is not visible" would imply the method itself crossed.
    That case has its own not-exposed warning. Note the two sets differ on
    purpose -- a future rung exposing a method-table dunder (`__reduce__` and
    friends are ordinary PyMethodDef entries in CPython, not slots) must
    update this catalog and the method-table exclusion together.
    """
    return name == "__init__" or name in EXPORT_CLASS_SUPPORTED_DUNDERS


_DOC_TAB_SIZE = 8


def _doc_leading_ws(line: str) -> 'tuple[int, int]':
    """Column width of the line's leading space/tab run, and the index just
    past it. Only ' ' and '\\t' count -- a leading '\\f' or '\\v' reads as
    content to CPython's dedent, so it pins the common indent at zero."""
    col = 0
    i = 0
    for ch in line:
        if ch == " ":
            col += 1
        elif ch == "\t":
            col = (col // _DOC_TAB_SIZE + 1) * _DOC_TAB_SIZE
        else:
            break
        i += 1
    return col, i


def cpython_clean_doc(text: str) -> str:
    """The text CPython's compiler puts in `__doc__` for this literal.

    Since 3.13 `__doc__` is NOT the source literal: the compiler strips the
    first line's leading whitespace and the common indent of the remaining
    lines (`_PyCompile_CleanDoc`). The glue crosses the cleaned text so an
    exposed docstring reads the same as it would from the equivalent Python
    source. Reimplemented rather than delegated to the host interpreter,
    which would make the emitted TU depend on whether tpyc ran under 3.12
    or 3.13+; the behavior below is pinned against 3.13+ in test_doc_clean.
    """
    lines = text.split("\n")
    indent: int | None = None
    for line in lines[1:]:
        col, i = _doc_leading_ws(line)
        if i < len(line):  # whitespace-only lines don't set the indent
            indent = col if indent is None else min(indent, col)
    first = lines[0].lstrip(" \t")
    if not indent:
        return "\n".join([first] + lines[1:])
    out = [first]
    for line in lines[1:]:
        col, i = _doc_leading_ws(line)
        # Re-rendered as spaces, so a dedented tab-indented line keeps its
        # relative depth without depending on the reader's tab stops.
        out.append(" " * max(0, col - indent) + line[i:])
    return "\n".join(out)


def uncrossable_docstring_reason(text: 'str | None') -> 'str | None':
    """Why this docstring cannot cross to the host, or None when it can.

    Every CPython doc slot (`ml_doc`, `m_doc`, `Py_tp_doc`, `PyGetSetDef.doc`)
    is a NUL-terminated `const char *`, so an embedded NUL would silently
    truncate the text the host sees. The glue drops such a docstring and the
    validator warns -- both through this one predicate, so a dropped
    docstring always has a diagnostic behind it.
    """
    if text is not None and "\0" in text:
        return "it contains a NUL character"
    return None


def boundary_alias_records(params, registry,
                           rec_info: 'RecordInfo | None' = None
                           ) -> 'dict[str, RecordInfo]':
    """name -> RecordInfo of the glue's boundary-crossed candidates at an
    emit site: the exposed-class-typed params, plus `self` when a receiver
    record is given. The ONE builder both ends of the identity/view
    contract use (sema's warning pass and the glue's view emission), so
    the candidate sets can't drift."""
    out: 'dict[str, RecordInfo]' = {}
    if rec_info is not None:
        out["self"] = rec_info
    for n, t in params:
        if n == "self":
            continue
        opt = boundary_optional_inner(t)
        if opt is not None:
            # Only the `T*` form borrows the live payload; the value form
            # (a value class, or under Own) is a copy with no object behind it.
            if not boundary_optional_is_pointer(t):
                continue
            cinfo = registry.get_record_for_type(opt)
        else:
            cinfo = registry.get_record_for_type(_boundary_inner(t))
        if cinfo is not None:
            out[n] = cinfo
    return out


def view_safe_attr_source(expr: 'TpyExpr',
                          alias_records: 'dict[str, RecordInfo]',
                          return_info: 'RecordInfo',
                          registry) -> bool:
    """Whether a return-site value is a bare `<name>.<field>` access the
    glue's borrow-view fallback hands back as an aliasing view: the base
    name is a boundary-crossed candidate (self / an exposed-class param),
    and the field is a never-rebound reference-class field declared as
    EXACTLY the return class (an upcast field view would lie about the
    dynamic type, so it stays on the copy path; a rebindable field's view
    would alias the storage SLOT through the rebind, so it does too)."""
    expr = peel_coerce(expr)
    if not isinstance(expr, TpyFieldAccess):
        return False
    base = peel_coerce(expr.obj)
    if not isinstance(base, TpyName) or base.name not in alias_records:
        return False
    holder = alias_records[base.name]
    for rec in (holder, *registry.iter_ancestor_records(holder)):
        fld = next((f for f in rec.fields if f.name == expr.field), None)
        if fld is not None:
            declarer = rec
            break
    else:
        return False
    if expr.field in declarer.fields_rebound_outside_init:
        return False
    ftype = fld.type
    while isinstance(ftype, ReadonlyType):
        ftype = ftype.wrapped
    if not isinstance(ftype, NominalType):
        return False
    finfo = registry.get_record(ftype.name)
    return (finfo is return_info and not return_info.is_value_type)


def exposed_view_field(fld, declarer_info: 'RecordInfo',
                       registry) -> 'RecordInfo | None':
    """The exposed reference-class RecordInfo a PUBLIC field crosses as a
    READ-ONLY borrow-view getset (attribute reads alias the live field;
    attribute writes raise -- a Python-side rebind would defeat the
    never-reassigned gate), or None when the field stays on its other
    path (scalar getset, value-type copy-out, or the located reject for a
    reassignable reference-class field). Consulted by BOTH the
    exposed-class validator and the getset emit -- one answer."""
    ftype = fld.type
    while isinstance(ftype, ReadonlyType):
        ftype = ftype.wrapped
    if not isinstance(ftype, NominalType):
        return None
    finfo = registry.get_record(ftype.name)
    if finfo is None or not finfo.exposed_to_host or finfo.is_value_type:
        return None
    if fld.name in declarer_info.fields_rebound_outside_init:
        return None
    return finfo


def view_safe_borrow_returns(fn: 'TpyFunction',
                             alias_records: 'dict[str, RecordInfo]',
                             return_info: 'RecordInfo',
                             registry) -> bool:
    """Both ends of the identity/view contract consult this ONE classifier:
    sema suppresses the borrow-return copy warning exactly when it returns
    True, and the glue emits the borrow-view fallback (address-range owner
    scan + borrow_to_py) for the same functions -- so a suppressed warning
    always has a runtime aliasing path behind it, and a warned body never
    silently aliases.

    True when every return site is either a bare name in `alias_records`
    (identity path: the original PyObject crosses back) or a view-safe
    field access of such a name (borrow-view path). A VALUE-type return
    class is never identity/view-safe: the glue excludes value types from
    both runtime paths (a value class crosses by copy), so suppressing
    here would silence a copy that plain Python would alias."""
    if return_info.is_value_type:
        return False
    returns: list[TpyReturn] = []
    walk_body_stmts(
        fn.body, lambda _e: None,
        lambda s: returns.append(s)
        if isinstance(s, TpyReturn) and not is_none_return(s) else None)
    if not returns:
        return False
    for r in returns:
        src = peel_coerce(r.value)
        if isinstance(src, TpyName) and src.name in alias_records:
            continue
        if not view_safe_attr_source(r.value, alias_records, return_info,
                                     registry):
            return False
    return True


def nocopy_borrow_return_error(ret_type: 'TpyType', registry) -> 'str | None':
    """A non-copyable exposed class returned by borrow: the boundary's fallback
    copies the instance out (even a provably-identity `return self` body
    still instantiates the copy fallback), but the class has no copy --
    reject with a located error instead of the raw C++ deleted-copy-ctor
    failure. Own[Cls] moves and is exempt. Covers every borrow spelling
    (`-> Cls`, `-> readonly[Cls]`, and the property getter's un-normalized
    bare class) by peeling to the boundary inner. ONE message tail for both
    validation homes (the plain-method/free-fn/property validator in
    module_validators._exposed_form_error and the dunder validator in
    sema_validators.validate_export_class_dunders) so the set can't drift."""
    if isinstance(ret_type, OwnType):
        return None
    inner = _boundary_inner(ret_type)
    opt = boundary_optional_inner(inner)
    if opt is not None:
        # `-> Optional[Cls]` is the same borrow behind a None gate; the
        # present arm still copies out.
        inner = opt
    info = registry.get_record_for_type(inner)
    if info is None or not info.is_nocopy or info.is_value_type:
        return None
    what = (f"a @nocopy class '{info.name}'" if info.declared_nocopy
            else f"'{info.name}', a class that cannot be copied,")
    return (f"is {what} returned by reference, which "
            f"the boundary cannot copy out (its copy is deleted) -- return "
            f"Own[{info.name}] to move a fresh instance out")


def registered_function(registry, fn: 'TpyFunction') -> 'FunctionInfo | None':
    """The registered `FunctionInfo` for a free function -- where sema recorded
    the resolved param types AND the arg-form facts (default expression,
    keyword-only, positional-only, variadic, **kwargs). The validator and the
    glue emitter both resolve their param list through here, so the forms the
    validator admitted are literally the ones the wrapper emits against.
    Keyed on the declared param NAMES rather than on arity, so an overload
    group whose members share an arity still resolves to the right member."""
    declared = [pname for pname, _t in fn.params]
    for fi in registry.functions.get(fn.name) or []:
        if [p.name for p in fi.params] == declared:
            return fi
    return None


def registered_params(registry, fn: 'TpyFunction') -> 'list[ParamInfo]':
    fi = registered_function(registry, fn)
    return list(fi.params) if fi is not None else []


_VARARG_TAIL = "*args is not supported at the CPython boundary yet"
_KWARG_TAIL = "**kwargs is not supported at the CPython boundary yet"


def unsupported_wrapper_param_form(params: 'list[ParamInfo]') -> 'str | None':
    """The argument forms a `PyArg_ParseTupleAndKeywords` wrapper (free
    function, plain method, tp_init) cannot cross. Defaults, positional-only
    and keyword-only DO cross -- the format string carries `|`/`$` and an
    empty kwlist entry, and an omitted slot materializes the default. What
    stays out is the variadic pair, which has no fixed slot to unpack into.
    Returns the message tail for the first form present, else None.

    A default's TYPE is not policed here: only a by-value form can carry one
    in the first place, because a default has to be a constant expression and
    no constant of class / `Span[T]` / container type can be spelled. The
    nonsense spelling (`x: Point = None`) is not a boundary problem at all --
    `None` is not a `Point` with or without `@export`, and belongs to the
    parameter-default type check."""
    for p in params:
        if p.is_variadic:
            return _VARARG_TAIL
        if p.is_kwargs:
            return _KWARG_TAIL
    return None


def slot_unmarshallable_reason(t: 'TpyType | None') -> 'str | None':
    """Why `t` cannot cross a DUNDER SLOT, else None. A slot pins its
    operand and return shapes (CPython supplies the operands directly, the
    emit binds each through the bare value marshaller), so the None gate
    the function/method boundary admits has no place here: `Optional[T]`
    is refused with the rule named, ahead of the generic admission."""
    if boundary_optional_inner(t) is not None:
        return (f"is '{boundary_type_name(t)}', and an Optional does not "
                f"cross a dunder slot yet (a slot pins its operand and "
                f"return shapes -- use a plain method for the None case)")
    if not is_function_boundary_marshallable(t, False):
        return "cannot cross the CPython boundary"
    return None


def unsupported_slot_param_form(fn: 'TpyFunction') -> 'str | None':
    """The argument forms a SLOT-wired dunder cannot cross. Unlike the wrapper
    families above, a slot hands the wrapper a fixed operand straight from
    CPython's protocol (`nb_add` gets exactly one, `mp_ass_subscript` two) --
    there is no arg tuple to parse, so an optional or renamed slot is
    unreachable no matter what the glue emits. Every non-plain form is
    therefore rejected here even though the wrapper families now accept it."""
    if fn.vararg_name is not None:
        return _VARARG_TAIL
    if fn.kwarg_name is not None:
        return _KWARG_TAIL
    if any(d is not None for d in (fn.defaults or [])):
        return ("default parameter values are not supported on a dunder "
                "crossing the CPython boundary (its operand comes from a "
                "type slot, which always supplies one)")
    if fn.num_posonly_params:
        return ("positional-only parameters (/) are not supported on a dunder "
                "crossing the CPython boundary")
    if fn.keyword_only_start is not None:
        return ("keyword-only parameters (*) are not supported on a dunder "
                "crossing the CPython boundary")
    return None


def export_method_shape_error(fn: 'TpyFunction', *, allow_error_return: bool = False,
                              allow_property: bool = False) -> 'str | None':
    """The decorator/kind/async forms a method or dunder cannot take to cross
    the CPython boundary as a PyType slot or PyMethodDef wrapper. Returns a
    message tail (`'name' cannot ...`) for the first violated form, else None.
    Argument forms are a separate axis -- see
    `unsupported_wrapper_param_form` / `unsupported_slot_param_form`.

    `allow_error_return` exempts the one dunder whose slot wrapper unwraps the
    std::expected itself (`__next__`, implicitly @error_return(StopIteration));
    every other callable is rejected, since the plain method/free-function glue
    marshals the raw C++ return with no expected-unwrap step.

    `allow_property` exempts property accessors: an exposed class's @property
    crosses as a computed getset (its accessors still need every OTHER check
    here); everywhere else -- free functions, dunders -- a property is rejected.
    """
    if fn.is_staticmethod:
        # A classmethod is structurally static; name the decorator as written.
        kind = "@classmethod" if fn.is_classmethod else "@staticmethod"
        return f"'{fn.name}' cannot be a {kind}"
    if (fn.is_property_getter or fn.is_property_setter) and not allow_property:
        return f"'{fn.name}' cannot be a @property"
    if fn.is_overload_stub:
        return f"'{fn.name}' cannot be @{fn.overload_form.value}"
    if fn.type_params:
        return (f"'{fn.name}' cannot be generic (a template can't cross the "
                f"CPython boundary, which needs one concrete method)")
    if fn.is_async:
        return (f"'{fn.name}' cannot be async (a coroutine frame can't cross "
                f"the CPython boundary; the wrapper needs a plain return value)")
    if fn.is_generator:
        return f"'{fn.name}' cannot be a generator (no `yield` in body)"
    if fn.error_return and not allow_error_return:
        return f"'{fn.name}' cannot use @error_return"
    return None
