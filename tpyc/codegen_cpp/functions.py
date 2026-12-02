"""
TurboPython Function Code Generation

Generates C++ function declarations, definitions, and global variables.
"""

from __future__ import annotations
from typing import Literal, TextIO, TYPE_CHECKING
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

from ..typesys import contains_type_param, make_readonly, pointer_repr_optional, readonly_access, union_borrow_form, varargs_as_const, vararg_pack_is_const
from ..typesys import (
    default_emittable_at, emits_cpp_defaults, none_default_cpp_spelling,
    TpyType, NominalType, OwnType, ReadonlyType, OptionalType, PendingListType, is_fn_type, CallableType,
    VoidType,
    is_protocol_type, is_protocol_union, FunctionInfo, TypeParamRef, unwrap_readonly,
    PtrType, LiteralType, LiteralTag, is_any_str_type,
    is_primitive_type,
    resolve_int_literals, CONST_PARAMS_METHODS,
    error_return_to_cpp, unwrap_ref_type,
    property_getter_returns_storage_ref,
    bare_name, TupleGlobalLayout, global_tuple_layout,
    body_function_info, body_method_info,
    variant_cpp_name_of,
)
from ..parse import TpyFunction, TpyVarDecl, VarLinkage
from ..modules.type_resolution import owning_element_slot
from ..type_def_registry import ParamPassing, record_info_of, is_varargs, is_char_type, is_str_type, is_bytes_type, is_bytes_view_type, protocol_info_of, is_fixed_int_type, is_big_int_type
from ..parse.nodes import (
    TpyExpr, TpyFloatLiteral, TpyBoolLiteral, TpyStrLiteral,
    TpyBytesLiteral, TpyNoneLiteral, TpyUnaryOp, TpyTypeParamConstruct,
    TpyCall, TpyName, TpyFieldAccess, TpyStmt,
)
from .context import INDENT, module_to_cpp_namespace, escape_cpp_name, forward_param, qualified_cpp_name, cpp_string_literal_expr, cpp_bytes_literal_span, cpp_bytes_literal_owned, expand_cpp_template, enum_member_cpp, module_variable_cpp, CodeGenError, module_init_function, module_init_namespace, native_init_namespace
from . import emit_prims
from .param_const import decide_param_const, ParamConstDecision, signature_passings
from ..typesys import declared_param_consts
from .type_resolution import (resolve_global_binding_type,
                              resolve_stmt_type_cascade)
from .numeric_literals import render_int_literal_value
from ..sema.literal_utils import (fixed_int_literal_value_from_expr,
                                  literal_value_from_expr)
from ..sema.landings import (default_boundary, landing_exempt,
                             literal_token_type, member_at, renders_as,
                             union_members)
from ..sema.registration import default_written_type
from ..emitted_members import (
    EmittedMember, RefQualifier, signature_is_template,
)
from .protocols import signature_return_cpp

if TYPE_CHECKING:
    from .context import CodeGenContext
    from .types import TypeResolver
    from .protocols import ProtocolGenerator
    from ..sema import SemanticAnalyzer


def _pointer_slot_cpp(var_type: TpyType, cpp_type: str) -> str:
    """A pointer-slot global's C++ type: `T*`, `const T*` when the global
    only has readonly access to what it points at."""
    return f"const {cpp_type}*" if readonly_access(var_type) else f"{cpp_type}*"


def default_emittable(defaults: list, i: int, n_params: int,
                      ptype: 'TpyType | None',
                      params: 'list | None',
                      is_member: bool,
                      func: 'TpyFunction | None') -> bool:
    """Can parameter `i`'s default be a C++ default argument? Thin adapter over
    `default_emittable_at`, which is the one definition the call-site fill is
    the complement of. `func` is the def whose declaration is written; a
    declaration written for no def (a record's constructor) is TPy's own."""
    slots = [(t, defaults[j] if j < len(defaults) else None)
             for j, (_n, t) in enumerate(params or [])] if params else [
        (ptype, defaults[j] if j < len(defaults) else None)
        for j in range(n_params)]
    emits = func is None or emits_cpp_defaults(func)
    return (default_emittable_at(slots, i, is_member, emits)
            if i < len(slots) else False)


_EMPTY_VARIADIC = object()


def empty_variadic_default(func: 'TpyFunction | None', params: list,
                           defaults: list | None, i: int,
                           is_member: bool) -> bool:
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
    return default_emittable_at(slots, i, is_member, True)


def _const_ref(passing: ParamPassing) -> bool:
    """A protocol parameter's published passing, a reference to the type
    deduced from (or adapted to) its argument: whether it is const."""
    assert passing in (ParamPassing.CONST_REF, ParamPassing.MUT_REF), passing
    return passing is ParamPassing.CONST_REF


# Zero-arg scalar constructors that codegen to `0` (as opposed to
# aggregate init `{}`). Covers every fixed-int width plus the three
# bare numeric/bool builtins -- misnamed `_FIXED_INT_NAMES` historically.
_SCALAR_ZERO_CTOR_NAMES = {
    "int8", "int16", "int32", "int64",
    "uint8", "uint16", "uint32", "uint64",
    "int", "float", "bool",
}


# A `None` into a structural-protocol parameter, which is a template: the
# argument names the `T_x = std::nullptr_t` instantiation.
NULL_PROTOCOL_ARG_CPP = "static_cast<std::nullptr_t*>(nullptr)"


def factory_default_to_cpp(field_type: TpyType) -> str:
    """Return the C++ default value for a factory-default field.

    User records need explicit ctor call (their ctors are explicit);
    containers (list, dict, etc.) use aggregate init.
    """
    inner = field_type.wrapped if isinstance(field_type, OwnType) else field_type
    if isinstance(inner, NominalType) and inner.is_user_record:
        return f"{inner.to_cpp()}()"
    return "{}"


def type_member_default_cpp(analyzer: SemanticAnalyzer, expr: TpyFieldAccess) -> str | None:
    """C++ for a default sema resolved to a member of a class or enum
    (`check_type_member_default`): the scoped enumerator of `enum_member_of`
    (`Color.RED` -> `::tpyapp::m::Color::RED`) or the class constant of
    `class_constant_owner` (`Outer.LIMIT` -> `::tpyapp::m::Outer::LIMIT`).
    None when sema stamped neither."""
    if expr.enum_member_of is not None:
        return enum_member_cpp(expr.enum_member_of, analyzer.ctx.module_name,
                               expr.field)
    owner = expr.class_constant_owner
    if owner is None:
        return None
    if owner.is_native or owner.type_params or owner.defining_module is None:
        # The access spelling the expression lowering uses: a native rename,
        # or a generic class's constant, which a member's default reads in
        # its class's scope (no instantiation renderer here).
        # Imported here: the THIR lowering imports this module.
        from ..thir.lower.predicates import _class_constant_cpp
        return _class_constant_cpp(expr, analyzer, None)
    # Fully qualified, as a module constant: a default argument is read
    # where it is spelled -- inside a class whose member or nested type may
    # shadow the owner's name, or in @export glue outside the namespace.
    module = (analyzer.ctx.cpp_module_name
              if owner.defining_module == analyzer.ctx.module_name
              else owner.defining_module)
    cc = owner.class_constants.get(expr.field)
    member = (cc.native_name if cc is not None and cc.native_name
              else escape_cpp_name(expr.field))
    return f"{qualified_cpp_name(module, owner.name)}::{member}"


