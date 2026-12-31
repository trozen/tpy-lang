"""
TurboPython AST node definitions.

Pure data definitions: dataclasses, ParseError, SourceLocation.
No parsing logic lives here.
"""

from __future__ import annotations
import ast
import copy
from dataclasses import dataclass, field, fields, is_dataclass, replace
from enum import Enum, IntEnum
from typing import (Any, Callable, ClassVar, Iterable, Iterator, Literal,
                    NamedTuple, Optional, Sequence, TYPE_CHECKING, TypeVar)

from ..facts import Kind, Seal, fact, facts_of, forget_facts
from ..identity_map import SHARE, SKIP, IdentityMap, Shared, seed_identity
from ..macro_state import MACRO_NAME, MacroMisuseError
from ..typesys import (is_bound_spelling,
    TpyType, NominalType, FieldInfo, FunctionInfo, RecordInfo, PropertyInfo,
    ProtocolInfo, ModuleInfo, ModuleVarInfo, TypeAliasInfo, RecursiveUnionInfo,
    MethodSignature, TypeParamKind, LiteralValue, FunctionLinkage,
    LiteralType, TypeHole, DefaultDecl, own_default, param_takes_ownership,
    whole_readonly_declared,
)

class NarrowFacts(dict[str, TpyType]):
    """A test's narrowing facts by key, and the keys whose fact narrows a
    union subject to one of its members -- an extraction -- rather than
    refining the value set of a subject already of that type (a `Literal`
    equality), which no type tells apart."""
    __slots__ = ("members",)

    def __init__(self, items: Iterable[tuple[str, TpyType]] = (),
                 members: frozenset[str] = frozenset()):
        super().__init__(items)
        self.members = members

    def refines(self, key: str) -> bool:
        """Whether `key`'s fact is a value refinement: a `Literal` fact
        whose key is not a member extraction."""
        return isinstance(self[key], LiteralType) and key not in self.members


# Source location for error reporting and source mapping

@dataclass
class SourceLocation:
    """Source code location for error reporting and source mapping."""
    line: int  # 1-indexed line number
    column: int = 0  # 0-indexed column
    file: str | None = None  # Source file path (optional)
    end_line: int | None = None  # 1-indexed last line of the node, when known
    end_column: int | None = None  # 0-indexed column just past the node's end
    # Of a node a macro's block built: the call macros it came through, the
    # one the source calls last.
    macros: tuple[str, ...] = ()
    # The builtin whose expansion built the node: a diagnostic about it speaks
    # of the call of that builtin, which is what the program has.
    builtin: str = ""

    def note(self) -> str:
        """What a diagnostic here adds to its text: the macros whose code it
        is about, which the source line does not show."""
        if not self.macros:
            return ""
        chain = ", used by ".join(f"'{m}'" for m in self.macros)
        return f" (in the expansion of call macro {chain})"

    def span_text(self, lines: Sequence[str]) -> str | None:
        """The source text this one-line span covers in `lines`, the
        module's source: how a diagnostic quotes an expression as written.
        None for a span over several lines or out of `lines`."""
        if (self.end_line != self.line or self.end_column is None
                or not 0 < self.line <= len(lines)):
            return None
        # The columns are the Python AST's UTF-8 byte offsets.
        line = lines[self.line - 1].encode()
        return line[self.column:self.end_column].decode(
            errors="replace") or None


@dataclass
class QuotedLocation(SourceLocation):
    """A location whose quoted source text is `quote`, not what its span
    covers: an expression copied to another position (a default filled at
    a call) is quoted as written where it comes from."""
    quote: str = ""

    def span_text(self, lines: Sequence[str]) -> str | None:
        return self.quote or None


def binds_before(decl: 'SourceLocation | None',
                 at: 'SourceLocation | None') -> bool:
    """Whether a binding declared at `decl` is executed before the
    statement at `at`. A name is bound once its whole statement ran: `K:
    Final = K` and a default in the signature of a method named like it
    read the enclosing scope's, while a statement earlier on the same line
    (`R: int32 = 11; x: int32 = R.real`) binds. A position still unknown
    counts as after the binding, which rejects rather than silently
    reading an outer binding of the name."""
    if decl is None or at is None:
        return True
    if decl.end_line is None:
        return (decl.line, decl.column) < (at.line, at.column)
    if decl.end_column is None:
        return decl.end_line <= at.line
    return (decl.end_line, decl.end_column) <= (at.line, at.column)


def binds_in_class_body(holder: 'RecordInfo | None', name: str,
                        at: 'SourceLocation | None') -> bool:
    """Whether the body of class `holder` binds `name` before `at`
    (`RecordInfo.body_locs`): a read written there at `at` sees that
    binding, not the module's of the name."""
    return (holder is not None and name in holder.body_locs
            and binds_before(holder.body_locs[name], at))


class ParseError(Exception):
    """Error during parsing.

    Accepts either an ast.AST node (for parse-time errors where the ast is
    available) or a SourceLocation (for resolver-time errors where only the
    walked TypeRefNode's loc is known). Lineno is populated from whichever
    is provided.
    """
    def __init__(self, message: str, node: Optional[ast.AST] = None,
                 *, loc: Optional['SourceLocation'] = None):
        self.node = node
        self.message = message
        self.loc = loc
        if node is not None and hasattr(node, 'lineno'):
            self.lineno = node.lineno
        elif loc is not None:
            self.lineno = loc.line
        else:
            self.lineno = None
        loc_str = f" at line {self.lineno}" if self.lineno else ""
        super().__init__(f"{message}{loc_str}")

    def format(self, filename: str = "<unknown>") -> str:
        """Format error with file:line prefix."""
        if self.lineno:
            return f"{filename}:{self.lineno}: error: {self.message}"
        return f"{filename}: error: {self.message}"


class IntSlotRefusal(ParseError):
    """Argument `i` of generic `name`, an integer parameter, is no integer."""
    def __init__(self, name: str, i: int, *, loc: 'SourceLocation | None' = None):
        super().__init__(f"{name} parameter {i + 1} must be an integer literal "
                         f"or int type parameter", loc=loc)


class ResolutionFailure(ParseError):
    """Recoverable name-resolution failure raised by `TypeResolver`.

    Signals that a `TpyTypeRef` referred to a name the resolver could not
    bind ("Unknown type", "Unknown generic type", "Unsupported qualified
    type").  Lenient callers (macro-fragment resolution) catch this
    specifically and substitute a `NominalType(name, args)` placeholder;
    everyone else treats it as a regular `ParseError`.
    """


# Unresolved type-syntax nodes.
#
# Parser emits these in annotation positions instead of constructing TpyType
# directly. Sema's resolve_type_ref walks them against the TypeDef registry,
# local type-parameter scope, and structural wrappers to produce TpyType.
#
# Four node kinds cover all Python type syntax:
#   - TpyTypeRef       : Name or Name[args]. Handles primitives, generics,
#                        structural wrappers expressed via subscript
#                        (Ptr[T], Own[T], Optional[T], Readonly[T], tuple[T1,T2],
#                        Array[T, N], ...), qualified names (Outer.Inner), type
#                        parameters, Self, None. Integer args (Array[T, N])
#                        sit alongside type args.
#   - TpyUnionRef      : T | U | ... (Python BinOp with BitOr).
#   - TpyCallableRef   : Callable[[P1, P2], R] or Fn[[P1, P2], R] -- the
#                        list-shaped param group doesn't fit a uniform args
#                        tuple.
#   - TpyLiteralRef    : Literal[v1, v2, ...] where the args are values, not
#                        types.

@dataclass(frozen=True)
class TpyTypeRef:
    """Named type reference with optional type arguments.

    `name` is the raw source identifier, possibly dotted for qualified
    references ("Outer.Inner", "module.Name"). Resolution (primitive lookup,
    builtin/user registry lookup, type-parameter substitution, enum/record
    qname minting) happens in sema.
    """
    name: str
    args: tuple['ResolverInputNode | int', ...] = ()
    loc: SourceLocation | None = None
    # Spelled inside a string annotation (`x: "m.Item"`): CPython does not
    # evaluate it at import.
    quoted: bool = field(default=False, compare=False)


@dataclass(frozen=True)
class TpyUnionRef:
    """Union-syntax type reference: T | U | ..."""
    members: tuple['ResolverInputNode', ...]
    loc: SourceLocation | None = None


@dataclass(frozen=True)
class TpyCallableRef:
    """Callable[[P1, P2], R] or Fn[[P1, P2], R]."""
    kind: Literal["Callable", "Fn"]
    params: tuple['ResolverInputNode', ...]
    return_type: 'ResolverInputNode'
    loc: SourceLocation | None = None


@dataclass(frozen=True)
class TpyLiteralRef:
    """Literal[v1, v2, ...] -- values, not types."""
    values: tuple[LiteralValue, ...]
    loc: SourceLocation | None = None


@dataclass(frozen=True)
class TpyResolvedRef:
    """A type already resolved, standing in a written annotation for the
    `_` its declaration's value filled (`TypeResolver.resolve_written`):
    the resolver takes it as the type a source spelling of it would give
    in that slot."""
    type: TpyType
    loc: SourceLocation | None = None


@dataclass(frozen=True, eq=False)
class WrittenAnnotation:
    """A declaration's annotation as written when it holds a `_` its value
    fills, with what resolving it read: the type parameters in `scope`,
    whether a class body admits a bare `ClassVar`, and each `_` (or the
    bare `Final` / `ClassVar` argument) it holds with the hole it resolved
    to, and the resolver of the module that wrote it. Its `resolve_written`
    resolves it again, each hole filled, as the spelled annotation."""
    ref: 'ResolverInputNode'
    scope: dict[str, TypeParamKind]
    class_body: bool
    holes: tuple[tuple['TpyTypeRef', TypeHole], ...]
    home: 'TypeResolver'


@dataclass(frozen=True)
class TpyInferFromDefaultRef:
    """Pending marker used by the parser on a FieldInfo whose type could
    not be inferred from its default-value expression at parse time
    (e.g. `Red = auto()` in a class whose `Enum` base was shadowed).

    Emitted instead of raising "Cannot infer type for field 'X'" at parse
    time so that any sema-time base resolution errors on the enclosing
    record fire first. The post-parse `resolve_refs` pass handles this
    node explicitly in the field loop and surfaces the inference error
    as a SemanticError only when base resolution has already succeeded.
    """
    loc: SourceLocation | None = None


def quoted_ref(ref: 'ResolverInputNode') -> 'ResolverInputNode':
    """`ref` with every named ref in it marked `quoted`."""
    ref = _with_parts(ref, quoted_ref)
    return replace(ref, quoted=True) if isinstance(ref, TpyTypeRef) else ref


def ref_at(ref: 'ResolverInputNode',
           loc: 'SourceLocation') -> 'ResolverInputNode':
    """`ref` standing at `loc`, with every ref in it."""
    return replace(_with_parts(ref, lambda part: ref_at(part, loc)), loc=loc)


def _with_parts(ref: 'ResolverInputNode',
                fix: 'Callable[[ResolverInputNode], ResolverInputNode]'
                ) -> 'ResolverInputNode':
    """`ref` with `fix(r)` for each ref `r` directly in it."""
    if isinstance(ref, TpyTypeRef):
        return replace(ref, args=tuple(
            a if isinstance(a, int) else fix(a) for a in ref.args))
    if isinstance(ref, TpyUnionRef):
        return replace(ref, members=tuple(fix(m) for m in ref.members))
    if isinstance(ref, TpyCallableRef):
        return replace(ref, params=tuple(fix(p) for p in ref.params),
                       return_type=fix(ref.return_type))
    # A literal names nothing; a resolved type was looked up already.
    return ref


# ResolverInputNode is the subset of TypeRefNode that TypeResolver.resolve
# accepts: four parser-walker outputs (named ref, union, callable, literal)
# and the resolved type a filled `_` stands as. TpyInferFromDefaultRef is
# NOT a resolver input -- it's a field-storage marker that sema catches
# explicitly before calling the resolver.
type ResolverInputNode = (TpyTypeRef | TpyUnionRef | TpyCallableRef
                          | TpyLiteralRef | TpyResolvedRef)
type TypeRefNode = ResolverInputNode | TpyInferFromDefaultRef


# AST node types for TurboPython

# What the compiler itself may set on a node beside its fields while a macro
# runs: the macro boundary's marks and the class swap.
_MARKS = frozenset(("_tpyc_given", "_tpyc_home", "_tpyc_origin", "_built",
                    "helper_use", "__class__"))


class _Node:
    """A parse node a macro can reach: its attributes are the fields of its
    class, and a macro setting any other is refused at the assignment."""
    __slots__ = ()

    def __setattr__(self, name: str, value: object) -> None:
        if (MACRO_NAME.get() and name not in type(self).__dataclass_fields__
                and name not in _MARKS):
            kind = type(self).__name__.removeprefix("Tpy")
            raise MacroMisuseError(
                f"macro '{MACRO_NAME.get()}' sets '{name}', which is no field "
                f"of {kind}; keep a macro's own data in its module")
        super().__setattr__(name, value)


class _Handed(_Node):
    """A node a macro may be handed. `_tpyc_given`: what it was then, which
    `_deep_copy` gives a copy its own of. `_tpyc_home`: where a name of a
    default is written, which every copy shares."""
    __slots__ = ("_tpyc_given", "_tpyc_home")

    def __getstate__(self) -> Any:
        home = getattr(self, "_tpyc_home", None)
        return (vars(self) if home is None
                else (vars(self), {"_tpyc_home": home}))


class Home(Shared):
    """Where a name of a default is written, one per name: its module's
    context, the class whose body holds it, and its location there. A copy
    not resolved yet is resolved there, wherever it is placed
    (`registration.resolve_default`)."""
    __slots__ = ("ctx", "cls", "at")

    def __init__(self, ctx: Any, cls: str, at: 'SourceLocation | None') -> None:
        self.ctx = ctx
        self.cls = cls
        self.at = at


def home_of(node: object) -> Home | None:
    """Where the name `node` starts with (`Lim` of `Lim.RED`), one of a
    default, is written, if a macro was handed it."""
    while isinstance(node, (TpyFieldAccess, TpyMethodCall)):
        node = node.obj
    return getattr(node, "_tpyc_home", None)


@dataclass
class TpyExpr(_Handed):
    """Base class for expressions."""
    loc: SourceLocation | None = field(default=None, kw_only=True)
    # Set by sema (`iter_loans.record_iteration_pull`): a step of iterating
    # this source may run TPy code, a call no node kind shows.
    pull_runs_code: bool = field(default=False, kw_only=True)
    # Set by sema (`sema.truth`) on a node that tests a value's truth: the
    # TPy expression CPython's truth test of that value evaluates.
    truth_test: 'TruthTest | None' = field(default=None, kw_only=True,
                                           compare=False)
    # Set by sema on a value boxed into an `Any`: the truth test the box
    # runs on it when tested.
    boxed_truth: 'TruthTest | None' = field(default=None, kw_only=True,
                                            compare=False)
    # On a written field or parameter default's root: the declaration that
    # owns its one judgment (`sema.default_judge`), shared by every copy.
    default_decl: 'DefaultDecl | None' = field(default=None, kw_only=True,
                                               compare=False)

    # The `None` literal: a default building no recursive alias's wrapper,
    # asked by the default rule in `typesys`, which the parse nodes import.
    spells_none: ClassVar[bool] = False

    def children(self) -> list['TpyExpr']:
        """Return child expression nodes for generic tree walking."""
        return []


@dataclass(eq=False)
class TruthTest:
    """The truth test CPython runs on one use of a value, as the TPy
    expression it evaluates (`sema.truth`): `test` over `subject`, a
    compiler-bound name of the tested value's type at its declared access.
    `place` is the operand itself where it is a stored place the test may
    read again, and `test` is spelled over it. Any other value (an element,
    a boxed payload, a value read once) is the parameter `subject` of
    `callback`, the lambda whose body is `test`. The leaf dunder calls in
    `test` are analyzed as the explicit calls they are; a TypeError CPython
    raises is a `TpyTruthRaise` in the arm that raises it.

    `always_true`: the class has no truth dunder, the value is true (its
    operand still evaluated). `builtin_base`: the class derives a builtin
    whose own operation is its truth, run by the runtime (`test` is
    None)."""
    subject: 'TpyName'
    subject_type: 'TpyType'
    test: 'TpyExpr | None'
    # The node whose value is tested (None: an element of an iterable).
    operand: 'TpyExpr | None' = None
    # The operand's type the test was built for: a step met again at that
    # type keeps the test.
    source_type: 'TpyType | None' = None
    place: 'TpyExpr | None' = None
    callback: 'TpyLambda | None' = None
    always_true: bool = False
    builtin_base: 'TpyType | None' = None
    # The builtin base's operation runs on the base's storage (a binding's
    # host type has members of its own), not on the value as it is.
    base_projected: bool = False
    # A boxed payload's class's `__index__`, the box's integer read of it.
    index_callback: 'TpyLambda | None' = None


if TYPE_CHECKING:
    from ..coercions import Coercion
    from ..outer_names import Target
    from ..run_bindings import ModuleBindings
    from ..sema.arg_binding import ArgBinding
    from ..holders import Holder
    from ..sema.context import LoanInfo
    from ..sema.storage_walk import StorageKey
    from ..symbol_binding import SymbolBinding
    from ..namespace import NameBinding
    from ..typesys import (FunctionInfo, PropertyInfo, RecordInfo,
                           ResolvedBinop, ResolvedUnaryop)


@dataclass
class TpyIntLiteral(TpyExpr):
    """Integer literal."""
    value: int


@dataclass
class TpyFloatLiteral(TpyExpr):
    """Floating point literal."""
    value: float


@dataclass
class TpyStrLiteral(TpyExpr):
    """String literal."""
    value: str


@dataclass
class TpyBytesLiteral(TpyExpr):
    """Bytes literal (b"...")."""
    value: bytes


# F-string conversion codes (from CPython's ast module)
FSTRING_CONV_NONE = -1
FSTRING_CONV_STR = 115    # !s
FSTRING_CONV_REPR = 114   # !r
FSTRING_CONV_ASCII = 97   # !a


@dataclass(frozen=True)
class FormatSpecFields:
    """A format spec's fields: [[fill]align][sign][#][0][width][.precision]
    [type] (a grouping option is a parse error)."""
    fill: str | None
    align: str | None
    sign: str | None
    alt: bool
    zero: bool
    width: int | None
    precision: int | None
    type: str


@dataclass
class TpyFStringValue(_Handed):
    """Formatted expression inside an f-string: {expr:spec}."""
    expr: TpyExpr
    conversion: int = FSTRING_CONV_NONE
    format_spec: str | None = None
    # The parser's reading of `format_spec`, None when there is no spec.
    format_spec_fields: 'FormatSpecFields | None' = None


@dataclass
class TpyFString(TpyExpr):
    """F-string: f"text {expr:spec} more text"."""
    parts: list[str | TpyFStringValue]

    def children(self) -> list[TpyExpr]:
        return [p.expr for p in self.parts if isinstance(p, TpyFStringValue)]


@dataclass
class TpyBoolLiteral(TpyExpr):
    """Boolean literal."""
    value: bool


@dataclass
class TpyNoneLiteral(TpyExpr):
    """None literal."""
    spells_none: ClassVar[bool] = True


@dataclass
class DefaultReferent:
    """What a name in a parameter default (or a module constant a class
    constant's initializer reads) names in the scope it is written in, as
    CPython binds it once at the `def`: a module variable
    (`module_var`: its defining module and name), a class constant of the
    class whose body holds the `def` (`class_owner`), or, for a call's
    callee, the callee binding (`ctor`: a class, or a function such as a
    builtin a call built for it already resolved), which the call is
    dispatched on wherever it stands (`bound_callee`)."""
    module_var: tuple[str, str] | None = None
    class_owner: 'RecordInfo | None' = None
    ctor: 'NameBinding | None' = None
    # A read: whether the variable or class constant it reads is `Final`.
    final: bool = False
    # A callee: what it names where the default is written (`ctor` holds
    # the binding of the class or function, or of a static method's class).
    callee: 'DefaultCallee | None' = None


class DefaultCallee(Enum):
    """What the callee of a call in a default names where the default is
    written (`DefaultReferent.callee`)."""
    # A class: its call constructs one.
    CLASS = "class"
    # A function, a static method or a method: its call runs code.
    FUNCTION = "function"
    # Nothing: the call's own analysis reports the name.
    UNBOUND = "unbound"


def bound_callee(binding: 'NameBinding', spelled: str,
                 loc: 'SourceLocation | None') -> 'TpyName':
    """A callee dispatched on `binding` (`DefaultReferent.ctor`) under the
    display name `<spelled>`, a spelling no scope can bind, so no scope the
    call lands in resolves it again."""
    return TpyName(f"<{spelled}>",
                   default_referent=DefaultReferent(ctor=binding), loc=loc)


def callee_display(name: str) -> str:
    """How a diagnostic names a callee spelled `name`: a `bound_callee`'s
    `<module.name>` spelling by its Python name."""
    if name.startswith("<") and name.endswith(">"):
        return name[1:-1].rsplit(".", 1)[-1]
    return name


def is_bound_callee(e: 'TpyExpr') -> bool:
    """A callee `bound_callee` built: dispatched on its binding, it reads no
    name of any scope (its display spelling is no binding's)."""
    return (isinstance(e, TpyName) and e.default_referent is not None
            and e.default_referent.ctor is not None
            and is_bound_spelling(e.name))


# The parser judges a default by its shape; sema refuses with the same words
# a callee that shape admits but that names no class where it is written.
NON_CONSTANT_DEFAULT_MSG = (
    "Default parameter value must be a constant expression "
    "(literal, None, fixed-int constructor like int32(5), "
    "an enum member like Color.RED, or a Final[T] module constant)")


@dataclass
class TpyName(TpyExpr):
    """Variable reference."""
    name: str
    is_function_ref: bool = False  # Set by sema: name resolves to a function used as a value
    function_ref_info: 'FunctionInfo | None' = None  # Set by sema: resolved function for codegen
    function_ref_type_args: 'tuple[TpyType, ...] | None' = None  # Set by sema: inferred type args for generic function refs
    # Set by sema: a class name at a Callable/Fn slot stands for this
    # synthesized `lambda *a: C(*a)`; read it through `lambda_of`.
    factory_expansion: 'TpyLambda | None' = None
    # Set by sema on a name in a parameter default: what it names where the
    # default is written. Stamped on the default's own node, which every
    # holder of the expression shares (ParamInfo, init_params, protocol
    # signatures, TpyFunction.defaults).
    default_referent: DefaultReferent | None = None


_OP_SPELLINGS = {"div": "/", "!": "not", "&&": "and", "||": "or"}


def op_spelling(op: str) -> str:
    """How a diagnostic spells an operator: the parser keys true division as
    `div` to keep it apart from `//`, and `not` / `and` / `or` by their C++
    spellings."""
    return _OP_SPELLINGS.get(op, op)


class SelectUse(Enum):
    """How a truth test reaches an `and` / `or` / ternary (sema, where the
    test is analyzed)."""
    # The test distributes over the operands (an `if` head, `bool(...)`, a
    # `not` operand): each reached operand is tested once, and the node
    # needs no one value type. A ternary keeps its value, tested once.
    TRUTH = "truth"
    # A ternary whose arms are tested each on its own (an arm with a truth
    # test of its own, or arms with no one value type), the ternary a bool.
    TESTED = "tested"


class NoneUseKind(Enum):
    """The operation a runtime None check guards, which picks CPython's
    exception and message for a None value."""
    ATTR = "attr"          # AttributeError: attribute read / write / method lookup
    SUBSCRIPT = "item"     # TypeError: not subscriptable
    OPERAND = "operand"    # TypeError: an operator's operand (binary or unary)
    CALL = "call"          # TypeError: not callable


@dataclass(frozen=True)
class NoneUse:
    """A None check sema could not prove away, decided where sema warns
    *Potential None access*: the operation and the short parts of its
    message -- the attribute name, or the operator's source spelling and
    the other operand's Python type name (`other` None for a unary operator,
    `none_left` the side the checked operand is on). The runtime composes
    the message from these.

    `through_ptr` marks a `Ptr` auto-deref check: a pointer is not an
    Optional, so the Optional-access gates (`needs_optional_runtime_check`)
    do not see it, but its check renders the same."""
    kind: NoneUseKind
    attr: str | None = None
    op: str | None = None
    other: str | None = None
    none_left: bool = True
    through_ptr: bool = False


class NoneChecked:
    """A node whose access sema may guard with a None check (`none_use`)."""
    none_use: NoneUse | None

    @property
    def needs_optional_runtime_check(self) -> bool:
        """The access is an unproven Optional one (a `Ptr` deref aside)."""
        return self.none_use is not None and not self.none_use.through_ptr


