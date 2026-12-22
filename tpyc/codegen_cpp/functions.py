"""
TurboPython Function Code Generation

Generates C++ function declarations, definitions, and global variables.
"""

from __future__ import annotations
from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum, auto
from typing import Callable, Iterator, Literal, TextIO, TYPE_CHECKING
from io import StringIO

# Method body placement when emitting from `gen_method_def` and friends.
# - "inline": signature + body, indented, inside the struct definition (a
#   member whose return C++ deduces, which needs its body before first use).
# - "decl": signature + ``;``, indented, inside the struct.
# - "def_hpp": ``inline ReturnType ClassName::method(...) { body }`` at
#   namespace scope in the .hpp, after every struct decl is complete. Used
#   for trivial methods so the call site can inline without LTO, and for
#   every template member (class head + own head, ``Box<T>::``), which the
#   header defines at its end.
# - "def_cpp": ``ReturnType ClassName::method(...) { body }`` at namespace
#   scope in the .cpp. No ``inline`` keyword (single TU owns the symbol).
#   Used for non-trivial method bodies; consistent with how free functions
#   are emitted.
MethodEmitMode = Literal["inline", "decl", "def_hpp", "def_cpp"]

from ..cpp_names import type_param_cpp_args, type_param_cpp_name
from ..typesys import contains_type_param, make_readonly, pointer_repr_optional, readonly_access
from ..typesys import (
    default_emittable_at, emits_cpp_defaults, none_default_cpp_spelling,
    TpyType, NominalType, OwnType, ReadonlyType, OptionalType, PendingListType,
    is_protocol_type, is_protocol_union, FunctionInfo, unwrap_readonly,
    PtrType, LiteralType, STR, STRING, view_family_result,
    is_primitive_type,
    resolve_int_literals, CONST_PARAMS_METHODS,
    unwrap_ref_type,
    property_getter_returns_storage_ref,
    bare_name, TupleGlobalLayout, global_tuple_layout,
    variant_cpp_name_of, judged_of,
    SlotKind,
)
from ..parse import TpyFunction, TpyVarDecl, VarLinkage
from ..type_def_registry import ParamPassing, record_info_of, is_varargs, is_str_type, protocol_info_of
from ..parse.nodes import (
    TpyExpr,
    TpyCall, TpyName, TpyStmt,
)
from .context import INDENT, module_to_cpp_namespace, escape_cpp_name, forward_param, qualified_cpp_name, expand_cpp_template, module_variable_cpp, CodeGenError, module_init_function, module_init_namespace, native_init_namespace
from . import emit_prims
from ..typesys import error_cpp
from ..thir.signature import (ParamDecl, Position, ResultShape, body_info, body_param_decls,
                              param_decls, result_decl)
from ..thir.emit_signature import (ClosureSpelling, param_type_cpp, result_cpp,
                                   spells_declared_type, template_head)
from ..thir.nodes import body_header, incoming_storage_names
from ..typesys import placeholder_suffix
from .type_resolution import (resolve_global_binding_type,
                              resolve_stmt_type_cascade)
from ..emitted_members import EmittedMember, RefQualifier, signature_is_template

if TYPE_CHECKING:
    from ..thir.module import LoweredConstant
    from ..thir.frame import THIRResumableFrame
    from ..thir.nodes import THIRConstructor, THIRFunction
    from ..typesys import DefaultLanding, RecordInfo
    from .context import CodeGenContext
    from .types import TypeResolver
    from .protocols import ProtocolGenerator


def _pointer_slot_cpp(var_type: TpyType, cpp_type: str) -> str:
    """A pointer-slot global's C++ type: `T*`, `const T*` when the global
    only has readonly access to what it points at."""
    return f"const {cpp_type}*" if readonly_access(var_type) else f"{cpp_type}*"


def default_emittable(defaults: list, i: int, n_params: int,
                      ptype: 'TpyType | None',
                      params: 'list | None',
                      is_member: bool,
                      func: 'TpyFunction | None',
                      module: 'str | None') -> bool:
    """Can parameter `i`'s default be a C++ default argument? Thin adapter over
    `default_emittable_at`, which is the one definition the call-site fill is
    the complement of. `func` is the def whose declaration is written; a
    declaration written for no def (a record's constructor) is TPy's own.
    `module` declares it."""
    slots = [(t, defaults[j] if j < len(defaults) else None)
             for j, (_n, t) in enumerate(params or [])] if params else [
        (ptype, defaults[j] if j < len(defaults) else None)
        for j in range(n_params)]
    emits = func is None or emits_cpp_defaults(func)
    return (default_emittable_at(slots, i, is_member, emits,
                                 module=module,
                                 frame=func is not None
                                 and (func.is_async or func.is_generator))
            if i < len(slots) else False)


def declared_as_member(func: 'TpyFunction | None', ctor: bool = False) -> bool:
    """Whether `func`'s declaration takes its defaults as a record member's
    (`default_emittable`): a constructor's (`ctor`) or a method's -- a
    static method included, a macro's as a written one."""
    return ctor or bool(func and func.is_method)


_EMPTY_VARIADIC = object()


def empty_variadic_arg_cpp(ptype: TpyType, mut_ref: bool) -> str:
    """The empty `*args` / `**kwargs` argument of a parameter of type
    `ptype` (`empty_variadic_default`). A mutable reference takes no `{}`;
    the temporary lives to the end of the call's full expression, as an
    argument does."""
    own = unwrap_readonly(unwrap_ref_type(ptype))
    return (f"::tpy::as_mut_lvalue({own.to_cpp()}{{}})" if mut_ref else "{}")


def empty_variadic_default(func: 'TpyFunction | None', params: list,
                           defaults: list | None, i: int,
                           is_member: bool, module: str) -> bool:
    """Whether a method's `*args` / `**kwargs` parameter `i` takes the empty
    C++ default (`= {}`), so the zero-argument C++ call a runtime protocol
    makes (`x.__bool__()`) is the TPy call with nothing passed. Only where
    every later parameter's default is emittable as well, and a `**kwargs`
    TypedDict whose keys are all optional."""
    if func is None or not is_member or not emits_cpp_defaults(func):
        return False

    def variadic(j: int) -> bool:
        pname, ptype = params[j]
        bare = unwrap_readonly(unwrap_ref_type(ptype))
        if pname == func.vararg_name:
            return is_varargs(bare)
        if pname == func.kwarg_name:
            info = (record_info_of(bare) if isinstance(bare, NominalType)
                    else None)
            return info is not None and info.is_total_false
        return False

    if not variadic(i):
        return False
    slots = [(t, _EMPTY_VARIADIC if variadic(j)
              else (defaults[j] if defaults and j < len(defaults) else None))
             for j, (_n, t) in enumerate(params)]
    return default_emittable_at(slots, i, is_member, True,
                                module=module,
                                frame=func.is_async or func.is_generator)


# A `None` into a structural-protocol parameter, which is a template: the
# argument names the `T_x = std::nullptr_t` instantiation.
NULL_PROTOCOL_ARG_CPP = "static_cast<std::nullptr_t*>(nullptr)"


def open_none(expr: TpyExpr, ptype: TpyType) -> bool:
    """A written `None` at a slot whose C++ type depends on a type
    parameter: its value is the open slot's None, built at the slot's own
    spelling (`thir.constants.open_none_node`)."""
    judged = judged_of(expr)
    return (contains_type_param(ptype) and judged is not None
            and judged.has_value and judged.value is None)