def _module_var_default_cpp(analyzer: SemanticAnalyzer, module: str,
                            name: str) -> str:
    """A module constant as a default argument: a `native_global` by its
    bound symbol, any other by its defining module's qualified name -- a
    bare name would be looked up from the declaration, where an inherited
    class member or an earlier parameter of that name shadows it."""
    return module_variable_cpp(analyzer.registry, module, name)[0]


def default_to_cpp(ctx: 'CodeGenContext', expr: TpyExpr, ptype: TpyType) -> str:
    """Convert a constant default expression to its C++ representation."""
    return union_default_cpp(ctx.analyzer, expr, ptype) or \
        default_to_cpp_from_analyzer(ctx.analyzer, expr, ptype)


def union_default_cpp(analyzer, expr: TpyExpr,
                      ptype: TpyType) -> 'str | None':
    """A default at a union slot in the member sema landed it in
    (`commit_default_landing`): spelled as that member's own C++ value --
    an int literal in the member's own width, a bytes literal owned, a
    zero-argument constructor of the member its value-initialization, any
    other value converted to the alternative where its render has another
    type (`landings.renders_as`). None where the slot is no union, the
    default is `None`, or the member is decided per instantiation
    (`landing_exempt`). A union default with no recorded member is an
    internal error: no code after sema chooses one."""
    union = union_members(ptype)
    if union is None or isinstance(expr, TpyNoneLiteral):
        return None
    member = member_at(analyzer.ctx.union_landings, default_boundary(expr))
    if member is None:
        if landing_exempt(ptype, default_written_type(analyzer.ctx, expr)):
            return None
        raise CodeGenError(
            f"internal error: a default at '{ptype}' with no union member "
            f"recorded", expr.loc)
    member = unwrap_readonly(member)
    value = fixed_int_literal_value_from_expr(expr)
    if value is None:
        lit = literal_value_from_expr(expr)
        value = lit.value if lit is not None and lit.tag is LiteralTag.INT \
            else None
    if value is not None and (is_fixed_int_type(member)
                              or is_big_int_type(member)):
        return render_int_literal_value(
            value, member, default_int_type=analyzer.ctx.default_int_type,
            type_to_cpp=lambda t: t.to_cpp(), exact_type=True)
    if isinstance(expr, TpyBytesLiteral) and is_bytes_type(member):
        # The union holds the owned buffer, never a view of the literal.
        return cpp_bytes_literal_owned(expr.value)
    if (isinstance(expr, TpyCall) and not expr.args
            and renders_as(default_written_type(analyzer.ctx, expr),
                           member, analyzer.registry)):
        return f"{member.to_cpp()}{{}}"
    rendered = default_to_cpp_from_analyzer(analyzer, expr, member)
    if renders_as(_default_render_type(analyzer, expr), member,
                  analyzer.registry):
        return rendered
    return f"static_cast<{member.to_cpp()}>({rendered})"


def _default_render_type(analyzer, expr: TpyExpr) -> 'TpyType | None':
    """The TPy type whose C++ `default_to_cpp_from_analyzer` renders a
    non-int default as: a literal's own token (`literal_token_type`), a
    scalar constructor's argument, a named constant's or member's own
    type; None for a render no TPy type names (a string literal, a braced
    list)."""
    if isinstance(expr, (TpyFloatLiteral, TpyBoolLiteral)):
        return literal_token_type(expr.value)
    if isinstance(expr, TpyUnaryOp) and expr.op == "-":
        return _default_render_type(analyzer, expr.operand)
    if isinstance(expr, TpyCall):
        # `float32(1.5)` renders its argument.
        return (_default_render_type(analyzer, expr.args[0])
                if expr.args else None)
    if isinstance(expr, (TpyName, TpyFieldAccess)):
        return default_written_type(analyzer.ctx, expr)
    return None