@dataclass
class TpyBinOp(TpyExpr):
    """Binary operation."""
    left: TpyExpr
    op: str  # '+', '-', '*', '/', '%', '==', '!=', '<', '>', '<=', '>='
    right: TpyExpr
    resolved_binop: 'ResolvedBinop | None' = None  # Set by sema for builtin ops
    resolved_contains: 'FunctionInfo | None' = None  # Set by sema for 'in'/'not in' with __contains__
    # Set by sema with `resolved_contains`: the call `right.__contains__(left)`
    # the test is, carrying the winner substituted at the receiver as an
    # explicit call does; its write and lend facts are committed either way.
    # Not a child: its operands are this node's.
    contains_call: 'TpyMethodCall | None' = None
    # Set by sema with `contains_call`: the test lowers as that call (the
    # needle received as its argument), else as the binding's own lookup
    # (the needle passed as written, unconverted).
    contains_by_call: bool = False
    typed_dict_in_field: str | None = None  # Set by sema: "key" in TypedDict -> field presence check
    typed_dict_in_always_true: bool = False  # Set by sema: total=True field, fold to True
    optional_safe_eq: bool = False  # Set by sema: ==/!= with Optional value-type operand(s)
    # Set by sema: `is` / `is not` between two objects, which compares their
    # addresses: each operand's object type (left, right).
    identity_pointees: 'tuple[TpyType, TpyType] | None' = None
    int_enum_coercion: 'NominalType | None' = None  # Set by sema: IntEnum arithmetic coerced to underlying type
    divisor_non_zero: bool = False  # Set by sema: divisor provably non-zero, skip div-zero check
    # Set by sema on a chained comparison's synthetic pairs past the first:
    # the right operand runs only if the preceding compare passed, while the
    # left is the previous pair's right and has already evaluated.
    cond_right: bool = False
    # Set by sema on every analysis: the None check each operand takes, an
    # unproven value Optional consumed as its inner value.
    none_left: NoneUse | None = None
    none_right: NoneUse | None = None

    # Set by the parser on an `and` / `or` whose left operand is the
    # previous step of the same source chain (`a or b or c`, not
    # `(a or b) or c`): CPython tests each operand of one chain once.
    bool_group_cont: bool = False
    # Set by sema on an `and` / `or` a truth test reaches (`SelectUse`);
    # None: a value select.
    select_use: 'SelectUse | None' = field(default=None, repr=False,
                                           compare=False)

    def children(self) -> list[TpyExpr]:
        return [self.left, self.right]


@dataclass
class TpyChainedCompare(TpyExpr):
    """Chained comparison: a < b < c desugars to (a < b) and (b < c)."""
    left: TpyExpr
    ops: list[str]
    comparators: list[TpyExpr]
    # Set by sema: synthetic TpyBinOp for each comparison pair
    pairs: list['TpyBinOp'] | None = None

    def children(self) -> list[TpyExpr]:
        return [self.left] + self.comparators


@dataclass
class TpyUnaryOp(TpyExpr):
    """Unary operation."""
    op: str  # '-', 'not'
    operand: TpyExpr
    resolved_unaryop: 'ResolvedUnaryop | None' = None  # Set by sema for builtin ops
    # Set by sema on every analysis: the operand's None check (see TpyBinOp).
    none_operand: NoneUse | None = None

    def children(self) -> list[TpyExpr]:
        return [self.operand]


@dataclass
class TpyTypeParamConstruct(TpyExpr):
    """Default-construction of a type parameter: `T()` as a default value.
    The parser builds none; the THIR lowering's arms still name it."""
    param_name: str


@dataclass
class TpyVarargPack(TpyExpr):
    """Pack of variadic arguments at a call site (created by sema, not parser).

    Represents the trailing args that get packed into a Span[readonly[T]] for
    a *args: T parameter.
    """
    args: list[TpyExpr]
    element_type: TpyType

    def children(self) -> list[TpyExpr]:
        return list(self.args)


@dataclass
class TpyStarUnpack(TpyExpr):
    """Star unpacking at a call site: f(*expr). Created by parser for *expr in calls."""
    expr: TpyExpr

    def children(self) -> list[TpyExpr]:
        return [self.expr]


class ResultForm(Enum):
    """What one call to a borrow-declared binding hands back
    (`TpyCallLike.result_form`)."""
    # Not a borrow-declared call: the callee's own convention answers.
    NOT_DECLARED = "not_declared"
    # A borrow of storage that outlives the call: holdable by reference.
    BORROW = "borrow"
    # A reference into the operands valid for the statement only (one of
    # them is a temporary, or the step of the caller's iterator): written in
    # place, held only as a copy.
    REFERENCE_VALUE = "reference_value"
    # The C++ hands back a copy (the callee walked a source that is not a
    # container with an iterator of its own, gone at the return).
    COPY = "copy"
    # A value-shaped result (a number, a `str`, an Optional / union / tuple
    # of values) handed back by value: nothing is lent, and nothing CPython
    # would share is copied.
    VALUE = "value"

    @property
    def is_declared(self) -> bool:
        """Sema stamped the form from the callee's lend contract
        (`CallAnalyzer.stamp_result_borrow`), which then says what the
        result lends rather than the declared return alone."""
        return self is not ResultForm.NOT_DECLARED

    @property
    def is_fresh(self) -> bool:
        """The result is a fresh value to every holder."""
        return self in (ResultForm.REFERENCE_VALUE, ResultForm.COPY,
                        ResultForm.VALUE)

    @property
    def by_value(self) -> bool:
        """The C++ result is a value the caller owns, not a reference."""
        return self in (ResultForm.COPY, ResultForm.VALUE)

    @property
    def from_operand(self) -> bool:
        """The result is a lent operand, or a copy of one: a declared
        verdict that relates the result to the call's operands."""
        return self in (ResultForm.BORROW, ResultForm.REFERENCE_VALUE,
                        ResultForm.COPY)

    @property
    def copies_operand(self) -> bool:
        """A fresh result made from a lent operand, which a holder copies."""
        return self in (ResultForm.REFERENCE_VALUE, ResultForm.COPY)


def _relaid_deepcopy(self, memo):
    """A deep copy of a call is a new analysis site: it
    is written with what the call was written with, never with a layout an
    analysis committed (`relaid_copy`)."""
    # Lazy: sema imports this module; the copy reads the call's binding.
    from ..sema.arg_binding import relaid_copy
    return relaid_copy(self, lambda e: copy.deepcopy(e, memo),
                       lambda v: copy.deepcopy(v, memo), memo)


class MacroSite:
    """What the call-macro expander found at a call (`TpyCallLike.site`).
    `saves_operands`: it holds the call's operands, after expansion and
    before analysis, saved anew when a macro hands the call over
    (`take_over`)."""
    saves_operands: ClassVar[bool] = False


@dataclass
class TpyCallLike(TpyExpr):
    """A call whose result sema may stamp a borrow-or-value verdict: a free
    call (`TpyCall`) or a method call (`TpyMethodCall`). The verdict and the
    argument binding live here; every other call fact stays on its own node
    kind."""
    # The binding the last analysis committed (`ArgBinding`, set by sema):
    # once committed, `args` is laid out in parameter order and the call as
    # written is read back through it (`source_view`).
    binding: 'ArgBinding | None' = field(default=None, kw_only=True,
                                         compare=False, repr=False)
    # Set by sema on a call to a bodyless binding that declares which
    # arguments its result borrows (a `result=` "borrow" / "element");
    # NOT_DECLARED for every other call. Recomputed on each analysis of the node, never re-derived
    # downstream.
    result_form: ResultForm = field(default=ResultForm.NOT_DECLARED,
                                    kw_only=True)
    # With a fresh form (REFERENCE_VALUE / COPY): some lent argument is still
    # reached by the program (a named object, a handle or view into such
    # storage), so a sink that HOLDS the fresh value copies an object CPython
    # would alias -- the owning sinks and the local binding warn. False when
    # every lent argument is a fresh owner, where nothing can tell the copy
    # apart.
    copy_observable: bool = field(default=False, kw_only=True)
    # With a COPY form: the lent argument (receiver included) whose own
    # verdict made the call copy -- an element source walked through an
    # iterator of the callee's own; None otherwise.
    copying_operand: 'TpyExpr | None' = field(default=None, kw_only=True,
                                              compare=False, repr=False)
    # Set by the call-macro expander (`sema.call_expander`): what the
    # site's callee was found to be before analysis -- a resolver macro,
    # a failed macro expansion holding its diagnostics, a call to a helper
    # an expansion emitted; None for any other call.
    site: MacroSite | None = field(default=None, kw_only=True, compare=False,
                                   repr=False)

    __deepcopy__ = _relaid_deepcopy

    @property
    def call_display(self) -> str:
        """How a diagnostic names the call: `'max(...)'`, `'get(...)'`."""
        raise NotImplementedError


@dataclass
class TpyCall(TpyCallLike):
    """Function or constructor call.

    For generic function calls like first[int32](items):
    - type_args stores the explicit type arguments (e.g., (int32,))
    - inferred_type_args is set by sema for codegen (resolved from inference or explicit)
    """
    func: TpyExpr  # TpyName for simple calls; arbitrary TpyExpr for expression callees
    args: list[TpyExpr]
    # Between parse and the post-parse resolve_refs pass,
    # call_type and type_args may hold TypeRefNode in place of TpyType.
    # All readers post-pre-pass see TpyType.
    call_type: 'TpyType | TypeRefNode | None' = None  # For generic instantiation like MyContainer[T, N]()
    type_args: 'tuple[TpyType | TypeRefNode | None, ...]' = ()  # Explicit type args for generic function calls: func[T](args)
    inferred_type_args: tuple[TpyType, ...] | None = None  # Set by sema for generic function calls
    type_args_parse_error: str | None = None  # Set if subscript had args that couldn't be parsed as types
    subscript_callee: 'TpyExpr | None' = None  # Set by parser: fns[0](args) -> stores TpySubscript(fns, 0) for sema fallback
    kwargs: dict[str, TpyExpr] = field(default_factory=dict)  # Keyword arguments (limited support)
    double_star_unpack: 'TpyExpr | None' = None  # **expr unpacking at call site
    resolved_import: tuple[str, str] | None = None  # Set by parser: (module, name) for resolved imports
    resolved_function_info: FunctionInfo | None = None  # Set by sema for resolved function overloads
    enum_from_value: NominalType | None = None  # Set by sema for enum value lookup: Color(0)
    isinstance_var: str | None = None        # Set by sema: the name an isinstance narrows (a bare-name or walrus-target subject), None for any other subject
    isinstance_type: TpyType | None = None   # Set by sema on EVERY isinstance call: resolved type being checked for
    # Set by sema: a static isinstance answer whose subject is not a bare
    # name, so the subject still evaluates (once) before the constant.
    isinstance_fold: bool | None = None
    # Set by sema: the declared type of a walrus-target narrowing key.
    isinstance_key_type: TpyType | None = None
    isinstance_is_protocol: bool = False     # Set by sema: protocol isinstance (if constexpr)
    isinstance_type_param: bool = False      # Set by sema: subject is a non-poly class-bounded type param -> compile-time tpy::isinstance_static
    cast_target_type: TpyType | None = None  # Set by sema for typing.cast(T, x): the resolved target type
    cast_source_is_any: bool = False         # Set by sema for typing.cast: True iff source's static type is Any
    compile_time_assert: bool = False        # Set by sema for assert_send[T]()/assert_sync[T](): checked in sema, elided in codegen
    # Set by sema: the expression this call IS, lowered in its place -- a
    # @call_macro's replacement or a getattr/hasattr synth.
    macro_expansion: 'TpyExpr | None' = None
    dunder_call: 'TpyMethodCall | None' = None  # Set by sema: obj(args) -> obj.__call__(args)
    # Set by sema on `own_iter(x)`: the consuming `__iter__(self: Own[Self])`
    # of x's type the call is (`consuming_iter_of`), under x's type
    # arguments; x is given up to it.
    consuming_iter_fi: 'FunctionInfo | None' = None
    # D16 v1.5: try/catch lambda forms. Inner __getattr__ call is stored here;
    # codegen wraps it in a lambda that catches AttributeError.
    dyn_hasattr_call: 'TpyMethodCall | None' = None       # hasattr(obj, "name") -> bool
    dyn_getattr_default_call: 'TpyMethodCall | None' = None  # getattr(obj, "name", default) -> T
    dyn_setattr_call: 'TpyMethodCall | None' = None       # setattr(obj, name, v) -> obj.__setattr__(name, v)
    # Method-local type params marked representational (`Ptr[U] -> Ptr[T]` in
    # the callee body) whose substituted bound is @dynamic AND whose inferred
    # type arg is a structural conformer needing Adapter wrap. Set by sema
    # during call analysis; consulted by codegen to substitute the C++ template
    # arg `U -> Adapter<T_sub, U_sub>`. None when the call doesn't need any
    # substitution. Empty frozenset is never written -- absence is None.
    representational_subst_params: frozenset[str] | None = None

    @property
    def call_display(self) -> str:
        return f"'{callee_display(self.func.name) if isinstance(self.func, TpyName) else 'call'}(...)'"

    @property
    def func_name(self) -> str:
        """Name of the callee. Only valid when func is a TpyName (simple call)."""
        assert isinstance(self.func, TpyName), f"func_name on non-Name callee: {type(self.func).__name__}"
        return self.func.name

    @property
    def cast_operand(self) -> 'TpyExpr | None':
        """The argument a resolved `typing.cast(T, x)` hands back as it is,
        or None: a cast out of `Any` extracts a value instead. Every peel
        that steps over a coercion steps over it."""
        if (self.cast_target_type is not None and not self.cast_source_is_any
                and len(self.args) == 2):
            return self.args[1]
        return None

    @property
    def maybe_func_name(self) -> str | None:
        """Name of the callee, or None if the callee isn't a TpyName
        (subscript-callee `arr[0]()`, expression callee `(get())()` etc.).
        Use when probing whether a TpyCall targets a known free function
        without first narrowing the callee shape.
        """
        return self.func.name if isinstance(self.func, TpyName) else None

    def children(self) -> list[TpyExpr]:
        if self.macro_expansion is not None:
            return [self.macro_expansion]
        extra = [self.subscript_callee] if self.subscript_callee is not None else []
        if self.double_star_unpack is not None:
            extra.append(self.double_star_unpack)
        return [self.func] + list(self.args) + list(self.kwargs.values()) + extra


@dataclass
class TpyMethodCall(TpyCallLike, NoneChecked):
    """Method call on an object."""
    obj: TpyExpr
    method: str
    args: list[TpyExpr]
    kwargs: dict[str, TpyExpr] = field(default_factory=dict)
    double_star_unpack: 'TpyExpr | None' = None  # **expr unpacking at call site
    # Set by `sema.truth`: the receiver's value is also what the enclosing
    # `or` / `and` (the operator spelled) yields, so a consuming call on it
    # is refused.
    receiver_yielded: str | None = None
    resolved_import: tuple[str, str] | None = None  # Set by parser: (module, name) for resolved imports
    # Set by sema on a module-qualified constructor in a default
    # (`tpy.int64(5)`): the class it constructs where the default is written.
    default_referent: 'DefaultReferent | None' = None
    # May hold TypeRefNode pre-sema-pre-pass.
    type_args: 'tuple[TpyType | TypeRefNode | None, ...]' = ()  # Explicit type args for module.func[T](args) syntax
    type_args_parse_error: str | None = None  # Set if subscript had args that couldn't be parsed as types
    # Set by parser: the class as written, where the brackets are its own (`Base[3].m(self)`).
    receiver_type: 'TpyType | TypeRefNode | None' = None
    subscript_callee: 'TpyExpr | None' = None  # Indexed field alternative to an explicit generic method call
    is_static_call: bool = False  # Set by sema for ClassName.staticmethod() calls
    # Set by sema alongside is_static_call: the resolved owning record. Codegen
    # needs it when the receiver's spelling names no record itself (`cls`).
    static_call_owner: Optional['RecordInfo'] = None
    super_parent_type: Optional[TpyType] = None  # Set by sema for super().method() calls
    unbound_self_parent_type: Optional[TpyType] = None  # Set by sema for BaseN.method(self, ...) calls on an ancestor
    # Set by sema on a base-part call: the `self` it runs on. For
    # `BaseN.method(self, ...)` the written `self`, its first written
    # positional, out of `args` (`ArgBinding.receiver`); for
    # `super().method(...)` a `self` read standing for the proxy.
    explicit_receiver: 'TpyExpr | None' = field(default=None, compare=False,
                                                repr=False)
    # Set by sema on a parent-initializer call (`super().__init__(...)` /
    # `Base.__init__(self, ...)`): the direct base, as the child spells it in
    # its bases, whose C++ constructor runs the named `__init__` -- None when
    # no direct base does. The named class may sit past an `__init__`-less
    # direct base, which inherits the constructor.
    base_init_direct_base: Optional[TpyType] = None
    user_module_call: Optional[str] = None  # Set by sema for module.func() calls to user modules
    builtin_module_call: Optional[str] = None  # Set by sema for builtin module.func() calls (canonical module name)
    # Set by sema on every analysis: the receiver's None check, or a callable
    # field's callee check (`is_callable_field`).
    none_use: NoneUse | None = None
    resolved_function_info: FunctionInfo | None = None  # Set by sema for resolved method overloads
    # Set by sema: the receiver passes const so C++ runs the readonly variant
    # sema ranked (`pins_const_receiver`).
    const_receiver: bool = False
    inferred_type_args: tuple[TpyType, ...] | None = None  # Set by sema for generic builtin module calls
    deref_depth: int = 0  # Set by sema: number of __deref__ steps applied before method resolution
    # Set by sema past a deref chain (`deref_depth` > 0): the type the method
    # resolved on, which its receiver reaches through the chain.
    deref_receiver_type: Optional[TpyType] = None
    ptr_non_null: bool = False  # Set by sema: receiver is a provably non-null Ptr (or Ptr[readonly[T]])
    is_callable_field: bool = False  # Set by sema: method name is a Callable-typed field
    # Set by sema: the expression this call IS, lowered in its place -- a
    # @call_macro's replacement, or the constructor / `from_value` call of
    # the class or enum a dotted callee names (`m.Outer.Inner(5)`).
    macro_expansion: 'TpyExpr | None' = None
    typed_dict_get_field: str | None = None  # Set by sema: td.get("key") -> field access
    typed_dict_get_optional: bool = False  # Set by sema: total=False field, absent by default
    # See TpyCall.representational_subst_params for the contract.
    representational_subst_params: frozenset[str] | None = None

    @property
    def call_display(self) -> str:
        return f"'{self.method}(...)'"

    @property
    def receiver(self) -> TpyExpr:
        """The object the method runs on: `obj`, or for a base-part call
        (`super().m()`, `Base.m(self)`) the `self` it runs on."""
        return (self.explicit_receiver if self.explicit_receiver is not None
                else self.obj)

    def children(self) -> list[TpyExpr]:
        if self.macro_expansion is not None:
            return [self.macro_expansion]
        callee = self.subscript_callee if self.subscript_callee is not None else self.obj
        dstar = [self.double_star_unpack] if self.double_star_unpack is not None else []
        return [callee] + list(self.args) + list(self.kwargs.values()) + dstar


@dataclass
class TpyFieldAccess(TpyExpr, NoneChecked):
    """Field access on a value or pointer."""
    obj: TpyExpr
    field: str
    none_use: NoneUse | None = None  # Set by sema on every analysis: the receiver's None check
    deref_depth: int = 0  # Set by sema: number of __deref__ steps applied before field lookup
    # Set by sema past a deref chain (`deref_depth` > 0): the type the field
    # resolved on, which the receiver reaches through the chain.
    deref_receiver_type: Optional[TpyType] = None
    ptr_non_null: bool = False  # Set by sema: receiver is a provably non-null Ptr (or Ptr[readonly[T]])
    # Set by sema BEFORE the target of an assignment is analysed as a read:
    # the write position is the one place a property is not its getter, so
    # this access keeps the field-access node kind and the setter call is
    # built from the property it resolved (`resolved_property`).
    is_write_target: bool = False
    # Set by sema when the access resolves to a @property, with the
    # receiver's type arguments substituted into its accessors. A READ
    # consumes it immediately -- the node becomes the getter call -- so an
    # access still carrying it is a write target, and this is the fact the
    # setter call and the augmented-assignment reject key on.
    resolved_property: 'PropertyInfo | None' = None
    property_setter: bool = False  # Set by sema: assignment target is a property setter
    property_setter_call: 'TpyMethodCall | None' = None  # Set by sema: setter method call for codegen
    dyn_getattr_call: 'TpyMethodCall | None' = None  # Set by sema: __getattr__ fallback method call (D16)
    dyn_setattr_call: 'TpyMethodCall | None' = None  # Set by sema: __setattr__ fallback method call (D16)
    dyn_delattr_call: 'TpyMethodCall | None' = None  # Set by sema: __delattr__ fallback method call (D16)
    unbound_self_parent_type: Optional[TpyType] = None  # Set by sema for BaseN.field access on an ancestor subobject
    class_constant_owner: Optional['RecordInfo'] = None  # Set by sema: RecordInfo for ClassName.X class-constant access; codegen emits <cpp_qname>::<member>
    module_var_access: Optional[tuple[str, str]] = None  # Set by sema for `pkg.sub.X` variable access on a dotted module: (module_qname, var_name)
    native_field_name: Optional[str] = None  # Set by sema: the matched field's native_field() C++ rename (own-fields-first lookup, so a subclass redeclaration shadows an ancestor's rename)
    enum_member_of: Optional[TpyType] = None  # Set by sema: type-level enum member access (Color.RED); the enum NominalType
    # Set by sema: the class or enum this dotted path names (`m.Color` in
    # `m.Color.RED`), when a member is read off it; it is no storage.
    names_type: 'SymbolBinding | None' = None
    # Set by sema: a dotted class (`m.Outer.Inner`) at a Callable/Fn slot
    # stands for this synthesized `lambda *a: C(*a)`; read it through
    # `lambda_of`.
    factory_expansion: 'TpyLambda | None' = None
    # Set by sema on a parameter default filled at a call whose own scope
    # cannot name the default's referent: the read is spelled entirely by
    # its stamp (`module_var_access` / `class_constant_owner` /
    # `enum_member_of`), and `obj` is a placeholder no scope binds, so the
    # node is a leaf.
    default_fill: bool = False
    # Set by sema on a stamped read in a default (`module_var_access` /
    # `class_constant_owner`): whether what it reads is `Final`.
    default_reads_final: bool = False

    @property
    def resolved_property_getter(self) -> 'FunctionInfo | None':
        prop = self.resolved_property
        return prop.getter if prop is not None else None

    @property
    def hidden_call(self) -> 'TpyMethodCall | None':
        """The user method this access dispatches to, if any.

        A `__getattr__`/`__setattr__`/`__delattr__` access keeps the
        field-access node kind but renders as a method call, so a consumer
        reading the node kind alone sees an inert field read. Anything
        deciding whether a render may be duplicated or reordered has to ask
        here rather than infer from the node type. A property READ is not
        one of these: it becomes a `TpyMethodCall` outright, so the node
        kind answers for it.

        Covers the write slots too, though no current consumer can see an
        assignment target: this is the one enumeration, so it enumerates.
        A slot added to the node and not to this list silently un-vetoes
        whatever it feeds -- `test_hidden_call_covers_every_call_slot`
        (`tpyc/parse/test_nodes.py`) fails instead.
        """
        return (self.property_setter_call
                or self.dyn_getattr_call or self.dyn_setattr_call
                or self.dyn_delattr_call)

    def children(self) -> list[TpyExpr]:
        return [] if self.default_fill else [self.obj]


def name_path(expr: TpyExpr) -> list[str] | None:
    """The names of a dotted name chain (`m.Outer.Inner` ->
    `["m", "Outer", "Inner"]`), or None for any other expression."""
    parts: list[str] = []
    while isinstance(expr, TpyFieldAccess):
        parts.append(expr.field)
        expr = expr.obj
    if not isinstance(expr, TpyName):
        return None
    parts.append(expr.name)
    parts.reverse()
    return parts


def const_tuple_index(index: TpyExpr) -> int | None:
    """The compile-time index of a tuple subscript: an int literal or a
    negated one (still negative here), else None."""
    if isinstance(index, TpyIntLiteral):
        return index.value
    if (isinstance(index, TpyUnaryOp) and index.op == "-"
            and isinstance(index.operand, TpyIntLiteral)):
        return -index.operand.value
    return None


def lambda_of(expr: TpyExpr) -> TpyExpr:
    """`expr` as the callable value it stands for: the lambda sema
    synthesized for a class name used at a Callable/Fn slot, else `expr`."""
    if (isinstance(expr, (TpyName, TpyFieldAccess))
            and expr.factory_expansion is not None):
        return expr.factory_expansion
    return expr


def past_cast(expr: TpyExpr) -> TpyExpr:
    """`expr` under its `typing.cast` calls that hand back their argument
    as it is (`TpyCall.cast_operand`): the value it IS, which every peel
    over a coercion reads too."""
    while isinstance(expr, TpyCall) and expr.cast_operand is not None:
        expr = expr.cast_operand
    return expr


def is_property_getter_read(expr: TpyExpr) -> bool:
    """Whether `expr` is a `@property` read sema has already resolved.

    A property read IS its getter call, and sema makes it one
    (`become_method_call`), so the node kind no longer separates the two
    spellings -- the getter's own `FunctionInfo` does. A getter is pruned
    from the record's method table, so no user-spelled call can answer True
    here, and the same node answering twice is a RE-analysis, not a fresh
    one.
    """
    if not isinstance(expr, TpyMethodCall):
        return False
    fi = expr.resolved_function_info
    return fi is not None and fi.is_property_getter


def method_call_through(node: TpyFieldAccess, *, method: str,
                        args: list[TpyExpr],
                        fi: 'FunctionInfo') -> TpyMethodCall:
    """The call to `fi` that access `node` dispatches to (a property's getter
    or setter): it reaches the callee through the same hops as the field
    lookup did (a `Ptr` receiver's deref, a Deref wrapper's chain, an
    unproven Optional), so it carries exactly the markers `obj.method(...)`
    would, and the method-call arms spell them."""
    call = TpyMethodCall(obj=node.obj, method=method, args=args, loc=node.loc)
    call.resolved_function_info = fi
    call.deref_depth = node.deref_depth
    call.deref_receiver_type = node.deref_receiver_type
    call.ptr_non_null = node.ptr_non_null
    call.none_use = node.none_use
    return call


