"""
TurboPython Parser.

Uses CPython's ast module to parse TurboPython source code.
Validates that only allowed constructs are used.
"""

from __future__ import annotations
import ast
import copy
import dataclasses
import re
import textwrap
from typing import Any, Literal, NoReturn, TYPE_CHECKING

from ..typesys import (
    FieldInfo, NominalType, OptionalType, RecordInfo, TupleType, TypeRegistry, UnionType,
    FunctionInfo, MethodSignature, ProtocolInfo, TypeParamKind, LiteralValue, LiteralTag,
    CallableType,
    bare_name, unwrap_own,
)
from ..module_names import public_module_name
from ..identity_map import IdentityMap
from ..cpp_template import scan_template_placeholders
from ..type_def_registry import (
    is_bool_type, is_str_type, type_def_of,
    find_factory_by_simple_name, find_factory_in_module,
)
from .type_resolver import TypeResolver, BARE_WRAPPER_HOLE
from .desugar_suspensions import desugar_suspension_positions
from .genexpr_walrus import genexpr_walrus_used_outside
from .walrus_order import check_walrus_order_tree, python_walrus_errors

if TYPE_CHECKING:
    from ..typesys import TpyType
from .nodes import (
    NON_CONSTANT_DEFAULT_MSG, name_path, ParseError, SourceLocation, ParseWarning, RecordLinkage, FunctionLinkage, OverloadForm,
    binding_linkage,
    TpyTypeRef, TpyUnionRef, TpyCallableRef, TpyLiteralRef, TpyInferFromDefaultRef,
    ResolverInputNode, TypeRefNode, quoted_ref,
    TpyExpr, TpyIntLiteral, TpyFloatLiteral, TpyStrLiteral, TpyBytesLiteral,
    TpyFStringValue, TpyFString, FSTRING_CONV_ASCII, FormatSpecFields,
    TpyBoolLiteral,
    TpyNoneLiteral, TpyName, TpyBinOp, TpyChainedCompare, TpyUnaryOp, TpyTypeParamConstruct,
    TpyStarUnpack, TpyCall, TpyMethodCall,
    TpyFieldAccess, TpyArrayLiteral, TpyTupleLiteral, TpyDictLiteral, TpySetLiteral, TpyListRepeat,
    TpyComprehensionGenerator, TpyListComprehension, TpyDictComprehension, TpySetComprehension, TpyGeneratorExpression,
    TpySlice, TpySubscript, TpyCoerce,
    TpyIfExpr, TpyNamedExpr, TpyAwait, TpyLambda,
    TpyStmt, TpyVarDecl, TpyTupleUnpack, TpyAssign, TpyAugAssign, TpyDelItem, TpyDelVar, TpyDelAttr, TpyExprStmt, TpyReturn, TpyYield,
    TpyAssert, TpyIf, TpyWhile, TpyForEach, TpyBreak, TpyContinue,
    TpyPassStmt, TpyGlobal, TpyNonlocal, TpyRaise, TpyExceptHandler, TpyTry, TpyWithItem, TpyWith,
    TpyNestedDef,
    TpyPattern, TpyWildcardPattern, TpyCapturePattern, TpyClassPattern,
    TpyLiteralPattern, TpyValuePattern, TpyOrPattern, TpyAsPattern,
    TpyMatchCase, TpyMatch,
    RelativeImportKey, TpyImport, ContractMap, TpyFunction, TpyRecord, TpyProtocol, TpyEnum, TpyModule,
    AllUpdate, RunNode, RunStatement, ModuleDirectives, stamp_stands_for,
)
from .imports import (
    ImportProcessor, _PRIVATE_MODULE_PUBLIC_NAMES, _IMPLICIT_MODULES,
    get_builtins_exports, get_typing_exports, get_tpy_exports, module_all_run,
    NonLiteralAllError, EvalKind,
)
from .module_settings import (
    SETTINGS_NAME, find_settings_header, read_module_settings,
)
from .. import qnames

# Modules whose names the parser resolves structurally (base class detection,
# enum auto(), Unpack).  A local def/class/assignment that shadows one of these
# names is warned about so the user knows the parser keyword is hidden.
# Only typing and enum -- tpy/builtins names are resolved via normal sema and
# shadowing them is routine (e.g. user-defined `copy` replacing tpy.copy).
_PARSER_KEYWORD_MODULES = frozenset({"typing", "enum"})


# Definitions with these decorators are excluded from _local_defs because they
# intentionally re-define imported names (e.g. @builtin_type class Protocol).
# Checked via raw AST name (_decorator_raw_name) since import resolution hasn't
# run yet during pre-scan.
_BUILTIN_DEC_NAMES = frozenset({"builtin_type", "builtin_decorator", "builtin_function"})

# Fixed-int constructor names recognized syntactically by the parser for
# default-value validation (_validate_const_default) and the C++ literal
# simplification in _get_default_value. The actual TpyType lookup happens
# in the TypeResolver via `_FIXED_INT_MAP`; here we only need name
# membership. Kept in sync with typesys.ALL_FIXED_INTS.
_FIXED_INT_NAMES: frozenset[str] = frozenset({
    "int8", "int16", "int32", "int64",
    "uint8", "uint16", "uint32", "uint64",
})

# Operator-to-string mappings for AST binary, comparison, and unary operators
_BINOP_TO_STR: dict[type, str] = {
    ast.Add: "+", ast.Sub: "-", ast.Mult: "*",
    ast.Div: "div", ast.Mod: "%", ast.FloorDiv: "//",
    ast.BitAnd: "&", ast.BitOr: "|", ast.BitXor: "^",
    ast.LShift: "<<", ast.RShift: ">>",
    ast.Pow: "**",
}

_CMPOP_TO_STR: dict[type, str] = {
    ast.Eq: "==", ast.NotEq: "!=",
    ast.Lt: "<", ast.LtE: "<=",
    ast.Gt: ">", ast.GtE: ">=",
    ast.In: "in", ast.NotIn: "not in",
    ast.Is: "is", ast.IsNot: "is not",
}

_UNARYOP_TO_STR: dict[type, str] = {
    ast.UAdd: "+", ast.USub: "-", ast.Not: "!", ast.Invert: "~",
}

# Names, not classes: the Python running the compiler may predate them.
_TEMPLATE_STRING_NODES = frozenset({"TemplateStr", "Interpolation"})
_EXCERPT_LIMIT = 40


class _UnparsedAnnotation(ParseError):
    """An annotation of no shape the parser knows as a type."""
    def __init__(self, node: ast.AST) -> None:
        super().__init__(f"Cannot parse type annotation: {ast.dump(node)}", node)


def _parse_fstring_format_spec(spec: str) -> 'FormatSpecFields | str':
    """Parse an f-string format spec into its fields, or an error message
    for a Python-only feature std::format does not take: '=' alignment, the
    'z' option, ',' and '_' grouping, the 'n' and '%' types."""
    pos = 0
    n = len(spec)
    fill = align = sign = None
    alt = zero = False
    width = precision = None

    # [[fill]align] -- fill can be ANY character if followed by an align char
    _ALIGN = '<>^='
    if n >= 2 and spec[1] in _ALIGN:
        fill, align = spec[0], spec[1]
        pos = 2
    elif n >= 1 and spec[0] in _ALIGN:
        align = spec[0]
        pos = 1
    if align == '=':
        return "'=' alignment is not supported"

    if pos < n and spec[pos] in '+- ':
        sign = spec[pos]
        pos += 1

    if pos < n and spec[pos] == 'z':
        return "'z' option is not supported"

    if pos < n and spec[pos] == '#':
        alt = True
        pos += 1

    if pos < n and spec[pos] == '0':
        zero = True
        pos += 1

    start = pos
    while pos < n and spec[pos].isdigit():
        pos += 1
    if pos > start:
        width = int(spec[start:pos])

    if pos < n and spec[pos] in ',_':
        return f"'{spec[pos]}' grouping is not supported"

    if pos < n and spec[pos] == '.':
        pos += 1
        start = pos
        while pos < n and spec[pos].isdigit():
            pos += 1
        precision = int(spec[start:pos]) if pos > start else None

    type_ = spec[pos:]
    if type_[:1] == 'n':
        return "'n' (locale-aware) type is not supported"
    if type_[:1] == '%':
        return "'%' (percentage) type is not supported"

    return FormatSpecFields(fill=fill, align=align, sign=sign, alt=alt,
                            zero=zero, width=width, precision=precision,
                            type=type_)


def _overload_display(form: OverloadForm) -> str:
    return "@overload stub" if form is OverloadForm.OVERLOAD else "@dispatch variant"


def _template_runtime_slots(params: list, keyword_only_start: int | None,
                            vararg_name: str | None,
                            kwarg_name: str | None) -> list[str]:
    """A signature's runtime-value slots in sema's ParamInfo order --
    `[fixed..., *args, keyword-only..., **kwargs]` -- which is the order
    a template's `{N}` indexes."""
    names = [name for name, _ in params]
    if vararg_name is not None:
        at = len(names) if keyword_only_start is None else keyword_only_start
        names.insert(at, vararg_name)
    if kwarg_name is not None:
        names.append(kwarg_name)
    return names


def _validate_cpp_template(template: str, slots: list[str],
                           needs_self: bool) -> str | None:
    """Require a @cpp_template to spell each runtime-value slot exactly once.

    Returns an error message, or None if valid. Every slot of `slots` is an
    evaluated argument expression: repeating its placeholder double-evaluates
    it (side effects run twice; for a subscript receiver the two evaluations
    can yield different containers), and omitting it never evaluates it at
    all, so the call would silently drop the argument the TPy twin runs.
    `{self}` is one more slot when `needs_self`. Type placeholders (`{cpp}`,
    `{T}`) are inert -- resolved before argument expansion -- and may repeat.
    An empty template binds no C++ at all.
    """
    if not template.strip():
        return "@cpp_template requires the template text"
    scan = scan_template_placeholders(template)
    if scan.malformed is not None:
        return f"@cpp_template: {scan.malformed}"
    for idx, uses in sorted(scan.positional.items()):
        if idx >= len(slots):
            have = (f"parameters {{0}}..{{{len(slots) - 1}}}" if slots
                    else "no parameters")
            return (f"@cpp_template placeholder '{{{idx}}}' names no "
                    f"parameter; the signature has {have}")
        if uses > 1:
            return _repeat_message(f"{{{idx}}}")
    if scan.self_uses and not needs_self:
        return ("@cpp_template uses '{self}' but the function has no "
                "receiver")
    if scan.self_uses > 1:
        return _repeat_message("{self}")
    if needs_self and not scan.self_uses:
        return _omit_message("the receiver 'self'", "{self}")
    for idx, name in enumerate(slots):
        if idx not in scan.positional:
            return _omit_message(f"parameter '{name}'", f"{{{idx}}}")
    return None


def _repeat_message(placeholder: str) -> str:
    return (f"@cpp_template uses runtime-value placeholder '{placeholder}' "
            f"more than once; a repeated placeholder double-evaluates its "
            f"argument (side effects run twice). Use @native to bind a C++ "
            f"helper that takes the value as a typed argument instead.")


def _omit_message(what: str, placeholder: str) -> str:
    return (f"@cpp_template never spells {what} ('{placeholder}'), so its "
            f"argument would never be evaluated; spell every runtime "
            f"parameter exactly once, and to discard a value write "
            f"'static_cast<void>({placeholder})'")


def _extract_subscript_slices(node: ast.Subscript) -> list[ast.expr]:
    """Extract individual type argument nodes from a subscript slice.

    Handles both single-arg (X[T]) and multi-arg (X[T, U]) forms.
    """
    if isinstance(node.slice, ast.Tuple):
        return node.slice.elts
    return [node.slice]


def _attr_chain_to_dotted(node: ast.expr) -> str | None:
    """Flatten ast.Name / ast.Attribute chains into a dotted string.

    Returns None for any other expression shape (call result, subscript, etc.).
    """
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        parts: list[str] = []
        cur: ast.expr = node
        while isinstance(cur, ast.Attribute):
            parts.append(cur.attr)
            cur = cur.value
        if not isinstance(cur, ast.Name):
            return None
        parts.append(cur.id)
        parts.reverse()
        return ".".join(parts)
    return None


def split_source_lines(source: str) -> list[str]:
    """`source` split at the line ends the AST counts lines by; unlike
    `str.splitlines`, never at a U+2028 or a form feed inside a literal."""
    lines = re.split(r"\r\n|\r|\n", source)
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def _bare_class_constant_ref(resolved: tuple[str, str] | None,
                             loc: SourceLocation | None) -> TpyTypeRef | None:
    """A bare `Final` / `ClassVar` (any import spelling) as the wrapper it
    stands for, `Final[_]` / `ClassVar[_]`: its type comes from the value.
    None for any other name."""
    if resolved is None or resolved[0] != "typing" or resolved[1] not in (
            "Final", "ClassVar"):
        return None
    hole = TpyTypeRef(BARE_WRAPPER_HOLE, (), loc)
    return TpyTypeRef(f"typing:{resolved[1]}", (hole,), loc)


def _collect_bitor_arms(node: ast.BinOp) -> list[ast.expr]:
    """Flatten a left-recursive chain of A | B | C into [A, B, C]."""
    arms: list[ast.expr] = []
    if isinstance(node.left, ast.BinOp) and isinstance(node.left.op, ast.BitOr):
        arms.extend(_collect_bitor_arms(node.left))
    else:
        arms.append(node.left)
    arms.append(node.right)
    return arms


class _NameArg:
    """Decorator argument that is a name reference (e.g. StopIteration in @error_return(StopIteration))."""
    __slots__ = ("name",)

    def __init__(self, name: str) -> None:
        self.name = name


class _DictArg(dict):
    """A dict-literal decorator keyword value. `written` keeps every
    (key, value) pair as written, a repeated key included, which the dict
    itself would silently collapse to its last value."""

    def __init__(self, written: list[tuple[object, object]]) -> None:
        super().__init__(written)
        self.written = written


class _UnreadArg:
    """A decorator keyword value the parser cannot read (an attribute, a
    call, a lambda). Kept rather than dropped so the schema check rejects
    it instead of treating the keyword as omitted."""
    __slots__ = ()


@dataclasses.dataclass(frozen=True)
class _DecoratorArgSchema:
    """Schema for a decorator's positional and keyword arguments.

    pos_type: expected type for the positional arg (str, bool, _NameArg), or None = bare only
    pos_required: whether the positional arg must be provided
    pos_description: human-readable type description for error messages (e.g. "bool")
    kwargs: allowed keyword arg names -> expected types (None = no kwargs)
    kwarg_descriptions: keyword arg name -> its description for error messages
    """
    pos_type: type | None = None
    pos_required: bool = False
    pos_description: str | None = None
    kwargs: dict[str, type | tuple[type, ...]] | None = None
    kwarg_descriptions: dict[str, str] | None = None


# Argument schemas for all known decorators. Decorators not listed here
# (macro decorators, etc.) are validated by their own paths.
_DECORATOR_ARG_SCHEMAS: dict[str, _DecoratorArgSchema] = {
    # Only decorators without @builtin_decorator stubs need explicit schemas.
    # All other schemas are derived from stub signatures in .py files
    # (see Parser._schema_from_stub and Parser._decorator_schemas).
    qnames.STATICMETHOD:      _DecoratorArgSchema(),  # Python builtin, no stub
}


def _stmt_child_bodies(stmt: TpyStmt) -> list[list[TpyStmt]]:
    """Return the child statement bodies of a compound statement (no nested defs)."""
    if isinstance(stmt, TpyIf):
        return [stmt.then_body, stmt.else_body]
    elif isinstance(stmt, TpyWhile):
        bodies = [stmt.body]
        if stmt.orelse:
            bodies.append(stmt.orelse)
        return bodies
    elif isinstance(stmt, TpyForEach):
        bodies = [stmt.body]
        if stmt.orelse:
            bodies.append(stmt.orelse)
        return bodies
    elif isinstance(stmt, TpyWith):
        return [stmt.body]
    elif isinstance(stmt, TpyTry):
        bodies = [stmt.try_body, stmt.else_body, stmt.finally_body]
        for h in stmt.handlers:
            bodies.append(h.body)
        return bodies
    elif isinstance(stmt, TpyMatch):
        return [case.body for case in stmt.cases]
    return []


def _body_contains_yield(stmts: list[TpyStmt]) -> bool:
    """Check if a function body contains any yield statements (non-recursive into nested defs)."""
    for stmt in stmts:
        if isinstance(stmt, TpyYield):
            return True
        for child_body in _stmt_child_bodies(stmt):
            if _body_contains_yield(child_body):
                return True
    return False


def _check_no_return_value_in_generator(
    stmts: list[TpyStmt], func_name: str,
) -> None:
    """Reject 'return value' inside a generator function body. A `None`
    operand is the canonical bare return (the parser synthesizes it), which
    Python allows in a generator."""
    for stmt in stmts:
        if (isinstance(stmt, TpyReturn)
                and not isinstance(stmt.value, TpyNoneLiteral)):
            # Create a minimal object with lineno for ParseError
            err = ParseError(
                f"Generator function '{func_name}' cannot use 'return' with a value")
            if stmt.loc:
                err.lineno = stmt.loc.line
            raise err
        for child_body in _stmt_child_bodies(stmt):
            _check_no_return_value_in_generator(child_body, func_name)


ENUM_COMPANION_PREFIX = "__enum_"


def _default_names_enum(expr: 'TpyExpr | None', enum_name: str,
                        member_names: set[str]) -> bool:
    """True when a parameter default reads the enclosing enum (`Color.Red`)
    or a bare member name -- undefined at class-body time in CPython."""
    if isinstance(expr, TpyName):
        return expr.name == enum_name or expr.name in member_names
    if isinstance(expr, TpyFieldAccess):
        return _default_names_enum(expr.obj, enum_name, member_names)
    return False


def _positional_ast_args(node: 'ast.FunctionDef | ast.AsyncFunctionDef') -> 'list[ast.arg]':
    """All positional params in declaration order. CPython's ast splits
    them into posonlyargs (before '/') and args; dropping posonlyargs
    silently mis-binds calls, so every signature walk must use this."""
    return list(node.args.posonlyargs) + list(node.args.args)


def auto_declare_fields_from_init(
    init_method: 'TpyFunction',
    existing_fields: list['FieldInfo'],
    property_names: set[str] | None = None,
) -> list['FieldInfo']:
    """Infer fields from top-level `self.f = param` assignments in __init__.

    For CPython compatibility: fields can be created by assignment in __init__
    without a class-level annotation. Only the RHS-is-a-parameter case (field
    type taken from the param) is handled. Names already in `existing_fields`
    (own or inherited fields) or `property_names` are skipped -- a caller must
    pass the full set of already-declared/inherited names so an inherited field
    is reused rather than re-declared as a (mis-typed, two-subobject) shadow.
    """
    param_types = {name: typ for name, typ in init_method.params}
    existing_names = {fld.name for fld in existing_fields}

    new_fields: list['FieldInfo'] = []
    for stmt in init_method.body:
        if not isinstance(stmt, TpyAssign):
            continue
        target = stmt.target
        if not isinstance(target, TpyFieldAccess):
            continue
        if not isinstance(target.obj, TpyName) or target.obj.name != "self":
            continue
        field_name = target.field
        if field_name in existing_names:
            continue
        if property_names and field_name in property_names:
            continue
        value = stmt.value
        if not isinstance(value, TpyName):
            continue
        if value.name not in param_types:
            continue
        # A field owns its value inline, so an `Own[T]` param becomes a `T`
        # field (the move happens at the assignment) -- `Own[T]` as a field type
        # is rejected as redundant. Mirrors the explicit `field: T` annotation.
        # Handle both the parse-time `tpy:Own` TpyTypeRef (base-less path, types
        # not yet resolved) and the resolved OwnType (sema/subclass path).
        ptype = param_types[value.name]
        if isinstance(ptype, TpyTypeRef) and ptype.name == "tpy:Own" and ptype.args:
            ptype = ptype.args[0]
        else:
            ptype = unwrap_own(ptype)
        new_fields.append(FieldInfo(field_name, ptype, loc=stmt.loc))
        existing_names.add(field_name)

    return new_fields


def reorder_fields_by_init(
    init_method: 'TpyFunction',
    fields: list['FieldInfo'],
) -> list['FieldInfo']:
    """Reorder `fields` to match __init__ top-level assignment order.

    C++ initializes members in struct declaration order regardless of init-list
    order; matching the two avoids -Wreorder. Fields not assigned in __init__
    keep their relative order, appended after the assigned ones. Names assigned
    in __init__ that aren't in `fields` (e.g. inherited fields) are ignored.
    """
    init_order: list[str] = []
    for stmt in init_method.body:
        if not isinstance(stmt, TpyAssign):
            continue
        target = stmt.target
        if not isinstance(target, TpyFieldAccess):
            continue
        if not isinstance(target.obj, TpyName) or target.obj.name != "self":
            continue
        if target.field not in init_order:
            init_order.append(target.field)

    field_map = {f.name: f for f in fields}
    seen: set[str] = set()
    ordered: list['FieldInfo'] = []
    for name in init_order:
        if name in field_map and name not in seen:
            ordered.append(field_map[name])
            seen.add(name)
    for f in fields:
        if f.name not in seen:
            ordered.append(f)
    return ordered