def _printed_landing(ctx: 'CodeGenContext', expr: TpyExpr, ptype: TpyType,
                     role: SlotKind, owner: object,
                     key: object) -> 'DefaultLanding':
    """The landing a printed default at slot (`role`, `owner`, `key`) is
    the analyzed twin of (`DefaultLandings`)."""
    analyzer = ctx.analyzer
    landing = analyzer.ctx.default_landings.get(role, owner, key)
    if (landing is None
            or landing.default.default_decl is not expr.default_decl):
        raise CodeGenError(
            f"internal error: a default at '{ptype}' with no analyzed slot",
            expr.loc)
    if landing.module != analyzer.ctx.module_name:
        raise CodeGenError(
            f"internal error: a default analyzed in '{landing.module}' "
            f"rendered in '{analyzer.ctx.module_name}'", expr.loc)
    return landing


class DefaultSite(Enum):
    """Where a declaration prints a default: a function's, a method's or a
    constructor's declaration (DECL, in its record's shadow context), a
    resumable frame's constructor (FRAME), a field (FIELD), the extension
    glue (GLUE), the arguments a zero-argument constructor passes the
    `__init__` one (DELEGATE, `delegating_default_ctor`)."""
    DECL = auto()
    FRAME = auto()
    FIELD = auto()
    GLUE = auto()
    DELEGATE = auto()

    @property
    def fallible(self) -> bool:
        """Whether a default lowered with no expression form is refused
        here as this site's own restriction (`no_expression_form`) rather
        than as the lowering's reject."""
        return self in (DefaultSite.GLUE, DefaultSite.DELEGATE)


@dataclass(frozen=True)
class DefaultUse:
    """One default a declaration prints: its written `expr` at a slot of
    type `ptype`, the slot named by `role` / `owner` / `key`
    (`DefaultLandings`), printed at `site`. An open `None` is the None of
    the slot it lands in: a field's storage (`storage`), else typed by the
    printer of the parameter's declaration."""
    expr: TpyExpr
    ptype: TpyType
    role: SlotKind
    owner: object
    key: object
    landing: 'DefaultLanding'
    site: DefaultSite
    storage: bool = False


@dataclass(frozen=True)
class LoweredDefault:
    """A default lowered for one use: its value -- None for an open `None`
    whose slot's type spells it itself."""
    value: 'LoweredConstant | None'


def emitted_param_defaults(ctx: 'CodeGenContext', func: TpyFunction,
                           member: bool
                           ) -> 'Iterator[tuple[int, TpyExpr, TpyType, DefaultLanding]]':
    """The parameter defaults `func`'s declaration prints
    (`default_emittable`), each with its landing."""
    defaults = func.defaults or []
    module = ctx.analyzer.ctx.module_name
    for i, (_pname, ptype) in enumerate(func.params):
        expr = defaults[i] if i < len(defaults) else None
        if expr is None or not default_emittable(
                defaults, i, len(func.params), ptype, func.params, member,
                func, module):
            continue
        landing = ctx.analyzer.ctx.default_landings.get(SlotKind.PARAM,
                                                        func, i)
        if landing is None or landing.module != module:
            continue  # its print raises the internal error
        yield i, expr, ptype, landing


def emitted_field_defaults(ctx: 'CodeGenContext',
                           record_info: 'RecordInfo | None'
                           ) -> 'Iterator[DefaultUse]':
    """The field defaults a record's declaration prints, each at its
    field's storage."""
    if record_info is None or record_info.is_native:
        return
    for fld in record_info.emitted_fields():
        if fld.default_expr is None:
            continue
        landing = ctx.analyzer.ctx.default_landings.get(
            SlotKind.FIELD, record_info, fld.name)
        if landing is None or landing.init_owned:
            continue
        yield DefaultUse(fld.default_expr, fld.type, SlotKind.FIELD,
                         record_info, fld.name, landing, DefaultSite.FIELD,
                         storage=True)


def lower_default_use(ctx: 'CodeGenContext', use: DefaultUse, *,
                      render_type: 'Callable[[TpyType], str]'
                      ) -> LoweredDefault:
    """Lower printed default `use`: the twin sema analyzed at the slot
    (`DefaultJudge.land_*`) through THIR (`thir.constants.lower_default_node`);
    a `None` at a slot whose C++ type depends on a type parameter, the open
    slot's None at the use's own slot spelling
    (`thir.constants.open_none_node`). A `default_factory` filling a
    default computed at each call is spelled by its class: it lowers
    nothing. A use at a site with
    no expression form for it (`DefaultSite.fallible`) is refused with that
    site's message (`no_expression_form`)."""
    landing = use.landing
    if landing.factory_class is not None:
        return LoweredDefault(None)
    # Imported here: `thir.constants` reaches this module back through the
    # THIR lowering.
    from ..thir.constants import (final_global_scope, lower_default_node,
                                  open_none_node)
    if open_none(use.expr, use.ptype):
        return LoweredDefault(open_none_node(
            use.ptype, storage=use.storage, loc=use.expr.loc))
    analyzer = ctx.analyzer
    scope = final_global_scope(analyzer, ctx.final_globals)
    value = lower_default_node(
        landing, analyzer, const_scope=scope,
        name_cpp={n: module_variable_cpp(analyzer.registry,
                                         analyzer.ctx.cpp_module_name, n)[0]
                  for n in scope},
        render_type=render_type, qualify=qualified_cpp_name,
        fallible=use.site.fallible)
    if value is None:
        raise no_expression_form(use)
    return LoweredDefault(value)


def no_expression_form(use: DefaultUse) -> CodeGenError:
    """The refusal of a default whose lowering has no expression form (it
    needs a statement) at a site that prints one expression with no
    statement around it."""
    expr = use.expr
    if use.site is DefaultSite.DELEGATE:
        pname = use.owner.params[use.key][0]
        return CodeGenError(
            f"Default parameter value of '{pname}' is not supported "
            f"yet in this form at a constructor whose every "
            f"parameter has a default: it needs a statement, which "
            f"the constructor taking no argument cannot hold", expr.loc)
    assert use.site is DefaultSite.GLUE, use.site
    # The glue binds the default to its local where no call is to fill it.
    judged = judged_of(expr)
    written = (f" '{judged.spelled}'"
               if judged is not None and judged.spelled else "")
    return CodeGenError(
        f"Default parameter value{written} of an exposed (@export) "
        f"function or method is not supported yet in this form; "
        f"compute it in the body", expr.loc)


def default_to_cpp(ctx: 'CodeGenContext', expr: TpyExpr, ptype: TpyType,
                   role: SlotKind, owner: object, key: object, *,
                   site: DefaultSite, slot_cpp: 'str | None' = None,
                   render_type: 'Callable[[TpyType], str]') -> str:
    """The C++ of written default `expr` at a slot of type `ptype` printed
    at `site`: the twin sema analyzed at that slot, stored with it -- `role`
    with `owner` and `key` name it (`DefaultLandings`) -- lowered ahead of
    printing (`lower_default_use`). `slot_cpp` is the C++ type the printer
    wrote for the slot, which an open `None` is the None of. A
    `default_factory` filling a default computed at each call is spelled by
    its class (`render_type`)."""
    landing = _printed_landing(ctx, expr, ptype, role, owner, key)
    lowered = ctx.lowered.default(landing, site)
    if lowered is None:
        raise CodeGenError(
            f"internal error: a default at '{ptype}' printed with no "
            f"lowered value", expr.loc)
    if landing.factory_class is not None:
        # The class's zero-argument constructor computes those defaults
        # (`delegating_default_ctor`), out of line, after
        # every declaration they may call.
        return f"{render_type(landing.factory_class)}()"
    from ..thir.constants import emit_constant
    if lowered.value is None:
        return none_default_cpp_spelling(ptype)
    return emit_constant(lowered.value, slot_cpp)