def become_method_call(node: TpyFieldAccess, *, method: str,
                       args: list[TpyExpr],
                       fi: 'FunctionInfo') -> TpyMethodCall:
    """Turn `node` INTO the method call it dispatches to, in place.

    Identity is the whole argument: every fact sema recorded while analysing
    the read is filed in an IdentityMap keyed on this object, so the type
    stamp, the loc and the narrowing facts all survive a change of kind that
    building a fresh node would strand. The AST dataclasses carry no
    `__slots__`, so the swap is the ordinary Python one, and no parent slot
    is written -- nothing walks the body.

    The receiver-shape markers transfer as `method_call_through` carries
    them.
    """
    call = method_call_through(node, method=method, args=args, fi=fi)
    return become(node, call)


def become(node: TpyExpr, new: TpyExpr) -> TpyExpr:
    """Turn `node` INTO `new` in place: every holder of `node` -- its parent
    slot, a consumer's local, a fact keyed on its identity -- holds `new`'s
    kind and fields from now on, with no parent slot written."""
    node.__dict__.clear()
    node.__dict__.update(new.__dict__)
    node.__class__ = type(new)
    return node


@dataclass
class TpyArrayLiteral(TpyExpr):
    """Array literal: [expr, expr, ...]"""
    elements: list[TpyExpr]

    def children(self) -> list[TpyExpr]:
        return list(self.elements)


class TupleElemCapture(IntEnum):
    """How a tuple literal element captures its value."""
    VALUE = 0       # T -- owned copy
    REF = 1         # T& -- mutable reference
    CONST_REF = 2   # const T& -- immutable reference


@dataclass
class TpyTupleLiteral(TpyExpr):
    """Tuple literal: (expr, expr, ...)"""
    elements: list[TpyExpr]
    # Set by sema: per-element capture mode
    elem_capture: list[TupleElemCapture] = field(default_factory=list)

    def children(self) -> list[TpyExpr]:
        return list(self.elements)


@dataclass
class TpyListRepeat(TpyExpr):
    """List repetition: [elements...] * count -> sequence repeated count times"""
    elements: list[TpyExpr]
    count: TpyExpr

    def children(self) -> list[TpyExpr]:
        return list(self.elements) + [self.count]


@dataclass
class TpyComprehensionGenerator(_Handed):
    """Single generator clause: for var in iterable [if cond]*"""
    var: str
    iterable: TpyExpr
    conditions: list[TpyExpr]
    unpack_vars: list[str | None] | None = None  # Phase 3: tuple unpacking
    const_loop_var: bool = False
    # Set by sema: the variable takes its own copy of the element -- the
    # clause may write its source while it is live
    # (`loop_frames.stamp_copy_verdicts`, read by the binding planner).
    copies_var: bool = False
    # Set by sema before the clause's body: the leaf paths of each step the
    # iteration hands over (`step_handover_paths`), as `TpyForEach` stamps
    # them; a sink moves a bare last-use target that owns its element.
    step_handover: frozenset[tuple[int, ...]] = frozenset()
    # Set by sema before the clause's body: the consuming `__iter__` a
    # source record is given up to (a fresh one, or a consuming-only name at
    # its last use); the clause steps the iterator it returns.
    consuming_iter_fi: 'FunctionInfo | None' = None
    # Set by sema at the ITER registration, as `TpyForEach` stamps it: the
    # source names storage no loan key can spell.
    iter_borrow_unplaceable: bool = False
    # Set by sema on an unpack clause: its head, the per-target unpack of
    # the clause variable (the step), stamped as a for head's is.
    head: 'TpyTupleUnpack | None' = None

    @property
    def targets(self) -> list[str]:
        """The names this clause binds."""
        if self.unpack_vars is not None:
            return [u for u in self.unpack_vars if u is not None]
        return [self.var]


def comp_clause_children(generators: 'list[TpyComprehensionGenerator]'
                         ) -> list[TpyExpr]:
    """Every clause's iterable and filters, in the order CPython evaluates
    them (clause 0's iterable first, each clause's filters before the next
    clause's iterable)."""
    out: list[TpyExpr] = []
    for gen in generators:
        out.append(gen.iterable)
        out.extend(gen.conditions)
    return out


@dataclass
class TpyListComprehension(TpyExpr):
    """List comprehension: [expr for var in iterable if cond ...], one clause
    per `for`."""
    element_expr: TpyExpr
    generators: list[TpyComprehensionGenerator]
    result_elem_type: 'TpyType | None' = None  # set by sema

    def children(self) -> list[TpyExpr]:
        return comp_clause_children(self.generators) + [self.element_expr]


@dataclass
class TpyDictComprehension(TpyExpr):
    """Dict comprehension: {key: value for var in iterable if cond ...}"""
    key_expr: TpyExpr
    value_expr: TpyExpr
    generators: list[TpyComprehensionGenerator]
    result_key_type: 'TpyType | None' = None  # set by sema
    result_value_type: 'TpyType | None' = None  # set by sema

    def children(self) -> list[TpyExpr]:
        return comp_clause_children(self.generators) + [self.key_expr, self.value_expr]


@dataclass
class TpyDictLiteral(TpyExpr):
    """Dict literal: {key: value, key: value, ...}"""
    keys: list[TpyExpr]
    values: list[TpyExpr]

    def children(self) -> list[TpyExpr]:
        return list(self.keys) + list(self.values)


@dataclass
class TpySetComprehension(TpyExpr):
    """Set comprehension: {expr for var in iterable if cond ...}"""
    element_expr: TpyExpr
    generators: list[TpyComprehensionGenerator]
    result_elem_type: 'TpyType | None' = None  # set by sema

    def children(self) -> list[TpyExpr]:
        return comp_clause_children(self.generators) + [self.element_expr]


@dataclass
class TpyGeneratorExpression(TpyExpr):
    """Generator expression: (expr for var in iterable if cond ...)"""
    element_expr: TpyExpr
    generators: list[TpyComprehensionGenerator]
    result_elem_type: 'TpyType | None' = None  # set by sema
    # Set by sema on the frame route: the generator function this expression
    # creates, and the analyzed reads of the enclosing names it takes as
    # reference captures (the function's params after its source, in order).
    frame_func: 'TpyFunction | None' = None
    frame_captures: 'tuple[TpyName, ...]' = ()
    # Captures something may REBIND between two pulls. A reference field
    # follows a rebind of a variable that lives in place; a local the enclosing
    # body keeps behind a pointer it re-seats has no such field to follow.
    frame_rebindable: 'tuple[str, ...]' = ()
    # A `range(...)` source's bounds: the function takes them by value as its
    # leading params and loops over a range of them, in place of a source.
    frame_range_args: 'tuple[TpyExpr, ...]' = ()
    # The call the expression IS, as borrow provenance asks it: the frame
    # function over the source (or range bounds) and the captures.
    frame_creation: 'TpyCall | None' = None
    # Set by the parser: the walruses this is the innermost generator
    # expression of whose target the enclosing scope (PEP 572's binding
    # scope) uses outside it: the frame writes that scope's variable.
    walrus_used_outside: 'tuple[TpyNamedExpr, ...]' = ()

    def children(self) -> list[TpyExpr]:
        return comp_clause_children(self.generators) + [self.element_expr]


@dataclass(eq=False)
class LambdaParamSite:
    """The binding site of one lambda parameter, which a read of it in the
    body resolves to. Sema decides, once every write through it is known
    (`resolve_loop_bindings`), whether the C++ formal binds const: the
    parameter's declared type keeps deciding everything else.

    `element_fed`: a truth test's callback is handed the tested value in
    its storage form here (an element of a container of Optionals, a boxed
    payload).

    `written`: the same decision's other half -- something writes through
    the parameter -- whatever its eligibility to bind const."""
    const_loop_var: bool = False
    element_fed: bool = False
    written: bool = False


@dataclass
class TpyLambda(TpyExpr):
    """Lambda expression: lambda x, y: x + y.

    Parameter types are inferred from context (Fn type hint) during sema.
    """
    param_names: list[str]
    body: TpyExpr
    inferred_param_types: list['TpyType'] = field(default_factory=list)
    inferred_return_type: 'TpyType | None' = None
    captured_names: list[str] = field(default_factory=list)
    # Set by sema: the captures that read the creating body's own binding,
    # not one a comprehension or lambda around the lambda makes.
    body_captures: tuple[str, ...] = ()
    captures_by_value: bool = False  # True for Callable context (captures escape)
    # Set by sema: the by-value captures the closure holds a value of its
    # own of (`capture_copies.CaptureCopy` DEFINITE or COST).
    owned_captures: frozenset[str] = frozenset()
    # Set by sema: `TpyNestedDef.escapes_without_parameter`. A lambda is
    # held where it is written, so this holds unless sema finds it is a
    # call's argument.
    escapes_without_parameter: bool = True
    # Set by sema: each parameter's binding site (`LambdaParamSite`).
    param_sites: list[LambdaParamSite] = field(default_factory=list)
    # Set by sema on the callback of a truth test (`TruthTest.callback`):
    # its parameter is the tested value as the test holds it, in the form a
    # function parameter of its type has.
    truth_callback: bool = False
    # Set by sema: capture-list FrameType for Send/Sync conversion checks
    frame_type: 'TpyType | None' = None

    def children(self) -> list[TpyExpr]:
        # Lambda creates its own scope; outer walks should not recurse into
        # the body. Lambda analysis in sema recurses into body explicitly.
        return []


@dataclass(eq=False)
class TpyTruthRaise(TpyExpr):
    """Built by `sema.truth`: the TypeError a truth test raises where
    CPython's does -- after `evaluated`, the code CPython runs first (a
    `__bool__` returning None is called, a property `__bool__` is read;
    None: nothing), `raise_call` raises it. Typed bool."""
    evaluated: TpyExpr | None
    raise_call: TpyExpr

    def children(self) -> list[TpyExpr]:
        return ([self.evaluated] if self.evaluated is not None
                else []) + [self.raise_call]


@dataclass(eq=False)
class TpyTruthResult(TpyExpr):
    """Built by `sema.truth`: the truth of dunder call `call`'s result, as
    CPython checks it for `dunder` (`__bool__`: a bool; `__len__` /
    `__index__`: an integer). Sema analyzes `call` and spells the check
    from the resolved call's result type (`checked`), which lowering
    renders."""
    call: TpyExpr
    dunder: str
    checked: 'TpyExpr | None' = None

    def children(self) -> list[TpyExpr]:
        return [self.checked if self.checked is not None else self.call]


@dataclass(eq=False)
class TruthArm:
    """One alternative of a union's truth test (`TpyUnionTruth`): `test`,
    over `formal` bound to the alternative `member` of the subject."""
    formal: 'TpyName'
    member: 'TpyType'
    test: TpyExpr


@dataclass(eq=False)
class TpyUnionTruth(TpyExpr):
    """Built by `sema.truth`: a union value's truth, its active
    alternative's -- each arm the test of one member, over that member of
    `subject` (a name). Typed bool."""
    subject: TpyExpr
    union: 'TpyType'
    arms: list[TruthArm]

    def children(self) -> list[TpyExpr]:
        return [self.subject] + [a.test for a in self.arms]


@dataclass
class TpySetLiteral(TpyExpr):
    """Set literal: {value, value, ...}"""
    elements: list[TpyExpr]

    def children(self) -> list[TpyExpr]:
        return list(self.elements)


@dataclass
class TpySlice(TpyExpr):
    """Slice expression: lower:upper or lower:upper:step."""
    lower: TpyExpr | None = None
    upper: TpyExpr | None = None
    step: TpyExpr | None = None  # reserved for future step support

    def children(self) -> list[TpyExpr]:
        return [x for x in (self.lower, self.upper, self.step) if x is not None]


class SubscriptDunder(Enum):
    """The dunder one form of a subscript calls: a read `t[k]`, a store
    `t[k] = v`, a `del t[k]` (an augmented `t[k] op= v` calls both the
    first two)."""
    GET = "__getitem__"
    SET = "__setitem__"
    DEL = "__delitem__"


@dataclass(frozen=True)
class SubscriptDunders:
    """The dunder variant each form of one subscript calls (`SubscriptDunder`),
    None for a form it does not call."""
    get: 'FunctionInfo | None' = None
    set: 'FunctionInfo | None' = None
    delete: 'FunctionInfo | None' = None

    _FIELDS = {SubscriptDunder.GET: "get", SubscriptDunder.SET: "set",
               SubscriptDunder.DEL: "delete"}

    def of(self, kind: SubscriptDunder) -> 'FunctionInfo | None':
        return getattr(self, self._FIELDS[kind])

    def stamped(self, kind: SubscriptDunder,
                fi: 'FunctionInfo') -> 'SubscriptDunders':
        return replace(self, **{self._FIELDS[kind]: fi})

    def __bool__(self) -> bool:
        return any(f is not None for f in (self.get, self.set, self.delete))


@dataclass
class TpySubscript(TpyExpr, NoneChecked):
    """Subscript indexing: obj[index]"""
    obj: TpyExpr
    index: TpyExpr  # TpySlice for slicing, other TpyExpr for single-index
    none_use: NoneUse | None = None  # Set by sema on every analysis: the receiver's None check
    enum_from_name: 'NominalType | None' = None    # Set by sema for Color["Red"] name lookup
    bounds_safe: bool = False  # Set by sema: index provably in [0, len(obj)), skip bounds check
    is_stepped_slice: bool = False  # Set by sema: slice has step (a[::2])
    # Set by sema: the key is a slice, written (`a[i:j]`) or a slice-typed
    # value (`a[s]`).
    slice_key: bool = False
    # Set by sema: the dunder variant each form of this subscript calls on a
    # record receiver (a class, library or `@native` record), resolved once
    # as the explicit `t.__getitem__(k)` / `__setitem__` / `__delitem__` call
    # is and substituted at the receiver's type args; read through `dunder`.
    dunders: SubscriptDunders = SubscriptDunders()
    # Set by sema with `dunders`: the key as written, before the variant's
    # conversion put on `index`; and on an augmented `t[k] op= v`, the key
    # as the `__setitem__` variant receives it -- the written key under that
    # variant's own conversion, so both reads evaluate it once.
    written_index: 'TpyExpr | None' = None
    setitem_index: 'TpyExpr | None' = None
    # Set by sema with `dunders`: the forms whose call passes the receiver
    # const so C++ runs the readonly variant sema ranked
    # (`pins_const_receiver`), each decided for its own variant.
    const_dunders: frozenset[SubscriptDunder] = frozenset()
    # Set by sema BEFORE the target of a plain assignment is analysed as a
    # read: `g[k] = v` calls `__setitem__` only, so the read-side analysis
    # must not credit a `__getitem__` call on the receiver.
    is_write_target: bool = False
    # Set where `t[k] op= v` is built (`TpyAugAssign`): its key is the
    # argument of both `__getitem__` and `__setitem__`.
    is_aug_target: bool = False
    typed_dict_field: str | None = None  # Set by sema: d["key"] on TypedDict -> field access
    typed_dict_optional: bool = False  # Set by sema: total=False field, needs runtime check

    def children(self) -> list[TpyExpr]:
        return [self.obj, self.index]

    def reset_dunders(self) -> None:
        """Clear what sema decided about the dunder calls: every analysis
        decides them afresh (an overload trial may have analyzed this node
        under a receiver the winner does not have), from the key as
        written."""
        if self.written_index is not None:
            self.index = self.written_index
        self.none_use = None
        self.dunders = SubscriptDunders()
        self.written_index = self.setitem_index = None
        self.const_dunders = frozenset()
        self.slice_key = self.is_stepped_slice = self.bounds_safe = False

    def dunder(self, kind: SubscriptDunder) -> 'FunctionInfo | None':
        """The dunder variant form `kind` of this subscript calls, as sema
        resolved it -- the explicit `t.__getitem__(k)` / `__setitem__` /
        `__delitem__` call's winner, substituted at the receiver; None for a
        tuple, a TypedDict field, an enum name lookup, a protocol receiver
        or a form this subscript is not."""
        return self.dunders.of(kind)

    @property
    def slice_function_info(self) -> 'FunctionInfo | None':
        """The slice variant this subscript calls: None unless its key is
        a slice, then the `__setitem__` winner of a slice store and the
        `__getitem__` winner of a slice read."""
        if not self.slice_key:
            return None
        return (self.dunders.set if self.is_write_target
                else self.dunders.get)


@dataclass
class TpyCoerce(TpyExpr):
    """Expression with an explicit coercion attached by semantic analysis."""
    expr: TpyExpr
    actual_type: TpyType
    expected_type: TpyType
    coercion: "Coercion"
    context_kind: str
    context_msg: str
    runtime_bigint: bool = False
    # Placed by the step of the node holding it (`coerce_expr`), which
    # decides it anew whenever it runs; one that is part of what a call is
    # written with (a value passed at a container's leaf) is not.
    by_step: bool = field(default=False, compare=False)

    def children(self) -> list[TpyExpr]:
        return [self.expr]


@dataclass
class TpyIfExpr(TpyExpr):
    """Ternary conditional expression: then_expr if condition else else_expr."""
    condition: TpyExpr
    then_expr: TpyExpr
    else_expr: TpyExpr
    # Set by sema on a ternary a truth test reaches (`SelectUse`); None: a
    # value.
    select_use: 'SelectUse | None' = field(default=None, repr=False,
                                           compare=False)

    def children(self) -> list[TpyExpr]:
        return [self.condition, self.then_expr, self.else_expr]


@dataclass
class TpyNamedExpr(TpyExpr):
    """Walrus operator: (x := expr)."""
    target: str
    value: TpyExpr
    # A walrus rebinding a name already bound is its binding statement
    # `target = value` (`walrus_binding_statement`), built by sema once.
    binding: 'TpyVarDecl | None' = field(default=None, repr=False,
                                         compare=False)
    # The read of `target` the walrus evaluates to after its binding
    # statement (`walrus_binding_read`).
    read: 'TpyName | None' = field(default=None, repr=False, compare=False)
    # Stamped by liveness: its statement reads `target` more than once, so
    # the binding is not the only reader of the old value in that
    # full expression.
    target_read_elsewhere: bool = field(default=False, repr=False,
                                        compare=False)
    # Stamped by liveness: names live where the walrus binds (after its
    # statement, and on entry to it for a compound one's body reads).
    live_names_after: 'frozenset[Holder] | None' = field(
        default=None, repr=False, compare=False)

    def children(self) -> list[TpyExpr]:
        return [self.value]


@dataclass
class TpyAwait(TpyExpr):
    """`await x` expression. Lowered by PR 3 (resumable-frame codegen)
    to a poll-and-park sequence on the operand's Awaitable[T] conformance.
    Sema rejects awaits outside an async def body.

    Sema attaches one of two resolution shapes:
    - `awaited_inline`: inline mode -- the operand is a direct call to a
      known async def, the one its `resolved_function_info` names.
      Codegen emits the sub-coroutine struct (named by that callee's
      `frame_cpp_name`) as a frame field via `std::optional<__coro_...>`
      and constructs it in place from the call's args.
      For async methods, `awaited_method_owner_type` carries the
      receiver's NominalType (including its type args) so the sub-coro
      struct can be uniquely named (`__coro_<Record>_<frame name>`, the
      frame name a set variant's own, e.g. `__coro_C_bump__str`) and
      qualified with the receiver's class-level template args.
    - `awaited_task_inner`: erased mode -- the operand has type
      `Task[T]`. Codegen emits the sub-future field as
      `std::optional<::tpy::Task<T>>` and moves the operand value in.
    Exactly one is set on a successfully-analyzed TpyAwait.

    For generic async defs (`async def f[T](...) -> T`), codegen reads
    the inferred type args off the operand call node directly
    (`value.inferred_type_args`) to qualify the sub-coro struct name as
    `__coro_<frame name><A, B>`. The await expression's substituted result
    type is recorded via the standard expression-type table.

    `suspension_index` is the ordinal (in source order) within the
    enclosing async def, used to name __sub_<i> fields and
    S_AFTER_AWAIT_<i> states.
    """
    value: TpyExpr
    awaited_inline: bool = field(default=False, kw_only=True)
    awaited_method_owner_type: 'NominalType | None' = field(default=None, kw_only=True)
    awaited_task_inner: 'TpyType | None' = field(default=None, kw_only=True)
    # Prebuilt-slot mode: the operand is a bound coroutine handle
    # (ConcreteCoroType local) -- the await polls the local's own frame
    # slot in place (no sub-future field, no allocation). Holds the name.
    awaited_prebuilt_slot: str | None = field(default=None, kw_only=True)
    suspension_index: int | None = field(default=None, kw_only=True)
    # The awaited coroutine's result is a borrow (pointer payload aliasing
    # caller-durable storage), per the callee's declared-return form. Set
    # by sema's await analysis; value_category / binding classification
    # read it instead of re-deriving the callee convention.
    await_result_is_borrow: bool = field(default=False, kw_only=True)

    def children(self) -> list[TpyExpr]:
        return [self.value]


class RebindStorage(Enum):
    """Where an rvalue rebind of a reference-typed name writes -- decided by
    sema's alias-rebind storage pass, consumed by the lowering. IN_PLACE:
    through the name into its current storage (the superseded object dies
    here, as under CPython). OWN: storage private to this site, because a
    live loan may still point at the current storage."""
    IN_PLACE = "in_place"
    OWN = "own"


class DeferredCapture(Enum):
    """How a finally-deferred `return <name>` holds the local across the
    chain -- decided by sema (`_mark_finally_deferred_return`), read by the
    lowering's recipe. OWN_STORAGE: `auto* p = &(name);` before, then
    `std::move(*p)`, which the return converts into the result (the result
    itself, or a member of a by-value Optional / union result,
    `holds_result_member`). POINTER_OPTIONAL: a pointer-repr Optional local
    into a storage Optional result, `auto* p = name;` then
    `::tpy::ptr_to_optional_move(p)`."""
    OWN_STORAGE = "own_storage"
    POINTER_OPTIONAL = "pointer_optional"


class TryTier(Enum):
    """How a `try` statement dispatches -- decided by sema's tier
    classification, read by the lowering and the resumable CFG. RETURN:
    ReturnException handlers, goto-based dispatch. THROW: ordinary
    handlers, a C++ try/catch. FINALLY_ONLY: no handlers, cleanup only."""
    RETURN = "return"
    THROW = "throw"
    FINALLY_ONLY = "finally_only"


@dataclass
class TpyStmt(_Node):
    """Base class for statements."""
    loc: SourceLocation | None = field(default=None, kw_only=True)

    def exprs(self) -> list[TpyExpr]:
        """Return direct child expressions for generic tree walking."""
        return []

    def surely_evaluated_exprs(self) -> list[TpyExpr]:
        """Those of `exprs()` evaluated whenever the statement runs: all of
        them, but where a statement kind says otherwise (an `assert`, a
        `match`)."""
        return self.exprs()

    def sub_bodies(self) -> list[list[TpyStmt]]:
        """Return sub-statement bodies for recursive walking."""
        return []


@dataclass
class MacroBlock:
    """What `ast.block` gives: statements and an optional result. No
    statement or expression itself, so it cannot stand in a tree; the
    expander makes a `TpyBlock` of the one a call macro returns."""
    stmts: list[TpyStmt]
    result: 'TpyExpr | None' = None


@dataclass
class TpyBlock(TpyStmt):
    """The statements of a call macro, run where its call stood: always
    entered, left at its end. With a result, the caller's own statement
    (the expression statement or the `return`), now holding the result, is
    the last one of `body`."""
    body: list[TpyStmt]
    macro: str
    # The call was the operand of a `return` and `macro` gives no value.
    returns_nothing: bool = False
    # Set by sema: True when a test or subject it decided left the end of
    # the block unreachable, as `TpyIf.decided` is for its arm.
    decided: bool | None = None

    @property
    def names(self) -> set[str]:
        """The names that end with the block: all that its statements bind,
        a temporary a desugar made of one included. Not a walrus target:
        only the caller writes one, in an argument."""
        out: set[str] = set()
        walk_body_stmts(self.body, lambda e: None,
                        lambda s: out.update(written_names(s, walrus=False)))
        return out

    def sub_bodies(self) -> list[list[TpyStmt]]:
        return [self.body]


class VarLinkage(Enum):
    """Linkage mode for global variable imports."""
    DEFAULT = "default"
    NATIVE = "native"           # C++ global import
    NATIVE_C = "native_c"       # C global import (extern "C")
    NATIVE_C_ARRAY = "native_c_array"  # C array global (extern "C" T name[])


