"""CPython extension glue emitter.

Emits the glue TU for an ext module -- the `PyMethodDef` /
`PyModuleDef` / `PyInit_` boilerplate plus one wrapper per `@export`-ed free
function, the per-exposed-class `PyType_FromSpec` machinery (method/getset
wrappers, slot tables, `tp_init`), and the `PyErr_NewException` types for
user exception classes. The TU never includes `Python.h`: every C-API call
goes through the `tpy/interop` facade.

It is a self-contained sibling of the main `(hpp, cpp)` codegen
(`generator.py`): an independent backend concern that grows as the boundary
gains types/forms, kept apart from the load-bearing generator.
"""
from __future__ import annotations
import io
from typing import TYPE_CHECKING, Iterator, NamedTuple, TextIO

from ..parse import TpyModule, TpyVarDecl
from ..typesys import (
    DefaultLanding, OptionalType, SlotKind, judged_of,
    TpyType, ParamInfo, is_void_like_type, FinalType, OwnType, ReadonlyType,
    error_return_uses_borrow_slot)
from ..type_def_registry import (ParamPassing,
    is_boundary_marshallable, is_function_boundary_marshallable, is_exposed_class,
    is_exposed_enum, is_span_boundary_param, _boundary_inner, enum_info_of,
    is_str_view_type, boundary_cpp_type, boundary_type_name,
    boundary_unmarshallable_msg, is_internal_boundary_field,
    _container_element_types, is_list, is_dict, is_set,
    boundary_optional_inner, boundary_optional_is_pointer,
)
from ..modules import BINOP_TO_METHOD, BINOP_TO_RMETHOD, AUGOP_TO_IMETHOD, UNARYOP_TO_METHOD
# The ONE classifier both ends of the identity/view contract consult: sema's
# warning suppression and this glue's view emission must answer identically
# (and the validator's field admission and the getset emit likewise share
# exposed_view_field).
from .export_shape import (
    boundary_alias_records, exposed_view_field, view_safe_borrow_returns,
    callable_docstring, cpython_clean_doc, is_dunder, registered_function,
    registered_params, uncrossable_docstring_reason)
from ..codegen_cpp.context import (
    qualified_cpp_name, escape_cpp_name, module_to_include_path, CodeGenError,
    escape_cpp_string)
from ..codegen_cpp.functions import DefaultSite, DefaultUse, default_to_cpp
from ..thir.signature import ParamDecl, param_decls
from ..codegen_cpp.type_resolution import resolve_stmt_type_cascade

if TYPE_CHECKING:
    from ..typesys import FunctionInfo
    from ..codegen_cpp.context import CodeGenContext
    from ..codegen_cpp.records import RecordGenerator
    from ..codegen_cpp.types import TypeResolver
    from ..parse import TpyRecord
    from ..parse.nodes import TpyExpr
    from ..typesys import RecordInfo

# Exposed-class arithmetic/ordering operators: dunder name
# -> CPython nb_* slot id. Dunder NAMES come from the canonical
# BINOP_TO_METHOD/BINOP_TO_RMETHOD/AUGOP_TO_IMETHOD/UNARYOP_TO_METHOD tables
# (modules/defs.py), so this stays in sync with the non-exposed operator path
# by construction; only the CPython slot id (new here) is added per symbol.
_NB_BINARY_SYMBOL_SLOT = {
    "+": "Py_nb_add", "-": "Py_nb_subtract", "*": "Py_nb_multiply",
    "div": "Py_nb_true_divide", "//": "Py_nb_floor_divide", "%": "Py_nb_remainder",
    "**": "Py_nb_power", "<<": "Py_nb_lshift", ">>": "Py_nb_rshift",
    "&": "Py_nb_and", "|": "Py_nb_or", "^": "Py_nb_xor",
}
_NB_UNARY_SYMBOL_SLOT = {
    "+": "Py_nb_positive", "-": "Py_nb_negative", "~": "Py_nb_invert",
}
_NB_INPLACE_SYMBOL_SLOT = {
    "+": "Py_nb_inplace_add", "-": "Py_nb_inplace_subtract", "*": "Py_nb_inplace_multiply",
    "div": "Py_nb_inplace_true_divide", "//": "Py_nb_inplace_floor_divide",
    "%": "Py_nb_inplace_remainder", "<<": "Py_nb_inplace_lshift", ">>": "Py_nb_inplace_rshift",
    "&": "Py_nb_inplace_and", "|": "Py_nb_inplace_or", "^": "Py_nb_inplace_xor",
}
# dunder -> (slot id, reflected dunder or None)
_NB_BINARY_OPS = {
    BINOP_TO_METHOD[sym]: (slot, BINOP_TO_RMETHOD.get(sym))
    for sym, slot in _NB_BINARY_SYMBOL_SLOT.items()
}
_NB_UNARY_OPS = {
    UNARYOP_TO_METHOD[sym]: slot for sym, slot in _NB_UNARY_SYMBOL_SLOT.items()
}
_NB_INPLACE_OPS = {
    AUGOP_TO_IMETHOD[sym]: slot for sym, slot in _NB_INPLACE_SYMBOL_SLOT.items()
}


class AliasCandidate(NamedTuple):
    """A boundary-crossed object a borrow return may hand back by identity
    (address match -> the original PyObject) or as a borrow view (the
    returned reference lies inside its payload). `payload` names the live
    payload: the lvalue itself for a plain class param / the receiver, or
    the POINTER to it for an `Optional[Cls]` param (`nullable`), which is
    null when None crossed -- so the address, size and null guard are
    decided here, once, not at each consumer."""
    payload: str
    pyobj: str
    info: 'RecordInfo'
    nullable: bool = False

    @property
    def addr(self) -> str:
        return self.payload if self.nullable else f"&{self.payload}"

    @property
    def size(self) -> str:
        return (f"sizeof(*{self.payload})" if self.nullable
                else f"sizeof({self.payload})")

    @property
    def guard(self) -> str:
        return f"{self.payload} != nullptr && " if self.nullable else ""


def doc_literal(text: str) -> str:
    """A docstring as a C++ string-literal expression. A multi-line docstring
    renders as one adjacent literal per source line, so the text stays
    readable in the generated TU instead of collapsing into a single line of
    escaped newlines."""
    lines = text.split("\n")
    if len(lines) == 1:
        return f'"{escape_cpp_string(text)}"'
    parts = [f'"{escape_cpp_string(ln)}\\n"' for ln in lines[:-1]]
    if lines[-1]:
        parts.append(f'"{escape_cpp_string(lines[-1])}"')
    return "\n    ".join(parts)


def _takes_value(decl: 'ParamDecl | None') -> bool:
    """A parameter declared `decl` is passed by value: it takes over the
    glue's own local."""
    # Only `_inherited_init`'s registration-copied fallback has no
    # declaration, and no exposed class reaches it; were one to, a by-value
    # parameter would silently copy rather than take the local over.
    assert decl is not None, "a defaulted glue parameter has no declaration"
    return decl.passing is ParamPassing.VALUE


def glue_binds_default(typ: TpyType) -> bool:
    """Whether the glue binds an omitted argument of boundary type `typ` to
    its default's value: not a pointer-form Optional, whose glue binds no
    value (BUGS.md#glue-pointer-optional-none-default)."""
    return not (boundary_optional_inner(typ) is not None
                and boundary_optional_is_pointer(typ))