class FunctionGenerator:
    """Generates C++ functions, methods, and globals."""

    def __init__(
        self,
        ctx: CodeGenContext,
        types: TypeResolver,
        protocols: ProtocolGenerator,
    ):
        self.ctx = ctx
        self.types = types
        self.protocols = protocols

    def param_default_cpp(self, default: TpyExpr, ptype: TpyType,
                          func: 'TpyFunction | None', index: int, *,
                          slot_cpp: str,
                          site: DefaultSite = DefaultSite.DECL) -> str:
        """The C++ default of parameter `index` of declaration `func` printed
        at `site` (`default_to_cpp`, the slot keyed by the declaration's
        body), whose declaration wrote it `slot_cpp`."""
        if func is None:
            raise CodeGenError("internal error: a parameter default rendered "
                               "with no declaration", default.loc)
        return default_to_cpp(self.ctx, default, ptype, SlotKind.PARAM, func,
                              index, site=site, slot_cpp=slot_cpp,
                              render_type=self.types.type_to_cpp)

    def first_kept_default(self, defaults: list,
                           params: list[tuple[str, TpyType]], member: bool,
                           func: 'TpyFunction') -> int:
        """The first parameter from which the declaration of `func` writes a
        C++ default for every one (`default_emittable`, or the empty pack of
        `empty_variadic_default`); `len(params)` when the last has none."""
        module = self.ctx.analyzer.ctx.module_name
        start = len(params)
        for i in reversed(range(len(params))):
            if not (default_emittable(defaults, i, len(params), params[i][1],
                                      params, member, func, module)
                    or empty_variadic_default(func, params, defaults, i,
                                              member, module)):
                break
            start = i
        return start

    def gen_params(self, func: TpyFunction, decls: 'tuple[ParamDecl, ...]', *,
                   position: Position = Position.SIGNATURE,
                   incoming: 'Mapping[str, str] | None' = None,
                   emit_defaults: bool = False,
                   is_member: bool = False) -> str:
        """The parameter list of declaration `func` at `position`, each
        parameter as declared (`decls`, `declared_params`) through the one
        speller (`emit_signature.param_type_cpp`).

        incoming: the C++ name of each rebound parameter's incoming storage
        (`published_incoming`), so the body's owned copy takes the
        parameter's own name.

        emit_defaults: append each parameter's C++ default where its
        declaration can write one (`default_emittable`, the empty pack of
        `empty_variadic_default`); `is_member` declares it in a record.
        """
        params = func.params
        defaults = func.defaults or None
        member = declared_as_member(func, is_member)
        module = self.ctx.analyzer.ctx.module_name
        render = self.types.signature_render
        parts = []
        for i, decl in enumerate(decls):
            plain = spells_declared_type(decl)
            rebound = plain and incoming is not None and decl.name in incoming
            decl_cpp = param_type_cpp(decl, position, render, rebound=rebound)
            name = incoming[decl.name] if rebound else escape_cpp_name(decl.name)
            part = f"{decl_cpp} {name}"
            if emit_defaults and defaults and default_emittable(
                    defaults, i, len(params), params[i][1], params, member, func, module):
                part += " = " + self.param_default_cpp(
                    defaults[i], params[i][1], func, i, slot_cpp=decl_cpp)
            elif emit_defaults:
                part += self._empty_variadic_default_cpp(
                    func, params, defaults, i, member,
                    mut_ref=(plain and not rebound
                             and decl.passing is ParamPassing.MUT_REF))
            parts.append(part)
        return ", ".join(parts)

    def gen_c_params(self, decls: 'tuple[ParamDecl, ...]') -> str:
        """An `extern "C"` declaration's parameter list."""
        render = self.types.signature_render
        return ", ".join(f"{param_type_cpp(d, Position.C_ABI, render)} {escape_cpp_name(d.name)}"
                         for d in decls)

    def template_head(self, decls: 'tuple[ParamDecl, ...]', type_params: 'list[str]',
                      bounds: 'Mapping[str, TpyType] | None', kinds: 'list', *,
                      emit_defaults: bool = True, indent: str = "",
                      fn: bool = True) -> str:
        """A callable's own template head (`emit_signature.template_head`):
        its type parameters `type_params` (bounded by `bounds`, of `kinds`),
        then the template parameters its parameters `decls` deduce."""
        type_parts = self.protocols.gen_record_template_parts(
            type_params, dict(bounds or {}), kinds)
        return template_head(type_parts, decls, self.types.signature_render,
                             emit_defaults=emit_defaults, indent=indent, fn=fn)

    def _empty_variadic_default_cpp(self, func: 'TpyFunction | None', params: list,
                                    defaults: list | None, i: int, member: bool, *,
                                    mut_ref: bool) -> str:
        """` = <empty>` for a `*args` / `**kwargs` parameter `i` that takes
        the empty C++ default (`empty_variadic_default`), else ""."""
        if not empty_variadic_default(func, params, defaults, i, member,
                                      self.ctx.analyzer.ctx.module_name):
            return ""
        return " = " + empty_variadic_arg_cpp(params[i][1], mut_ref)

    def published_incoming(self, func: TpyFunction) -> dict[str, str]:
        """The C++ name of each rebound parameter's incoming storage, as the
        lowered function or constructor publishes it
        (`incoming_storage_names`); none for a declaration with no lowered
        body or a resumable frame, whose owned fields keep their names."""
        lowered = self._lowered(func)
        return incoming_storage_names(lowered) if lowered is not None else {}

    def _lowered(self, func: TpyFunction
                 ) -> 'THIRFunction | THIRConstructor | THIRResumableFrame | None':
        """The lowered function or constructor body of `func`, or its
        published resumable frame, if any."""
        for published in (self.ctx.thir_functions, self.ctx.thir_constructors,
                          self.ctx.thir_resumable_frames):
            lowered = published.get(func)
            if lowered is not None:
                return lowered
        return None

    def shim_return_cpp(self, method: TpyFunction) -> str:
        """The return a shim delegating to `method` (an operator, the call
        operator) spells: the method's own, so the delegation binds whatever
        the method hands back -- a resumable method's frame type, not the
        value its body hands out (`declared_return_cpp`)."""
        return result_cpp(method.return_type, Position.SHIM,
                          self.protocols.get_dynamic_base_name,
                          cpp_error=error_cpp(method.error_return, self.ctx.analyzer))

    def declared_return_cpp(self, func: TpyFunction, *,
                            member: bool = False) -> str:
        """The C++ return `func`'s signature declares (`result_decl`, the
        decision its lowering builds a returned None at)."""
        decl = result_decl(func, member=member)
        assert decl.shape is ResultShape.SIGNATURE, func.name
        return result_cpp(decl.type, Position.SIGNATURE, self.protocols.get_dynamic_base_name,
                          const=decl.const, cpp_error=error_cpp(decl.error, self.ctx.analyzer))

    def declared_params(self, func: TpyFunction,
                        record_name: str | None = None) -> 'tuple[ParamDecl, ...]':
        """Each parameter of `func` as declared (`ParamDecl`): as its lowered
        body or resumable frame publishes them (`body_header`), else read off
        its registered FunctionInfo (`body_info`) or its own declaration."""
        lowered = self._lowered(func)
        if lowered is not None:
            decls = tuple(p.decl for p in body_header(lowered).params)
            if all(d is not None for d in decls):
                return decls  # type: ignore[return-value]
        registry = self.ctx.analyzer.registry
        return body_param_decls(func, body_info(registry, func, record_name), registry)

    def is_template_function(self, func: TpyFunction) -> bool:
        """Does `func` emit a C++ template definition (header-only)."""
        return signature_is_template(func)

    def gen_function_forward_decl(self, out: TextIO, func: TpyFunction) -> bool:
        """Generate a function forward declaration (signature only, no body).

        Emitted before record definitions so that inline constructor/method
        bodies can call free functions declared later in the header.
        Returns True if a declaration was emitted.
        """
        from ..parse.nodes import FunctionLinkage
        if func.linkage in (FunctionLinkage.NATIVE, FunctionLinkage.NATIVE_C,
                            FunctionLinkage.EXPORT_C):
            return False
        if func.cpp_template:
            return False
        # @builtin_function-keyed functions have sema/codegen handled
        # specially per call site; the stub function itself has no C++
        # representation (typing.cast, builtins.isinstance, ...).
        if func.builtin_function_key is not None:
            return False
        if func.is_stub:
            return False

        self._gen_function_forward_decl_single(
            out, func, cpp_name=self.emitted_name(func))
        return True

    def _gen_function_forward_decl_single(
        self, out: TextIO, func: TpyFunction, *,
        cpp_name: str | None = None,
    ) -> None:
        """Emit a single function forward declaration."""
        self.ctx.emit_declaration_echo(out, func.loc)
        name = escape_cpp_name(cpp_name or func.name)
        incoming = self.published_incoming(func)
        pc = self.declared_params(func)
        # The forward declaration carries the definition's head, Fn requires
        # clause included: two heads would declare two distinct overloads.
        head = self.template_head(pc, func.type_params, func.type_param_bounds,
                                  func.type_param_kinds)
        out.write(head)
        ret_type = self.declared_return_cpp(func)
        params = self.gen_params(func, pc, incoming=incoming, emit_defaults=True)
        out.write(f"{ret_type} {name}({params});\n")

    def gen_c_linkage_decl(self, out: TextIO, func: TpyFunction) -> None:
        """The `extern "C"` declaration of a @native(binding="C") or
        @export(binding="C") function. Its signature may name any class of
        the module complete (a constrained template argument checks its
        bound), and an inline body may call it, so it follows every record
        definition and precedes the bodies kept in the header."""
        c_name = func.native_name or func.name
        ret_type = result_cpp(func.return_type, Position.C_ABI,
                              self.protocols.get_dynamic_base_name)
        params = self.gen_c_params(self.declared_params(func))
        out.write(f'extern "C" {ret_type} {c_name}({params});\n')

    def gen_function_decl(self, out: TextIO, func: TpyFunction) -> bool:
        """Generate a function declaration (or full definition for template functions).

        Non-template non-stub functions are skipped (already forward-declared).
        Returns True if something was emitted.
        """
        from ..parse.nodes import FunctionLinkage
        if func.linkage == FunctionLinkage.NATIVE:
            return False
        # @cpp_template functions expand inline at call sites -- no C++ declaration
        if func.cpp_template:
            return False
        # @builtin_function-keyed functions have sema/codegen handled
        # specially per call site; the stub itself has no C++ representation.
        if func.builtin_function_key is not None:
            return False

        # A bodyless member of an overload set has no C++ of its own.
        if func.is_overload_stub and func.is_stub:
            return False

        # Declared after the records (`gen_c_linkage_decl`).
        if func.has_c_linkage:
            return False

        incoming = self.published_incoming(func)
        pc = self.declared_params(func)

        if self.is_template_function(func):
            # Template functions: emit full definition in header so that
            # importing modules can instantiate them.
            if func.is_stub:
                head = self.template_head(pc, func.type_params,
                                          func.type_param_bounds, func.type_param_kinds)
                out.write(head)
                ret_type = self.declared_return_cpp(func)
                params = self.gen_params(func, pc, incoming=incoming)
                out.write(f"{ret_type} {escape_cpp_name(func.name)}({params});\n")
            else:
                self.gen_function_def(out, func)
            return True

        # Non-template non-stub: already forward-declared
        if not func.is_stub:
            return False
        ret_type = self.declared_return_cpp(func)
        params = self.gen_params(func, pc, incoming=incoming)
        out.write(f"{ret_type} {escape_cpp_name(func.name)}({params});\n")
        return True

    def gen_extern_c_redecl(self, out: TextIO, func_info: FunctionInfo) -> None:
        """Emit an extern "C" re-declaration for a C-linkage function.

        This makes the C symbol visible in the current namespace without
        needing to trace through re-export chains or cross-module using
        declarations. Legal because extern "C" functions can be declared
        multiple times.
        """
        c_name = func_info.native_name or func_info.name
        ret_type = result_cpp(func_info.return_type, Position.C_ABI,
                              self.protocols.get_dynamic_base_name)
        params = self.gen_c_params(param_decls(func_info, self.ctx.analyzer.registry))
        out.write(f'extern "C" {ret_type} {c_name}({params});\n')

    def gen_function_def(self, out: TextIO, func: TpyFunction) -> None:
        """Generate a function definition."""
        from ..parse.nodes import FunctionLinkage
        # Stubs have no body -- declaration only
        if func.is_stub:
            return
        # @native (C++ import) exports are handled outside the namespace by generator.py
        if func.linkage == FunctionLinkage.NATIVE:
            return

        self.ctx.emit_definition_echo(out, func.loc)

        pc = self.declared_params(func)
        if func.linkage == FunctionLinkage.EXPORT_C:
            c_name = func.native_name or func.name
            ret_type = result_cpp(func.return_type, Position.C_ABI,
                                  self.protocols.get_dynamic_base_name)
            params = self.gen_c_params(pc)
            out.write(f'extern "C" {ret_type} {c_name}({params}) {{\n')

            self.gen_body(out, func, return_cpp=ret_type)
            out.write("}\n")
            return

        incoming = self.published_incoming(func)
        # The forward declaration already wrote the default template args.
        head = self.template_head(pc, func.type_params, func.type_param_bounds,
                                  func.type_param_kinds, emit_defaults=False)
        out.write(head)
        ret_type = self.declared_return_cpp(func)
        params = self.gen_params(func, pc, incoming=incoming)
        out.write(f"{ret_type} {escape_cpp_name(self.emitted_name(func))}({params}) {{\n")

        self.gen_body(out, func, return_cpp=ret_type)

        out.write("}\n")

    def emitted_name(self, decl: TpyFunction) -> str:
        """The C++ name a free function -- or one variant of a free overload
        set, by the def it was registered from -- is defined and declared
        under."""
        return (variant_cpp_name_of(self.ctx.analyzer.registry.get_function(decl.name), decl)
                or decl.name)


    def _get_dynamic_override_info(self, record_name: str) -> dict[str, TpyType]:
        """Every @dynamic virtual the record's class inherits
        (`ProtocolChecker.record_vtable`) by name, with the return it
        declares, so a member of that name is emitted `override` -- sema's
        slot check makes its receiver form and its str / bytes result the
        slot's. A protocol reached through a concrete parent counts: the
        base class holds its pure virtuals."""
        record_info = self.ctx.analyzer.registry.get_record(record_name)
        if not record_info:
            return {}
        vtable = self.ctx.analyzer.protocols.record_vtable(record_info)
        return {name: slot.sig.return_type for name, slot in vtable.items()}

    def gen_shim_params(self, method: TpyFunction, record_name: str) -> str:
        """Param list for a delegating operator shim (operator(), the mutable
        operator[] overload, a hidden friend's operand), each parameter as
        the target method declares it (`Position.SHIM`): a shim of another
        const-ness would not bind the method's parameter. Defaults and the
        reassigned-param rename are omitted: the shim declares its own
        parameters and forwards them by name, and C++ default arguments are
        not repeated."""
        return self.gen_params(method, self.declared_params(method, record_name),
                               position=Position.SHIM)

    def method_variant_name(self, decl: TpyFunction,
                            record_name: str) -> str | None:
        """The C++ name of the method variant registered from `decl`, or
        None when it is emitted under its source name."""
        ri = self.ctx.analyzer.registry.get_record(record_name)
        if ri is None:
            return None
        return variant_cpp_name_of(ri.get_method_overloads(decl.name), decl)

    def method_emitted_names(self, decl: TpyFunction,
                             record_name: str) -> tuple[str, bool]:
        """The C++ name the method registered from `decl` is defined under,
        and whether a forwarder under the plain name follows it: a named
        variant of a set keeps one for C++'s own callers (protocol concepts,
        operator shims, `@dynamic` adapters, runtime helpers), which reach
        the plain name and see exactly the overload set they always did. A
        `Literal` variant has no plain-name member to forward from: it was
        only ever reached by its own name."""
        variant = self.method_variant_name(decl, record_name)
        # escape_cpp_name handles names that collide with C++ keywords
        # (e.g. `def double` -> `double_`); call sites apply the same escape.
        if variant is None:
            return escape_cpp_name(decl.name), False
        return variant, (not any(isinstance(t, LiteralType)
                                 for _, t in decl.params)
                         and self._names_a_set(decl, record_name))

    def method_cpp_names(self, decl: TpyFunction,
                         record_name: str) -> list[str]:
        """Every C++ name the method registered from `decl` is declared
        under: its own (`method_emitted_names`), then the plain-name
        forwarder when it has one."""
        cpp_name, plain_forwarder = self.method_emitted_names(decl, record_name)
        return [cpp_name] + ([escape_cpp_name(decl.name)] if plain_forwarder
                             else [])

    def _names_a_set(self, decl: TpyFunction, record_name: str) -> bool:
        """Whether the members named `decl.name` are a set's named
        variants, which keep the plain name for their forwarders."""
        ri = self.ctx.analyzer.registry.get_record(record_name)
        if ri is None:
            return False
        infos = ri.get_method_overloads(decl.name) or ()
        return len({fi.variant_cpp_name for fi in infos}) > 1

    def gen_method_def(self, out: TextIO, method: TpyFunction,
                       member: EmittedMember, record_name: str,
                       dynamic_overrides: dict[str, TpyType] | None = None,
                       record_type_param_bounds: dict[str, TpyType] | None = None,
                       mode: MethodEmitMode = "inline") -> None:
        """Generate a method definition for a record. ``mode`` is
        forwarded to ``_gen_method_overload``. ``member`` is the record's
        member `method` emits: its receiver form is the one declared.

        A named variant of a set is defined under its name, followed by a
        plain-name forwarder with the variant's own signature
        (`method_emitted_names`)."""
        cpp_name, plain_forwarder = self.method_emitted_names(method, record_name)
        plain_name = escape_cpp_name(method.name)
        forward_to = cpp_name if plain_forwarder else None
        cpp_return_type = method.return_type

        # Property setter: rename to set_<name> in C++
        if method.is_property_setter:
            cpp_name = f"set_{escape_cpp_name(method.property_name or method.name)}"

        is_const = member.readonly
        is_static = method.is_staticmethod

        names = [(cpp_name, None)]
        if forward_to is not None:
            names.append((plain_name, forward_to))
        override = (None if is_static or dynamic_overrides is None
                    else dynamic_overrides.get(method.name))
        for name, target in names:
            # @readonly: single const overload. C++ allows calling const methods
            # on non-const objects, so no non-const duplicate needed.
            self._gen_method_overload(out, method, record_name, name, cpp_return_type,
                                      const=is_const, ref=member.ref, static=is_static,
                                      override=override,
                                      record_type_param_bounds=record_type_param_bounds,
                                      mode=mode, forward_to=target)

    def method_return_cpp(self, method: TpyFunction, record_name: str,
                          cpp_return_type: TpyType | None = None, *,
                          const: bool, override: TpyType | None,
                          def_mode: bool) -> str:
        """A method's rendered C++ return type. ``override``: the return of
        the @dynamic virtual the method overrides, if any. ``def_mode``:
        rendered at namespace scope, before the class scope opens, so the
        record is spelled qualified (``Box<T>``)."""
        if cpp_return_type is None:
            cpp_return_type = method.return_type
        # Inplace dunders return T& (reference to self) in C++.
        is_inplace_dunder = method.name in CONST_PARAMS_METHODS
        if is_inplace_dunder:
            ret_type_class = (self.protocols.record_cpp_qualifier(record_name) if def_mode
                              else escape_cpp_name(bare_name(record_name)))
            ret_type = f"{ret_type_class}&"
        elif method.is_property_getter:
            # A property getter returns a reference to the field. Which shapes
            # take the STORAGE spelling rather than the method convention is
            # `property_getter_returns_storage_ref`'s call -- the same one the
            # value-category rule reads to classify a call of this getter.
            inner = unwrap_ref_type(cpp_return_type)
            if property_getter_returns_storage_ref(inner):
                # The union storage type is READ rather than spelled from a
                # head: a reference to the BASE variant binds to the field and
                # then compares index-first, silently losing the storage
                # form's comparison rule at every use of the property.
                storage = (f"std::optional<{inner.inner.to_cpp()}>"
                           if isinstance(inner, OptionalType)
                           else self.types.type_to_cpp(inner))
                ret_type = f"const {storage}&" if const else f"{storage}&"
            else:
                ret_type = self.declared_return_cpp(method, member=True)
        elif (override is not None
              and view_family_result(cpp_return_type) in (STR, STRING)
              and view_family_result(override) != STRING):
            # C++ takes only the virtual's own return on an override, and a
            # `-> String` method fills a `-> str` slot: both are spelled as
            # the `str` virtual, an open `T` included. A view keeps its own
            # spelling, so one sema missed stays a C++ error.
            ret_type = result_cpp(STR, Position.VIRTUAL,
                                  self.protocols.get_dynamic_base_name)
        else:
            ret_type = self.declared_return_cpp(method, member=True)
        return ret_type

    def _gen_method_overload(
        self, out: TextIO, method: TpyFunction, record_name: str,
        cpp_name: str, cpp_return_type: TpyType, *, const: bool,
        ref: RefQualifier, static: bool = False,
        override: TpyType | None = None, record_type_param_bounds: dict[str, TpyType] | None = None,
        mode: MethodEmitMode = "inline", forward_to: str | None = None,
    ) -> None:
        """Emit a single method overload. See ``MethodEmitMode`` for the
        contract of ``mode``. ``const`` / ``ref`` are the receiver's
        const-ness and ref-qualifier. With ``forward_to``, the member is a
        forwarder: the same signature, its body the call of the named
        variant ``forward_to`` with its own arguments.
        """
        is_def_mode = mode in ("def_hpp", "def_cpp")
        ret_type = self.method_return_cpp(method, record_name, cpp_return_type,
                                          const=const, override=override,
                                          def_mode=is_def_mode)

        # Determine method-level type params (not in the class template)
        record_info = self.ctx.analyzer.registry.get_record(record_name)
        class_type_params = set(record_info.type_params) if record_info and record_info.type_params else set()
        new_method_params = [tp for tp in (method.type_params or []) if tp not in class_type_params]
        class_param_bounds = {tp: method.type_param_bounds[tp]
                              for tp in (method.type_params or [])
                              if tp in class_type_params and tp in method.type_param_bounds}

        # A forwarder's body never assigns its parameters.
        incoming = (self.published_incoming(method) if forward_to is None
                    else {})
        pc = self.declared_params(method, record_name)
        # C++ rejects default arguments repeated on both the in-class declaration
        # and the out-of-line definition. Emit defaults only on the decl side.
        emit_defaults = not is_def_mode
        params = self.gen_params(method, pc, incoming=incoming,
                                 emit_defaults=emit_defaults)
        const_suffix = " const" if const else ""
        ref_suffix = f" {ref.value}" if ref is not RefQualifier.NONE else ""
        override_suffix = " override" if override is not None else ""
        static_prefix = "static " if static else ""

        # Indent / qualifier / line-prefix differ by mode:
        # - inline / decl: lives inside the struct, indented.
        # - def_hpp / def_cpp: lives at namespace scope, no leading indent,
        #   class-qualified method name, no static/override qualifiers. The
        #   two ``def_*`` variants differ only in whether ``inline`` is
        #   needed for ODR (yes in the header, no in the source TU).
        sig_indent = "" if is_def_mode else INDENT
        body_indent_level = 1 if is_def_mode else 2
        body_indent = INDENT * body_indent_level

        # Per-method bounds on class type params: a trailing requires clause,
        # repeated on an out-of-line definition.
        requires_clause = ""
        if class_param_bounds:
            req_parts = []
            for py_tp, bound in class_param_bounds.items():
                tp = type_param_cpp_name(py_tp)
                concept_name = self.protocols.get_concept_name(bound)
                if bound.type_args:
                    type_args_cpp = ", ".join(t.to_cpp_tag() for t in bound.type_args)
                    req_parts.append(f"{concept_name}<{type_args_cpp}, {tp}>")
                else:
                    req_parts.append(f"{concept_name}<{tp}>")
            requires_clause = f"\n{sig_indent}  requires {' && '.join(req_parts)}"
        if is_def_mode:
            inline_prefix = "inline " if mode == "def_hpp" else ""
            qualified_name = f"{self.protocols.record_cpp_qualifier(record_name)}::{cpp_name}"
            sig_static_prefix = ""
            sig_override_suffix = ""
        else:
            inline_prefix = ""
            qualified_name = cpp_name
            sig_static_prefix = static_prefix
            sig_override_suffix = override_suffix

        # A forwarder's declaration sits directly under its variant's.
        if forward_to is None or mode != "decl":
            out.write("\n")
        if forward_to is not None:
            pass
        elif mode == "decl":
            self.ctx.emit_declaration_echo(out, method.loc, sig_indent)
        else:
            self.ctx.emit_definition_echo(out, method.loc, sig_indent)
        if is_def_mode:
            # A member of a class template defined out of class: the class's
            # head first, then the member's own (nested, never merged).
            out.write(self.protocols.record_template_head(record_name))
        # Bounds for new method type params only (class param bounds go on
        # the requires clause).
        bounds_for_header = dict(record_type_param_bounds) if record_type_param_bounds else {}
        bounds_for_header.update(
            {k: v for k, v in method.type_param_bounds.items()
             if k in set(new_method_params)}
        )
        method_kinds = dict(zip(method.type_params or [], method.type_param_kinds))
        template_header = self.template_head(
            pc, new_method_params, bounds_for_header,
            [method_kinds[tp] for tp in new_method_params],
            emit_defaults=emit_defaults, indent=sig_indent)
        if template_header:
            out.write(f"{sig_indent}{template_header}")
        sig_line = (f"{sig_indent}{inline_prefix}{sig_static_prefix}{ret_type} "
                    f"{qualified_name}({params}){const_suffix}{ref_suffix}"
                    f"{sig_override_suffix}{requires_clause}")
        if mode == "decl":
            out.write(f"{sig_line};\n")
            return
        out.write(f"{sig_line} {{\n")

        if forward_to is not None:
            out.write(f"{body_indent}return "
                      f"{self._forward_call(method, record_name, forward_to, new_method_params)};\n")
            out.write(f"{sig_indent}}}\n")
            return

        # Consuming methods on types with __del__: suppress destructor at method entry.
        # Walk the parent chain since __del__ may be inherited.
        if method.is_consuming and record_info is not None and self.ctx.record_or_ancestor_has_del(record_name):
            out.write(f"{body_indent}this->__tpy_owned_ = false;\n")

        self.gen_body(out, method,
                      indent_level=body_indent_level, return_cpp=ret_type)

        out.write(f"{sig_indent}}}\n")

    def _forward_call(self, method: TpyFunction, record_name: str,
                      variant: str, own_type_params: list[str]) -> str:
        """A forwarder's call of its named variant: its own parameters
        handed on (`forward_param`), the method's own type parameters
        spelled where the variant's template head opens with them, the
        variant reached as a member or, static, through its class (a
        parameter may share its name), a consuming receiver moved."""
        args = ", ".join(forward_param(escape_cpp_name(n), t)
                         for n, t in method.params)
        targs = (f"<{', '.join(type_param_cpp_args(own_type_params))}>"
                 if own_type_params else "")
        keyword = "template " if targs else ""
        if method.is_staticmethod:
            q = self.protocols.record_cpp_qualifier(record_name)
            return f"{q}::{keyword}{variant}{targs}({args})"
        if method.is_consuming:
            return f"std::move(*this).{keyword}{variant}{targs}({args})"
        return f"this->{keyword}{variant}{targs}({args})"

    def closure_spelling(self, func: TpyFunction | None) -> ClosureSpelling:
        """How the closures of body `func` (None for the module init) spell
        their signatures in this module."""
        return ClosureSpelling(self.ctx.lowered.body_namings[func],
                               self.types.signature_render)

    def gen_body(self, out: TextIO, func: TpyFunction,
                 indent_level: int = 1, return_cpp: str | None = None) -> None:
        """Emit one function/method body from the module's lowering of
        `func`."""
        # Local import: `thir.emit` reaches back into `codegen_cpp`, so an
        # eager import here would close a codegen_cpp <-> thir cycle.
        from ..thir.emit import ModuleCounter, TempSink, emit_thir_body
        thir_fn = self.ctx.thir_functions.get(func)
        if thir_fn is None:
            raise CodeGenError(
                f"internal error: no lowered body for '{func.name}'", func.loc)
        with self.ctx.temps.function_scope():
            emit_thir_body(out, thir_fn, indent_level,
                           temps=TempSink(self.ctx),
                           with_counter=ModuleCounter(self.ctx, "with_counter"),
                           try_counter=ModuleCounter(self.ctx, "try_except_counter"),
                           finally_guard_counter=ModuleCounter(
                               self.ctx, "finally_guard_counter"),
                           return_cpp=return_cpp,
                           closures=self.closure_spelling(func))

    def seed_param_locals(self, *args, **kwargs) -> None:
        """Delegate to the shared emit primitive."""
        emit_prims.seed_param_locals(self.ctx, self.protocols, *args, **kwargs)

    def seed_param_locals_scoped(self, *args, **kwargs):
        """Delegate to the shared emit primitive."""
        return emit_prims.seed_param_locals_scoped(
            self.ctx, self.protocols, *args, **kwargs)

    def _resolve_global_type(self, stmt: TpyVarDecl) -> TpyType:
        """Resolve the type of a global variable, unwrapping Own[T]/Optional[T] to T."""
        if stmt.init:
            var_type = resolve_global_binding_type(
                stmt, self.ctx.analyzer, self.types)
        elif stmt.type:
            var_type = stmt.type
        else:
            raise RuntimeError(f"Global '{stmt.name}' has no type and no initializer")
        if isinstance(var_type, OwnType):
            var_type = var_type.wrapped
        # Optional non-value types use inner type (pointer-global adds T*)
        elif (opt := pointer_repr_optional(var_type)) is not None:
            var_type = (make_readonly(opt.inner) if readonly_access(var_type)
                        else opt.inner)
        # Resolve IntLiteralType in all composite types (tuples, arrays, lists)
        var_type = resolve_int_literals(var_type, self.ctx.analyzer.ctx.default_int_for_literal)
        return var_type

    def _global_cpp_type(self, var_type: TpyType, stmt: TpyVarDecl | None = None) -> str:
        """Map a global variable type to C++.

        @dynamic protocol types use the base class name instead of the concept
        template placeholder, since globals need a concrete pointer type.
        Structural protocol types use decltype(init_expr) since they have no
        concrete C++ type name (they map to C++ concepts).
        """
        if is_protocol_type(var_type) and isinstance(var_type, NominalType):
            pi = protocol_info_of(var_type)
            if pi and pi.is_dynamic:
                return self.protocols.get_dynamic_base_name(var_type)
            # Structural protocol: use decltype(init_expr) to let C++ deduce
            if stmt and stmt.init:
                dt = self._build_decltype_expr(stmt.init)
                if dt is not None:
                    return f"decltype({dt})"
            raise CodeGenError(
                f"Cannot determine C++ type for global '{stmt.name if stmt else '?'}' "
                f"with structural protocol type '{var_type}'",
                loc=stmt.loc if stmt else None,
            )
        return var_type.to_cpp()

    def _build_decltype_expr(self, init: TpyExpr) -> str | None:
        """Build a C++ expression for use inside decltype() from an init AST.

        Handles simple function/builtin calls with name arguments.  Returns
        None when the expression is too complex.
        """
        if not isinstance(init, TpyCall):
            return None
        fi = init.resolved_function_info
        if fi is None:
            return None
        template = fi.cpp_template
        if template is None and fi.native_name and not fi.native_function:
            template = f"::{fi.native_name}({', '.join(f'{{{i}}}' for i in range(len(init.args)))})"
        if template is None:
            return None
        arg_strs: list[str] = []
        for arg in init.args:
            if isinstance(arg, TpyName):
                if arg.name in self.ctx.pointer_globals:
                    arg_strs.append(f"(*{arg.name})")
                else:
                    arg_strs.append(arg.name)
            else:
                return None
        try:
            return expand_cpp_template(template, None, *arg_strs)
        except CodeGenError:
            return None

    def gen_global_decl(self, out: TextIO, stmt: TpyVarDecl) -> None:
        """Generate a global variable definition in source file.

        Value-type globals are plain T, non-value-type globals are T* (nullptr).
        Initialization happens in __tpy_init() to ensure proper execution order.
        """
        if stmt.linkage != VarLinkage.DEFAULT:
            return
        var_type = self._resolve_global_type(stmt)
        cpp_type = self._global_cpp_type(var_type, stmt)
        # Global-slot storage is a value-vs-pointer-storage question, so this
        # asks the storage predicate, not a boundary-form one.
        is_value = var_type.is_value_type() or var_type.needs_wrapper()
        if global_tuple_layout(var_type) is TupleGlobalLayout.PTR_SLOTS:
            # A tuple of pointer slots, null until module init binds it; a
            # readonly global's slots point at const.
            cpp_type = self.types.tuple_borrow_cpp(
                unwrap_readonly(var_type),
                const=isinstance(var_type, ReadonlyType))
            init = placeholder_suffix(var_type) or "{}"
            out.write(f"{cpp_type} {stmt.name}{init};\n")
        elif is_value:
            # C++ primitives need explicit zero-init; class types (BigInt, string_view) don't
            init = (placeholder_suffix(var_type)
                    or ("{}" if (is_primitive_type(var_type)
                                 or isinstance(var_type, PtrType)) else ""))
            out.write(f"{cpp_type} {stmt.name}{init};\n")
        else:
            out.write(f"{_pointer_slot_cpp(var_type, cpp_type)} {stmt.name}{{}};\n")

    def gen_global_extern(self, out: TextIO, stmt: TpyVarDecl) -> None:
        """Generate an extern declaration for a global variable in header file."""
        var_type = self._resolve_global_type(stmt)
        cpp_type = self._global_cpp_type(var_type, stmt)
        is_value = var_type.is_value_type() or var_type.needs_wrapper()
        if global_tuple_layout(var_type) is TupleGlobalLayout.PTR_SLOTS:
            cpp_type = self.types.tuple_borrow_cpp(
                unwrap_readonly(var_type),
                const=isinstance(var_type, ReadonlyType))
            out.write(f"extern {cpp_type} {stmt.name};\n")
        elif is_value:
            out.write(f"extern {cpp_type} {stmt.name};\n")
        else:
            out.write(f"extern {_pointer_slot_cpp(var_type, cpp_type)} {stmt.name};\n")

    def _gen_final_init_expr(self, stmt: TpyVarDecl, var_type: TpyType) -> str:
        """Print a Final global's initializer, lowered with the module."""
        # `thir.constants` imports `thir.emit`, so an eager import here would
        # be a codegen_cpp <-> thir cycle.
        from ..thir.constants import emit_constant
        init = self.ctx.lowered.final_inits.get(stmt)
        if init is None:
            raise CodeGenError(
                f"internal error: no lowered initializer for '{stmt.name}'",
                stmt.loc)
        return emit_constant(init)

    def _final_is_constexpr(self, stmt: TpyVarDecl) -> bool:
        """Sema's verdict (`runtime_finals`): a Final global is `inline
        constexpr` unless its initializer runs at program start."""
        return stmt.name not in self.ctx.analyzer.ctx.runtime_finals

    def gen_final_global_header(self, out: TextIO, stmt: TpyVarDecl) -> None:
        """Generate a Final global declaration in header file.

        A constant expression: inline constexpr T NAME = VALUE;
        any other (BigInt, a tuple, a value computed through BigInt):
        inline const T NAME = VALUE; -- in the header too, so it is
        initialized before a class constant the header defines after it
        reads it (inline variables initialize in their definition order).

        Special case: Final[str] uses std::string_view (string literals have
        static lifetime, constexpr requires literal type).
        """
        self.ctx.emit_declaration_echo(out, stmt.loc)
        var_type = self._resolve_global_type(stmt)
        cpp_type = var_type.to_cpp()
        # Final[str] -> constexpr std::string_view (string literals are static)
        if is_str_type(var_type):
            cpp_type = "std::string_view"
        init_expr = self._gen_final_init_expr(stmt, var_type)
        storage = ("inline constexpr" if self._final_is_constexpr(stmt)
                   else "inline const")
        out.write(f"{storage} {cpp_type} {stmt.name} = {init_expr};\n")

    def gen_module_init_decl(self, out: TextIO) -> None:
        """Generate module init function declaration in header."""
        out.write("void __tpy_init();\n")

    def gen_module_init(self, out: TextIO, stmts: list, global_types: dict[str, TpyType | None] | None = None,
                        has_user_main: bool = False, module_name: str = "__main__",
                        guarded: bool = True) -> None:
        """Generate module init function containing top-level statements.

        Args:
            out: Output stream.
            stmts: Top-level statements (including TpyImport for user module imports).
            global_types: Dict of global variable names to types.
            has_user_main: If True, call main() at end.
            module_name: Value for __name__ ("__main__" for entry point, module name otherwise).
            guarded: False for an init that runs nothing, which needs no run-once guard.
        """
        self.ctx.emit_module_source_block(out, stmts)
        self._write_init_prologue(out, guarded)

        self.ctx.reset_scope()
        # Pre-seed with global names and types so re-declarations become assignments
        if global_types:
            self.ctx.declared_vars = set(global_types.keys())
            self.ctx.var_types = {name: typ for name, typ in global_types.items() if typ is not None}
            self.ctx.pointer_locals = {
                name for name, typ in global_types.items()
                if typ and not typ.is_value_type() and not typ.needs_wrapper()
            }
        self.ctx.slots.reset(global_scope=True)
        analyzer = self.ctx.analyzer
        carrier = analyzer.ctx.module_init_function
        scan = analyzer.function_scan_results.get(carrier)
        if scan:
            self.ctx.reassigned_vars = scan.reassigned - self.ctx.global_declared_vars
            self.ctx.rvalue_reassigned_vars = scan.rvalue_reassigned - self.ctx.global_declared_vars
            self.ctx.lvalue_reassigned_vars = scan.lvalue_reassigned - self.ctx.global_declared_vars
        else:
            self.ctx.reassigned_vars = set()
            self.ctx.rvalue_reassigned_vars = set()
            self.ctx.lvalue_reassigned_vars = set()
        self.ctx.move_through_vars = set(
            analyzer.function_move_through_vars.get(carrier, ()))
        self.ctx.current_ns = self.ctx.analyzer.global_ns
        self.ctx.indent_level = 1

        from ..thir.emit import ModuleCounter, TempSink, emit_thir_body
        # `global_scope`: slots spell `static __global_slot_N` at this scope.
        # The ctx seeding above still runs -- gen_main and the record/global
        # emitters read it after this call.
        with self.ctx.temps.function_scope():
            emit_thir_body(out, self.ctx.thir_top_level, 1,
                           temps=TempSink(self.ctx),
                           with_counter=ModuleCounter(self.ctx, "with_counter"),
                           try_counter=ModuleCounter(self.ctx, "try_except_counter"),
                           finally_guard_counter=ModuleCounter(
                               self.ctx, "finally_guard_counter"),
                           closures=self.closure_spelling(None),
                           global_scope=True)

        self.ctx.current_ns = None
        if has_user_main:
            out.write(f"{INDENT}main();\n")
        out.write("}\n\n")

    @staticmethod
    def _write_init_prologue(out: TextIO, guarded: bool = True) -> None:
        """A module init function's head and its entry guard: a module runs
        once, and is marked started on entry, so an import cycle that comes
        back to it runs nothing (Python's partially initialized module)."""
        out.write("void __tpy_init() {\n")
        if not guarded:
            return
        out.write(f"{INDENT}static bool initialized = false;\n")
        out.write(f"{INDENT}if (initialized) return;\n")
        out.write(f"{INDENT}initialized = true;\n\n")

    def gen_init_decls(self, out: TextIO, modules: list[str]) -> None:
        """Declarations of `modules`' init functions, for a translation unit
        that calls them without including a header that declares them."""
        registry = self.ctx.analyzer.registry
        for name in modules:
            out.write(f"namespace {module_init_namespace(registry, name)} "
                      f"{{ void __tpy_init(); }}\n")
        out.write("\n")

    def gen_native_module_init_source(self, calls: list[str]) -> str:
        """The .cpp of a native module whose init does work: that init alone,
        one guarded definition per binary like a regular module's, so an
        import cycle through the native module sees it in progress."""
        out = StringIO()
        out.write("// Generated by TurboPython Compiler\n")
        # Its own declaration too: no header declares it here, and
        # -Wmissing-declarations flags a definition without one.
        self.gen_init_decls(out, [self.ctx.module_name, *calls])
        ns = native_init_namespace(self.ctx.module_name)
        out.write(f"namespace {ns} {{\n\n")
        self._write_init_prologue(out)
        registry = self.ctx.analyzer.registry
        for target in calls:
            out.write(f"{INDENT}{module_init_function(registry, target)}();\n")
        out.write("}\n\n")
        out.write(f"}} // namespace {ns}\n")
        return out.getvalue()

    def gen_namespace_close(self, out: TextIO) -> None:
        """Close the namespace in source file (for non-entry-point modules)."""
        ns = module_to_cpp_namespace(self.ctx.module_name)
        out.write(f"}} // namespace {ns}\n")

    def gen_main(self, out: TextIO, no_main: bool = False) -> None:
        """Generate __tpy_main() and optionally C++ main().

        Always emits __tpy_main(argc, argv) at global scope which initializes
        sys_argv and calls the entry module's __tpy_init().
        When no_main is False (default), also emits a main() wrapper that turns
        an uncaught SystemExit into the exit status (::tpy::run_main).
        """
        ns = module_to_cpp_namespace(self.ctx.module_name)
        out.write(f"}} // namespace {ns}\n\n")
        out.write("int __tpy_main(int argc, char* argv[]) {\n")
        out.write(f"{INDENT}::tpy::init_sys_argv(argc, argv);\n")
        out.write(f"{INDENT}{module_init_function(self.ctx.analyzer.registry, self.ctx.module_name)}();\n")
        out.write(f"{INDENT}return 0;\n")
        out.write("}\n")
        if not no_main:
            out.write("\nint main(int argc, char* argv[]) {\n")
            out.write(f"{INDENT}return ::tpy::run_main(argc, argv, &__tpy_main);\n")
            out.write("}\n")

    @staticmethod
    def _split_native_name(name: str) -> tuple[str, str]:
        """Split a qualified C++ name into (namespace, bare_name).

        'physics::calc' -> ('physics', 'calc')
        'a::b::func'    -> ('a::b', 'func')
        'func'           -> ('', 'func')
        """
        idx = name.rfind("::")
        if idx == -1:
            return ("", name)
        return (name[:idx], name[idx + 2:])