@dataclass
class TpyVarDecl(TpyStmt):
    """Variable declaration with optional initializer.

    `type` may temporarily hold a TypeRefNode when emitted by the parser at
    annotation sites; the sema writer (`_analyze_var_decl`) calls
    `TypeOperations.resolve_type_ref` to produce a TpyType and writes it
    back in place. All downstream sema/codegen reads see only TpyType.
    """
    name: str
    type: Optional[TpyType | TypeRefNode]
    init: Optional[TpyExpr]
    linkage: VarLinkage = VarLinkage.DEFAULT
    native_name: str | None = None
    # TODO: is_final (and linkage) could be generalized into a modifiers set
    # (e.g. modifiers: set[str]) to avoid per-feature boolean fields
    is_final: bool = False  # Set by sema for Final[T] constant globals
    # A synthetic temp scoped to its enclosing init/function body -- never
    # promote it to a module global even at top level (set by the tuple-unpack
    # desugar for its hidden evaluate-all-then-bind temps).
    module_init_local: bool = field(default=False, kw_only=True)
    # A target bind of a tuple unpack, `x = __unpack_N_i` (the init names
    # the parser's temp holding the element).
    unpack_target: bool = field(default=False, kw_only=True)
    # The chained store (`a = b.x = v`) this is a target of, the same for
    # each of its targets; None for any other binding.
    chain: int | None = field(default=None, kw_only=True)
    # A temporary the parser or a desugar binds: the program's variable it
    # holds a value for (`b` for `__unpack_0_1` in `a, b = (x, y)`), or with
    # no variable to name, the target as written; what a diagnostic about the
    # temporary shows (`program_names`), stamped by `stamp_stands_for`.
    stands_for: str | None = field(default=None, kw_only=True)
    # Set by sema: union assignment narrowing facts for codegen
    then_type_facts: NarrowFacts = field(default_factory=NarrowFacts)
    # Stamped by liveness: names (and running loop iterators) still live
    # AFTER this statement (see analyze_last_uses). None means the liveness walk never reached this
    # node, where the alias-rebind pass stays silent.
    live_names_after: frozenset[Holder] | None = field(default=None, repr=False)
    # Stamped by sema on an rvalue REBIND of a reference-typed local -- the
    # sites the alias-rebind storage pass decides (see RebindStorage); read
    # by the lowering and the frame layout.
    rebind_storage: RebindStorage | None = field(default=None, repr=False)
    # The rebinding walrus this statement is the binding of, if any.
    walrus: 'TpyNamedExpr | None' = field(default=None, repr=False,
                                          compare=False, kw_only=True)
    # The annotation as written when it holds a `_`, resolved again once
    # the value fills it (`TypeResolver.resolve_written`).
    written_annotation: 'WrittenAnnotation | None' = field(
        default=None, repr=False, compare=False, kw_only=True)
    # Written as an assignment by a frontend or macro (the frontend IR's
    # `Assign`): it writes a binding that must already exist, so a name
    # nothing binds here is refused as a read of it would be, never made a
    # new local.
    rebinds_existing: bool = field(default=False, kw_only=True)
    # Where that assignment wrote the name, the place a diagnostic about the
    # binding it needs points to.
    target_loc: SourceLocation | None = field(
        default=None, repr=False, compare=False, kw_only=True)

    def exprs(self) -> list[TpyExpr]:
        return [self.init] if self.init else []

    @property
    def binds_value(self) -> bool:
        """Whether the declaration binds its name when it runs: not a bare
        annotation. Sema drops a `native_global`'s initializer once it has
        recorded its linkage."""
        return self.init is not None or self.linkage is not VarLinkage.DEFAULT


@dataclass
class TpyTupleUnpack(TpyStmt):
    """Tuple unpacking: a, b = expr. None in targets means discard (_)."""
    targets: list[str | None]
    value: TpyExpr
    # The head of a `for a, b in ...` loop: `value` is the synthetic
    # per-iteration holder the target was desugared into, fresh on every
    # iteration, so an `Own` element off it is consumed rather than
    # borrowed. Sema sets it off the enclosing `TpyForEach.is_tuple_unpack`,
    # so a macro-built loop head is marked like a parsed one.
    is_loop_head: bool = False
    # Set by sema at a loop head: its loop's `TpyForEach.loop_body_rebinds`.
    loop_body_rebinds: frozenset[str] = frozenset()
    # Set by sema at a loop head: the names rebound in the loop body or
    # anywhere else in the function.
    rebound_anywhere: frozenset[str] = frozenset()
    # Set by sema at a loop head: its loop's `TpyForEach.step_handover`.
    step_handover: frozenset[tuple[int, ...]] = frozenset()
    # Set by sema:
    target_types: list[TpyType] = field(default_factory=list)
    is_new: list[bool] = field(default_factory=list)
    is_owned: list[bool] = field(default_factory=list)
    is_ref: list[bool] = field(default_factory=list)
    is_const_ref: list[bool] = field(default_factory=list)
    # Set by sema on a for head: per target, it takes its own copy of the
    # element because the loop may write its source
    # (`loop_frames.stamp_copy_verdicts`).
    target_copies: list[bool] = field(default_factory=list)
    # A borrowed target the name is later rebound in: it binds a pointer
    # local, since a reference alias would write the rebind through.
    is_rebound: list[bool] = field(default_factory=list)
    # Stamped by liveness -- see TpyVarDecl.live_names_after.
    live_names_after: frozenset[Holder] | None = field(default=None, repr=False)
    # The parser's position of a written unpack among its module's: what
    # orders the hidden temps' numbers (`desugar_tuple_unpack`). None for a
    # quoted fragment's or a macro-built one.
    parse_seq: int | None = field(default=None, repr=False, compare=False,
                                  kw_only=True)
    # By target name: the type a macro gave the target (`annotate_local`),
    # declared on the target's lowered binding wherever a later macro
    # moved it.
    declared_types: dict[str, TpyType] = field(
        default_factory=dict, repr=False, compare=False, kw_only=True)

    def exprs(self) -> list[TpyExpr]:
        return [self.value]

    def literal_elements(self) -> 'list[TpyExpr] | None':
        """The elements of a tuple-literal RHS of matching arity -- an
        unpack `sema/desugar_tuple_unpack.py` lowers into one binding per
        target -- else None."""
        value = self.value
        if (self.is_loop_head or not isinstance(value, TpyTupleLiteral)
                or len(value.elements) != len(self.targets)):
            return None
        return value.elements

    def owns_target(self, i: int) -> bool:
        """Whether target `i` takes its element over (`is_owned`; a head
        sema has not stamped owns none)."""
        return i < len(self.is_owned) and self.is_owned[i]


@dataclass
class TpyAssign(TpyStmt):
    """Assignment to a field or an element. A name is bound by a
    `TpyVarDecl` alone (`assignment`)."""
    target: TpyExpr
    value: TpyExpr
    # As `TpyVarDecl.chain`.
    chain: int | None = field(default=None, kw_only=True)

    def exprs(self) -> list[TpyExpr]:
        return [self.target, self.value]


def assignment(target: TpyExpr, value: TpyExpr,
               loc: 'SourceLocation | None' = None) -> 'TpyVarDecl | TpyAssign':
    """The statement `target = value` written as an assignment: Python has
    one name binding, so a name target is the declaration that rebinds an
    existing binding."""
    if isinstance(target, TpyName):
        return TpyVarDecl(name=target.name, type=None, init=value,
                          loc=loc if loc is not None else target.loc,
                          rebinds_existing=True, target_loc=target.loc)
    return TpyAssign(target=target, value=value, loc=loc)


@dataclass
class AugHeldPart:
    """One part of `t[k] op= v` / `o.n op= v`'s target evaluated once.
    `receiver`: a field, element or method is read off it in place. Not
    frozen: a tree rewrite after sema (a settled number's conversion
    placeholder spliced out) updates `expr` with the tree."""
    expr: TpyExpr
    receiver: bool = False
    # The key as written, a value the statement creates, at a record
    # `__setitem__` taking its key by ownership: the setter consumes it.
    setter_consumes: bool = False


@dataclass
class TpyAugAssign(TpyStmt):
    """Augmented assignment (+=, -=, etc.)"""
    target: TpyExpr
    op: str
    value: TpyExpr
    resolved_binop: 'ResolvedBinop | None' = None  # Set by sema for builtin ops
    resolved_inplace: 'ResolvedBinop | None' = None  # Set by sema for in-place ops (__iadd__, __ior__, etc.)
    # Set by sema where the store receives the operation's result through a
    # conversion: a stand-in `target op value` node (which lowering supplies
    # the operation for) under that conversion -- a record subscript's
    # `__setitem__` value parameter, or the checked narrowing into any other
    # target (`x8 += 1` computes in the default int). Not a child.
    stored_value: 'TpyExpr | None' = None
    # Set by sema on a subscript or attribute target: the target parts the
    # statement evaluates once, ahead of the store, and reads by name
    # (`sema/aug_hold.py`), in evaluation order. Not children.
    hold_parts: 'tuple[AugHeldPart, ...]' = ()

    def __post_init__(self) -> None:
        if isinstance(self.target, TpySubscript):
            self.target.is_aug_target = True

    def exprs(self) -> list[TpyExpr]:
        return [self.target, self.value]


@dataclass
class TpyDelItem(TpyStmt):
    """Delete statement: del obj[key], obj2[key2], ..."""
    targets: list[TpySubscript]

    def exprs(self) -> list[TpyExpr]:
        return list(self.targets)


@dataclass
class TpyDelVar(TpyStmt):
    """Delete statement for local variables: del x, y, ..."""
    names: list[str]

    def exprs(self) -> list[TpyExpr]:
        return []


@dataclass
class TpyDelAttr(TpyStmt):
    """Delete statement for attributes: del obj.foo, obj2.bar, ... (D16 Phase 3)"""
    targets: list[TpyFieldAccess]

    def exprs(self) -> list[TpyExpr]:
        return list(self.targets)


@dataclass
class TpyExprStmt(TpyStmt):
    """Expression statement (e.g., function call)."""
    expr: TpyExpr

    def exprs(self) -> list[TpyExpr]:
        return [self.expr]


@dataclass
class TpyReturn(TpyStmt):
    """Return statement."""
    value: Optional[TpyExpr]
    # Set by sema: the analyzed type of the return expression (before coercion)
    value_type: Optional['TpyType'] = None
    # Set by sema: the value is a reference-type local whose storage an
    # enclosing finally body still reads. Codegen captures a borrow before
    # the inline finally chain and materializes (moves) the return value
    # after it, so finally mutations stay visible (CPython aliasing).
    finally_deferred_capture: bool = False
    # With the stamp on a returned name: that name, under the identity
    # coercions the return may wrap it in, and how the capture holds it.
    finally_deferred_name: Optional['TpyName'] = None
    finally_deferred_shape: Optional[DeferredCapture] = None
    # With the stamp on a returned tuple literal: the index paths of the
    # members that are such locals (each captured by pointer before the
    # chain); every other member is evaluated into a temporary there.
    finally_deferred_leaves: tuple[tuple[int, ...], ...] = ()

    def exprs(self) -> list[TpyExpr]:
        return [self.value] if self.value else []


def is_none_return(stmt: TpyReturn) -> bool:
    """Whether the return's operand is the None literal -- the canonical
    spelling of a bare `return` (every producer synthesizes it), so this is
    the ONE test for "this return names no value"; whether a None operand
    renders a value is decided by the return slot's type, not here."""
    v = stmt.value
    while isinstance(v, TpyCoerce):
        v = v.expr
    return v is None or isinstance(v, TpyNoneLiteral)


@dataclass
class TpyYield(TpyStmt):
    """Yield statement in a generator function."""
    value: TpyExpr

    def exprs(self) -> list[TpyExpr]:
        return [self.value]


@dataclass
class TpyAssert(TpyStmt):
    """Assert statement."""
    condition: TpyExpr
    message: TpyExpr | None = None
    # Set by sema: isinstance union narrowing facts that hold after a passing assert
    then_type_facts: NarrowFacts = field(default_factory=NarrowFacts)
    # Set by sema: the value its test always has (`sema.dead_arms`), None
    # when it varies; the arm it rules out is neither analyzed nor kept.
    decided: bool | None = None

    def surely_evaluated_exprs(self) -> list[TpyExpr]:
        # The message runs only when the test fails.
        return [self.condition]

    def exprs(self) -> list[TpyExpr]:
        result = [self.condition]
        if self.message:
            result.append(self.message)
        return result


@dataclass
class TpyIf(TpyStmt):
    """If statement."""
    condition: TpyExpr
    then_body: list[TpyStmt]
    else_body: list[TpyStmt]
    # Set by sema: isinstance union narrowing facts for codegen
    then_type_facts: NarrowFacts = field(default_factory=NarrowFacts)
    else_type_facts: NarrowFacts = field(default_factory=NarrowFacts)
    # Set by sema: the value its test always has (`sema.dead_arms`), None
    # when it varies; the arm it rules out is neither analyzed nor kept.
    decided: bool | None = None
    # Stamped by liveness -- see TpyVarDecl.live_names_after; a later `del`
    # of a name counts too. A decided test's live arm declares a name in
    # front of the `if` only when something after it names it.
    live_names_after: frozenset[Holder] | None = field(default=None, repr=False)

    def exprs(self) -> list[TpyExpr]:
        return [self.condition]

    def sub_bodies(self) -> list[list[TpyStmt]]:
        return [self.then_body, self.else_body]


@dataclass
class TpyWhile(TpyStmt):
    """While loop."""
    condition: TpyExpr
    body: list[TpyStmt]
    orelse: list[TpyStmt] = field(default_factory=list)
    # Set by sema: isinstance union narrowing facts for codegen
    then_type_facts: NarrowFacts = field(default_factory=NarrowFacts)
    # Set by sema: the value its test always has (`sema.dead_arms`), None
    # when it varies; the arm it rules out is neither analyzed nor kept.
    decided: bool | None = None

    def exprs(self) -> list[TpyExpr]:
        return [self.condition]

    def sub_bodies(self) -> list[list[TpyStmt]]:
        return [self.body, self.orelse]


class StepConversion(NamedTuple):
    """A `for` head's variable is wider than the numbers it iterates: each
    is converted from `actual` to `expected`, a widening that cannot fail."""
    actual: TpyType
    expected: TpyType


@dataclass
class TpyForEach(TpyStmt):
    """For-each loop over a collection."""
    var: str
    iterable: TpyExpr
    body: list[TpyStmt]
    orelse: list[TpyStmt] = field(default_factory=list)
    enum_iterable: 'NominalType | None' = None  # set by sema when iterating over enum type
    elem_type: 'TpyType | None' = None  # set by sema: resolved element type for codegen
    # Set by sema on a scalar head; None: each number is stored as it is, or
    # the name is one a `global` statement declares, which sema does not
    # compare with the element (BUGS.md#except-target-declared-global-local).
    # `elem_type` cannot say it: for a variable the head declares it is the
    # variable's type, not the element's. By keyword: macros build loops by
    # position.
    step_conversion: StepConversion | None = field(default=None, kw_only=True)
    is_tuple_unpack: bool = False  # set by parser: synthetic loop var for tuple destructuring
    const_loop_var: bool = False  # set by sema: an expensive value loop var nothing writes binds const T&
    # Set by sema: the variable takes its own copy of the element -- the
    # loop may write its source while it is live
    # (`loop_frames.stamp_copy_verdicts`, read by the view rule and the
    # binding planner).
    copies_var: bool = False
    hoist_loop_var: bool = False  # set by sema: loop var used after loop, needs pre-declaration
    # Set by sema: the names the loop body rebinds -- the variable's (or a
    # head unpack's targets') binding sees only these, since each pass binds
    # it afresh. None until sema reaches the loop.
    loop_body_rebinds: frozenset[str] | None = None
    # Stamped by liveness: the loop variable is live on some exit from the
    # loop (a read after it, in its `else` clause, or on a later pass of an
    # enclosing loop) -- the only place a zero-trip head's leftover value is
    # observable. None means the liveness walk never reached this node.
    var_live_after: bool | None = field(default=None, repr=False)
    # Set by sema at the ITER registration: the lvalue iterable names storage
    # no loan key can spell (`self.grid.rows[i]`, `table[k].cells`), so nothing
    # matches a mutation of what is iterated against the iteration's borrow.
    # Codegen refuses such a loop rather than hand out unguarded references.
    iter_borrow_unplaceable: bool = False
    consuming_iter_fi: 'FunctionInfo | None' = None  # set by sema: consuming __iter__ overload at last use
    # Set by sema before the body: the leaf paths of each step the iteration
    # hands over (`step_handover_paths`), stamped on the head unpack too.
    step_handover: frozenset[tuple[int, ...]] = frozenset()
    # Set by sema with `step_handover`: the variable (a head, its holder)
    # takes the whole step, handed over.
    binds_whole_step: bool = False
    is_async: bool = False  # Set by parser: `async for` (lowers to __aiter__/await __anext__ inside async def)
    async_aiter_type: 'NominalType | None' = None  # set by sema for async-for: the DEFINING record of __anext__ (an ancestor of the iterator when inherited), used by codegen to name the __anext__ coro struct
    async_anext_fi: 'FunctionInfo | None' = None  # set by sema for async-for: the `__anext__` variant the advance calls, whose frame name (`frame_cpp_name`) the sub-coro struct is spelled from
    # Set by parser: the iterable as the program spells it, the loop's name
    # in a diagnostic about its iterator.
    iter_text: str | None = None
    # Set by sema on a loop it builds for a generator expression: the clause
    # it is.
    comp_clause: 'TpyComprehensionGenerator | None' = field(
        default=None, repr=False)

    def exprs(self) -> list[TpyExpr]:
        return [self.iterable]

    def sub_bodies(self) -> list[list[TpyStmt]]:
        return [self.body, self.orelse]

    def head_unpack(self) -> 'TpyTupleUnpack | None':
        """The head's unpack of the per-iteration holder into its targets
        (`for a, b in xs`), else None."""
        if self.is_tuple_unpack and self.body and isinstance(
                self.body[0], TpyTupleUnpack):
            return self.body[0]
        return None

    def head_targets(self) -> list[str]:
        """The names the head binds: the head unpack's targets, else the
        loop variable."""
        head = self.head_unpack()
        if head is None:
            return [self.var]
        return [t for t in head.targets if t is not None]


@dataclass
class TpyBreak(TpyStmt):
    """Break statement."""
    pass


@dataclass
class TpyContinue(TpyStmt):
    """Continue statement."""
    pass


@dataclass
class TpyPassStmt(TpyStmt):
    """Pass statement (no-op)."""
    pass


@dataclass
class TpyGlobal(TpyStmt):
    """global x, y -- declares names as referring to module-level variables."""
    names: list[str]


@dataclass
class TpyNonlocal(TpyStmt):
    """nonlocal x, y -- declares names as mutable captures from enclosing scope."""
    names: list[str]


@dataclass
class TpyRaise(TpyStmt):
    """raise E, raise <expr>, or bare raise (re-raise in except block).

    `raise X(args)` is the expression form: its operand is the call as
    written, a construction sema analyzes as any other."""
    exception_type: str | None = None  # type form `raise E` (set by parser, qualified by sema)
    raise_expr: TpyExpr | None = None  # expression form: raise <expr>
    # `raise ... from <cause>`: evaluated after the operand, as CPython
    # does, and dropped (TPy chains no exceptions). `from None` keeps its
    # literal. A class cause becomes its construction in sema.
    cause: TpyExpr | None = None
    deref_depth: int = 0  # Set by sema: __deref__ steps to peel before calling __raise__ (Phase 20)
    # Set by sema: the class raised -- the type form's (its record's type),
    # or the instantiation a construction operand builds -- so the raise
    # tier and C++ spelling read the class, not its name. None for a value
    # operand (`raise e`), whose dynamic class `__raise__()` dispatches on.
    resolved_type: Optional[TpyType] = None
    # Set by sema when the raised class is @virtual_raise: codegen emits
    # `X(args).__raise__();` so the class's dispatching __raise__ applies.
    raise_via_virtual: bool = False
    # Set by sema: evaluating the cause runs code (`dead_arms.is_pure`), so
    # it is a statement of its own ahead of the throw.
    cause_runs: bool = False
    # Set by sema, kept when it normalizes either side to a construction:
    # the raised class and the cause were spelled as classes (`raise E`,
    # `from C`), which CPython instantiates at the raise.
    raised_spelled_class: bool = False
    cause_spelled_class: bool = False
    # The name `raise <name>` was written with, until sema settles whether
    # it is a class: the read of a variable must be the one node liveness
    # marks and sema analyzes.
    operand: TpyName | None = None

    @classmethod
    def of(cls, operand: TpyExpr | None, cause: TpyExpr | None = None,
           loc: SourceLocation | None = None) -> 'TpyRaise':
        """`raise <operand>`: a bare name is the type form, which sema tells
        a class (instantiated) from a variable at; anything else is the
        expression form (None: the bare re-raise)."""
        if isinstance(operand, TpyName):
            return cls(exception_type=operand.name, cause=cause,
                       operand=operand, loc=loc)
        return cls(raise_expr=operand, cause=cause, loc=loc)

    def exprs(self) -> list[TpyExpr]:
        return [e for e in (self.raise_expr, self.operand, self.cause)
                if e is not None]

    @property
    def raised_after_cause(self) -> bool:
        """The raised object is built after the cause: a class raised by
        its name is instantiated at the raise (`raise E from C(g())`),
        before a class cause (`raise E from C`)."""
        return self.raised_spelled_class and not self.cause_spelled_class

    def raised_construction(self) -> TpyExpr | None:
        """The construction the operand is, when it raises a fresh object of
        the class sema resolved (`resolved_type`): the call node that
        builds it (a dotted callee's expansion)."""
        if self.raise_expr is None or self.resolved_type is None:
            return None
        node = self.raise_expr
        while getattr(node, "macro_expansion", None) is not None:
            node = node.macro_expansion
        return node


@dataclass
class TpyExceptHandler(_Node):
    """A single except clause in a try statement.

    The parser expands the tuple form `except (A, B):` into one of these per
    element, so every later pass sees only ordinary single-type clauses.
    """
    exception_type: str | None  # None for bare except:
    binding: str | None         # from "as e"
    body: list[TpyStmt]
    loc: SourceLocation | None = None
    # True when this clause was one element of a tuple form. Diagnostics only:
    # lets a message about handler count name what the user actually wrote.
    from_tuple_clause: bool = False
    # The names the clause spells (`("m", "Outer", "Err")`); sema resolves
    # them like any type path.
    exception_path: tuple[str, ...] = ()
    # Set by sema: the class caught (its record's type).
    resolved_type: Optional[TpyType] = None


@dataclass
class TpyTry(TpyStmt):
    """try/except/else/finally statement (both return-tier and throw-tier)."""
    try_body: list[TpyStmt]
    handlers: list[TpyExceptHandler]  # 0+ except clauses
    else_body: list[TpyStmt]         # may be empty
    finally_body: list[TpyStmt]      # may be empty
    # Set by sema; None until the tier classification runs.
    tier: TryTier | None = None
    # Set by sema on a RETURN tier: does the try body hold a call whose
    # @error_return failure this handler catches? Nothing else can enter a
    # return-tier handler (a `raise` of the error type returns from the
    # enclosing @error_return function instead of dispatching locally), so
    # when this is False the handler is dead code.
    handled_error_return: bool = False

    def sub_bodies(self) -> list[list[TpyStmt]]:
        bodies = [self.try_body, self.else_body, self.finally_body]
        for h in self.handlers:
            bodies.append(h.body)
        return bodies


@dataclass
class TpyWithItem(_Node):
    """A single context manager in a with statement."""
    context_expr: TpyExpr
    target: str | None  # as-variable name, or None if no `as`
    loc: SourceLocation | None = None
    # Set by sema: type returned by __enter__()
    enter_type: TpyType | None = None
    # Set by sema: True iff this ctx-manager's __exit__ returns bool (i.e.
    # can suppress exceptions). False for None-returning __exit__.
    exit_can_suppress: bool = False
    # Set by sema: True iff exc_val is typed as Optional[BaseException]
    # (i.e. the body inspects exceptions). False when exc_val: None.
    # Codegen call site passes &__exc / nullptr when True, else {}.
    exit_takes_exc_val: bool = False
    # Set by sema: True iff the manager is an lvalue, so the with-region must
    # borrow it -- a by-value ctx slot would mutate a throwaway copy.
    manager_borrowed: bool = False
    # Set by sema where it resolves `__exit__`: whether the exit step runs
    # TPy code (None: not decided yet), and then the hidden call on the
    # manager every call-recognizer reads, as `TpyBinOp.contains_call`;
    # `enter_call` is the same for `__enter__`.
    exit_runs_code: bool | None = None
    exit_call: 'TpyMethodCall | None' = None
    enter_call: 'TpyMethodCall | None' = None
    # Set by sema: False iff `__enter__` demonstrably lends storage that is NOT
    # the manager's own (a global, a parameter) -- then a target aliasing it does
    # not force the manager to outlive the statement, and forcing that anyway
    # would delay the manager's destruction past where CPython drops it.
    manager_owns_enter_result: bool = True
    # Set by the liveness pass: is the `as`-target live once this statement
    # finishes? Decides whether storage the target aliases -- an OWNED manager
    # -- has to outlive the statement; without a later read there is nothing to
    # dangle, so the manager keeps its cheap block scope. The default covers a
    # body the pass never walks, and nothing else: where the walk does run, a
    # False here is its verdict, and this is NAME liveness, which is weaker
    # than the borrow-escape question the manager's lifetime actually needs
    # (BUGS.md).
    target_read_after: bool = True
    # Set by sema: a binding past the statement assigns the target's C++
    # variable again (`note_with_target_rebound`), so it is declared where
    # that binding sees it.
    target_rebound_after: bool = False
    # Set by sema for `async with`: the DEFINING record of __aenter__ /
    # __aexit__ (an ancestor of the manager type when inherited). Codegen
    # names the sub-coro struct from these, not the manager's subclass type
    # -- the struct is emitted once, for the defining record.
    aenter_owner_type: 'NominalType | None' = field(default=None, kw_only=True)
    aexit_owner_type: 'NominalType | None' = field(default=None, kw_only=True)
    # Set by sema for `async with`: the `__aenter__` / `__aexit__` variant
    # the statement's implicit calls resolve to, whose frame the sub-coro
    # slot embeds (`FunctionInfo.frame_cpp_name`).
    aenter_fi: 'FunctionInfo | None' = field(default=None, kw_only=True)
    aexit_fi: 'FunctionInfo | None' = field(default=None, kw_only=True)
    # Set by sema for `async with`: __aenter__'s result is a borrow
    # (pointer Poll payload aliasing the manager), so the as-binding must
    # be an aliasing pointer frame field, not an owning copy. The const
    # twin marks a readonly-declared borrow (const T* field).
    aenter_result_is_borrow: bool = field(default=False, kw_only=True)
    aenter_result_is_const: bool = field(default=False, kw_only=True)