class Parser:
    """Parser for TurboPython source code."""

    FORBIDDEN_CONSTRUCTS = {
        "with", "async", "await",
    }

    def __init__(self, decorator_schemas: dict[str, '_DecoratorArgSchema'] | None = None):
        self.registry = TypeRegistry()
        self.source_lines: list[str] = []
        self._type_param_scope: dict[str, TypeParamKind] | None = None
        self._warnings: list[ParseWarning] = []
        self._imports = ImportProcessor(self._warn)
        self._module_aliases: dict[str, str] = {}
        self._bare_module_imports: set[str] = set()
        self._reverse_module_aliases: dict[str, str] = {}
        # Genexprs outside any type-param scope seen so far, and whether one
        # sits in a body that may be emitted in a header (a method, a
        # generator, an async def): that frame's `__next__` goes to
        # `<mod>_inl.hpp`, which the compiler must know before sema runs.
        self._plain_genexpr_count: int = 0
        self._has_header_genexpr: bool = False
        # `genexpr_walrus_used_outside` of the tree being parsed, and the
        # walrus nodes built so far by their ast node.
        self._genexpr_walrus_outside: IdentityMap[ast.GeneratorExp, list[ast.NamedExpr]] = \
            IdentityMap()
        self._walrus_nodes: IdentityMap[ast.NamedExpr, TpyNamedExpr] = IdentityMap()
        self._for_unpack_counter: int = 0
        self._multi_assign_counter: int = 0
        self._tuple_unpack_counter: int = 0
        # Schemas derived from @builtin_decorator stubs (populated by compiler
        # from previously-parsed modules, or from same-file definitions)
        self._decorator_schemas: dict[str, _DecoratorArgSchema] = dict(decorator_schemas) if decorator_schemas else {}
        # Top-level class names pre-scanned from the module body, used to
        # resolve forward references in type annotations.
        self._module_class_names: frozenset[str] = frozenset()
        # Top-level type alias names pre-scanned, for forward references
        # (e.g. Box[Expr] in a record field before `type Expr = ...` is parsed)
        self._module_type_alias_names: frozenset[str] = frozenset()
        # Union aliases detected as recursive (self-referencing)
        self._recursive_union_names: set[str] = set()
        self._alias_eval_kinds: dict[str, EvalKind] = {}
        # All module-level definitions (def, class, assignment) pre-scanned
        # to detect when local names shadow imports for parser keyword resolution.
        self._local_defs: frozenset[str] = frozenset()
        # Module `type` aliases bound at the statement being parsed: unlike
        # the other definitions, an alias shadows an import only from its
        # statement until a later import rebinds the name.
        self._live_type_aliases: set[str] = set()
        # Whether the module imports a name as `_`, which an annotation's
        # `_` then names rather than leaving a hole (as a class or a `type`
        # alias named `_` does).
        self._underscore_imported = False
        # Maps short nested type names to dotted names while inside a class body.
        # E.g., while parsing class Message: class Kind(Enum): ..., maps "Kind" -> "Message.Kind"
        self._nested_type_scope: dict[str, str] = {}
        # The names a class body binds above the field annotation being
        # parsed: there `Final` / `ClassVar` may name the class's own value.
        self._class_bound_names: frozenset[str] = frozenset()
        # Type-ref resolver: holds a back-reference to this parser so it
        # reads live state (registry, imports, local_defs, ...) each call.
        # Attached to TpyModule.resolver at end of parse(); sema delegates
        # here.
        self._resolver = TypeResolver(self)
        # Module `__tpy__` settings, populated by parse() before
        # _parse_module so class/protocol/enum registration can see
        # cpp_namespace at registration time.
        self._directives = ModuleDirectives()
        # True when the module is compiled as an entry point. Overrides
        # the module name used by `_public_module()` to `"__main__"`.
        # Set by parse() from its `is_entry_point` argument.
        self._is_entry_point: bool = False

    def _loc(self, node: ast.AST) -> SourceLocation | None:
        """Create a SourceLocation from an AST node."""
        if hasattr(node, 'lineno'):
            col = getattr(node, 'col_offset', 0)
            return SourceLocation(line=node.lineno, column=col,
                                  end_line=getattr(node, 'end_lineno', None),
                                  end_column=getattr(node, 'end_col_offset',
                                                     None))
        return None

    @staticmethod
    def _is_module_metadata_stmt(node: ast.AST) -> bool:
        """`__all__` / `__tpy__` statements: compile-time module metadata,
        read before the walk, never compiled to code."""
        names = ("__all__", SETTINGS_NAME)
        if isinstance(node, ast.Assign):
            return any(isinstance(t, ast.Name) and t.id in names
                       for t in node.targets)
        if isinstance(node, (ast.AnnAssign, ast.AugAssign)):
            return (isinstance(node.target, ast.Name)
                    and node.target.id in names)
        return False

    def _warn(self, message: str, node: ast.AST | None = None) -> None:
        """Record a parser warning."""
        loc = self._loc(node) if node else None
        self._warnings.append(ParseWarning(message, loc))

    def _warn_at_loc(self, message: str, loc: SourceLocation | None) -> None:
        """Record a parser warning at an already-resolved source location.

        Used by callers (e.g. `type_resolver.py`) that hold a `SourceLocation`
        directly rather than an `ast.AST` node.
        """
        self._warnings.append(ParseWarning(message, loc))

    @staticmethod
    def _qualify(resolved: tuple[str, str]) -> str:
        """Join a (module, name) resolution to a qualified name string."""
        return f"{resolved[0]}.{resolved[1]}"

    def _public_module(self) -> str:
        """Return the public module name for records/protocols/enums
        registered from this module, collapsing private submodules via
        `public_module_name`.  Used to populate `RecordInfo.module`,
        `ProtocolInfo.module`, and enum placeholder qnames.

        Entry-point modules use `"__main__"` regardless of their on-disk
        file name, matching sema's convention (`analyzer.analyze` sets
        `ctx.module_name = "__main__"` for the entry point) and Python's
        runtime `__name__` semantics.  Parser and sema must agree on the
        qname so the resolver mints authoritative `_module_qname` values
        on the first pass.

        Fallback: when the parser is invoked without a `module_name`
        (e.g. the `test_parse_type_ref.py` unit harness parses snippets
        without a module context), return `"__main__"` so qname
        construction stays well-formed.  Compiler-driven parses always
        set `module_name` + `is_entry_point`, so this branch is only
        reached from fragment-level tests."""
        if self._is_entry_point:
            return "__main__"
        return public_module_name(
            self._imports._module_name,
            self._directives.cpp_namespace,
        ) or "__main__"

    def _resolve_type_name(self, local_name: str) -> tuple[str, str] | None:
        """Resolve annotation name -> (module, original_name) or None.

        Checks explicit imports, then Python builtins, then local @builtin_type
        definitions. Returns None when the name is shadowed by a module-level
        def/class/assignment (excluding @builtin_type/decorator/function stubs)
        or by a module `type` alias live at the statement being parsed
        (`_live_type_aliases`; every alias of the module after the walk).
        """
        if local_name in self._local_defs or local_name in self._live_type_aliases:
            return None
        source = self._imports.get_import_source(local_name)
        if source:
            return source

        if local_name in get_builtins_exports():
            return ("builtins", local_name)

        # Check for @builtin_type / @builtin_decorator defined locally in this file
        builtin_key = self.registry.get_builtin_type_key(local_name) or self.registry.get_builtin_decorator_key(local_name)
        if builtin_key:
            parts = builtin_key.rsplit(".", 1)
            if len(parts) == 2:
                return (parts[0], parts[1])

        # Auto-resolve builtin_decorator within tpy.extern's own module
        if local_name == "builtin_decorator" and self._imports._module_name:
            pub = _PRIVATE_MODULE_PUBLIC_NAMES.get(self._imports._module_name) or public_module_name(self._imports._module_name)
            if pub == "tpy.extern":
                return ("tpy.extern", local_name)

        return None

    def _resolve_parser_keyword(self, node: ast.expr) -> tuple[str, str] | None:
        """Resolve a Name or Attribute node through import resolution.

        Convenience wrapper that dispatches to _resolve_type_name (for bare
        names) or _resolve_qualified_type_name (for module.attr). Both
        underlying methods already respect _local_defs shadowing.
        """
        if isinstance(node, ast.Name):
            return self._resolve_type_name(node.id)
        elif isinstance(node, ast.Attribute):
            return self._resolve_qualified_type_name(node)
        return None

    def _resolve_qualified_type_name(self, node: ast.Attribute) -> tuple[str, str] | None:
        """Resolve module.Name -> (module, name) or None (see
        `TypeResolver.module_head`)."""
        if not isinstance(node.value, ast.Name):
            return None
        module = self._resolver.module_head(node.value.id)
        return (module, node.attr) if module is not None else None

    def _raise_unresolved_import_error(
        self, raw_name: str, node: ast.expr | None = None,
        *, loc: SourceLocation | None = None,
    ) -> None:
        """Raise a helpful error for unresolved type names with import hints."""
        if raw_name in get_typing_exports():
            raise ParseError(
                f"'{raw_name}' requires: from typing import {raw_name}", node, loc=loc,
            )
        # In stdlib _core modules, unresolved names may be forward references
        # to types defined later in the same file. Let them through.
        mod = self._imports._module_name
        if mod and "._" in mod and raw_name in self._module_class_names:
            if public_module_name(mod) in _IMPLICIT_MODULES:
                return
        if raw_name in get_tpy_exports():
            raise ParseError(
                f"'{raw_name}' requires: from tpy import {raw_name}", node, loc=loc,
            )

    def parse(self, source: str, module_name: str | None = None,
              is_package_init: bool = False,
              is_entry_point: bool = False,
              tree: ast.Module | None = None,
              settings: ModuleDirectives | None = None) -> TpyModule:
        """Parse TurboPython source code into a TpyModule.

        `tree` / `settings` are the compiler's already-parsed module and its
        `read_module_settings` result (it routes on the module kind first);
        without them the source is parsed and its settings read here.

        `is_entry_point` mirrors the compiler's convention of treating
        the entry-point module as `__main__` for qname purposes
        (matching sema's `ctx.module_name = "__main__"` rename and
        Python's runtime `__name__` convention). It only affects the
        value returned by `_public_module()` and hence the qnames
        attached to record / protocol / enum-placeholder registrations;
        import resolution still uses the original `module_name`.
        """
        self.source_lines = split_source_lines(source)
        self._warnings = []
        self._is_entry_point = is_entry_point
        self._imports = ImportProcessor(self._warn, module_name=module_name,
                                        is_package_init=is_package_init)
        self._module_aliases = {}
        self._bare_module_imports = set()
        self._reverse_module_aliases = {}
        if tree is None:
            tree = ast.parse(source)
        python_walrus_errors(tree, source)
        self._genexpr_walrus_outside = genexpr_walrus_used_outside(tree, source)
        self._walrus_nodes = IdentityMap()
        # `clean=False` keeps the raw literal -- what CPython puts in `__doc__`.
        self._module_docstring = ast.get_docstring(tree, clean=False)
        # Settings first so cpp_namespace is available while _parse_module
        # registers records/protocols/enums.
        if settings is None:
            settings = read_module_settings(tree, source)
        if settings.kind == "macro":
            raise ParseError(
                'a "mod": "macro" module runs under CPython at compile time; '
                "import it from a TPy module instead of compiling it",
                find_settings_header(tree))
        self._directives = settings
        check_walrus_order_tree(tree)
        try:
            module_all_result, all_updates = module_all_run(tree)
        except NonLiteralAllError as exc:
            raise ParseError(str(exc) or (
                "__all__ is not a compile-time literal (must be a "
                "list / tuple / set of string literals)"),
                exc.node)
        module = self._parse_module(tree, all_updates)
        if module_all_result is not None:
            module.module_all, module.module_all_loc = module_all_result
        module.directives = settings
        # Attach the ref resolver so sema can resolve TypeRefNodes emitted
        # at annotation sites.  The TypeResolver instance holds a back-ref
        # to this parser and reads parser state each call, so sema sees
        # live containers (registry, imports, local_defs, ...).
        module.resolver = self._resolver
        return module

    # Names that _parse_type_annotation resolves directly (not through registry)
    _BUILTIN_TYPE_NAMES = frozenset({
        "int", "float", "bool", "str", "None", "tuple",
    })

    def _is_type_name(self, name: str) -> bool:
        """Check if a name is recognizable as a type by _parse_type_annotation."""
        resolved = self._resolve_type_name(name)
        if resolved:
            original = resolved[1]
            if original in self._BUILTIN_TYPE_NAMES or original in get_tpy_exports():
                return True
            if original == "Self":
                return True
        # Also check registry directly for user-defined types
        return self.registry.is_known_type(name)

    def _could_be_type(self, name: str) -> bool:
        """Check if a name could plausibly refer to a type.

        Checks the local class pre-scan, the parser registry, and import
        resolution. Used at call-parsing sites where the parser needs to
        decide whether Name[args](...) could be a type instantiation.
        """
        return (name in self._module_class_names
                or name in self._module_type_alias_names
                or self.registry.is_known_type(name)
                or self._resolve_type_name(name) is not None)

    def _is_type_alias_assign(self, node: ast.Assign) -> bool:
        """Check if an assignment is an old-style type alias (e.g., Shape = Circle | Rect).

        Triggers when ALL arms are Names/None AND at least one arm is a
        confirmed type (registered or builtin). Pure forward-ref aliases
        (all arms are class names defined in this module) also match.
        """
        if len(node.targets) != 1 or not isinstance(node.targets[0], ast.Name):
            return False
        if not (isinstance(node.value, ast.BinOp) and isinstance(node.value.op, ast.BitOr)):
            return False
        arms = _collect_bitor_arms(node.value)
        has_confirmed_type = False
        all_module_classes = True
        for arm in arms:
            if isinstance(arm, ast.Constant) and arm.value is None:
                has_confirmed_type = True
                continue
            if not isinstance(arm, ast.Name):
                return False
            if self._is_type_name(arm.id):
                has_confirmed_type = True
            elif arm.id not in self._module_class_names and arm.id not in self._module_type_alias_names:
                all_module_classes = False
        return has_confirmed_type or all_module_classes

    def _parse_alias_type_params(
        self, node: ast.TypeAlias,
    ) -> 'tuple[list[str], list[TypeParamKind]]':
        """Parse PEP 695 type parameters on a `type X[...] = ...` alias.

        v1 of generic recursive type aliases (see
        `docs/GENERIC_RECURSIVE_ALIASES_DESIGN.md`) accepts only bare
        `ast.TypeVar` entries.  Bounds (`type Tree[T: Hashable] = ...`),
        defaults (PEP 696), `TypeVarTuple`, and `ParamSpec` are rejected
        outright -- silent stripping would diverge from CPython
        semantics.
        """
        if not (hasattr(node, 'type_params') and node.type_params):
            return [], []
        type_params: list[str] = []
        type_param_kinds: list[TypeParamKind] = []
        for tp in node.type_params:
            if not isinstance(tp, ast.TypeVar):
                raise ParseError(
                    f"Type alias '{node.name.id}': only simple type "
                    f"parameters are supported in v1; got "
                    f"'{self._source_excerpt(tp)}'",
                    node,
                )
            if tp.bound is not None:
                raise ParseError(
                    f"Type alias '{node.name.id}': bounds on type "
                    f"parameters (`{tp.name}: ...`) are not yet "
                    f"supported. Remove the bound or open an issue.",
                    node,
                )
            if getattr(tp, 'default_value', None) is not None:
                raise ParseError(
                    f"Type alias '{node.name.id}': default values on "
                    f"type parameters (`{tp.name} = ...`) are not yet "
                    f"supported.",
                    node,
                )
            if tp.name in type_params:
                raise ParseError(
                    f"Type alias '{node.name.id}': duplicate type "
                    f"parameter name '{tp.name}'.",
                    node,
                )
            type_params.append(tp.name)
            type_param_kinds.append(TypeParamKind.TYPE)
        return type_params, type_param_kinds

    def _register_type_alias(
        self, name: str, type_node: ast.expr,
        type_aliases: 'dict[str, tuple[TpyType | TypeRefNode, SourceLocation | None, list[str], list[TypeParamKind]]]',
        type_params: 'list[str] | None' = None,
        type_param_kinds: 'list[TypeParamKind] | None' = None,
    ) -> None:
        """Parse a type alias RHS as a TypeRefNode.

        `type_params` / `type_param_kinds` describe an alias's generic
        parameters (`type Tree[T] = ...`); both empty for non-generic
        aliases.  When present, the parser temporarily binds them into
        `_type_param_scope` so `T` references in the body resolve as
        `TypeParamRef` instead of failing with "Unknown type: T".  Sema
        rejects further use until generic-alias substitution lands; see
        `docs/GENERIC_RECURSIVE_ALIASES_DESIGN.md`.

        The post-parse `resolve_refs` pass resolves the ref with a
        `pending_alias` kwarg so same-body self-references produce a
        `NominalType(name)` placeholder.  Sema then detects recursive
        unions and registers the resolved alias in parser.registry so
        later alias bodies can reference it.
        """
        type_params = list(type_params or [])
        type_param_kinds = list(type_param_kinds or [])
        loc = SourceLocation(line=type_node.lineno) if hasattr(type_node, 'lineno') else None
        if type_params:
            # `_parse_type_ref` defaults its scope arg to `self._type_param_scope`,
            # so setting the attribute is enough -- no explicit pass needed.
            old_scope = self._type_param_scope
            self._type_param_scope = dict(zip(type_params, type_param_kinds))
            try:
                ref = self._parse_type_ref(type_node)
            finally:
                self._type_param_scope = old_scope
        else:
            ref = self._parse_type_ref(type_node)
        type_aliases[name] = (ref, loc, type_params, type_param_kinds)

    def _parse_module(self, tree: ast.Module,
                      all_updates: list[AllUpdate | None]) -> TpyModule:
        """Parse a module."""
        self._module_class_names = frozenset(
            node.name for node in tree.body if isinstance(node, ast.ClassDef)
        )
        self._module_type_alias_names = frozenset(
            node.name.id for node in tree.body if isinstance(node, ast.TypeAlias)
        )
        # Pre-scan all module-level definitions (def, class, assignment)
        # so that _resolve_type_name returns None for
        # shadowed imports.  This prevents
        # parser keywords (Enum, Protocol, auto, decorators, type names) from
        # being misresolved when shadowed by a local name. An import of `_`
        # makes an annotation's `_` name it (`TypeResolver.spells_hole`).
        local_defs: set[str] = set()
        underscore_imported = False
        for node in tree.body:
            if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                if not any(self._decorator_raw_name(d) in _BUILTIN_DEC_NAMES
                           for d in node.decorator_list):
                    local_defs.add(node.name)
            elif isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        local_defs.add(target.id)
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                local_defs.add(node.target.id)
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                underscore_imported |= any(
                    (alias.asname or alias.name.split(".", 1)[0]) == "_"
                    for alias in node.names)
        self._local_defs = frozenset(local_defs)
        self._underscore_imported = underscore_imported
        records = []
        functions = []
        protocols = []
        enums = []
        top_level_stmts = []
        type_aliases: 'dict[str, tuple[TpyType | TypeRefNode, SourceLocation | None, list[str], list[TypeParamKind]]]' = {}
        imports: dict[str, set[tuple[str, str]] | None | str] = {}
        user_module_imports: dict[str, int] = {}
        module_aliases: dict[str, str] = {}
        bare_module_imports: set[str] = set()
        self._module_aliases = module_aliases
        self._bare_module_imports = bare_module_imports
        # Set imports reference early so _resolve_qualified_type_name can check it
        self._imports.imports = imports

        run_statements: list[RunStatement] = []
        self._live_type_aliases = set()
        for node, all_update in zip(tree.body, all_updates):
            # What the statement binds when CPython runs it (`RunStatement`).
            run_node: RunNode = None
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                self._live_type_aliases.difference_update(
                    alias.asname or alias.name.split(".", 1)[0]
                    for alias in node.names)
            if isinstance(node, ast.ImportFrom):
                recorded = len(self._imports.records)
                self._imports.process_import_from(node, imports, user_module_imports, top_level_stmts, module_aliases)
                # Rebuild reverse alias mapping after each import
                self._reverse_module_aliases = {v: k for k, v in module_aliases.items()}
                if len(self._imports.records) > recorded:
                    run_node = self._imports.records[-1]
            elif isinstance(node, ast.Import):
                self._imports.process_import(node, imports, user_module_imports, top_level_stmts, module_aliases, bare_module_imports)
                # Rebuild reverse alias mapping after each import
                self._reverse_module_aliases = {v: k for k, v in module_aliases.items()}
                run_node = self._imports.records[-1]
            elif isinstance(node, ast.ClassDef):
                # Warn if class shadows an imported parser keyword name
                # (skip for @builtin_type classes -- shadow is intentional)
                source = self._imports.get_import_source(node.name)
                has_builtin_type = any(
                    self._decorator_local_name(d) in ("builtin_type", qnames.BUILTIN_TYPE)
                    for d in node.decorator_list)
                if source and source[0] in _PARSER_KEYWORD_MODULES and not has_builtin_type:
                    self._warn(f"class '{node.name}' shadows import from '{source[0]}'", node)
                result = self._parse_class(node)
                run_node = result
                if isinstance(result, TpyProtocol):
                    protocols.append(result)
                    # Register the protocol type
                    self.registry.register_protocol(ProtocolInfo(
                        name=result.name,
                        methods=result.methods,
                        type_params=result.type_params,
                        type_param_kinds=result.type_param_kinds,
                        is_dynamic=result.is_dynamic,
                        is_runtime_checkable=result.is_runtime_checkable,
                        module=self._public_module(),
                    ))
                elif isinstance(result, TpyEnum):
                    enums.append(result)
                    # Register an enum placeholder so it can be used in type
                    # annotations within the same file. Sema re-registers with
                    # the fully-populated NominalType + TypeDef.enum payload.
                    self.registry.register_enum_placeholder(
                        result.name, module=self._public_module())
                    if result.companion is not None:
                        records.append(result.companion)
                else:
                    records.append(result)
                    # Register the record type
                    self.registry.register_record(RecordInfo(
                        name=result.name,
                        fields=result.fields,
                        has_init=result.init_method is not None,
                        builtin_type_key=result.builtin_type_key,
                        is_indirecting=result.is_indirecting,
                        is_borrowing_view=result.is_borrowing_view,
                        iter_yields_ref_tuple_proxies=result.iter_yields_ref_tuple_proxies,
                        module=self._public_module(),
                    ))
                    # Prefix nested type names with parent chain and register
                    self._prefix_nested_names(result, result.name)
                    self._register_nested_types(result)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                # Warn if function shadows an imported parser keyword name
                # (skip for @builtin_function/builtin_decorator -- shadow is intentional)
                source = self._imports.get_import_source(node.name)
                if source and source[0] in _PARSER_KEYWORD_MODULES:
                    has_builtin_dec = any(
                        self._decorator_local_name(d) in (
                            "builtin_function", "builtin_decorator",
                            qnames.BUILTIN_FUNCTION, qnames.BUILTIN_DECORATOR)
                        for d in node.decorator_list)
                    if not has_builtin_dec:
                        self._warn(f"def '{node.name}' shadows import from '{source[0]}'", node)
                func = self._parse_function(node)
                run_node = func
                functions.append(func)
                if func.builtin_decorator_key:
                    # @builtin_decorator stub signatures drive parse-time
                    # schema derivation for decorator argument validation
                    # (_schema_from_stub inspects param types). Resolve
                    # TypeRefNodes now so _schema_from_stub sees TpyType;
                    # sema's pre-pass will no-op on already-resolved fields.
                    # Module-level scope -- no enclosing type params.
                    self._finalize_function_refs(func, outer_scope=None)
                    # Register for decorator resolution (like @builtin_type for records)
                    # return_type may be None (no annotation) -- FunctionInfo
                    # here is used solely for decorator-key lookup; the value
                    # is not read for call resolution.
                    self.registry.register_function(FunctionInfo(
                        name=func.name, params=[], return_type=func.return_type,
                        builtin_decorator_key=func.builtin_decorator_key,
                    ))
                    # Derive arg schema from stub signature
                    schema = self._schema_from_stub(func)
                    if schema is not None:
                        self._decorator_schemas[func.builtin_decorator_key] = schema
            elif isinstance(node, ast.TypeAlias):
                self._live_type_aliases.add(node.name.id)
                tp_names, tp_kinds = self._parse_alias_type_params(node)
                self._register_type_alias(
                    node.name.id, node.value, type_aliases,
                    type_params=tp_names, type_param_kinds=tp_kinds,
                )
                self._alias_eval_kinds[node.name.id] = EvalKind.LAZY
                run_node = node.name.id
            elif isinstance(node, ast.Assign) and self._is_type_alias_assign(node):
                self._register_type_alias(node.targets[0].id, node.value, type_aliases)
                self._alias_eval_kinds[node.targets[0].id] = EvalKind.EAGER
                run_node = node.targets[0].id
            elif self._is_module_metadata_stmt(node):
                run_node = all_update
            else:
                # All other statements go through _parse_stmt (same as function bodies)
                stmt = self._parse_stmt(node)
                stmts = stmt if isinstance(stmt, list) else [stmt]
                top_level_stmts.extend(stmts)
                run_node = stmts
            decorators = getattr(node, "decorator_list", None)
            run_statements.append(RunStatement(
                SourceLocation(decorators[0].lineno, 0) if decorators
                else SourceLocation(node.lineno, node.col_offset),
                SourceLocation(node.end_lineno or node.lineno,
                               node.end_col_offset or 0),
                run_node))
        # Only the walk above decides a wrapper by the statement's binding;
        # a plain name resolved later sees every alias of the module.
        self._live_type_aliases = set(self._module_type_alias_names)

        # Pre-sema: rewrite suspensions out of conditional / repeated
        # expression positions so evaluation order survives the
        # resumable-frame lowering (see desugar_suspensions).
        for func in functions:
            desugar_suspension_positions(func)
        for record in records:
            for method in record.methods:
                desugar_suspension_positions(method)

        return TpyModule(records=records, functions=functions, protocols=protocols, enums=enums, top_level_stmts=top_level_stmts, docstring=self._module_docstring, source_lines=self.source_lines, imports=imports, tpy_star_import=self._imports.tpy_star_import, star_imports=self._imports.star_imports, user_module_imports=user_module_imports, module_aliases=module_aliases, bare_module_imports=bare_module_imports, type_aliases=type_aliases, parse_warnings=self._warnings, recursive_union_names=self._recursive_union_names, alias_eval_kinds=self._alias_eval_kinds, has_header_genexpr=self._has_header_genexpr, run_statements=run_statements, future_annotations=self._imports.future_annotations)

    def _is_protocol_base(self, base: ast.expr) -> bool:
        """Check if a base class expression refers to typing.Protocol."""
        return self._resolve_parser_keyword(base) == ("typing", "Protocol")

    def _is_enum_base(self, base: ast.expr) -> bool:
        """Check if a base class expression refers to enum.Enum."""
        return self._resolve_parser_keyword(base) == ("enum", "Enum")

    def _is_int_enum_base(self, base: ast.expr) -> bool:
        """Check if a base class expression refers to enum.IntEnum."""
        return self._resolve_parser_keyword(base) == ("enum", "IntEnum")

    def _is_typed_dict_base(self, base: ast.expr) -> bool:
        """Check if a base class expression refers to typing.TypedDict."""
        return self._resolve_parser_keyword(base) == ("typing", "TypedDict")

    def _parse_unpack_annotation(self, annotation: ast.expr, type_param_scope, error_node) -> 'TpyType | TypeRefNode':
        """Parse Unpack[TypedDict] annotation from **kwargs.

        Returns the inner TypedDict reference as a TypeRefNode; sema
        resolves it via `resolve_refs` and validates it
        is a TypedDict in registration.
        """
        if not isinstance(annotation, ast.Subscript):
            raise ParseError("**kwargs must have Unpack[TypedDict] annotation", error_node)
        resolved = self._resolve_parser_keyword(annotation.value)
        if resolved != ("typing", "Unpack"):
            raise ParseError("**kwargs must have Unpack[TypedDict] annotation", error_node)
        return self._parse_type_ref(annotation.slice, type_param_scope)

    # Valid integer mixin types for IntEnum: class P(int, Enum) or class P(int8, Enum)
    _INT_MIXIN_TYPES: dict[str, str] = {
        "int": "int",
        "int8": "int8", "int16": "int16", "int32": "int32", "int64": "int64",
        "uint8": "uint8", "uint16": "uint16", "uint32": "uint32", "uint64": "uint64",
    }

    def _resolve_int_mixin(self, base: ast.expr) -> str | None:
        """Resolve a base class to an integer mixin type name, or None."""
        if isinstance(base, ast.Name):
            return self._INT_MIXIN_TYPES.get(base.id)
        return None

    # Sentinels for _resolve_decorator arg_value
    _EMPTY_CALL = object()  # @name() -- call with zero args
    _BAD_ARGS = object()    # @name(x, y) or non-constant -- caller must error

    def _resolve_decorator(self, dec: ast.expr) -> tuple[str, str, object] | None:
        """Resolve a decorator to (module, original_name, arg_value).

        Handles bare (@name), qualified (@mod.name), call-with-args (@name(arg)),
        and qualified-call (@mod.name(arg)) forms.

        arg_value meanings:
          None       -- bare form (@name)
          _EMPTY_CALL -- call with zero args (@name())
          _BAD_ARGS  -- invalid args (multiple or non-constant)
          <value>    -- single constant arg value (str, bool, int, etc.)

        Returns None if the decorator name cannot be resolved through imports.
        """
        # Extract the function node and args from Call decorators
        func_node = dec
        arg_value = None
        if isinstance(dec, ast.Call):
            func_node = dec.func
            if dec.keywords:
                # @native("name", function=True) -- positional + keyword args
                if len(dec.args) == 1 and isinstance(dec.args[0], ast.Constant):
                    arg_value = (dec.args[0].value,
                                 self._decorator_kwarg_values(dec))
                elif not dec.args:
                    # @type_param_default(T=int) -- kwargs only
                    kw_dict = self._decorator_kwarg_values(dec)
                    arg_value = (None, kw_dict) if kw_dict else self._BAD_ARGS
                else:
                    arg_value = self._BAD_ARGS
            elif not dec.args:
                arg_value = self._EMPTY_CALL
            elif len(dec.args) == 1 and isinstance(dec.args[0], ast.Constant):
                arg_value = dec.args[0].value
            elif len(dec.args) == 1 and isinstance(dec.args[0], ast.Name):
                # Name arg like @error_return(StopIteration) -- store as _NameArg
                arg_value = _NameArg(dec.args[0].id)
            else:
                arg_value = self._BAD_ARGS

        # Bare name: @name or @name(arg)
        if isinstance(func_node, ast.Name):
            name = func_node.id
            # @staticmethod and @property are Python builtins, not resolved through imports
            if name == "staticmethod":
                return ("builtins", "staticmethod", arg_value)
            if name == "classmethod":
                return ("builtins", "classmethod", arg_value)
            if name == "property":
                return ("builtins", "property", arg_value)
            resolved = self._resolve_type_name(name)
            if resolved:
                return (resolved[0], resolved[1], arg_value)
            return None

        # Qualified name: @mod.name or @mod.name(arg)
        if isinstance(func_node, ast.Attribute) and isinstance(func_node.value, ast.Name):
            resolved = self._resolve_qualified_type_name(func_node)
            if resolved:
                return (resolved[0], resolved[1], arg_value)
            return None

        return None

    @staticmethod
    def _decorator_kwarg_values(dec: ast.Call) -> dict[str, object]:
        """The literal keyword values of a decorator call: a constant, a
        name (`_NameArg`), a tuple of constants or a dict of constants. Any
        other value is an
        `_UnreadArg`, which no schema type accepts."""
        kw_dict: dict[str, object] = {}
        for kw in dec.keywords:
            if isinstance(kw.value, ast.Constant):
                kw_dict[kw.arg] = kw.value.value
            elif isinstance(kw.value, ast.Name):
                kw_dict[kw.arg] = _NameArg(kw.value.id)
            elif (isinstance(kw.value, ast.Tuple)
                  and all(isinstance(e, ast.Constant) for e in kw.value.elts)):
                kw_dict[kw.arg] = tuple(e.value for e in kw.value.elts)
            elif (isinstance(kw.value, ast.Dict)
                  and all(isinstance(e, ast.Constant)
                          for e in (*kw.value.keys, *kw.value.values))):
                kw_dict[kw.arg] = _DictArg(
                    [(k.value, v.value)
                     for k, v in zip(kw.value.keys, kw.value.values)])
            else:
                kw_dict[kw.arg] = _UnreadArg()
        return kw_dict

    @staticmethod
    def _decorator_local_name(dec: ast.expr) -> str | None:
        """Extract the local name used in the source for a decorator (for error messages)."""
        func_node = dec.func if isinstance(dec, ast.Call) else dec
        if isinstance(func_node, ast.Name):
            return func_node.id
        if isinstance(func_node, ast.Attribute):
            return f"{func_node.value.id}.{func_node.attr}" if isinstance(func_node.value, ast.Name) else None
        return None

    @staticmethod
    def _decorator_raw_name(dec: ast.expr) -> str | None:
        """Extract the bare function name from a decorator AST node.

        Returns just the identifier (e.g. 'builtin_type' from both
        @builtin_type(...) and @mod.builtin_type(...)). Used by pre-scan
        to detect stdlib builtin decorators before import resolution.
        """
        func_node = dec.func if isinstance(dec, ast.Call) else dec
        if isinstance(func_node, ast.Name):
            return func_node.id
        if isinstance(func_node, ast.Attribute):
            return func_node.attr
        return None

    def _require_decorator(self, dec: ast.expr, context: str,
                           allow_protocol_only: bool = False) -> tuple[str, object]:
        """Resolve a decorator or raise a helpful error. Returns (qname, arg)."""
        resolved = self._resolve_decorator(dec)
        if resolved is None:
            local_name = self._decorator_local_name(dec) or "?"
            raise ParseError(f"Unknown decorator '{local_name}' on {context}", dec)
        qname = self._qualify(resolved)
        if not allow_protocol_only:
            self._reject_protocol_only_decorator(qname, dec)
        return qname, resolved[2]

    _PROTOCOL_ONLY_DECORATORS = frozenset((qnames.DYNAMIC, qnames.RUNTIME_CHECKABLE))

    def _reject_protocol_only_decorator(self, qname: str, dec: ast.expr) -> None:
        # CPython raises TypeError for @runtime_checkable on a non-protocol;
        # without this the decorator would fall through to the macro lookup.
        if qname in self._PROTOCOL_ONLY_DECORATORS:
            raise ParseError(f"@{bare_name(qname)} applies only to protocols", dec)

    def _parse_type_param_default(self, dec: ast.expr) -> dict[str, str]:
        """Parse @type_param_default(T=DefaultInt) -> {"T": "tpy.extern.DefaultInt"}."""
        if not isinstance(dec, ast.Call) or not dec.keywords:
            raise ParseError("@type_param_default() requires keyword arguments, e.g. @type_param_default(T=DefaultInt)", dec)
        result: dict[str, str] = {}
        for kw in dec.keywords:
            if not isinstance(kw.value, ast.Name):
                raise ParseError(f"@type_param_default({kw.arg}=...) value must be a type name", dec)
            name = kw.value.id
            resolved = self._resolve_type_name(name)
            if resolved is None:
                raise ParseError(
                    f"@type_param_default({kw.arg}={name}): unknown type '{name}'", dec)
            result[kw.arg] = self._qualify(resolved)
        return result

    _BINDING_DECORATORS = frozenset(
        {qnames.NATIVE, qnames.CPP_TEMPLATE, qnames.EXPORT})

    @staticmethod
    def _one_binding(earlier: str | None, qname: str, what: str,
                     node: ast.AST) -> str:
        """The name of the one binding decorator (`_BINDING_DECORATORS`) a
        function or method carries, given the one an earlier decorator
        wrote. A second is refused: its native name, call form and contract
        keywords would silently replace the first's."""
        name = bare_name(qname)
        if earlier is not None:
            raise ParseError(
                f"{what} cannot have both @{earlier} and @{name}", node)
        return name

    _RESULT_RELATIONS = ("borrow", "element", "adopts", "none")
    _ARG_EFFECTS = ("writes", "compared", "stored")

    def _parse_contract(
            self, qname: str, kw: dict[str, object], dec: ast.expr, *,
            method: bool,
    ) -> 'tuple[ContractMap | None, ContractMap | None]':
        """A binding's `result=` / `args=` maps, as (parameter name,
        relation) pairs in written order, each None when the keyword is
        absent. The values are checked here; which parameters the keys name
        is checked at registration, against the resolved signature."""
        name = bare_name(qname)
        result: ContractMap | None = None
        args: ContractMap | None = None
        if "result" in kw:
            result = tuple(kw["result"].items())
            if not result:
                raise ParseError(
                    f"@{name}(result=...) must name at least one parameter",
                    dec)
            for key, rel in result:
                if rel not in self._RESULT_RELATIONS:
                    raise ParseError(
                        f"@{name}(result=...) gives '{key}' the relation "
                        f"'{rel}'; a result relation is \"borrow\", "
                        f"\"element\", \"adopts\" or \"none\"", dec)
                if rel == "adopts" and method:
                    raise ParseError(
                        f"@{name}(result=...) gives '{key}' \"adopts\", which "
                        f"is only valid on a free function stub: it declares "
                        f"what a bound C++ call's result takes over", dec)
        if "args" in kw:
            if not method:
                raise ParseError(
                    f"@{name}(args=...) is only valid on a method stub: a "
                    f"free function has no receiver whose elements it acts "
                    f"on", dec)
            args = tuple(kw["args"].items())
            if not args:
                raise ParseError(
                    f"@{name}(args=...) must name at least one parameter",
                    dec)
            for key, eff in args:
                if eff not in self._ARG_EFFECTS:
                    raise ParseError(
                        f"@{name}(args=...) gives '{key}' the effect "
                        f"'{eff}'; an argument effect is \"writes\", "
                        f"\"compared\" or \"stored\"", dec)
                if (eff == "writes") != (key == "self"):
                    raise ParseError(
                        f"@{name}(args=...) gives '{key}' \"{eff}\": "
                        + ("only the receiver, 'self', is declared written "
                           "(its elements replaced in place)"
                           if eff == "writes" else
                           "the receiver is declared \"writes\"; "
                           "\"compared\" / \"stored\" name an argument the "
                           "method compares with or stores into its "
                           "elements"), dec)
            effects = {eff for _, eff in args}
            if {"compared", "stored"} <= effects:
                raise ParseError(
                    f"@{name}(args=...) declares both \"compared\" and "
                    f"\"stored\" arguments; the method either holds its "
                    f"element arguments from then on or only compares them",
                    dec)
        return result, args

    def _parse_readonly_arg(self, arg: object, dec: ast.expr) -> tuple[bool, bool]:
        """Parse @readonly validated arg -> (is_readonly, readonly_opt_out).

        arg should be the validated positional value from _validate_decorator_args
        (None for bare/@readonly(), bool for @readonly(True/False)).
        """
        if arg is None:
            return (True, False)
        if isinstance(arg, bool):
            return (arg, not arg)
        raise ParseError("@readonly() requires a bool argument", dec)

    def _schema_from_stub(self, func: TpyFunction) -> _DecoratorArgSchema | None:
        """Derive a _DecoratorArgSchema from a @builtin_decorator stub's signature.

        Single param -> positional arg. Additional params with defaults -> kwargs.
        A stub whose parameters are all keyword-only (`def d(*, k: ...)`)
        takes no positional arg. Type mapping: bool->bool, str->str,
        type->_NameArg (type name reference), Callable->_NameArg (a method
        named by reference), a tuple of str -> a tuple of names (any
        length), a dict of str to str -> a dict of names, `bool | str` ->
        either.
        """
        if not func.params:
            return _DecoratorArgSchema()  # bare only

        def _map_type(ptype: TpyType) -> tuple[type | tuple[type, ...], str] | None:
            # Optional[T] kwargs default to None and accept either a value of T
            # or no value -- unwrap to T for the schema.
            if isinstance(ptype, OptionalType):
                ptype = ptype.inner
            if isinstance(ptype, UnionType):
                members = [_map_type(m) for m in ptype.members]
                if any(m is None or isinstance(m[0], tuple) for m in members):
                    return None
                return (tuple(m[0] for m in members),
                        " or ".join(m[1] for m in members))
            if is_bool_type(ptype):
                return (bool, "bool")
            if is_str_type(ptype):
                return (str, "str")
            # `type` annotation -> _NameArg (type-name reference). The TYPE
            # qname has no registered TypeDef, so check by qualified name.
            if (isinstance(ptype, NominalType)
                    and ptype.qualified_name() == qnames.TYPE):
                return (_NameArg, "type name")
            # A callable annotation names a function by reference: the
            # keyword is written as a bare name, which editors resolve.
            if isinstance(ptype, CallableType):
                return (_NameArg, "method name")
            if (isinstance(ptype, TupleType)
                    and all(is_str_type(e) for e in ptype.element_types)):
                return (tuple, "tuple of names")
            if (isinstance(ptype, NominalType)
                    and ptype.qualified_name() == qnames.DICT
                    and all(is_str_type(a) for a in ptype.type_args)):
                return (dict, "a dict of names to strings")
            return None

        kwarg_descs: dict[str, str] = {}
        if func.keyword_only_start == 0:
            kw_only: dict[str, type | tuple[type, ...]] = {}
            for pname, ptype in func.params:
                match = _map_type(ptype)
                if match is None:
                    return None
                kw_only[pname] = match[0]
                kwarg_descs[pname] = match[1]
            return _DecoratorArgSchema(kwargs=kw_only,
                                       kwarg_descriptions=kwarg_descs)

        # First param -> positional
        _, ptype = func.params[0]
        match = _map_type(ptype)
        if match is None:
            return None
        pos_type, pos_desc = match
        has_default = func.defaults and func.defaults[0] is not None

        # Additional params -> kwargs
        kwargs: dict[str, type | tuple[type, ...]] | None = None
        for i in range(1, len(func.params)):
            pname, ptype = func.params[i]
            match = _map_type(ptype)
            if match is None:
                return None
            if kwargs is None:
                kwargs = {}
            kwargs[pname] = match[0]
            kwarg_descs[pname] = match[1]

        return _DecoratorArgSchema(pos_type=pos_type, pos_required=not has_default,
                                   pos_description=pos_desc, kwargs=kwargs,
                                   kwarg_descriptions=kwarg_descs)

    @staticmethod
    def _reject_free_function_method_kwargs(
        qname: str, kw: dict[str, object], dec: ast.expr,
    ) -> None:
        for method_kw in ("element_access",):
            if method_kw in kw:
                raise ParseError(
                    f"@{bare_name(qname)}({method_kw}=...) is only valid "
                    f"on a method stub: a free function has no receiver "
                    f"whose elements it acts on", dec)

    @staticmethod
    def _check_element_access_twin_above(
        parsed: TpyFunction, node: ast.FunctionDef | ast.AsyncFunctionDef,
        class_name: str, methods_above: list[TpyFunction],
    ) -> None:
        """The twin `element_access=` names is bound when the decorator runs
        only if the class body defined it earlier: below, CPython raises
        NameError -- or silently binds a module-level name of that spelling."""
        twin = parsed.element_access
        if not isinstance(twin, str) or any(m.name == twin for m in methods_above):
            return
        dec = next((d for d in node.decorator_list
                    if isinstance(d, ast.Call)
                    and any(k.arg == "element_access" for k in d.keywords)), node)
        raise ParseError(
            f"element_access names '{twin}', which is not defined above "
            f"'{parsed.name}' in class '{class_name}'", dec)

    @staticmethod
    def _parse_element_access(
        kw: dict[str, object],
    ) -> bool | str | None:
        """`element_access=True` or the twin method's name (written as a bare
        reference); None when the keyword is absent or False (the variant
        is an ordinary call). That the twin is defined above the variant is
        checked where the class body is walked."""
        value = kw.get("element_access")
        if value is None or value is False:
            return None
        if isinstance(value, _NameArg):
            return value.name
        return True

    def _validate_decorator_args(
        self, qname: str, arg: object, dec: ast.expr,
    ) -> tuple[object, dict[str, object]]:
        """Validate decorator args against schema. Returns (positional, kwargs).

        positional is the validated positional arg value, or None if not provided
        (both bare @name and empty @name() normalize to None for optional args).
        kwargs is a dict of validated keyword arg values (empty if none).
        """
        # Explicit schemas (for non-stub decorators like auto_readonly,
        # staticmethod) take precedence; then schemas derived from stubs.
        schema = _DECORATOR_ARG_SCHEMAS.get(qname) or self._decorator_schemas.get(qname)
        if schema is None:
            return (arg, {})
        dec_name = self._decorator_local_name(dec) or bare_name(qname)

        # Handle tuple form: (positional, {kwargs}) from @native("name", function=True)
        pos_arg = arg
        raw_kwargs: dict[str, object] = {}
        if isinstance(arg, tuple) and len(arg) == 2 and isinstance(arg[1], dict):
            pos_arg, raw_kwargs = arg

        # Validate positional arg
        _fallback_desc = {str: "string", bool: "bool", _NameArg: "type name"}
        desc = schema.pos_description or _fallback_desc.get(schema.pos_type, "valid")
        if schema.pos_type is None:
            if pos_arg is not None:
                raise ParseError(f"@{dec_name} does not take arguments", dec)
        elif schema.pos_required:
            if not isinstance(pos_arg, schema.pos_type):
                raise ParseError(f"@{dec_name}() requires a {desc} argument", dec)
        else:
            if pos_arg is not None and pos_arg is not self._EMPTY_CALL and not isinstance(pos_arg, schema.pos_type):
                raise ParseError(f"@{dec_name}() requires a {desc} argument", dec)
            if pos_arg is self._EMPTY_CALL:
                pos_arg = None

        # Validate keyword args
        if raw_kwargs:
            if schema.kwargs is None:
                raise ParseError(f"@{dec_name} does not accept keyword arguments", dec)
            for key, val in raw_kwargs.items():
                if key not in schema.kwargs:
                    raise ParseError(f"@{dec_name}() got unexpected keyword argument '{key}'", dec)
                expected_type = schema.kwargs[key]
                if not isinstance(val, expected_type):
                    expected = (schema.kwarg_descriptions or {}).get(key) or (
                        " or ".join(t.__name__ for t in expected_type)
                        if isinstance(expected_type, tuple)
                        else expected_type.__name__)
                    raise ParseError(f"@{dec_name}({key}=...) expects {expected}", dec)
                if expected_type is tuple and not all(isinstance(e, str) for e in val):
                    raise ParseError(
                        f"@{dec_name}({key}=...) expects a tuple of names, "
                        f"e.g. {key}=(\"a\", \"b\")", dec)
                if expected_type is dict and not all(
                        isinstance(e, str) for e in (*val, *val.values())):
                    raise ParseError(
                        f"@{dec_name}({key}=...) expects a dict of names to "
                        f"strings, e.g. {key}={{\"a\": \"b\"}}", dec)
                if expected_type is dict:
                    seen: set[object] = set()
                    for name, _ in (val.written if isinstance(val, _DictArg)
                                    else ()):
                        if name in seen:
                            raise ParseError(
                                f"@{dec_name}({key}=...): {key}= names "
                                f"'{name}' twice", dec)
                        seen.add(name)

        validated_kwargs = raw_kwargs if schema.kwargs else {}
        return (pos_arg, validated_kwargs)

    def _extract_decorator_kwargs(self, dec: ast.expr, arg: object, class_name: str) -> dict[str, Any]:
        """Extract keyword arguments from a macro decorator call.

        Handles bare ``@name``, empty ``@name()``, and ``@name(k=v, ...)``.
        Positional arguments are rejected. Kwarg values must be literals.
        """
        if arg is None or arg is self._EMPTY_CALL:
            return {}
        # kwargs-only tuple from _resolve_decorator: (None, {k: v, ...})
        kwargs_only = (isinstance(arg, tuple) and len(arg) == 2 and arg[0] is None
                       and isinstance(arg[1], dict))
        if kwargs_only and not any(isinstance(v, _UnreadArg) for v in arg[1].values()):
            return arg[1]
        if not kwargs_only and arg is not self._BAD_ARGS:
            dec_name = self._decorator_local_name(dec) or "?"
            raise ParseError(f"@{dec_name} does not take positional arguments", dec)
        if not isinstance(dec, ast.Call):
            return {}
        if dec.args:
            dec_name = self._decorator_local_name(dec) or "?"
            raise ParseError(f"@{dec_name} does not take positional arguments", dec)
        result: dict[str, Any] = {}
        for kw in dec.keywords:
            if kw.arg is None:
                dec_name = self._decorator_local_name(dec) or "?"
                raise ParseError(f"@{dec_name} does not support **kwargs", dec)
            try:
                result[kw.arg] = ast.literal_eval(kw.value)
            except (ValueError, TypeError):
                dec_name = self._decorator_local_name(dec) or "?"
                raise ParseError(
                    f"@{dec_name}: keyword '{kw.arg}' must be a literal value", dec)
        return result

    def _resolve_call_import(self, call: TpyExpr, node: ast.expr) -> None:
        """Resolve import origin for a call expression and set resolved_import.

        Handles both ``field(...)`` (TpyCall) and ``dataclasses.field(...)``
        (TpyMethodCall) forms.
        """
        if not isinstance(node, ast.Call):
            return
        func = node.func
        source = None
        if isinstance(func, ast.Name):
            source = self._resolve_type_name(func.id)
        elif isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
            source = self._resolve_qualified_type_name(func)
        if source is not None:
            call.resolved_import = source

    def _parse_class(self, node: ast.ClassDef) -> TpyRecord | TpyProtocol | TpyEnum:
        """Parse a class definition as a record, protocol, or enum."""
        if node.bases:
            # Check for IntEnum first: class P(IntEnum) or class P(int, Enum)
            has_int_enum = any(self._is_int_enum_base(base) for base in node.bases)
            if has_int_enum:
                if len(node.bases) != 1:
                    raise ParseError(
                        "IntEnum must be the only base class", node)
                # IntEnum without mixin defaults to int32 (not BigInt)
                return self._parse_enum(node, is_int_enum=True, underlying_type_name="int32",
                                        str_is_value=True)

            # Check for mixin pattern: class P(int, Enum) or class P(int8, Enum)
            has_enum = any(self._is_enum_base(base) for base in node.bases)
            if has_enum:
                if len(node.bases) == 2:
                    # Two bases: one must be Enum, the other an int mixin
                    mixin_type = None
                    for base in node.bases:
                        if not self._is_enum_base(base):
                            mixin_type = self._resolve_int_mixin(base)
                            if mixin_type is None:
                                base_name = base.id if isinstance(base, ast.Name) else ast.unparse(base)
                                raise ParseError(
                                    f"Invalid enum mixin type '{base_name}'; "
                                    f"expected int, int8..int64, or uint8..uint64",
                                    node)
                    if mixin_type is not None:
                        return self._parse_enum(
                            node, is_int_enum=True, underlying_type_name=mixin_type)
                elif len(node.bases) > 2:
                    raise ParseError(
                        "Enum class must have at most 2 base classes (mixin + Enum)", node)
                return self._parse_enum(node)
            # Check if this is a Protocol definition (has Protocol as one of its bases)
            has_protocol = any(self._is_protocol_base(base) for base in node.bases)
            if has_protocol:
                return self._parse_protocol(node)

        # Check if this is a TypedDict definition
        is_typed_dict = bool(node.bases) and any(self._is_typed_dict_base(base) for base in node.bases)
        is_total_false = False
        if is_typed_dict:
            non_td_bases = [b for b in node.bases if not self._is_typed_dict_base(b)]
            if non_td_bases:
                raise ParseError("TypedDict cannot have additional base classes", node)
            if node.decorator_list:
                for dec in node.decorator_list:
                    resolved = self._resolve_decorator(dec)
                    if resolved is not None:
                        # TypedDict rejects every decorator without _require_decorator,
                        # so the protocol-only name is checked here to give its message.
                        self._reject_protocol_only_decorator(self._qualify(resolved), dec)
                raise ParseError("Decorators are not supported on TypedDict", node)
            if hasattr(node, 'type_params') and node.type_params:
                raise ParseError("Type parameters are not supported on TypedDict", node)
            # Parse total=False keyword
            for kw in node.keywords:
                if kw.arg == "total":
                    if isinstance(kw.value, ast.Constant) and kw.value.value is False:
                        is_total_false = True
                    elif isinstance(kw.value, ast.Constant) and kw.value.value is True:
                        pass  # total=True is the default
                    else:
                        raise ParseError("total must be True or False", node)
                else:
                    self._warnings.append(ParseWarning(
                        f"Unknown class keyword argument '{kw.arg}' on TypedDict",
                        self._loc(node)))

        # Warn on class keyword arguments for non-TypedDict classes
        if not is_typed_dict and node.keywords:
            for kw in node.keywords:
                self._warnings.append(ParseWarning(
                    f"Class keyword argument '{kw.arg}' is not supported",
                    self._loc(node)))

        # Parse record decorators (@native, @nocopy, macro decorators)
        linkage = RecordLinkage.DEFAULT
        native_name: str | None = None
        is_nocopy = False
        builtin_type_key: str | None = None
        virtual_raise = False
        is_indirecting = False
        owns_elements = False
        is_borrowing_view = False
        iter_yields_ref_tuple_proxies = False
        send_override: bool | None = None
        sync_override: bool | None = None
        send_override_when: tuple[str, ...] | None = None
        sync_override_when: tuple[str, ...] | None = None
        move_override: bool | None = None
        exposed_to_host = False
        pending_macros: list[tuple[str, dict[str, Any]]] = []
        module_macro_reads: dict[str, SourceLocation] = {}
        for dec in node.decorator_list:
            qname, arg = self._require_decorator(dec, f"class '{node.name}'")
            if qname == qnames.EXPORT:
                # @export on a class is only meaningful in an ext_module, where
                # it exposes the class as a CPython type. Unlike functions there
                # is no extern-"C" form for a class, so @export outside an
                # ext_module is an error rather than a linkage.
                if not self._directives.ext_module:
                    raise ParseError(
                        f"class '{node.name}': @export is only valid inside an "
                        "ext module (`\"mod\": \"ext\"` in `__tpy__`; it exposes the class to CPython)",
                        dec)
                pos, kw = self._validate_decorator_args(qname, arg, dec)
                if kw or (isinstance(pos, str) and pos) or isinstance(pos, tuple):
                    raise ParseError(
                        f"class '{node.name}': inside an ext module, "
                        "@export must be bare (it exposes the class to CPython "
                        "and takes no arguments)", dec)
                exposed_to_host = True
            elif qname in self._RECORD_LINKAGE_MAP:
                pos, kw = self._validate_decorator_args(qname, arg, dec)
                new_linkage = self._RECORD_LINKAGE_MAP[qname]
                # binding="C" overrides linkage to C variant
                binding = kw.get("binding", "")
                if binding == "C":
                    if new_linkage == RecordLinkage.NATIVE:
                        new_linkage = RecordLinkage.NATIVE_C
                elif binding and binding != "":
                    raise ParseError(
                        f"@{bare_name(qname)}(binding=...) only supports binding=\"C\"", dec)
                if linkage != RecordLinkage.DEFAULT:
                    raise ParseError(
                        f"Class '{node.name}' cannot have both @{linkage.value} and @{new_linkage.value}", node)
                linkage = new_linkage
                native_name = pos
                for call_kw in ("transient", "checks_signals", "result",
                                "args", "cpp_template"):
                    if call_kw in kw:
                        raise ParseError(
                            f"@{bare_name(qname)}({call_kw}=...) is only valid on a "
                            f"function or method stub: it declares what a bound C++ "
                            f"call does", dec)
                for method_kw in ("element_access",):
                    if method_kw in kw:
                        raise ParseError(
                            f"@{bare_name(qname)}({method_kw}=...) is only valid "
                            f"on a method stub: it declares what a bound C++ "
                            f"method does", dec)
                if kw.get("indirecting"):
                    is_indirecting = True
                if kw.get("elements"):
                    owns_elements = True
                if kw.get("borrowing_view"):
                    is_borrowing_view = True
                if kw.get("_iter_yields_ref_tuple_proxies"):
                    iter_yields_ref_tuple_proxies = True
            elif qname == qnames.NOCOPY:
                self._validate_decorator_args(qname, arg, dec)
                is_nocopy = True
            elif qname == qnames.NOMOVE:
                self._validate_decorator_args(qname, arg, dec)
                move_override = False
            elif qname in self._SEND_SYNC_DECORATOR_MAP:
                # @unsafe_send / @unsafe_sync accept optional if_params_send /
                # if_params_sync kwargs (conditional override); bare / @nosend /
                # @nosync are unconditional.
                when = self._conditional_override_markers(qname, dec)
                if when is not None:
                    if self._SEND_SYNC_DECORATOR_MAP[qname][0]:  # is_sync trait
                        if sync_override_when is not None:
                            raise ParseError(f"Class '{node.name}' has contradictory "
                                             f"Sync-override decorators", node)
                        sync_override_when = when
                    else:
                        if send_override_when is not None:
                            raise ParseError(f"Class '{node.name}' has contradictory "
                                             f"Send-override decorators", node)
                        send_override_when = when
                else:
                    send_override, sync_override = self._apply_send_sync_override(
                        qname, send_override, sync_override,
                        f"Class '{node.name}'", node)
            elif qname == qnames.BUILTIN_TYPE:
                pos, _ = self._validate_decorator_args(qname, arg, dec)
                builtin_type_key = pos
            elif qname == qnames.VIRTUAL_RAISE:
                self._validate_decorator_args(qname, arg, dec)
                virtual_raise = True
            else:
                # Treat as a macro decorator -- extract kwargs and store for later
                macro_kwargs = self._extract_decorator_kwargs(dec, arg, node.name)
                pending_macros.append((qname, macro_kwargs))
                if isinstance(dec.func if isinstance(dec, ast.Call) else dec,
                              ast.Attribute):
                    module_macro_reads[qname] = self._loc(dec)

        # A conditional override (@unsafe_send with if_params_*) and an
        # unconditional one (bare @unsafe_send / @nosend) on the same trait
        # contradict, regardless of decorator order.
        if send_override is not None and send_override_when is not None:
            raise ParseError(
                f"Class '{node.name}': a conditional @unsafe_send(if_params_...) "
                f"conflicts with an unconditional @unsafe_send / @nosend", node)
        if sync_override is not None and sync_override_when is not None:
            raise ParseError(
                f"Class '{node.name}': a conditional @unsafe_sync(if_params_...) "
                f"conflicts with an unconditional @unsafe_sync / @nosync", node)

        # Extract type parameters FIRST so they're in scope when parsing bases
        # Python 3.12+ syntax: class Foo[T, U]:
        # Also extract bounds: class Foo[T: Comparable]: or class Foo[N: int]:
        type_params, type_param_kinds, type_param_bounds = self._parse_type_params(
            node, f"Class '{node.name}'")

        # A conditional override conditions the trait on type parameters, so it
        # is meaningless on a non-generic class (it could never fire, silently
        # no-opping). Reject it rather than let it look effective.
        if (send_override_when is not None or sync_override_when is not None) and not type_params:
            raise ParseError(
                f"Class '{node.name}': @unsafe_send / @unsafe_sync with "
                f"if_params_send / if_params_sync require type parameters (the "
                f"trait is conditioned on them); drop the kwargs for an "
                f"unconditional override", node)

        # Create a dict of type param names to kinds for scope during parsing
        type_param_scope = dict(zip(type_params, type_param_kinds)) if type_params else None
        # Store scope for use during method body parsing (expression parsing uses this)
        old_scope = self._type_param_scope
        self._type_param_scope = type_param_scope

        # Parse base classes/protocols for inheritance. Classification
        # into parent class vs protocol happens above via
        # `_is_protocol_base` (keyword-matching, robust to shadowing
        # detection). TypedDict marker base is filtered out.
        #
        # Bases emit as TypeRefNode; sema re-resolves them in
        # `resolve_refs` under the record's type-param
        # scope.  Class-body checks that could mask base-resolution
        # errors (stub-body validation, @native decorator validation,
        # field-type inference failure) all run in sema, so no
        # parse-time base resolution side-effect is needed.
        bases: 'list[TpyType | TypeRefNode]' = []
        for base in node.bases:
            if is_typed_dict and self._is_typed_dict_base(base):
                continue
            ref = self._parse_type_ref(base, type_param_scope)
            bases.append(ref)

        fields = []
        methods = []
        nested_records: list[TpyRecord] = []
        nested_enums: list[TpyEnum] = []
        property_names: set[str] = set()
        # Save and extend nested type scope so short names resolve inside the class body
        old_nested_scope = self._nested_type_scope
        self._nested_type_scope = dict(old_nested_scope)
        # What the body binds so far, in CPython's class namespace: a field
        # with a value, an assignment, a def, a nested class.
        class_bound: set[str] = set()

        for item in node.body:
            if isinstance(item, ast.AnnAssign):
                # Field declaration: name: Type = default
                if not isinstance(item.target, ast.Name):
                    raise ParseError("Invalid field declaration", item)
                field_name = item.target.id
                # CPython stores the value before it evaluates the
                # annotation, so `kind: kind = 7` reads its own field.
                if item.value is not None:
                    class_bound.add(field_name)
                # Emit a TypeRefNode.  The post-parse `resolve_refs` pass
                # pre-pass resolves it before any reader consumes fld.type.
                self._class_bound_names = frozenset(class_bound)
                try:
                    field_type = self._parse_type_ref(item.annotation,
                                                      type_param_scope)
                finally:
                    self._class_bound_names = frozenset()
                default_val = None
                default_expr = None
                if item.value is not None:
                    default_expr = self._parse_expr(item.value)
                    # Resolve import origin for call expressions (e.g. field() or dataclasses.field())
                    if isinstance(default_expr, (TpyCall, TpyMethodCall)):
                        self._resolve_call_import(default_expr, item.value)
                    default_val = self._get_default_value(item.value)
                fields.append(FieldInfo(field_name, field_type, default_val, default_expr=default_expr, loc=self._loc(item)))
                if is_typed_dict and default_expr is not None:
                    self._warnings.append(ParseWarning(
                        f"TypedDict field '{field_name}' has a default value which is "
                        f"ignored by CPython at runtime; consider using total=False "
                        f"for optional fields",
                        self._loc(item),
                    ))
            elif isinstance(item, ast.Assign):
                # Field with inferred type: name = int32(0)
                if len(item.targets) != 1 or not isinstance(item.targets[0], ast.Name):
                    raise ParseError("Invalid field declaration", item)
                field_name = item.targets[0].id
                class_bound.add(field_name)
                # Emit a marker; sema's field-resolution pass runs the
                # inferrer on FieldInfo.default_expr, raising only on
                # genuine failure.  Keeping inference out of the parser
                # avoids coupling parser to the full typesys surface.
                field_type: 'TpyType | TypeRefNode | TpyInferFromDefaultRef' = TpyInferFromDefaultRef(loc=self._loc(item))
                default_val = self._get_default_value(item.value)
                default_expr = self._parse_expr(item.value)
                fields.append(FieldInfo(field_name, field_type, default_val,
                                        default_expr=default_expr,
                                        loc=self._loc(item)))
            elif isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if is_typed_dict:
                    raise ParseError(f"Methods are not allowed on TypedDict '{node.name}'", item)
                parsed = self._parse_method(item, node.name, type_param_scope, property_names,
                                            record_linkage=linkage)
                class_bound.add(item.name)
                self._check_element_access_twin_above(parsed, item, node.name, methods)
                if parsed.is_property_getter:
                    property_names.add(parsed.name)
                    # Dual overloads (const + mutable) for correct reference
                    # semantics; sema.method_expansion performs the actual
                    # clone. Registration prunes the mutable clone for
                    # value-type returns.
                    parsed.auto_readonly = True
                methods.append(parsed)
            elif isinstance(item, ast.Pass):
                pass
            elif isinstance(item, ast.Expr) and isinstance(item.value, ast.Constant) and item.value.value is ...:
                pass  # Ellipsis for opaque native types
            elif isinstance(item, ast.Expr) and isinstance(item.value, ast.Constant) and isinstance(item.value.value, str):
                pass  # Docstring
            elif isinstance(item, ast.ClassDef):
                if is_typed_dict:
                    raise ParseError(f"Nested classes are not allowed in TypedDict '{node.name}'", item)
                # Parse first so we can give an enum-specific diagnostic when the
                # nested entity is a @native enum (pointing the user at the
                # top-level qualified-name binding pattern). The broad-linkage
                # rejection below catches any other nested class.
                nested = self._parse_class(item)
                class_bound.add(item.name)
                if isinstance(nested, TpyProtocol):
                    raise ParseError("Protocols cannot be nested inside classes", item)
                if isinstance(nested, TpyRecord):
                    # A nested record is renamed to `Outer.Inner` after parsing,
                    # and there is no bare-name spelling for `cls` to resolve to.
                    for nested_method in nested.methods:
                        if nested_method.is_classmethod:
                            raise ParseError(
                                f"@classmethod on a nested class is not yet supported "
                                f"('{node.name}.{nested.name}.{nested_method.name}'); use "
                                f"@staticmethod and name the class explicitly",
                                loc=nested_method.loc)
                if isinstance(nested, TpyEnum) and nested.is_native:
                    raise ParseError(
                        f"@native enum '{nested.name}' cannot be nested inside "
                        f"a class; declare it at module top level with the "
                        f"fully-qualified C++ name, e.g. "
                        f"`@native(\"ns::Container::{nested.name}\") "
                        f"class {nested.name}(Enum): ...`. TPy structure does "
                        f"not need to mirror C++ structure -- the @native "
                        f"qname encodes the C++ nesting.",
                        item)
                if linkage != RecordLinkage.DEFAULT:
                    raise ParseError(f"Nested classes are not allowed in @{linkage.value} classes", item)
                if isinstance(nested, TpyEnum):
                    if type_params:
                        raise ParseError(
                            f"Nested enums are not supported inside generic classes "
                            f"('{node.name}' has type parameters)", item)
                    if nested.companion is not None:
                        raise ParseError(
                            f"Methods on a nested enum are not supported yet "
                            f"('{nested.name}' inside '{node.name}') -- declare "
                            f"the enum at module level", item)
                    # Register immediately with dotted name so forward references
                    # within the same class body work (e.g., kind: Container.Kind)
                    dotted_name = f"{node.name}.{nested.name}"
                    self.registry.register_enum_placeholder(
                        dotted_name, module=self._public_module())
                    self._nested_type_scope[nested.name] = dotted_name
                    nested_enums.append(nested)
                else:
                    if type_params:
                        raise ParseError(
                            f"Nested classes are not supported inside generic classes "
                            f"('{node.name}' has type parameters)", item)
                    # Register immediately with dotted name for forward references
                    dotted_name = f"{node.name}.{nested.name}"
                    self.registry.register_record(RecordInfo(
                        name=dotted_name,
                        fields=nested.fields,
                        has_init=nested.init_method is not None,
                        module=self._public_module(),
                    ))
                    self._nested_type_scope[nested.name] = dotted_name
                    nested_records.append(nested)
            else:
                raise ParseError(f"Unsupported construct in class '{node.name}'", item)

        # Auto-declare fields from self.f = param assignments in __init__.
        # Phase 1: only for non-native classes without bases (inheritance
        # needs parent field info to avoid shadowing, not available at parse time).
        if not bases and linkage == RecordLinkage.DEFAULT:
            init_method = None
            for m in methods:
                if m.name == "__init__":
                    init_method = m
                    break
            if init_method is not None:
                new_fields = self._auto_declare_fields_from_init(init_method, fields, property_names)
                fields.extend(new_fields)
                # Reorder fields to match __init__ assignment order so that
                # C++ struct layout matches the init list (avoids -Wreorder).
                fields = self._reorder_fields_by_init(init_method, fields)

        # Method-linkage validation (stubs allowed/required per class
        # linkage, @native decorator restrictions) runs at sema time in
        # `_validate_record_method_linkage` after base resolution, so
        # base-resolution errors (e.g. "'Protocol' requires: from typing
        # import Protocol" on a class whose Protocol base is shadowed)
        # fire first instead of being masked here.

        # Restore scopes
        self._type_param_scope = old_scope
        self._nested_type_scope = old_nested_scope
        # `clean=False` keeps the raw literal -- that is what CPython puts in
        # `__doc__` (dedenting is `inspect.getdoc`'s job, on both sides).
        docstring = ast.get_docstring(node, clean=False)
        return TpyRecord(name=node.name, fields=fields, methods=methods, type_params=type_params, type_param_kinds=type_param_kinds, type_param_bounds=type_param_bounds, bases=bases, linkage=linkage, native_name=native_name, is_nocopy=is_nocopy, builtin_type_key=builtin_type_key, virtual_raise=virtual_raise, is_indirecting=is_indirecting, owns_elements=owns_elements, is_borrowing_view=is_borrowing_view, iter_yields_ref_tuple_proxies=iter_yields_ref_tuple_proxies, send_override=send_override, sync_override=sync_override, send_override_when=send_override_when, sync_override_when=sync_override_when, move_override=move_override, pending_macros=pending_macros, module_macro_reads=module_macro_reads, nested_records=nested_records, nested_enums=nested_enums, is_typed_dict=is_typed_dict, is_total_false=is_total_false, exposed_to_host=exposed_to_host, docstring=docstring, loc=self._loc(node))

    def _auto_declare_fields_from_init(
        self,
        init_method: TpyFunction,
        existing_fields: list[FieldInfo],
        property_names: set[str] | None = None,
    ) -> list[FieldInfo]:
        return auto_declare_fields_from_init(init_method, existing_fields, property_names)

    @staticmethod
    def _reorder_fields_by_init(
        init_method: TpyFunction,
        fields: list[FieldInfo],
    ) -> list[FieldInfo]:
        return reorder_fields_by_init(init_method, fields)

    @staticmethod
    def _prefix_nested_names(record: TpyRecord, parent_name: str) -> None:
        """Prefix immediate nested types with parent_name, then recurse."""
        for nr in record.nested_records:
            nr.name = f"{parent_name}.{nr.name}"
            Parser._prefix_nested_names(nr, nr.name)
        for ne in record.nested_enums:
            ne.name = f"{parent_name}.{ne.name}"

    def _register_nested_types(self, record: TpyRecord) -> None:
        """Register all nested records and enums in the parser registry."""
        for nr in record.nested_records:
            self.registry.register_record(RecordInfo(
                name=nr.name,
                fields=nr.fields,
                has_init=nr.init_method is not None,
                module=self._public_module(),
            ))
            self._register_nested_types(nr)
        for ne in record.nested_enums:
            self.registry.register_enum_placeholder(
                ne.name, module=self._public_module())

    def _parse_protocol(self, node: ast.ClassDef) -> TpyProtocol:
        """Parse a protocol definition."""
        is_dynamic = False
        is_runtime_checkable = False
        cpp_concept: str | None = None
        for dec in node.decorator_list:
            qname, arg = self._require_decorator(dec, f"protocol '{node.name}'",
                                                 allow_protocol_only=True)
            pos, kw = self._validate_decorator_args(qname, arg, dec)
            if qname == qnames.DYNAMIC:
                is_dynamic = True
                continue
            if qname == qnames.RUNTIME_CHECKABLE:
                is_runtime_checkable = True
                continue
            if qname == qnames.NATIVE:
                if not isinstance(pos, str):
                    raise ParseError("@native on protocol requires a C++ concept name string argument", dec)
                # Store the raw form; sema's `register_protocol` applies
                # `ensure_qualified()` when copying into ProtocolInfo.
                cpp_concept = pos
                continue
            dec_name = self._decorator_local_name(dec) or "?"
            raise ParseError(
                f"Unsupported decorator '@{dec_name}' on protocol '{node.name}'. "
                f"Only @dynamic (from tpy), @runtime_checkable (from typing) and "
                f"@native (from tpy.extern) are allowed on protocols", dec)
        # @dynamic + @native together is meaningful for runtime-defined
        # abstract bases: the C++ class (named by @native) provides the
        # vtable, and TPy treats the protocol as @dynamic for the
        # polymorphism predicate (is_polymorphic_class_type) and
        # inheritance-based conformance. Codegen suppresses concept /
        # abstract-base / Adapter emission in this case and uses the
        # @native name wherever the protocol's C++ type is needed.
        # Used by `Throwable` in lib/tpy/tpy/_core/_types.py to bridge
        # to runtime/cpp/include/tpy/throwable.hpp::tpy::Throwable.

        # Extract type parameters from Python 3.12+ syntax: class Foo[T](Protocol):
        # Note: Protocols don't support INT type params (only TYPE).
        # Set scope before parsing bases so generic parents like `Iterable[T]`
        # can reference the protocol's own type params.
        type_params, type_param_kinds, type_param_bounds = self._parse_type_params(
            node, f"Protocol '{node.name}'", allow_int=False)

        # Set type param scope for parsing parent protocols and method signatures
        # (all TYPE kind for protocols).
        old_scope = self._type_param_scope
        self._type_param_scope = dict(zip(type_params, type_param_kinds)) if type_params else None

        # Extract parent protocols (excluding Protocol itself). Both bare
        # (`Sized`) and generic (`Iterable[T]`) parents are accepted. Sema
        # resolves the TypeRefNode entries to NominalType under the protocol's
        # type-param scope (see resolve_refs.py).
        parent_protocols: 'list[NominalType | TypeRefNode]' = []
        for base in node.bases:
            if self._is_protocol_base(base):
                continue
            ref = self._parse_type_ref(base, self._type_param_scope)
            if not isinstance(ref, TpyTypeRef):
                raise ParseError(
                    f"Protocol parents must be simple type references "
                    f"(`Name` or `Name[...]`), got '{self._source_excerpt(base)}'",
                    base
                )
            parent_protocols.append(ref)

        methods = []
        fields = []

        for item in node.body:
            if isinstance(item, ast.AsyncFunctionDef):
                raise ParseError(
                    f"async methods are not allowed in protocols "
                    f"(method '{item.name}' on protocol '{node.name}')", item)
            if isinstance(item, ast.FunctionDef):
                # Parse @readonly decorator
                is_readonly = False
                readonly_opt_out = False
                for dec in item.decorator_list:
                    qname, arg = self._require_decorator(dec, f"protocol method '{item.name}'")
                    pos, kw = self._validate_decorator_args(qname, arg, dec)
                    if qname == qnames.READONLY:
                        is_readonly, readonly_opt_out = self._parse_readonly_arg(pos, dec)
                    else:
                        dec_name = self._decorator_local_name(dec) or "?"
                        raise ParseError(f"Unknown decorator '{dec_name}' on protocol method '{item.name}'", dec)

                # A call through a protocol packs nothing into `*args` /
                # `**kwargs`, so a protocol cannot require one.
                for packed, star in ((item.args.vararg, "*"), (item.args.kwarg, "**")):
                    if packed is not None:
                        raise ParseError(
                            f"variadic parameters are not allowed in protocols "
                            f"(parameter '{star}{packed.arg}' of method '{item.name}' "
                            f"on protocol '{node.name}')", packed)

                # Parse method signature (body should be ... or pass)
                params = []
                self_annotation = None
                for i, arg in enumerate(_positional_ast_args(item)):
                    if i == 0:
                        if arg.arg != "self":
                            raise ParseError(f"First parameter of protocol method '{item.name}' must be 'self'", item)
                        if arg.annotation is not None:
                            self_annotation = self._parse_type_ref(arg.annotation)
                        continue
                    if arg.annotation is None:
                        raise ParseError(f"Protocol method parameter '{arg.arg}' must have type annotation", item)
                    param_type = self._parse_type_ref(arg.annotation)
                    params.append((arg.arg, param_type))
                keyword_only_start = (len(params) if item.args.kwonlyargs
                                      else None)
                for arg in item.args.kwonlyargs:
                    if arg.annotation is None:
                        raise ParseError(f"Protocol method parameter '{arg.arg}' must have type annotation", item)
                    params.append((arg.arg, self._parse_type_ref(arg.annotation)))

                # return_type=None means no annotation; sema's
                # `resolve_refs` substitutes VOID.
                return_type: 'TpyType | TypeRefNode | None' = None
                if item.returns:
                    return_type = self._parse_type_ref(item.returns)

                # Capture default values for protocol method params so
                # that callers through a protocol-typed receiver can drop
                # trailing defaults (e.g. `fp.seek(0)` for `Seekable`).
                # _parse_param_defaults skips self via skip_receiver=True.
                param_defaults = self._parse_param_defaults(
                    item, params, skip_receiver=True,
                    kw_defaults=item.args.kw_defaults,
                    n_kwonly=len(item.args.kwonlyargs),
                )

                methods.append(MethodSignature(
                    name=item.name,
                    params=params,
                    return_type=return_type,
                    is_readonly=is_readonly,
                    readonly_opt_out=readonly_opt_out,
                    param_defaults=param_defaults,
                    num_posonly_params=self._count_posonly_params(
                        item, receiver_name="self"),
                    keyword_only_start=keyword_only_start,
                    self_annotation=self_annotation,
                    loc=self._loc(item),
                ))
            elif isinstance(item, ast.AnnAssign):
                # Field declaration: name: Type
                if not isinstance(item.target, ast.Name):
                    raise ParseError("Invalid field declaration in protocol", item)
                field_name = item.target.id
                # Emit as TypeRefNode; sema resolves under the protocol's
                # type-param scope.
                field_type = self._parse_type_ref(item.annotation)
                fields.append((field_name, field_type))
            elif isinstance(item, ast.Pass):
                pass
            elif isinstance(item, ast.Expr):
                # Allow docstrings (string literals) and ... (Ellipsis)
                if isinstance(item.value, ast.Constant):
                    pass  # Docstring
                elif isinstance(item.value, ast.Ellipsis):
                    pass  # Ellipsis at class level
                else:
                    raise ParseError(f"Unexpected expression in protocol '{node.name}'", item)
            else:
                raise ParseError(
                    f"Unsupported construct in protocol '{node.name}': "
                    f"'{self._source_excerpt(item)}'", item)

        # Restore the scope
        self._type_param_scope = old_scope
        return TpyProtocol(name=node.name, methods=methods, fields=fields, type_params=type_params, type_param_kinds=type_param_kinds, type_param_bounds=type_param_bounds, parent_protocols=parent_protocols, is_dynamic=is_dynamic, is_runtime_checkable=is_runtime_checkable, cpp_concept=cpp_concept, loc=self._loc(node))

    def _parse_enum(
        self, node: ast.ClassDef,
        is_int_enum: bool = False,
        underlying_type_name: str | None = None,
        str_is_value: bool = False,
    ) -> TpyEnum:
        """Parse an enum class definition."""
        is_native = False
        native_name: str | None = None
        exposed_to_host = False
        for dec in node.decorator_list:
            qname, arg = self._require_decorator(dec, f"enum '{node.name}'")
            if qname == qnames.EXPORT:
                # Like @export on a class, only meaningful in an ext_module,
                # where it recreates the enum as a CPython IntEnum/Enum.
                if not self._directives.ext_module:
                    raise ParseError(
                        f"enum '{node.name}': @export is only valid inside an "
                        "ext module (`\"mod\": \"ext\"` in `__tpy__`; it exposes the enum to CPython)",
                        dec)
                pos, kw = self._validate_decorator_args(qname, arg, dec)
                if kw or (isinstance(pos, str) and pos) or isinstance(pos, tuple):
                    raise ParseError(
                        f"enum '{node.name}': inside an ext module, "
                        "@export must be bare (it exposes the enum to CPython "
                        "and takes no arguments)", dec)
                exposed_to_host = True
                continue
            if qname != qnames.NATIVE:
                raise ParseError(
                    f"Decorators are not supported on enum '{node.name}' "
                    f"(only @native is allowed)", dec)
            pos, kw = self._validate_decorator_args(qname, arg, dec)
            if kw:
                raise ParseError(
                    f"@native keyword arguments are not allowed on enum "
                    f"'{node.name}'", dec)
            is_native = True
            native_name = pos  # may be None for bare @native; sema normalizes

        members: list[tuple[str, int, SourceLocation | None]] = []
        cpp_member_names: dict[str, str] = {}
        has_auto = False
        # Tracks which "implicit value" form the user actually wrote so the
        # mixed-with-explicit diagnostic doesn't claim `auto()` when the user
        # only ever wrote `native_member()` (or vice versa).
        auto_form: str | None = None
        has_explicit = False
        auto_value = 1  # auto() starts at 1, matching CPython
        method_nodes: list[ast.FunctionDef | ast.AsyncFunctionDef] = []

        for stmt in node.body:
            # Skip pass and docstrings
            if isinstance(stmt, ast.Pass):
                continue
            if (isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant)
                    and isinstance(stmt.value.value, str)):
                continue

            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                # Parsed after the member table is complete: the collision
                # checks need the whole enum.
                method_nodes.append(stmt)
                continue
            if not isinstance(stmt, ast.Assign):
                raise ParseError(
                    "Enum body must contain only member assignments (name = value) "
                    "and methods",
                    stmt,
                )
            if len(stmt.targets) != 1 or not isinstance(stmt.targets[0], ast.Name):
                raise ParseError("Enum member must be a simple name = value assignment", stmt)

            member_name = stmt.targets[0].id
            value_node = stmt.value

            # Check for auto() or native_member("...") call. For @native enums,
            # auto() is the idiomatic spelling -- the C++ side is the source of
            # truth for member values, and TPy-side ints are placeholders.
            # native_member("cpp_name") aliases a TPy-side name to a C++-side
            # enumerator name (for Python keywords like `None` or
            # naming-convention mismatches).
            if isinstance(value_node, ast.Call):
                resolved = self._resolve_parser_keyword(value_node.func)
                if resolved == ("enum", "auto"):
                    if has_explicit:
                        raise ParseError(
                            "Mixed auto() and explicit values are not yet supported; "
                            "use all auto() or all explicit values",
                            stmt,
                        )
                    has_auto = True
                    auto_form = "auto()"
                    members.append((member_name, auto_value, self._loc(stmt)))
                    auto_value += 1
                    continue
                if resolved == ("tpy.extern", "native_member"):
                    if not is_native:
                        raise ParseError(
                            "native_member() is only allowed on @native enum members",
                            stmt,
                        )
                    if (len(value_node.args) != 1 or value_node.keywords
                            or not isinstance(value_node.args[0], ast.Constant)
                            or not isinstance(value_node.args[0].value, str)):
                        raise ParseError(
                            "native_member() takes exactly 1 positional string argument",
                            stmt,
                        )
                    if has_explicit:
                        raise ParseError(
                            "Mixed native_member() and explicit values are not "
                            "supported; use all native_member()/auto() or all "
                            "explicit values",
                            stmt,
                        )
                    has_auto = True
                    if auto_form is None:
                        auto_form = "native_member()"
                    cpp_member_names[member_name] = value_node.args[0].value
                    members.append((member_name, auto_value, self._loc(stmt)))
                    auto_value += 1
                    continue
                raise ParseError(
                    "Enum member value must be an integer literal, auto(), "
                    "or native_member(\"...\") (@native only)", stmt)

            # Integer literal (positive)
            if isinstance(value_node, ast.Constant) and isinstance(value_node.value, int) and not isinstance(value_node.value, bool):
                if has_auto:
                    raise ParseError(
                        f"Mixed {auto_form} and explicit values are not yet supported; "
                        f"use all {auto_form} or all explicit values",
                        stmt,
                    )
                has_explicit = True
                members.append((member_name, value_node.value, self._loc(stmt)))
            # Negative integer: -N
            elif (isinstance(value_node, ast.UnaryOp) and isinstance(value_node.op, ast.USub)
                    and isinstance(value_node.operand, ast.Constant)
                    and isinstance(value_node.operand.value, int)):
                if has_auto:
                    raise ParseError(
                        f"Mixed {auto_form} and explicit values are not yet supported; "
                        f"use all {auto_form} or all explicit values",
                        stmt,
                    )
                has_explicit = True
                members.append((member_name, -value_node.operand.value, self._loc(stmt)))
            else:
                raise ParseError(
                    "Enum member value must be an integer literal or auto()", stmt)

        if not members:
            raise ParseError(f"Enum '{node.name}' must have at least one member", node)

        companion: TpyRecord | None = None
        if method_nodes and is_native:
            raise ParseError(
                f"Methods on @native enum '{node.name}' are not supported: a "
                f"@native type is declaration-only -- use a module-level "
                f"function taking the enum", method_nodes[0])
        if method_nodes:
            member_names = {m for m, _, _ in members}
            property_names: set[str] = set()
            methods = []
            for fn in method_nodes:
                parsed = self._parse_enum_method(fn, node.name, member_names,
                                                 property_names)
                self._check_element_access_twin_above(parsed, fn, node.name, methods)
                if parsed.is_property_getter:
                    property_names.add(parsed.name)
                methods.append(parsed)
            companion = TpyRecord(
                name=f"{ENUM_COMPANION_PREFIX}{node.name}", fields=[],
                methods=methods, enum_companion_of=node.name,
                loc=self._loc(node))

        return TpyEnum(
            name=node.name, members=members,
            is_int_enum=is_int_enum, underlying_type_name=underlying_type_name,
            str_is_value=str_is_value,
            is_native=is_native, native_name=native_name,
            cpp_member_names=cpp_member_names,
            has_explicit_values=has_explicit,
            exposed_to_host=exposed_to_host,
            docstring=ast.get_docstring(node, clean=False),
            companion=companion,
            loc=self._loc(node),
        )

    def _parse_enum_method(
        self, fn: 'ast.FunctionDef | ast.AsyncFunctionDef', enum_name: str,
        member_names: set[str], property_names: set[str],
    ) -> TpyFunction:
        """A `def` in an `Enum` body: an ordinary method of the enum's
        companion record. The rejected forms have no meaning on an enum or
        are not supported yet; each is a located error, never dropped."""
        name = fn.name
        if name.startswith("__") and name.endswith("__"):
            raise ParseError(
                f"'{name}' on enum '{enum_name}': dunder methods on enums are "
                f"not supported yet (an enum prints, compares and hashes by "
                f"its intrinsic rules) -- define a plain method instead", fn)
        if len(name) > 2 and name.startswith("_") and name.endswith("_"):
            raise ParseError(
                f"'{name}' on enum '{enum_name}': Enum hooks (_missing_, "
                f"_generate_next_value_, ...) are not supported yet", fn)
        if name in ("name", "value"):
            raise ParseError(
                f"'{name}' on enum '{enum_name}': '{name}' is the intrinsic "
                f"member property and cannot be redefined as a method", fn)
        if name in member_names:
            raise ParseError(
                f"'{name}' is defined both as a member and as a method of "
                f"enum '{enum_name}'", fn)
        if name == "self":
            # The compiled enum holds its member under that name.
            raise ParseError(
                f"'self' on enum '{enum_name}': an enum method cannot be "
                f"named 'self'", fn)
        parsed = self._parse_method(fn, enum_name, property_names=property_names)
        if parsed.is_property_setter:
            raise ParseError(
                f"'{name}' on enum '{enum_name}': an enum member is immutable, "
                f"so a property setter has nothing to set", fn)
        if parsed.is_override or parsed.has_auto_readonly_decorator:
            raise ParseError(
                f"'{name}' on enum '{enum_name}': @override / @auto_readonly "
                f"do not apply to an enum method (nothing is inherited and "
                f"the member is passed by value)", fn)
        if (parsed.linkage != FunctionLinkage.DEFAULT or parsed.native_name
                or parsed.cpp_template):
            raise ParseError(
                f"'{name}' on enum '{enum_name}': @native / @cpp_template "
                f"are not supported on enum methods", fn)
        if parsed.pending_macros:
            raise ParseError(
                f"'{name}' on enum '{enum_name}': decorator "
                f"'{bare_name(parsed.pending_macros[0][0])}' is not supported "
                f"on enum methods", fn)
        if parsed.self_annotation is not None:
            raise ParseError(
                f"'{name}' on enum '{enum_name}': 'self' is the enum member "
                f"and cannot be annotated", fn)
        if parsed.is_generator or parsed.is_async:
            raise ParseError(
                f"'{name}' on enum '{enum_name}': "
                f"{'generator' if parsed.is_generator else 'async'} methods "
                f"on enums are not supported yet -- use a module-level "
                f"function taking the enum", fn)
        for dflt in parsed.defaults:
            if _default_names_enum(dflt, enum_name, member_names):
                raise ParseError(
                    f"'{name}' on enum '{enum_name}': a default value cannot "
                    f"name '{enum_name}' or its members inside the enum body "
                    f"(CPython has not created the enum yet, so a member name "
                    f"there is its raw value, not the member)", fn)
        return parsed

    @staticmethod
    def _native_template_alias(qname: str, pos: object, kw: dict[str, object],
                               dec: ast.expr) -> str | None:
        """The template of `@native(cpp_template="...")`, the spelling
        `@cpp_template("...")` is an alias of; None without one. A template
        names no symbol, so a rename, `function=True`, a C binding or a
        `cpp_return_type=` beside it is refused."""
        tmpl = kw.get("cpp_template")
        if tmpl is None:
            return None
        if not isinstance(tmpl, str):
            raise ParseError(
                f"@{bare_name(qname)}(cpp_template=...) requires the template text", dec)
        for key in ("function", "binding", "cpp_return_type"):
            if kw.get(key):
                raise ParseError(
                    f"@{bare_name(qname)}(cpp_template=...) cannot be combined "
                    f"with {key}=: a template binds no symbol", dec)
        if isinstance(pos, str) and pos:
            raise ParseError(
                f"@{bare_name(qname)}(\"{pos}\", cpp_template=...): a template binds "
                f"no symbol, so it takes no name", dec)
        return tmpl

    @staticmethod
    def _reject_type_fact_kwargs(qname: str, kw: dict[str, object],
                                 dec: ast.expr) -> None:
        for key in ("borrowing_view", "elements", "_iter_yields_ref_tuple_proxies"):
            if key in kw:
                raise ParseError(
                    f"@{bare_name(qname)}({key}=...) is only valid on a "
                    f"class: it declares a fact about the values of a type",
                    dec)

    _RECORD_LINKAGE_MAP: dict[str, RecordLinkage] = {
        qnames.NATIVE: RecordLinkage.NATIVE,
    }

    # @unsafe_send / @unsafe_sync force the trait to True; @nosend /
    # @nosync force it to False. Valid on records and on def / async def /
    # generator / nested def (lambdas can't be decorated).
    # qname -> (is_sync_trait, forced_value). @unsafe_* force True, @no*
    # force False; the flag picks which of the two override slots it sets.
    _SEND_SYNC_DECORATOR_MAP: dict[str, tuple[bool, bool]] = {
        qnames.UNSAFE_SEND: (False, True),
        qnames.NOSEND: (False, False),
        qnames.UNSAFE_SYNC: (True, True),
        qnames.NOSYNC: (True, False),
    }

    def _apply_send_sync_override(
        self, qname: str, send_override: 'bool | None',
        sync_override: 'bool | None', target: str, node,
    ) -> 'tuple[bool | None, bool | None]':
        """Fold a Send/Sync override decorator into the (send, sync) pair,
        rejecting a second decorator targeting the same trait."""
        is_sync, value = self._SEND_SYNC_DECORATOR_MAP[qname]
        if (sync_override if is_sync else send_override) is not None:
            raise ParseError(
                f"{target} has contradictory "
                f"{'Sync' if is_sync else 'Send'}-override decorators", node)
        if is_sync:
            return send_override, value
        return value, sync_override

    def _conditional_override_markers(self, qname: str, dec: ast.expr) -> 'tuple[str, ...] | None':
        """For `@unsafe_send(if_params_send=..., if_params_sync=...)` (and the
        Sync variant), return the tuple of marker qnames every type param must
        satisfy for the conditional override to grant the trait. Returns None for
        the bare / empty-call form (unconditional). Rejects the kwargs on
        @nosend/@nosync and any non-bool / unexpected argument."""
        if not isinstance(dec, ast.Call) or (not dec.args and not dec.keywords):
            return None  # bare @unsafe_send or @unsafe_send()
        dec_name = bare_name(qname)
        if qname not in (qnames.UNSAFE_SEND, qnames.UNSAFE_SYNC):
            raise ParseError(f"@{dec_name} does not take arguments", dec)
        if dec.args:
            raise ParseError(
                f"@{dec_name}() takes only the keyword arguments "
                f"if_params_send / if_params_sync", dec)
        markers: list[str] = []
        seen: set[str] = set()
        for kw in dec.keywords:
            if kw.arg not in ("if_params_send", "if_params_sync"):
                raise ParseError(
                    f"@{dec_name}(): unexpected argument '{kw.arg}'; expected "
                    f"if_params_send / if_params_sync", dec)
            if kw.arg in seen:
                raise ParseError(f"@{dec_name}() got '{kw.arg}' twice", dec)
            seen.add(kw.arg)
            if not (isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, bool)):
                raise ParseError(f"@{dec_name}({kw.arg}=...) must be True or False", dec)
            if kw.value.value:
                markers.append(qnames.SEND if kw.arg == "if_params_send" else qnames.SYNC)
        if not markers:
            raise ParseError(
                f"@{dec_name}(): at least one of if_params_send / if_params_sync "
                f"must be True (else the override has no effect)", dec)
        markers.sort(key=lambda q: 0 if q == qnames.SEND else 1)
        return tuple(markers)

    _METHOD_LINKAGE_MAP: dict[str, FunctionLinkage] = {
        qnames.NATIVE: FunctionLinkage.NATIVE,
    }

    def _parse_method(self, node: ast.FunctionDef, class_name: str, type_param_scope: dict[str, TypeParamKind] | None = None, property_names: set[str] | None = None,
                      record_linkage: RecordLinkage = RecordLinkage.DEFAULT) -> TpyFunction:
        """Parse a method definition."""
        genexprs_before = self._plain_genexpr_count
        # Check decorators (@staticmethod, @readonly, @native("cpp_name"), @override)
        is_staticmethod = False
        is_classmethod = False
        is_readonly = False
        readonly_opt_out = False
        is_pure = False
        transient_dec: ast.expr | None = None
        checks_signals_dec: ast.expr | None = None
        is_hotpath = False
        is_override = False
        overload_form: OverloadForm | None = None
        auto_readonly = False
        auto_readonly_dec = None
        error_return: str | None = None
        method_linkage = FunctionLinkage.DEFAULT
        native_name: str | None = None
        native_function: bool = False
        declared_result: ContractMap | None = None
        declared_args: ContractMap | None = None
        args_dec: ast.expr | None = None
        binding_name: str | None = None
        element_access: bool | str | None = None
        cpp_template: str | None = None
        is_property_getter = False
        is_property_setter = False
        property_setter_name: str | None = None
        native_cpp_return_type: str | None = None
        send_override: bool | None = None
        sync_override: bool | None = None
        pending_macros: list[tuple[str, dict[str, Any]]] = []
        for dec in node.decorator_list:
            # Detect @prop_name.setter / @prop_name.deleter before general resolution
            func_node_check = dec.func if isinstance(dec, ast.Call) else dec
            if (isinstance(func_node_check, ast.Attribute)
                    and isinstance(func_node_check.value, ast.Name)
                    and property_names
                    and func_node_check.value.id in property_names):
                if func_node_check.attr == "setter":
                    is_property_setter = True
                    property_setter_name = func_node_check.value.id
                    continue
                if func_node_check.attr == "deleter":
                    raise ParseError(f"@property deleter is not supported", dec)
            qname, arg = self._require_decorator(dec, f"method '{node.name}'")
            pos, kw = self._validate_decorator_args(qname, arg, dec)
            if qname in self._BINDING_DECORATORS:
                binding_name = self._one_binding(
                    binding_name, qname, f"Method '{node.name}'", node)
            if qname in (qnames.NATIVE, qnames.CPP_TEMPLATE):
                declared_result, declared_args = self._parse_contract(
                    qname, kw, dec, method=True)
                if declared_args is not None:
                    args_dec = dec
                element_access = self._parse_element_access(kw)
            if qname == qnames.STATICMETHOD:
                is_staticmethod = True
            elif qname == qnames.CLASSMETHOD:
                is_classmethod = True
            elif qname == qnames.PROPERTY:
                is_property_getter = True
            elif qname == qnames.PURE:
                is_pure = True
            elif qname == qnames.HOTPATH:
                is_hotpath = True
            elif qname == qnames.OVERRIDE:
                is_override = True
            elif qname == qnames.OVERLOAD:
                overload_form = OverloadForm.OVERLOAD
            elif qname == qnames.DISPATCH:
                overload_form = OverloadForm.DISPATCH
            elif qname == qnames.READONLY:
                is_readonly, readonly_opt_out = self._parse_readonly_arg(pos, dec)
            elif qname == qnames.AUTO_READONLY:
                auto_readonly = True
                auto_readonly_dec = dec
            elif qname == qnames.ERROR_RETURN:
                error_return = pos.name
            elif qname == qnames.CPP_TEMPLATE:
                cpp_template = pos
                if kw.get("transient"):
                    transient_dec = dec
                if kw.get("checks_signals"):
                    checks_signals_dec = dec
            elif qname in self._SEND_SYNC_DECORATOR_MAP:
                # if_params_* kwargs are a generic-class-only feature; on a method
                # they are rejected by the generic decorator-arg validation above
                # (the conditional form never reaches this branch).
                send_override, sync_override = self._apply_send_sync_override(
                    qname, send_override, sync_override,
                    f"Method '{node.name}'", node)
            elif qname in self._METHOD_LINKAGE_MAP:
                method_linkage = self._METHOD_LINKAGE_MAP[qname]
                if isinstance(pos, tuple):
                    raise ParseError(
                        f"@{bare_name(qname)}() decorator kwargs not parsed "
                        f"(schema unavailable -- ensure _bootstrap._extern is imported "
                        f"before modules that use decorator kwargs)", dec)
                # binding="C" overrides method linkage
                binding = kw.get("binding", "")
                if binding == "C" and method_linkage == FunctionLinkage.NATIVE:
                    method_linkage = FunctionLinkage.NATIVE_C
                elif binding and binding != "" and binding != "C":
                    raise ParseError(
                        f"@{bare_name(qname)}(binding=...) only supports binding=\"C\"", dec)
                native_name = pos
                native_function = kw.get("function", False)
                alias = self._native_template_alias(qname, pos, kw, dec)
                if alias is not None:
                    cpp_template, native_name = alias, None
                self._reject_type_fact_kwargs(qname, kw, dec)
                if kw.get("transient"):
                    transient_dec = dec
                if kw.get("checks_signals"):
                    checks_signals_dec = dec
                cpp_rt = kw.get("cpp_return_type")
                if isinstance(cpp_rt, _NameArg):
                    native_cpp_return_type = cpp_rt.name
                elif cpp_rt is not None:
                    raise ParseError(
                        f"@{bare_name(qname)}(cpp_return_type=...) requires a type name", dec)
            else:
                # Resolved name that is not a builtin method decorator --
                # treat as a @function_macro, mirroring the free-function
                # path (sema resolves against the macro registry and errors
                # if unregistered).
                macro_kwargs = self._extract_decorator_kwargs(dec, arg, node.name)
                pending_macros.append((qname, macro_kwargs))
        decorated_linkage = method_linkage
        if overload_form is not OverloadForm.OVERLOAD:
            # A `typing.overload` stub declares a signature of the trailing
            # implementation, which is the binding.
            method_linkage = binding_linkage(method_linkage, record_linkage,
                                             cpp_template)
        if is_classmethod:
            # Checked before the @property / @auto_readonly blocks below so a
            # bad combination reports the decorator rather than the `cls`
            # parameter those blocks would trip over.
            if is_staticmethod:
                raise ParseError(f"@classmethod cannot be combined with @staticmethod on method '{node.name}'", node)
            if is_override:
                raise ParseError(f"@override cannot be combined with @classmethod on method '{node.name}'", node)
            if is_property_getter or is_property_setter:
                raise ParseError(f"@property cannot be combined with @classmethod on method '{node.name}'", node)
            if auto_readonly:
                raise ParseError(f"@auto_readonly cannot be combined with @classmethod on method '{node.name}'", auto_readonly_dec)
            if node.name.startswith("__") and node.name.endswith("__"):
                raise ParseError(
                    f"'{node.name}' cannot be a @classmethod -- dunder methods "
                    f"take an instance receiver", node)
            self._check_cls_not_rebound(node)
        if is_override and is_staticmethod:
            raise ParseError(f"@override cannot be combined with @staticmethod on method '{node.name}'", node)
        if is_property_getter:
            if is_staticmethod:
                raise ParseError(f"@property cannot be combined with @staticmethod on method '{node.name}'", node)
            # Getter: only self param, must have return type
            params_without_self = [a for a in _positional_ast_args(node) if a.arg != "self"]
            if params_without_self:
                raise ParseError(f"@property getter '{node.name}' must take only 'self' parameter", node)
            if node.returns is None:
                raise ParseError(f"@property getter '{node.name}' must have a return type annotation", node)
        if is_property_setter:
            if is_staticmethod:
                raise ParseError(f"@property setter cannot be combined with @staticmethod on method '{node.name}'", node)
            # Setter: self + one value param
            params_without_self = [a for a in _positional_ast_args(node) if a.arg != "self"]
            if len(params_without_self) != 1:
                raise ParseError(f"@property setter '{node.name}' must take exactly one value parameter (plus self)", node)
        if auto_readonly:
            if is_readonly:
                raise ParseError(f"@auto_readonly cannot be combined with @readonly on method '{node.name}'", auto_readonly_dec)
            if is_staticmethod:
                raise ParseError(f"@auto_readonly cannot be combined with @staticmethod on method '{node.name}'", auto_readonly_dec)
            if node.name in ("__init__", "__del__"):
                raise ParseError(f"@auto_readonly is not valid on '{node.name}'", auto_readonly_dec)
        if declared_args is not None and ("self", "writes") in declared_args:
            # Checked after every decorator is read, so their order cannot matter.
            dec_name = self._decorator_local_name(args_dec) or "native"
            if is_staticmethod or is_classmethod:
                raise ParseError(
                    f"@{dec_name}(args={{\"self\": \"writes\"}}) on "
                    f"'{node.name}': a method without a receiver has no "
                    f"elements to write", args_dec)
            if is_readonly or is_pure or auto_readonly:
                raise ParseError(
                    f"@{dec_name}(args={{\"self\": \"writes\"}}) on "
                    f"'{node.name}': the method declares that it does not "
                    f"write its receiver (@readonly, @pure or "
                    f"@auto_readonly)", args_dec)

        # Extract method-level type parameters (e.g. def foo[T](self, x: T) -> T:)
        method_type_params, method_type_param_kinds, method_type_param_bounds = self._parse_type_params(
            node, f"Method '{class_name}.{node.name}'", allow_int=False)

        # Early @auto_readonly + method type params guard. Sema catches
        # the self-annotation / per-param paths, but running this at parse
        # time keeps the diagnostic pinned to the decorator's line rather
        # than getting shadowed by later parse-time checks (stub bodies,
        # body validation, etc.).
        if auto_readonly_dec is not None and method_type_params:
            raise ParseError(
                f"auto_readonly on methods with method-level type parameters is not yet supported ('{node.name}')",
                auto_readonly_dec,
            )

        # Merge class-level and method-level type param scopes
        if method_type_params:
            merged_scope = dict(type_param_scope) if type_param_scope else {}
            merged_scope.update(zip(method_type_params, method_type_param_kinds,
                                    strict=True))
            type_param_scope = merged_scope

        params = []
        # A @classmethod occupies the same implicit first slot as `self`, named
        # `cls`. Unlike `self` it carries no type: it names the defining record
        # (sema binds it as a RECORD binding), so it never becomes a param.
        has_receiver = not is_staticmethod
        has_self = has_receiver and not is_classmethod
        receiver_name = "cls" if is_classmethod else "self"
        self_annotation = None  # Resolved self type; consumed by sema.method_expansion.
        positional_args = _positional_ast_args(node)
        n_non_self = len(positional_args) - (1 if has_receiver else 0)
        is_exit_method = node.name == "__exit__" and has_self and n_non_self == 3
        args_iter = iter(enumerate(positional_args))
        for i, arg in args_iter:
            if i == 0 and has_receiver:
                # The implicit receiver slot: 'self', or 'cls' on a classmethod
                if arg.arg != receiver_name:
                    raise ParseError(f"First parameter of method '{node.name}' must be '{receiver_name}'", node)
                if is_classmethod:
                    if arg.annotation is not None:
                        raise ParseError(
                            f"'cls' cannot be annotated on @classmethod '{node.name}' -- "
                            f"it names the defining class, not a value", arg)
                    continue
                # Emit the self annotation as a TypeRefNode; sema
                # resolves it in `resolve_refs` and
                # `method_expansion.expand_methods` validates the
                # shape + derives flags.
                if arg.annotation is not None:
                    self_annotation = self._parse_type_ref(arg.annotation, type_param_scope)
                continue
            if arg.annotation is None:
                if is_exit_method:
                    # v1.5: __exit__(self, exc_type, exc_val, exc_tb). Positional
                    # convention; unannotated params get synthesized types.
                    # exc_type / exc_tb are always None in v1.5 (no traceback or
                    # type-object machinery); exc_val carries the exception on
                    # the exceptional path, None on normal exit.
                    exit_idx = i - 1 if has_self else i
                    loc = self._loc(arg)
                    if exit_idx == 1:
                        synth = TpyUnionRef(
                            members=(TpyTypeRef("BaseException", (), loc),
                                     TpyTypeRef("None", (), loc)),
                            loc=loc,
                        )
                    else:
                        synth = TpyTypeRef("None", (), loc)
                    params.append((arg.arg, synth))
                    continue
                raise ParseError(f"Parameter '{arg.arg}' must have type annotation", node)
            param_type = self._parse_type_ref(arg.annotation, type_param_scope)
            params.append((arg.arg, param_type))

        # __exit__ must have exactly 3 params (exc_type, exc_val, exc_tb) to
        # match CPython's context manager protocol.
        if node.name == "__exit__" and has_self and n_non_self != 3:
            raise ParseError(
                f"__exit__ must have 3 parameters: "
                f"__exit__(self, exc_type, exc_val, exc_tb)",
                node,
            )

        # Parse *args parameter
        vararg_name = None
        vararg_type = None
        if node.args.vararg is not None:
            va = node.args.vararg
            if overload_form is not None:
                raise ParseError(
                    f"*args is not supported on {_overload_display(overload_form)}s", node)
            if va.annotation is None:
                raise ParseError(
                    f"*{va.arg} must have a type annotation (element type)", node)
            vararg_name = va.arg
            vararg_type = self._parse_type_ref(va.annotation, type_param_scope)

        # Parse keyword-only parameters (after * or *args)
        keyword_only_start = None
        if node.args.kwonlyargs:
            keyword_only_start = len(params)
            for arg in node.args.kwonlyargs:
                if arg.annotation is None:
                    raise ParseError(f"Parameter '{arg.arg}' must have type annotation", node)
                param_type = self._parse_type_ref(arg.annotation, type_param_scope)
                params.append((arg.arg, param_type))

        # **kwargs: Unpack[TypedDict]
        kwarg_name = None
        kwarg_type = None
        if node.args.kwarg is not None:
            kwarg_node = node.args.kwarg
            if kwarg_node.annotation is None:
                raise ParseError("**kwargs must have Unpack[TypedDict] annotation", node)
            kwarg_type = self._parse_unpack_annotation(kwarg_node.annotation, type_param_scope, node)
            kwarg_name = kwarg_node.arg

        # Parse default parameter values (the receiver slot has no params entry)
        defaults = self._parse_param_defaults(node, params, skip_receiver=has_receiver,
                                              type_param_scope=type_param_scope,
                                              kw_defaults=node.args.kw_defaults,
                                              n_kwonly=len(node.args.kwonlyargs))

        # Return type: None means no annotation; sema substitutes VOID.
        # __init__ is kept at None here (no annotation by construction);
        # sema treats it the same way.
        return_type: 'TpyType | TypeRefNode | None' = None
        if node.name != "__init__" and node.returns:
            return_type = self._parse_type_ref(node.returns, type_param_scope)

        if cpp_template is not None:
            if not self._is_stub_body(node.body):
                raise ParseError(
                    f"@cpp_template method '{node.name}' must have `...` body", node)
            err = _validate_cpp_template(
                cpp_template,
                _template_runtime_slots(params, keyword_only_start,
                                        vararg_name, kwarg_name),
                needs_self=has_self and node.name != "__init__")
            if err is not None:
                raise ParseError(err, node)
        self._check_stub_only_kwarg(transient_dec, node, "transient")
        self._check_stub_only_kwarg(checks_signals_dec, node, "checks_signals")
        is_stub_body = self._is_stub_body(node.body)
        is_stub = is_stub_body or cpp_template is not None
        if overload_form is not None:
            body, is_stub = self._overload_variant_body(
                node, overload_form,
                has_native_impl=(method_linkage != FunctionLinkage.DEFAULT
                                 or cpp_template is not None))
        elif is_stub:
            body = []
        else:
            body = self._parse_body(node.body)

        if self._plain_genexpr_count != genexprs_before:
            self._has_header_genexpr = True

        # Detect generator methods (yield in body)
        is_generator = _body_contains_yield(body)
        if is_generator:
            if node.name in ("__init__", "__del__"):
                raise ParseError(f"'{node.name}' cannot be a generator method", node)
            if is_staticmethod or is_classmethod:
                label = "@classmethod" if is_classmethod else "@staticmethod"
                raise ParseError(f"{label} method '{node.name}' cannot be a generator", node)
            _check_no_return_value_in_generator(body, node.name)

        # __next__ methods implicitly get @error_return(StopIteration)
        if node.name == "__next__" and error_return is None:
            error_return = "StopIteration"

        is_async = isinstance(node, ast.AsyncFunctionDef)
        if is_async:
            # Mirror the free async def exclusion rules from _parse_def.
            if is_generator:
                raise ParseError(
                    f"async generators (async def + yield) are not yet supported "
                    f"on async method '{node.name}' of '{class_name}'", node)
            if error_return is not None:
                raise ParseError(
                    f"async def + @error_return is not yet supported on "
                    f"async method '{node.name}' of '{class_name}'", node)
            if method_linkage != FunctionLinkage.DEFAULT:
                display = self._LINKAGE_DISPLAY_NAMES.get(
                    method_linkage, method_linkage.value)
                raise ParseError(
                    f"async def + @{display} is not yet supported on "
                    f"async method '{node.name}' of '{class_name}'", node)
            if is_property_getter or is_property_setter:
                raise ParseError(
                    f"async @property is not yet supported on "
                    f"'{node.name}' of '{class_name}'", node)
            if is_staticmethod or is_classmethod:
                label = "@classmethod" if is_classmethod else "@staticmethod"
                raise ParseError(
                    f"async {label} is not yet supported on "
                    f"'{node.name}' of '{class_name}'", node)

        method = TpyFunction(
            name=node.name,
            params=params,
            return_type=return_type,
            body=body,
            is_method=True,
            is_async=is_async,
            # A classmethod IS structurally static (no receiver param, static
            # emission); is_classmethod only carries the distinction.
            is_staticmethod=is_staticmethod or is_classmethod,
            is_classmethod=is_classmethod,
            is_property_getter=is_property_getter,
            is_property_setter=is_property_setter,
            property_name=property_setter_name,
            is_hotpath=is_hotpath,
            declared_readonly=is_readonly,
            readonly_opt_out=readonly_opt_out,
            is_pure=is_pure,
            is_transient=transient_dec is not None,
            checks_signals=checks_signals_dec is not None,
            has_auto_readonly_decorator=auto_readonly_dec is not None,
            is_override=is_override,
            overload_form=overload_form,
            is_stub=is_stub,
            linkage=method_linkage,
            decorated_linkage=decorated_linkage,
            native_name=native_name,
            native_function=native_function,
            element_access=element_access,
            native_cpp_return_type=native_cpp_return_type,
            cpp_template=cpp_template,
            declared_result=declared_result,
            declared_args=declared_args,
            type_params=method_type_params,
            type_param_kinds=method_type_param_kinds,
            type_param_bounds=method_type_param_bounds,
            defaults=defaults,
            keyword_only_start=keyword_only_start,
            num_posonly_params=self._count_posonly_params(
                node, receiver_name if has_receiver else None),
            vararg_name=vararg_name,
            vararg_type=vararg_type,
            kwarg_name=kwarg_name,
            kwarg_type=kwarg_type,
            error_return=error_return,
            is_generator=is_generator,
            self_annotation=self_annotation,
            send_override=send_override,
            sync_override=sync_override,
            pending_macros=pending_macros,
            loc=self._loc(node)
        )
        return method

    _FUNCTION_LINKAGE_MAP: dict[str, FunctionLinkage] = {
        qnames.NATIVE: FunctionLinkage.NATIVE,
        qnames.EXPORT: FunctionLinkage.EXPORT_C,
    }

    # User-visible decorator names for error messages
    _LINKAGE_DISPLAY_NAMES: dict[FunctionLinkage, str] = {
        FunctionLinkage.NATIVE: "native",
        FunctionLinkage.NATIVE_C: 'native(binding="C")',
        FunctionLinkage.EXPORT_C: "export",
    }

    def _parse_function(self, node: 'ast.FunctionDef | ast.AsyncFunctionDef') -> TpyFunction:
        """Parse a function definition (sync or async).

        async def f() lowers to a state-machine struct conforming to
        Awaitable[T] in PR 3 (codegen). v1 sema rejects async + @error_return,
        async + @noalloc, async + yield (async generators), and user
        __await__ methods -- each as 'not yet supported'."""
        genexprs_before = self._plain_genexpr_count
        is_noalloc = False
        is_hotpath = False
        is_readonly = False
        readonly_opt_out = False
        is_pure = False
        transient_dec: ast.expr | None = None
        checks_signals_dec: ast.expr | None = None
        overload_form: OverloadForm | None = None
        value_ptr_coercion = False
        declared_result: ContractMap | None = None
        binding_name: str | None = None
        error_return: str | None = None
        builtin_decorator_key: str | None = None
        builtin_function_key: str | None = None
        type_param_defaults: dict[str, str] = {}
        linkage = FunctionLinkage.DEFAULT
        exposed_to_host = False
        native_name: str | None = None
        cpp_template: str | None = None
        native_cpp_return_type: str | None = None
        send_override: bool | None = None
        sync_override: bool | None = None
        pending_macros: list[tuple[str, dict[str, Any]]] = []
        for dec in node.decorator_list:
            qname, arg = self._require_decorator(dec, f"function '{node.name}'")
            if qname == qnames.TYPE_PARAM_DEFAULT:
                type_param_defaults = self._parse_type_param_default(dec)
                continue
            pos, kw = self._validate_decorator_args(qname, arg, dec)
            if qname in self._BINDING_DECORATORS:
                binding_name = self._one_binding(
                    binding_name, qname, f"Function '{node.name}'", node)
            if qname == qnames.NOALLOC:
                is_noalloc = True
            elif qname == qnames.HOTPATH:
                is_hotpath = True
            elif qname == qnames.PURE:
                is_pure = True
            elif qname == qnames.READONLY:
                is_readonly, readonly_opt_out = self._parse_readonly_arg(pos, dec)
            elif qname == qnames.AUTO_READONLY:
                raise ParseError("@auto_readonly is only valid on methods, not free functions", dec)
            elif qname == qnames.OVERLOAD:
                overload_form = OverloadForm.OVERLOAD
            elif qname == qnames.DISPATCH:
                overload_form = OverloadForm.DISPATCH
            elif qname == qnames.ERROR_RETURN:
                error_return = pos.name
            elif qname == qnames.VALUE_PTR_COERCION:
                value_ptr_coercion = True
            elif qname in self._SEND_SYNC_DECORATOR_MAP:
                # if_params_* kwargs are a generic-class-only feature; on a
                # function they are rejected by the generic decorator-arg
                # validation above (never reaching this branch).
                send_override, sync_override = self._apply_send_sync_override(
                    qname, send_override, sync_override,
                    f"Function '{node.name}'", node)
            elif qname == qnames.CPP_TEMPLATE:
                cpp_template = pos
                if kw.get("transient"):
                    transient_dec = dec
                if kw.get("checks_signals"):
                    checks_signals_dec = dec
                declared_result = self._parse_contract(
                    qname, kw, dec, method=False)[0]
                self._reject_free_function_method_kwargs(qname, kw, dec)
            elif qname == qnames.BUILTIN_DECORATOR:
                builtin_decorator_key = pos
            elif qname == qnames.BUILTIN_FUNCTION:
                builtin_function_key = pos
            elif qname in self._FUNCTION_LINKAGE_MAP:
                # Inside an ext module, @export means "expose to the
                # host CPython module" (a generated wrapper + PyMethodDef
                # entry), NOT extern "C". The function keeps DEFAULT linkage;
                # the glue is separate. Conflicting forms are loud errors so
                # the context-dependent meaning can never silently miscompile.
                if qname == qnames.EXPORT and self._directives.ext_module:
                    # binding first so @export(binding="C") gets the tailored
                    # message when the decorator schema is available; a
                    # kwargs-marker tuple (schema absent) still rejects below.
                    if kw.get("binding"):
                        raise ParseError(
                            'inside an ext module, @export exposes to '
                            'CPython; remove binding="C"', dec)
                    if (isinstance(pos, str) and pos) or isinstance(pos, tuple):
                        raise ParseError(
                            'inside an ext module, @export must be bare '
                            '(it exposes the function to CPython and takes no '
                            'arguments)', dec)
                    exposed_to_host = True
                    continue
                new_linkage = self._FUNCTION_LINKAGE_MAP[qname]
                if kw.get("function"):
                    dec_name = self._decorator_local_name(dec)
                    raise ParseError(f"@{dec_name}(function=...) is only valid on methods, not free functions", dec)
                # binding="C" overrides linkage to C variant
                binding = kw.get("binding", "")
                if binding == "C":
                    if new_linkage == FunctionLinkage.NATIVE:
                        new_linkage = FunctionLinkage.NATIVE_C
                elif binding and binding != "":
                    raise ParseError(
                        f"@{bare_name(qname)}(binding=...) only supports binding=\"C\"", dec)
                # @export requires binding="C"
                if qname == qnames.EXPORT and binding != "C":
                    raise ParseError(
                        f"@export requires binding=\"C\"", dec)
                linkage = new_linkage
                if isinstance(pos, tuple):
                    raise ParseError(
                        f"@{bare_name(qname)}() decorator kwargs not parsed "
                        f"(schema unavailable -- ensure _bootstrap._extern is imported "
                        f"before modules that use decorator kwargs)", dec)
                native_name = pos
                alias = self._native_template_alias(qname, pos, kw, dec)
                if alias is not None:
                    cpp_template, native_name = alias, None
                self._reject_type_fact_kwargs(qname, kw, dec)
                declared_result = self._parse_contract(
                    qname, kw, dec, method=False)[0]
                self._reject_free_function_method_kwargs(qname, kw, dec)
                if kw.get("transient"):
                    transient_dec = dec
                if kw.get("checks_signals"):
                    checks_signals_dec = dec
                cpp_rt = kw.get("cpp_return_type")
                if isinstance(cpp_rt, _NameArg):
                    native_cpp_return_type = cpp_rt.name
                elif cpp_rt is not None:
                    raise ParseError(
                        f"@{bare_name(qname)}(cpp_return_type=...) requires a type name", dec)
            else:
                # Resolved name that is not a builtin function decorator --
                # treat as a @function_macro (sema resolves against the macro
                # registry and errors if unregistered). Mirrors the class path.
                macro_kwargs = self._extract_decorator_kwargs(dec, arg, node.name)
                pending_macros.append((qname, macro_kwargs))

        # Extract type parameters from Python 3.12+ syntax: def foo[T, U]():
        # Bounds: def foo[T: Comparable](): (protocol bound)
        # INT params: def foo[T, N: int](): (integer type parameter, e.g. for Array[T, N])
        type_params, type_param_kinds, type_param_bounds = self._parse_type_params(
            node, f"Function '{node.name}'")

        # Set scope for parsing parameter and return types. An enclosing
        # def's or class's type params stay in scope, as the resolver reads
        # them (`resolve_refs`), so they shadow an import of the same name.
        old_scope = self._type_param_scope
        type_param_scope = {
            **(old_scope or {}),
            **{tp: kind for tp, kind in zip(type_params, type_param_kinds)},
        } or None
        self._type_param_scope = type_param_scope

        params = []
        if builtin_function_key is not None:
            # @builtin_function stubs: params are illustrative only,
            # type annotations not required (sema handles everything)
            for arg in _positional_ast_args(node):
                # @builtin_function params are illustrative stubs; sema
                # handles the real types specially.  Missing annotations
                # emit a `TpyTypeRef("None")` placeholder that the
                # resolver maps to VOID.
                param_type: 'TpyType | TypeRefNode' = (
                    self._parse_type_ref(arg.annotation, type_param_scope)
                    if arg.annotation
                    else TpyTypeRef(name="None", loc=self._loc(arg))
                )
                params.append((arg.arg, param_type))
        else:
            for arg in _positional_ast_args(node):
                if arg.annotation is None:
                    raise ParseError(f"Parameter '{arg.arg}' must have type annotation", node)
                param_type = self._parse_type_ref(arg.annotation, type_param_scope)
                params.append((arg.arg, param_type))

        # Parse *args parameter
        vararg_name = None
        vararg_type = None
        if node.args.vararg is not None:
            va = node.args.vararg
            if builtin_function_key is None:
                if overload_form is not None:
                    raise ParseError(
                        f"*args is not supported on {_overload_display(overload_form)}s", node)
                if va.annotation is None:
                    raise ParseError(
                        f"*{va.arg} must have a type annotation (element type)", node)
                vararg_name = va.arg
                vararg_type = self._parse_type_ref(va.annotation, type_param_scope)

        # Parse keyword-only parameters (after * or *args)
        keyword_only_start = None
        if node.args.kwonlyargs:
            keyword_only_start = len(params)
            for arg in node.args.kwonlyargs:
                if arg.annotation is None:
                    raise ParseError(f"Parameter '{arg.arg}' must have type annotation", node)
                param_type = self._parse_type_ref(arg.annotation, type_param_scope)
                params.append((arg.arg, param_type))
        elif vararg_name is None and node.args.vararg is not None:
            # bare * separator with no kwonlyargs -- unusual but valid Python
            pass
        # If there's a bare * (no vararg name but kwonlyargs exist), keyword_only_start is set above.
        # If there's *args, kwonlyargs after it are also keyword-only (set above).

        # **kwargs: Unpack[TypedDict]
        kwarg_name = None
        kwarg_type = None
        if node.args.kwarg is not None and builtin_function_key is None:
            kwarg_node = node.args.kwarg
            if kwarg_node.annotation is None:
                raise ParseError("**kwargs must have Unpack[TypedDict] annotation", node)
            kwarg_type = self._parse_unpack_annotation(kwarg_node.annotation, type_param_scope, node)
            kwarg_name = kwarg_node.arg

        # Parse default parameter values
        defaults = self._parse_param_defaults(node, params, skip_receiver=False,
                                              type_param_scope=type_param_scope,
                                              kw_defaults=node.args.kw_defaults,
                                              n_kwonly=len(node.args.kwonlyargs))

        # None means no annotation; sema substitutes VOID.
        return_type: 'TpyType | TypeRefNode | None' = None
        if node.returns:
            return_type = self._parse_type_ref(node.returns, type_param_scope)

        # Validate body vs linkage
        self._check_stub_only_kwarg(transient_dec, node, "transient")
        self._check_stub_only_kwarg(checks_signals_dec, node, "checks_signals")
        is_stub_body = self._is_stub_body(node.body)
        is_stub = False
        decorated_linkage = linkage
        linkage = binding_linkage(linkage, RecordLinkage.DEFAULT, cpp_template)

        if cpp_template is not None:
            if not is_stub_body:
                raise ParseError(
                    f"@cpp_template function '{node.name}' must have `...` body", node)
            err = _validate_cpp_template(
                cpp_template,
                _template_runtime_slots(params, keyword_only_start,
                                        vararg_name, kwarg_name),
                needs_self=False)
            if err is not None:
                raise ParseError(err, node)

        if overload_form is not None:
            body, is_stub = self._overload_variant_body(
                node, overload_form,
                has_native_impl=(linkage != FunctionLinkage.DEFAULT
                                 or cpp_template is not None))
        elif builtin_decorator_key is not None:
            if not self._is_stub_body(node.body):
                raise ParseError(
                    f"@builtin_decorator function '{node.name}' must have `...` body", node)
            is_stub = True
            body = []
        elif builtin_function_key is not None:
            is_stub = True
            body = []
        elif cpp_template is not None:
            is_stub = True
            body = []
        elif linkage in (FunctionLinkage.NATIVE, FunctionLinkage.NATIVE_C):
            if not (self._is_stub_body(node.body)):
                display = self._LINKAGE_DISPLAY_NAMES.get(linkage, linkage.value)
                raise ParseError(
                    f"@{display} function '{node.name}' must have `...` body (it declares an external symbol)",
                    node)
            is_stub = True
            body = []
        elif linkage == FunctionLinkage.EXPORT_C:
            if is_stub_body:
                raise ParseError(
                    f"@export function '{node.name}' must have a body (it exports a TPy function)",
                    node)
            body = self._parse_body(node.body)
        else:
            body = self._parse_body(node.body)

        # Restore the scope
        self._type_param_scope = old_scope

        is_generator = _body_contains_yield(body)
        if (self._plain_genexpr_count != genexprs_before
                and (is_generator or isinstance(node, ast.AsyncFunctionDef))):
            self._has_header_genexpr = True
        if is_generator:
            # Validate: no 'return value' inside generator
            _check_no_return_value_in_generator(body, node.name)

        is_async = isinstance(node, ast.AsyncFunctionDef)
        if is_async:
            # v1 exclusion rules: each is "not yet supported", not "forbidden
            # forever". The async-generator case (yield in async def) and
            # @error_return / @noalloc combinations are deferred to v3+ per
            # docs/ASYNC_DESIGN.md ("Mutually exclusive with @error_return /
            # @noalloc / yield in v1").
            if is_generator:
                raise ParseError(
                    f"async generators (async def + yield) are not yet supported "
                    f"on async function '{node.name}'", node)
            if error_return is not None:
                raise ParseError(
                    f"async def + @error_return is not yet supported on '{node.name}'",
                    node)
            if is_noalloc:
                raise ParseError(
                    f"async def + @noalloc is not yet supported on '{node.name}'",
                    node)
            if linkage != FunctionLinkage.DEFAULT:
                display = self._LINKAGE_DISPLAY_NAMES.get(linkage, linkage.value)
                raise ParseError(
                    f"async def + @{display} is not yet supported on '{node.name}'",
                    node)

        return TpyFunction(
            name=node.name,
            params=params,
            return_type=return_type,
            body=body,
            is_noalloc=is_noalloc,
            is_hotpath=is_hotpath,
            declared_readonly=is_readonly,
            readonly_opt_out=readonly_opt_out,
            is_pure=is_pure,
            is_transient=transient_dec is not None,
            checks_signals=checks_signals_dec is not None,
            overload_form=overload_form,
            linkage=linkage,
            decorated_linkage=decorated_linkage,
            exposed_to_host=exposed_to_host,
            native_name=native_name,
            native_cpp_return_type=native_cpp_return_type,
            cpp_template=cpp_template,
            is_stub=is_stub,
            value_ptr_coercion=value_ptr_coercion,
            declared_result=declared_result,
            type_params=type_params,
            type_param_kinds=type_param_kinds,
            type_param_bounds=type_param_bounds,
            type_param_defaults=type_param_defaults,
            defaults=defaults,
            keyword_only_start=keyword_only_start,
            num_posonly_params=self._count_posonly_params(node, None),
            vararg_name=vararg_name,
            vararg_type=vararg_type,
            kwarg_name=kwarg_name,
            kwarg_type=kwarg_type,
            error_return=error_return,
            builtin_decorator_key=builtin_decorator_key,
            builtin_function_key=builtin_function_key,
            is_generator=is_generator,
            is_async=is_async,
            send_override=send_override,
            sync_override=sync_override,
            pending_macros=pending_macros,
            loc=self._loc(node)
        )

    def _overload_variant_body(
        self, node: ast.FunctionDef | ast.AsyncFunctionDef, form: OverloadForm,
        has_native_impl: bool,
    ) -> tuple[list[TpyStmt], bool]:
        """Body and is_stub of an @overload stub or @dispatch variant.

        The two decorators differ exactly here: a @overload stub declares a
        signature for the trailing implementation, so it is bodyless and
        never a native binding; a @dispatch variant is its own
        implementation, so it carries a body or a native binding.
        """
        bodyless = self._is_stub_body(node.body) or self._is_pass_body(node.body)
        if form is OverloadForm.OVERLOAD:
            if has_native_impl:
                raise ParseError(
                    f"@overload '{node.name}' cannot also be @native or "
                    f"@cpp_template: a @overload stub declares one signature of "
                    f"the trailing implementation; use @dispatch for a variant "
                    f"that is its own implementation", node)
            if not bodyless:
                raise ParseError(
                    f"@overload '{node.name}' has a body: a @overload stub "
                    f"declares one signature of the trailing implementation; "
                    f"use @dispatch for a variant that is its own implementation",
                    node)
            return [], True
        if bodyless and not has_native_impl:
            raise ParseError(
                f"@dispatch '{node.name}' has no body: a @dispatch variant is "
                f"its own implementation (a body, @native or @cpp_template); "
                f"use @overload stubs with a trailing implementation instead",
                node)
        return ([] if bodyless else self._parse_body(node.body)), bodyless

    def _check_stub_only_kwarg(self, dec: ast.expr | None,
                               node: ast.FunctionDef | ast.AsyncFunctionDef,
                               kwarg: str) -> None:
        """`transient=True` / `checks_signals=True` declare what a bound C++
        symbol does; a TPy body is the compiler's to analyze, so the promise
        would only shadow it. A @native method (or @dispatch variant) may
        still carry a body."""
        if dec is None or self._is_stub_body(node.body):
            return
        name = self._decorator_local_name(dec) or "native"
        raise ParseError(
            f"@{name}({kwarg}=True) is only valid on a stub: it declares "
            f"what the bound C++ does, and '{node.name}' has a TPy body", dec)

    def _is_stub_body(self, body: list[ast.stmt]) -> bool:
        """Check if a function body is a stub (only `...`).

        Only Ellipsis marks a declaration-only stub. `pass` is a valid
        no-op body that should still generate a definition.
        """
        if len(body) == 1:
            stmt = body[0]
            if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) and stmt.value.value is ...:
                return True
        return False

    @staticmethod
    def _is_pass_body(body: list[ast.stmt]) -> bool:
        """Check if a function body is only `pass`."""
        return len(body) == 1 and isinstance(body[0], ast.Pass)

    def _parse_type_annotation(self, node: ast.expr, type_param_scope: dict[str, TypeParamKind] | None = None) -> TpyType:
        """Parse a type annotation to a TpyType.

        Thin wrapper around the walker + resolver composition; kept for
        the parse-time sites that need a resolved type immediately
        (type-parameter bounds, FragmentParser).
        """
        if type_param_scope is None:
            type_param_scope = self._type_param_scope
        ref = self._parse_type_ref(node, type_param_scope)
        return self._resolve_type_ref_impl(ref, type_param_scope)

    # ------------------------------------------------------------------
    # Type-reference walker
    #
    # `_parse_type_ref` mirrors `_parse_type_annotation`'s structural walk
    # but returns a TypeRefNode instead of a TpyType. It resolves names
    # only enough to disambiguate structural wrappers (Ptr/Own/Optional/
    # Callable/Fn/Literal/tuple/...) from user generics; leaf names
    # (primitives, user records, enums, protocols, type parameters) stay
    # raw in `TpyTypeRef.name` and are resolved by a later resolver pass.
    #
    # Validation errors that require resolved types (e.g. "Unknown type",
    # "Qualified name with missing module import", Own-in-union, readonly
    # normalization) are deliberately not raised here -- they belong in
    # the resolver.  Only errors provable from syntax alone (malformed
    # Callable/Fn/Literal shape) are raised at this layer.
    # ------------------------------------------------------------------

    def _parse_type_ref(
        self, node: ast.expr,
        type_param_scope: dict[str, TypeParamKind] | None = None,
    ) -> ResolverInputNode:
        """Walk an ast.expr for a type annotation and produce a ResolverInputNode
        (one of the four walker outputs: TpyTypeRef, TpyUnionRef,
        TpyCallableRef, TpyLiteralRef). TpyInferFromDefaultRef is emitted
        only at a single field-declaration site, never by this walker."""
        if type_param_scope is None:
            type_param_scope = self._type_param_scope
        loc = self._loc(node)

        if isinstance(node, ast.Name):
            name = node.id
            # Eager nested-scope substitution so refs emitted inside a class
            # body survive to sema-time resolution -- _nested_type_scope is
            # parse-time-only state, empty by the time sema runs. E.g.
            # referencing `Kind` inside `class Message: class Kind: ...`
            # emits TpyTypeRef("Message.Kind", ...) directly.
            if name in self._nested_type_scope:
                return TpyTypeRef(self._nested_type_scope[name], (), loc)
            # A type parameter shadows an imported name (`Final as T`), and
            # so does a class-body binding above a field.
            if ((not type_param_scope or name not in type_param_scope)
                    and name not in self._class_bound_names):
                bare = _bare_class_constant_ref(
                    self._resolve_type_name(name), loc)
                if bare is not None:
                    return bare
            return TpyTypeRef(name, (), loc)

        if isinstance(node, ast.Subscript):
            return self._parse_subscript_type_ref(node, type_param_scope, loc)

        if isinstance(node, ast.Attribute):
            bare = _bare_class_constant_ref(
                self._resolve_qualified_type_name(node), loc)
            if bare is not None:
                return bare
            dotted = self._dotted_type_ref_name(node)
            if dotted is not None:
                return TpyTypeRef(dotted, (), loc)
            raise _UnparsedAnnotation(node)

        if isinstance(node, ast.Constant) and node.value is None:
            return TpyTypeRef("None", (), loc)

        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            # PEP 484 forward-ref strings (`-> "ClassName"`) and every
            # annotation under `from __future__ import annotations` arrive
            # as string Constants. Inner nodes from the re-parse inherit
            # the outer Constant's location so diagnostics point at the
            # annotation site instead of line 1 col 0 of the standalone
            # parse. (ast.fix_missing_locations only fills missing values;
            # the re-parsed nodes already have lineno=1, so we overwrite.)
            src = node.value
            try:
                inner = ast.parse(src, mode='eval').body
            except SyntaxError as exc:
                raise ParseError(
                    f"Cannot parse string type annotation {src!r}: {exc.msg}",
                    node,
                )
            for child in ast.walk(inner):
                if hasattr(child, 'lineno'):
                    child.lineno = node.lineno
                    child.col_offset = node.col_offset
                    child.end_lineno = node.end_lineno
                    child.end_col_offset = node.end_col_offset
            return quoted_ref(self._parse_type_ref(inner, type_param_scope))

        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
            arms = _collect_bitor_arms(node)
            members = tuple(self._parse_type_ref(arm, type_param_scope) for arm in arms)
            return TpyUnionRef(members, loc)

        raise _UnparsedAnnotation(node)

    def _dotted_type_ref_name(self, node: ast.Attribute) -> str | None:
        """The dotted spelling of an attribute-chain annotation, or None when
        its root is not a name. A root naming a type nested in the enclosing
        class (`Inner.Deep` inside `Outer`) is spelled from the module level,
        as a bare nested name is (`_parse_type_ref`)."""
        parts: list[str] = []
        cur: ast.expr = node
        while isinstance(cur, ast.Attribute):
            parts.append(cur.attr)
            cur = cur.value
        if not isinstance(cur, ast.Name):
            return None
        parts.append(self._nested_type_scope.get(cur.id, cur.id))
        parts.reverse()
        return ".".join(parts)

    def _parse_subscript_type_ref(
        self, node: ast.Subscript,
        type_param_scope: dict[str, TypeParamKind] | None,
        loc: SourceLocation | None,
    ) -> ResolverInputNode:
        """Handle ast.Subscript: disambiguate structural wrappers from generics."""
        if isinstance(node.value, ast.Name):
            resolved = self._resolve_type_name(node.value.id)
            raw_name: str | None = node.value.id
        elif isinstance(node.value, ast.Attribute):
            resolved = self._resolve_qualified_type_name(node.value)
            raw_name = self._dotted_type_ref_name(node.value)
        else:
            raise _UnparsedAnnotation(node)

        # Canonical structural-wrapper names use a `:` separator so they
        # cannot collide with any Python identifier-based name (including
        # raw dotted user source like "typing.Optional" written without
        # `import typing`). The walker emits the canonical form only when
        # the name actually resolved to the expected module+name pair;
        # unresolved names fall through to the generic path with the raw
        # source form, and the resolver's unresolved-name errors fire.
        if resolved:
            module, original = resolved
            if module == "tpy":
                if original in ("Ptr", "Own", "readonly", "auto_readonly",
                                "auto_own", "Send", "Sync", "unsafe_interior_mutable"):
                    inner_ref = self._parse_type_ref(node.slice, type_param_scope)
                    return TpyTypeRef(f"tpy:{original}", (inner_ref,), loc)
                if original == "Fn":
                    return self._parse_callable_type_ref(node, "Fn", type_param_scope, loc)
            elif module == "builtins":
                if original == "tuple":
                    slices = _extract_subscript_slices(node)
                    elem_refs = tuple(
                        self._parse_type_ref(s, type_param_scope) for s in slices
                    )
                    return TpyTypeRef("builtins:tuple", elem_refs, loc)
            elif module == "typing":
                if original == "Optional":
                    inner_ref = self._parse_type_ref(node.slice, type_param_scope)
                    return TpyTypeRef("typing:Optional", (inner_ref,), loc)
                if original == "Final":
                    inner_ref = self._parse_type_ref(node.slice, type_param_scope)
                    return TpyTypeRef("typing:Final", (inner_ref,), loc)
                if original == "ClassVar":
                    inner_ref = self._parse_type_ref(node.slice, type_param_scope)
                    return TpyTypeRef("typing:ClassVar", (inner_ref,), loc)
                if original == "Callable":
                    return self._parse_callable_type_ref(node, "Callable", type_param_scope, loc)
                if original == "Literal":
                    return self._parse_literal_type_ref(node, loc)

        # Not a structural wrapper: generic nominal reference. Resolver handles
        # the nominal lookup. Keep the raw source name; if the container was
        # import-resolved we still emit the source form (not the resolved
        # canonical one) to keep this pass syntactic.
        name = raw_name if raw_name is not None else (resolved[1] if resolved else None)
        if name is None:
            raise _UnparsedAnnotation(node)

        slices = _extract_subscript_slices(node)
        arg_refs: list[ResolverInputNode | int] = []
        for s in slices:
            if (isinstance(s, ast.Constant) and isinstance(s.value, int)
                    and not isinstance(s.value, bool)):
                arg_refs.append(s.value)
            else:
                arg_refs.append(self._parse_type_ref(s, type_param_scope))
        return TpyTypeRef(name, tuple(arg_refs), loc)

    def _parse_callable_type_ref(
        self, node: ast.Subscript, kind: str,
        type_param_scope: dict[str, TypeParamKind] | None,
        loc: SourceLocation | None,
    ) -> TpyCallableRef:
        slices = _extract_subscript_slices(node)
        if len(slices) != 2:
            raise ParseError(
                f"{kind} requires exactly 2 arguments: {kind}[[ParamTypes...], ReturnType]",
                node,
            )
        param_list_node, return_node = slices
        if not isinstance(param_list_node, ast.List):
            raise ParseError(
                f"{kind} parameter types must be a list: {kind}[[int32, str], bool]",
                node,
            )
        params = tuple(
            self._parse_type_ref(p, type_param_scope) for p in param_list_node.elts
        )
        return_type = self._parse_type_ref(return_node, type_param_scope)
        return TpyCallableRef(kind=kind, params=params, return_type=return_type, loc=loc)

    def _parse_literal_type_ref(
        self, node: ast.Subscript, loc: SourceLocation | None,
    ) -> TpyLiteralRef:
        slices = _extract_subscript_slices(node)
        if not slices:
            raise ParseError("Literal requires at least one argument", node)
        values: list[LiteralValue] = []
        tag: LiteralTag | None = None
        for s in slices:
            if isinstance(s, ast.Constant) and isinstance(s.value, str):
                if tag is not None and tag is not LiteralTag.STR:
                    raise ParseError("Literal cannot mix value types", node)
                tag = LiteralTag.STR
                values.append(LiteralValue(LiteralTag.STR, s.value))
            elif isinstance(s, ast.Constant) and isinstance(s.value, bool):
                if tag is not None and tag is not LiteralTag.BOOL:
                    raise ParseError("Literal cannot mix value types", node)
                tag = LiteralTag.BOOL
                values.append(LiteralValue(LiteralTag.BOOL, s.value))
            elif isinstance(s, ast.Constant) and isinstance(s.value, int):
                if tag is not None and tag is not LiteralTag.INT:
                    raise ParseError("Literal cannot mix value types", node)
                tag = LiteralTag.INT
                values.append(LiteralValue(LiteralTag.INT, s.value))
            elif (isinstance(s, ast.UnaryOp) and isinstance(s.op, ast.USub)
                  and isinstance(s.operand, ast.Constant)
                  and isinstance(s.operand.value, int)
                  and not isinstance(s.operand.value, bool)):
                if tag is not None and tag is not LiteralTag.INT:
                    raise ParseError("Literal cannot mix value types", node)
                tag = LiteralTag.INT
                values.append(LiteralValue(LiteralTag.INT, -s.operand.value))
            else:
                raise ParseError(
                    "Literal supports string, int, and bool arguments", node)
        return TpyLiteralRef(values=tuple(values), loc=loc)

    def _resolve_type_ref_impl(
        self, ref: ResolverInputNode,
        type_param_scope: dict[str, TypeParamKind] | None = None,
        *, is_type_arg: bool = False,
    ) -> TpyType:
        """Thin delegate to `TypeResolver.resolve`.  Retained for the
        walker-vs-resolver equivalence tests and for macro-fragment
        self-annotation resolution, both of which need a TpyType in
        hand synchronously.

        `is_type_arg` see `TypeResolver.resolve`; pass True at value-
        bearing slots (params, vararg, self_annotation, fields, ...)
        so bare `None` lowers to NoneType. The function-return slot
        keeps the default `False` so `-> None` stays VoidType.
        """
        return self._resolver.resolve(ref, type_param_scope, is_type_arg=is_type_arg)

    def _finalize_function_refs(
        self, func: 'TpyFunction',
        outer_scope: dict[str, TypeParamKind] | None = None,
    ) -> None:
        """Resolve TypeRefNodes in a TpyFunction's params / return_type /
        vararg_type / kwarg_type in place, using the current parser state.

        `outer_scope` is the enclosing type-param scope at the call site
        (e.g. a nested def's enclosing function scope). The function's own
        `type_params` are merged on top before resolution, so a method's
        or nested def's own generic params resolve to TypeParamRef
        correctly. Pass this explicitly rather than relying on
        `self._type_param_scope` being in the right state -- callers
        typically invoke this after `_parse_function` has already
        restored the enclosing scope on the parser instance.

        Used by non-top-level callers of `_parse_function` (macro fragment
        parsing and its nested defs, @builtin_decorator stubs) that need
        TpyType immediately, without waiting for the post-parse
        `resolve_refs` pass. Top-level functions leave refs in place for
        that pass to resolve.
        """
        scope: dict[str, TypeParamKind] = dict(outer_scope or {})
        if func.type_params:
            kinds = func.type_param_kinds or []
            for i, name in enumerate(func.type_params):
                scope[name] = kinds[i] if i < len(kinds) else TypeParamKind.TYPE
        resolve_scope = scope or None

        ref_types = (TpyTypeRef, TpyUnionRef, TpyCallableRef, TpyLiteralRef)
        new_params: list = []
        for name, t in func.params:
            if isinstance(t, ref_types):
                t = self._resolve_type_ref_impl(t, resolve_scope, is_type_arg=True)
            new_params.append((name, t))
        func.params = new_params
        if func.return_type is None:
            # "No annotation" sentinel -- route through the resolver as
            # `TpyTypeRef("None")` so the same VOID singleton is
            # substituted without a direct typesys import.  The deferred
            # (sema-side) branch lives in
            # `resolve_refs._resolve_return_slot`; both paths converge
            # on VOID.
            func.return_type = self._resolve_type_ref_impl(
                TpyTypeRef(name="None"), resolve_scope)
        elif isinstance(func.return_type, ref_types):
            func.return_type = self._resolve_type_ref_impl(
                func.return_type, resolve_scope)
        if isinstance(func.vararg_type, ref_types):
            func.vararg_type = self._resolve_type_ref_impl(
                func.vararg_type, resolve_scope, is_type_arg=True)
        if isinstance(func.kwarg_type, ref_types):
            func.kwarg_type = self._resolve_type_ref_impl(
                func.kwarg_type, resolve_scope, is_type_arg=True)

    def _parse_type_args_from_subscript(self, node: ast.Subscript) -> 'tuple[TpyType | TypeRefNode | None, ...]':
        """Extract type arguments from a subscript for generic function calls like first[int32](x).

        Raises ParseError if any element is structurally not a valid
        type (e.g. integer literal at a type-args site).  Name-resolution
        errors do not fire at parse time; elements emit as TypeRefNode
        and sema resolves in the pre-pass body walker.
        """
        slices = _extract_subscript_slices(node)

        # Parse each type argument - raise error if any is structurally invalid.
        type_args: 'list[TpyType | TypeRefNode | None]' = []
        for s in slices:
            # _ wildcard: infer this type argument
            if isinstance(s, ast.Name) and s.id == '_':
                type_args.append(None)
                continue
            # Integer constants are not valid type arguments
            if isinstance(s, ast.Constant) and isinstance(s.value, int):
                raise ParseError(f"Integer '{s.value}' is not a valid type argument", s)
            try:
                type_args.append(self._parse_type_ref(s))
            except _UnparsedAnnotation:
                raise ParseError(
                    f"type argument '{ast.unparse(s)}' is not a type; type "
                    f"arguments must be static types", s) from None
        return tuple(type_args)

    def _parse_comprehension_generators(
            self, node: ast.ListComp | ast.SetComp | ast.DictComp | ast.GeneratorExp
    ) -> list[TpyComprehensionGenerator]:
        """Parse every `for` clause of a comprehension, outermost first."""
        if any(gen.is_async for gen in node.generators):
            raise ParseError("Async comprehensions not yet supported", node)
        return [self._parse_comprehension_generator(gen) for gen in node.generators]

    def _fresh_for_unpack_holder(self) -> str:
        """A module-unique name for the synthetic local a tuple-unpacking
        `for` (statement or comprehension clause) binds the whole element
        to."""
        name = f"__for_tup_{self._for_unpack_counter}"
        self._for_unpack_counter += 1
        return name

    def _parse_comprehension_generator(self, gen: ast.comprehension) -> TpyComprehensionGenerator:
        """Parse a single comprehension generator clause."""
        iterable = self._parse_expr(gen.iter)
        conditions = [self._parse_expr(c) for c in gen.ifs]
        if isinstance(gen.target, ast.Name):
            return TpyComprehensionGenerator(
                var=gen.target.id, iterable=iterable,
                conditions=conditions, unpack_vars=None)
        elif isinstance(gen.target, ast.Tuple):
            for elt in gen.target.elts:
                if not isinstance(elt, ast.Name):
                    raise ParseError(
                        "Comprehension unpacking targets must be simple variables", gen.target)
            unpack_vars: list[str | None] = [
                None if elt.id == "_" else elt.id  # type: ignore[union-attr]
                for elt in gen.target.elts
            ]
            # The whole-element holder is a synthetic local the for
            # statement's unpack holder names too: a fixed spelling would
            # hide a user name the element or an inner clause reads.
            return TpyComprehensionGenerator(
                var=self._fresh_for_unpack_holder(), iterable=iterable,
                conditions=conditions, unpack_vars=unpack_vars)
        else:
            raise ParseError("Unsupported comprehension target", gen.target)

    def _try_parse_type_args(self, node: ast.Subscript) -> 'tuple[tuple[TpyType | TypeRefNode | None, ...], str | None]':
        """Try to parse type args from a subscript, capturing parse errors.

        Returns (type_args, parse_error).  On success parse_error is
        None.  On failure type_args is empty and parse_error holds the
        message.  Elements may be TypeRefNode pre-sema.
        """
        try:
            return self._parse_type_args_from_subscript(node), None
        except ParseError as e:
            return (), e.message

    def _maybe_desugar_tuple_literal_unpack(
            self, targets: list[str | None], value: ast.expr,
            loc: 'SourceLocation | None') -> 'list[TpyStmt] | None':
        """Desugar a flat tuple-literal unpack `a, b = (e0, e1)` into per-element
        single-assigns, or return None to keep the TpyTupleUnpack path.

        A reference element of a value-tuple unpack is COPIED, not aliased --
        a silent divergence from CPython (which aliases). Single-assigns reuse
        the borrow/const/move machinery that aliases reference elements
        correctly.

        Two lowerings. When the RHS is all simple, non-self-referential
        elements (bare names / literals), bind directly (`a = e0; b = e1`):
        such elements cannot raise/suspend and no target is read by the RHS,
        so left-to-right bind matches Python -- and a single-assign of a
        reference name still aliases. Otherwise (a target is read by the RHS
        as in a swap `a, b = (b, a)`, or an element can raise/await/yield
        mid-unpack -- a subscript raises a catchable IndexError, a call can
        raise) evaluate every element into a hidden temp FIRST, then bind the
        targets, preserving "evaluate the whole RHS before binding any target"
        (a later raise leaves earlier visible targets unbound) and making
        swaps correct without a special case. `_` targets are evaluated for
        side effects and dropped.

        Applies at both function-body and module top level: a module-level
        single-assign already aliases reference names and subscripts, so the
        same per-element lowering fixes the global-unpack reference-copy at
        top level too. Class-body tuple targets never reach here (rejected as
        "Invalid field declaration" before _parse_stmt). An arity-mismatched
        RHS keeps TpyTupleUnpack so sema emits the arity error; nested-target
        and starred forms are already rejected earlier (parse errors), so they
        never reach the desugar. The sema copy warning still guards the
        macro-built TpyTupleUnpack path (macro_api.tuple_unpack bypasses this).
        """
        if not isinstance(value, ast.Tuple):
            return None
        elts = value.elts
        if len(elts) != len(targets):
            return None
        if any(isinstance(e, ast.Starred) for e in elts):
            return None

        # Direct bind is sound only when no element can raise/suspend after an
        # earlier target binds (bare name / literal) and no target is read by
        # the RHS (a swap/self-reference needs the all-then-bind temp form).
        target_names = {t for t in targets if t is not None}
        simple = all(isinstance(e, (ast.Name, ast.Constant)) for e in elts)
        reads_target = any(
            isinstance(node, ast.Name) and node.id in target_names
            for e in elts for node in ast.walk(e))
        result: list[TpyStmt] = []
        if simple and not reads_target:
            for target, elt in zip(targets, elts):
                elt_expr = self._parse_expr(elt)
                if target is None:
                    result.append(TpyExprStmt(elt_expr, loc=loc))
                else:
                    result.append(TpyVarDecl(target, None, elt_expr, loc=loc))
        else:
            n = self._tuple_unpack_counter
            self._tuple_unpack_counter += 1
            evals: list[TpyStmt] = []
            binds: list[TpyStmt] = []
            for i, (target, elt) in enumerate(zip(targets, elts)):
                elt_expr = self._parse_expr(elt)
                if target is None:
                    evals.append(TpyExprStmt(elt_expr, loc=loc))
                    continue
                temp = f"__unpack_{n}_{i}"
                # The temp is live only between eval and bind; keep it a local
                # of the enclosing body (incl. module __tpy_init), never a global.
                evals.append(TpyVarDecl(temp, None, elt_expr, loc=loc,
                                        module_init_local=True))
                binds.append(TpyVarDecl(target, None, TpyName(temp, loc=loc),
                                        loc=loc, unpack_target=True))
            for bind in binds:
                assert isinstance(bind, TpyVarDecl)
                stamp_stands_for(evals, bind.name, bind.init)
            result = evals + binds
        # Every statement keeps the unpack's loc so sema records each target's
        # declared type and diagnostics point at the source line.
        return result

    def _parse_body(self, nodes: list[ast.stmt]) -> list[TpyStmt]:
        """Parse a list of statements, flattening any multi-statement expansions."""
        result: list[TpyStmt] = []
        for node in nodes:
            stmt = self._parse_stmt(node)
            if isinstance(stmt, list):
                result.extend(stmt)
            else:
                result.append(stmt)
        return result

    def _parse_stmt(self, node: ast.stmt) -> 'TpyStmt | list[TpyStmt]':
        """Parse a statement."""
        loc = self._loc(node)

        if isinstance(node, ast.AnnAssign):
            # Annotated assignment: x: T = expr
            if not isinstance(node.target, ast.Name):
                raise ParseError("Invalid assignment target", node)
            # Emit a TypeRefNode; sema's `_analyze_var_decl` resolves
            # it via `TypeOperations.resolve_type_ref` and writes the
            # resolved type back into stmt.type, so downstream code
            # sees TpyType.
            var_type_ref = self._parse_type_ref(node.annotation)
            init_expr = self._parse_expr(node.value) if node.value else None
            return TpyVarDecl(node.target.id, var_type_ref, init_expr, loc=loc)

        elif isinstance(node, ast.Assign):
            # Simple assignment: x = expr or x.field = expr
            if len(node.targets) > 1:
                return self._parse_multi_assign(node, loc)
            if isinstance(node.targets[0], ast.Tuple):
                elts = node.targets[0].elts
                if not elts:
                    raise ParseError("Empty tuple unpacking", node)
                targets: list[str | None] = []
                for elt in elts:
                    if not isinstance(elt, ast.Name):
                        raise ParseError(
                            "Tuple unpacking targets must be simple variable names", node)
                    targets.append(None if elt.id == "_" else elt.id)
                desugared = self._maybe_desugar_tuple_literal_unpack(targets, node.value, loc)
                if desugared is not None:
                    return desugared
                value = self._parse_expr(node.value)
                return TpyTupleUnpack(targets=targets, value=value, loc=loc)
            target = self._parse_expr(node.targets[0])
            value = self._parse_expr(node.value)
            # Check if this is a variable declaration (unannotated)
            if isinstance(target, TpyName):
                return TpyVarDecl(target.name, None, value, loc=loc)
            return TpyAssign(target, value, loc=loc)

        elif isinstance(node, ast.AugAssign):
            # Augmented assignment: x += expr
            target = self._parse_expr(node.target)
            value = self._parse_expr(node.value)
            op = self._binop_to_str(node.op, node)
            return TpyAugAssign(target, op, value, loc=loc)

        elif isinstance(node, ast.Expr):
            if isinstance(node.value, ast.Yield):
                if node.value.value is None:
                    raise ParseError("'yield' must have a value in TurboPython", node)
                value = self._parse_expr(node.value.value)
                return TpyYield(value, loc=loc)
            return TpyExprStmt(self._parse_expr(node.value), loc=loc)

        elif isinstance(node, ast.Return):
            # Python gives `return` and `return None` one meaning, so a bare
            # return carries a synthesized None operand: every downstream
            # consumer sees the one canonical form instead of each handling
            # the spelling it happens to know.
            value = (self._parse_expr(node.value) if node.value
                     else TpyNoneLiteral(loc=loc))
            return TpyReturn(value, loc=loc)

        elif isinstance(node, ast.Assert):
            cond = self._parse_expr(node.test)
            msg = self._parse_expr(node.msg) if node.msg else None
            return TpyAssert(cond, msg, loc=loc)

        elif isinstance(node, ast.If):
            cond = self._parse_expr(node.test)
            then_body = self._parse_body(node.body)
            else_body = self._parse_body(node.orelse)
            return TpyIf(cond, then_body, else_body, loc=loc)

        elif isinstance(node, ast.While):
            cond = self._parse_expr(node.test)
            body = self._parse_body(node.body)
            orelse = self._parse_body(node.orelse)
            return TpyWhile(cond, body, orelse=orelse, loc=loc)

        elif isinstance(node, (ast.For, ast.AsyncFor)):
            is_async = isinstance(node, ast.AsyncFor)
            if is_async and node.orelse:
                raise ParseError(
                    "`else:` clause on `async for` is not supported yet "
                    "(the `__anext__`-driven async-for advance doesn't model "
                    "break-vs-normal-exit; sync `for`/`while`-`else` with a "
                    "suspension is supported)",
                    node,
                )
            orelse = self._parse_body(node.orelse)
            if isinstance(node.target, ast.Tuple):
                for elt in node.target.elts:
                    if not isinstance(elt, ast.Name):
                        raise ParseError(
                            "For loop unpacking targets must be simple variables", node
                        )
                targets: list[str | None] = [
                    None if elt.id == "_" else elt.id  # type: ignore[union-attr]
                    for elt in node.target.elts
                ]
                synth_var = self._fresh_for_unpack_holder()
                iterable = self._parse_expr(node.iter)
                body = self._parse_body(node.body)
                unpack = TpyTupleUnpack(
                    targets=targets,
                    value=TpyName(synth_var, loc=loc),
                    loc=loc,
                )
                return TpyForEach(synth_var, iterable, [unpack] + body, orelse=orelse, loc=loc, is_tuple_unpack=True, is_async=is_async,
                                  iter_text=self._source_excerpt(node.iter))
            if not isinstance(node.target, ast.Name):
                raise ParseError("For loop target must be a simple variable", node)
            var = node.target.id
            body = self._parse_body(node.body)
            iterable = self._parse_expr(node.iter)
            return TpyForEach(var, iterable, body, orelse=orelse, loc=loc, is_async=is_async,
                              iter_text=self._source_excerpt(node.iter))

        elif isinstance(node, ast.Pass):
            return TpyPassStmt(loc=loc)

        elif isinstance(node, ast.Break):
            return TpyBreak(loc=loc)

        elif isinstance(node, ast.Continue):
            return TpyContinue(loc=loc)

        elif isinstance(node, ast.Global):
            return TpyGlobal(node.names, loc=loc)

        elif isinstance(node, ast.Raise):
            return self._parse_raise(node, loc)

        elif isinstance(node, ast.Delete):
            return self._parse_delete(node, loc)

        elif isinstance(node, ast.Match):
            return self._parse_match(node, loc)

        elif isinstance(node, ast.Try):
            return self._parse_try(node, loc)

        elif isinstance(node, ast.With):
            return self._parse_with(node, loc, is_async=False)

        elif isinstance(node, ast.AsyncWith):
            return self._parse_with(node, loc, is_async=True)

        elif isinstance(node, ast.Nonlocal):
            return TpyNonlocal(node.names, loc=loc)

        elif isinstance(node, ast.FunctionDef):
            return self._parse_nested_def(node, loc)

        elif isinstance(node, ast.AsyncFunctionDef):
            raise ParseError(
                f"nested async def is not yet supported (function '{node.name}'); "
                f"async def is only allowed at module level", node)

        else:
            raise ParseError(self._describe_unsupported_stmt(node), node)

    def _parse_raise(self, node: ast.Raise, loc: SourceLocation | None) -> TpyStmt:
        """Parse a raise statement: raise E, raise E(args), or bare raise,
        each with its `from` cause."""
        cause = None
        if node.cause is not None:
            # TPy's exception model has no __cause__/__context__: the cause
            # runs, as under CPython, but nothing records it.
            if (isinstance(node.cause, ast.Constant)
                    and node.cause.value is None):
                self._warn(
                    "context suppression ('raise ... from None') is not "
                    "modeled; TPy does not chain exceptions", node)
            else:
                self._warn(
                    "exception chaining ('raise ... from ...') is not "
                    "modeled: the cause is evaluated but not attached", node)
            cause = self._parse_expr(node.cause)
        exc = node.exc
        if exc is None:
            # Bare raise (re-raise) -- validated by sema to be inside except block
            return TpyRaise(loc=loc)
        # raise Name
        if isinstance(exc, ast.Name):
            name = exc.id
            return TpyRaise(exception_type=name, cause=cause, loc=loc)
        # raise <expr>: a construction `E(args)` as any other operand
        # (`raise obj.make_err()`, `raise errors[i]`)
        return TpyRaise(raise_expr=self._parse_expr(exc), cause=cause,
                        loc=loc)

    def _except_clause_types(self, h: ast.ExceptHandler) -> list[str]:
        """Resolve a non-bare except clause to its list of caught type names.

        A plain `except E:` yields one name; the tuple form `except (A, B):`
        yields one per element, in source order (which is match order).
        """
        elts = h.type.elts if isinstance(h.type, ast.Tuple) else [h.type]
        if isinstance(h.type, ast.Tuple) and not elts:
            raise ParseError(
                "'except ():' catches nothing. CPython accepts it as a no-op "
                "clause; TPy rejects it as almost certainly a mistake -- drop "
                "the clause, or name the exceptions to catch", h)
        names: list[str] = []
        for elt in elts:
            name = _attr_chain_to_dotted(elt)
            if name is None:
                raise ParseError(
                    "'except' requires a simple or dotted name "
                    "(e.g. 'except MyError' or 'except pkg.MyError')", h)
            # A type repeated in one tuple would emit duplicate C++ catch arms.
            # Matching by spelling only: two spellings of one type (`A` and
            # `mod.A`) still duplicate, but sema's unreachable-clause checks
            # see them as it sees any hand-written sibling pair.
            if name not in names:
                names.append(name)
        return names

    def _parse_try(self, node: ast.Try, loc: SourceLocation | None) -> TpyStmt:
        """Parse a try/except/else/finally statement."""
        if not node.handlers and not node.finalbody:
            raise ParseError("'try' requires at least one 'except' or 'finally' clause", node)
        handlers: list[TpyExceptHandler] = []
        for h in node.handlers:
            h_loc = self._loc(h) if hasattr(h, 'lineno') else loc
            body = self._parse_body(h.body)
            if h.type is None:
                # Bare except: -- must be last handler (Python enforces this)
                handlers.append(TpyExceptHandler(
                    exception_type=None, binding=h.name, body=body, loc=h_loc))
                continue
            types = self._except_clause_types(h)
            for i, exception_type in enumerate(types):
                # C++ has no multi-type catch, so `except (A, B):` becomes one
                # ordinary single-type handler per element. The body is deep-copied
                # per clone because sema records per-node facts (the binding's type
                # differs per arm), so the arms must not share nodes.
                handlers.append(TpyExceptHandler(
                    exception_type=exception_type, binding=h.name,
                    body=body if i == 0 else copy.deepcopy(body), loc=h_loc,
                    from_tuple_clause=isinstance(h.type, ast.Tuple),
                    exception_path=tuple(exception_type.split("."))))
        try_body = self._parse_body(node.body)
        else_body = self._parse_body(node.orelse)
        finally_body = self._parse_body(node.finalbody)
        return TpyTry(
            try_body=try_body,
            handlers=handlers,
            else_body=else_body,
            finally_body=finally_body,
            loc=loc,
        )

    def _parse_with(self, node: ast.With | ast.AsyncWith,
                    loc: SourceLocation | None,
                    is_async: bool) -> TpyWith:
        """Parse a sync or async with statement."""
        kw = "async with" if is_async else "with"
        items: list[TpyWithItem] = []
        for item in node.items:
            context_expr = self._parse_expr(item.context_expr)
            target: str | None = None
            if item.optional_vars is not None:
                if not isinstance(item.optional_vars, ast.Name):
                    raise ParseError(
                        f"'{kw} ... as' target must be a simple variable", node
                    )
                target = item.optional_vars.id
            item_loc = self._loc(item.context_expr)
            items.append(TpyWithItem(context_expr, target, loc=item_loc))
        body = self._parse_body(node.body)
        return TpyWith(items, body, is_async=is_async, loc=loc)

    def _parse_nested_def(self, node: ast.FunctionDef, loc: SourceLocation | None) -> TpyNestedDef:
        """Parse a nested function definition inside a function body."""
        if node.decorator_list:
            raise ParseError(
                f"Decorators are not supported on nested functions", node)
        if hasattr(node, 'type_params') and node.type_params:
            raise ParseError(
                f"Type parameters are not supported on nested functions", node)
        func = self._parse_function(node)
        # A closure that is itself a generator has no frame/registration
        # support (the reverse -- a generator containing a nested def --
        # works).
        if func.is_generator:
            raise ParseError(
                f"nested generator functions are not supported (function "
                f"'{node.name}' contains 'yield'); define the generator at "
                f"module or class level", node)
        # The signature resolves with the enclosing body in `resolve_refs`,
        # after the import table is canonicalized.
        func.is_nested_def = True
        return TpyNestedDef(func=func, loc=loc)

    def _parse_multi_assign(self, node: ast.Assign,
                            loc: SourceLocation | None) -> list[TpyStmt]:
        """Desugar multi-target assignment: a = b = c = expr.

        Uses a name target as anchor so the value is evaluated exactly once.
        All other targets reference the anchor. If no name target exists,
        a synthetic temp is introduced.
        """
        for t in node.targets:
            if isinstance(t, ast.Tuple):
                raise ParseError(
                    "Tuple unpacking not supported in multiple assignment", node)
        value_expr = self._parse_expr(node.value)
        # CPython evaluates the value once, then assigns targets LEFT to
        # right; anchoring on a later name would run earlier targets'
        # subexpressions after it. Anchor on the first target when it is a
        # name, else on a synthetic temp.
        anchor: ast.Name | None = (
            node.targets[0] if isinstance(node.targets[0], ast.Name) else None)
        stmts: list[TpyStmt] = []
        if anchor is not None:
            anchor_name = anchor.id
            stmts.append(TpyVarDecl(anchor_name, None, value_expr, loc=loc))
        else:
            # First target is not a name -- introduce synthetic temp
            anchor_name = f"__ma_{self._multi_assign_counter}"
            self._multi_assign_counter += 1
            stmts.append(TpyVarDecl(anchor_name, None, value_expr, loc=loc))
            if isinstance(value_expr, TpyName):
                # The temporary holds the variable it is assigned from.
                stamp_stands_for(stmts[:1], value_expr.name,
                                 TpyName(anchor_name, loc=loc))
        # Assign anchor to remaining targets (left-to-right, no source comment)
        for t in node.targets:
            if t is anchor:
                continue
            target = self._parse_expr(t)
            ref = TpyName(anchor_name, loc=loc)
            if isinstance(target, TpyName):
                stmts.append(TpyVarDecl(target.name, None, ref, loc=None))
                if anchor is None:
                    stamp_stands_for(stmts[:1], target.name, ref)
            else:
                # Located: a field or element target is an owning sink of
                # the value, checked as the single-target store is.
                stmts.append(TpyAssign(target, ref, loc=loc))
        if anchor is None:
            # With no variable among the targets, the first target as written.
            stamp_stands_for(stmts[:1], self._source_excerpt(node.targets[0]),
                             TpyName(anchor_name, loc=loc))
        return stmts

    def _parse_delete(self, node: ast.Delete, loc: SourceLocation | None) -> TpyStmt:
        """Parse a del statement. Supports subscript, variable, and attribute targets."""
        subscripts: list[TpySubscript] = []
        names: list[str] = []
        attrs: list[TpyFieldAccess] = []
        for target in node.targets:
            if isinstance(target, ast.Subscript):
                subscript = self._parse_expr(target)
                assert isinstance(subscript, TpySubscript)
                subscripts.append(subscript)
            elif isinstance(target, ast.Name):
                names.append(target.id)
            elif isinstance(target, ast.Attribute):
                obj = self._parse_expr(target.value)
                attrs.append(TpyFieldAccess(obj=obj, field=target.attr, loc=loc))
            else:
                raise ParseError(
                    f"unsupported 'del' target: '{self._source_excerpt(target)}'", target)
        # Mixing the three kinds in one statement is rare; reject for clarity
        # (matches the existing subscript+name rejection).
        kinds_present = sum(1 for k in (subscripts, names, attrs) if k)
        if kinds_present > 1:
            raise ParseError(
                "Cannot mix variable, subscript, and attribute targets in a single 'del' statement",
                node,
            )
        if names:
            return TpyDelVar(names, loc=loc)
        if attrs:
            return TpyDelAttr(attrs, loc=loc)
        return TpyDelItem(subscripts, loc=loc)

    def _parse_match(self, node: ast.Match, loc: SourceLocation | None) -> TpyMatch:
        """Parse a match/case statement."""
        subject = self._parse_expr(node.subject)
        cases: list[TpyMatchCase] = []
        for case in node.cases:
            pattern = self._parse_pattern(case.pattern)
            guard = self._parse_expr(case.guard) if case.guard else None
            body = self._parse_body(case.body)
            # match_case nodes lack lineno; use the pattern's location instead
            cases.append(TpyMatchCase(pattern, guard, body, loc=self._loc(case.pattern)))
        return TpyMatch(subject, cases, loc=loc)

    def _parse_pattern(self, node: ast.pattern) -> TpyPattern:
        """Parse a match/case pattern."""
        loc = self._loc(node)

        if isinstance(node, ast.MatchAs):
            if node.pattern is None and node.name is None:
                return TpyWildcardPattern(loc=loc)
            if node.pattern is None and node.name is not None:
                return TpyCapturePattern(node.name, loc=loc)
            if node.pattern is not None and node.name is not None:
                inner = self._parse_pattern(node.pattern)
                return TpyAsPattern(inner, node.name, loc=loc)

        elif isinstance(node, ast.MatchClass):
            cls = self._parse_expr(node.cls)
            positional = [self._parse_pattern(p) for p in node.patterns]
            keywords = [
                (attr, self._parse_pattern(pat))
                for attr, pat in zip(node.kwd_attrs, node.kwd_patterns)
            ]
            return TpyClassPattern(cls, positional, keywords, loc=loc)

        elif isinstance(node, ast.MatchValue):
            if isinstance(node.value, ast.Constant):
                return TpyLiteralPattern(node.value.value, loc=loc)
            if isinstance(node.value, ast.Attribute):
                expr = self._parse_expr(node.value)
                return TpyValuePattern(expr, loc=loc)
            raise ParseError("Unsupported match value pattern", node)

        elif isinstance(node, ast.MatchSingleton):
            return TpyLiteralPattern(node.value, loc=loc)

        elif isinstance(node, ast.MatchOr):
            # A parenthesized alternative group survives in CPython's ast as a
            # nested MatchOr, but every downstream consumer treats an
            # alternative list as terminal. Splice a direct or-pattern child in;
            # bottom-up recursion makes one level of splicing enough at any
            # depth. An `as` child is NOT spliced -- it is a binding boundary,
            # and merging through it would drop the name.
            patterns: list[TpyPattern] = []
            for p in node.patterns:
                sub = self._parse_pattern(p)
                if isinstance(sub, TpyOrPattern):
                    patterns.extend(sub.patterns)
                else:
                    patterns.append(sub)
            return TpyOrPattern(patterns, loc=loc)

        raise ParseError("Sequence, mapping and star patterns are not supported yet", node)

    def _parse_expr(self, node: ast.expr) -> TpyExpr:
        """Parse an expression."""
        loc = self._loc(node)

        if isinstance(node, ast.Constant):
            if isinstance(node.value, bool):
                return TpyBoolLiteral(node.value, loc=loc)
            elif isinstance(node.value, int):
                return TpyIntLiteral(node.value, loc=loc)
            elif isinstance(node.value, float):
                return TpyFloatLiteral(node.value, loc=loc)
            elif isinstance(node.value, str):
                return TpyStrLiteral(node.value, loc=loc)
            elif isinstance(node.value, bytes):
                return TpyBytesLiteral(node.value, loc=loc)
            elif node.value is None:
                return TpyNoneLiteral(loc=loc)
            else:
                raise ParseError(self._describe_unsupported_expr(node), node)

        elif isinstance(node, ast.Name):
            if node.id in self.FORBIDDEN_CONSTRUCTS:
                raise ParseError(f"'{node.id}' is not allowed in TurboPython", node)
            return TpyName(node.id, loc=loc)

        elif isinstance(node, ast.BinOp):
            # Handle list repetition: [x, y, ...] * N -> TpyListRepeat
            if isinstance(node.op, ast.Mult) and isinstance(node.left, ast.List):
                elements = [self._parse_expr(e) for e in node.left.elts]
                # Empty list: [] * N -> [] (collapse to empty array literal)
                if not elements:
                    return TpyArrayLiteral([], loc=loc)
                count = self._parse_expr(node.right)
                return TpyListRepeat(elements, count, loc=loc)
            left = self._parse_expr(node.left)
            right = self._parse_expr(node.right)
            op = self._binop_to_str(node.op, node)
            return TpyBinOp(left, op, right, loc=loc)

        elif isinstance(node, ast.Compare):
            left = self._parse_expr(node.left)
            if len(node.ops) == 1:
                right = self._parse_expr(node.comparators[0])
                op = self._cmpop_to_str(node.ops[0], node)
                return TpyBinOp(left, op, right, loc=loc)
            # Chained comparison: a < b < c
            ops = []
            for ast_op in node.ops:
                op = self._cmpop_to_str(ast_op, node)
                if op in ("is", "is not", "in", "not in"):
                    raise ParseError(
                        f"'{op}' cannot be used in chained comparisons", node)
                ops.append(op)
            comparators = [self._parse_expr(c) for c in node.comparators]
            return TpyChainedCompare(left, ops, comparators, loc=loc)

        elif isinstance(node, ast.UnaryOp):
            operand = self._parse_expr(node.operand)
            op = self._unaryop_to_str(node.op, node)
            return TpyUnaryOp(op, operand, loc=loc)

        elif isinstance(node, ast.BoolOp):
            # Handle 'and' / 'or' - chain as binary ops
            op = "&&" if isinstance(node.op, ast.And) else "||"
            result = self._parse_expr(node.values[0])
            for i, val in enumerate(node.values[1:]):
                result = TpyBinOp(result, op, self._parse_expr(val), loc=loc,
                                  bool_group_cont=i > 0)
            return result

        elif isinstance(node, ast.Call):
            args = []
            for a in node.args:
                if isinstance(a, ast.Starred):
                    args.append(TpyStarUnpack(
                        expr=self._parse_expr(a.value), loc=self._loc(a)))
                else:
                    args.append(self._parse_expr(a))
            kwargs = {}
            double_star_unpack = None

            if node.keywords:
                for kw in node.keywords:
                    if kw.arg is None:
                        # **expr unpacking
                        if double_star_unpack is not None:
                            raise ParseError("Only one **expr unpacking allowed per call", node)
                        if kwargs:
                            raise ParseError("**expr unpacking cannot be mixed with keyword arguments", node)
                        double_star_unpack = self._parse_expr(kw.value)
                    else:
                        if double_star_unpack is not None:
                            raise ParseError("**expr unpacking cannot be mixed with keyword arguments", node)
                        if kw.arg in kwargs:
                            raise ParseError(f"Keyword argument '{kw.arg}' repeated", node)
                        kwargs[kw.arg] = self._parse_expr(kw.value)

            if isinstance(node.func, ast.Name):
                call = TpyCall(TpyName(node.func.id, loc=loc), args, kwargs=kwargs,
                               double_star_unpack=double_star_unpack, loc=loc)
                # Set resolved_import so downstream passes (e.g. the
                # builder-trace expander) can identify imported callables.
                self._resolve_call_import(call, node)
                return call
            elif isinstance(node.func, ast.Attribute):
                # ClassName[TypeArgs].method(args) -- static call with explicit class type args
                if (isinstance(node.func.value, ast.Subscript)
                        and isinstance(node.func.value.value, ast.Name)
                        and self._could_be_type(node.func.value.value.id)):
                    name = node.func.value.value.id
                    type_args, type_args_parse_error = self._try_parse_type_args(node.func.value)
                    if type_args or type_args_parse_error:
                        return TpyMethodCall(
                            TpyName(name, loc=loc), node.func.attr, args,
                            kwargs=kwargs, double_star_unpack=double_star_unpack,
                            type_args=type_args, type_args_parse_error=type_args_parse_error,
                            loc=loc,
                        )
                    # No type args and no error: fall through (e.g., variable[index].method())
                obj = self._parse_expr(node.func.value)
                mcall = TpyMethodCall(obj, node.func.attr, args, kwargs=kwargs,
                                      double_star_unpack=double_star_unpack, loc=loc)
                # Set resolved_import for qualified module calls
                # (``mod.func()``) so downstream passes -- e.g. the
                # builder-trace expander -- can identify imported
                # callables without re-walking the import table.
                self._resolve_call_import(mcall, node)
                return mcall
            elif isinstance(node.func, ast.Subscript):
                # Could be generic type instantiation (Stack[int32]()) or generic function call (First[int32](x))
                # Parse both call_type and type_args - sema decides which applies based on whether
                # the name is a record or a function
                if isinstance(node.func.value, ast.Name):
                    name = node.func.value.id
                    # Try to extract type_args for potential generic function call
                    # (for type instantiations like Array[int32, 8], non-type args are valid
                    # so parse error is stored and sema decides whether to report it)
                    type_args, type_args_parse_error = self._try_parse_type_args(node.func)
                    # Try to parse as a type annotation ref (for type
                    # instantiation like ArrayList[int32]()). Sema
                    # decides whether to use call_type or type_args
                    # based on whether the name resolves to a type or a
                    # function. Emits TypeRefNode; sema resolves in the
                    # pre-pass body walker. try/except catches
                    # structural parse errors (Callable/Fn/Literal
                    # shape); name-resolution errors defer to sema,
                    # which catches them per-call and falls back to
                    # type_args / subscript_callee just like the
                    # pre-flip behaviour.
                    call_type = None
                    if self._could_be_type(name):
                        try:
                            call_type = self._parse_type_ref(node.func)
                        except ParseError:
                            pass
                    # Try to parse the subscript as an expression so sema can
                    # fall back to expression callee when the name turns out to
                    # be a variable, not a function/type (e.g., fns[0](args),
                    # Handlers[MyType](args)). May fail for known generic types
                    # (list[T], Array[T,N], etc. can't be used as values).
                    subscript_callee = None
                    try:
                        subscript_callee = self._parse_expr(node.func)
                    except ParseError:
                        pass
                    return TpyCall(TpyName(name, loc=loc), args, call_type=call_type, type_args=type_args,
                                   type_args_parse_error=type_args_parse_error,
                                   subscript_callee=subscript_callee, kwargs=kwargs,
                                   double_star_unpack=double_star_unpack, loc=loc)
                elif isinstance(node.func.value, ast.Attribute):
                    # module.func[T](args) -- method call with explicit type args
                    obj = self._parse_expr(node.func.value.value)
                    method = node.func.value.attr
                    type_args, type_args_parse_error = self._try_parse_type_args(node.func)
                    subscript_callee = None
                    try:
                        subscript_callee = self._parse_expr(node.func)
                    except ParseError:
                        pass
                    if subscript_callee is not None:
                        subscript_callee.obj.obj = obj
                    return TpyMethodCall(obj, method, args, kwargs=kwargs,
                                         double_star_unpack=double_star_unpack,
                                         type_args=type_args,
                                         subscript_callee=subscript_callee,
                                         type_args_parse_error=type_args_parse_error, loc=loc)
                # Expression callee with subscript: expr[i](args)
                expr_func = self._parse_expr(node.func)
                return TpyCall(expr_func, args, kwargs=kwargs,
                               double_star_unpack=double_star_unpack, loc=loc)
            else:
                # Expression callee: f()(x), (lambda: fn)()(), etc.
                expr_func = self._parse_expr(node.func)
                return TpyCall(expr_func, args, kwargs=kwargs,
                               double_star_unpack=double_star_unpack, loc=loc)

        elif isinstance(node, ast.Attribute):
            obj = self._parse_expr(node.value)
            return TpyFieldAccess(obj, node.attr, loc=loc)

        elif isinstance(node, ast.List):
            elements = [self._parse_expr(elt) for elt in node.elts]
            return TpyArrayLiteral(elements=elements, loc=loc)

        elif isinstance(node, ast.ListComp):
            generators = self._parse_comprehension_generators(node)
            element_expr = self._parse_expr(node.elt)
            return TpyListComprehension(element_expr, generators, loc=loc)

        elif isinstance(node, ast.DictComp):
            generators = self._parse_comprehension_generators(node)
            key_expr = self._parse_expr(node.key)
            value_expr = self._parse_expr(node.value)
            return TpyDictComprehension(key_expr, value_expr, generators, loc=loc)

        elif isinstance(node, ast.Dict):
            if any(k is None for k in node.keys):
                raise ParseError("Dict unpacking (**) is not supported", node)
            keys = [self._parse_expr(k) for k in node.keys]
            values = [self._parse_expr(v) for v in node.values]
            return TpyDictLiteral(keys=keys, values=values, loc=loc)

        elif isinstance(node, ast.SetComp):
            generators = self._parse_comprehension_generators(node)
            element_expr = self._parse_expr(node.elt)
            return TpySetComprehension(element_expr, generators, loc=loc)

        elif isinstance(node, ast.GeneratorExp):
            generators = self._parse_comprehension_generators(node)
            element_expr = self._parse_expr(node.elt)
            if not self._type_param_scope:
                self._plain_genexpr_count += 1
            outside = tuple(
                self._walrus_nodes[w]
                for w in self._genexpr_walrus_outside.get(node, ()))
            return TpyGeneratorExpression(element_expr, generators, loc=loc,
                                          walrus_used_outside=outside)

        elif isinstance(node, ast.Set):
            elements = [self._parse_expr(e) for e in node.elts]
            return TpySetLiteral(elements=elements, loc=loc)

        elif isinstance(node, ast.Subscript):
            # Subscript can be indexing (values[i]) or type annotation (Array[T, N])
            # If the value is a name that's a known generic type, it's a type annotation context
            # Otherwise, it's indexing
            if isinstance(node.value, ast.Name):
                name = node.value.id
                # Type constructors that only exist in type annotations
                if name in ("Own", "Fn"):
                    raise ParseError(f"Generic type '{name}' cannot be used as a value", node)
                # Module-defined generic types
                if find_factory_by_simple_name(name) is not None:
                    raise ParseError(f"Generic type '{name}' cannot be used as a value", node)
                # Generic types from imported builtin submodules (tpy.mem, etc.)
                if import_src := self._imports.get_import_source(name):
                    if find_factory_in_module(import_src[1], import_src[0]) is not None:
                        raise ParseError(f"Generic type '{name}' cannot be used as a value", node)
            obj = self._parse_expr(node.value)
            if isinstance(node.slice, ast.Slice):
                sl = node.slice
                lower = self._parse_expr(sl.lower) if sl.lower is not None else None
                upper = self._parse_expr(sl.upper) if sl.upper is not None else None
                step = self._parse_expr(sl.step) if sl.step is not None else None
                index = TpySlice(lower=lower, upper=upper, step=step, loc=loc)
            else:
                index = self._parse_expr(node.slice)
            return TpySubscript(obj=obj, index=index, loc=loc)

        elif isinstance(node, ast.Tuple):
            if not node.elts:
                raise ParseError("Empty tuple literal is not supported", node)
            elements = [self._parse_expr(elt) for elt in node.elts]
            return TpyTupleLiteral(elements=elements, loc=loc)

        elif isinstance(node, ast.JoinedStr):
            return self._parse_fstring(node, loc)

        elif isinstance(node, ast.IfExp):
            condition = self._parse_expr(node.test)
            then_expr = self._parse_expr(node.body)
            else_expr = self._parse_expr(node.orelse)
            return TpyIfExpr(condition=condition, then_expr=then_expr,
                             else_expr=else_expr, loc=loc)

        elif isinstance(node, ast.NamedExpr):
            target = node.target.id
            value = self._parse_expr(node.value)
            walrus = TpyNamedExpr(target=target, value=value, loc=loc)
            self._walrus_nodes[node] = walrus
            return walrus

        elif isinstance(node, ast.Lambda):
            if node.args.vararg or node.args.kwarg:
                raise ParseError("*args and **kwargs are not supported in lambda", node)
            if node.args.kwonlyargs or node.args.posonlyargs:
                raise ParseError(
                    "Keyword-only and positional-only parameters are not supported in lambda", node)
            if any(d is not None for d in node.args.defaults) or node.args.kw_defaults:
                raise ParseError("Default arguments are not supported in lambda", node)
            for arg in node.args.args:
                if arg.annotation is not None:
                    raise ParseError(
                        "Type annotations on lambda parameters are not supported; "
                        "types are inferred from context", node)
            param_names = [arg.arg for arg in node.args.args]
            body = self._parse_expr(node.body)
            return TpyLambda(param_names=param_names, body=body, loc=loc)

        elif isinstance(node, ast.Yield):
            raise ParseError(
                "'yield' is only allowed as a statement, not in expression context", node)

        elif isinstance(node, ast.YieldFrom):
            raise ParseError(
                "'yield from' is not yet supported in TurboPython", node)

        elif isinstance(node, ast.Await):
            # Sema rejects await outside an async def body. v1 codegen for
            # await lowers to a poll-and-park sequence on the operand's
            # Awaitable[T] conformance (PR 3).
            value = self._parse_expr(node.value)
            return TpyAwait(value=value, loc=loc)

        else:
            raise ParseError(self._describe_unsupported_expr(node), node)

    def _parse_fstring(self, node: ast.JoinedStr, loc: SourceLocation) -> TpyFString:
        """Parse an f-string (ast.JoinedStr) into a TpyFString node."""
        parts: list[str | TpyFStringValue] = []
        for val in node.values:
            if isinstance(val, ast.Constant) and isinstance(val.value, str):
                parts.append(val.value)
            elif isinstance(val, ast.FormattedValue):
                conv = val.conversion
                if conv == FSTRING_CONV_ASCII:
                    raise ParseError("f-string !a conversion is not supported", node)
                expr = self._parse_expr(val.value)
                fmt_spec: str | None = None
                fmt_fields: FormatSpecFields | None = None
                if val.format_spec is not None:
                    # format_spec is a JoinedStr; only constant specs are supported
                    spec_parts = []
                    for sp in val.format_spec.values:
                        if isinstance(sp, ast.Constant) and isinstance(sp.value, str):
                            spec_parts.append(sp.value)
                        else:
                            raise ParseError(
                                "Expressions inside f-string format specs are not supported", node
                            )
                    # `f"{v:}"` is Python's format(v, ""), i.e. no spec.
                    fmt_spec = "".join(spec_parts) or None
                    if fmt_spec is not None:
                        parsed = _parse_fstring_format_spec(fmt_spec)
                        if isinstance(parsed, str):
                            raise ParseError(
                                f"Unsupported f-string format spec: {parsed}", node)
                        fmt_fields = parsed
                parts.append(TpyFStringValue(expr=expr, conversion=conv,
                                             format_spec=fmt_spec,
                                             format_spec_fields=fmt_fields))
            else:
                raise ParseError(self._describe_unsupported_expr(val), node)
        return TpyFString(parts=parts, loc=loc)

    def _source_excerpt(self, node: ast.AST) -> str:
        """The user's own text for `node`, first line only and clipped,
        so a diagnostic never names a Python AST class."""
        text = None
        if self.source_lines:
            text = ast.get_source_segment("\n".join(self.source_lines), node)
        if text is None:
            text = ast.unparse(node)
        first, _, rest = text.partition("\n")
        if rest or len(first) > _EXCERPT_LIMIT:
            first = first[:_EXCERPT_LIMIT].rstrip() + " ..."
        return first

    def _describe_unsupported_expr(self, node: ast.expr) -> str:
        """Plain-words rejection for an expression the parser does not
        lower. Keyed on the class NAME so nodes of newer Pythons
        (`TemplateStr` on 3.14) are described on older ones too."""
        kind = type(node).__name__
        excerpt = self._source_excerpt(node)
        if kind == "Starred":
            return f"unpacking with '*' ('{excerpt}') is not supported here"
        if kind == "Slice":
            return (f"a slice ('{excerpt}') is only supported as the whole "
                    f"subscript ('xs[a:b]')")
        if kind in _TEMPLATE_STRING_NODES:
            return 'template strings (t"...") are not supported'
        return f"this expression is not supported: '{excerpt}'"

    def _describe_unsupported_stmt(self, node: ast.stmt) -> str:
        kind = type(node).__name__
        if kind == "ClassDef":
            return (f"classes are only supported at the top level of a module "
                    f"('class {node.name}')")
        if kind in ("Import", "ImportFrom"):
            return (f"imports are only supported at the top level of a module "
                    f"('{self._source_excerpt(node)}')")
        if kind == "TypeAlias":
            return (f"'type' aliases are only supported at the top level of a "
                    f"module ('{self._source_excerpt(node)}')")
        if kind == "TryStar":
            return "'except*' (exception groups) is not supported"
        return f"this statement is not supported here: '{self._source_excerpt(node)}'"

    def _unsupported_type_param(self, tp: ast.AST) -> str:
        return (f"only plain type parameters ('T', 'T: Bound') are supported, "
                f"got '{self._source_excerpt(tp)}'")

    def _parse_type_params(
        self, node: 'ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef',
        owner: str, *, allow_int: bool = True,
    ) -> 'tuple[list[str], list[TypeParamKind], dict[str, TpyType | TypeRefNode]]':
        """The PEP 695 type parameters of a class, protocol, function or
        method: names, kinds (`N: int` is an integer parameter) and the raw
        bounds, which sema resolves. `owner` names the declaration in a
        diagnostic (`Protocol 'P'`); `allow_int` False refuses `N: int`
        where the declaration cannot carry an integer parameter."""
        names: list[str] = []
        kinds: list[TypeParamKind] = []
        bounds: dict[str, 'TpyType | TypeRefNode'] = {}
        for tp in getattr(node, 'type_params', None) or ():
            if not isinstance(tp, ast.TypeVar):
                raise ParseError(self._unsupported_type_param(tp), tp)
            if tp.name in names:
                raise ParseError(
                    f"{owner}: duplicate type parameter name '{tp.name}'", tp)
            names.append(tp.name)
            if tp.bound is None:
                kinds.append(TypeParamKind.TYPE)
            elif isinstance(tp.bound, ast.Name) and tp.bound.id == 'int':
                if not allow_int:
                    raise ParseError(
                        f"{owner}: integer type parameters (`{tp.name}: int`) "
                        f"are not yet supported", tp)
                kinds.append(TypeParamKind.INT)
            elif isinstance(tp.bound, ast.Tuple):
                raise ParseError(
                    f"Type parameter '{tp.name}': constrained type parameters "
                    f"(`{self._source_excerpt(tp)}`) are not supported", tp)
            else:
                kinds.append(TypeParamKind.TYPE)
                bounds[tp.name] = self._parse_type_ref(tp.bound)
        return names, kinds, bounds

    def _binop_to_str(self, op: ast.operator, node: ast.AST) -> str:
        """Convert binary operator to string."""
        result = _BINOP_TO_STR.get(type(op))
        if result is None:
            raise ParseError(f"operator not supported: '{self._source_excerpt(node)}'", node)
        return result

    def _cmpop_to_str(self, op: ast.cmpop, node: ast.AST) -> str:
        """Convert comparison operator to string."""
        result = _CMPOP_TO_STR.get(type(op))
        if result is None:
            raise ParseError(f"operator not supported: '{self._source_excerpt(node)}'", node)
        return result

    def _unaryop_to_str(self, op: ast.unaryop, node: ast.AST) -> str:
        """Convert unary operator to string."""
        result = _UNARYOP_TO_STR.get(type(op))
        if result is None:
            raise ParseError(f"operator not supported: '{self._source_excerpt(node)}'", node)
        return result

    def _validate_const_default(self, expr: TpyExpr, node: ast.expr) -> None:
        """Validate that a default value expression is a compile-time constant."""
        if isinstance(expr, (TpyIntLiteral, TpyFloatLiteral, TpyBoolLiteral,
                             TpyStrLiteral, TpyBytesLiteral, TpyNoneLiteral,
                             TpyTypeParamConstruct)):
            return
        # Bare name reference: must resolve to a module-level Final[T] constant.
        # Sema validates the binding (parser doesn't see globals or imports yet).
        if isinstance(expr, TpyName):
            return
        # A member of a class or enum (`MemoryOrder.SEQ_CST`,
        # `m.Outer.Kind.A`, `Outer.LIMIT`): the parser has no type info yet,
        # so accept the dotted-name shape; sema resolves it and admits an
        # enum member or a Final class constant.
        if isinstance(expr, TpyFieldAccess) and name_path(expr) is not None:
            return
        if isinstance(expr, TpyUnaryOp) and expr.op == "-":
            if isinstance(expr.operand, (TpyIntLiteral, TpyFloatLiteral)):
                return
        # int32(5) etc. -- a fixed-int constructor wrapping a literal
        if isinstance(expr, TpyCall) and expr.func_name in _FIXED_INT_NAMES:
            if not expr.args:
                return  # int32() -> 0
            if len(expr.args) == 1:
                self._validate_const_default(expr.args[0], node)
                return
        raise ParseError(NON_CONSTANT_DEFAULT_MSG, node)

    # A `cls` bound inside one of these belongs to that inner scope, not to
    # the classmethod, so it is an ordinary shadow rather than a rebind.
    _INNER_SCOPE_NODES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)

    @classmethod
    def _check_cls_not_rebound(cls, node: 'ast.FunctionDef | ast.AsyncFunctionDef') -> None:
        """Reject any rebinding of `cls` in a @classmethod body.

        `cls` names the defining class for the whole body, so every binder form
        counts -- and most of them are NOT `ast.Name(Store)`: except/match
        captures, import aliases and `global` carry the bound name as a plain
        string attribute.
        """
        def reject(loc_node: ast.AST, form: str) -> None:
            raise ParseError(
                f"Cannot rebind 'cls' in @classmethod '{node.name}' -- it names "
                f"the defining class ({form})", loc_node)

        # A comprehension target named `cls` is NOT exempted: its binding
        # lives in a Scope, which name resolution consults only after the
        # Namespace where `cls` is the record, so the read would resolve to
        # the class and report a misleading error instead of this one.
        def check(n: ast.AST) -> None:
            if isinstance(n, ast.Name) and n.id == "cls":
                if isinstance(n.ctx, ast.Store):
                    reject(n, "assignment")
                if isinstance(n.ctx, ast.Del):
                    reject(n, "del")
            elif isinstance(n, ast.ExceptHandler) and n.name == "cls":
                reject(n, "'except ... as cls'")
            elif isinstance(n, (ast.MatchAs, ast.MatchStar)) and n.name == "cls":
                reject(n, "'case ... as cls'")
            elif isinstance(n, ast.MatchMapping) and n.rest == "cls":
                reject(n, "'case {**cls}'")
            elif isinstance(n, ast.alias) and (n.asname or n.name) == "cls":
                reject(n, "import binding")
            elif isinstance(n, (ast.Global, ast.Nonlocal)) and "cls" in n.names:
                reject(n, "'global'/'nonlocal'")

        def walk(n: ast.AST) -> None:
            for child in ast.iter_child_nodes(n):
                if isinstance(child, cls._INNER_SCOPE_NODES):
                    continue
                check(child)
                walk(child)

        walk(node)

    @staticmethod
    def _count_posonly_params(node: 'ast.FunctionDef | ast.AsyncFunctionDef',
                              receiver_name: str | None) -> int:
        """Positional-only param count as an index into the parsed params list.

        The implicit receiver (`self`, or `cls` on a classmethod), when
        present, sits in posonlyargs but not in params. `receiver_name` is
        None for a function or @staticmethod, which have no receiver slot.
        """
        n = len(node.args.posonlyargs)
        if (receiver_name is not None and n > 0
                and node.args.posonlyargs[0].arg == receiver_name):
            n -= 1
        return n

    def _parse_param_defaults(self, node: ast.FunctionDef, params: list,
                              skip_receiver: bool = False,
                              type_param_scope: dict | None = None,
                              kw_defaults: list | None = None,
                              n_kwonly: int = 0,
                              ) -> list['TpyExpr | None']:
        """Parse default values from a function definition.

        Returns a list aligned with params: None for params without defaults.
        Python's ast.arguments.defaults is right-aligned with args, so we
        left-pad with None. kw_defaults is 1:1 aligned with kwonlyargs.
        """
        n_positional = len(params) - n_kwonly
        ast_defaults = node.args.defaults

        # In methods the receiver (self / cls) is skipped from params but
        # still counted here. Defaults right-align over posonlyargs + args.
        num_ast_args = len(_positional_ast_args(node))
        # defaults are right-aligned with the full args list
        num_no_default = num_ast_args - len(ast_defaults) if ast_defaults else num_ast_args

        defaults: list[TpyExpr | None] = []
        param_offset = 1 if skip_receiver else 0  # receiver has no params slot
        for i in range(n_positional):
            ast_idx = i + param_offset  # index into node.args.args
            default_idx = ast_idx - num_no_default
            if ast_defaults and default_idx >= 0 and default_idx < len(ast_defaults):
                expr = self._parse_expr(ast_defaults[default_idx])
                # Detect T() where T is a type parameter
                if (isinstance(expr, TpyCall) and not expr.args and not expr.kwargs
                        and type_param_scope and expr.func_name in type_param_scope):
                    expr = TpyTypeParamConstruct(expr.func_name, loc=expr.loc)
                self._validate_const_default(expr, ast_defaults[default_idx])
                defaults.append(expr)
            else:
                defaults.append(None)

        # Append keyword-only defaults (1:1 aligned with kwonlyargs)
        if kw_defaults and n_kwonly > 0:
            for kw_default in kw_defaults:
                if kw_default is not None:
                    expr = self._parse_expr(kw_default)
                    if (isinstance(expr, TpyCall) and not expr.args and not expr.kwargs
                            and type_param_scope and expr.func_name in type_param_scope):
                        expr = TpyTypeParamConstruct(expr.func_name, loc=expr.loc)
                    self._validate_const_default(expr, kw_default)
                    defaults.append(expr)
                else:
                    defaults.append(None)
        elif n_kwonly > 0:
            defaults.extend([None] * n_kwonly)

        return defaults

    def _get_default_value(self, node: ast.expr) -> str:
        """Convert a field default value AST node to a C++ literal string (for FieldInfo.default_value)."""
        if isinstance(node, ast.Constant):
            val = node.value
            if val is None:
                return "std::nullopt"
            if isinstance(val, bool):
                return "true" if val else "false"
            elif isinstance(val, str):
                escaped = val.replace('\\', '\\\\').replace('"', '\\"').replace('\n', '\\n').replace('\r', '\\r').replace('\t', '\\t')
                return f'"{escaped}"'
            # Int literal: this bare string is presence-only. Codegen re-renders
            # an int-literal default type-aware from default_expr (records.py
            # field member-init; default_to_cpp for params), so a >int32 value
            # gets its ambiguity-safe width there -- editing this render alone
            # has no effect for int defaults.
            return str(val)
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            inner = self._get_default_value(node.operand)
            return f"-{inner}"
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            # int32(x) just becomes x in C++
            if node.func.id in _FIXED_INT_NAMES:
                if not node.args:
                    return "0"
                return self._get_default_value(node.args[0])
            args = ", ".join(str(self._get_default_value(a)) for a in node.args)
            return f"{node.func.id}({args})"
        elif isinstance(node, ast.Attribute):
            # Enum-member defaults (`c: Color = Color.RED`): no parse-time
            # rendering. Codegen's _render_enum_member_default emits the
            # qualified enum name directly (the expr is never sema-analyzed,
            # so the generic gen_expr path can't be used).
            return None
        return "0"