class ExtensionGenerator:
    """Emits the CPython extension glue TU for an ext module."""

    def __init__(self, ctx: CodeGenContext, records: RecordGenerator,
                 types: TypeResolver):
        self.ctx = ctx
        self.records = records  # shares the inheritance topo sort for exc ordering
        self.types = types  # resolves exposed-constant (Final global) types

    def _user_exc_base_name(self, info, sibling_names: set) -> str | None:
        """Simple name of this exception's immediate base if that base is another user exception class in this module; else None (built-in base)."""
        if not info.parents:
            return None
        base_info = self.ctx.analyzer.registry.get_record_for_type(info.parents[0])
        if base_info is None or base_info.is_native:
            return None
        return base_info.name if base_info.name in sibling_names else None

    def _ordered_user_exc_classes(self, module: TpyModule, module_name: str,
                                  call_ns: str) -> list[dict]:
        """User exception classes DEFINED in this module, ordered base-before-
        derived (a user base's Python type must exist before PyErr_NewException
        references it). Each entry drives one type created + registered at
        PyInit_. base_expr is the NewException base: a sibling user exc's var,
        or py_exc_by_name("<builtin>") for a built-in base.
        """
        reg = self.ctx.analyzer.registry
        exc_records = [
            r for r in module.records
            if (info := reg.get_record(r.name)) is not None and not info.is_native
            and info.implements_throwable and info.inherits_base_exception
        ]
        if not exc_records:
            return []
        # Parent-before-child via the shared records-emit topo sort (a user exc
        # only inherits other exc classes, so every user parent is in this set).
        ordered = self.records.sort_records_by_storage(exc_records)
        sibling_names = {r.name for r in exc_records}
        sym = escape_cpp_name(module_name)
        var_for = lambda nm: f"{sym}__exc_{escape_cpp_name(nm.replace('.', '_'))}"

        result = []
        for record in ordered:
            info = reg.get_record(record.name)
            base_user = self._user_exc_base_name(info, sibling_names)
            if base_user is not None:
                base_expr = var_for(base_user)
            else:
                base_simple = (info.parents[0].qualified_name().split(".")[-1]
                               if info.parents else "Exception")
                base_expr = f'::tpy::interop::py_exc_by_name("{base_simple}")'
            # A data-carrying exc (data fields beyond the base message, own OR
            # inherited from a user exc base) gets a generated setter marshalling
            # each field to an attribute; a message-only exc reuses the shared
            # default setter. `_`-named fields are internal payload state and
            # never cross as attributes, so an exc carrying only those is
            # message-only.
            fields = [f for f in reg.user_declared_fields(info)
                      if not is_internal_boundary_field(f.name)]
            has_data = bool(fields)
            if has_data:
                setter = var_for(record.name) + "_seterr"
            else:
                setter = "::tpy::interop::exc_set_err_message_only"
            result.append({
                "var": var_for(record.name),
                "cpp_type": qualified_cpp_name(call_ns, record.name),
                "py_name": f"{module_name}.{record.name}",
                "base_expr": base_expr,
                "fields": fields,
                "has_data": has_data,
                "setter": setter,
                "doc_text": record.docstring,
            })
        return result

    def _emit_user_exc_setters(self, out: TextIO, user_excs: list[dict],
                               sym: str) -> None:
        """One setter per data-carrying user exception: reconstruct a Python
        instance from its ctor args (`exc_ctor_args`: the message, or a
        SystemExit's code), marshal each data field to an instance attribute,
        then PyErr_SetObject. str()/args reflect the
        message only -- the C++ exception holds fields, not the original
        constructor arg tuple, so the full args cannot be reconstructed (an
        acknowledged divergence). Field marshal reuses the getset/operator
        single-value helper, so a scalar/str/bytes/enum field round-trips."""
        for e in user_excs:
            if not e["has_data"]:
                continue
            cpp = e["cpp_type"]
            out.write(f'void {e["setter"]}(const ::tpy::BaseException &__base, '
                      "PyObject *__pytype) noexcept {\n")
            # Exact dynamic type matched in the registry, so the downcast is safe.
            out.write(f"    const auto &__e = static_cast<const {cpp} &>(__base);\n")
            # A field marshaller (e.g. a BigInt scalar's to_py) can throw under
            # OOM; the setter is noexcept, so a leaked exception would terminate
            # the host. Catch and degrade to a no-alloc MemoryError.
            out.write("    PyObject *__inst = nullptr;\n")
            out.write("    try {\n")
            out.write("        PyObject *__args = "
                      "::tpy::interop::exc_ctor_args(__e);\n")
            out.write("        if (!__args) return;\n")
            out.write("        __inst = ::tpy::cpy::PyObject_Call("
                      "__pytype, __args, nullptr);\n")
            out.write("        ::tpy::cpy::Py_DecRef(__args);\n")
            out.write("        if (!__inst) return;\n")
            for fld in e["fields"]:
                vexpr = self._value_out_expr(
                    f"__e.{escape_cpp_name(fld.name)}", fld.type, sym)
                out.write(f"        {{ PyObject *__v = {vexpr};\n")
                out.write("          if (!__v) { ::tpy::cpy::Py_DecRef(__inst); "
                          "return; }\n")
                out.write("          if (::tpy::cpy::PyObject_SetAttrString(__inst, "
                          f'"{fld.name}", __v) < 0) {{\n')
                out.write("            ::tpy::cpy::Py_DecRef(__v); "
                          "::tpy::cpy::Py_DecRef(__inst); return; }\n")
                out.write("          ::tpy::cpy::Py_DecRef(__v); }\n")
            out.write("        ::tpy::cpy::PyErr_SetObject(__pytype, __inst);\n")
            out.write("        ::tpy::cpy::Py_DecRef(__inst);\n")
            out.write("    } catch (...) {\n")
            out.write("        if (__inst) ::tpy::cpy::Py_DecRef(__inst);\n")
            out.write("        if (!::tpy::cpy::PyErr_Occurred()) "
                      "::tpy::cpy::PyErr_NoMemory();\n")
            out.write("    }\n")
            out.write("}\n\n")

    def _exposed_classes(self, module: TpyModule, module_name: str,
                         call_ns: str) -> list[dict]:
        """User classes marked `@export` in this ext_module. Each drives one
        PyType_FromSpec(WithBases) type created + registered at PyInit_ and one
        set of method/getset wrappers. (Disjoint from _ordered_user_exc_classes:
        the sema validator rejects @export on a throwable.)

        Ordered base-before-derived (a derived type's creation call references
        its base's already-created handle); classes without an exposed base
        keep source order, so a flat module's glue is unchanged. `base_simple`/
        `base_var` name the single exposed base (the validator rejected
        multiple / unexposed / cross-module bases); `basetype` marks a class
        some other exposed class inherits -- its spec carries
        Py_TPFLAGS_BASETYPE and its tp_init the exact-type guard."""
        reg = self.ctx.analyzer.registry
        sym = escape_cpp_name(module_name)
        exposed = [r for r in module.records if r.exposed_to_host]
        by_name = {r.name: r for r in exposed}
        base_of: dict[str, str | None] = {}
        for r in exposed:
            info = reg.get_record(r.name)
            parent = None
            for p in info.parents:
                pinfo = reg.get_record_for_type(p)
                if pinfo is not None and pinfo.name in by_name:
                    parent = pinfo.name
            base_of[r.name] = parent
        base_names = set(base_of.values())

        ordered: list = []
        seen: set[str] = set()

        def visit(r) -> None:
            if r.name in seen:
                return
            seen.add(r.name)
            base = base_of[r.name]
            if base is not None:
                visit(by_name[base])
            ordered.append(r)

        for r in exposed:
            visit(r)

        result = []
        for r in ordered:
            base = base_of[r.name]
            result.append({
                "record": r,
                # Shared name -> AST record map (all exposed classes are
                # same-module; cross-module bases are sema-rejected) -- lets
                # _ast_method walk to an ancestor's body for an inherited
                # dunder half emitted on a derived slot.
                "records_by_name": by_name,
                "info": reg.get_record(r.name),
                "var": f"{sym}__type_{escape_cpp_name(r.name)}",
                "cpp_type": qualified_cpp_name(call_ns, r.name),
                "py_name": f"{module_name}.{r.name}",
                "simple": r.name,
                "base_simple": base,
                "base_var": (f"{sym}__type_{escape_cpp_name(base)}"
                             if base is not None else None),
                "basetype": r.name in base_names,
            })
        return result

    def _exposed_enums(self, module: TpyModule, module_name: str) -> list[dict]:
        """`@export` enums DEFINED at module top level. Each is recreated as a
        CPython IntEnum/Enum at PyInit_ from its (name, value) member table.
        (The sema validator rejected @export on @native and nested enums.)"""
        reg = self.ctx.analyzer.registry
        sym = escape_cpp_name(module_name)
        result = []
        for e in module.enums:
            if not e.exposed_to_host:
                continue
            underlying = enum_info_of(reg.get_enum(e.name)).underlying_type.to_cpp()
            result.append({
                "simple": e.name,
                "py_name": f"{module_name}.{e.name}",
                "var": f"{sym}__enum_{escape_cpp_name(e.name)}",
                "is_int_enum": e.is_int_enum,
                "underlying": underlying,
                "members": [(name, value) for name, value, _loc in e.members],
                "doc_text": e.docstring,
            })
        return result

    def _constant_exposable(self, inner: TpyType) -> bool:
        # StrView is admitted (a Final[str] resolves to it) because the constant
        # is output-only -- to_py copies the static-literal view at init, so the
        # borrow-lifetime reason StrView is rejected as a *param* does not apply.
        return is_boundary_marshallable(inner, False) or is_str_view_type(inner)

    def _exposed_constants(self, module: TpyModule, call_ns: str) -> list[dict]:
        """Module-level `Final` constants of an exposable type, surfaced as
        init-time module-attribute snapshots (Final => immutable, so the snapshot
        can't go stale). Dunder bindings (the auto-injected `__name__` etc.) are
        module internals, not user constants, so they are skipped."""
        result = []
        seen: set[str] = set()
        for stmt in module.top_level_stmts:
            if not isinstance(stmt, TpyVarDecl) or not stmt.is_final:
                continue
            if stmt.name in seen or (stmt.name.startswith("__")
                                     and stmt.name.endswith("__")):
                continue
            var_type = resolve_stmt_type_cascade(stmt, self.ctx.analyzer, self.types)
            if var_type is None:
                continue
            inner = var_type.wrapped if isinstance(var_type, FinalType) else var_type
            if not self._constant_exposable(inner):
                continue
            seen.add(stmt.name)
            result.append({
                "py_name": stmt.name,
                "cpp_ref": qualified_cpp_name(call_ns, stmt.name),
            })
        return result

    def _class_cpp_var(self, typ: TpyType, sym: str) -> tuple[str, str]:
        """For an exposed-class param/return type (after stripping Own/Ref),
        the qualified C++ struct name and the module-static PyObject* holding
        its CPython type. The class is defined in this module (cross-module
        exposed classes are deferred), so the cpp name matches the one used at
        type creation (Instance<T> / PyType_FromSpec)."""
        info = self.ctx.analyzer.registry.get_record_for_type(_boundary_inner(typ))
        cpp = qualified_cpp_name(self.ctx.module_name, info.name)
        return cpp, f"{sym}__type_{escape_cpp_name(info.name)}"

    def _enum_cpp_var(self, typ: TpyType, sym: str) -> tuple[str, str]:
        """For an exposed-enum param/return type, the qualified C++ `enum class`
        name and the module-static PyObject* holding its CPython enum type. The
        enum is defined in this module (cross-module is rejected by the
        validator), so the cpp name and handle match the type-creation site."""
        name = _boundary_inner(typ).name
        cpp = qualified_cpp_name(self.ctx.module_name, name)
        return cpp, f"{sym}__enum_{escape_cpp_name(name)}"

    def _emit_arg_unpack(self, out: TextIO, params: list[ParamInfo],
                         fail_ret: str, fn_label: str) -> None:
        """Emit the keyword-aware unpack prologue for a wrapper with >=1 param:
        the kwlist of Python param names, the borrowed-PyObject* arg locals, and
        the PyArg_ParseTupleAndKeywords call -- giving the exposed callable
        Python's positional-or-keyword semantics. `fail_ret` is returned on a
        parse failure ("nullptr" for the wrapper sentinel, "-1" for tp_init).
        Reads `args`/`kwargs` (the wrapper's param names). Caller guarantees a
        non-empty param list (a zero-arg callable stays METH_NOARGS).

        `fn_label` is appended to the format string as the C-API `:name`
        suffix, so a parse error (wrong arity, unknown keyword) names the
        callable -- closer to CPython's own `func() got ...` wording, though
        the residual text still differs (the C parser's message phrasing). A
        bound callable is labelled QUALIFIED (`Pair.__init__`), matching how
        CPython names one; `require_kwonly` reports through the same label.

        Param forms map onto the format string: `|` opens the optional run,
        `$` opens the keyword-only run, and a positional-only param takes an
        EMPTY kwlist entry (CPython's own idiom -- the parser then refuses to
        match it by name). A slot the parser leaves null is either filled from
        its default at the marshal site or, for a REQUIRED keyword-only param,
        reported by `require_kwonly` -- `$` is only legal after `|`, so those
        slots must be parsed as optional and checked by hand.
        """
        n = len(params)
        kw = ", ".join(
            'const_cast<char *>("")' if p.positional_only
            else f'const_cast<char *>("{p.name}")' for p in params)
        decls = " ".join(f"PyObject *a{i} = nullptr;" for i in range(n))
        addrs = ", ".join(f"&a{i}" for i in range(n))
        # Optional to the PARSER covers both a defaulted slot and a
        # keyword-only one (see require_kwonly above); `|` therefore always
        # lands at or before `$`, which is the ordering the C-API demands.
        fmt = ""
        opened_optional = False
        opened_kwonly = False
        for p in params:
            if not opened_optional and (p.has_default or p.keyword_only):
                fmt += "|"
                opened_optional = True
            if not opened_kwonly and p.keyword_only:
                fmt += "$"
                opened_kwonly = True
            fmt += "O"
        out.write(f"    static char *__kwlist[] = {{{kw}, nullptr}};\n")
        out.write(f"    {decls}\n")
        out.write(f'    if (!PyArg_ParseTupleAndKeywords(args, kwargs, '
                  f'"{fmt}:{fn_label}", __kwlist, {addrs})) '
                  f"return {fail_ret};\n")
        required_kwonly = [(i, p) for i, p in enumerate(params)
                           if p.keyword_only and not p.has_default]
        if required_kwonly:
            names = ", ".join(f'"{p.name}"' for _i, p in required_kwonly)
            flags = ", ".join(f"a{i} != nullptr" for i, _p in required_kwonly)
            out.write(f"    {{ static const char *const __kwreq[] = "
                      f"{{{names}}};\n")
            out.write(f"      const bool __kwgot[] = {{{flags}}};\n")
            out.write(f"      try {{ ::tpy::interop::require_kwonly("
                      f'"{fn_label}", __kwreq, __kwgot, '
                      f"{len(required_kwonly)}); }}\n")
            # Catch-all, not just MarshalError: the report builds its message
            # with std::string, so an OOM here would otherwise unwind out of
            # this wrapper and into CPython's own C frames. Mirrors the
            # per-wrapper boundary catch, which this block precedes.
            out.write(f"      catch (...) {{ if (!PyErr_Occurred()) "
                      f"PyErr_NoMemory(); return {fail_ret}; }} }}\n")

    def _marshal_in_expr(self, typ: TpyType, src: str, depth: int) -> str:
        """A C++ expression converting the borrowed PyObject* `src` into the TPy
        value of `typ`. Recurses for containers -- the glue, not a C++ template,
        drives the element choice because the C++ type is ambiguous at the leaves
        (list[bytes] and list[list[uint8]] share a C++ type) -- and bottoms out
        at from_py<leaf>."""
        inner = _boundary_inner(typ)
        opt = boundary_optional_inner(inner)
        if opt is not None:
            # The `std::optional<T>` expression: None is the gate, a present
            # value is T's own leaf. It is the value form's local and the
            # owned copy behind a pointer-form CONTAINER; a pointer-form
            # CLASS is a payload borrow that _emit_marshal_in spells inline.
            if boundary_optional_is_pointer(typ) and is_exposed_class(opt):
                raise CodeGenError(
                    "class-pointer Optional reached the expression marshaller")
            return (f"::tpy::interop::optional_from_py("
                    f"{src}, {self._in_lambda(opt, depth)})")
        elems = _container_element_types(inner)
        if elems is None:
            # A locally-exposed enum/class element marshals through its module
            # type handle, exactly like a top-level param -- copy-in into the
            # container's stored element. (Cross-module elements are rejected in
            # the validator, so the handle is always this module's.)
            if is_exposed_class(inner):
                cpp, tv = self._class_cpp_var(inner, escape_cpp_name(self.ctx.module_name))
                return (f"*::tpy::interop::instance_payload<{cpp}>("
                        f"{src}, (::tpy::cpy::PyTypeObject *){tv})")
            if is_exposed_enum(inner):
                cpp, ev = self._enum_cpp_var(inner, escape_cpp_name(self.ctx.module_name))
                return f"::tpy::interop::enum_from_py<{cpp}>({src}, {ev})"
            return f"::tpy::interop::from_py<{boundary_cpp_type(inner)}>({src})"
        if is_list(inner):
            return (f"::tpy::interop::list_from_py<{self._elem_cpp(elems[0])}>("
                    f"{src}, {self._in_lambda(elems[0], depth)})")
        if is_set(inner):
            return (f"::tpy::interop::set_from_py<{self._elem_cpp(elems[0])}>("
                    f"{src}, {self._in_lambda(elems[0], depth)})")
        if is_dict(inner):
            return (f"::tpy::interop::dict_from_py<{self._elem_cpp(elems[0])}, "
                    f"{self._elem_cpp(elems[1])}>({src}, "
                    f"{self._in_lambda(elems[0], depth)}, "
                    f"{self._in_lambda(elems[1], depth)})")
        targs = ", ".join(self._elem_cpp(e) for e in elems)
        tfns = ", ".join(self._in_lambda(e, depth) for e in elems)
        return f"::tpy::interop::tuple_from_py<{targs}>({src}, {tfns})"

    def _in_lambda(self, et: TpyType, depth: int) -> str:
        var = f"__e{depth}"
        return (f"[](::tpy::cpy::PyObject *{var}) {{ return "
                f"{self._marshal_in_expr(et, var, depth + 1)}; }}")

    def _marshal_out_expr(self, typ: TpyType, src: str, depth: int) -> str:
        """A C++ expression producing a new PyObject* (nullptr on failure) from
        the TPy value `src`. Mirror of _marshal_in_expr; container leaves are
        scalar/str/bytes or a locally-exposed enum/class element."""
        inner = _boundary_inner(typ)
        opt = boundary_optional_inner(inner)
        if opt is not None:
            return (f"::tpy::interop::optional_to_py({src}, "
                    f"{self._out_lambda(opt, depth, forwarding=True)})")
        elems = _container_element_types(inner)
        if elems is None:
            if is_exposed_class(inner):
                _cpp, tv = self._class_cpp_var(inner, escape_cpp_name(self.ctx.module_name))
                return (f"::tpy::interop::instance_to_py("
                        f"(::tpy::cpy::PyTypeObject *){tv}, {src})")
            if is_exposed_enum(inner):
                _cpp, ev = self._enum_cpp_var(inner, escape_cpp_name(self.ctx.module_name))
                und = enum_info_of(inner).underlying_type.to_cpp()
                return f"::tpy::interop::enum_to_py({ev}, static_cast<{und}>({src}))"
            return f"::tpy::interop::to_py({src})"
        if is_list(inner):
            return (f"::tpy::interop::list_to_py("
                    f"{src}, {self._out_lambda(elems[0], depth)})")
        if is_set(inner):
            return (f"::tpy::interop::set_to_py("
                    f"{src}, {self._out_lambda(elems[0], depth)})")
        if is_dict(inner):
            return (f"::tpy::interop::dict_to_py({src}, "
                    f"{self._out_lambda(elems[0], depth)}, "
                    f"{self._out_lambda(elems[1], depth)})")
        tfns = ", ".join(self._out_lambda(e, depth) for e in elems)
        return f"::tpy::interop::tuple_to_py({src}, {tfns})"

    def _out_lambda(self, et: TpyType, depth: int, *,
                    forwarding: bool = False) -> str:
        """The per-value out-conversion lambda. A container element leaf
        takes `const T&` (an element is borrowed from its container); the
        Optional leaf FORWARDS, because the optional is the callee's own
        prvalue, so an `Own[Optional[Cls]]` moves its instance out exactly
        as `Own[Cls]` does (a const-ref leaf would copy, which a @nocopy
        class deletes)."""
        var = f"__o{depth}"
        if forwarding:
            src = f"std::forward<decltype({var})>({var})"
            return (f"[](auto &&{var}) {{ return "
                    f"{self._marshal_out_expr(et, src, depth + 1)}; }}")
        return (f"[](const {self._elem_cpp(et)} &{var}) {{ return "
                f"{self._marshal_out_expr(et, var, depth + 1)}; }}")

    def _elem_cpp(self, et: TpyType) -> str:
        # Stored form: a container holds owned elements (str -> std::string,
        # bytes -> std::vector<uint8_t>), matching what the container's own C++
        # render instantiates and what from_py<leaf>/to_py are keyed on. An
        # exposed class/enum element needs its NAMESPACE-QUALIFIED C++ name (the
        # same one the handle path uses) -- to_cpp_stored() yields the bare name,
        # which is not visible in the glue's anonymous namespace.
        inner = _boundary_inner(et)
        if is_exposed_class(inner):
            return self._class_cpp_var(inner, escape_cpp_name(self.ctx.module_name))[0]
        if is_exposed_enum(inner):
            return self._enum_cpp_var(inner, escape_cpp_name(self.ctx.module_name))[0]
        return inner.to_cpp_stored()

    def _container_has_exposed_element(self, typ: TpyType) -> bool:
        """Whether a container type has (recursively) an exposed enum/class
        element -- those render as bare namespace-local C++ names, so the glue
        must qualify them / declare the local via `auto` instead of the bare
        container render."""
        elems = _container_element_types(_boundary_inner(typ))
        if elems is None:
            return False
        for e in elems:
            ei = _boundary_inner(e)
            if is_exposed_class(ei) or is_exposed_enum(ei):
                return True
            if self._container_has_exposed_element(ei):
                return True
        return False

    def _span_elem_cpp(self, typ: TpyType) -> str:
        """The numeric C++ element type of a Span[T]/Span[readonly[T]] param
        (after stripping Own/Ref and readonly) -- the type span_from_py<T> is
        keyed on."""
        from ..typesys import ReadonlyType, unwrap_readonly
        elem = _boundary_inner(typ).type_args[0]
        if isinstance(elem, ReadonlyType):
            elem = unwrap_readonly(elem)
        return elem.to_cpp()

    def _inherited_init(self, info: 'RecordInfo'
                        ) -> 'tuple[list[ParamInfo], str | None, object, int, FunctionInfo | None]':
        """The `__init__` ParamInfo list a ctor-inheriting exposed class binds
        against, plus the name of the class that DECLARED it -- walked up the
        MRO because the immediate parent may itself have inherited -- the
        declaration whose glue slots hold its defaults (the declaring body),
        and the index its first parameter shown has there.
        Falls back to the registration-copied `init_params` (name/type/
        default only, no keyword-only or positional-only form) if the
        ancestor's method is not resolvable, which keeps a plain positional
        signature emitting exactly as before; its slots are the class's.

        The declaring name is what argument errors report: CPython names an
        inherited callable by where it is DEFINED (`Derived(1)` raises
        `Base.__init__() missing ...`), not by the receiver."""
        reg = self.ctx.analyzer.registry
        for anc in reg.iter_ancestor_records(info):
            if "__init__" in anc.methods:
                init = anc.methods["__init__"][0]
                shown = [p for p in init.params if p.name != "self"]
                return (shown, anc.name, init.body,
                        len(init.params) - len(shown), init)
        return ([ParamInfo(pn, pt, default_expr=dflt)
                 for pn, pt, dflt in info.init_params], None, info, 0, None)

    def _boundary_default_expr(self, typ: TpyType, default_expr: 'TpyExpr',
                               cpp: str, slot: 'tuple[object, int]') -> str:
        """The C++ value an omitted slot binds: the default as sema analyzed
        it for the boundary local the glue declares at glue slot `slot` (the
        exported declaration and the parameter's index), at the local type
        sema chose (`DefaultJudge.land_glue`, rendered by `default_to_cpp`),
        which owns its copy where the plain parameter borrows (`bytes` as a
        `::tpy::BytesView`). A value brace-initializes the boundary type
        `cpp` directly, which pins the slot's type independently of what the
        renderer produced; a default landed at the whole optional (`None`)
        is that optional's own value, which the caller's optional slot
        takes as it is."""
        landing = self._glue_landing(default_expr, slot)
        rendered = default_to_cpp(self.ctx, default_expr, landing.slot,
                                  SlotKind.GLUE, *slot, site=DefaultSite.GLUE,
                                  render_type=self.types.type_to_cpp)
        if isinstance(landing.slot, OptionalType):
            return rendered
        return f"{cpp}{{{rendered}}}"

    def _glue_landing(self, default_expr: 'TpyExpr',
                      slot: 'tuple[object, int]') -> 'DefaultLanding':
        """The boundary local sema analyzed default `default_expr` for at glue
        slot `slot` (`TypeRegistrar._glue_local`)."""
        landing = self.ctx.analyzer.ctx.default_landings.get(
            SlotKind.GLUE, *slot)
        if landing is None:
            raise CodeGenError("internal error: an exported default with no "
                               "analyzed boundary local", default_expr.loc)
        return landing

    def _emit_marshal_in(self, out: TextIO, idx: int, typ: TpyType,
                         sym: str,
                         default_expr: 'TpyExpr | None' = None,
                         glue_slot: 'tuple[object, int] | None' = None,
                         decl: 'ParamDecl | None' = None,
                         ) -> str:
        """Marshal arg a{idx} into a local; return the token to pass at the
        call. A class param binds a reference to the live embedded payload --
        the borrow that makes mutation through it write through to the same
        PyObject; a scalar/str/bytes param copies in via from_py; a container
        param copies in O(n) via the recursive glue; a Span[T] param copies in
        via the buffer protocol into a vector that implicitly converts to the
        function's span<T>/span<const T> param, the same "owned local outlives
        the call" trick str/bytes use for string_view/::tpy::BytesView.

        `decl` is the callee's parameter as declared, whose passing says
        whether a by-value parameter takes the glue's own local over.

        A defaulted param binds from its slot when the caller supplied one and
        from the rendered default otherwise, so the C++ call always happens at
        full arity -- Python lets a caller skip an EARLIER defaulted slot while
        passing a later one by keyword, which dropping trailing arguments could
        not express. Only the by-value forms reach here with a default at all:
        a default is a constant or a value-type expression (an exposed value
        class built per call included), never a reference type, Span[T] or
        container -- which is what keeps the reference-binding arms below
        slot-unconditional.
        """
        opt = boundary_optional_inner(typ)
        if opt is not None:
            return self._emit_optional_marshal_in(out, idx, typ, opt, sym,
                                                  default_expr, glue_slot, decl)
        if default_expr is not None:
            # One dispatcher for the supplied-argument half (`_marshal_in_expr`
            # already picks enum / container / scalar), so a defaulted param
            # marshals through exactly the same converter as an undefaulted one
            # -- a tuple, for instance, has no `from_py<T>` at all.
            got = self._marshal_in_expr(typ, f"a{idx}", 0)
            if self._container_has_exposed_element(typ):
                # As the Optional arm: the element's bare name is not
                # visible in the glue, so the marshaller's type spells it.
                cpp, slot = "auto", f"decltype({got})"
            else:
                cpp = slot = (
                    self._enum_cpp_var(typ, sym)[0] if is_exposed_enum(typ)
                    else self._elem_cpp(typ)
                    if is_exposed_class(_boundary_inner(typ))
                    else boundary_cpp_type(_boundary_inner(typ)))
            assert glue_slot is not None
            dflt = self._boundary_default_expr(typ, default_expr, slot,
                                               glue_slot)
            out.write(f"        {cpp} __p{idx} = a{idx} ? {got} : {dflt};\n")
            if is_exposed_class(_boundary_inner(typ)) and _takes_value(decl):
                # The local is the glue's own (a copy of the payload, or
                # the default): a by-value parameter takes it over.
                return f"std::move(__p{idx})"
            return f"__p{idx}"
        if is_exposed_class(typ):
            cpp, tv = self._class_cpp_var(typ, sym)
            out.write(f"        {cpp} &__p{idx} = "
                      f"*::tpy::interop::instance_payload<{cpp}>("
                      f"a{idx}, (::tpy::cpy::PyTypeObject *){tv});\n")
        elif is_exposed_enum(typ):
            cpp, ev = self._enum_cpp_var(typ, sym)
            out.write(f"        {cpp} __p{idx} = "
                      f"::tpy::interop::enum_from_py<{cpp}>(a{idx}, {ev});\n")
        elif is_span_boundary_param(typ):
            elem_cpp = self._span_elem_cpp(typ)
            out.write(f"        std::vector<{elem_cpp}> __p{idx} = "
                      f"::tpy::interop::span_from_py<{elem_cpp}>(a{idx});\n")
        elif _container_element_types(_boundary_inner(typ)) is not None:
            if self._container_has_exposed_element(_boundary_inner(typ)):
                # An exposed class/enum element renders as a bare
                # (namespace-local) C++ name that doesn't resolve in the glue's
                # namespace; let the marshaller's qualified return type drive the
                # local via `auto` (it is the same std::vector<...> the callee's
                # in-namespace signature names).
                out.write(f"        auto __p{idx} = "
                          f"{self._marshal_in_expr(typ, f'a{idx}', 0)};\n")
            else:
                cpp = boundary_cpp_type(_boundary_inner(typ))
                out.write(f"        {cpp} __p{idx} = "
                          f"{self._marshal_in_expr(typ, f'a{idx}', 0)};\n")
        else:
            cpp = boundary_cpp_type(_boundary_inner(typ))
            out.write(f"        {cpp} __p{idx} = "
                      f"::tpy::interop::from_py<{cpp}>(a{idx});\n")
        return f"__p{idx}"

    def _emit_optional_marshal_in(self, out: TextIO, idx: int, typ: TpyType,
                                  opt: TpyType, sym: str,
                                  default_expr: 'TpyExpr | None',
                                  glue_slot: 'tuple[object, int] | None' = None,
                                  decl: 'ParamDecl | None' = None,
                                  ) -> str:
        """The Optional[T] param: None (or an omitted slot whose default is
        None) is the gate, a present value marshals exactly as a T param
        does. The pointer form (`T*`, a reference T) borrows the live
        payload of an exposed class -- the same write-through alias a plain
        class param is -- or points into an owned copy of a container (the
        same copy-in a plain container param is). The value form is a
        `std::optional` of T's owned local, which converts to the callee's
        view-form param for str/bytes the way the plain owned local does.
        Only a value form can carry a non-None default: no constant of a
        reference type can be spelled."""
        a = f"a{idx}"
        pointer = not glue_binds_default(typ)
        judged = judged_of(default_expr)
        if (pointer and default_expr is not None
                and not (judged is not None and judged.has_value
                         and judged.value is None)):
            raise CodeGenError(
                f"parameter {idx}: a reference-typed Optional can only "
                f"default to None")
        if pointer and is_exposed_class(opt):
            none = f"::tpy::interop::is_none({a})"
            if default_expr is not None:
                assert glue_slot is not None
                # Its `None` lowers to a pointer local's declaration, with
                # no value expression to bind here: the null pointer that
                # declaration spells
                # (BUGS.md#glue-pointer-optional-none-default).
                self._glue_landing(default_expr, glue_slot)
                none = f"({a} == nullptr || {none})"
            cpp, tv = self._class_cpp_var(opt, sym)
            out.write(f"        {cpp} *__p{idx} = {none} ? nullptr : "
                      f"::tpy::interop::instance_payload<{cpp}>("
                      f"{a}, (::tpy::cpy::PyTypeObject *){tv});\n")
            return f"__p{idx}"
        # The `std::optional<T>` local: the value form's own, or the owned
        # copy a pointer-form CONTAINER points into.
        local = f"__p{idx}_own" if pointer else f"__p{idx}"
        got = self._marshal_in_expr(typ, a, 0)
        if self._container_has_exposed_element(opt):
            # Same reason as the plain container arm: the element's bare
            # C++ name is not visible in the glue, so the marshaller's
            # qualified return type drives the local (and spells the
            # default's slot, since `auto{...}` is not a type).
            cpp, slot = "auto", f"decltype({got})"
        else:
            cpp = slot = f"std::optional<{self._elem_cpp(opt)}>"
        if default_expr is None:
            out.write(f"        {cpp} {local} = {got};\n")
        else:
            assert glue_slot is not None
            if pointer:
                # Its `None` lowers to a pointer local's declaration, with
                # no value for the owned copy this optional holds
                # (BUGS.md#glue-pointer-optional-none-default).
                self._glue_landing(default_expr, glue_slot)
                dflt = "std::nullopt"
            else:
                dflt = self._boundary_default_expr(opt, default_expr,
                                                   self._elem_cpp(opt),
                                                   glue_slot)
            out.write(f"        {cpp} {local} = {a} ? {got} : "
                      f"{slot}{{{dflt}}};\n")
        if pointer:
            out.write(f"        auto *__p{idx} = {local} ? "
                      f"&*{local} : nullptr;\n")
        elif (default_expr is not None and is_exposed_class(opt)
              and _takes_value(decl)):
            # The local is the glue's own, as a defaulted plain slot's is:
            # a by-value parameter takes it over.
            return f"std::move(__p{idx})"
        return f"__p{idx}"

    def _param_alias_candidates(
            self, params: list[tuple[str, TpyType]]
    ) -> list[AliasCandidate]:
        """The AliasCandidate for each exposed-class param. `__p{i}` is what
        `_emit_marshal_in` binds for the class param `a{i}`: the payload
        REFERENCE for a plain class param, the payload POINTER for an
        `Optional[Cls]` one (nullable)."""
        reg = self.ctx.analyzer.registry
        out: list[AliasCandidate] = []
        for i, (_pn, t) in enumerate(params):
            opt = boundary_optional_inner(t)
            if opt is not None:
                # The value form (a value class, or under Own) is a copy with
                # no live object behind it -- never a candidate.
                if not boundary_optional_is_pointer(t) or not is_exposed_class(opt):
                    continue
                cinfo = reg.get_record_for_type(opt)
                if cinfo is not None:
                    out.append(AliasCandidate(f"__p{i}", f"a{i}", cinfo,
                                              nullable=True))
                continue
            if not is_exposed_class(t):
                continue
            cinfo = reg.get_record_for_type(_boundary_inner(t))
            if cinfo is not None:
                out.append(AliasCandidate(f"__p{i}", f"a{i}", cinfo))
        return out

    def _scoped_alias_candidates(
            self, ret_typ: TpyType,
            alias_candidates: 'list[AliasCandidate] | tuple[AliasCandidate, ...]'
    ) -> list[AliasCandidate]:
        """Filter the alias candidates down
        to those whose declared class is inheritance-related to the return
        class. Only for related classes does address equality imply "same
        object": an UNRELATED exposed class can share the returned reference's
        address (a first `_`-internal field's payload starts at offset 0 of
        its holder), so comparing it could hand back the wrong PyObject."""
        reg = self.ctx.analyzer.registry
        rinfo = reg.get_record_for_type(_boundary_inner(ret_typ))
        if rinfo is None or rinfo.is_value_type:
            # A value-type class returns by value (a prvalue -- nothing to
            # address-match, and copying is its honest semantics anyway).
            return []
        return [c for c in alias_candidates
                if c.info is rinfo
                or reg.is_subclass_of_record(c.info, rinfo)
                or reg.is_subclass_of_record(rinfo, c.info)]

    def _view_fallback_ok(self, ast_fn, ret_typ: TpyType | None,
                          params, rec_info=None) -> bool:
        """Whether this emit site gets the borrow-view fallback: the SAME
        view_safe_borrow_returns classifier that suppressed sema's copy
        warning must say every return source is identity/view-safe (the
        two-ended contract shares one answer by construction). `params`
        excludes self; `rec_info` is the receiver's record for method-family
        sites; `ast_fn` is the source-level function (None when the AST
        isn't available -- then no view path, matching a still-firing
        warning)."""
        if ast_fn is None or ret_typ is None:
            return False
        opt = boundary_optional_inner(ret_typ)
        if opt is not None:
            # `-> Optional[Cls]` in its `T*` form is the same borrow return
            # behind a None gate; the value form copies and has no view path.
            if not boundary_optional_is_pointer(ret_typ):
                return False
            ret_typ = opt
        if not is_exposed_class(ret_typ):
            return False
        reg = self.ctx.analyzer.registry
        rinfo = reg.get_record_for_type(_boundary_inner(ret_typ))
        if rinfo is None or rinfo.is_value_type or rinfo.is_nocopy:
            return False
        return view_safe_borrow_returns(
            ast_fn, boundary_alias_records(params, reg, rec_info), rinfo, reg)

    def _emit_doc_const(self, out: TextIO, name: str,
                        text: str | None) -> str:
        """Emit a docstring as a named constant and return the name to put in
        the slot (`nullptr` when there is none, which is what makes `__doc__`
        None). Named rather than inlined so a table row stays a readable row
        instead of a line of embedded prose -- the same reason CPython's own
        extensions spell their docstrings with PyDoc_STRVAR. A docstring the
        boundary cannot carry drops to `nullptr` here and is warned about by
        the validator, both keyed on `uncrossable_docstring_reason`.

        The constant must keep static storage: CPython stores `ml_doc`,
        `PyGetSetDef.doc` and `m_doc` BY POINTER (only `Py_tp_doc` is copied
        by PyType_FromSpec), so a doc moved into a function-local would
        dangle for the module's lifetime."""
        if text is None or uncrossable_docstring_reason(text) is not None:
            return "nullptr"
        lit = doc_literal(cpython_clean_doc(text))
        sep = "\n    " if "\n" in lit else " "
        out.write(f"const char {name}[] ={sep}{lit};\n")
        return name

    def _ast_records(self, cls: dict) -> "list[TpyRecord]":
        """The exposed class's source-level record, then its ancestors' --
        the MRO order every source-body lookup resolves against."""
        reg = self.ctx.analyzer.registry
        by_name = cls["records_by_name"]
        return [cls["record"]] + [
            by_name[anc.name] for anc in reg.iter_ancestor_records(cls["info"])
            if anc.name in by_name]

    def _ast_method(self, cls: dict, name: str, *,
                    property_getter: bool = False,
                    require_mutable: bool = True):
        """The source-level (TpyFunction, declaring RecordInfo) for a method
        of an exposed class (the glue's per-class loops run off RecordInfo;
        the view classifier needs the body AST). Own record first, then
        ancestors -- an inherited dunder half emitted on a derived slot
        classifies against the declaring body, mirroring
        _method_with_ancestors' MRO lookup. For a property, the MUTABLE
        getter clone (the const clone shares its return shape) -- unless
        `require_mutable` is off, for callers that only need the source body
        (a docstring) and so accept either twin, since a scalar-returning
        property carries just the readonly one."""
        reg = self.ctx.analyzer.registry
        for rec in self._ast_records(cls):
            for m in rec.methods:
                if m.name != name:
                    continue
                if property_getter:
                    if m.is_property_getter and (not require_mutable
                                                 or not m.emits_const):
                        return m, reg.get_record(rec.name)
                    continue
                if not (m.is_property_getter or m.is_property_setter):
                    return m, reg.get_record(rec.name)
        return None, None

    def _view_fallback_method(self, cls: dict, name: str,
                              ret_typ: TpyType | None, params, *,
                              property_getter: bool = False) -> bool:
        """_view_fallback_ok for a method-family emit site: classify with
        the DECLARING record's info, matching how sema built the
        alias_records that suppressed the copy warning (one construction
        rule at both ends -- an inherited half must not classify against
        the derived receiver while sema classified against the declarer).
        The runtime alias candidates stay typed by the derived receiver."""
        m, decl_info = self._ast_method(cls, name,
                                        property_getter=property_getter)
        if m is None:
            return False
        return self._view_fallback_ok(m, ret_typ, params, decl_info)

    def _emit_call_return(self, out: TextIO, ret_typ: TpyType | None,
                          call_expr: str, sym: str,
                          alias_candidates: 'tuple[AliasCandidate, ...] | list[AliasCandidate]' = (),
                          view_fallback: bool = False,
                          indent: str = "        ") -> None:
        """Emit the return of a boundary call: void -> None; an exposed class
        borrow return -> the ORIGINAL PyObject when the returned reference's
        address matches a boundary-crossed candidate (self / an exposed-class
        param -- identity and write-through preserved, and a derived instance
        crosses un-sliced), else -- when `view_fallback` (the shared
        view_safe_borrow_returns classifier said every source is
        identity/view-safe) -- a borrow VIEW of the candidate whose payload
        CONTAINS the reference (a never-reassigned field; owner keepalive,
        registry-deduped identity), else a fresh wrapping instance
        (instance_to_py); an Own[...] class return is always a fresh
        instance; else to_py. An Optional[T] return is None when absent and
        otherwise T's own return: the `T*` form is dereferenced into the
        ladder above (identity/view/copy exactly as `-> T`), the value form
        (`std::optional<T>`) goes through optional_to_py with T's leaf."""
        ind = indent
        opt = (boundary_optional_inner(ret_typ) if ret_typ is not None
               else None)
        if ret_typ is None or is_void_like_type(ret_typ):
            out.write(f"{ind}{call_expr};\n")
            out.write(f"{ind}return ::tpy::interop::none_to_py();\n")
        elif opt is not None and boundary_optional_is_pointer(ret_typ):
            out.write(f"{ind}auto *__ro = {call_expr};\n")
            out.write(f"{ind}if (__ro == nullptr) "
                      f"return ::tpy::interop::none_to_py();\n")
            self._emit_call_return(out, opt, "(*__ro)", sym,
                                   alias_candidates, view_fallback, indent)
        elif opt is not None:
            out.write(f"{ind}return "
                      f"{self._marshal_out_expr(ret_typ, call_expr, 0)};\n")
        elif is_exposed_class(ret_typ):
            _cpp, tv = self._class_cpp_var(ret_typ, sym)
            # Borrow-form returns only: an Own[...] return is a fresh value
            # and can never alias a candidate. A reference-class return
            # without Own IS the borrow form (an owned return would require
            # Own[...]), whether or not the Ref wrapper survived on this
            # FunctionInfo (a property getter's return_type is the bare
            # class); value-type classes return by value (prvalue) and are
            # excluded in _scoped_alias_candidates.
            t = ret_typ
            while isinstance(t, ReadonlyType):
                t = t.wrapped
            scoped = ([] if isinstance(t, OwnType) else
                      self._scoped_alias_candidates(ret_typ, alias_candidates))
            # The view scan is UNSCOPED (every class candidate): a field's
            # holder is typically inheritance-UNRELATED to the field's class,
            # which is exactly what the identity path's type scoping filters
            # out. Ordered after the exact matches so a candidate itself is
            # never demoted to a view of its own offset-0 first field.
            views = (list(alias_candidates)
                     if view_fallback and not isinstance(t, OwnType) else [])
            if scoped or views:
                out.write(f"{ind}auto &__r = {call_expr};\n")
                for c in scoped:
                    out.write(f"{ind}if (&__r == {c.addr}) {{ "
                              f"Py_IncRef({c.pyobj}); return {c.pyobj}; }}\n")
                for c in views:
                    out.write(f"{ind}if ({c.guard}::tpy::interop::"
                              f"within_payload(&__r, {c.addr}, {c.size}))\n")
                    out.write(f"{ind}    return ::tpy::interop::"
                              f"borrow_to_py((::tpy::cpy::PyTypeObject *)"
                              f"{tv}, __r, {c.pyobj}, {sym}__view_registry);\n")
                out.write(f"{ind}return ::tpy::interop::instance_to_py("
                          f"(::tpy::cpy::PyTypeObject *){tv}, __r);\n")
            else:
                out.write(f"{ind}return ::tpy::interop::instance_to_py("
                          f"(::tpy::cpy::PyTypeObject *){tv}, {call_expr});\n")
        elif is_exposed_enum(ret_typ):
            _cpp, ev = self._enum_cpp_var(ret_typ, sym)
            # Cast to the enum's underlying int (not long long) so enum_to_py
            # picks the signed/unsigned Py_BuildValue format -- a uint64 member
            # above INT64_MAX must cross unsigned, not wrap to a negative.
            und = enum_info_of(_boundary_inner(ret_typ)).underlying_type.to_cpp()
            out.write(f"{ind}return ::tpy::interop::enum_to_py({ev}, "
                      f"static_cast<{und}>({call_expr}));\n")
        elif _container_element_types(_boundary_inner(ret_typ)) is not None:
            out.write(f"{ind}return "
                      f"{self._marshal_out_expr(ret_typ, call_expr, 0)};\n")
        else:
            out.write(f"{ind}return ::tpy::interop::to_py({call_expr});\n")

    def _emit_boundary_catch(self, out: TextIO, reg_arg: str) -> None:
        """The shared per-wrapper exception boundary: a body-raised TPy
        exception crosses with its type+message; anything else (incl. the
        marshaller's PyErr-presetting MarshalError) flows through the generic
        catch, which preserves an already-set Python error."""
        out.write("    } catch (const ::tpy::BaseException &__e) {\n")
        out.write(f"        ::tpy::interop::set_py_err_from(__e{reg_arg});\n")
        out.write("        return nullptr;\n")
        out.write("    } catch (...) {\n")
        out.write("        if (!PyErr_Occurred())\n")
        out.write('            PyErr_SetString(PyExc_RuntimeError, '
                  '"tpy extension: unhandled error");\n')
        out.write("        return nullptr;\n")
        out.write("    }\n")

    # richcompare op -> the CPython Py_LT..Py_GE constant + which dunder
    # supplies it. __ne__ alone falls back to `not __eq__` when the record
    # defines __eq__ but not __ne__ (mirrors sema/expressions.py's own
    # __eq__-implies-__ne__ fallback for the non-exposed operator path);
    # no other direction is auto-derived.
    _COMPARE_DUNDER_OPS = (
        ("__lt__", "Py_LT"), ("__le__", "Py_LE"), ("__eq__", "Py_EQ"),
        ("__ne__", "Py_NE"), ("__gt__", "Py_GT"), ("__ge__", "Py_GE"),
    )

    def _ancestor_compare_dispatcher(self, cls: dict, sym: str) -> str | None:
        """The richcompare dispatcher symbol of the nearest exposed ancestor
        that defines any comparison dunder, or None. A derived dispatcher
        delegates the ops it doesn't resolve itself there (tp_richcompare is
        one slot; per-op delegation restores Python's per-dunder MRO lookup)."""
        reg = self.ctx.analyzer.registry
        for anc in reg.iter_ancestor_records(cls["info"]):
            if any(m in anc.methods for m, _op in self._COMPARE_DUNDER_OPS):
                return f"{sym}__{escape_cpp_name(anc.name)}__richcompare_slot"
        return None

    def _ancestor_defines(self, info, name: str) -> bool:
        """True when any ancestor record defines `name` itself (own methods
        of the MRO tail; exposed hierarchies have all-user ancestors)."""
        reg = self.ctx.analyzer.registry
        return any(name in anc.methods for anc in reg.iter_ancestor_records(info))

    def _method_with_ancestors(self, info, name: str):
        """MRO-faithful single-method lookup for a combined-slot half: own
        first, then ancestors. The generated `p-><name>(...)` call
        resolves the inherited C++ method the same way, so a derived slot can
        serve a half the class only inherits (a partial override would
        otherwise shadow the base's whole slot and lose the other half)."""
        overloads = self.ctx.analyzer.registry.get_method_overloads_with_parents(
            info, name)
        return overloads[0] if overloads else None

    def _emit_export_class_dunder_slots(self, out: TextIO, cls: dict, sym: str,
                                        reg_arg: str, cppvar: str
                                        ) -> list[tuple[str, str]]:
        """Emit repr/str/richcompare/hash wrapper functions for an exposed
        class's dunder methods and return the (slot-id, C++ expression) pairs
        to splice into the class's PyType_Slot table. A dunder the record
        doesn't define contributes no slot -- PyType_FromSpec then falls back
        to `object`'s own (identity hash, no richcompare), the same as any
        fresh heap type.
        """
        info = cls["info"]
        cpp = cls["cpp_type"]
        tv = cls["var"]
        base = f"{sym}__{escape_cpp_name(cls['simple'])}"
        slots: list[tuple[str, str]] = []

        for mname, slot_id in (("__repr__", "Py_tp_repr"), ("__str__", "Py_tp_str")):
            if mname not in info.methods:
                continue
            wname = f"{base}__{mname.strip('_')}_slot"
            slots.append((slot_id, wname))
            out.write(f"PyObject *{wname}(PyObject *self) {{\n")
            out.write("    try {\n")
            call = f"{cppvar}->p->{mname}()"
            self._emit_call_return(out, info.methods[mname][0].return_type, call, sym)
            self._emit_boundary_catch(out, reg_arg)
            out.write("}\n\n")

        compare_defined = [m for m, _op in self._COMPARE_DUNDER_OPS
                           if m in info.methods]
        anc = self._ancestor_compare_dispatcher(cls, sym)
        if compare_defined:
            wname = f"{base}__richcompare_slot"
            slots.append(("Py_tp_richcompare", wname))
            out.write(f"PyObject *{wname}(PyObject *self, PyObject *other, "
                      f"int op) {{\n")
            # tp_richcompare is one slot for all six ops, so a derived class
            # defining SOME ops would otherwise shadow the base's dispatcher
            # for the rest. Route the ops this class doesn't resolve itself to
            # the nearest ancestor dispatcher up front -- before this class's
            # operand-type guard, so the ancestor applies its own (wider)
            # operand check, mirroring Python's per-dunder MRO lookup.
            # __ne__ is resolved here (as !__eq__) only when no ancestor
            # defines an explicit __ne__ -- Python's MRO would dispatch != to
            # that ancestor's real body, not to a negation of the (possibly
            # overridden) __eq__; object.__ne__'s auto-derivation applies only
            # when no class in the MRO defines __ne__ itself.
            ne_own = "__ne__" in info.methods or (
                "__eq__" in info.methods
                and not self._ancestor_defines(info, "__ne__"))
            if anc is not None:
                own_ops = [opconst for opname, opconst
                           in self._COMPARE_DUNDER_OPS
                           if opname in info.methods
                           or (opname == "__ne__" and ne_own)]
                out.write("    switch (op) {\n")
                out.write(f"    {' '.join(f'case {oc}:' for oc in own_ops)}\n")
                out.write("        break;\n")
                out.write("    default:\n")
                out.write(f"        return {anc}(self, other, op);\n")
                out.write("    }\n")
            out.write("    auto *__ot = Py_TYPE(other);\n")
            out.write(f"    if (__ot != (::tpy::cpy::PyTypeObject *){tv} && "
                      f"PyType_IsSubtype(__ot, (::tpy::cpy::PyTypeObject *){tv}) "
                      f"== 0)\n")
            out.write("        return ::tpy::interop::notimplemented_to_py();\n")
            out.write("    try {\n")
            out.write(f"        auto &__self = *{cppvar}->p;\n")
            out.write(f"        auto &__other = *reinterpret_cast<"
                      f"::tpy::interop::Instance<{cpp}> *>(other)->p;\n")
            out.write("        switch (op) {\n")
            for opname, opconst in self._COMPARE_DUNDER_OPS:
                out.write(f"        case {opconst}:\n")
                if opname in info.methods:
                    out.write(f"            return ::tpy::interop::to_py("
                              f"__self.{opname}(__other));\n")
                elif opname == "__ne__" and ne_own and "__eq__" in info.methods:
                    out.write("            return ::tpy::interop::to_py("
                              "!__self.__eq__(__other));\n")
                else:
                    out.write("            return "
                              "::tpy::interop::notimplemented_to_py();\n")
            out.write("        default:\n")
            out.write("            return ::tpy::interop::notimplemented_to_py();\n")
            out.write("        }\n")
            self._emit_boundary_catch(out, reg_arg)
            out.write("}\n\n")

        if "__hash__" in info.methods:
            wname = f"{base}__hash_slot"
            slots.append(("Py_tp_hash", wname))
            out.write(f"Py_ssize_t {wname}(PyObject *self) {{\n")
            out.write("    try {\n")
            out.write(f"        return ::tpy::interop::hash_to_py_hash_t("
                      f"static_cast<std::uint64_t>("
                      f"{cppvar}->p->__hash__()));\n")
            out.write("    } catch (const ::tpy::BaseException &__e) {\n")
            out.write(f"        ::tpy::interop::set_py_err_from(__e{reg_arg});\n")
            out.write("        return -1;\n")
            out.write("    } catch (...) {\n")
            out.write("        if (!PyErr_Occurred())\n")
            out.write('            PyErr_SetString(PyExc_RuntimeError, '
                      '"tpy extension: __hash__ failed");\n')
            out.write("        return -1;\n")
            out.write("    }\n}\n\n")
            # PyType_Ready inherits tp_hash and tp_richcompare only as a PAIR
            # (both-NULL), so an own __hash__ with no own comparisons would
            # silently block the ancestor's comparisons from inheriting --
            # wire the ancestor dispatcher explicitly to keep them (its own
            # operand guard already admits subtype instances).
            if not compare_defined and anc is not None:
                slots.append(("Py_tp_richcompare", anc))
        elif compare_defined:
            # Any richcompare dunder without __hash__: the type becomes
            # unhashable. This mirrors PyType_Ready's OWN behavior for a
            # heap type built via PyType_FromSpec -- it nulls the hash
            # whenever tp_richcompare is populated at all, regardless of
            # which comparison op populated it (there is no per-dunder-name
            # introspection available at the C level, unlike a Python
            # class-statement's type_new, which specifically checks for an
            # `__eq__` key in the class dict). So this is NOT the same rule
            # as plain Python's -- a class overriding only __lt__ stays
            # hashable in plain Python but becomes unhashable once exposed
            # (verified empirically: PyObject_HashNotImplemented need not
            # even be wired here for the type to end up unhashable, since
            # PyType_Ready does it regardless of this slot table). Explicit
            # wiring here is for clarity/consistency, not because it's what
            # causes the unhashability. Acknowledged, unavoidable divergence
            # -- see docs/CPYTHON_INTEROP.md.
            slots.append(("Py_tp_hash", "PyObject_HashNotImplemented"))

        return slots

    def _value_in_decl_expr(self, typ: TpyType, src: str, sym: str) -> tuple[str, str]:
        """The local's C++ declaration type and marshal expression for a single
        incoming value (scalar/exposed-class/exposed-enum -- containers/Span
        don't reach here). Shared by an operator dunder's non-self operand and a
        getset field setter. An exposed-class value binds a reference to the
        live embedded payload with the access the record's own `Cls&` param
        takes (no copy; a const one binds to it too); a scalar/enum value is a fresh owned value, like a normal
        @export function param. (For a getset field setter the exposed-class arm
        is reached only by an immutable value-type field, where the copy-in is
        sound; a mutable reference-class field is sema-rejected.)"""
        opt = boundary_optional_inner(typ)
        if opt is not None:
            # A value-form Optional field: `std::optional<T>` storage, the
            # None gate in front of T's leaf. (The pointer form never
            # reaches here: a slot refuses it, a field is sema-rejected.)
            return (f"std::optional<{self._elem_cpp(opt)}> ",
                    self._marshal_in_expr(typ, src, 0))
        if is_exposed_class(typ):
            cpp, tv = self._class_cpp_var(typ, sym)
            return (f"{cpp} &",
                    f"*::tpy::interop::instance_payload<{cpp}>("
                    f"{src}, (::tpy::cpy::PyTypeObject *){tv})")
        if is_exposed_enum(typ):
            cpp, ev = self._enum_cpp_var(typ, sym)
            return f"{cpp} ", f"::tpy::interop::enum_from_py<{cpp}>({src}, {ev})"
        cpp = boundary_cpp_type(_boundary_inner(typ))
        return f"{cpp} ", f"::tpy::interop::from_py<{cpp}>({src})"

    def _value_out_expr(self, call_expr: str, ret_typ: TpyType | None, sym: str) -> str:
        """The C++ expression producing the PyObject* for a single outgoing
        value -- an expression-form mirror of `_emit_call_return`'s dispatch,
        used where the caller needs a bare `return <expr>;` rather than a
        multi-line statement emitter: the getset field getter. (Its
        exposed-class arm is reached only by an immutable value-type field,
        which copies out; a mutable reference-class field crosses as a
        borrow-view getset or is sema-rejected.)"""
        if boundary_optional_inner(ret_typ) is not None:
            # A value-form Optional field read: the field is an lvalue, so
            # the forwarding leaf binds a reference and T copies out.
            return self._marshal_out_expr(ret_typ, call_expr, 0)
        if ret_typ is not None and is_exposed_class(ret_typ):
            _cpp, tv = self._class_cpp_var(ret_typ, sym)
            return (f"::tpy::interop::instance_to_py("
                    f"(::tpy::cpy::PyTypeObject *){tv}, {call_expr})")
        if ret_typ is not None and is_exposed_enum(ret_typ):
            _cpp, ev = self._enum_cpp_var(ret_typ, sym)
            und = enum_info_of(_boundary_inner(ret_typ)).underlying_type.to_cpp()
            return f"::tpy::interop::enum_to_py({ev}, static_cast<{und}>({call_expr}))"
        if _container_element_types(_boundary_inner(ret_typ)) is not None:
            return self._marshal_out_expr(ret_typ, call_expr, 0)
        return f"::tpy::interop::to_py({call_expr})"

    def _emit_export_class_binary_op(self, out: TextIO, cls: dict, sym: str,
                                     reg_arg: str, dunder: str, slot_id: str,
                                     reflected: str | None) -> tuple[str, str] | None:
        """Emit one nb_* wrapper for a binary arithmetic dunder (forward
        `dunder`, e.g. `__add__`, plus its `reflected` counterpart, e.g.
        `__radd__`, if the record defines it) -- `__pow__`/`__rpow__` included
        (CPython's nb_power is ternary; the wrapper rejects a non-None `mod`,
        matching a type that doesn't support 3-arg `pow`). Returns None if the
        record defines neither dunder.

        `a op b`: CPython invokes this wrapper whenever EITHER operand's type
        registers this slot, with the SAME (a, b) order regardless of which
        side is `self` -- so the wrapper checks a's type for the forward call
        and b's type for the reflected one, downgrading a wrong-typed operand
        (a TypeError from the marshaller) to NotImplemented rather than
        raising, so CPython can fall through to the other side / the standard
        "unsupported operand type(s)" error.
        """
        info = cls["info"]
        cpp = cls["cpp_type"]
        tv = cls["var"]
        # Emit only when the class ITSELF defines a half (full inheritance
        # keeps the base's slot); each emitted half then resolves
        # MRO-faithfully, so a partial override still serves the inherited
        # other half instead of shadowing it behind NotImplemented.
        if dunder not in info.methods and (
                reflected is None or reflected not in info.methods):
            return None
        fwd_m = self._method_with_ancestors(info, dunder)
        rev_m = (self._method_with_ancestors(info, reflected)
                 if reflected is not None else None)
        base = f"{sym}__{escape_cpp_name(cls['simple'])}"
        wname = f"{base}__{dunder.strip('_')}_slot"
        is_pow = dunder == "__pow__"
        sig = (f"PyObject *{wname}(PyObject *a, PyObject *b, PyObject *mod)"
               if is_pow else f"PyObject *{wname}(PyObject *a, PyObject *b)")
        out.write(f"{sig} {{\n")
        if is_pow:
            # 3-arg pow(a, b, mod): reject a real modulus (not supported),
            # matching CPython's own NotImplemented convention for a type
            # whose nb_power doesn't implement the ternary form.
            out.write("    if (mod != &_Py_NoneStruct)\n")
            out.write("        return ::tpy::interop::notimplemented_to_py();\n")
        out.write("    try {\n")

        def branch(operand_var: str, self_var: str, meth: str, m) -> None:
            operand_type = m.params[0].type
            ret_typ = m.return_type
            out.write(f"        if (Py_TYPE({self_var}) == "
                      f"(::tpy::cpy::PyTypeObject *){tv} || PyType_IsSubtype("
                      f"Py_TYPE({self_var}), (::tpy::cpy::PyTypeObject *){tv}"
                      f") != 0) {{\n")
            out.write("            try {\n")
            decl, expr = self._value_in_decl_expr(operand_type, operand_var, sym)
            out.write(f"                {decl}__other = {expr};\n")
            recv = (f"(*reinterpret_cast<::tpy::interop::Instance<{cpp}> *>"
                    f"({self_var})->p)")
            call = (f"reinterpret_cast<::tpy::interop::Instance<{cpp}> *>"
                    f"({self_var})->p->{meth}(__other)")
            # Per-branch candidates: the branch's receiver + its class-typed
            # operand (both live boundary-crossed PyObjects; the classifier's
            # alias_records is the same receiver+params set).
            candidates = [AliasCandidate(recv, self_var, info)]
            if is_exposed_class(operand_type):
                oinfo = self.ctx.analyzer.registry.get_record_for_type(
                    _boundary_inner(operand_type))
                if oinfo is not None:
                    candidates.append(AliasCandidate("__other", operand_var, oinfo))
            self._emit_call_return(
                out, ret_typ, call, sym, candidates,
                view_fallback=self._view_fallback_method(
                    cls, meth, ret_typ,
                    [(p.name, p.type) for p in m.params]),
                indent=" " * 16)
            out.write("            } catch (const ::tpy::interop::MarshalError &) {\n")
            out.write("                if (!PyErr_ExceptionMatches(PyExc_TypeError)) "
                      "return nullptr;\n")
            out.write("                PyErr_Clear();\n")
            out.write("            }\n")
            out.write("        }\n")

        if fwd_m is not None:
            branch("b", "a", dunder, fwd_m)
        if rev_m is not None:
            branch("a", "b", reflected, rev_m)
        out.write("        return ::tpy::interop::notimplemented_to_py();\n")
        self._emit_boundary_catch(out, reg_arg)
        out.write("}\n\n")
        return slot_id, wname

    def _emit_export_class_unary_op(self, out: TextIO, cls: dict, sym: str,
                                    reg_arg: str, cppvar: str, dunder: str,
                                    slot_id: str) -> tuple[str, str] | None:
        """Emit one nb_* wrapper for a unary arithmetic dunder (__pos__/
        __neg__/__invert__); reuses the same call/return shape as repr/str
        (unaryfunc, no operand to marshal). Returns None if undefined."""
        info = cls["info"]
        if dunder not in info.methods:
            return None
        base = f"{sym}__{escape_cpp_name(cls['simple'])}"
        wname = f"{base}__{dunder.strip('_')}_slot"
        m = info.methods[dunder][0]
        out.write(f"PyObject *{wname}(PyObject *self) {{\n")
        out.write("    try {\n")
        call = f"{cppvar}->p->{dunder}()"
        self._emit_call_return(
            out, m.return_type, call, sym,
            [AliasCandidate(f"(*{cppvar}->p)", "self", info)],
            view_fallback=self._view_fallback_method(
                cls, dunder, m.return_type, []))
        self._emit_boundary_catch(out, reg_arg)
        out.write("}\n\n")
        return slot_id, wname

    def _emit_export_class_inplace_op(self, out: TextIO, cls: dict, sym: str,
                                      reg_arg: str, cppvar: str, dunder: str,
                                      slot_id: str) -> tuple[str, str] | None:
        """Emit one nb_inplace_* wrapper for an in-place arithmetic dunder
        (__iadd__/...). TPy already requires these to mutate self and return
        self (`CONST_PARAMS_METHODS` in typesys.py rejects any other return
        shape at registration, export or not), so the wrapper always hands
        back the same `self` (a fresh reference) rather than marshalling a
        return value. A wrong-typed operand downgrades to NotImplemented,
        like the forward/reflected binary case."""
        info = cls["info"]
        if dunder not in info.methods:
            return None
        base = f"{sym}__{escape_cpp_name(cls['simple'])}"
        wname = f"{base}__{dunder.strip('_')}_slot"
        operand_type = info.methods[dunder][0].params[0].type
        out.write(f"PyObject *{wname}(PyObject *self, PyObject *other) {{\n")
        out.write("    try {\n")
        decl, expr = self._value_in_decl_expr(operand_type, "other", sym)
        out.write(f"        {decl}__other = {expr};\n")
        out.write(f"        {cppvar}->p->{dunder}(__other);\n")
        out.write("        Py_IncRef(self);\n")
        out.write("        return self;\n")
        out.write("    } catch (const ::tpy::interop::MarshalError &) {\n")
        out.write("        if (!PyErr_ExceptionMatches(PyExc_TypeError)) return nullptr;\n")
        out.write("        PyErr_Clear();\n")
        out.write("        return ::tpy::interop::notimplemented_to_py();\n")
        self._emit_boundary_catch(out, reg_arg)
        out.write("}\n\n")
        return slot_id, wname

    def _emit_export_class_operator_slots(self, out: TextIO, cls: dict, sym: str,
                                          reg_arg: str, cppvar: str
                                          ) -> list[tuple[str, str]]:
        """Emit the arithmetic/ordering operator group: binary (forward +
        reflected), unary, and in-place dunders -> Py_nb_* slots. Returns the
        (slot-id, C++ expression) pairs to splice into the
        class's PyType_Slot table."""
        slots: list[tuple[str, str]] = []
        for dunder, (slot_id, reflected) in _NB_BINARY_OPS.items():
            r = self._emit_export_class_binary_op(
                out, cls, sym, reg_arg, dunder, slot_id, reflected)
            if r is not None:
                slots.append(r)
        for dunder, slot_id in _NB_UNARY_OPS.items():
            r = self._emit_export_class_unary_op(
                out, cls, sym, reg_arg, cppvar, dunder, slot_id)
            if r is not None:
                slots.append(r)
        for dunder, slot_id in _NB_INPLACE_OPS.items():
            r = self._emit_export_class_inplace_op(
                out, cls, sym, reg_arg, cppvar, dunder, slot_id)
            if r is not None:
                slots.append(r)
        return slots

    def _emit_export_class_len(self, out: TextIO, cls: dict, sym: str,
                               reg_arg: str, cppvar: str) -> list[tuple[str, str]]:
        """Emit the __len__ wrapper (lenfunc), wired to BOTH Py_mp_length and
        Py_sq_length (one wrapper, two slot entries) -- matching how CPython
        wires a plain `class C: def __len__(self): ...` (`len(x)` prefers
        mp_length but sq_length backs older sequence-protocol call sites)."""
        info = cls["info"]
        if "__len__" not in info.methods:
            return []
        base = f"{sym}__{escape_cpp_name(cls['simple'])}"
        wname = f"{base}__len_slot"
        out.write(f"Py_ssize_t {wname}(PyObject *self) {{\n")
        out.write("    try {\n")
        out.write(f"        return static_cast<Py_ssize_t>("
                  f"{cppvar}->p->__len__());\n")
        out.write("    } catch (const ::tpy::BaseException &__e) {\n")
        out.write(f"        ::tpy::interop::set_py_err_from(__e{reg_arg});\n")
        out.write("        return -1;\n")
        out.write("    } catch (...) {\n")
        out.write("        if (!PyErr_Occurred())\n")
        out.write('            PyErr_SetString(PyExc_RuntimeError, '
                  '"tpy extension: __len__ failed");\n')
        out.write("        return -1;\n")
        out.write("    }\n}\n\n")
        return [("Py_mp_length", wname), ("Py_sq_length", wname)]

    def _emit_export_class_getitem(self, out: TextIO, cls: dict, sym: str,
                                   reg_arg: str, cppvar: str
                                   ) -> tuple[str, str] | None:
        """Emit __getitem__ -> Py_mp_subscript (binaryfunc: self, key). No
        NotImplemented downgrade on a wrong-typed key -- unlike an arithmetic
        operator, subscripting has no reflected/fallback side, so the
        marshaller's TypeError (already set) just propagates through the
        generic catch. `__getitem__(self, s: slice)` (slicing) is out of
        scope; the key marshals as whatever single type the dunder declares."""
        info = cls["info"]
        if "__getitem__" not in info.methods:
            return None
        m = info.methods["__getitem__"][0]
        key_type = m.params[0].type
        base = f"{sym}__{escape_cpp_name(cls['simple'])}"
        wname = f"{base}__getitem_slot"
        out.write(f"PyObject *{wname}(PyObject *self, PyObject *key) {{\n")
        out.write("    try {\n")
        decl, expr = self._value_in_decl_expr(key_type, "key", sym)
        out.write(f"        {decl}__key = {expr};\n")
        call = f"{cppvar}->p->__getitem__(__key)"
        candidates = [AliasCandidate(f"(*{cppvar}->p)", "self", cls["info"])]
        if is_exposed_class(key_type):
            kinfo = self.ctx.analyzer.registry.get_record_for_type(
                _boundary_inner(key_type))
            if kinfo is not None:
                candidates.append(AliasCandidate("__key", "key", kinfo))
        params = [(p.name, p.type) for p in m.params]
        self._emit_call_return(
            out, m.return_type, call, sym, candidates,
            view_fallback=self._view_fallback_method(
                cls, "__getitem__", m.return_type, params))
        self._emit_boundary_catch(out, reg_arg)
        out.write("}\n\n")
        return "Py_mp_subscript", wname

    def _emit_export_class_ass_subscript(self, out: TextIO, cls: dict, sym: str,
                                         reg_arg: str, cppvar: str
                                         ) -> tuple[str, str] | None:
        """Emit __setitem__/__delitem__ -> ONE Py_mp_ass_subscript wrapper
        (objobjargproc: self, key, value); CPython calls this with value ==
        nullptr for `del obj[k]`. Emitted whenever either dunder is defined
        by the class ITSELF (a class inheriting both keeps the base's slot);
        each half then resolves MRO-faithfully, so a partial override still
        serves the inherited other half instead of shadowing it. A half
        defined nowhere in the hierarchy raises the same TypeError CPython
        itself gives a type without it."""
        info = cls["info"]
        if ("__setitem__" not in info.methods
                and "__delitem__" not in info.methods):
            return None
        set_m = self._method_with_ancestors(info, "__setitem__")
        del_m = self._method_with_ancestors(info, "__delitem__")
        base = f"{sym}__{escape_cpp_name(cls['simple'])}"
        wname = f"{base}__ass_subscript_slot"
        out.write(f"int {wname}(PyObject *self, PyObject *key, PyObject *value) {{\n")
        out.write("    try {\n")
        out.write("        if (value == nullptr) {\n")
        if del_m is not None:
            key_type = del_m.params[0].type
            decl, expr = self._value_in_decl_expr(key_type, "key", sym)
            out.write(f"            {decl}__key = {expr};\n")
            out.write(f"            {cppvar}->p->__delitem__(__key);\n")
            out.write("            return 0;\n")
        else:
            out.write('            PyErr_SetString(PyExc_TypeError, '
                      '"object doesn\'t support item deletion");\n')
            out.write("            return -1;\n")
        out.write("        }\n")
        if set_m is not None:
            key_type, val_type = (p.type for p in set_m.params[:2])
            kdecl, kexpr = self._value_in_decl_expr(key_type, "key", sym)
            vdecl, vexpr = self._value_in_decl_expr(val_type, "value", sym)
            out.write(f"        {kdecl}__key = {kexpr};\n")
            out.write(f"        {vdecl}__value = {vexpr};\n")
            out.write(f"        {cppvar}->p->__setitem__(__key, __value);\n")
            out.write("        return 0;\n")
        else:
            out.write('        PyErr_SetString(PyExc_TypeError, '
                      '"object does not support item assignment");\n')
            out.write("        return -1;\n")
        out.write("    } catch (const ::tpy::BaseException &__e) {\n")
        out.write(f"        ::tpy::interop::set_py_err_from(__e{reg_arg});\n")
        out.write("        return -1;\n")
        out.write("    } catch (...) {\n")
        out.write("        if (!PyErr_Occurred())\n")
        out.write('            PyErr_SetString(PyExc_RuntimeError, '
                  '"tpy extension: item assignment failed");\n')
        out.write("        return -1;\n")
        out.write("    }\n}\n\n")
        return "Py_mp_ass_subscript", wname

    def _emit_export_class_contains(self, out: TextIO, cls: dict, sym: str,
                                    reg_arg: str, cppvar: str
                                    ) -> tuple[str, str] | None:
        """Emit __contains__ -> Py_sq_contains (objobjproc: self, value ->
        -1/0/1). Omitted entirely when undefined -- `in` then falls back to
        CPython's own iterate-via-tp_iter behavior (PySequence_Contains),
        free once __iter__/__next__ are wired, so no explicit fallback code
        is needed here."""
        info = cls["info"]
        if "__contains__" not in info.methods:
            return None
        value_type = info.methods["__contains__"][0].params[0].type
        base = f"{sym}__{escape_cpp_name(cls['simple'])}"
        wname = f"{base}__contains_slot"
        out.write(f"int {wname}(PyObject *self, PyObject *value) {{\n")
        out.write("    try {\n")
        decl, expr = self._value_in_decl_expr(value_type, "value", sym)
        out.write(f"        {decl}__v = {expr};\n")
        out.write(f"        return {cppvar}->p->__contains__(__v) ? 1 : 0;\n")
        out.write("    } catch (const ::tpy::BaseException &__e) {\n")
        out.write(f"        ::tpy::interop::set_py_err_from(__e{reg_arg});\n")
        out.write("        return -1;\n")
        out.write("    } catch (...) {\n")
        out.write("        if (!PyErr_Occurred())\n")
        out.write('            PyErr_SetString(PyExc_RuntimeError, '
                  '"tpy extension: __contains__ failed");\n')
        out.write("        return -1;\n")
        out.write("    }\n}\n\n")
        return "Py_sq_contains", wname

    def _emit_export_class_next(self, out: TextIO, cls: dict, sym: str,
                                reg_arg: str, cppvar: str
                                ) -> tuple[str, str] | None:
        """Emit __next__ -> Py_tp_iternext (iternextfunc/unaryfunc shape).
        `__next__` is implicitly `@error_return(StopIteration)`
        (`implicit_error_return`, applied at method registration), so the
        compiled method returns `std::expected<T, StopIteration>` rather
        than throwing on exhaustion -- unwrap it directly (`set_py_err_from`
        on the StopIteration value, no try/catch needed for that path)
        rather than reusing `_emit_boundary_catch`'s catch-a-thrown-exception
        shape, which does not apply here."""
        info = cls["info"]
        if "__next__" not in info.methods:
            return None
        ret_typ = info.methods["__next__"][0].return_type
        base = f"{sym}__{escape_cpp_name(cls['simple'])}"
        wname = f"{base}__next_slot"
        out.write(f"PyObject *{wname}(PyObject *self) {{\n")
        out.write("    try {\n")
        # `__e`, not `__r`: the identity/view scan below binds `__r` itself.
        out.write(f"        auto __e = {cppvar}->p->__next__();\n")
        out.write("        if (!__e.has_value()) {\n")
        out.write(f"            ::tpy::interop::set_py_err_from(__e.error(){reg_arg});\n")
        out.write("            return nullptr;\n")
        out.write("        }\n")
        # A borrow-form return is stored through val_or_ref (std::expected
        # can't hold T&) -- unwrap to the T& before marshalling; the T& then
        # takes the same identity/view/copy dispatch as every other borrow
        # return (marshalling the wrapper itself would let instance_to_py's
        # by-value template swallow it: payload = reinterpreted pointer
        # bytes).
        call = ("__e.value().get()"
                if error_return_uses_borrow_slot(ret_typ)
                else "std::move(__e).value()")
        self._emit_call_return(
            out, ret_typ, call, sym,
            [AliasCandidate(f"(*{cppvar}->p)", "self", info)],
            view_fallback=self._view_fallback_method(
                cls, "__next__", ret_typ, []))
        self._emit_boundary_catch(out, reg_arg)
        out.write("}\n\n")
        return "Py_tp_iternext", wname

    def _emit_export_class_iter(self, out: TextIO, cls: dict, sym: str,
                                reg_arg: str, cppvar: str
                                ) -> tuple[str, str] | None:
        """Emit __iter__ -> Py_tp_iter (unaryfunc shape), through
        `_emit_call_return` with the receiver as an alias candidate: the
        canonical `return self` iterator crosses as the SAME PyObject -- a
        copied iterator would be silently restartable and interleaved
        next(obj) would diverge. An Own[...] return (a fresh iterator
        object) takes the usual fresh-instance path."""
        info = cls["info"]
        if "__iter__" not in info.methods:
            return None
        base = f"{sym}__{escape_cpp_name(cls['simple'])}"
        wname = f"{base}__iter_slot"
        out.write(f"PyObject *{wname}(PyObject *self) {{\n")
        out.write("    try {\n")
        out.write(f"        auto &__self = *{cppvar}->p;\n")
        self._emit_call_return(out, info.methods["__iter__"][0].return_type,
                               "__self.__iter__()", sym,
                               [AliasCandidate("__self", "self", info)],
                               view_fallback=self._view_fallback_method(
                                   cls, "__iter__",
                                   info.methods["__iter__"][0].return_type,
                                   []))
        self._emit_boundary_catch(out, reg_arg)
        out.write("}\n\n")
        return "Py_tp_iter", wname

    def _emit_export_class_container_slots(self, out: TextIO, cls: dict, sym: str,
                                           reg_arg: str, cppvar: str
                                           ) -> list[tuple[str, str]]:
        """Emit the container-protocol group: __len__, __getitem__,
        __setitem__/__delitem__, __contains__, __iter__, __next__ ->
        Py_mp_*/Py_sq_*/Py_tp_iter*. Returns the (slot-id, C++ expression)
        pairs to splice into the class's PyType_Slot table."""
        slots: list[tuple[str, str]] = []
        slots += self._emit_export_class_len(out, cls, sym, reg_arg, cppvar)
        for fn in (self._emit_export_class_getitem,
                  self._emit_export_class_ass_subscript,
                  self._emit_export_class_contains,
                  self._emit_export_class_next,
                  self._emit_export_class_iter):
            r = fn(out, cls, sym, reg_arg, cppvar)
            if r is not None:
                slots.append(r)
        return slots

    def _decls_by_name(self, fi: 'FunctionInfo | None') -> 'dict[str, ParamDecl]':
        """The parameters of `fi` as declared (`param_decls`), by name; none
        for a signature with no FunctionInfo."""
        if fi is None:
            return {}
        return {d.name: d for d in param_decls(fi, self.ctx.analyzer.registry)}

    def _init_signature(self, info: 'RecordInfo'
                        ) -> 'tuple[list, str | None, object, int, FunctionInfo | None]':
        """An exposed class's `tp_init` parameters (`self` dropped), the
        class declaring them (None for its own), the glue slot owner of
        their defaults, the index of its first parameter and the
        FunctionInfo declaring them (None when only the registration-copied
        signature is known)."""
        if "__init__" in info.methods:
            init_fi = info.methods["__init__"][0]
            init_params = [p for p in init_fi.params if p.name != "self"]
            init_skip = len(init_fi.params) - len(init_params)
            init_slots = init_fi.body if init_fi.body is not None else info
            return init_params, None, init_slots, init_skip, init_fi
        if info.inherits_init_from is not None:
            # Ctor inheritance: no own __init__, so the signature comes from
            # the ancestor that declared it (the C++ record inherits the ctor
            # via `using Base::Base`, so the placement-new call matches). Read
            # the ancestor's ParamInfo rather than the registration-copied
            # `init_params` 3-tuples: those carry the default but not the
            # keyword-only / positional-only forms the unpack needs.
            return self._inherited_init(info)
        return [], None, info, 0, None

    def _wrapped_methods(self, info: 'RecordInfo'
                         ) -> 'Iterator[tuple[str, object]]':
        """Each instance method an exposed class's method table wraps: its
        first overload, dunders excluded (the supported ones are type
        slots, the rest do not cross)."""
        for mname, overloads in info.methods.items():
            if is_dunder(mname):
                continue
            yield mname, overloads[0]

    def glue_default_uses(self, module: TpyModule, module_name: str
                          ) -> 'Iterator[DefaultUse]':
        """The defaults the glue binds an omitted argument to
        (`_boundary_default_expr`), in the order it prints them: each
        exported function's, then each exposed class's constructor's and
        wrapped methods'."""
        call_ns = self.ctx.module_name
        sites: list[tuple[TpyType, object, tuple[object, int]]] = []
        for fn in (f for f in module.functions if f.exposed_to_host):
            fn_params = registered_params(self.ctx.analyzer.registry, fn)
            sites.extend((ptype, fn_params[i].default_expr, (fn, i))
                         for i, (_pn, ptype) in enumerate(fn.params))
        for cls in self._exposed_classes(module, module_name, call_ns):
            info = cls["info"]
            init_params, _owner, init_slots, init_skip, _fi = self._init_signature(info)
            sites.extend((p.type, p.default_expr, (init_slots, init_skip + i))
                         for i, p in enumerate(init_params))
            for _mname, m in self._wrapped_methods(info):
                mparams = [p for p in m.params if p.name != "self"]
                skip = len(m.params) - len(mparams)
                sites.extend((p.type, p.default_expr, (m.body, skip + i))
                             for i, p in enumerate(mparams))
        seen: set[int] = set()
        for typ, default_expr, slot in sites:
            if default_expr is None or not glue_binds_default(typ):
                continue
            landing = self._glue_landing(default_expr, slot)
            # An inherited constructor's slot serves every exposed subclass.
            if id(landing) in seen:
                continue
            seen.add(id(landing))
            yield DefaultUse(default_expr, landing.slot, SlotKind.GLUE,
                             slot[0], slot[1], landing, DefaultSite.GLUE)

    def _emit_exposed_class(self, out: TextIO, cls: dict, sym: str,
                            reg_arg: str) -> None:
        """Emit one exposed class's method/getset wrappers, the slot tables, and
        the PyType_Spec. The type is created at PyInit_ (see generate_extension_
        glue); instances embed the TPy payload after the PyObject header
        (tpy::interop::Instance<T>)."""
        info = cls["info"]
        cpp = cls["cpp_type"]
        cppvar = f"reinterpret_cast<::tpy::interop::Instance<{cpp}> *>(self)"

        # tp_init: marshal __init__ args, then (destroy any prior payload and)
        # placement-new the embedded one. tp_init can run more than once (an
        # explicit `obj.__init__(...)`); the `initialized` flag drives the
        # destroy-before-reinit so a re-init doesn't overwrite a live payload
        # (which would leak its non-trivial fields). Args are marshalled before
        # the destroy, so a marshalling failure leaves the existing payload
        # intact. `initialized` is cleared across the rebuild so a throwing
        # constructor can't leave tp_dealloc to double-destroy.
        init_params, init_owner, init_slots, init_skip, init_fi = self._init_signature(info)
        n_init = len(init_params)
        init_fn = f"{sym}__{escape_cpp_name(cls['simple'])}_init"
        kw_param = "kwargs" if n_init else ""
        out.write(f"int {init_fn}(PyObject *self, PyObject *args, "
                  f"PyObject *{kw_param}) {{\n")
        if cls["basetype"]:
            # BASETYPE (required to be another exposed class's tp_base) also
            # legalizes a Python-side `class Mine(mymod.Cls)` statement; its
            # inherited tp_init would placement-new a payload the C++ side
            # never dispatches to Python overrides on, so reject the subclass
            # loudly at instantiation. Exposed TPy subclasses never enter:
            # each has its own tp_init guarded against its own type.
            out.write(f"    if (Py_TYPE(self) != "
                      f"(::tpy::cpy::PyTypeObject *){cls['var']}) {{\n")
            out.write(f'        PyErr_SetString(PyExc_TypeError, '
                      f'"Python-defined subclasses of exposed class '
                      f'\'{cls["py_name"]}\' are not supported");\n')
            out.write("        return -1;\n    }\n")
        if n_init:
            # CPython names a bound callable by its QUALIFIED name in argument
            # errors (`Pair.__init__() missing ...`), and this label feeds both
            # the format string's `:name` suffix and require_kwonly's message.
            self._emit_arg_unpack(
                out, init_params, "-1",
                f"{init_owner or cls['simple']}.__init__")
        out.write(f"    auto *__inst = {cppvar};\n")
        # A borrow view's storage belongs to its owner; re-constructing it in
        # place would write into unused view storage (silently wrong), so an
        # explicit `view.__init__(...)` is rejected loudly.
        out.write("    if (__inst->owner != nullptr) {\n")
        out.write('        PyErr_SetString(PyExc_TypeError, "cannot __init__ '
                  'a borrowed field view");\n')
        out.write("        return -1;\n    }\n")
        out.write("    try {\n")
        init_decls = self._decls_by_name(init_fi)
        argtoks = [self._emit_marshal_in(out, i, p.type, sym, p.default_expr,
                                         (init_slots, init_skip + i),
                                         init_decls.get(p.name))
                   for i, p in enumerate(init_params)]
        # Re-init destroys + reconstructs the payload IN PLACE; a live borrow
        # view of one of its fields would silently observe the replacement
        # (CPython's re-__init__ rebinds attributes, leaving old references
        # intact) -- reject loudly, mirroring the view-side guard above.
        out.write("        if (__inst->initialized && ::tpy::interop::"
                  "has_views_into(__inst->p, sizeof(*__inst->p), "
                  f"{sym}__view_registry)) {{\n")
        out.write('            PyErr_SetString(PyExc_TypeError, "cannot '
                  '__init__ an instance while borrow views of its fields '
                  'are alive");\n')
        out.write("            return -1;\n        }\n")
        out.write("        if (__inst->initialized) { __inst->initialized = "
                  "false; ::std::destroy_at(&__inst->storage); }\n")
        out.write(f"        new (&__inst->storage) {cpp}({', '.join(argtoks)});\n")
        out.write("        __inst->p = &__inst->storage;\n")
        out.write("        __inst->initialized = true;\n")
        out.write("        return 0;\n")
        # __init__ failure returns the -1 init sentinel, not the NULL wrapper
        # sentinel -- so a localized catch (not _emit_boundary_catch).
        out.write("    } catch (const ::tpy::BaseException &__e) {\n")
        out.write(f"        ::tpy::interop::set_py_err_from(__e{reg_arg});\n")
        out.write("        return -1;\n")
        out.write("    } catch (...) {\n")
        out.write("        if (!PyErr_Occurred())\n")
        out.write('            PyErr_SetString(PyExc_RuntimeError, '
                  '"tpy extension: constructor failed");\n')
        out.write("        return -1;\n")
        out.write("    }\n")
        out.write("}\n\n")

        # tp_dealloc wrapper: the shared template needs the module's view
        # registry (a view deregisters itself there), which a raw slot
        # pointer can't carry.
        dealloc_fn = f"{sym}__{escape_cpp_name(cls['simple'])}_dealloc"
        out.write(f"void {dealloc_fn}(PyObject *self) {{\n")
        out.write(f"    ::tpy::interop::instance_dealloc<{cpp}>(self, "
                  f"{sym}__view_registry);\n")
        out.write("}\n\n")

        # Instance methods (plain, non-dunder; the sema validator guaranteed the
        # signatures marshal and rejected static/async/generator/generic).
        method_entries: list[tuple[str, str, str, bool, str]] = []
        for mname, m in self._wrapped_methods(info):
            mparams = [p for p in m.params if p.name != "self"]
            params = [(p.name, p.type) for p in mparams]
            n = len(params)
            wname = f"{sym}__{escape_cpp_name(cls['simple'])}__" \
                    f"{escape_cpp_name(mname)}_pywrap"
            # Both the docstring and the argument-error label follow the
            # DECLARING body: an inherited method emitted on a derived type
            # documents and names itself the way Python's MRO lookup would
            # (CPython reports `Base.m()`, not `Derived.m()`), which is what
            # _ast_method already resolves.
            ast_m, decl_info = self._ast_method(cls, mname)
            owner = decl_info.name if decl_info is not None else cls['simple']
            if n == 0:
                meth_flag, kw = "METH_NOARGS", False
                out.write(f"PyObject *{wname}(PyObject *self, PyObject *) {{\n")
            else:
                meth_flag, kw = "METH_VARARGS | METH_KEYWORDS", True
                out.write(f"PyObject *{wname}(PyObject *self, PyObject *args, "
                          f"PyObject *kwargs) {{\n")
                self._emit_arg_unpack(out, mparams, "nullptr",
                                      f"{owner}.{mname}")
            method_entries.append((mname, wname, meth_flag, kw,
                                   callable_docstring(ast_m)))
            out.write("    try {\n")
            out.write(f"        auto &__self = *{cppvar}->p;\n")
            skip = len(m.params) - len(mparams)
            m_decls = self._decls_by_name(m)
            argtoks = [self._emit_marshal_in(out, i, p.type, sym,
                                             p.default_expr,
                                             (m.body, skip + i),
                                             m_decls.get(p.name))
                       for i, p in enumerate(mparams)]
            call = f"__self.{escape_cpp_name(mname)}({', '.join(argtoks)})"
            self._emit_call_return(
                out, m.return_type, call, sym,
                [AliasCandidate("__self", "self", info)]
                + self._param_alias_candidates(params),
                view_fallback=self._view_fallback_method(
                    cls, mname, m.return_type, params))
            self._emit_boundary_catch(out, reg_arg)
            out.write("}\n\n")

        # getset: every crossing field as a descriptor. `_`-named fields are
        # internal payload state and skipped here (never a Python attribute).
        # Crossing field types are scalar/str/bytes, an exposed enum, an
        # exposed VALUE-type field, or a never-reassigned reference-class
        # field (a read-only borrow-view getset -- the first arm below); a
        # REASSIGNABLE reference-class field stays sema-rejected (a view
        # would read the storage slot through the rebind; make it internal
        # with a `_` name to hold it). The get/set reuse the
        # same single-value marshal helpers the operator dunders use, so an enum
        # or value-class field round-trips its value while a scalar field's
        # getset still emits a plain `to_py`/`from_py` (the helpers' scalar arm).
        # A VALUE-type record is
        # immutable, so its own fields are exposed READ-ONLY (nullptr setter) --
        # matching the language rule that its fields are set only in __init__.
        read_only = info.is_value_type
        # (pyname, getter, setter, doc). A plain field carries no doc --
        # a class-level annotation has no docstring in Python either; only
        # a @property does (its getter's).
        getset_entries: list[tuple[str, str, str, str]] = []
        for fld in info.fields:
            if is_internal_boundary_field(fld.name):
                continue  # `_`-named field stays payload-only, never a getset
            fcpp = escape_cpp_name(fld.name)
            getn = f"{sym}__{escape_cpp_name(cls['simple'])}__{fcpp}_get"
            setn = f"{sym}__{escape_cpp_name(cls['simple'])}__{fcpp}_set"
            if exposed_view_field(fld, info,
                                  self.ctx.analyzer.registry) is not None:
                # Never-reassigned reference-class field: a READ-ONLY getset
                # whose getter mints (or re-returns) a borrow view aliasing
                # the live field -- reads write through, identity is
                # registry-preserved, and the missing setter keeps the
                # never-reassigned gate honest (a Python-side rebind would
                # defeat it). Admission mirrors the validator via the shared
                # exposed_view_field.
                _fc, ftv = self._class_cpp_var(fld.type, sym)
                getset_entries.append((fld.name, getn, "nullptr", None))
                out.write(f"PyObject *{getn}(PyObject *self, void *) {{\n")
                out.write("    try {\n")
                out.write(f"        return ::tpy::interop::borrow_to_py("
                          f"(::tpy::cpy::PyTypeObject *){ftv}, "
                          f"{cppvar}->p->{fcpp}, self, "
                          f"{sym}__view_registry);\n")
                out.write("    } catch (...) {\n")
                out.write("        if (!PyErr_Occurred())\n")
                out.write('            PyErr_SetString(PyExc_RuntimeError, '
                          '"tpy extension: attribute read failed");\n')
                out.write("        return nullptr;\n")
                out.write("    }\n}\n")
                continue
            getset_entries.append((fld.name, getn,
                                   "nullptr" if read_only else setn, None))
            out.write(f"PyObject *{getn}(PyObject *self, void *) {{\n")
            out.write("    try {\n")
            out.write(f"        return {self._value_out_expr(f'{cppvar}->p->{fcpp}', fld.type, sym)};\n")
            out.write("    } catch (...) {\n")
            out.write("        if (!PyErr_Occurred())\n")
            out.write('            PyErr_SetString(PyExc_RuntimeError, '
                      '"tpy extension: attribute read failed");\n')
            out.write("        return nullptr;\n")
            out.write("    }\n}\n")
            if read_only:
                continue
            _, fin = self._value_in_decl_expr(fld.type, "value", sym)
            out.write(f"int {setn}(PyObject *self, PyObject *value, void *) {{\n")
            # `del obj.attr` invokes the setter with value == NULL (the getset
            # delete protocol) -- guard before the marshaller dereferences it.
            out.write("    if (value == nullptr) {\n")
            out.write(f'        PyErr_SetString(PyExc_AttributeError, '
                      f'"attribute \'{fld.name}\' cannot be deleted");\n')
            out.write("        return -1;\n    }\n")
            out.write("    try {\n")
            out.write(f"        {cppvar}->p->{fcpp} = {fin};\n")
            out.write("        return 0;\n")
            out.write("    } catch (...) {\n")
            out.write("        if (!PyErr_Occurred())\n")
            out.write('            PyErr_SetString(PyExc_RuntimeError, '
                      '"tpy extension: attribute write failed");\n')
            out.write("        return -1;\n")
            out.write("    }\n}\n\n")

        # @property accessors as computed getset. The getter body is the
        # zero-arg method emit (same _emit_call_return, so the return admits
        # the full method boundary set incl. containers); the setter body is
        # the one-param method emit, its single value fed to _emit_marshal_in
        # through an `a0` alias in place of the arg-unpack local. A getter
        # raising a TPy exception crosses like a method raise (boundary catch);
        # the setter mirrors tp_init's -1-sentinel catch. `_`-named properties
        # are internal like `_`-named fields. A getter-only property gets a
        # nullptr setter (AttributeError on write, as in CPython -- message
        # text differs).
        for pname, prop in info.properties.items():
            if is_internal_boundary_field(pname):
                continue
            pcpp = escape_cpp_name(pname)
            getn = f"{sym}__{escape_cpp_name(cls['simple'])}__{pcpp}_get"
            setn = f"{sym}__{escape_cpp_name(cls['simple'])}__{pcpp}_set"
            has_setter = prop.setter is not None
            getset_entries.append((pname, getn, setn if has_setter
                                   else "nullptr",
                                   callable_docstring(self._ast_method(
                                       cls, pname, property_getter=True,
                                       require_mutable=False)[0])))
            out.write(f"PyObject *{getn}(PyObject *self, void *) {{\n")
            out.write("    try {\n")
            out.write(f"        auto &__self = *{cppvar}->p;\n")
            self._emit_call_return(out, prop.getter.return_type,
                                   f"__self.{pcpp}()", sym,
                                   [AliasCandidate("__self", "self", info)],
                                   view_fallback=self._view_fallback_method(
                                       cls, pname, prop.getter.return_type,
                                       [], property_getter=True))
            self._emit_boundary_catch(out, reg_arg)
            out.write("}\n\n")
            if not has_setter:
                continue
            sp_type = next(p.type for p in prop.setter.params
                           if p.name != "self")
            out.write(f"int {setn}(PyObject *self, PyObject *value, "
                      f"void *) {{\n")
            # `del obj.prop` invokes the setter with value == NULL (the getset
            # delete protocol) -- AttributeError like CPython's deleter-less
            # property, instead of the marshaller dereferencing NULL.
            out.write("    if (value == nullptr) {\n")
            out.write(f'        PyErr_SetString(PyExc_AttributeError, '
                      f'"property \'{pname}\' has no deleter");\n')
            out.write("        return -1;\n    }\n")
            out.write("    PyObject *a0 = value;\n")
            out.write("    try {\n")
            out.write(f"        auto &__self = *{cppvar}->p;\n")
            tok = self._emit_marshal_in(out, 0, sp_type, sym)
            # A non-value setter param is an ownership transfer (Own
            # auto-wrap, C++ T&&) -- move the marshalled owned local in.
            if isinstance(sp_type, OwnType):
                tok = f"::std::move({tok})"
            out.write(f"        __self.set_{pcpp}({tok});\n")
            out.write("        return 0;\n")
            out.write("    } catch (const ::tpy::BaseException &__e) {\n")
            out.write(f"        ::tpy::interop::set_py_err_from(__e{reg_arg});\n")
            out.write("        return -1;\n")
            out.write("    } catch (...) {\n")
            out.write("        if (!PyErr_Occurred())\n")
            out.write('            PyErr_SetString(PyExc_RuntimeError, '
                      '"tpy extension: attribute write failed");\n')
            out.write("        return -1;\n")
            out.write("    }\n}\n\n")

        dunder_slots = self._emit_export_class_dunder_slots(
            out, cls, sym, reg_arg, cppvar)
        dunder_slots += self._emit_export_class_operator_slots(
            out, cls, sym, reg_arg, cppvar)
        dunder_slots += self._emit_export_class_container_slots(
            out, cls, sym, reg_arg, cppvar)

        base = f"{sym}__{escape_cpp_name(cls['simple'])}"
        method_docs = [self._emit_doc_const(out, f"{wname}__doc", text)
                       for _pn, wname, _f, _kw, text in method_entries]
        getset_docs = [self._emit_doc_const(out, f"{getn}__doc", text)
                       for _pn, getn, _sn, text in getset_entries]
        out.write(f"PyMethodDef {base}__methods[] = {{\n")
        for (pyname, wname, flag, kw, _t), doc in zip(method_entries,
                                                      method_docs):
            slot = f"as_pycfunction({wname})" if kw else wname
            out.write(f'    {{"{pyname}", {slot}, {flag}, {doc}}},\n')
        out.write("    {nullptr, nullptr, 0, nullptr},\n};\n")
        out.write(f"PyGetSetDef {base}__getset[] = {{\n")
        for (pyname, getn, setn, _t), doc in zip(getset_entries, getset_docs):
            out.write(f'    {{"{pyname}", {getn}, {setn}, {doc}, nullptr}},\n')
        out.write("    {nullptr, nullptr, nullptr, nullptr, nullptr},\n};\n")
        cls_doc = self._emit_doc_const(out, f"{base}__doc",
                                       cls["record"].docstring)
        out.write(f"PyType_Slot {base}__slots[] = {{\n")
        if cls_doc != "nullptr":
            out.write(f"    {{Py_tp_doc, (void *){cls_doc}}},\n")
        out.write(f"    {{Py_tp_init, (void *){init_fn}}},\n")
        out.write(f"    {{Py_tp_dealloc, (void *){dealloc_fn}}},\n")
        out.write(f"    {{Py_tp_methods, (void *){base}__methods}},\n")
        out.write(f"    {{Py_tp_getset, (void *){base}__getset}},\n")
        for slot_id, expr in dunder_slots:
            out.write(f"    {{{slot_id}, (void *){expr}}},\n")
        out.write("    {Py_tp_new, (void *)::tpy::cpy::PyType_GenericNew},\n")
        out.write("    {0, nullptr},\n};\n")
        flags = "Py_TPFLAGS_DEFAULT"
        if cls["basetype"]:
            flags += " | Py_TPFLAGS_BASETYPE"
        out.write(f"PyType_Spec {base}__spec = {{\n")
        out.write(f'    "{cls["py_name"]}", '
                  f"(int)sizeof(::tpy::interop::Instance<{cpp}>), 0,\n")
        out.write(f"    {flags}, {base}__slots,\n}};\n\n")

    def _emit_enum_create(self, out: TextIO, e: dict, module_name: str) -> None:
        """Emit the PyInit_ block that builds one @export enum's value dict and
        recreates it as a CPython IntEnum/Enum (make_enum), then adds it to the
        module and retains the module-static handle for the .so's lifetime (the
        value marshallers reference it). Runs with `__m` live (inside the try)."""
        und = e["underlying"]
        adds = " ||\n            ".join(
            f'::tpy::interop::enum_dict_add(__d, "{name}", '
            f"::tpy::interop::to_py(static_cast<{und}>({value}))) < 0"
            for name, value in e["members"])
        out.write("        {\n")
        out.write("            PyObject *__d = ::tpy::cpy::PyDict_New();\n")
        out.write("            if (!__d) { ::tpy::cpy::Py_DecRef(__m); "
                  "return nullptr; }\n")
        out.write(f"            if ({adds}) {{\n")
        out.write("                ::tpy::cpy::Py_DecRef(__d); "
                  "::tpy::cpy::Py_DecRef(__m); return nullptr;\n            }\n")
        out.write(f'            {e["var"]} = ::tpy::interop::make_enum('
                  f'"{e["simple"]}", "{module_name}", '
                  f'{"true" if e["is_int_enum"] else "false"}, __d);\n')
        out.write(f"            ::tpy::cpy::Py_DecRef(__d);\n")
        out.write(f'            if (!{e["var"]}) {{ ::tpy::cpy::Py_DecRef(__m); '
                  f"return nullptr; }}\n")
        # The stdlib functional API takes no doc argument, so the docstring is
        # set on the constructed type -- without this an @export enum reports
        # __doc__ None where its own source reports the text.
        if e["doc"] != "nullptr":
            out.write("            {\n")
            out.write(f'                PyObject *__ed = ::tpy::interop::to_py('
                      f'std::string_view({e["doc"]}));\n')
            out.write(f'                if (!__ed) {{ ::tpy::cpy::Py_DecRef('
                      f'{e["var"]}); ::tpy::cpy::Py_DecRef(__m); '
                      f"return nullptr; }}\n")
            out.write(f'                int __erc = ::tpy::cpy::'
                      f'PyObject_SetAttrString({e["var"]}, "__doc__", __ed);\n')
            out.write("                ::tpy::cpy::Py_DecRef(__ed);\n")
            out.write(f'                if (__erc < 0) {{ ::tpy::cpy::Py_DecRef('
                      f'{e["var"]}); ::tpy::cpy::Py_DecRef(__m); '
                      f"return nullptr; }}\n")
            out.write("            }\n")
        # On success the module-static handle keeps its make_enum reference alive
        # (like the exposed-class type handles) and AddObjectRef adds the module
        # dict's own; on failure AddObjectRef took no ref, so release the handle's
        # before bailing (else a repeated failed init strands it).
        out.write(f'            if (::tpy::cpy::PyModule_AddObjectRef(__m, '
                  f'"{e["simple"]}", {e["var"]}) < 0) {{ '
                  f'::tpy::cpy::Py_DecRef({e["var"]}); '
                  f"::tpy::cpy::Py_DecRef(__m); return nullptr; }}\n")
        out.write("        }\n")

    def _emit_constant_add(self, out: TextIO, c: dict) -> None:
        """Emit the PyInit_ block that marshals one Final constant's value (read
        AFTER __tpy_init) and adds it to the module dict. Runs with `__m` live."""
        out.write("        {\n")
        out.write(f'            PyObject *__c = ::tpy::interop::to_py({c["cpp_ref"]});\n')
        out.write("            if (!__c) { ::tpy::cpy::Py_DecRef(__m); "
                  "return nullptr; }\n")
        out.write(f'            if (::tpy::cpy::PyModule_AddObjectRef(__m, '
                  f'"{c["py_name"]}", __c) < 0) {{ ::tpy::cpy::Py_DecRef(__c); '
                  f"::tpy::cpy::Py_DecRef(__m); return nullptr; }}\n")
        out.write("            ::tpy::cpy::Py_DecRef(__c);\n")
        out.write("        }\n")

    def generate_extension_glue(self, module: TpyModule, module_name: str) -> str:
        """Emit the CPython extension glue TU for an ext module:
        PyMethodDef/PyModuleDef/PyInit_ plus one wrapper per @export-ed
        function. Param/return types must be boundary-marshallable (sema
        already enforced this); the wrapper marshals via tpy::interop and the
        TU never includes Python.h
        (the facade keeps its macros out of TPy-generated code).
        """
        exposed = [f for f in module.functions if f.exposed_to_host]
        # The call target lives in the namespace the module body emitted into
        # (which is ctx.module_name, possibly "__main__"); the PyInit symbol
        # and m_name use the import name (the module_name param / file stem).
        call_ns = self.ctx.module_name
        if not module_name.isidentifier():
            raise CodeGenError(
                f'ext module ("mod": "ext") name \'{module_name}\' is not a '
                f"valid CPython module identifier (needed for PyInit_)")
        sym = escape_cpp_name(module_name)
        exposed_classes = self._exposed_classes(module, module_name, call_ns)
        exposed_enums = self._exposed_enums(module, module_name)
        exposed_constants = self._exposed_constants(module, call_ns)

        out = io.StringIO()
        out.write("// Generated by TurboPython Compiler -- CPython extension glue\n")
        out.write(f'#include "{module_to_include_path(call_ns)}"\n')
        out.write('#include "tpy/interop/marshal.hpp"\n')
        out.write('#include "tpy/interop/exc_bridge.hpp"\n')
        if exposed_classes:
            out.write('#include "tpy/interop/class_bridge.hpp"\n')
        if exposed_enums:
            out.write('#include "tpy/interop/enum_bridge.hpp"\n')
        out.write("\n")
        out.write("namespace {\n")
        out.write("using namespace ::tpy::cpy;\n\n")

        # User exception classes defined here each get their own Python type at
        # PyInit_; the registry lets set_py_err_from map a raised one to its
        # type instead of degrading to the built-in base. Omitted entirely when
        # the module defines none (keeps the common glue unchanged).
        user_excs = self._ordered_user_exc_classes(module, module_name, call_ns)
        registry = f"{sym}__exc_registry" if user_excs else None
        if registry:
            out.write(f"::tpy::interop::ExcRegistry {registry};\n\n")
        reg_arg = f", {registry}" if registry else ""

        # Module-static handle to each exposed class's / enum's CPython type,
        # assigned at PyInit_. Declared up front so a wrapper can reference a
        # class- or enum-typed param/return's type (instance_payload / enum value
        # marshalling) before the type-creation call appears below.
        for cls in exposed_classes:
            out.write(f"PyObject *{cls['var']} = nullptr;\n")
        for e in exposed_enums:
            out.write(f"PyObject *{e['var']} = nullptr;\n")
        if exposed_classes:
            # Live borrow views, keyed by borrowed-storage address: repeated
            # field accesses return the SAME view PyObject; each class's
            # dealloc wrapper deregisters through it.
            out.write(f"::tpy::interop::ViewRegistry {sym}__view_registry;\n")
        if exposed_classes or exposed_enums:
            out.write("\n")

        def assert_marshal(t, what: str, fn) -> None:
            # Sema (_validate_ext_module_exports) already rejected unmarshallable
            # boundary types; this asserts the contract to catch sema/codegen
            # drift loudly rather than emit a TU that won't compile. Span[T]
            # mirrors sema's param-only admission (is_function_boundary_
            # marshallable stays Span-blind, direction-symmetric for every
            # other boundary type).
            allow_void = what == "return"
            if what != "return" and is_span_boundary_param(t):
                return
            assert is_function_boundary_marshallable(t, allow_void), \
                boundary_unmarshallable_msg(fn.name, what, boundary_type_name(t))

        wrappers: list[tuple[str, str, str, bool, str]] = []  # (pyname, wrap, flag, kw, doc)
        for fn in exposed:
            assert_marshal(fn.return_type, "return", fn)
            for pname, ptype in fn.params:
                assert_marshal(ptype, f"parameter '{pname}'", fn)
            n = len(fn.params)
            # The SAME ParamInfo list the validator admitted the arg forms
            # from, so what it allowed is what the wrapper emits against.
            fn_params = registered_params(self.ctx.analyzer.registry, fn)
            wname = f"{sym}__{escape_cpp_name(fn.name)}_pywrap"
            call = qualified_cpp_name(call_ns, fn.name)
            if n == 0:
                meth, kw = "METH_NOARGS", False
                out.write(f"PyObject *{wname}(PyObject *self, PyObject *unused) {{\n")
            else:
                meth, kw = "METH_VARARGS | METH_KEYWORDS", True
                out.write(f"PyObject *{wname}(PyObject *self, PyObject *args, "
                          f"PyObject *kwargs) {{\n")
                self._emit_arg_unpack(out, fn_params, "nullptr", fn.name)
            wrappers.append((fn.name, wname, meth, kw,
                             callable_docstring(fn)))
            out.write("    try {\n")
            # Marshal each arg into a local before the call so conversion order
            # is left-to-right (C++ argument evaluation order is unspecified).
            fn_decls = param_decls(registered_function(self.ctx.analyzer.registry, fn) or fn,
                                   self.ctx.analyzer.registry)
            argtoks = [self._emit_marshal_in(out, i, ptype, sym,
                                             fn_params[i].default_expr,
                                             (fn, i), fn_decls[i])
                       for i, (_pn, ptype) in enumerate(fn.params)]
            call_expr = f"{call}({', '.join(argtoks)})"
            self._emit_call_return(out, fn.return_type, call_expr, sym,
                                   self._param_alias_candidates(fn.params),
                                   view_fallback=self._view_fallback_ok(
                                       fn, fn.return_type, fn.params))
            self._emit_boundary_catch(out, reg_arg)
            out.write("}\n\n")

        self._emit_user_exc_setters(out, user_excs, sym)

        for cls in exposed_classes:
            self._emit_exposed_class(out, cls, sym, reg_arg)

        fn_docs = [self._emit_doc_const(out, f"{wname}__doc", text)
                   for _pn, wname, _m, _kw, text in wrappers]
        mod_doc = self._emit_doc_const(out, f"{sym}__module__doc",
                                       module.docstring)
        out.write(f"PyMethodDef {sym}__methods[] = {{\n")
        for (pyname, wname, meth, kw, _t), doc in zip(wrappers, fn_docs):
            slot = f"as_pycfunction({wname})" if kw else wname
            out.write(f'    {{"{pyname}", {slot}, {meth}, {doc}}},\n')
        out.write("    {nullptr, nullptr, 0, nullptr},\n")
        out.write("};\n\n")

        out.write(f"PyModuleDef {sym}__moduledef = {{\n")
        out.write("    MODULEDEF_HEAD_INIT,\n")
        out.write(f'    "{module_name}",\n')
        out.write(f"    {mod_doc},\n")
        out.write("    -1,\n")
        out.write(f"    {sym}__methods,\n")
        out.write("    nullptr, nullptr, nullptr, nullptr,\n")
        out.write("};\n")
        out.write("}  // namespace\n\n")

        # PyInit_ must be the literal import name; escape_cpp_name (used for
        # the internal symbols) would mangle a C++-keyword stem and break load.
        # Every PyInit_-created entity that carries a docstring materializes
        # its constant here, before the function that references it.
        for e in user_excs + exposed_enums:
            e["doc"] = self._emit_doc_const(out, f'{e["var"]}__doc',
                                            e["doc_text"])
        out.write(f'extern "C" PyObject *PyInit_{module_name}(void) {{\n')
        # A C++ exception escaping extern "C" is UB: convert init failures to
        # the NULL sentinel with a Python exception set.
        out.write("    try {\n")
        if user_excs or exposed_classes or exposed_enums or exposed_constants:
            # Module created before __tpy_init so the exception/class/enum types
            # exist (and are registered) even for a raise during module-init
            # top-level code. Each created type's ref is retained for the .so's
            # lifetime (the registry / the module dict keep it alive) -- like the
            # interpreter's own exception singletons. Constants are read AFTER
            # __tpy_init: the current Final kinds are static-init (constexpr /
            # static BigInt), so the order is not load-bearing today, but a
            # future runtime-initialized constant kind would need the init first.
            out.write(f"        PyObject *__m = ::tpy::cpy::PyModule_Create2("
                      f"&{sym}__moduledef, ::tpy::cpy::PYTHON_API_VERSION);\n")
            out.write("        if (!__m) return nullptr;\n")
            for e in user_excs:
                if e["doc"] == "nullptr":
                    out.write(f'        PyObject *{e["var"]} = ::tpy::cpy::'
                              f'PyErr_NewException("{e["py_name"]}", '
                              f'{e["base_expr"]}, nullptr);\n')
                else:
                    out.write(f'        PyObject *{e["var"]} = ::tpy::cpy::'
                              f'PyErr_NewExceptionWithDoc("{e["py_name"]}", '
                              f'{e["doc"]}, {e["base_expr"]}, nullptr);\n')
                out.write(f'        if (!{e["var"]}) {{ ::tpy::cpy::Py_DecRef(__m); '
                          f"return nullptr; }}\n")
                # A failed AddObjectRef would leave the type unimportable by name
                # while still registered -- bail rather than ship that mismatch.
                out.write(f'        if (::tpy::cpy::PyModule_AddObjectRef(__m, '
                          f'"{e["py_name"].split(".")[-1]}", {e["var"]}) < 0) '
                          f"{{ ::tpy::cpy::Py_DecRef(__m); return nullptr; }}\n")
                out.write(f"        {registry}.push_back("
                          f'{{std::type_index(typeid({e["cpp_type"]})), '
                          f'{e["var"]}, {e["setter"]}}});\n')
            for c in exposed_classes:
                base = f"{sym}__{escape_cpp_name(c['simple'])}"
                if c["base_var"] is not None:
                    # Wire the exposed base as tp_base (created above -- the
                    # class list is ordered base-before-derived).
                    out.write(f'        {c["var"]} = ::tpy::cpy::'
                              f"PyType_FromSpecWithBases(&{base}__spec, "
                              f'{c["base_var"]});\n')
                else:
                    out.write(f'        {c["var"]} = ::tpy::cpy::PyType_FromSpec('
                              f"&{base}__spec);\n")
                out.write(f'        if (!{c["var"]}) {{ ::tpy::cpy::Py_DecRef(__m); '
                          f"return nullptr; }}\n")
                out.write(f'        if (::tpy::cpy::PyModule_AddObjectRef(__m, '
                          f'"{c["simple"]}", {c["var"]}) < 0) '
                          f"{{ ::tpy::cpy::Py_DecRef(__m); return nullptr; }}\n")
            for e in exposed_enums:
                self._emit_enum_create(out, e, module_name)
            out.write(f"        {qualified_cpp_name(call_ns, '__tpy_init')}();\n")
            for c in exposed_constants:
                self._emit_constant_add(out, c)
            out.write("        return __m;\n")
        else:
            out.write(f"        {qualified_cpp_name(call_ns, '__tpy_init')}();\n")
            out.write(f"        return ::tpy::cpy::PyModule_Create2(&{sym}__moduledef, "
                      f"::tpy::cpy::PYTHON_API_VERSION);\n")
        out.write("    } catch (const ::tpy::BaseException &__e) {\n")
        out.write(f"        ::tpy::interop::set_py_err_from(__e{reg_arg});\n")
        out.write("        return nullptr;\n")
        out.write("    } catch (...) {\n")
        out.write("        if (!::tpy::cpy::PyErr_Occurred())\n")
        out.write("            ::tpy::cpy::PyErr_SetString("
                  "::tpy::cpy::PyExc_RuntimeError,\n")
        out.write('                "tpy extension: module initialization failed");\n')
        out.write("        return nullptr;\n")
        out.write("    }\n")
        out.write("}\n")
        return out.getvalue()