@dataclass
class TpyWith(TpyStmt):
    """with statement (context managers).

    `is_async=True` when this came from Python `async with`; the
    context managers' `__aenter__` / `__aexit__` are async methods and
    each call is a suspension point. Only allowed inside `async def`.
    """
    items: list[TpyWithItem]
    body: list[TpyStmt]
    is_async: bool = False

    def exprs(self) -> list[TpyExpr]:
        return [item.context_expr for item in self.items]

    def sub_bodies(self) -> list[list[TpyStmt]]:
        return [self.body]


@dataclass
class TpyNestedDef(TpyStmt):
    """Nested function definition inside a function body.

    Compiles to a C++ lambda assigned to a local auto variable.
    Capture analysis is performed by sema.
    """
    func: 'TpyFunction'
    # Set by sema:
    captured_names: list[str] = field(default_factory=list)
    nonlocal_names: set[str] = field(default_factory=set)
    escapes: bool = False
    # Set by sema: an escape hands the def to no call's parameter (a return,
    # a `Callable` local or field, a closure that captures it), so there is
    # no parameter to declare `Fn[...]` at.
    escapes_without_parameter: bool = False
    # Captures that should use by-reference even in escaping closures
    # (non-value outer params whose original object outlives the closure)
    ref_captures: set[str] = field(default_factory=set)
    # Non-value locals to move into the closure (last use, no copy needed)
    move_captures: set[str] = field(default_factory=set)
    # Escaping-closure captures of a type-parameter parameter, held in the
    # parameter's storage form (`capture_slot`) rather than its passing form;
    # one in `move_captures` too takes the value over at `T = Own[X]`, as
    # the twin's `[x = std::move(x)]`
    storage_captures: set[str] = field(default_factory=set)
    # Escaping-closure captures of a parameter passed in a by-value borrow
    # slot (a pointer-form Optional, a pointer-variant union, the generic
    # `T | None` trait slot): the closure copies the slot
    slot_captures: set[str] = field(default_factory=set)
    # Set by sema: capture-list FrameType, the def's own frame fact
    frame_type: 'TpyType | None' = None


# -- Pattern matching nodes --

@dataclass
class TpyPattern(_Node):
    """Base class for match/case patterns."""
    loc: SourceLocation | None = field(default=None, kw_only=True)


@dataclass
class TpyWildcardPattern(TpyPattern):
    """case _:"""
    pass


@dataclass
class TpyCapturePattern(TpyPattern):
    """case x:"""
    name: str
    # Optional-subject capture: True when the arm also matches None and the
    # binding carries the full `T | None` subject (no earlier arm covered
    # None); codegen then binds the subject instead of its dereference.
    binds_full_optional: bool = False
    # Sema-assigned binding form: True iff the captured type is a free-copy
    # scalar that codegen binds BY VALUE (a durable snapshot that survives
    # subject mutation). Default False = by-reference borrow, so a capture
    # sema's annotation pass misses degrades to a warned `auto&`, never a
    # silent alias. Single source of truth for codegen and the dangle warning.
    bind_by_value: bool = False
    # Sema-assigned type this capture binds. A nested match rebinds the
    # ENCLOSING local, so the hoist compares its binds against the outer
    # arm's: one slot cannot hold two types.
    bound_type: TpyType | None = None


def iter_capture_bindings(
    pattern: "TpyPattern",
) -> "Iterator[TpyCapturePattern | TpyAsPattern]":
    """Shared by sema (sets `bind_by_value`, drives the dangle warning) and
    codegen (builds the per-arm binding-mode map): one traversal means the two
    see the same capture set and cannot disagree about a binding's form."""
    if isinstance(pattern, TpyCapturePattern):
        yield pattern
    elif isinstance(pattern, TpyAsPattern):
        yield pattern
        yield from iter_capture_bindings(pattern.pattern)
    elif isinstance(pattern, TpyClassPattern):
        for sub in pattern.positional:
            yield from iter_capture_bindings(sub)
        for _, sub in pattern.keywords:
            yield from iter_capture_bindings(sub)
    elif isinstance(pattern, TpyOrPattern):
        for alt in pattern.patterns:
            yield from iter_capture_bindings(alt)


@dataclass
class TpyClassPattern(TpyPattern):
    """case Circle(): / case Circle(radius=r):"""
    cls: TpyExpr
    positional: list[TpyPattern]
    keywords: list[tuple[str, TpyPattern]]
    # Set by sema: resolved record type for this class pattern
    resolved_type: TpyType | None = None
    # Set by sema: True when this is a field sub-pattern matching against
    # a union-typed field (codegen emits holds_alternative + std::get)
    is_union_field_guard: bool = False


@dataclass
class TpyLiteralPattern(TpyPattern):
    """case 42: / case "hello": / case True: / case None:"""
    value: int | float | str | bool | None


@dataclass
class TpyValuePattern(TpyPattern):
    """case Color.RED: -- named constant via attribute access"""
    expr: TpyExpr


@dataclass
class TpyOrPattern(TpyPattern):
    """case Dog() | Cat():"""
    patterns: list[TpyPattern]


@dataclass
class TpyAsPattern(TpyPattern):
    """case P() as x:"""
    pattern: TpyPattern
    name: str
    # See TpyCapturePattern.binds_full_optional (applies when the inner
    # pattern is a wildcard/capture on an Optional subject).
    binds_full_optional: bool = False
    # See TpyCapturePattern.bind_by_value: the `as` binding's form.
    bind_by_value: bool = False
    # See TpyCapturePattern.bound_type: the `as` binding's bound type.
    bound_type: TpyType | None = None


@dataclass
class TpyMatchCase(_Node):
    """A single case arm in a match statement."""
    pattern: TpyPattern
    guard: TpyExpr | None
    body: list[TpyStmt]
    loc: SourceLocation | None = None
    # Set by sema: narrowing facts for the subject variable in this arm
    type_facts: NarrowFacts = field(default_factory=NarrowFacts)
    # Set by liveness: the names live right after the arm's captures bind
    # (its guard and body, and the arms a failed guard falls through to).
    live_names_after: frozenset[Holder] | None = field(default=None, repr=False)
    # Set by sema: the value its guard always has (`sema.dead_arms`), None
    # when it varies; a guard decided False leaves the arm never entered.
    decided: bool | None = None
    # Set by sema: the arm has no guard, or one that folds to True.
    unguarded: bool = False


@dataclass
class TpyMatch(TpyStmt):
    """match/case statement."""
    subject: TpyExpr
    cases: list[TpyMatchCase]
    # Set by sema: resolved type of the subject expression
    subject_type: TpyType | None = None
    # Set by sema: true when the match covers every possible subject value
    # (either via a wildcard arm or by enumerating every value of a finite
    # type). Codegen relies on this to emit ``std::unreachable()`` past the
    # match end-label so non-void functions whose only exit is the match
    # don't trip -Wreturn-type.
    is_exhaustive: bool = False
    # Set by sema: true when the subject is a @dynamic-protocol / polymorphic-
    # class value (bare, Ptr, or reached through an owning wrapper's deref
    # view). Routes codegen to the dynamic_cast dispatch strategy rather than
    # variant-index / field-value matching.
    polymorphic_dispatch: bool = False
    # Set by sema: True when its arm decision left one arm that always runs
    # (an unguarded arm on a `None` subject), as `TpyIf.decided` is for a
    # test; None when which arm runs varies.
    decided: bool | None = None
    # Set by sema: evaluating the subject only reads (`dead_arms.is_pure`),
    # so a subject nothing binds (a `None` subject, no arm left) runs nothing.
    subject_pure: bool = False
    # Set by sema: nothing binds or compares the subject (it is typed None,
    # or no arm is left), so it is evaluated only for its effects. The one
    # fact the frame (which suspends on an awaited such subject ahead of the
    # match) and the match lowering read, so the await runs exactly once.
    subject_effect_only: bool = False

    def surely_evaluated_exprs(self) -> list[TpyExpr]:
        # A guard runs only when its pattern matches.
        return [self.subject]

    def exprs(self) -> list[TpyExpr]:
        result: list[TpyExpr] = [self.subject]
        for case in self.cases:
            if case.guard is not None:
                result.append(case.guard)
        return result

    def sub_bodies(self) -> list[list[TpyStmt]]:
        return [case.body for case in self.cases]


@dataclass(frozen=True)
class RelativeImportKey:
    """Structured key for relative import placeholders in import dicts.

    Used as a temporary dict key before relative imports are resolved to
    canonical module names during discovery.
    """
    # Prefix uses \x00 which cannot appear in a Python identifier,
    # making collision with real module names structurally impossible.
    _PREFIX = "\x00rel:"

    level: int
    line: int
    col: int
    partial: str  # Module name after dots ("" for bare "from . import X")

    def encode(self) -> str:
        """Encode as a unique string key for use in dicts."""
        return f"{self._PREFIX}{self.level}:{self.line}_{self.col}:{self.partial}"

    @staticmethod
    def decode(key: str) -> 'RelativeImportKey':
        """Decode a placeholder string back into structured fields."""
        # Format: \x00rel:{level}:{line}_{col}:{partial}
        body = key[len(RelativeImportKey._PREFIX):]
        level_str, loc, partial = body.split(":", 2)
        line_str, col_str = loc.split("_", 1)
        return RelativeImportKey(level=int(level_str), line=int(line_str), col=int(col_str), partial=partial)

    @staticmethod
    def is_placeholder(key: str) -> bool:
        """Check if a string key is a relative import placeholder."""
        return key.startswith(RelativeImportKey._PREFIX)


@dataclass
class ImportRecord:
    """One top-level import statement, in source order: what CPython runs
    at that point of the module's import. `TpyImport` drives `__tpy_init`
    and is rewritten by discovery; this keeps the statement as written."""
    loc: SourceLocation
    # `from M import ...`: M, a relative placeholder until discovery
    # resolves it (`resolve_relative`).
    from_module: str | None = None
    # (original, local) pairs a from-import binds; empty for a star import.
    names: tuple[tuple[str, str], ...] = ()
    star: bool = False
    # `import X.Y [as Z], ...`: (dotted module, alias or None), in order.
    modules: tuple[tuple[str, str | None], ...] = ()
    # Where the runtime init of what the statement loads (`loads`: package
    # initializers, a macro module's `macro_deps`, from-list submodules)
    # runs: the statement's last `TpyImport`, or the top-level statement
    # before it when it makes none (an earlier statement imports its
    # module); None: the front. The init splice makes the anchor the
    # statement's `carrier`, or puts a new one after it. Set by whoever
    # builds the record.
    anchor: 'TpyStmt | None' = field(default=None, repr=False, compare=False)
    # The modules the statement loads, in CPython's order and each only
    # where no earlier statement of the module loaded it: a module's
    # package initializers before it, a macro module's `macro_deps` in its
    # place. Decided once per layer after discovery
    # (`Compiler._expand_loads`).
    loads: tuple[str, ...] = field(default=(), compare=False)
    # The top-level `TpyImport` whose init runs `loads`. Set by the init
    # splice in the same step.
    carrier: 'TpyImport | None' = field(default=None, repr=False, compare=False)
    # A relative `from` module as written (`.q`, `.`), kept for messages.
    written_from: str | None = field(default=None, compare=False)
    # What a star import brings, a name another binding of the module hides
    # included. Filled at the parse for TPy's implicit modules, else when the
    # module's import component completes (`Compiler._complete_chains`).
    star_names: 'dict[str, Target]' = field(default_factory=dict, repr=False,
                                            compare=False)


@dataclass(frozen=True)
class AllUpdate:
    """A top-level `__all__ = [...]` (`augment` False) or `__all__ +=
    [...]` (True): the literal names it binds or adds, in source order;
    None when `__all__` is then not a literal (a value a later `=`
    replaces, or a `+=` onto one)."""
    names: tuple[str, ...] | None
    augment: bool

    def after(self, listed: 'list[str] | None') -> 'list[str] | None':
        """`__all__` once this ran over `listed`; None: unset or no literal."""
        if self.names is None or not self.augment:
            return list(self.names) if self.names is not None else None
        if listed is None:
            return None
        return [*listed, *(n for n in self.names if n not in listed)]


@dataclass(frozen=True, eq=False)
class RunStatement:
    """One top-level statement as CPython runs it at import: its span (a
    decorated def or class starts at its first decorator) and the node the
    parser built for it -- an `ImportRecord`, a record / function /
    protocol / enum, a type alias's name, an `AllUpdate`, the statement's
    `TpyStmt`s, or None for one that binds nothing (a docstring, `__tpy__`)."""
    loc: SourceLocation
    end: SourceLocation
    node: RunNode

    @property
    def line(self) -> int:
        """The line a message names: a decorated def's or class's own."""
        node = self.node
        if (isinstance(node, (ImportRecord, TpyFunction, TpyRecord,
                              TpyProtocol, TpyEnum))
                and node.loc is not None):
            return node.loc.line
        return self.loc.line

    def functions(self) -> 'list[TpyFunction]':
        """The defs the statement holds, but for one nested in a def."""
        node = self.node
        if isinstance(node, TpyFunction):
            return [node]
        if isinstance(node, list):
            return defs_in(node)
        record = node.companion if isinstance(node, TpyEnum) else node
        return ([m for r in record.with_nested() for m in r.methods]
                if isinstance(record, TpyRecord) else [])

    def contains(self, loc: SourceLocation) -> bool:
        return ((self.loc.line, self.loc.column) <= (loc.line, loc.column)
                <= (self.end.line, self.end.column))


@dataclass
class TpyImport(TpyStmt):
    """Import statement for user modules.

    Only user module imports (not builtins like tpy, typing) become TpyImport nodes.
    These are emitted as __tpy_init() calls in codegen.

    For relative imports:
    - level: Number of dots (0=absolute, 1=".", 2="..", etc.)
    - relative_name: Original module name after dots (None for "from . import X")
    - module_name: Initially a RelativeImportKey.encode() placeholder, resolved during discovery

    For aliased imports (import X as Y):
    - alias: The local name (Y) if different from module_name
    """
    module_name: str
    level: int = 0
    relative_name: str | None = None
    alias: str | None = None


class RecordLinkage(Enum):
    """Linkage mode for records (classes)."""
    DEFAULT = "default"
    NATIVE = "native"        # C++ class import (fields only)
    NATIVE_C = "native_c"    # C struct import (fields only)


def binding_linkage(declared: FunctionLinkage, record: RecordLinkage,
                    cpp_template: str | None) -> FunctionLinkage:
    """The linkage of a def from its own decorator, the record it is a
    method of (DEFAULT for a free function) and its template: every method
    of a `@native` / `@native_c` record binds the C++ class's member,
    decorated or not, and a `@cpp_template` binds its template -- a
    binding as `@native` is (`is_binding`)."""
    if declared is not FunctionLinkage.DEFAULT:
        return declared
    if record is RecordLinkage.NATIVE_C:
        return FunctionLinkage.NATIVE_C
    if record is RecordLinkage.NATIVE or cpp_template is not None:
        return FunctionLinkage.NATIVE
    return declared


class OverloadForm(Enum):
    """The two overload decorators.

    OVERLOAD is CPython's `typing.overload`: bodyless stubs declaring the
    signatures of one trailing implementation, which sema specializes per
    stub. DISPATCH is `tpy.dispatch`: every variant is its own
    implementation (a body, `@native` or `@cpp_template`) and the set has
    no trailing implementation. Both register the same overload set; only
    group validation and the CPython runtime differ.
    """
    OVERLOAD = "overload"
    DISPATCH = "dispatch"


# The name prefix of every generator expression's function.
GENEXPR_FUNC_PREFIX = "__genexpr_"

# The record methods generated special members run around: the destructor
# body (under its drop flag) and the copy / relocating move constructor bodies.
DEL_HOOK, COPY_HOOK, MOVE_HOOK = "__del__", "__copy__", "__move__"
LIFECYCLE_HOOKS = frozenset({DEL_HOOK, COPY_HOOK, MOVE_HOOK})
INIT_METHOD = "__init__"


# A binding's `result=` / `args=` map: (parameter name, relation) pairs.
ContractMap = tuple[tuple[str, str], ...]


def body_contains_yield(stmts: list[TpyStmt]) -> bool:
    """THE generator decider: whether a function body holds a `yield` (not
    counting nested defs). Sema runs it once per def, on the expanded body
    (`SemanticAnalyzer.publish_generator_kind`)."""
    for stmt in stmts:
        if isinstance(stmt, TpyYield):
            return True
        # A nested def has no sub-bodies: its yields are its own.
        for child_body in stmt.sub_bodies():
            if child_body and body_contains_yield(child_body):
                return True
    return False


_N = TypeVar("_N")
_DEF_LINKS = frozenset(("clone_of", "overload_stub"))
# What a copied tree refers to rather than holds: the registry records an
# analyzed node points at (a call's resolved callee, a member's owner) --
# copying one would copy the callee's body and on down its call chain -- and
# types, which are frozen values that can reach a registry record
# (`ConcreteGenType.frame_fi`).
_REGISTRY_RECORDS = (FunctionInfo, RecordInfo, PropertyInfo, ProtocolInfo,
                     ModuleInfo, ModuleVarInfo, TypeAliasInfo,
                     RecursiveUnionInfo, TpyType, Shared)


def _shared_with_copy(value: object) -> str | None:
    if is_parse_node(value):
        return SKIP
    return SHARE if isinstance(value, _REGISTRY_RECORDS) else None


def _deep_copy(node: _N, keep: 'Callable[[list[TpyFunction]], Iterable[TpyFunction]]',
               memo: dict[int, Any]) -> _N:
    """A deep copy of `node` through `memo` that keeps every registry record
    and type under it by identity (`_REGISTRY_RECORDS`), and what `keep`
    answers for the defs `node` holds."""
    seen: set[int] = set()
    nodes: dict[int, Any] = {}

    def visit(v: object) -> object:
        if is_parse_node(v):
            nodes[id(v)] = v
        else:
            seed_identity(v, memo, _shared_with_copy, seen)
        return v

    rewrite_tree(node, visit, skip=_DEF_LINKS)
    met = list(nodes.values())
    memo.update((id(d), d) for d in
                keep([v for v in met if isinstance(v, TpyFunction)]))
    # Innermost first: the copy's recursion then does not grow with how deep
    # the nodes nest (a long `elif` or method chain).
    for v in reversed(met):
        if isinstance(v, (TpyStmt, TpyExpr)):
            copy.deepcopy(v, memo)
    copied = copy.deepcopy(node, memo)
    for v in met:
        new = memo.get(id(v))
        if not isinstance(v, _Handed) or new is None:
            continue
        if hasattr(v, "_tpyc_given"):
            new._tpyc_given = v._tpyc_given.of_copy(memo)
        origin = getattr(v, "_tpyc_origin", None)
        if origin is not None:
            # Its binder is copied after it.
            new._tpyc_origin = origin.__deepcopy__(memo)
    return copied


def copy_referring(node: _N) -> _N:
    """A deep copy of `node` that refers to the registry records and types
    its original refers to, as `fresh_copy` does, and keeps every fact it
    copies (an expression a macro duplicates, `ast.clone`)."""
    return _deep_copy(node, lambda defs: (), {})


def fresh_copy(node: _N) -> _N:
    """A deep copy of `node` (a parse node or a list of them) that shares
    nothing with it but the defs its defs link to and the registry records
    it refers to (`copy_referring`): each copy of a def is analyzed on its
    own. No object of the copy carries a fact its original had -- each
    provider decides the copy. The one way a def is copied (`fresh_def` is
    it for a whole def)."""
    def siblings(held: list[TpyFunction]) -> list[TpyFunction]:
        # A linked def (the original of a clone, an overload's stub) is a
        # sibling, not part of the copy, unless the copy holds it too.
        inside = {id(f) for f in held}
        return [d for f in held for d in (f.clone_of, f.overload_stub)
                if d is not None and id(d) not in inside]

    memo: dict[int, Any] = {}
    copied = _deep_copy(node, siblings, memo)
    owners: dict[type, bool] = {}
    for key, obj in memo.items():
        if id(obj) == key:
            continue
        kind = type(obj)
        if kind not in owners:
            owners[kind] = bool(facts_of(kind))
        if owners[kind]:
            forget_facts(obj)
    return copied


def fresh_def(func: 'TpyFunction', **changes: Any) -> 'TpyFunction':
    """A copy of def `func` (with `changes`) that shares nothing with it
    but the defs it links to (`fresh_copy`): each installation, clone or
    overload copy is analyzed on its own."""
    copied = fresh_copy(func)
    return replace(copied, **changes) if changes else copied


class LinkedDefHandedOver(Exception):
    """A def in macro output carries a link (`overload_stub`, `clone_of`)
    the compiler derives only from declarations, when it expands a record's
    final method set; `func` is the def, `link` which link it carries
    (`"overload"` for `overload_stub`, else `"readonly"` for `clone_of`).
    The macro side words the error."""

    def __init__(self, func: 'TpyFunction') -> None:
        super().__init__(func.name)
        self.func = func
        self.link = "overload" if func.overload_stub is not None else "readonly"

    @property
    def written_name(self) -> str | None:
        """The def's name as the macro wrote it, None when the compiler
        made it."""
        return None if self.generated else self.func.name

    @property
    def generated(self) -> bool:
        """The def's name is the compiler's -- a generator expression's
        frame, a handle's token or binder, a builder's spelled temporary
        under the `__tpy_` prefix the compiler reserves -- not one the
        macro wrote."""
        name = self.func.name
        return (self.func.is_genexpr or type(name) is not str
                or name.startswith("__tpy_"))


# -- what a macro is handed, and what is taken back ---------------------------
# A macro holds copies of the program's nodes and the program copies of the
# macro's, so an edit made after a hand-over reaches nobody.

def _held(v: Any, parts: list[Any]) -> Any:
    """Field value `v` to compare: its nodes go to `parts`, a container is a
    tuple, a float its digits (`nan` differs from itself, -0.0 equals 0.0)."""
    if is_parse_node(v):
        parts.append(v)
        return None
    if isinstance(v, dict):
        v = v.items()
    elif not isinstance(v, (list, tuple)):
        return type(v), v.hex() if isinstance(v, float) else v
    return tuple(_held(x, parts) for x in v)


def is_editable_node(v: object) -> bool:
    """Whether `v` is a parse node whose fields can be set (a frozen one is
    a value)."""
    return is_parse_node(v) and not type(v).__dataclass_params__.frozen


# What resolving a default's names found (`registration.resolve_default`):
# it holds for the name as written there, wherever the node is placed.
_FOUND = ("default_referent", "enum_member_of", "class_constant_owner",
          "module_var_access", "default_reads_final")
# The fields of an unanalyzed node the compiler sets.
_NOT_WRITTEN = frozenset(("loc", "default_decl", "site", *_FOUND))


_NO_DEFAULT = object()


def _written(node: Any, names: Iterable[str] = (),
             ) -> dict[str, tuple[Any, list[Any]]]:
    """The fields of `node` an author can write (or `names` of them) that do
    not hold their default, each as its value and nodes (`_held`)."""
    kind = type(node)
    out: dict[str, tuple[Any, list[Any]]] = {}
    for f in names or kind.__dataclass_fields__:
        v, unset = getattr(node, f), getattr(kind, f, _NO_DEFAULT)
        if f in _NOT_WRITTEN or v is unset:
            continue
        # By value: a copied node holds a copy of a default `frozenset()`.
        parts: list[Any] = []
        default: list[Any] = []
        held = _held(v, parts)
        if held != _held(unset, default) or parts != default:
            out[f] = held, parts
    return out


class Given:
    """What a node was as a macro was handed it (`_Handed`): `fields` as
    `_written`."""
    __slots__ = ("fields",)

    def __init__(self, fields: dict[str, tuple[Any, list[Any]]]) -> None:
        self.fields = fields

    def of_copy(self, memo: dict[int, Any]) -> 'Given':
        """The mark of the node's copy, compared with its own children."""
        return Given({f: (value, [memo.get(id(p), p) for p in parts])
                      for f, (value, parts) in self.fields.items()})


def mark_node(node: Any) -> Given:
    """`mark_given` for `node` alone; its mark."""
    node._tpyc_given = Given(_written(node))
    return node._tpyc_given


def mark_given(node: _N) -> _N:
    """`node` and what is under it remember what they are now (`Given`)."""
    stack: list[Any] = [node]
    while stack:
        v = stack.pop()
        if is_editable_node(v):
            for _, parts in mark_node(v).fields.values():
                stack.extend(parts)
    return node


def was_given(node: object) -> bool:
    """Whether `node` is one a macro was handed, or a copy of one."""
    return hasattr(node, "_tpyc_given")


def left_as_given(node: Any, *names: str, deep: bool = False) -> bool:
    """Whether fields `names` of a macro's `node` (all when none is named)
    hold what it was handed: the same nodes, not the same spelling, and
    equal values; `deep`: and nothing under them changed."""
    stack = [(node, names)]
    while stack:
        v, only = stack.pop()
        given = getattr(v, "_tpyc_given", None)
        if given is None:
            return False
        now = _written(v, only)
        for f in only or given.fields.keys() | now.keys():
            a, b = given.fields.get(f), now.get(f)
            if a is b:
                continue
            if a is None or b is None or a[0] != b[0] or any(
                    x is not y for x, y in zip(a[1], b[1])):
                return False
            if deep:
                stack.extend((p, ()) for p in b[1] if is_editable_node(p))
    return True


def callee_fields(call: 'TpyCall | TpyMethodCall') -> tuple[str, ...]:
    """The fields of `call` that spell what it calls."""
    return ("func",) if isinstance(call, TpyCall) else ("obj", "method")