# ---------------------------------------------------------------------------
# FragmentParser -- lightweight parser for macro source fragments
# ---------------------------------------------------------------------------

def check_fragment_walrus(source: str, in_class: str | None = None) -> ast.Module:
    """Parse a macro fragment and run the walrus checks on it, as written in
    the body of class `in_class` when given (a method fragment: its private
    names mangle with the class's name); returns the parsed tree."""
    source = textwrap.dedent(source).strip()
    tree = ast.parse(source)
    python_walrus_errors(tree, source, in_class, fragment=True)
    check_walrus_order_tree(tree, in_class)
    return tree


class FragmentParser(Parser):
    """Parser for macro-generated source fragments (quote / add_method_from_source).

    Differs from Parser in two ways:
    - Resolves tpy/typing exports without explicit imports
    - Returns NominalType for unresolved type names instead of raising
    """

    def _resolve_type_name(self, local_name: str) -> tuple[str, str] | None:
        result = super()._resolve_type_name(local_name)
        if result:
            return result
        if local_name in get_tpy_exports():
            return ("tpy", local_name)
        if local_name in get_typing_exports():
            return ("typing", local_name)
        return None

    def _parse_nested_def(self, node: ast.FunctionDef, loc: SourceLocation | None) -> TpyNestedDef:
        # A fragment is consumed after `resolve_refs` ran, so its nested
        # defs resolve here, under the enclosing type-param scope
        # (`_parse_function` restored it before returning).
        nested = super()._parse_nested_def(node, loc)
        self._finalize_function_refs(nested.func, outer_scope=self._type_param_scope)
        return nested

    def _raise_unresolved_import_error(
        self, raw_name: str, node: ast.expr | None = None,
        *, loc: SourceLocation | None = None,
    ) -> None:
        # Lenient: unresolved imports are not errors in fragments. Override
        # signature matches the base shape so TypeResolver's loc-based call
        # path (`parser._raise_unresolved_import_error(name, loc=ref.loc)`)
        # is compatible when a fragment's resolve hits an unresolvable name.
        pass

    def _parse_type_annotation(
        self, node: ast.expr, type_param_scope: dict | None = None,
    ) -> TpyType:
        # Walker-then-lenient-resolver.  The lenient fallback
        # (constructing a NominalType placeholder for unresolved names)
        # lives in `TypeResolver.resolve_lenient`, keeping NominalType
        # construction out of the parser.
        if type_param_scope is None:
            type_param_scope = self._type_param_scope
        ref = self._parse_type_ref(node, type_param_scope)
        return self._resolver.resolve_lenient(ref, type_param_scope)

    @classmethod
    def parse_fragment(
        cls,
        source: str,
        kind: Literal["function", "statements", "expression"] = "function",
    ) -> 'TpyFunction | list[TpyStmt] | TpyExpr':
        """Parse a TPy source fragment without full module context.

        Used by macro quote/add_method_from_source APIs. Unresolved type names
        become NominalType(name) -- sema resolves them later. A function
        keeps its source (`quoted_source`), which `check_fragment_walrus`
        checks again once the class it is added to is known.
        """
        source = textwrap.dedent(source).strip()
        parser = cls()
        parser.source_lines = split_source_lines(source)
        tree = check_fragment_walrus(source)
        parser._genexpr_walrus_outside = genexpr_walrus_used_outside(tree, source)

        if kind == "function":
            funcs = [n for n in tree.body if isinstance(n, ast.FunctionDef)]
            if len(funcs) != 1:
                raise ParseError(
                    f"quote_fun: expected exactly 1 function definition, "
                    f"got {len(funcs)}", tree)
            func_node = funcs[0]
            # Detect method: first param named 'self'.
            args = _positional_ast_args(func_node)
            has_self = bool(args and args[0].arg == "self")
            if has_self:
                # Route through `_parse_method` so method-specific state
                # (self_annotation, has_auto_readonly_decorator, @property
                # flags) gets populated -- otherwise sema's expand_methods
                # sees a bare TpyFunction and skips expansion.
                # `class_name` is only used in error messages; `<macro>`
                # is a synthetic placeholder.
                # `property_names=None` means @x.setter decorators fall
                # through to the general decorator handler and surface as
                # an "Unknown decorator" error, matching the prior free-
                # function routing.
                func = parser._parse_method(
                    func_node, class_name="<macro>",
                    type_param_scope=None, property_names=None)
            else:
                func = parser._parse_function(func_node)
            # Macro fragment output is consumed before sema's pre-pass runs,
            # so resolve refs immediately -- matches _parse_nested_def.
            # Fragments have no enclosing type-param scope; the function's
            # own type_params are merged in by _finalize_function_refs.
            parser._finalize_function_refs(func, outer_scope=None)
            func.quoted_source = source
            if has_self and isinstance(
                    func.self_annotation, (TpyTypeRef, TpyUnionRef,
                                           TpyCallableRef, TpyLiteralRef)):
                # _finalize_function_refs doesn't touch self_annotation
                # (non-fragment call sites feed through
                # `resolve_refs` per-record). Resolve it here
                # under the method's own type-param scope so expand_methods
                # sees TpyType.
                scope: dict[str, TypeParamKind] = {}
                if func.type_params:
                    kinds = func.type_param_kinds or []
                    for i, name in enumerate(func.type_params):
                        scope[name] = kinds[i] if i < len(kinds) else TypeParamKind.TYPE
                func.self_annotation = parser._resolve_type_ref_impl(
                    func.self_annotation, scope or None, is_type_arg=True)
            return func
        elif kind == "statements":
            return parser._parse_body(tree.body)
        elif kind == "expression":
            if len(tree.body) != 1 or not isinstance(tree.body[0], ast.Expr):
                raise ParseError(
                    "quote_expr: expected a single expression", tree)
            return parser._parse_expr(tree.body[0].value)
        else:
            raise ValueError(f"Unknown fragment kind: {kind!r}")