def default_to_cpp_from_analyzer(analyzer, expr: TpyExpr,
                                 ptype: TpyType) -> str:
    """`default_to_cpp` keyed on the analyzer directly -- the slice of ctx
    it reads."""
    if isinstance(expr, TpyTypeParamConstruct):
        return f"{expr.param_name}{{}}"
    lit = literal_value_from_expr(expr)
    if lit is not None and lit.tag is LiteralTag.INT:
        # Route int-literal defaults (bare or unary-minus) through the shared
        # renderer so a >int32 value pins its C++ width -- a bare `long` token
        # converts to BigInt ambiguously on macOS. Before the generic
        # unary-minus arm below, so a negated literal renders from its signed
        # value (not a `-` prefixed onto the positive token's width).
        return render_int_literal_value(
            lit.value, ptype,
            default_int_type=analyzer.ctx.default_int_type,
            type_to_cpp=lambda t: t.to_cpp())
    if isinstance(expr, TpyFloatLiteral):
        v = repr(expr.value)
        if '.' not in v and 'e' not in v and 'E' not in v:
            v += '.0'
        return v
    if isinstance(expr, TpyBoolLiteral):
        return "true" if expr.value else "false"
    if isinstance(expr, TpyStrLiteral):
        if is_char_type(ptype) and len(expr.value) == 1:
            ch = expr.value[0]
            if ch == "'":
                return "'\\''"
            if ch == '\\':
                return "'\\\\'"
            return f"'{ch}'"
        return cpp_string_literal_expr(expr.value)
    if isinstance(expr, TpyBytesLiteral):
        if not expr.value:
            return "{}"
        # bytes/BytesView params both lower to ::tpy::BytesView; pinning
        # the literal to static storage avoids a per-call vector allocation.
        if is_bytes_view_type(ptype) or is_bytes_type(ptype):
            return cpp_bytes_literal_span(expr.value)
        return cpp_bytes_literal_owned(expr.value)
    if isinstance(expr, TpyNoneLiteral):
        return none_default_cpp_spelling(ptype)
    if isinstance(expr, TpyName):
        # A name resolved where the default is written (sema's
        # `resolve_default`): a class constant of the def's class, or a
        # Final module constant.
        ref = expr.default_referent
        if ref is not None and ref.class_owner is not None:
            member = type_member_default_cpp(analyzer, TpyFieldAccess(
                obj=expr, field=expr.name, class_constant_owner=ref.class_owner))
            # A generic class's constant: a member's default argument is
            # looked up in its class's scope.
            return member if member is not None else escape_cpp_name(expr.name)
        if ref is not None and ref.module_var is not None:
            return _module_var_default_cpp(analyzer, *ref.module_var)
        return escape_cpp_name(expr.name)
    if isinstance(expr, TpyFieldAccess):
        member = type_member_default_cpp(analyzer, expr)
        if member is not None:
            return member
        if expr.module_var_access is not None:
            return _module_var_default_cpp(analyzer, *expr.module_var_access)
        raise CodeGenError(
            f"default value '{expr.field}' is not a resolvable enum member "
            f"or class constant", expr.loc)
    if isinstance(expr, TpyUnaryOp) and expr.op == "-":
        return f"-{default_to_cpp_from_analyzer(analyzer, expr.operand, ptype)}"
    if isinstance(expr, TpyCall):
        # int32(5) -> just the literal value
        if expr.args:
            return default_to_cpp_from_analyzer(analyzer, expr.args[0], ptype)
        # Zero-arg call: int32() -> 0, list()/dict()/Record() -> {}
        if isinstance(expr.func, TpyName) and expr.func_name in _SCALAR_ZERO_CTOR_NAMES:
            return "0"
        return factory_default_to_cpp(ptype)
    return "0"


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

    def _collect_fn_params(self, params: list[tuple[str, TpyType]]) -> list[tuple[int, str, CallableType]]:
        """Collect Fn-typed parameters: returns (fn_index, param_name, fn_type)."""
        result = []
        idx = 0
        for pname, ptype in params:
            if is_fn_type(ptype):
                result.append((idx, pname, ptype))
                idx += 1
        return result

    def _gen_fn_template_parts(
        self, fn_params: list[tuple[int, str, CallableType]],
    ) -> tuple[list[str], list[str]]:
        """Generate template params and requires clauses for Fn-typed params.

        Returns (template_parts, requires_parts).
        """
        template_parts = []
        requires_parts = []
        for idx, pname, fn_type in fn_params:
            template_parts.append(f"typename __F{idx}")
            # Build requires clause: { __fn(__a0, __a1, ...) } -> std::convertible_to<R>
            req_params_list = [f"__F{idx}& __fn"] + [
                f"{pt.to_cpp_param_type()} __a{i}" for i, pt in enumerate(fn_type.param_types)
            ]
            # A parameter an instantiation may own (`T` at `T = Own[X]` is
            # `X&&`) is forwarded as declared, as the body's call hands it.
            call_args = ", ".join(
                f"static_cast<decltype(__a{i})&&>(__a{i})"
                if contains_type_param(pt) or isinstance(pt, OwnType)
                else f"__a{i}"
                for i, pt in enumerate(fn_type.param_types))
            if isinstance(fn_type.return_type, VoidType):
                requires_parts.append(
                    f"requires({', '.join(req_params_list)}) {{\n"
                    f"    __fn({call_args});\n"
                    f"}}"
                )
            else:
                # A borrow contract asks the callable for an lvalue, an
                # owning one with a reference payload for a value: either
                # other form would convert into the slot by a copy.
                call = f"__fn({call_args})"
                ret_cpp = fn_type.return_type.to_cpp()
                form = ""
                if fn_type.returns_borrow():
                    ret_cpp = fn_type.contract_return().to_cpp_return()
                    form = (f"\n    requires std::is_lvalue_reference_v"
                            f"<decltype({call})>;")
                elif fn_type.returns_owned_object():
                    form = (f"\n    requires !std::is_reference_v"
                            f"<decltype({call})>;")
                # An open result takes its instantiation's storage form
                # (`X` at `R = Own[X]`).
                concept = ("::tpy::returns_form"
                           if contains_type_param(fn_type.return_type)
                           and not fn_type.returns_borrow()
                           else "std::convertible_to")
                if concept == "::tpy::returns_form":
                    # The concept peels the owned tag itself.
                    ret_cpp = fn_type.return_type.to_cpp_tag()
                requires_parts.append(
                    f"requires({', '.join(req_params_list)}) {{\n"
                    f"    {{ {call} }}"
                    f" -> {concept}<{ret_cpp}>;{form}\n"
                    f"}}"
                )
        return template_parts, requires_parts

    @staticmethod
    def _merge_fn_into_header(
        base_header: str,
        fn_tpl_parts: list[str],
        fn_req_parts: list[str],
        indent: str = "",
    ) -> str:
        """Merge Fn template params/requires into an existing (or empty) template header.

        indent: prefix for continuation lines (e.g. INDENT for method context).
        """
        def _indent_requires(req_str: str) -> str:
            """Indent all lines of a requires clause."""
            lines = req_str.split("\n")
            return "\n".join(f"{indent}  {line}" for line in lines)

        if base_header:
            header_lines = base_header.rstrip("\n").split("\n")
            tpl_line = header_lines[0].strip()
            inner = tpl_line[len("template<"):-1]
            all_parts = inner + ", " + ", ".join(fn_tpl_parts) if inner else ", ".join(fn_tpl_parts)
            new_tpl = f"template<{all_parts}>"

            existing_requires = ""
            if len(header_lines) > 1 and header_lines[1].strip().startswith("requires"):
                existing_requires = header_lines[1].strip()
            if existing_requires and fn_req_parts:
                fn_clause = _indent_requires(" && ".join(fn_req_parts))
                return f"{new_tpl}\n{indent}  {existing_requires} &&\n{fn_clause}\n"
            elif fn_req_parts:
                fn_clause = _indent_requires("requires " + " && ".join(fn_req_parts))
                return f"{new_tpl}\n{fn_clause}\n"
            elif existing_requires:
                return f"{new_tpl}\n{indent}  {existing_requires}\n"
            return f"{new_tpl}\n"
        else:
            tpl = f"template<{', '.join(fn_tpl_parts)}>"
            if fn_req_parts:
                fn_clause = _indent_requires("requires " + " && ".join(fn_req_parts))
                return f"{tpl}\n{fn_clause}\n"
            return f"{tpl}\n"

    def _gen_template_header_with_fn(
        self, func: TpyFunction,
        proto_params: list,
        *, emit_defaults: bool = True,
        indent: str = "",
    ) -> str:
        """Generate a template header that includes both protocol and Fn params.

        indent: prefix for continuation lines (e.g. INDENT for method context).
        """
        fn_params = self._collect_fn_params(func.params)
        base_header = self.protocols.gen_combined_template_header(
            func.type_params, proto_params, func.type_param_bounds,
            emit_defaults=emit_defaults,
        )
        if not fn_params:
            return base_header

        fn_tpl_parts, fn_req_parts = self._gen_fn_template_parts(fn_params)
        return self._merge_fn_into_header(base_header, fn_tpl_parts, fn_req_parts, indent=indent)

    def gen_params(self, params: list[tuple[str, TpyType]],
                   func_type_params: list[str] | None = None,
                   *, const_params: bool = False,
                   reassigned_params: set[str] | None = None,
                   mutated_params: frozenset[int] | None = None,
                   addr_escapes_params: frozenset[int] = frozenset(),
                   defaults: list | None = None,
                   emit_defaults: bool = False,
                   class_type_params: set[str] | None = None,
                   func: 'TpyFunction | None' = None,
                   is_member: bool = False) -> str:
        """Generate function parameter list.

        Own[T] params are emitted as T&& (rvalue ref) for concrete T, or
        std::type_identity_t<T>&& for template T (prevents forwarding-ref
        deduction). Callers always pass std::move() at last use; non-last-use
        copies are inserted at the call site with a warning.

        const_params: use to_cpp_const_param (const T& for generics). Needed
        for constructors and const method overloads that must accept temporaries.

        reassigned_params: params that are reassigned in the function body.
        Types normally passed as const ref (BigInt, str) get a renamed C++
        param (__param_X) so the body can shadow it with a mutable local copy.

        mutated_params: frozenset of param indices with confirmed mutations.
        When provided, non-mutated params that are not reassigned get const T&
        instead of T& (read-only binding). None = conservative (T& for all).

        defaults: list of TpyExpr | None aligned with params.
        emit_defaults: if True, append ' = <value>' for params with defaults.
        """
        parts = []
        fn_idx = 0
        member = is_member or bool(func and func.is_method)
        for i, (pname, ptype) in enumerate(params):
            cpp_pname = escape_cpp_name(pname)
            # Fn params become forwarding-ref template params
            if is_fn_type(ptype):
                part = f"__F{fn_idx}&& {cpp_pname}"
                fn_idx += 1
                if emit_defaults and defaults and default_emittable(defaults, i, len(params), ptype, params, member, func):
                    part += f" = {default_to_cpp(self.ctx, defaults[i], ptype)}"
                parts.append(part)
                continue
            own = unwrap_readonly(unwrap_ref_type(ptype))
            if (part := self._vararg_pack_param(pname, ptype, func)) is not None:
                if emit_defaults and defaults and default_emittable(defaults, i, len(params), ptype, params, member, func):
                    part += f" = {default_to_cpp(self.ctx, defaults[i], ptype)}"
                elif emit_defaults and empty_variadic_default(
                        func, params, defaults, i, member):
                    part += " = {}"
                parts.append(part)
                continue
            if (reassigned_params and pname in reassigned_params
                    and ptype.param_needs_copy_for_reassign()):
                # Rename param so the body can declare a mutable local with the original name
                part = ptype.to_cpp_param(f"__param_{cpp_pname}")
            else:
                is_pvu = union_borrow_form(own) is not None
                decision = decide_param_const(
                    ptype,
                    index=i,
                    pname=pname,
                    mutated_params=mutated_params,
                    addr_escapes_params=addr_escapes_params,
                    reassigned_params=reassigned_params,
                    borrow_union=is_pvu,
                    const_params=const_params,
                )
                part = self._emit_param_with_decision(
                    decision, ptype, cpp_pname)
            # Own[T] where T is a class-level type param: std::type_identity_t is
            # redundant (T is already bound, T&& is a plain rvalue ref, not forwarding).
            # Only function-level type params need the deduction guard.
            if (isinstance(ptype, OwnType) and isinstance(ptype.wrapped, TypeParamRef)
                    and class_type_params is not None
                    and ptype.wrapped.name in class_type_params):
                tp_cpp = ptype.wrapped.to_cpp()
                part = part.replace(f"std::type_identity_t<{tp_cpp}>&&", f"{tp_cpp}&&")
            if emit_defaults and defaults and default_emittable(defaults, i, len(params), ptype, params, member, func):
                part += f" = {default_to_cpp(self.ctx, defaults[i], ptype)}"
            elif emit_defaults and empty_variadic_default(
                    func, params, defaults, i, member):
                part += " = {}"
            parts.append(part)
        return ", ".join(parts)

    def _vararg_pack_param(self, pname: str, ptype: TpyType,
                           func: 'TpyFunction | None') -> str | None:
        """`func`'s `*args` parameter `pname` as `tpy::varargs<T>`
        (`varargs<const T>` for a pack emitted const, `vararg_pack_is_const`:
        the element's readonly-ness drives const access), or None when
        `pname` is not its pack."""
        bare = unwrap_ref_type(ptype)
        if not (func and func.vararg_name and pname == func.vararg_name
                and is_varargs(bare)):
            return None
        pack = varargs_as_const(bare) if vararg_pack_is_const(pname, func) else bare
        inner_cpp = self.types.varargs_elem_cpp(pack.type_args[0])
        return f"::tpy::varargs<{inner_cpp}> {escape_cpp_name(pname)}"

    def gen_c_params(self, params: list[tuple[str, TpyType]]) -> str:
        """Generate parameter list for extern \"C\" declarations.

        Uses C-compatible types: str maps to const char* instead of
        std::string_view (which is not ABI-compatible with C).
        """
        parts = []
        for pname, ptype in params:
            cpp_pname = escape_cpp_name(pname)
            if is_any_str_type(ptype):
                parts.append(f"const char* {cpp_pname}")
            else:
                parts.append(ptype.to_cpp_param(cpp_pname))
        return ", ".join(parts)

    def gen_params_with_protocols(self, params: list[tuple[str, TpyType]],
                                   func_type_params: list[str] | None = None,
                                   *, const_params: bool = False,
                                   mutated_params: frozenset[int] | None = None,
                                   defaults: list | None = None,
                                   emit_defaults: bool = False,
                                   func: TpyFunction,
                                   is_member: bool = False,
                                   passings: 'dict[str, ParamPassing]') -> str:
        """Generate function parameter list, using template types for protocol params.

        Static protocols use template types (T_paramname) and @dynamic ones
        concrete base class& reference params, each const as `passings`
        (`published_passings`) says.
        Nullable protocol params emit const T_paramname* (pointer repr).
        const_params: emit to_cpp_const_param for non-protocol params.
        mutated_params: frozenset of param indices with confirmed mutations (same
        semantics as gen_params), for non-protocol params and a nullable
        @dynamic one.

        `func` is required: it names the `*args` pack, whose emitted const
        every declaration and the definition must agree on, and carries the
        same member fallback as gen_params (a default's C++ legality depends
        on whether the declaration sits inside a record).
        """
        result = []
        fn_idx = 0
        member = is_member or bool(func and func.is_method)
        for i, (pname, ptype) in enumerate(params):
            cpp_pname = escape_cpp_name(pname)
            # Fn params become forwarding-ref template params (same as gen_params)
            if is_fn_type(ptype):
                part = f"__F{fn_idx}&& {cpp_pname}"
                fn_idx += 1
                if emit_defaults and defaults and default_emittable(defaults, i, len(params), ptype, params, member, func):
                    part += f" = {default_to_cpp(self.ctx, defaults[i], ptype)}"
                result.append(part)
                continue
            unwrapped = unwrap_readonly(unwrap_ref_type(ptype))
            if (part := self._vararg_pack_param(pname, ptype, func)) is not None:
                pass
            elif self.protocols.is_static_protocol_param(ptype):
                # Unified static protocol handling (single, optional, or union)
                info = self._find_protocol_param_info(pname, ptype)
                # Own[Protocol] and owning element slots (`Iterable[Own[T]]`)
                # use a forwarding ref (T&&): the argument handed over arrives
                # as a value, a lent one as an lvalue reference.
                is_own_protocol = isinstance(unwrapped, OwnType)
                owning = owning_element_slot(unwrapped, self.ctx.analyzer.registry)
                if info and info.has_none:
                    part = f"const T_{pname}* {cpp_pname}"
                elif (is_own_protocol or owning
                      or not _const_ref(passings[pname])):
                    # A deduced parameter the callee writes binds what its
                    # concrete twin is handed -- the twin's own copy, or the
                    # caller's object for a reference twin -- as a frame
                    # factory's deduced parameter does: a `T&` binds no
                    # prvalue.
                    part = f"T_{pname}&& {cpp_pname}"
                else:
                    part = f"const T_{pname}& {cpp_pname}"
            else:
                # Check for @dynamic protocol
                inner_unwrapped = unwrapped.inner if isinstance(unwrapped, OptionalType) else unwrapped
                resolved = self.protocols.resolve_type_for_codegen(inner_unwrapped)
                if (is_protocol_type(resolved)
                        and (pi := protocol_info_of(resolved))
                        and pi.is_dynamic):
                    base_type = self.protocols.get_dynamic_base_name(resolved)
                    if isinstance(unwrapped, OptionalType):
                        # Its published passing is a pointer, which carries
                        # no const: the declared and mutation verdicts
                        # decide it here.
                        is_const = (isinstance(ptype, ReadonlyType)
                                    or (mutated_params is not None
                                        and i not in mutated_params))
                    else:
                        is_const = _const_ref(passings[pname])
                    const_kw = "const " if is_const else ""
                    if isinstance(unwrapped, OptionalType):
                        # Nullable @dynamic protocol param needs pointer-repr (a
                        # reference can't be null), mirroring Optional[concrete
                        # polymorphic root].
                        part = f"{const_kw}{base_type}* {cpp_pname}"
                    else:
                        part = f"{const_kw}{base_type}& {cpp_pname}"
                else:
                    own = unwrap_readonly(ptype)
                    is_pvu = union_borrow_form(own) is not None
                    decision = decide_param_const(
                        ptype,
                        index=i,
                        pname=pname,
                        mutated_params=mutated_params,
                        borrow_union=is_pvu,
                        const_params=const_params,
                    )
                    part = self._emit_param_with_decision(decision, ptype, cpp_pname)
            if emit_defaults and defaults and default_emittable(defaults, i, len(params), ptype, params, member, func):
                part += f" = {default_to_cpp(self.ctx, defaults[i], ptype)}"
            result.append(part)
        return ", ".join(result)

    def _find_protocol_param_info(self, pname: str, ptype: TpyType):
        """Find ProtocolParamInfo for a single param (helper for gen_params_with_protocols)."""
        infos = self.protocols.get_all_protocol_params([(pname, ptype)])
        return infos[0] if infos else None

    def published_passings(self, func: TpyFunction) -> dict[str, ParamPassing]:
        """How each parameter of `func` is passed, as THIR publishes it
        (`THIRParam.passing`), by parameter name: read off the module's
        lowered function or constructor, or the published resumable frame.
        A declaration with no lowered body passes as declared."""
        lowered = None
        for table in (self.ctx.thir_functions, self.ctx.thir_constructors,
                      self.ctx.thir_resumable_frames):
            if lowered is None:
                lowered = table.get(func)
        assert lowered is not None or not (func.is_generator or func.is_async), (
            "a resumable frame publishes its parameters before its signature", func.name)
        if lowered is None:
            types = tuple(t for _, t in func.params)
            consts = declared_param_consts(
                types, is_pure=func.is_pure,
                is_readonly=func.emits_whole_const)
            return dict(zip((n for n, _ in func.params), signature_passings(types, consts), strict=True))
        return {n: p.passing for (n, _), p in zip(func.params, lowered.params)}

    def shim_return_cpp(self, method: TpyFunction) -> str:
        """The return a shim delegating to `method` (an operator, the call
        operator) spells: the method's own, so the delegation binds whatever
        the method hands back."""
        return self._resolve_return_type(method.return_type,
                                         error_return=method.error_return)

    def _resolve_return_type(self, return_type: TpyType, *, const: bool = False,
                             error_return: str | None = None) -> str:
        """Map a return type to C++, using Base& for @dynamic protocols.

        If error_return is set, wraps the return type in std::expected<T, E>.
        """
        cpp_error = error_return_to_cpp(error_return, self.ctx.analyzer.ctx.module_name, self.ctx.analyzer.registry) if error_return else None
        return signature_return_cpp(return_type, self.ctx.analyzer,
                                    const=const, cpp_error=cpp_error)

    @staticmethod
    def _emit_param_with_decision(
        decision: ParamConstDecision,
        ptype: 'TpyType',
        cpp_pname: str,
    ) -> str:
        """Emit the C++ spelling of a param given its const decision.

        One spelling per verdict for every type: a pointer-variant union's
        const form is the const-pointee one, which `to_cpp_const_param`
        renders, so the family needs no branch of its own.
        """
        if not decision.signature_const:
            return ptype.to_cpp_param(cpp_pname)
        return ptype.to_cpp_const_param(cpp_pname)

    def _build_param_const_sets(
        self,
        params: list[tuple[str, 'TpyType']],
        mutated_params: 'frozenset[int] | None',
        reassigned_params: 'set[str] | None' = None,
        use_const_params: bool = False,
        addr_escapes_params: 'frozenset[int]' = frozenset(),
    ) -> tuple[set[str], set[str]]:
        """Compute (const_ref_params, deep_const_borrow_params) in one pass.

        - const_ref_params: param names emitted as `const T&` in C++. Body
          codegen uses this to emit explicit `const T&` / `T&` for
          element-borrow locals instead of `auto&`. Tracks ordinary
          T&-shaped params and ptr-variant unions; Optional and Tuple
          surfaces have their own semantics in deep_const_borrow_params.
        - deep_const_borrow_params: param names whose inner spelling is
          const everywhere it surfaces (Optional `const T*`, tuple slots
          `const T*` / `const T&`). Read by body codegen for unpacked
          locals, alias propagation, and call-site lowering.
        """
        const_ref: set[str] = set()
        deep: set[str] = set()
        for i, (pname, ptype) in enumerate(params):
            inner = unwrap_readonly(unwrap_ref_type(ptype))
            decision = decide_param_const(
                ptype,
                index=i,
                pname=pname,
                mutated_params=mutated_params,
                addr_escapes_params=addr_escapes_params,
                reassigned_params=reassigned_params,
                borrow_union=union_borrow_form(inner) is not None,
                const_params=use_const_params,
            )
            if decision.signature_const and (
                    inner.is_ref_param() or union_borrow_form(inner) is not None):
                const_ref.add(pname)
            if decision.deep_borrow_const:
                deep.add(pname)
        return const_ref, deep

    def compute_body_const_sets(
        self, func: TpyFunction, record_name: str | None
    ) -> tuple[set[str], set[str]]:
        """Compute (const_ref_params, deep_const_borrow_params) for a function
        or record method body."""
        rp = self._get_reassigned_params(func)
        if record_name is None:
            mp = self._get_func_mutated_params(func)
            ae = self._get_func_addr_escapes(func)
            use_const_params = func.emits_const
        else:
            mp = self._get_method_mutated_params(func, record_name)
            ae = self._get_method_addr_escapes(func, record_name)
            # Inplace dunders take const params even though they mutate self;
            # auto_readonly_params_resolved means the parser clone already
            # marked params with ReadonlyType, so don't blanket-apply.
            use_const_params = (func.emits_whole_const
                                or func.name in CONST_PARAMS_METHODS)
        crp, dcbp = self._build_param_const_sets(
            func.params, mp, rp, use_const_params, addr_escapes_params=ae)
        # `_build_param_const_sets` only looks at `func.params`; `self` isn't
        # in there, so the readonly-self add lives at the caller.
        if func.emits_const and record_name is not None:
            crp.add("self")
        return crp, dcbp

    def _get_reassigned_params(self, func: TpyFunction) -> set[str] | None:
        """Get the set of param names reassigned in the function body, or None."""
        scan = self.ctx.analyzer.function_scan_results.get(func)
        if not scan:
            return None
        param_names = {pname for pname, _ in func.params}
        result = scan.reassigned & param_names
        return result if result else None

    def _func_body_info(self, func: TpyFunction) -> FunctionInfo | None:
        """The FunctionInfo carrying `func`'s analysis facts; None for a
        declaration-only stub (@native, a @dispatch binding)."""
        if func.is_stub:
            return None
        return body_function_info(self.ctx.analyzer.registry, func)

    def _method_body_info(self, method: TpyFunction, record_name: str) -> FunctionInfo | None:
        """The FunctionInfo carrying `method`'s analysis facts; None for a
        declaration-only stub."""
        if method.is_stub:
            return None
        return body_method_info(self.ctx.analyzer.registry.get_record(record_name), method)

    def _get_func_mutated_params(self, func: TpyFunction) -> frozenset[int] | None:
        """Return finalized mutated_params for a free function, or None if unavailable."""
        fi = self._func_body_info(func)
        return fi.mutated_params if fi is not None else None

    def _get_func_addr_escapes(self, func: TpyFunction) -> frozenset[int]:
        """Return param indices whose address escapes via a mutable Ptr[T] field."""
        fi = self._func_body_info(func)
        return fi.addr_escapes_params if fi is not None else frozenset()

    def _get_method_mutated_params(self, method: TpyFunction, record_name: str) -> frozenset[int] | None:
        """Return finalized mutated_params for a record method, or None if unavailable."""
        fi = self._method_body_info(method, record_name)
        return fi.mutated_params if fi is not None else None

    def _get_method_addr_escapes(self, method: TpyFunction, record_name: str) -> frozenset[int]:
        """Return method param indices whose address escapes via a mutable Ptr[T] field."""
        fi = self._method_body_info(method, record_name)
        return fi.addr_escapes_params if fi is not None else frozenset()

    def _has_dynamic_protocol_params(self, params: list[tuple[str, TpyType]]) -> bool:
        """Check if any params are @dynamic protocol types (need Base& codegen)."""
        for _, ptype in params:
            unwrapped = unwrap_readonly(unwrap_ref_type(ptype))
            if isinstance(unwrapped, OptionalType):
                unwrapped = unwrapped.inner
            resolved = self.protocols.resolve_type_for_codegen(unwrapped)
            if is_protocol_type(resolved):
                protocol_info = protocol_info_of(resolved)
                if protocol_info and protocol_info.is_dynamic:
                    return True
        return False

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
        proto_params = self.protocols.get_all_protocol_params(func.params)
        has_dynamic = self._has_dynamic_protocol_params(func.params)
        is_generic = bool(func.type_params)
        rp = self._get_reassigned_params(func)
        mp = self._get_func_mutated_params(func)
        ae = self._get_func_addr_escapes(func)
        has_proto_params = bool(proto_params)
        has_fn_params = any(is_fn_type(pt) for _, pt in func.params)

        dfl = func.defaults if func.defaults else None
        effective_ret = func.return_type
        if is_generic or has_proto_params or has_fn_params:
            # Forward decl must carry the same Fn requires clause as the
            # definition; otherwise C++ treats them as two distinct overloads
            # and calls become ambiguous.
            out.write(self._gen_template_header_with_fn(func, proto_params))
            ret_type = self._resolve_return_type(effective_ret, const=func.emits_const,
                                                  error_return=func.error_return)
            params = (self.gen_params_with_protocols(func.params, func.type_params,
                                                     mutated_params=mp,
                                                     defaults=dfl, emit_defaults=True,
                                                     func=func,
                                                     passings=self.published_passings(func))
                      if has_proto_params or has_dynamic
                      else self.gen_params(func.params, func.type_params, reassigned_params=rp,
                                           mutated_params=mp, addr_escapes_params=ae,
                                           defaults=dfl, emit_defaults=True, func=func))
            out.write(f"{ret_type} {name}({params});\n")
        else:
            ret_type = self._resolve_return_type(effective_ret, const=func.emits_const,
                                                  error_return=func.error_return)
            params = (self.gen_params_with_protocols(func.params,
                                                     mutated_params=mp,
                                                     defaults=dfl, emit_defaults=True,
                                                     func=func,
                                                     passings=self.published_passings(func))
                      if has_dynamic
                      else self.gen_params(func.params, func.type_params, reassigned_params=rp,
                                           mutated_params=mp, addr_escapes_params=ae,
                                           defaults=dfl, emit_defaults=True, func=func))
            out.write(f"{ret_type} {name}({params});\n")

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

        # @native(binding="C") and @export(binding="C") use extern "C" linkage
        if func.linkage in (FunctionLinkage.NATIVE_C, FunctionLinkage.EXPORT_C):
            c_name = func.native_name or func.name
            ret_type = func.return_type.to_cpp_return()
            params = self.gen_c_params(func.params)
            out.write(f'extern "C" {ret_type} {c_name}({params});\n')
            return True

        proto_params = self.protocols.get_all_protocol_params(func.params)
        has_dynamic = self._has_dynamic_protocol_params(func.params)
        is_generic = bool(func.type_params)
        rp = self._get_reassigned_params(func)
        mp = self._get_func_mutated_params(func)
        has_proto_params = bool(proto_params)
        has_fn_params = any(is_fn_type(pt) for _, pt in func.params)

        if is_generic or has_proto_params or has_fn_params:
            # Template functions: emit full definition in header so that
            # importing modules can instantiate them.
            if func.is_stub:
                out.write(self._gen_template_header_with_fn(func, proto_params))
                ret_type = self._resolve_return_type(func.return_type)
                params = (self.gen_params_with_protocols(func.params, func.type_params,
                                                         mutated_params=mp, func=func,
                                                         passings=self.published_passings(func))
                          if has_proto_params or has_dynamic
                          else self.gen_params(func.params, func.type_params,
                                               reassigned_params=rp, mutated_params=mp, func=func))
                out.write(f"{ret_type} {escape_cpp_name(func.name)}({params});\n")
            else:
                self.gen_function_def(out, func)
            return True

        # Non-template non-stub: already forward-declared
        if not func.is_stub:
            return False
        ret_type = self._resolve_return_type(func.return_type, const=func.emits_const,
                                              error_return=func.error_return)
        params = (self.gen_params_with_protocols(func.params, mutated_params=mp,
                                                 func=func,
                                                 passings=self.published_passings(func))
                  if has_dynamic
                  else self.gen_params(func.params, func.type_params,
                                       reassigned_params=rp, mutated_params=mp, func=func))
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
        ret_type = func_info.return_type.to_cpp_return()
        params = self.gen_c_params(func_info.params)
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

        if func.linkage == FunctionLinkage.EXPORT_C:
            c_name = func.native_name or func.name
            ret_type = func.return_type.to_cpp_return()
            params = self.gen_c_params(func.params)
            out.write(f'extern "C" {ret_type} {c_name}({params}) {{\n')

            self.gen_body(out, func, return_cpp=ret_type)
            out.write("}\n")
            return

        proto_params = self.protocols.get_all_protocol_params(func.params)
        has_dynamic = self._has_dynamic_protocol_params(func.params)
        is_generic = bool(func.type_params)
        rp = self._get_reassigned_params(func)
        mp = self._get_func_mutated_params(func)
        ae = self._get_func_addr_escapes(func)
        has_proto_params = bool(proto_params)
        has_fn_params = any(is_fn_type(pt) for _, pt in func.params)

        if is_generic or has_proto_params or has_fn_params:
            # Generate combined template header for generic functions and/or protocol params
            # Skip default template args -- already emitted in the forward declaration
            out.write(self._gen_template_header_with_fn(
                func, proto_params, emit_defaults=False,
            ))
            ret_type = self._resolve_return_type(func.return_type, const=func.emits_const,
                                                  error_return=func.error_return)
            params = (self.gen_params_with_protocols(func.params, func.type_params,
                                                     mutated_params=mp, func=func,
                                                     passings=self.published_passings(func))
                      if has_proto_params or has_dynamic
                      else self.gen_params(func.params, func.type_params,
                                           reassigned_params=rp, mutated_params=mp,
                                           addr_escapes_params=ae, func=func))
            out.write(f"{ret_type} {escape_cpp_name(self.emitted_name(func))}({params}) {{\n")
        else:
            ret_type = self._resolve_return_type(func.return_type, const=func.emits_const,
                                                  error_return=func.error_return)
            params = (self.gen_params_with_protocols(func.params, mutated_params=mp,
                                                     func=func,
                                                     passings=self.published_passings(func))
                      if has_dynamic
                      else self.gen_params(func.params, func.type_params,
                                           reassigned_params=rp, mutated_params=mp,
                                           addr_escapes_params=ae, func=func))
            out.write(f"{ret_type} {escape_cpp_name(self.emitted_name(func))}({params}) {{\n")

        self.gen_body(out, func, return_cpp=ret_type)

        out.write("}\n")

    def emitted_name(self, decl: TpyFunction) -> str:
        """The C++ name a free function -- or one variant of a free overload
        set, by the def it was registered from -- is defined and declared
        under."""
        return (variant_cpp_name_of(self.ctx.analyzer.registry.get_function(decl.name), decl)
                or decl.name)


    def _get_dynamic_override_info(self, record_name: str) -> set[str]:
        """The name of every @dynamic virtual the record's class inherits
        (`ProtocolChecker.record_vtable`), so a member of that name is
        emitted `override` -- sema's slot check makes its receiver form the
        slot's. A protocol reached through a concrete parent counts: the
        base class holds its pure virtuals."""
        record_info = self.ctx.analyzer.registry.get_record(record_name)
        if not record_info:
            return set()
        return set(self.ctx.analyzer.protocols.record_vtable(record_info))

    def gen_shim_params(self, method: TpyFunction, record_name: str) -> str:
        """Param list for a delegating operator shim (operator(), the mutable
        operator[] overload), rendered with the same const decisions as the
        target method's own signature.

        A shim that re-derives const-ness from declared types drifts from the
        method emit whenever inference diverges (a mutated or borrow-escaping
        param stays mutable in the method): the shim then binds const and the
        delegation doesn't type-check. Mirrors gen_method_def's non-protocol
        arm; defaults and the reassigned-param rename are omitted (the shim
        declares its own params and forwards by name, so the rename never
        applies, and shims don't repeat C++ default arguments).
        """
        use_const_params = (method.emits_whole_const
                            or method.name in CONST_PARAMS_METHODS)
        return self.gen_params(method.params, method.type_params, const_params=use_const_params,
                               mutated_params=self._get_method_mutated_params(method, record_name),
                               addr_escapes_params=self._get_method_addr_escapes(method, record_name),
                               func=method)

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
                       dynamic_overrides: set[str] | None = None,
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

        overrides = dynamic_overrides or set()

        passings = self.published_passings(method)
        names = [(cpp_name, None)]
        if forward_to is not None:
            names.append((plain_name, forward_to))
        is_override = method.name in overrides and not is_static
        for name, target in names:
            # @readonly: single const overload. C++ allows calling const methods
            # on non-const objects, so no non-const duplicate needed.
            self._gen_method_overload(out, method, record_name, name, cpp_return_type,
                                      const=is_const, ref=member.ref, static=is_static,
                                      override=is_override,
                                      record_type_param_bounds=record_type_param_bounds,
                                      mode=mode, forward_to=target, passings=passings)

    def method_return_cpp(self, method: TpyFunction, record_name: str,
                          cpp_return_type: TpyType | None = None, *,
                          const: bool, override: bool,
                          def_mode: bool) -> str:
        """A method's rendered C++ return type. ``def_mode``: rendered at
        namespace scope, before the class scope opens, so the record is
        spelled qualified (``Box<T>``)."""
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
                ret_type = self._resolve_return_type(cpp_return_type,
                                                      error_return=method.error_return)
        elif override and is_any_str_type(cpp_return_type):
            # @dynamic protocol virtual returns std::string; override must match
            # even if the impl declares -> StrView or -> String.
            ret_type = "std::string"
        else:
            ret_type = self._resolve_return_type(cpp_return_type,
                                                  error_return=method.error_return)
        return ret_type

    def _gen_method_overload(
        self, out: TextIO, method: TpyFunction, record_name: str,
        cpp_name: str, cpp_return_type: TpyType, *, const: bool,
        ref: RefQualifier, static: bool = False,
        override: bool = False, record_type_param_bounds: dict[str, TpyType] | None = None,
        mode: MethodEmitMode = "inline", forward_to: str | None = None,
        passings: 'dict[str, ParamPassing] | None' = None,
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
        dfl = method.defaults if method.defaults else None

        proto_params = self.protocols.get_all_protocol_params(method.params)
        has_dynamic = self._has_dynamic_protocol_params(method.params)
        use_protocol_params = bool(proto_params) or has_dynamic

        # Determine method-level type params (not in the class template)
        record_info = self.ctx.analyzer.registry.get_record(record_name)
        class_type_params = set(record_info.type_params) if record_info and record_info.type_params else set()
        new_method_params = [tp for tp in (method.type_params or []) if tp not in class_type_params]
        class_param_bounds = {tp: method.type_param_bounds[tp]
                              for tp in (method.type_params or [])
                              if tp in class_type_params and tp in method.type_param_bounds}

        # Inplace dunders (__iadd__ etc.) mutate self but take const params.
        # For auto_readonly_params_resolved, the params already carry ReadonlyType
        # from the parser clone -- don't blanket-apply const.
        use_const_params = ((const and not method.auto_readonly_params_resolved)
                            or method.name in CONST_PARAMS_METHODS)
        # A forwarder's body never assigns its parameters.
        rp = self._get_reassigned_params(method) if forward_to is None else None
        mp = self._get_method_mutated_params(method, record_name)
        ae = self._get_method_addr_escapes(method, record_name)
        # C++ rejects default arguments repeated on both the in-class declaration
        # and the out-of-line definition. Emit defaults only on the decl side.
        emit_defaults = not is_def_mode
        if use_protocol_params:
            if passings is None:
                passings = self.published_passings(method)
            if use_const_params:
                params = self.gen_params_with_protocols(method.params, method.type_params,
                                                        const_params=True,
                                                        mutated_params=mp,
                                                        defaults=dfl, emit_defaults=emit_defaults,
                                                        func=method, passings=passings)
            else:
                params = self.gen_params_with_protocols(method.params, method.type_params,
                                                        mutated_params=mp,
                                                        defaults=dfl, emit_defaults=emit_defaults,
                                                        func=method, passings=passings)
        else:
            ctp = class_type_params or None
            if use_const_params:
                params = self.gen_params(method.params, method.type_params, const_params=True,
                                         reassigned_params=rp,
                                         mutated_params=mp,
                                         addr_escapes_params=ae,
                                         defaults=dfl, emit_defaults=emit_defaults,
                                         class_type_params=ctp, func=method)
            else:
                params = self.gen_params(method.params, method.type_params,
                                         reassigned_params=rp,
                                         mutated_params=mp,
                                         addr_escapes_params=ae,
                                         defaults=dfl, emit_defaults=emit_defaults,
                                         class_type_params=ctp, func=method)
        const_suffix = " const" if const else ""
        ref_suffix = f" {ref.value}" if ref is not RefQualifier.NONE else ""
        override_suffix = " override" if override else ""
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
            for tp, bound in class_param_bounds.items():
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
        fn_params = self._collect_fn_params(method.params)
        if proto_params or new_method_params or fn_params:
            # Bounds for new method type params only (class param bounds go on the requires clause)
            bounds_for_header = dict(record_type_param_bounds) if record_type_param_bounds else {}
            bounds_for_header.update(
                {k: v for k, v in method.type_param_bounds.items()
                 if k in set(new_method_params)}
            )
            base_header = self.protocols.gen_combined_template_header(
                new_method_params, proto_params, bounds_for_header,
                emit_defaults=emit_defaults,
            )
            if fn_params:
                fn_tpl_parts, fn_req_parts = self._gen_fn_template_parts(fn_params)
                template_header = self._merge_fn_into_header(
                    base_header, fn_tpl_parts, fn_req_parts, indent=sig_indent)
            else:
                template_header = base_header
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

        prev_consuming = self.ctx.in_consuming_method
        self.ctx.in_consuming_method = method.is_consuming
        self.gen_body(out, method,
                      indent_level=body_indent_level, return_cpp=ret_type)
        self.ctx.in_consuming_method = prev_consuming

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
        targs = f"<{', '.join(own_type_params)}>" if own_type_params else ""
        keyword = "template " if targs else ""
        if method.is_staticmethod:
            q = self.protocols.record_cpp_qualifier(record_name)
            return f"{q}::{keyword}{variant}{targs}({args})"
        if method.is_consuming:
            return f"std::move(*this).{keyword}{variant}{targs}({args})"
        return f"this->{keyword}{variant}{targs}({args})"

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
                           return_cpp=return_cpp)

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
            init = emit_prims.placeholder_init(var_type, cpp_type) or "{}"
            out.write(f"{cpp_type} {stmt.name}{init};\n")
        elif is_value:
            # C++ primitives need explicit zero-init; class types (BigInt, string_view) don't
            init = (emit_prims.placeholder_init(var_type, cpp_type)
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
        """Render a Final global's initializer through THIR. The name itself
        is excluded from its own scope: sema rejects a self- or
        forward-reference, so admitting it would seed a binding no initializer
        can legally read."""
        # `thir.constants` imports `thir.emit`, so an eager import here would
        # be a codegen_cpp <-> thir cycle; `thir.reject` only rides along.
        from ..thir.constants import final_global_scope, lower_constant
        from ..thir.reject import begin_attempt, commit_attempt, reject_attempt
        scope = final_global_scope(
            self.ctx.analyzer,
            (n for n in self.ctx.final_globals if n != stmt.name))
        begin_attempt()
        init = lower_constant(
            stmt.init, var_type, self.ctx.analyzer, const_scope=scope,
            render_type=self.types.type_to_cpp,
            render_resolve=self.types.resolve_type)
        if init is None:
            reject_attempt("final_global",
                           where=f"in the initializer of '{stmt.name}'",
                           loc=stmt.loc)
        commit_attempt()
        return init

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
        self.ctx.hoisted_vars = set(analyzer.function_hoisted_vars.get(carrier, ()))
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