def same_default(a: object, b: object) -> bool:
    """Whether two defaults are written alike and their names are the same
    ones (`Home`)."""
    stack, met = [(a, b)], set()
    while stack:
        x, y = stack.pop()
        if x is y or (id(x), id(y)) in met:
            continue
        met.add((id(x), id(y)))
        if type(x) is not type(y) or home_of(x) is not home_of(y):
            return False
        ours, theirs = _written(x), _written(y)
        if ours.keys() != theirs.keys():
            return False
        for f, (held, parts) in ours.items():
            if held != theirs[f][0]:
                return False
            stack.extend(zip(parts, theirs[f][1], strict=True))
    return True


def _names_as_given(node: TpyExpr) -> bool:
    """Whether what `node` names is spelled as the macro was handed it (of a
    call, its callee)."""
    return left_as_given(node, *(callee_fields(node) if isinstance(
        node, TpyCallLike) else ()), deep=True)


def _exprs_of(tree: object) -> list[TpyExpr]:
    """The expression nodes of `tree`."""
    out: list[TpyExpr] = []

    def visit(v: object) -> object:
        if isinstance(v, TpyExpr):
            out.append(v)
        return v

    rewrite_tree(tree, visit)
    return out


def set_homes(default: TpyExpr, ctx: Any, cls: str) -> None:
    """The names of `default`, a field's of class `cls`, are written there,
    but for those placed there from elsewhere."""
    for v in _exprs_of(default):
        if isinstance(v, TpyName) and home_of(v) is None:
            v._tpyc_home = Home(ctx, cls, v.loc or default.loc)


def locate_default(default: TpyExpr, old: TpyExpr | None,
                   loc: SourceLocation | None) -> None:
    """A field's `default` in place of `old`, declared anew at `loc`, is
    located there, with every part not written in `old`."""
    def at(v: TpyExpr) -> tuple | None:
        return v.loc and (v.loc.file, v.loc.line, v.loc.column)
    written = {at(v) for v in _exprs_of(old)} - {None}
    for v in _exprs_of(default):
        if v is default or at(v) not in written:
            v.loc = loc


def _place_parameter_default(default: TpyExpr, loc: SourceLocation | None
                             ) -> None:
    """A def's parameter `default` a macro made from a field's is declared
    anew at `loc`: its parts have no line of the def's module, as any other
    a macro builds."""
    parts = _exprs_of(default)
    if any(was_given(v) for v in parts):
        for v in parts:
            v.loc = None
    default.default_decl = DefaultDecl(loc, default.default_decl is not None
                                       and default.default_decl.factory)


def take_over(output: object, loc: SourceLocation | None = None,
              fields: 'Sequence[DefaultDecl | None]' = ()) -> Any:
    """The program's own copy of `output`, macro output handed over. A name
    of a default the macro was handed and left as it was means what it meant
    where it is written; any other is judged, a changed default anew, and a
    resolver call's operands are read (`TpyCallLike.site`), where the macro
    puts it. In a body a name not resolved yet is read there. A parameter's
    default taken from a field is declared at `loc`, unless it is still that
    of one of the class's `fields`, whose judgment it shares. Raises
    `LinkedDefHandedOver` when a def in it -- nested defs and
    generator-expression frames included -- carries a derived link."""
    defs: list[TpyFunction] = []

    def own(v: Any) -> Any:
        if isinstance(v, TpyFunction):
            if v.overload_stub is not None or v.clone_of is not None:
                raise LinkedDefHandedOver(v)
            defs.append(v)
        elif isinstance(v, TpyExpr):
            if ((home_of(v) is not None
                 or any(getattr(v, f, None) for f in _FOUND))
                    and not _names_as_given(v)):
                v._tpyc_home = None
                for f in _FOUND:
                    if hasattr(v, f):
                        setattr(v, f, getattr(type(v), f))
            if v.default_decl is not None and not left_as_given(v, deep=True):
                v.default_decl = DefaultDecl(v.default_decl.loc,
                                             v.default_decl.factory)
            if isinstance(v, TpyCallLike) and v.site and v.site.saves_operands:
                v.site = None
        return v

    out = [fresh_copy(output)]
    rewrite_tree(out, own)
    for func in defs:
        for d in func.defaults or ():
            if d is not None:
                if d.default_decl is None or d.default_decl not in fields:
                    _place_parameter_default(d, loc)
                own_default(d, loc)
    return out[0]


@dataclass
class TpyFunction(_Node):
    """Function definition.

    For generic functions like def first[T](items: list[T]) -> T:
    - type_params stores the type parameter names (e.g., ["T"])
    - type_param_bounds stores bounds for each bounded type param (e.g., {"T": Comparable})
    """
    name: str
    # Between parse and the post-parse resolve_refs pass, params
    # and return_type for top-level (non-method) functions may hold
    # TypeRefNode in place of TpyType. All readers post-pre-pass see
    # TpyType.  `return_type` may also be None when no annotation was
    # provided -- sema substitutes VOID during the pre-pass.
    params: list[tuple[str, TpyType | TypeRefNode]]
    return_type: 'TpyType | TypeRefNode | None'
    body: list[TpyStmt]
    is_noalloc: bool = False
    is_hotpath: bool = False
    # The receiver is readonly by declaration: `@readonly` as spelled, then
    # (registration) every declared cause -- frozen, implicit dunder, `@pure`,
    # the const half of a pair. Never set by inference.
    declared_readonly: bool = False
    # The C++ member is emitted const: declared, or a `ValueType`'s member
    # (whose fields are immutable). Never inferred.
    emits_const: bool = False
    readonly_opt_out: bool = False
    is_pure: bool = False
    hidden_from_operators: bool = False
    is_transient: bool = False
    # `checks_signals=True` on the binding -- see FunctionInfo.checks_signals.
    checks_signals: bool = False
    is_override: bool = False
    hides_parent: bool = False
    # Which overload decorator the def carries, or None for a plain def.
    # Decided in the parser; sema and codegen read `is_overload_stub` for
    # "member of an overload set" and `overload_form` only where the two
    # forms differ (group validation, diagnostics).
    overload_form: OverloadForm | None = None
    # On a `@dispatch` variant copied from a `typing.overload`
    # implementation: the stub it declares, which a diagnostic about the
    # copied body names.
    overload_stub: TpyFunction | None = field(default=None, compare=False,
                                              repr=False)
    # The implementation parameters a short stub omits, (name, type,
    # default): locals of the copy, holding the default.
    omitted_params: tuple = field(default=(), compare=False, repr=False)
    is_method: bool = False
    # A `def` inside a function body (the func of a TpyNestedDef). Its
    # FunctionInfo lives in the enclosing body's namespace, never in the
    # module registry or on a record, so a registry lookup by name would
    # answer with a same-named SIBLING's verdicts.
    is_nested_def: bool = False
    is_staticmethod: bool = False
    # A @classmethod also sets is_staticmethod (no receiver param, static
    # emission); this flag only distinguishes it for diagnostics and for
    # binding `cls` to the defining record.
    is_classmethod: bool = False
    is_property_getter: bool = False
    is_property_setter: bool = False
    property_name: str | None = None  # for setter: which property it belongs to
    is_consuming: bool = False
    # Transient input to sema.method_expansion._clone_auto_readonly:
    # true for @auto_readonly methods, @property getters, methods with
    # `self: auto_readonly[Self]`, and methods with per-param
    # `auto_readonly[T]`. After cloning, both clones carry False.
    auto_readonly: bool = False
    # Set on the mutable clone produced by
    # sema.method_expansion._clone_auto_readonly; used to detect
    # mutable+const clone pairs without relying on params-list identity.
    # Equivalent to `clone_of is not None`: the two record one fact.
    is_auto_readonly_mutable_clone: bool = False
    # On the mutable clone: the const clone of the same def, which defines
    # the pair's one callable. A link rather than a shared id so a reader
    # finds the defining body without a lookup; kept out of eq/repr, which
    # would otherwise walk into the other clone.
    clone_of: TpyFunction | None = field(default=None, compare=False, repr=False)
    # On both clones: the result as declared, with its `auto_readonly[...]`
    # markers (a property getter's, or an `@auto_readonly` def's unmarked
    # reference result, marked whole), and the components those markers sit
    # at (`typesys.auto_readonly_components`).
    marked_return_type: Any = field(default=None, compare=False, repr=False)
    following_components: frozenset = frozenset()
    # Set on both clones after _clone_auto_readonly resolves AutoReadonlyType
    # in params. Tells sema/codegen not to blanket-apply readonly to all params
    # (each param already carries ReadonlyType or not from the clone).
    auto_readonly_params_resolved: bool = False
    # `self: readonly[Self]`: the method is the const clone of the pair
    # `self: auto_readonly[Self]` would make, alone (ReadonlyCause.SELF).
    readonly_self: bool = False
    # Set on each clone by _clone_auto_readonly: 'strip' (mutable half) or
    # 'apply' (const half). Lets the body's construction type-args carrying an
    # `auto_readonly[...]` marker (e.g. `Rc[auto_readonly[T]](...)`) resolve per
    # overload -- the const half builds Rc[readonly[T]], the mutable Rc[T] --
    # from a single shared body. None on ordinary methods.
    auto_readonly_polarity: Literal["strip", "apply"] | None = None
    # Transient input to sema.method_expansion._clone_auto_own: true when
    # `self: auto_own[Self]` is detected. After cloning, both clones have
    # auto_own=False.
    auto_own: bool = False
    # Set on the borrowing clone produced by
    # sema.method_expansion._clone_auto_own.
    is_auto_own_borrowing_clone: bool = False
    # ...and on its consuming twin. Both halves own an independent body (the
    # consuming one deep-copies), which is what lets a consumer treat the pair
    # as two separate callables rather than one shared impl.
    is_auto_own_consuming_clone: bool = False
    linkage: FunctionLinkage = FunctionLinkage.DEFAULT
    decorated_linkage: FunctionLinkage | None = None
    native_name: str | None = None
    native_function: bool = False
    # @native / @cpp_template(result={...}) / (args={...}): the binding's
    # declared contract as (parameter name, relation) pairs, `"self"` for
    # the receiver. Validated against the signature and stamped into
    # FunctionInfo (`return_borrows_from`, `element_borrows_from`,
    # `borrow_declared`, `adopted_params`, `native_mutates`,
    # `native_element_effect`) at registration. None = the keyword is absent.
    declared_result: 'ContractMap | None' = None
    declared_args: 'ContractMap | None' = None
    # @native / @cpp_template(element_access=...): see FunctionInfo.element_access.
    element_access: bool | str | None = None
    # Set when @export is applied inside an ext module: the function
    # stays DEFAULT linkage (an ordinary TPy function) but the extension glue
    # generator emits a CPython wrapper + PyMethodDef entry for it.
    exposed_to_host: bool = False
    # @native(cpp_return_type=T), as written -- see
    # FunctionInfo.native_cpp_return_type.
    native_cpp_return_type: str | None = None
    cpp_template: str | None = None
    is_stub: bool = False
    value_ptr_coercion: bool = False
    type_params: list[str] = field(default_factory=list)
    # Parallel with type_params (like TpyRecord.type_param_kinds). Carries
    # TypeParamKind.INT for `def f[N: int](...)` so sema-time resolution
    # of ref-based params can tell INT-kind type params from TYPE-kind.
    type_param_kinds: list[TypeParamKind] = field(default_factory=list)
    # Between parse and the post-parse resolve_refs pass, bounds
    # may hold TypeRefNode in place of TpyType.  All readers post-pre-pass
    # see TpyType.
    type_param_bounds: 'dict[str, TpyType | TypeRefNode]' = field(default_factory=dict)
    type_param_defaults: dict[str, str] = field(default_factory=dict)  # e.g. {"T": "tpy.extern.DefaultInt"}
    defaults: list['TpyExpr | None'] = field(default_factory=list)  # len == len(params); None = no default
    keyword_only_start: int | None = None  # index into params where keyword-only begins
    num_posonly_params: int = 0  # leading params before a '/' separator (self excluded)
    vararg_name: str | None = None  # name of *args parameter
    vararg_type: 'TpyType | TypeRefNode | None' = None  # element type T from *args: T
    kwarg_name: str | None = None  # name of **kwargs parameter
    # Between parse and the post-parse resolve_refs pass, kwarg_type
    # may hold TypeRefNode in place of TpyType.
    kwarg_type: 'TpyType | TypeRefNode | None' = None  # TypedDict type from **kwargs: Unpack[TD]
    error_return: str | None = None  # @error_return(E) exception type name
    builtin_decorator_key: str | None = None  # @builtin_decorator("tpy.readonly")
    builtin_function_key: str | None = None  # @builtin_function("tpy.extern.native_global")
    # A generator expression's function: built by sema at the expression, its
    # yield type inferred from the element, analyzed at its creation site.
    is_genexpr: bool = False
    # Params that are lexical captures of the enclosing function: the frame
    # holds each by reference whatever its type, since the enclosing body may
    # rebind the name between two pulls.
    capture_params: 'tuple[str, ...]' = ()
    # The captures a genexpr's body WRITES: the target of a walrus the
    # enclosing scope also uses, which PEP 572 binds there. The body reads
    # each as an implicit `nonlocal` of the enclosing scope, never as a
    # parameter of its own.
    genexpr_nonlocals: 'tuple[str, ...]' = ()
    # The module globals a genexpr's body writes the same way, by name:
    # its enclosing scope is the module, or declares them `global`.
    genexpr_globals: 'tuple[str, ...]' = ()
    # Set by sema on a genexpr's function: its deduced source slot is bound to
    # a native container LVALUE (a nested def cannot give that one its concrete
    # type), whose adaptor copies a value-tuple step result -- so an unpack
    # head must not alias reference members through it.
    genexpr_container_by_protocol: bool = False
    # The function the genexpr is written in (None at module level): what a
    # diagnostic about the body names, since the user never wrote this one.
    genexpr_owner: str | None = None
    # Set by sema on a genexpr's function: per source parameter (`__src`, a
    # range bound's `__r<i>`), the expression it stands for where the genexpr
    # is written -- the only spelling the user knows it by.
    genexpr_source_spans: 'dict[str, SourceLocation]' = field(default_factory=dict)
    # Set by sema on a genexpr's function: what each step of its source
    # hands over, as its first clause reads the source where it is written
    # (`step_handover_paths`) -- the source param's type is the clause's
    # element type, substitutions included, so it is no declaration.
    genexpr_step_handover: 'frozenset[tuple[int, ...]]' = frozenset()
    # Set by sema on a genexpr's function: the loans its INNER `for` clauses
    # hold on storage reached through a capture, keyed in the frame's names
    # (a capture param is named as the variable it binds). Such a capture is
    # iterated across pulls like the source, not merely read afresh at each
    # one.
    genexpr_inner_loans: 'tuple[tuple[StorageKey, LoanInfo], ...]' = ()
    generator_yield_type: 'TpyType | None' = None  # Set by sema: T from Iterator[T]
    generator_locals: 'list[tuple[str, TpyType]] | None' = None  # Set by sema: local vars for struct fields
    forwarded_locals: 'dict[str, str] | None' = None  # Set by sema: hoisted local -> backing static-protocol param it forwards to
    is_async: bool = False  # Set by parser: `async def`. Lowered to a state-machine
                            # struct conforming to Awaitable[T] in PR 3 (codegen).
    # Send/Sync frame overrides: True from @unsafe_send/@unsafe_sync,
    # False from @nosend/@nosync, None = structural classification
    send_override: bool | None = None
    sync_override: bool | None = None
    # The names the body declares `global`, a nested def's aside: recorded by
    # the parser, and again where a macro gives the function a body
    # (`note_globals`).
    names_global: list[str] = field(default_factory=list)
    # Set by `ClassInfo.add_method` for any function added through the macro
    # API. Lets sema diagnostics distinguish synthesized methods (e.g.
    # @dataclass __init__) from user-written ones, so messages can point the
    # user at the macro/decorator rather than at code they didn't write.
    is_macro_generated: bool = False
    # Optional name of the macro/decorator that produced this function
    # (e.g. "dataclass", "model", "total_ordering"). Set by macro modules
    # when calling `ClassInfo.add_method(..., macro_origin=...)`. Used by
    # diagnostics to name the responsible decorator in user-facing messages.
    macro_origin: str | None = None
    # A macro-quoted function's source: its walrus checks run again once
    # `ClassInfo.add_method` knows the class, whose name mangles `__x`.
    quoted_source: str | None = field(default=None, compare=False, repr=False)
    # Preserves the self annotation for methods (e.g. OwnType(SelfType),
    # AutoOwnType(SelfType), AutoReadonlyType(SelfType)).  Between parse
    # and the post-parse resolve_refs pass this may hold a
    # TypeRefNode; sema resolves before `method_expansion` reads it.
    # None when self had no explicit annotation or for non-methods.
    # Carried through `dc_replace` on auto_own / auto_readonly clones.
    self_annotation: 'TpyType | TypeRefNode | None' = None
    # Set by the parser when the method carries `@auto_readonly`.
    # `method_expansion` uses this to drive AutoReadonlyType param
    # wrapping; cleared on the auto_readonly clones once expanded.
    has_auto_readonly_decorator: bool = False
    # Unrecognized decorators on a free function, resolved as @function_macro
    # at sema time (mirrors TpyRecord.pending_macros). (qname, kwargs) pairs.
    pending_macros: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    # As `TpyRecord.module_macro_reads`.
    module_macro_reads: dict[str, SourceLocation] = field(default_factory=dict)
    loc: SourceLocation | None = None

    def __post_init__(self) -> None:
        if self.declared_readonly:
            self.emits_const = True

    @fact(Seal.EXPANDED, Kind.EXPANDED)
    def body_yields(self) -> bool:  # type: ignore[empty-body]
        """The def's body holds a `yield`, decided by `body_contains_yield`
        on the body as the last macro left it: at the module's `expanded`
        seal, or where sema builds a def later (a generator expression's
        function, a synthetic carrier). A def copy (`fresh_def`) does not
        carry it: its provider decides the copy. A pre-seal reader asks
        `written_body_yields`."""

    @property
    def is_generator(self) -> bool:
        """The body yields (`body_yields`)."""
        return self.body_yields

    @property
    def written_body_yields(self) -> bool:
        """Whether the body as it stands now yields: the syntax answer, for
        the readers before the `expanded` seal listed in
        tpyc/sema/ratchet_written_body_yields_reads.txt. Not the semantic
        answer -- a macro may still add or remove a `yield`."""
        return body_contains_yield(self.body or [])

    @property
    def has_c_linkage(self) -> bool:
        """A @native(binding="C") or @export(binding="C") function."""
        return self.linkage in (FunctionLinkage.NATIVE_C,
                                FunctionLinkage.EXPORT_C)

    @property
    def declares_whole_readonly(self) -> bool:
        """`FunctionInfo.declares_whole_readonly` of the declaration."""
        return whole_readonly_declared(self.declared_readonly,
                                       self.auto_readonly_params_resolved,
                                       self.is_pure)

    @property
    def emits_whole_const(self) -> bool:
        """`FunctionInfo.emits_whole_const` of the declaration."""
        return self.emits_const and not self.auto_readonly_params_resolved

    @property
    def genexpr_loop(self) -> 'TpyForEach | None':
        """The loop a generator expression's function is: its whole body, the
        source's for-each around the filters and the yield. None for any
        other function."""
        if not self.is_genexpr or not self.body:
            return None
        loop = self.body[0]
        return loop if isinstance(loop, TpyForEach) else None

    @property
    def genexpr_loops(self) -> 'list[TpyForEach]':
        """Every loop of a generator expression's function, one per `for`
        clause, outermost (`genexpr_loop`) first. Empty for any other
        function."""
        loops: list[TpyForEach] = []
        stmts: list[TpyStmt] = [self.genexpr_loop] if self.genexpr_loop else []
        while stmts:
            nxt: list[TpyStmt] = []
            for s in stmts:
                if isinstance(s, TpyForEach):
                    loops.append(s)
                    nxt.extend(s.body)
                elif isinstance(s, TpyIf):
                    nxt.extend(s.then_body)
            stmts = nxt
        return loops

    def is_capture(self, pname: str) -> bool:
        """Whether `pname` is a lexical capture rather than an argument the
        caller hands over: it binds the enclosing variable, whatever that
        variable owns and in whatever C++ form it holds it there. This body
        never owns it, so it never moves from it."""
        return pname in self.capture_params

    def takes_ownership_of(self, pname: str, ptype: 'TpyType') -> bool:
        """Whether this body owns what parameter `pname` (declared `ptype`)
        carries: an ownership-transfer parameter (`param_takes_ownership`)
        that the caller hands over, never a capture."""
        return not self.is_capture(pname) and param_takes_ownership(ptype)

    @property
    def is_written_def(self) -> bool:
        """A def the source writes, not the clone method expansion derives
        from one (an `@auto_readonly` mutable clone, an `auto_own`
        borrowing clone): a set's members, counted as the program wrote
        them."""
        return not (self.is_auto_readonly_mutable_clone
                    or self.is_auto_own_borrowing_clone)

    @property
    def is_overload_stub(self) -> bool:
        return self.overload_form is not None

    @property
    def is_typing_overload_stub(self) -> bool:
        """A `typing.overload` stub (not a `@dispatch` variant): read only
        while its set is turned into `@dispatch` copies of the trailing
        implementation, one per stub."""
        return self.overload_form is OverloadForm.OVERLOAD

    @property
    def is_lifecycle_hook(self) -> bool:
        """A record method the generated special members run around
        (`TpyRecord.del_method` / `copy_method` / `move_method`): its `self`
        is not an initialized object borrowed for a call."""
        return self.is_method and self.name in LIFECYCLE_HOOKS

    @property
    def receiver_name(self) -> str | None:
        """The name a method's body binds on entry for its implicit first
        slot: `self`, `cls` on a classmethod; None for a static method or a
        function."""
        if self.is_classmethod:
            return "cls"
        if self.is_method and not self.is_staticmethod:
            return "self"
        return None

    @property
    def is_initializer(self) -> bool:
        """A record's `__init__` body (`TpyRecord.init_method` or one of its
        overloads): its `self` is storage under construction."""
        return self.is_method and self.name == INIT_METHOD

    @property
    def is_extern_c(self) -> bool:
        return self.linkage == FunctionLinkage.EXPORT_C

    @property
    def is_export(self) -> bool:
        return self.linkage == FunctionLinkage.EXPORT_C

    @property
    def extern_name(self) -> str | None:
        return self.native_name


@dataclass
class TpyRecord:
    """Record (class) definition.

    For generic records like Stack[T]:
    - type_params stores the type parameter names (e.g., ["T"])
    - type_param_kinds stores the kind of each type param (TYPE or INT)
    - type_param_bounds stores bounds for each bounded type param (e.g., {"T": Comparable})

    For generic records with integer type params like Matrix[T, N: int]:
    - type_params = ["T", "N"]
    - type_param_kinds = [TYPE, INT]

    For class inheritance:
    - bases stores the parsed base types (classes or protocols)
    - Classification into parent class vs protocol implementations is done in sema
    """
    name: str
    fields: list[FieldInfo]
    methods: list[TpyFunction] = field(default_factory=list)
    type_params: list[str] = field(default_factory=list)
    type_param_kinds: list[TypeParamKind] = field(default_factory=list)
    # Between parse and the post-parse resolve_refs pass, bounds
    # may hold TypeRefNode in place of TpyType.  All readers post-pre-pass
    # see TpyType.
    type_param_bounds: 'dict[str, TpyType | TypeRefNode]' = field(default_factory=dict)
    # Between parse and the post-parse resolve_refs pass, bases
    # may hold TypeRefNode in place of TpyType.  All readers post-pre-
    # pass see TpyType.
    bases: 'list[TpyType | TypeRefNode]' = field(default_factory=list)
    linkage: RecordLinkage = RecordLinkage.DEFAULT
    native_name: str | None = None
    is_nocopy: bool = False
    is_frozen: bool = False
    is_typed_dict: bool = False
    is_total_false: bool = False  # TypedDict(total=False): all fields Optional
    # The field names as first built, recorded by `order_fields_by_init`
    # where the fields take `__init__` assignment order early; None: the
    # fields are in the order they were built. The emitted member order is
    # decided over this sequence (`RecordInfo.emitted_member_order`).
    first_built_field_names: tuple[str, ...] | None = None
    builtin_type_key: str | None = None
    # @virtual_raise: the class's C++ __raise__ dispatches (not `throw *this`),
    # so `raise X(args)` must route through it, not the fresh-throw peephole.
    virtual_raise: bool = False
    # @native(indirecting=True): record owns indirect (heap-backed) storage
    # of its type parameter that the compiler cannot introspect (e.g. list/
    # dict/set, or a user @native record wrapping a C++ unique_ptr).
    # Consulted by cycle detection so the type breaks recursive size cycles.
    # User TPy records with a Ptr[T] field do NOT set this -- the field walk
    # infers indirection structurally.
    is_indirecting: bool = False
    # @native(elements=True): a value owns the values of its type arguments
    # as elements in storage of its own (see TypeDef.owns_elements).
    owns_elements: bool = False
    # @native(borrowing_view=True): every value of this (value) type is a
    # borrow handle into storage it does not own, so returns and yields of
    # it are lifetime-checked.
    is_borrowing_view: bool = False
    # @native(iter_yields_ref_tuple_proxies=True): iterating yields tuples of
    # references by value (see TypeDef.iter_yields_ref_tuple_proxies).
    iter_yields_ref_tuple_proxies: bool = False
    # Send/Sync trait overrides: True from @unsafe_send/@unsafe_sync,
    # False from @nosend/@nosync, None = structural auto-derive
    send_override: bool | None = None
    sync_override: bool | None = None
    # Conditional overrides from @unsafe_send/@unsafe_sync (if_params_*): a tuple of
    # marker-trait qnames every type param must satisfy for the trait to hold;
    # None = not conditional. Evaluated per instantiation.
    send_override_when: tuple[str, ...] | None = None
    sync_override_when: tuple[str, ...] | None = None
    move_override: bool | None = None   # False from @nomove; None = structural
    pending_macros: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    # The macro decorators spelled through a module (`@m.dataclass`), by
    # qname, with where: CPython reads the name off that module there.
    module_macro_reads: dict[str, SourceLocation] = field(default_factory=dict)
    # Callbacks registered via `ClassInfo.defer_until_macros_complete()`.
    # Run after the eager macro pass so a macro can inspect the final
    # method set produced by composition (e.g. @total_ordering picking
    # an anchor among ordering ops other macros may add).
    pending_deferred_macros: list[Any] = field(default_factory=list)
    # Set by sema as each class macro applies: its qname (the macro's own
    # module, through any re-export), whatever the macro generated.
    applied_macros: list[str] = field(default_factory=list)
    # The positional match names a class macro set.
    macro_match_args: tuple[str, ...] | None = None
    nested_records: list[TpyRecord] = field(default_factory=list)
    nested_enums: list[TpyEnum] = field(default_factory=list)
    # Bare `@export` inside an ext module: expose this class to the
    # host CPython module as a real Python type (PyType_FromSpec). Mirrors
    # TpyFunction.exposed_to_host; the record keeps DEFAULT linkage (the glue
    # is separate). Set only by the parser inside an ext_module.
    exposed_to_host: bool = False
    # Set on the companion record an `Enum` body's methods live on
    # (`__enum_<Name>`): the enum's name. The companion is never bound in the
    # module namespace; only the enum's EnumInfo reaches it.
    enum_companion_of: str | None = None
    # By field name, the annotation of a class-body declaration (an
    # instance field or a class constant) as written when it holds a `_`,
    # resolved again once the value fills it
    # (`TypeResolver.resolve_written`).
    written_annotations: 'dict[str, WrittenAnnotation]' = field(
        default_factory=dict, repr=False)

    @property
    def display_name(self) -> str:
        """The name a diagnostic spells: an enum's companion is the enum the
        user wrote, never its internal record name."""
        return self.enum_companion_of or self.name

    # The class body's leading string literal. A function/method keeps its
    # docstring as `body[0]`, but a record has no statement body to read it
    # back from, so the text is captured here at parse time. Consumed only by
    # the CPython-extension glue (`Py_tp_doc`).
    docstring: str | None = None
    loc: SourceLocation | None = None

    def with_nested(self) -> 'Iterator[TpyRecord]':
        """The class, then the classes nested in it, depth first."""
        yield self
        for nested in self.nested_records:
            yield from nested.with_nested()

    @property
    def init_method(self) -> Optional[TpyFunction]:
        """Get __init__ method if present."""
        return next((m for m in self.methods if m.name == INIT_METHOD), None)

    def _lifecycle_hook(self, name: str) -> Optional[TpyFunction]:
        return next((m for m in self.methods if m.name == name), None)

    @property
    def del_method(self) -> Optional[TpyFunction]:
        """Get __del__ method if present (the destructor body, under the drop flag)."""
        return self._lifecycle_hook(DEL_HOOK)

    @property
    def copy_method(self) -> Optional[TpyFunction]:
        """Get __copy__ method if present (custom copy ctor body)."""
        return self._lifecycle_hook(COPY_HOOK)

    @property
    def move_method(self) -> Optional[TpyFunction]:
        """Get __move__ method if present (custom relocating move ctor body)."""
        return self._lifecycle_hook(MOVE_HOOK)


@dataclass
class TpyProtocol:
    """Protocol definition for structural subtyping."""
    name: str
    methods: list[MethodSignature]
    # Between parse and the post-parse resolve_refs pass, field
    # types may hold TypeRefNode in place of TpyType.
    fields: 'list[tuple[str, TpyType | TypeRefNode]]' = field(default_factory=list)
    type_params: list[str] = field(default_factory=list)
    # Parallel with type_params; protocols carry TYPE parameters only.
    type_param_kinds: list[TypeParamKind] = field(default_factory=list)
    # Bounds of the bounded type params (`T: ValueType`), as for a record.
    type_param_bounds: 'dict[str, TpyType | TypeRefNode]' = field(default_factory=dict)
    # Parent protocols. Parser emits TypeRefNode (TpyTypeRef) entries; sema's
    # resolve_refs pass replaces them in place with NominalType. Generic
    # parents like `Iterable[T]` carry their type args in NominalType.type_args.
    parent_protocols: 'list[NominalType | TypeRefNode]' = field(default_factory=list)
    is_dynamic: bool = False
    is_runtime_checkable: bool = False
    cpp_concept: str | None = None
    loc: SourceLocation | None = None


@dataclass
class TpyEnum:
    """Enum definition -- symbolic constants grouped under a named type."""
    name: str
    members: list[tuple[str, int, SourceLocation | None]]  # auto() already resolved to int by parser
    is_int_enum: bool = False
    # CPython's ReprEnum flavor (an `IntEnum` base, not an `int, Enum`
    # mixin): str() and format() give the member's value, not `E.MEMBER`.
    str_is_value: bool = False
    underlying_type_name: str | None = None  # e.g. "int", "int8", "uint32"
    is_native: bool = False
    native_name: str | None = None  # raw @native arg; sema normalizes to canonical ::-prefixed form
    # Per-member C++ rename map (Python name -> C++ enumerator name). Used
    # for @native enums where the C++ side has a name TPy can't spell
    # (Python keywords like `None`) or uses a different convention.
    # Members without an entry use the Python name as the C++ name.
    cpp_member_names: dict[str, str] = field(default_factory=dict)
    # True when the user spelled at least one explicit integer literal as a
    # member value. For @native enums this triggers per-member static_assert
    # emission so the TPy-declared value is verified against the C++ side at
    # compile time. False when all members used auto() / native_member()
    # (the user opted out of declaring values; C++ is the truth).
    has_explicit_values: bool = False
    # True for a bare `@export` enum in an ext_module: recreated as a CPython
    # IntEnum/Enum at PyInit_. Mirrors TpyFunction/TpyRecord.exposed_to_host.
    exposed_to_host: bool = False
    # The enum body's leading string literal, captured here for the same
    # reason TpyRecord's is: there is no statement body to read it back
    # from. Consumed only by the CPython-extension glue.
    docstring: str | None = None
    # The record carrying the body's `def`s, or None when it declares none.
    companion: 'TpyRecord | None' = None
    loc: SourceLocation | None = None


@dataclass
class ParseWarning:
    """A warning generated during parsing."""
    message: str
    loc: SourceLocation | None


@dataclass
class ModuleDirectives:
    """Module-level compiler settings from the module's `__tpy__` dict."""
    # Each entry: (include_path, platform_filter_or_None)
    includes: list[tuple[str, str | None]] = field(default_factory=list)
    # Each entry: (lib_name, platform_filter_or_None)
    link_libs: list[tuple[str, str | None]] = field(default_factory=list)
    # Third-party library declarations: (registry_name, platform_filter).
    # Resolved at build time via tpyc.build.third_party into include paths,
    # link flags, and CMake snippets based on the user's selected mode.
    third_party_deps: list[tuple[str, str | None]] = field(default_factory=list)
    # `__tpy__["mod"]`; None for an ordinary module.
    kind: 'Literal["native", "macro", "ext"] | None' = None
    # Override C++ namespace (replaces tpyapp::module_name)
    cpp_namespace: str | None = None

    @property
    def native_module(self) -> bool:
        return self.kind == "native"

    @property
    def ext_module(self) -> bool:
        """CPython extension module: @export exposes to the host interpreter
        and the build emits a PyInit_-exporting .so instead of an executable."""
        return self.kind == "ext"


# What a top-level statement is to CPython's run (`RunStatement.node`).
RunNode = (ImportRecord | TpyRecord | TpyFunction | TpyProtocol | TpyEnum
           | AllUpdate | str | list[TpyStmt] | None)


@dataclass
class TpyModule:
    """Top-level module."""
    records: list[TpyRecord]
    functions: list[TpyFunction]
    protocols: list[TpyProtocol] = field(default_factory=list)
    enums: list[TpyEnum] = field(default_factory=list)
    top_level_stmts: list[TpyStmt] = field(default_factory=list)
    # The module's leading string literal. Captured here rather than read
    # back from `top_level_stmts[0]`: later passes prepend synthesized decls,
    # so the docstring's position is not stable. Consumed only by the
    # CPython-extension glue (`m_doc`).
    docstring: str | None = None
    source_lines: list[str] = field(default_factory=list)  # Original source lines for source mapping
    # Import tracking: module_name -> set of (original_name, local_name) tuples (for "from X import Y as Z")
    #                  (none for "import X" and "from X import *")
    imports: dict[str, set[tuple[str, str]]] = field(default_factory=dict)
    # Module's own `__all__` literal, captured at parse time. `None` when
    # the module does not define `__all__`; consumers treat that as "no
    # filter applied beyond the leading-underscore rule".
    module_all: frozenset[str] | None = None
    # Source location of the `__all__` literal (the assignment's RHS), used
    # for diagnostics that point at the `__all__` declaration -- e.g. the
    # phantom-name warning when `__all__` lists a name the module does not
    # actually export. None whenever `module_all` is None.
    module_all_loc: SourceLocation | None = None
    # Every top-level statement, in source order (`RunStatement`).
    run_statements: list[RunStatement] = field(default_factory=list)
    # Every top-level import statement, in source order: what discovery
    # loads, one statement at a time (the parser's, or a frontend's in the
    # order it emitted them).
    import_records: list[ImportRecord] = field(default_factory=list)
    # `from __future__ import annotations`: no annotation is evaluated at
    # import.
    future_annotations: bool = False
    # Modules to resolve as files: {module_name: line_number}
    user_module_imports: dict[str, int] = field(default_factory=dict)
    # Type aliases (e.g., Shape = Circle | Rect) -> (resolved type, source
    # location, type_params, type_param_kinds).  `type_params` /
    # `type_param_kinds` are non-empty only for generic aliases
    # (`type Tree[T] = ...`); v1 of generic aliases keeps storage
    # extensible without consuming type_params yet -- see
    # `docs/GENERIC_RECURSIVE_ALIASES_DESIGN.md`.
    # Between parse and the component alias step, alias RHS values hold
    # TypeRefNode in place of TpyType (`sema.alias_step`).
    type_aliases: 'dict[str, tuple[TpyType | TypeRefNode, SourceLocation | None, list[str], list[TypeParamKind]]]' = field(default_factory=dict)
    # Parser warnings, and the warnings resolving its type refs adds
    parse_warnings: list[ParseWarning] = field(default_factory=list)
    # Module-level `__tpy__` settings
    directives: ModuleDirectives = field(default_factory=ModuleDirectives)
    # Union type aliases that need wrapper-struct representation (self-recursive)
    recursive_union_names: set[str] = field(default_factory=set)
    # When CPython evaluates each alias body: EAGER for an assignment
    # (`Shape = Circle | Rect`), which may then name only aliases declared
    # before it; LAZY for a `type` statement (`parse.imports.EvalKind`, which
    # this module sits below)
    alias_eval_kinds: dict[str, Enum] = field(default_factory=dict)
    # Parser resolver: a TypeResolver instance attached at end-of-parse
    # that resolves a TypeRefNode (emitted by the walker at annotation
    # sites) to a TpyType.  Sema invokes `resolver.resolve(ref, scope)`
    # via `TypeOperations.resolve_type_ref` when a writer encounters an
    # unresolved ref.  Holds a back-reference to the parser so it carries
    # live resolution state (the registry, the class body being parsed); the
    # module's outer names are its `chain`.
    resolver: 'Any | None' = None
    # Opaque, module-scoped payload a frontend plugin hands to its own
    # `@function_macro`s (set by lowering from `FrontendModule.macro_data`;
    # always None for parser-produced modules). The function-macro phase
    # exposes it as `ctx.module_data`.
    macro_data: 'Any' = None
    # `run_bindings.written_bindings`' and `reached_bindings`' tables,
    # each built at its first read.
    bindings_written: 'ModuleBindings | None' = field(default=None, repr=False,
                                                      compare=False)
    bindings_reached: 'ModuleBindings | None' = field(default=None, repr=False,
                                                      compare=False)

    @fact(Seal.WORKSPACE, Kind.BODY)
    def takings(self) -> 'IdentityMap[Any, dict[Any, Any]]':  # type: ignore[empty-body]
        """What each place of the module that takes ownership does with the
        parts it is given, by the node holding the place and the place's
        role in it: new, moved, copied or shared (`sema/takings.py`). A
        closure holds a place per variable it captures."""

    @fact(Seal.PHASE2, Kind.BODY)
    def settled_types(self) -> 'Any':  # type: ignore[empty-body]
        """The type each number literal of the module, and each tuple literal
        holding one, takes at each slot it enters, and the settled type of
        each expression typed by a literal or a pending type
        (`sema/settled.py`, read through `settled.final_type`)."""

    def all_records(self) -> list[TpyRecord]:
        """All records including nested, in definition order (depth-first)."""
        return [r for record in self.records for r in record.with_nested()]

    def all_enums(self) -> list[TpyEnum]:
        """All enums including those nested inside records, in definition order."""
        result: list[TpyEnum] = list(self.enums)
        def collect(records: list[TpyRecord]) -> None:
            for r in records:
                result.extend(r.nested_enums)
                collect(r.nested_records)
        collect(self.records)
        return result


def is_docstring(stmt: TpyStmt) -> bool:
    """True for a bare string-literal expression statement -- i.e. the
    syntactic form Python recognises as a docstring at the top of a
    function/method/class/module body.
    """
    return isinstance(stmt, TpyExprStmt) and isinstance(stmt.expr, TpyStrLiteral)


def is_super_del_call(stmt: TpyStmt) -> bool:
    """Check if a statement is a super().__del__() call."""
    if isinstance(stmt, TpyExprStmt):
        expr = stmt.expr
        if isinstance(expr, TpyMethodCall) and expr.method == "__del__":
            return expr.super_parent_type is not None
    return False


def is_base_init_call(stmt: TpyStmt) -> bool:
    """True for super().__init__(...) or BaseN.__init__(self, ...). Both forms
    belong in the init section and hoist into the C++ member initializer list.
    """
    if isinstance(stmt, TpyExprStmt):
        expr = stmt.expr
        if isinstance(expr, TpyMethodCall) and expr.method == "__init__":
            return (expr.super_parent_type is not None
                    or expr.unbound_self_parent_type is not None)
    return False


def is_init_trivia(stmt: TpyStmt) -> bool:
    """A docstring, `pass` or `global` / `nonlocal` declaration in
    `__init__`: it runs nothing, so it neither displaces a
    parent-initializer call from the leading run nor closes the init
    section."""
    return is_docstring(stmt) or isinstance(
        stmt, (TpyPassStmt, TpyGlobal, TpyNonlocal))


def is_module_declaration(stmt: TpyStmt) -> bool:
    """A module-level statement that runs none of the module's own code:
    an import, a bare `name: T` declaration, a docstring or `pass`."""
    return (isinstance(stmt, TpyImport) or is_init_trivia(stmt)
            or (isinstance(stmt, TpyVarDecl) and stmt.init is None))


def runs_no_init_code(stmt: TpyStmt) -> bool:
    """A module-level statement the module's init runs no code for: a
    declaration, a `Final` constant (a compile-time constant emitted at
    namespace scope) or a `native_global(...)` binding (defined outside the
    module). The import-cycle gate keeps the narrower
    `is_module_declaration`: a constant there would need a peer's header to
    carry it first. For a DIRECT module-level statement it being true
    implies the top-level lowering emits none of the module's own code for
    it (an import emits only the imported modules' init calls); the
    lowering's no-op arms answer a different question -- about a position,
    which also covers statements nested in module-level blocks."""
    return (is_module_declaration(stmt)
            or (isinstance(stmt, TpyVarDecl)
                and (stmt.is_final or stmt.linkage != VarLinkage.DEFAULT)))


def init_leading_run_end(body: list[TpyStmt]) -> int:
    """Index of the first `__init__` statement that is neither trivia nor a
    parent-initializer call. Only the calls before it keep their CPython
    meaning when C++ runs them from the member initializer list, ahead of
    every body statement."""
    for i, stmt in enumerate(body):
        if not (is_init_trivia(stmt) or is_base_init_call(stmt)):
            return i
    return len(body)


def collect_name_refs(expr: TpyExpr, *, into_lambdas: bool = False) -> set[str]:
    """The names `expr` reads from the scope it is written in
    (`comp_free_reads`): a comprehension's own variables are not such reads.

    `into_lambdas` also walks a lambda's body, less its parameters -- for a
    caller asking which names the expression can READ rather than which
    ones it reads where it stands (a lambda's body runs later).
    """
    return {r.name for r in _free_reads(expr, into_lambdas)}


def comp_free_reads(expr: TpyExpr) -> list[TpyName]:
    """The name reads `expr` makes of the scope it is written in: a nested
    comprehension's or lambda's own variables are not such reads (clause 0's
    iterable of a nested comprehension is, it runs outside that scope)."""
    return _free_reads(expr, True)


class CompScope(NamedTuple):
    """The scope a comprehension (list, set, dict or generator) opens.
    `outer`, clause 0's iterable, runs in the enclosing scope; each `inner`
    part runs inside, once per item of the clause it is paired with (a
    clause's filters and the next clause's iterable; the element after the
    last clause), in CPython's evaluation order; `bound` is every name the
    clauses bind."""
    outer: TpyExpr
    inner: tuple[tuple[TpyExpr, int], ...]
    bound: frozenset[str]


def comp_scope(expr: TpyExpr) -> CompScope | None:
    """`expr`'s own scope if it is a comprehension, else None."""
    if not isinstance(expr, (TpyListComprehension, TpySetComprehension,
                             TpyDictComprehension, TpyGeneratorExpression)):
        return None
    gens = expr.generators
    inner: list[tuple[TpyExpr, int]] = []
    for i, gen in enumerate(gens):
        inner += [(c, i) for c in gen.conditions]
        if i + 1 < len(gens):
            inner.append((gens[i + 1].iterable, i))
    last = len(gens) - 1
    inner += [(e, last)
              for e in expr.children()[len(comp_clause_children(gens)):]]
    return CompScope(gens[0].iterable, tuple(inner),
                     frozenset(n for gen in gens for n in gen.targets))


def _free_reads(expr: TpyExpr, into_lambdas: bool) -> list[TpyName]:
    if isinstance(expr, TpyName):
        return [expr]
    if isinstance(expr, TpyLambda):
        if not into_lambdas:
            return []
        params = set(expr.param_names)
        return [r for r in _free_reads(expr.body, into_lambdas)
                if r.name not in params]
    scope = comp_scope(expr)
    if scope is not None:
        out = _free_reads(scope.outer, into_lambdas)
        for e, _ in scope.inner:
            out += [r for r in _free_reads(e, into_lambdas)
                    if r.name not in scope.bound]
        return out
    return [r for child in expr.children()
            for r in _free_reads(child, into_lambdas)]


def comp_sinks(expr: 'TpyListComprehension | TpySetComprehension '
                      '| TpyDictComprehension') -> list[TpyExpr]:
    """The expression(s) a comprehension evaluates per innermost iteration
    after its filters: the element, or the dict key and value."""
    if isinstance(expr, TpyDictComprehension):
        return [expr.key_expr, expr.value_expr]
    return [expr.element_expr]


def expr_reads_self_field(expr: TpyExpr, fields: set[str]) -> bool:
    """True if `expr` reads `self.X` for any X in `fields`, or makes any
    `self.method(...)` call while `fields` is non-empty (methods can read
    arbitrary fields, so we treat them conservatively).

    Intended for ordering checks between an own-field MIL hoist and prior
    body writes to `self.*`. Not a general-purpose aliasing oracle -- the
    method-call rule is over-conservative for that one use case.

    See also `expr_contains_self_method_call` -- the method-only variant
    (no field-name set, filters out static-method calls). Pick that one
    when you only care whether any instance method on self was invoked.
    """
    if not fields:
        return False
    stack: list[TpyExpr] = [expr]
    while stack:
        node = stack.pop()
        if isinstance(node, TpyFieldAccess):
            if isinstance(node.obj, TpyName) and node.obj.name == "self":
                if node.field in fields:
                    return True
        elif isinstance(node, TpyMethodCall):
            if isinstance(node.obj, TpyName) and node.obj.name == "self":
                return True
        # TODO: walk through parse.nodes.walk_expr_tree (the shared pruning visitor) instead of an own children() loop.
        stack.extend(node.children())
    return False


def expr_contains_self_method_call(expr: TpyExpr) -> bool:
    """True if `expr` contains any non-static `self.method(...)` call.

    Used by __init__ analysis to flag method calls in field-init RHS that
    might observe still-uninitialized fields.

    See also `expr_reads_self_field` -- combines field-read detection
    (for a caller-supplied set of field names) with method-call
    detection. Pick that one when you also need to know if specific
    self.X reads occur, not just method calls.
    """
    stack: list[TpyExpr] = [expr]
    while stack:
        node = stack.pop()
        if isinstance(node, TpyMethodCall):
            if (isinstance(node.obj, TpyName)
                    and node.obj.name == "self"
                    and not node.is_static_call):
                return True
        # TODO: walk through parse.nodes.walk_expr_tree (the shared pruning visitor) instead of an own children() loop.
        stack.extend(node.children())
    return False


def collect_top_level_local_names(stmts: list[TpyStmt]) -> set[str]:
    """Collect names bound by top-level statements in a function body.

    Covers the forms that introduce locals at this scope: `x = ...` /
    `x: T = ...` (TpyVarDecl) and `a, b = ...` (TpyTupleUnpack). Does NOT descend into control flow:
    names bound inside `if`, `for`, `while`, etc. are not included --
    callers reasoning about the top-level MIL/init split only need
    names visible at statement depth 0.
    """
    names: set[str] = set()
    for s in stmts:
        if isinstance(s, TpyVarDecl):
            names.add(s.name)
        elif isinstance(s, TpyTupleUnpack):
            names.update(t for t in s.targets if t is not None)
    return names


def is_stable_address_lvalue(expr: TpyExpr) -> bool:
    """True iff `expr` resolves to a stable lvalue: a bare name (local /
    parameter / frame field) or a chain of field accesses rooted at a
    name. Subscripts, calls, binops, conditional / comprehension
    expressions return temporaries whose address would dangle across
    an async suspension or a stored borrow.

    Stricter than `sema/compatibility.py::is_lvalue`: subscripts
    (addressable in C++ but yield container-element temporaries
    across suspensions) and `TpyCoerce` (sema-only wrapper, doesn't
    reach codegen) are both excluded.
    """
    e = expr
    while isinstance(e, TpyFieldAccess):
        e = e.obj
    return isinstance(e, TpyName)


def stmt_has_any_suspension(stmt: TpyStmt) -> bool:
    """Walk a statement (its expression slots and sub_bodies) for any
    suspension point -- a `TpyAwait` (async) or a `TpyYield` (generator).
    `async with` and `async for` always count even when their bodies have
    none: the `__aenter__` / `__aexit__` / `__anext__` calls are themselves
    suspensions. Does not descend into nested function/lambda bodies (a
    suspension there belongs to the inner callable, not this one)."""
    if isinstance(stmt, TpyYield):
        return True
    if isinstance(stmt, TpyWith) and stmt.is_async:
        return True
    if isinstance(stmt, TpyForEach) and stmt.is_async:
        return True

    def walk_expr(e: TpyExpr | None) -> bool:
        if e is None:
            return False
        if isinstance(e, TpyAwait):
            return True
        # TODO: walk through parse.nodes.walk_expr_tree (the shared pruning visitor) instead of an own children() loop.
        for c in (e.children() if hasattr(e, "children") else ()):
            if walk_expr(c):
                return True
        return False

    if hasattr(stmt, "exprs"):
        for e in stmt.exprs():
            if walk_expr(e):
                return True
    if hasattr(stmt, "sub_bodies"):
        for body in stmt.sub_bodies():
            for s in body:
                if stmt_has_any_suspension(s):
                    return True
    return False


def stmts_have_any_suspension(stmts: list[TpyStmt]) -> bool:
    return any(stmt_has_any_suspension(s) for s in stmts)


def stmts_have_any_return(stmts: list[TpyStmt]) -> bool:
    """True if any of `stmts` (recursively through sub_bodies) contains a
    TpyReturn. Does not descend into nested function/lambda bodies."""
    for s in stmts:
        if isinstance(s, TpyReturn):
            return True
        if hasattr(s, "sub_bodies"):
            for b in s.sub_bodies():
                if stmts_have_any_return(b):
                    return True
    return False


def read_names(e: TpyExpr) -> set[str]:
    """Every name an expression reads, nested sub-expressions included."""
    out: set[str] = set()
    stack = [e]
    while stack:
        n = stack.pop()
        if isinstance(n, TpyName) and not is_bound_callee(n):
            out.add(n.name)
        # TODO: walk through parse.nodes.walk_expr_tree (the shared pruning visitor) instead of an own children() loop.
        stack.extend(n.children())
    return out


def written_names(stmt: TpyStmt, *, match_binds: bool = True,
                  walrus: bool = True) -> set[str]:
    """Roots written AT NAME LEVEL by `stmt` itself (not its sub-bodies) --
    a rebind, bare-name value write, re-decl, unpack target, `del name`, a
    compound statement's OWN binding targets (a for-loop's loop var, a
    `with ... as` name, an `except ... as` name, a `match` arm's capture
    patterns), or a walrus target anywhere in the statement's expressions.
    Field/subscript writes THROUGH a root (`bb.val = 9`, `del bb[k]`) are
    excluded: an aliasing binding (a match capture's `auto&`) lowers a
    through-write identically -- only a write to the binding NAME itself has
    no aliasing render. Comprehension loop vars are their own scope in
    Python 3 and are correctly NOT surfaced (they are not statement-level
    for-targets and not walrus targets).

    `match_binds=False` drops the match-capture names, leaving only the binds
    that WRITE THROUGH an enclosing alias. A match arm binds its captures by
    re-seating (pointer form) or assigning (value form) the binding itself, so
    it rebinds the name without writing through an outer alias of it; every
    other form here writes through. Callers asking "is this name rebound?" for
    scoping want the default; callers asking "would this corrupt the object an
    outer alias points at?" want False.

    `walrus=False` leaves the walrus targets out, for a caller that counts
    them one by one (`walrus_bindings`)."""
    return set(written_name_list(stmt, match_binds=match_binds, walrus=walrus))


def written_name_list(stmt: TpyStmt, *, match_binds: bool = True,
                      walrus: bool = True) -> list[str]:
    """`written_names` in the order the statement writes them."""
    out: list[str] = []
    if isinstance(stmt, TpyAugAssign):
        if isinstance(stmt.target, TpyName):
            out.append(stmt.target.name)
    elif isinstance(stmt, TpyVarDecl):
        out.append(stmt.name)
    elif isinstance(stmt, TpyTupleUnpack):
        out.extend(name for name in stmt.targets if name is not None)
    elif isinstance(stmt, TpyDelVar):
        out.extend(stmt.names)
    elif isinstance(stmt, TpyForEach):
        out.append(stmt.var)
    elif isinstance(stmt, TpyWith):
        out.extend(item.target for item in stmt.items
                   if item.target is not None)
    elif isinstance(stmt, TpyTry):
        # `except E as v:` binds v -- sub_bodies() covers the handler
        # BODIES only, not the binding names.
        out.extend(h.binding for h in stmt.handlers
                   if h.binding is not None)
    elif isinstance(stmt, TpyNestedDef):
        out.append(stmt.func.name)
    elif isinstance(stmt, TpyMatch) and match_binds:
        # A `match` is not its own scope in Python: an arm's captures bind the
        # ENCLOSING function's locals, so a nested match reusing an outer
        # capture name rebinds it rather than shadowing it.
        for case in stmt.cases:
            out.extend(n.name for n in iter_capture_bindings(case.pattern))

    if walrus:
        out.extend(ne.target for ne in walrus_bindings(stmt))
    return list(dict.fromkeys(out))


def is_conditional_region(e: TpyExpr) -> bool:
    """`e` runs some of its parts conditionally, repeatedly or later: a
    ternary, `and` / `or`, a chained comparison, a comprehension, a
    generator expression or a lambda."""
    return isinstance(e, (TpyIfExpr, TpyListComprehension,
                          TpySetComprehension, TpyDictComprehension,
                          TpyGeneratorExpression, TpyLambda,
                          TpyChainedCompare)) or (
        isinstance(e, TpyBinOp) and e.op in ("&&", "||"))


def surely_evaluated_children(e: TpyExpr) -> list[TpyExpr]:
    """The children of `e` evaluated whenever `e` is: every child, but of a
    conditional region (`is_conditional_region`) only the part that runs
    first -- a ternary's condition, the left operand of `and` / `or`, a
    chained comparison's first link, a comprehension's first iterable, and
    nothing of a lambda; of a membership test over a tuple literal, the
    needle and the first element (the C++ test compares the elements in
    turn, BUGS.md#tuple-literal-membership-needle-and-order)."""
    if (isinstance(e, TpyBinOp) and e.op in ("in", "not in")
            and isinstance(e.right, TpyTupleLiteral)):
        return [e.left] + e.right.elements[:1]
    if not is_conditional_region(e):
        return e.children()
    if isinstance(e, TpyIfExpr):
        return [e.condition]
    if isinstance(e, TpyBinOp):
        return [e.left]
    if isinstance(e, TpyChainedCompare):
        return [e.left] + e.comparators[:1]
    if isinstance(e, (TpyListComprehension, TpySetComprehension,
                      TpyDictComprehension, TpyGeneratorExpression)):
        return [e.generators[0].iterable] if e.generators else []
    return []


def sure_walrus_targets(exprs: list[TpyExpr]) -> set[str]:
    """The names a walrus writes whenever `exprs` are evaluated: one reached
    from them through `surely_evaluated_children` alone."""
    out: set[str] = set()
    stack: list[TpyExpr] = list(exprs)
    while stack:
        e = stack.pop()
        if isinstance(e, TpyNamedExpr):
            out.add(e.target)
        stack.extend(surely_evaluated_children(e))
    return out


def walrus_bindings(stmt: TpyStmt) -> list['TpyNamedExpr']:
    """Every walrus node in `stmt`'s OWN expressions, outermost first.

    Sub-bodies are not descended into -- callers already walk those -- so this
    composes with a statement walk without visiting a nested body twice.
    """
    return expr_walruses(stmt.exprs())


def expr_walruses(exprs: 'Iterable[TpyExpr | None]'
                  ) -> list['TpyNamedExpr']:
    """Every walrus node under `exprs`, outermost first -- the one walrus
    enumeration `walrus_bindings` applies to a statement's expressions."""
    found: list[TpyNamedExpr] = []

    def collect(e: TpyExpr | None) -> None:
        if not isinstance(e, TpyExpr):
            return
        if isinstance(e, TpyNamedExpr):
            found.append(e)
        # TODO: walk through parse.nodes.walk_expr_tree (the shared pruning visitor) instead of an own children() loop.
        for c in e.children():
            collect(c)

    for e in exprs:
        collect(e)
    return found


def body_writes_name(body: list[TpyStmt], var: str,
                     *, match_binds: bool = True) -> bool:
    """Whether any statement in `body` (compound bodies included via
    sub_bodies) writes `var` at name level. See written_names for exactly
    what counts as a name-level write and what `match_binds` selects."""
    for s in body:
        if var in written_names(s, match_binds=match_binds):
            return True
        for inner in s.sub_bodies():
            if body_writes_name(inner, var, match_binds=match_binds):
                return True
    return False


def program_names(name: str, body: list[TpyStmt]) -> tuple[str | None, ...]:
    """The program's variables a local of `body` stands for, the names a
    diagnostic about it shows: the local itself, or for a temporary the
    parser or a desugar made, the variable it holds a value for
    (`TpyVarDecl.stands_for`) -- for the element holder of a
    tuple-unpacking `for` (`TpyForEach.is_tuple_unpack`), every target of
    its head unpack (None: `_`)."""
    found: list[tuple[str | None, ...]] = []

    def visit(s: TpyStmt) -> None:
        if found:
            return
        if (isinstance(s, TpyVarDecl) and s.name == name
                and s.stands_for is not None):
            found.append((s.stands_for,))
        elif (isinstance(s, TpyForEach) and s.is_tuple_unpack
              and s.var == name and s.body
              and isinstance(s.body[0], TpyTupleUnpack)):
            found.append(tuple(s.body[0].targets))

    walk_body_stmts(body, lambda e: None, visit)
    return found[0] if found else (name,)


def stamp_stands_for(temps: list[TpyStmt], target: str,
                     value: 'TpyExpr | None') -> None:
    """Stamp the temporaries among `temps` that `value` carries to the
    program's variable `target` -- the one `value` names, and through each
    copy one temporary makes of another, the one it names -- with
    `TpyVarDecl.stands_for`: display text, so a macro's generated name goes
    in as its plain spelling. Every temporary the parser or a desugar mints
    is stamped here; the first variable to claim one keeps it."""
    decls: dict[str, list[TpyVarDecl]] = {}

    def note(s: TpyStmt) -> None:
        if isinstance(s, TpyVarDecl):
            decls.setdefault(s.name, []).append(s)

    walk_body_stmts(temps, lambda e: None, note)
    work = [value.name] if isinstance(value, TpyName) else []
    while work:
        for d in decls.get(work.pop(), ()):
            if d.stands_for is None:
                d.stands_for = str(target)
                if isinstance(d.init, TpyName):
                    work.append(d.init.name)


def blocks_opened(stmts: list[TpyStmt]) -> list[TpyStmt]:
    """`stmts` with a macro's block replaced by its statements, which run
    whenever it is reached: for a reader of what one statement list runs, in
    order."""
    out: list[TpyStmt] = []
    for s in stmts:
        out += blocks_opened(s.body) if isinstance(s, TpyBlock) else [s]
    return out


def walk_body_stmts(
    stmts: list[TpyStmt],
    on_expr: Callable[[TpyExpr], None],
    on_stmt: Callable[[TpyStmt], None],
    *,
    on_stmt_expr: Callable[[TpyStmt, TpyExpr], None] | None = None,
    nested_defs: bool = False,
) -> None:
    """Walk statements calling on_expr/on_stmt. Recurses into a
    TpyNestedDef's body only under `nested_defs` (a separate scope).
    `on_stmt_expr`, when given, takes each expression in place of on_expr,
    with the statement that holds it."""
    for stmt in stmts:
        on_stmt(stmt)
        if isinstance(stmt, TpyNestedDef):
            if nested_defs:
                walk_body_stmts(stmt.func.body or [], on_expr, on_stmt,
                                on_stmt_expr=on_stmt_expr, nested_defs=True)
            continue
        for expr in stmt.exprs():
            if on_stmt_expr is None:
                on_expr(expr)
            else:
                on_stmt_expr(stmt, expr)
        for body in stmt.sub_bodies():
            walk_body_stmts(body, on_expr, on_stmt, on_stmt_expr=on_stmt_expr,
                            nested_defs=nested_defs)


def note_globals(func: TpyFunction) -> None:
    """Set `TpyFunction.names_global` of a function a macro gave its body, and
    of the defs in it."""
    func.names_global = names = []

    def note(stmt: TpyStmt) -> None:
        if isinstance(stmt, TpyGlobal):
            names.extend(stmt.names)
    walk_body_stmts(func.body or [], lambda _e: None, note)
    for nested in defs_in(func.body or []):
        note_globals(nested)


def defs_in(stmts: list[TpyStmt]) -> list[TpyFunction]:
    """The functions defined inside `stmts` and their blocks (`if c: def
    f(): ...`), not those nested in such a function: bodies of their own,
    analyzed where the walk meets them."""
    out: list[TpyFunction] = []
    for s in stmts:
        if isinstance(s, TpyNestedDef):
            out.append(s.func)
            continue
        for body in s.sub_bodies():
            out.extend(defs_in(body))
    return out


def value_capture_lambdas(stmts: list[TpyStmt], *, nested: bool = False
                          ) -> 'list[tuple[TpyLambda, tuple[TpyLambda, ...]]]':
    """The lambdas that copy their captures (`captures_by_value`) which
    `stmts` create at their own scope, in source order, each with the
    lambdas enclosing it there. A lambda's body is a scope of its own;
    `nested` walks into it too, since a lambda inside one that captures by
    reference copies the outer body's names all the same."""
    return [(lam, chain) for lam, chain in lambdas_of(stmts, nested=nested)
            if lam.captures_by_value]


def lambdas_of(stmts: list[TpyStmt], *, nested: bool = False
               ) -> 'list[tuple[TpyLambda, tuple[TpyLambda, ...]]]':
    """Every lambda of `value_capture_lambdas`' walk, whichever way it
    captures."""
    found: list[tuple[TpyLambda, tuple[TpyLambda, ...]]] = []

    def visit_in(chain: tuple[TpyLambda, ...]) -> Callable[[TpyExpr], bool]:
        def visit(e: TpyExpr) -> bool:
            if not isinstance(e, TpyLambda):
                return True
            found.append((e, chain))
            if nested:
                walk_expr_tree(e.body, visit_in(chain + (e,)))
            return False
        return visit

    walk_body_stmts(stmts, lambda e: walk_expr_tree(e, visit_in(())),
                    lambda s: None)
    return found


def walk_expr_tree(expr: TpyExpr, visit: Callable[[TpyExpr], bool]) -> None:
    """Pre-order walk of an expression and its `children()`. `visit` answers
    whether to descend into the node's children, so a visitor can judge a
    subtree as a whole (a field chain, a call with its callee name, a slice)
    and skip its parts; the other walks in this module and in sema each
    carry their own `children()` loop and are to move onto this one."""
    stack: list[TpyExpr] = [expr]
    while stack:
        node = stack.pop()
        if visit(node):
            stack.extend(reversed(node.children()))


# Non-node records a caller can actually meet, and so has to be told apart
# from a node: `SourceLocation` hangs off every node and carries no position
# in the tree of its own.
_NON_NODE_RECORDS = frozenset(('SourceLocation',))


def is_parse_node(obj: object) -> bool:
    """True for a dataclass INSTANCE declared in this module, other than the
    records listed above -- which is every parse-tree node.

    It is not an exact characterization of "node": the other dataclasses
    declared here (`ParseWarning`, `ModuleDirectives`, `RelativeImportKey`)
    answer True as well. Nothing is wrong with that today -- no tree walk and
    no per-function tracking state holds one -- but a caller that could meet
    one needs its own test. `ParseError` and the enums are not dataclasses,
    so they answer False.
    """
    kind = type(obj)
    return (kind.__module__ == __name__ and is_dataclass(kind)
            and kind.__name__ not in _NON_NODE_RECORDS)


def field_nodes(node: object) -> Iterator[tuple[str, object]]:
    """Each parse node `node` holds in a field -- directly, in a list or
    tuple, or as a dict value -- with the field's name: every node sema
    hangs off it too (a walrus's binding statement, a membership test's
    synthesized call, a generator expression's function), which
    `children()` leaves out."""
    for f in fields(node):  # type: ignore[arg-type]
        if f.name == "loc":
            continue
        v = getattr(node, f.name, None)
        if isinstance(v, (list, tuple)):
            for x in v:
                if is_parse_node(x):
                    yield f.name, x
        elif isinstance(v, dict):
            for x in v.values():
                if is_parse_node(x):
                    yield f.name, x
        elif is_parse_node(v):
            yield f.name, v


def keeps_argument_layout(attr: str, old: object, new: object) -> bool:
    """Whether a generic walk storing `new` in place of `old` at field
    `attr` of a node keeps a call's argument layout: an argument list or
    keyword dict replaced whole keeps its length (its operands may change;
    a layout change is the commit's or `relayout`'s)."""
    return (attr not in ("args", "kwargs")
            or not isinstance(old, (list, dict))
            or (isinstance(new, (list, dict)) and len(new) == len(old)))


def rewrite_elements(v: object, fix: Callable[[object], object]) -> object:
    """Store `fix(x)` back for every element `x` of list or dict `v`, or
    rebuild tuple `v` when an element changes; what `v` becomes (itself
    unless a rebuilt tuple, or anything that is not a container)."""
    if isinstance(v, list):
        for i, x in enumerate(v):
            u = fix(x)
            if u is not x:
                v[i] = u
    elif isinstance(v, tuple):
        items = tuple(fix(x) for x in v)
        if any(a is not b for a, b in zip(items, v)):
            return items
    elif isinstance(v, dict):
        for k, x in v.items():
            u = fix(x)
            if u is not x:
                v[k] = u
    return v


def rewrite_tree(roots: object, replace: Callable[[object], object],
                 skip: frozenset[str] = frozenset()) -> None:
    """Visit every parse node `roots` holds -- through fields, lists,
    tuples and dicts -- once, in pre-order and field order, storing back
    `replace(v)` for every value; a tuple is rebuilt when an element
    changes. A field that is unset (None, False) or named in `skip` is
    neither rewritten nor walked; nor is what a node carries beside its
    fields."""
    seen: set[int] = set()
    stack: list[object] = []

    def fix(v: object) -> object:
        v = replace(v)
        if is_parse_node(v):
            stack.append(v)
            return v
        return rewrite_elements(v, fix)

    fix(roots)
    stack.reverse()
    while stack:
        node = stack.pop()
        if id(node) in seen:
            continue
        seen.add(id(node))
        mark = len(stack)
        for attr, v in list(vars(node).items()):
            # An unset field holds no node: most of a node's fields.
            if (v is None or v is False or attr in skip
                    or attr not in type(node).__dataclass_fields__):
                continue
            u = fix(v)
            if u is not v:
                assert keeps_argument_layout(attr, v, u), attr
                setattr(node, attr, u)
        stack[mark:] = stack[mark:][::-1]


def unshare(roots: object) -> None:
    """Give every expression and statement that `roots` -- one macro's
    output, not analyzed yet -- holds at more than one place a copy of its
    own at each place after the first. Each place is an evaluation of its
    own, analyzed under its own flow state and hint; one node would carry
    the facts of whichever analysis ran last. A list or dict held at two
    places (one `body` given to two methods) is copied too: unsharing its
    elements in place would leave both places holding the copies. A
    call's indexed-callee alternative (`subscript_callee`) shares its
    receiver with the call by design and is left as it is. A name-target
    `TpyAssign` becomes its `assignment`."""
    met: set[int] = set()

    def own(v: object) -> object:
        if isinstance(v, (TpyExpr, TpyStmt, list, dict)):
            if id(v) in met:
                # A copied container's elements are met already, so the
                # walk then copies each of them.
                v = (copy.copy(v) if isinstance(v, (list, dict))
                     else fresh_copy(v))
            else:
                met.add(id(v))
        # A macro may build `Assign(Name, v)` itself.
        if isinstance(v, TpyAssign) and isinstance(v.target, TpyName):
            return assignment(v.target, v.value, v.loc)
        return v

    rewrite_tree(roots, own, skip=frozenset(("subscript_callee",)))


def walrus_binding_statement(expr: TpyNamedExpr) -> TpyVarDecl:
    """The binding statement `target = value` a rebinding walrus carries,
    built once per walrus node."""
    if expr.binding is None:
        expr.binding = TpyVarDecl(name=expr.target, type=None,
                                  init=expr.value, loc=expr.loc, walrus=expr)
    return expr.binding


def walrus_binding_read(expr: TpyNamedExpr) -> TpyName:
    """The read of the name a rebinding walrus evaluates to, after its
    binding statement, built once per walrus node."""
    if expr.read is None:
        expr.read = TpyName(name=expr.target, loc=expr.loc)
    return expr.read


def as_name_read(expr: TpyExpr) -> TpyExpr:
    """`expr`, or the read of its name a rebinding walrus evaluates to:
    what a reader classifying a value sees of it."""
    if isinstance(expr, TpyNamedExpr) and expr.binding is not None:
        return walrus_binding_read(expr)
    return expr


# -- lexical fields ----------------------------------------------------------
# The fields of a node class that hold a name a scope binds (BIND) or reads
# (READ), declared once per class: every walk that must tell a name from
# other text (a macro expansion's install, its argument stamping, a helper's
# key) reads this declaration. A `params` field holds (name, type) pairs.
LEX_BIND = "bind"
LEX_READ = "read"
LEX_PARAMS = "params"
LEX_LABELS = "labels"

TpyName.LEXICAL = {"name": LEX_READ}
TpyNamedExpr.LEXICAL = {"target": LEX_BIND}
TpyComprehensionGenerator.LEXICAL = {"var": LEX_BIND, "unpack_vars": LEX_BIND}
TpyLambda.LEXICAL = {"param_names": LEX_BIND}
TpyVarDecl.LEXICAL = {"name": LEX_BIND}
TpyForEach.LEXICAL = {"var": LEX_BIND}
TpyTupleUnpack.LEXICAL = {"targets": LEX_BIND, "declared_types": LEX_BIND}
TpyDelVar.LEXICAL = {"names": LEX_BIND}
TpyWithItem.LEXICAL = {"target": LEX_BIND}
TpyExceptHandler.LEXICAL = {"binding": LEX_BIND, "exception_type": LEX_READ,
                            "exception_path": LEX_READ}
TpyCapturePattern.LEXICAL = {"name": LEX_BIND}
TpyAsPattern.LEXICAL = {"name": LEX_BIND}
TpyRaise.LEXICAL = {"exception_type": LEX_READ}
TpyGlobal.LEXICAL = {"names": LEX_READ}
TpyNonlocal.LEXICAL = {"names": LEX_READ}
TpyFunction.LEXICAL = {"name": LEX_BIND, "params": LEX_PARAMS,
                       "names_global": LEX_READ,
                       "vararg_name": LEX_BIND, "kwarg_name": LEX_BIND}
TpyCall.LEXICAL = {"kwargs": LEX_LABELS}
TpyImport.LEXICAL = {"alias": LEX_BIND}
TpyMethodCall.LEXICAL = {"kwargs": LEX_LABELS}


def visible_type_params(*decls: object) -> 'dict[str, TypeParamKind] | None':
    """The type parameters visible in the body of the last of `decls` (a
    class, a function -- anything carrying `type_params` and
    `type_param_kinds` --, or a name-to-kind map already merged; None
    skipped), each with its kind, an inner one shadowing an outer of the
    same name. None when there are none."""
    scope: dict[str, TypeParamKind] = {}
    for decl in decls:
        if isinstance(decl, dict):
            scope.update(decl)
        elif decl is not None:
            kinds = getattr(decl, "type_param_kinds", None) or ()
            for i, name in enumerate(getattr(decl, "type_params", None) or ()):
                scope[name] = (kinds[i] if i < len(kinds)
                               else TypeParamKind.TYPE)
    return scope or None


def lexical_fields(node: object) -> dict[str, str]:
    """The lexical fields `node`'s class declares (empty for none)."""
    return getattr(type(node), "LEXICAL", None) or {}


class SynthName(str):
    """A name the parser makes up for written syntax (an unpacking loop's
    `__for_tup_0`): told from a written name by its type, so a quoted
    fragment can make it the fragment's own fresh binder."""
    __slots__ = ()


def unanalyzed_truth(e: TpyExpr) -> bool | None:
    """The value a test not analyzed yet always has, None when it varies:
    only a `True` / `False` literal and its `not` / `and` / `or` decide it
    (`if False:`, `if not True:`, `if False and c:`), since what any other
    operand evaluates to (a user `__eq__`, a name's value) is an analysis
    fact."""
    if isinstance(e, TpyBoolLiteral):
        return e.value
    if isinstance(e, TpyUnaryOp) and e.op == "!":
        inner = unanalyzed_truth(e.operand)
        return None if inner is None else not inner
    if isinstance(e, TpyBinOp) and e.op in ("&&", "||"):
        short = e.op == "||"
        left = unanalyzed_truth(e.left)
        if left is short:
            return left
        right = unanalyzed_truth(e.right)
        if right is short:
            return right
        return left if left is not None and right is not None else None
    return None


def statement_binds(s: TpyStmt,
                    bind: 'Callable[[str, SourceLocation | None], None]',
                    declared: set[str], *, held_after: bool) -> None:
    """`bound_names_in`'s step for statement `s` itself, not its
    sub-bodies: `bind` each name it binds, in order, with where (None: a
    `del`'s name), and add the names it declares `global` / `nonlocal` to
    `declared`. `held_after` binds only the names still bound once `s`
    ran: no `except ... as` name (deleted where its handler ends), no bare
    annotation (`x: int` binds nothing), no `del`."""
    if isinstance(s, (TpyGlobal, TpyNonlocal)):
        declared.update(s.names)
    if isinstance(s, TpyTry):
        for h in s.handlers:
            if h.binding is not None and not held_after:
                bind(h.binding, h.loc or s.loc)
    elif isinstance(s, TpyMatch):
        for case in s.cases:
            for cap in iter_capture_bindings(case.pattern):
                bind(cap.name, cap.loc or case.loc or s.loc)
    elif isinstance(s, TpyDelVar):
        if not held_after:
            for name in s.names:
                bind(name, None)
    elif not (held_after and isinstance(s, TpyVarDecl) and not s.binds_value):
        for name in written_name_list(s, walrus=False):
            bind(name, s.loc)
    for ne in walrus_bindings(s):
        bind(ne.target, ne.loc or s.loc)


def bound_names_in(body: 'list[TpyStmt]', params: 'Iterable[str]' = (),
                   excluded: 'Iterable[str]' = (), *,
                   extra: 'Callable[[TpyStmt], Iterable[str]] | None' = None,
                   ) -> 'dict[str, SourceLocation | None]':
    """CPython's local set of a function body, order-free: `params` plus
    every name the body binds anywhere (`written_names`: an assignment, an
    augmented assignment, `del`, a loop / `with` / `except` / match target,
    a nested def, a walrus outside a lambda), minus the names it declares
    `global` / `nonlocal` and `excluded`. Each maps to the location of
    its first binding that is not a `del` (None for a parameter, and for a
    name only `del` binds): a read of the name anywhere in the body is a
    read of this local, whichever line binds it.
    `extra` names more of a statement's bindings (a caller's own walrus
    reading)."""
    found: dict[str, SourceLocation | None] = {}

    def bind(name: str, loc: SourceLocation | None) -> None:
        prior = found.get(name)
        if name not in found or prior is None or (
                loc is not None
                and (loc.line, loc.column) < (prior.line, prior.column)):
            found[name] = loc

    declared_outside: set[str] = set(excluded)

    def on_stmt(s: TpyStmt) -> None:
        statement_binds(s, bind, declared_outside, held_after=False)
        if extra is not None:
            for name in extra(s):
                bind(name, s.loc)

    walk_body_stmts(body, lambda e: None, on_stmt)
    out: dict[str, SourceLocation | None] = {p: None for p in params}
    for name, loc in found.items():
        out.setdefault(name, loc)
    for name in declared_outside:
        out.pop(name, None)
    return out
