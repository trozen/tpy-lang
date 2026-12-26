"""THIR (Typed High-level IR) node definitions.

Immutable, self-contained representation of a fully-analyzed function: all
types resolved, all sema facts materialized onto the nodes. Codegen consumes
THIR without referencing the SemanticAnalyzer. See docs/IR_DESIGN.md.

The node set covers the non-form value-type subset: scalar params/locals,
names, literals, and straight-line var-decl / assign / return. Tuple, union,
optional and other borrow/storage-form-carrying nodes are deliberately absent
-- form-as-an-IR-fact is gated design work (IR_DESIGN Open Q 9/11/12).
The base classes carry only `result_type` + `loc` so a later `form` tag and
the form-carrying nodes slot in without reshaping the hierarchy.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
import dataclasses
import functools
import re
from dataclasses import dataclass, field, fields as dc_fields, replace
from enum import Enum, auto
from typing import TYPE_CHECKING, NamedTuple

from ..identity_map import IdentityMap, IdentitySet
from ..temp_schedule import banks_in_region
from ..parse import ResultForm, RebindStorage, SourceLocation, TryTier
from ..parse.nodes import NoneUse, SelectUse
from ..coercions import coercion_rule
from ..type_def_registry import (ParamPassing, is_dict, is_float32_type, is_list,
                                 is_set)
from ..sema.landings import literal_token_type
from ..sema.int_narrowing import renders_its_argument
from ..typesys import (
    FloatLiteralType, FunctionInfo, IntLiteralType, NominalType, OptionalType, OwnType,
    RecursiveAliasInstanceType, UnionType, Representation, ResolvedBinop, ResolvedUnaryop, STRVIEW,
    TpyType, TupleType, TypeParamKind, TypeParamRef, unwrap_qualifiers,
    certified_primitive_comparison, certified_primitive_conversion, certified_primitive_op,
    certified_primitive_promotion, certified_primitive_subscript, is_inert_leaf, is_owned_leaf,
    return_representation, unwrap_own, unwrap_readonly, unwrap_ref_type, view_family_of,
    is_void_like_type, alternative_can_hold_none,
    is_recursive_alias_value,
    union_holds_nested_none,
)
from .scalar_leaves import view_compatible
from .signature import ParamDecl, Position, ResultDecl, receiver_decl
from .source import BindingRepr, SelectResult, Source, TraitAbi
from ..cpp_names import escape_cpp_name, incoming_param_name

if TYPE_CHECKING:
    from .temp_plan import THIRTempPlan
    from .storage_facts import THIRStorageFacts
    # The shared binding tags carry no runtime dependency on codegen here.
    from ..codegen_cpp.forms import LocalBinding
    from .frame import THIRFrameHolder, THIRResumableFrame
    from ..sema.own_copy import OptTraitKey
    from ..parse.nodes import TpyMatchCase


class Form(Enum):
    """The borrow-vs-storage axis of a value's C++ representation, lifted from
    codegen's `CppForm` to a carried THIR fact (IR_DESIGN "Form as a First-Class
    THIR Fact"). Positional: the same `TpyType` renders as one form or the other
    depending on slot, so `form` lives on the expression, not the type.

      * `VALUE`   -- value type; borrow and storage coincide (no bridge).
      * `BORROW`  -- `T*` / `const T*` / `T&` / `variant<A*, B*>` / `tuple<..,T*>`.
      * `STORAGE` -- `T` / `optional<T>` / `variant<A, B>` / `tuple<.., optional<T>>`.

    Default `VALUE` leaves the existing value-scalar slice untouched.
    """
    VALUE = auto()
    BORROW = auto()
    STORAGE = auto()


class TruthinessMode(Enum):
    """A non-identity Python truthiness render selected during lowering."""
    NONEMPTY = auto()
    IS_TRUTHY = auto()
    TO_BOOL = auto()
    ALWAYS_TRUE = auto()


@dataclass(frozen=True)
class THIRBorrowedRecord:
    """A reference to existing record storage, with per-reference access."""
    type: NominalType
    readonly: bool


@dataclass(frozen=True)
class THIROwnedRecord:
    """Inline record storage, distinct from a borrowed record identity."""
    type: NominalType
    readonly: bool = False


@dataclass(frozen=True)
class THIRTupleLayout:
    """Selected scalar, borrowed or inline-owned members, in order."""
    elements: tuple[TpyType | THIRBorrowedRecord | THIROwnedRecord, ...]

    @property
    def owns_records(self) -> bool:
        return any(isinstance(m, THIROwnedRecord) for m in self.elements)


@dataclass(frozen=True)
class THIRTupleStorageAlias:
    """An immutable name for existing tuple backing, with identical access."""
    source: str
    layout: THIRTupleLayout


@dataclass(frozen=True)
class THIROptionalLayout:
    """An absent value or one scalar snapshot / borrowed record identity."""
    payload: TpyType | THIRBorrowedRecord


@dataclass(frozen=True)
class THIROptionalRead:
    layout: THIROptionalLayout
    extract: bool


@dataclass(frozen=True)
class THIRUnionLayout:
    """Alternatives of the original wrapper with their selected payload forms,
    at a holder rendering the borrow form (`borrow`) or the storage form: a
    member `type.member_is_pointer(borrow, m)` holds by pointer is a
    borrowed record, any other an inert scalar."""
    type: TpyType
    elements: tuple[TpyType | THIRBorrowedRecord | None, ...]
    borrow: bool

    def disagrees_with_holder(self) -> bool:
        """Whether some alternative's payload is not the form its member
        takes at the layout's holder: a borrowed record exactly where the
        member is held by pointer. Asked of a union `type` and a bool
        `borrow`, which the THIR validator and MIR check first."""
        return any(p is not None and isinstance(p, THIRBorrowedRecord)
                   != self.type.member_is_pointer(self.borrow, m)
                   for p, m in zip(self.elements, self.type.members))


@dataclass(frozen=True)
class THIRUnionTest:
    source: str
    layout: THIRUnionLayout
    alternatives: tuple[int, ...]


@dataclass(frozen=True)
class THIRUnionExtraction:
    source: str
    layout: THIRUnionLayout
    alternative: int


@dataclass(frozen=True)
class THIRUnionLiteral:
    layout: THIRUnionLayout
    alternative: int
    value: int | bool | None


@dataclass(frozen=True)
class THIRAliasBinding:
    """The destination receives the source binding's current referent."""
    source: str
    reference: THIRBorrowedRecord


@dataclass(frozen=True)
class THIRGlobalBinding:
    module: str
    name: str
    type: TpyType
    writable: bool = False


@dataclass(frozen=True)
class THIRFieldIdentity:
    owner: NominalType
    name: str
    type: TpyType


@dataclass(frozen=True)
class THIRRecordLayout:
    """Logical storage and special-member facts from the emitted record.

    `fields` are every member the C++ struct contains, inherited ones
    included, in construction order, each keyed by its DECLARING owner:
    `type` or one of `ancestors`, the struct-base ancestors in MRO order,
    nearest first. The special-member facts are the struct's: a custom one
    anywhere in the hierarchy runs inside the implicit one."""
    type: NominalType
    fields: tuple[THIRFieldIdentity, ...]
    unique_constructor: bool
    custom_copy: bool
    custom_move: bool
    custom_destructor: bool
    copyable: bool
    movable: bool
    ancestors: tuple[NominalType, ...] = ()


# A `@cpp_template` pattern naming any of these may leave the function it
# expands in. Matched as whole words anywhere -- comments, literals and
# lambda bodies included: a false positive only keeps the expansion out of
# a lambda, where a missed jump would break the build.
_LEAVING_TOKEN = re.compile(
    r"\b(?:return|goto|break|continue|co_return|co_yield|co_await|throw)\b")


@functools.cache
def template_leaves_function(pattern: str | None) -> bool:
    """Whether a `@cpp_template` pattern, read before any argument is
    substituted into it, may leave the function it expands in: a return,
    jump or throw of its own, so its expansion cannot sit in a lambda."""
    return pattern is not None and _LEAVING_TOKEN.search(pattern) is not None


@dataclass(frozen=True)
class THIRNode:
    # kw_only so subclasses can declare required positional fields after it
    # (base-class defaults would otherwise force every later field to default).
    loc: SourceLocation | None = field(default=None, kw_only=True)

    @property
    def leaves_function(self) -> bool:
        """Whether the node's own C++ may leave the function it sits in
        (`template_leaves_function`), so it cannot be read inside a lambda.
        A node carrying a template pattern reads it off that pattern."""
        return False


@dataclass(frozen=True)
class THIRExpr(THIRNode):
    """Base expression. `result_type` is always the fully-resolved type --
    no side-table lookup, no Own/Ref wrapper (those are stripped at lowering).

    `form` is the borrow/storage form the expression renders as, set by the
    arm that builds the node. kw_only with a `VALUE` default so the
    value-scalar slice is untouched. `source.held` is decided from the
    expression's facts, never from `form`; the two sit side by side until
    `form` becomes a view of `source`.

    `source` is what the expression IS -- where the value lives, const,
    movable, pointer-held (`tpyc/thir/source.py`) -- stamped once by
    `_lower_expr` on every node it returns; None on a node built outside
    it. Not part of node identity: two nodes that render alike compare
    equal whatever was learned about their sources."""
    result_type: TpyType
    form: Form = field(default=Form.VALUE, kw_only=True)
    source: Source | None = field(default=None, kw_only=True, compare=False,
                                  repr=False)
    # The root of an argument (or initializer) a call fills from its
    # callee's default: what the default names is named where it is
    # written, so every nominal and fixed-width scalar the emitter spells
    # in this subtree is spelled from the root namespace, as the lowering
    # spelled it (`_filled_scope`), and no caller name captures it.
    qualified_spelling: bool = field(default=False, kw_only=True)

    @property
    def uncoerced(self) -> 'THIRExpr':
        """The value under any passthrough coercions wrapping it."""
        return self

    @property
    def builds_from_args(self) -> bool:
        """Whether a slot's `emplace` can take this value's constructor
        arguments and build it in place (a constructor call)."""
        return False

    @property
    def as_read(self) -> 'THIRExpr':
        """What a reader classifying this value sees of it: the node itself;
        for a rebinding walrus, the read of its name it evaluates to."""
        return self

    def with_read(self, read: 'THIRExpr') -> 'THIRExpr':
        """This value with `as_read` replaced by `read`."""
        return read

    def moved(self) -> 'THIRMove':
        """`std::move` of this value, in its own form."""
        return THIRMove(result_type=self.result_type, value=self,
                        form=self.form, loc=self.loc)

    def moved_under_coercions(self) -> 'THIRExpr':
        """This value with what its coercions wrap moved: the conversion
        takes the source as an rvalue."""
        return self.moved()

    @property
    def unmoved(self) -> 'THIRExpr':
        """The value a `std::move` hands over (this value where it moves
        nothing): a view's move is the view itself."""
        return self

    @property
    def rendered_type(self) -> 'TpyType | None':
        """The TPy type whose C++ this node's render has (`landings.
        renders_as`); None for a render no TPy type names (a string
        literal's array) or an int literal, respelled at its slot."""
        return self.result_type

    @property
    def spells_literal(self) -> bool:
        """The node is a literal value (not `None`)."""
        return False

    @property
    def is_none_literal(self) -> bool:
        """The node is the literal `None`: absence, with no evaluation of
        its own."""
        return False

    def as_member_literal(self, member: TpyType,
                          spell: 'Callable[[int], str]') -> 'THIRExpr | None':
        """This value as an int literal spelled in union member `member`'s
        own type (`spell` renders the value), None for any other value."""
        return None

    def into_member(self, member: TpyType,
                    convert: 'Callable[[THIRExpr], THIRExpr]'
                    ) -> 'THIRExpr | None':
        """A sema coercion of a non-union value into a union, landed in
        `member` (its passthrough inner converted by `convert`); None for
        any other node."""
        return None

    def with_elements(self, convert: 'Callable[[int, THIRExpr], THIRExpr]'
                      ) -> 'THIRExpr | None':
        """A tuple literal with element `i` replaced by `convert(i, el)`;
        None for any other node."""
        return None

    def with_held(self, convert: 'Callable[[THIRExpr], THIRExpr]'
                  ) -> 'THIRExpr | None':
        """Storage held for a full expression with the value it is
        initialized from replaced by `convert(value)`; None for any other
        node."""
        return None

    def with_construction_spelled(self, render: 'Callable[[TpyType], str]'
                                  ) -> 'THIRExpr':
        """This value with the type a temporary of the full expression is
        built at from it spelled by `render`; itself for any other node."""
        return self

    def with_copy_spelled(self, cpp: str) -> 'THIRExpr':
        """This copy (`THIRCopy`) with the type it constructs spelled
        `cpp` -- under the union-member conversion it lands in, where it
        sits under one."""
        return replace(self, cpp_type=cpp)

    @property
    def reads_raw_pointer(self) -> bool:
        """The C++ value is a raw pointer (`T*`) -- read off the node as it
        is now, so `source.pointer_held` can be kept equal to it."""
        return False

    def pointee_read(self) -> 'THIRExpr | None':
        """This ELEMENT read through the object's pointer it holds (a
        borrow tuple's element, `(*std::get<1>(t))`); None for any other
        node. A pointer name's read is not one: its consumers (a narrowing
        alias, a nullable pointer's) spell their own deref."""
        return None

    @property
    def reads_binding(self) -> bool:
        """The C++ expression is the binding's own name (an id-expression,
        which a `return` moves implicitly), not a deref or unwrap of it."""
        return False

    @property
    def reads_unwrapped(self) -> bool:
        """The read takes its binding's narrowed unwrap (the deref)."""
        return False

    @property
    def select_result(self) -> 'SelectResult | None':
        """A select's result as its lowering normalized the arms (held,
        lifetime, copy verdict); None for any other node."""
        return None

    def _restamp_reads(self) -> None:
        # An arm that flips a read's deref (or form) with `replace` builds a
        # new node; the stamped read facts must follow it, never keep the
        # old node's answer.
        s = self.source
        if s is None:
            return
        held = (s.held if s.held_by_deref is None
                else s.held_by_deref[self.reads_unwrapped])
        if (s.pointer_held != self.reads_raw_pointer
                or s.id_read != self.reads_binding or s.held is not held):
            object.__setattr__(self, "source",
                               replace(s, pointer_held=self.reads_raw_pointer,
                                       id_read=self.reads_binding,
                                       held=held))


@dataclass(frozen=True, eq=False)
class THIRRebindSlot:
    """One rebind's storage of its own (`std::optional<cpp> __slot_N;`),
    for an object a rebind of `name` puts there. The rebind that fills it
    carries it (`own_slot`), and so does its anchor, the function-body-level
    statement containing that rebind (`THIRStmt.anchored_slots`), which the
    emitter declares it immediately before. Compared by identity: each is
    one site's slot, or one binding's for a slot every write of it refills
    (a borrow tuple's owning-call slot, anchored at its earliest write)."""
    name: str
    cpp: str


@dataclass(frozen=True)
class THIRStmt(THIRNode):
    """Base statement. `anchored_slots`: on a function-body-level
    statement, the rebind slots of the rebinds it contains, in source
    order of their sites (`StorageSlots.anchor`). The emitter declares
    each immediately before the statement, so the slot outlives every
    block its rebind sits in, and it dies before the locals declared
    ahead of the statement, which the object it holds may view."""
    anchored_slots: tuple[THIRRebindSlot, ...] = field(
        default=(), kw_only=True, compare=False, repr=False)

    @property
    def bound_name(self) -> 'str | None':
        """The name whose record this statement's `binding` holds
        (`stamp_bindings`), None for a statement without one."""
        return None

    @property
    def writes_in_place(self) -> bool:
        """An rvalue reseat through the pointer into the old storage."""
        return self.rebind_storage is RebindStorage.IN_PLACE

    @property
    def binding_slot_cpp(self) -> 'str | None':
        """What the one slot this write's binding refills on every
        owning-call write holds (a borrow tuple's, see THIRWalrus.slot_cpp),
        None for a statement that fills none."""
        return None


# --- Expressions ---


@dataclass(frozen=True)
class THIRLiteral(THIRExpr):
    """Scalar literal. A numeric literal's C++ token is fixed during
    lowering, where its slot is known (`static_cast<int16_t>(3)`,
    `::tpy::BigInt(3)`, `static_cast<float>(0.1)`)."""
    value: object  # int | float | bool | None
    # None keeps the target-less token: synthetic small integers (tuple
    # indices, unit-test nodes) and a float the emitter spells off its type.
    spelling: str | None = None
    # A None literal's pre-spelled render for slots whose spelling the
    # form/type split cannot derive (the base-init target-typed row:
    # `none_default_cpp_spelling` decides `{}` vs `std::nullopt` vs
    # `nullptr` from the base param slot). None keeps the positional arms.
    none_cpp: str | None = None

    @property
    def rendered_type(self) -> 'TpyType | None':
        # A float32-typed float literal renders as its double converted
        # (`emit`, or the pin's `spelling`); a float32 either way.
        return literal_token_type(
            self.value, float32=self.result_type is not None
            and is_float32_type(self.result_type))

    @property
    def spells_literal(self) -> bool:
        return self.value is not None

    @property
    def is_none_literal(self) -> bool:
        return self.value is None

    def as_member_literal(self, member: TpyType,
                          spell: 'Callable[[int], str]') -> 'THIRExpr | None':
        if not isinstance(self.value, int) or isinstance(self.value, bool):
            return None
        return replace(self, result_type=member, spelling=spell(self.value))


@dataclass(frozen=True)
class THIRDefaultConstruct(THIRExpr):
    """A `T()` default-construction filling an omitted generic param
    (`three_params[int32](10, c=5)` -> `int32_t{}`): the resolved type's
    brace-init, rendered at the arg position. With `none`, the None of a
    slot `cpp_type` whose C++ type depends on a type parameter
    (`convert.trait_none`), rendered `::tpy::none_of<cpp_type>()`; a
    `cpp_type` of None is the None of the slot it lands in, whose type its
    printer gives (`_EmitState.slot_cpp`: a declaration's default)."""
    cpp_type: 'str | None' = ""
    none: bool = False


@dataclass(frozen=True)
class THIRStrLiteral(THIRExpr):
    """A string literal, rendered via `cpp_string_literal_expr`, the single
    quoting/escaping helper. Its render is picked once, by the literal arm,
    from the slot it is lowered under (literal construction), and `form`
    carries it: BORROW is the view over its static storage
    (`std::string_view(...)`), for the slots that need the literal to HAVE
    a type of its own -- a frame's `for` source, whose fields are spelled
    off `decltype` of the render, and an overload set's view parameter C++
    picks a variant at by the argument's type (`_pinned_literal_arg`: a
    const char[N] would bind a `bool` variant). Otherwise VALUE, the const
    char[N], which converts implicitly to both string_view and string
    slots, so a literal is never wrapped by the owned-sink view->owned
    copy."""
    value: str
    form: Form = field(default=Form.VALUE, kw_only=True)

    @property
    def rendered_type(self) -> 'TpyType | None':
        # The const char[N] is no TPy type; the static view is a `StrView`.
        return STRVIEW if self.static_view else None

    @property
    def spells_literal(self) -> bool:
        return True

    @property
    def static_view(self) -> bool:
        """The render picked where the literal was built is the view over
        its static storage."""
        return self.form is Form.BORROW


@dataclass(frozen=True)
class THIRBytesLiteral(THIRExpr):
    """A bytes literal. Unlike a str literal (a position-neutral const
    char[N]), a bytes literal's C++ render depends on its slot, so it is
    picked once, by the literal arm, from the slot it is lowered under
    (literal construction), and `form` carries it: BORROW is the span over
    its static storage (`::tpy::bytes_literal(...)` / empty
    `::tpy::BytesView{}`) at a slot that reads it as a `BytesView` -- a
    view binding, a `bytes` or `BytesView` parameter, a comparison or
    lookup read through the view; STORAGE the owning buffer
    (`::tpy::bytes_literal_owned(...)` / empty `::tpy::Bytes{}`) anywhere
    else -- print args, owned decl inits and returns. Never VALUE."""
    value: bytes
    form: Form = field(default=Form.STORAGE, kw_only=True)

    @property
    def static_view(self) -> bool:
        """The render picked where the literal was built is the span over
        its static storage."""
        return self.form is Form.BORROW


@dataclass(frozen=True)
class THIRFStringArg:
    """One interpolated f-string value: the lowered expression plus its
    Python-compatible formatting wrapper as a positional `{0}` template
    (e.g. `::tpy::bool_to_str({0})`), decided at lowering from the arg's
    resolved type and conversion (`!r` carries `::tpy::repr_of({0})`; a
    format spec flips the bool row to `static_cast<int>` and the float rows
    to bare). None passes the arg through unwrapped (str-family values, plain
    fixed ints, char). `format_spec` is the parser-validated constant spec
    text, spliced verbatim into the `{:spec}` placeholder."""
    expr: THIRExpr
    wrap: str | None = None
    format_spec: str | None = None


@dataclass(frozen=True)
class THIRFString(THIRExpr):
    """An f-string: literal segments (raw, unescaped source text) interleaved
    with interpolated args. All type dispatch is decided at lowering (the arg
    wrap templates); the emitter assembles a pure string function --
    `std::string("joined")` for the all-literal shape,
    `std::format("fmt", args...)` otherwise, with the explicit-length
    `std::string("...", N)` / `std::vformat` arms when a literal segment embeds
    a NUL byte. The user / union / container / Any arg-type rows are
    gate-excluded under any conversion.
    The result is an owned `str` (STORAGE form), landing bare in owned sinks
    like any owned-str call result."""
    parts: tuple['str | THIRFStringArg', ...]


@dataclass(frozen=True)
class THIRCharLiteral(THIRExpr):
    """A single-char str literal rendered as a C++ char literal (`'x'`, via
    `escape_cpp_char`). Arises only where a `char` target is threaded into
    the literal render: a comparison operand
    opposite a char-typed value, a
    char-annotated decl init (`c: char = 'x'` -> `char c = 'x';`), or a call
    arg into a char param slot (`take('a')` -> `take('a')`). Every other str
    literal stays a `THIRStrLiteral`. char-targeted literal reassigns and
    returns cannot reach lowering -- sema rejects them (`c = 'y'` /
    `return 'q'` at a char slot are type errors; only the annotated decl form
    converts) -- so their gate rejects are defensive."""
    value: str


@dataclass(frozen=True)
class THIRWalrus(THIRExpr):
    """A walrus binding (`(n := v)`), rendered per target class: the target
    pre-declares `type name[ = init];`
    through the temp sink's named row on FIRST binding (`cpp_type` set)
    and assigns in place on a rebind (`cpp_type` None). The named pre-decl
    flushes at the statement flush point -- for a while condition that is
    BEFORE the loop (the binding stays visible after it).

    Per-class shape: the value-scalar slice renders `(n = v)` (no init, no
    tail); a pointer-repr Optional target pre-declares `T* n = nullptr;`
    and assigns the borrow-lifted RHS (`(n = optional_to_ptr(...))`); a
    borrow-alias pointer target pre-declares `[const ]T* n = nullptr;` and
    renders `(n = &(v), *n)` (`addr_of` off for an already-pointer
    source). `tail="deref"` appends the `, *n` result deref. Remaining
    non-value targets (tuples, non-value slots, hoisted names) are not
    lowered yet."""
    # The target's record: a slot it allocates or reuses is the record's.
    binding: 'BindingRepr | None' = field(
        default=None, kw_only=True, compare=False, repr=False)
    name: str
    cpp_name: str
    value: 'THIRExpr'
    global_binding: THIRGlobalBinding | None = field(default=None, kw_only=True)
    cpp_type: 'str | None' = None
    init: 'str | None' = None
    # The pre-decl's placeholder suffix (`typesys.placeholder_suffix`).
    placeholder: str = ""
    tail: 'str | None' = None
    addr_of: bool = False
    # REASSIGNED borrow-tuple walrus (`(t := make_pair(9))` later rebound):
    # the value emplaces into the binding's one owning slot (`own_slot`, a
    # `std::optional<{slot_cpp}>` every owning-call write refills) and the
    # name takes the slot's payload `lent` (`(__slot_N.emplace(v), B{..})`),
    # with the bare-name result tail (`, t`).
    slot_cpp: 'str | None' = None
    lent: 'THIRLent | None' = None
    own_slot: 'THIRRebindSlot | None' = field(
        default=None, kw_only=True, compare=False, repr=False)
    # A resumable-frame `frame_slot<T>` target: the write is
    # `name.emplace(v)` (the slot has no operator=), and the string is the
    # type prefix a bare brace-init value needs to bind to emplace's
    # forwarding ref (`typed_brace_init`).
    emplace_cpp: 'str | None' = None
    # A rebound reference local's first binding: the object lands in a slot
    # of this site's own (`own_slot`, holding `fill_cpp`) that the pointer
    # aims at (`(p = &*::tpy::slot_write(__slot_N, v), *p)`), as its
    # rebinds' objects do, by the storage-write decider's `fill`.
    fill_cpp: 'str | None' = None
    fill: 'WriteFill | None' = None
    # A write of a binding declared ahead of the walrus (a `try` hoist, or
    # a rebinding walrus's binding statement): the plain assignment's own
    # write node, which renders as the walrus's operands (`(<write>, *p)`);
    # `value` is that write's value.
    write: 'THIRAssign | THIRPtrLocalRebind | THIRStrAppend | None' = field(
        default=None, kw_only=True)
    # A rebinding walrus's value: the read of the name after its write, as
    # a name read lowers at the walrus's position (on every rebinding
    # walrus, the plain `(x = v)` render included).
    read: 'THIRExpr | None' = field(default=None, kw_only=True)
    # The binding's form makes `write`'s assignment expression evaluate to
    # `read` (`(x = v)`), when the write is that one assignment.
    write_is_read: bool = field(default=False, kw_only=True)

    @property
    def as_read(self) -> 'THIRExpr':
        return self.read if self.read is not None else self

    def with_read(self, read: 'THIRExpr') -> 'THIRExpr':
        if self.read is None:
            return read
        # A converted read is no longer what the assignment evaluates to.
        return replace(self, read=read,
                       write_is_read=self.write_is_read and read is self.read)

    @property
    def binding_slot_cpp(self) -> 'str | None':
        """What the binding's one owning-call slot this write fills holds
        (`slot_cpp`), else None."""
        return self.slot_cpp

    @property
    def own_slot_cpp(self) -> 'str | None':
        """What the slot of its own this write fills holds (`fill_cpp`),
        else None."""
        return self.fill_cpp


@dataclass(frozen=True)
class THIRName(THIRExpr):
    """Local / param reference. `deref` marks an F2 pointer-local (`T*`) read
    in a value position (a record call arg), rendered `(*name)` -- the
    indirect-name deref. Non-pointer names render bare.

    `cpp` (when set) is a native-linkage or imported value global's
    PRE-RENDERED spelling (`::g_count` via qualify_native_name /
    `::tpyapp::mod::g` via imported_variable_cpp -- the THIRCall.callee_cpp
    precedent), stamped at lowering from the seeding map and rendered
    verbatim by emit; `name` keeps the Python name for the gate/scope
    bookkeeping. `cpp_name` is the C++ name of the binding itself where it
    is not the Python name (its record's `BindingRepr.cpp_name`: a handler's
    `as` capture): the same binding under another spelling, so every read
    fact stays the name's. Every reader and writer spells the binding
    through `name_cpp` (`spell` for a node that holds only the name)."""
    name: str
    global_binding: THIRGlobalBinding | None = field(default=None, kw_only=True)
    optional_read: THIROptionalRead | None = field(default=None, kw_only=True)
    union_read: THIRUnionLayout | None = field(default=None, kw_only=True)
    deref: bool = False
    cpp: str | None = None
    cpp_name: str | None = field(default=None, kw_only=True)

    @staticmethod
    def spell(name: str, cpp_name: 'str | None') -> str:
        """The C++ spelling of binding `name`: its own C++ name where its
        record gives one, else the escaped Python name."""
        return cpp_name if cpp_name is not None else escape_cpp_name(name)

    @property
    def name_cpp(self) -> str:
        """The C++ name of the binding this node names (not a pre-spelled
        global's `cpp`); an INT type parameter's read is the parameter's."""
        t = self.result_type
        if (isinstance(t, TypeParamRef) and t.kind is TypeParamKind.INT
                and t.name == self.name):
            return t.cpp_name
        return THIRName.spell(self.name, self.cpp_name)

    @property
    def indirect(self) -> bool:
        """The binding is a POINTER (`T*`), per the read's `source` -- not
        an owning `std::optional<T>` read through as one
        (`BindingRepr.reads_as_pointer`). BORROW spells both `T&` and `T*`,
        so a consumer that must not bind a raw pointer bare asks
        `raw_pointer`."""
        b = self.source.binding if self.source is not None else None
        return b is not None and b.reads_as_pointer and b.name == self.name

    @property
    def raw_pointer(self) -> bool:
        """The read is the bare `T*`: a pointer binding read without the
        value-position deref. Only a whole lift consumes one; every other
        slot needs the deref the read did not take."""
        return self.indirect and not self.deref

    @property
    def reads_raw_pointer(self) -> bool:
        return self.raw_pointer

    @property
    def reads_unwrapped(self) -> bool:
        return self.deref

    @property
    def reads_binding(self) -> bool:
        return (not self.deref
                and self.cpp is None
                and (self.optional_read is None
                     or not self.optional_read.extract))

    def __post_init__(self) -> None:
        self._restamp_reads()


@dataclass(frozen=True)
class THIRSelf(THIRExpr):
    """The instance-method receiver `self`.

    A distinct node rather than a `THIRName("self")` because the default
    spelling `this` is a C++ keyword `escape_cpp_name` would mangle to
    `this_`, and because a plain-method receiver is a POINTER: field reads
    off it render with `->`. `cpp` is the receiver spelling -- `this` for a
    plain method, `__self` for a resumable (async) method coro, whose frame
    captures the receiver as a `Record&` reference (so field reads render
    `.`, driven by `_LowerCtx.self_is_pointer=False`). `deref` renders
    `(*{cpp})` -- the indirect-name deref a value position applies.

    `deref` is set ONCE, where the node is built, from whether the receiver
    IS a pointer: a value position is the default consumer, so a position
    that never thought about `self` still renders a legal value. Making it a
    POSITION fact hand-applied at each value sink is what let a sink forget
    and render a bare `Record*` into a value slot.

    Two consumer classes need the bare pointer back and clear it. Members
    reached THROUGH the pointer (`THIRFieldAccess` / `THIRMethodCall` with
    `receiver_through_pointer`) -- `(*this)->x` is ill-formed; that class has
    a `validate` rule behind it. And raw `T*` SLOTS that bind the receiver
    pointer itself (a borrow-tuple element, `{1, this}`) -- unguarded,
    because the tuple nodes cannot distinguish a pointer slot from a value
    one, so clearing there is a construction-site obligation."""

    deref: bool = False
    cpp: str = "this"
    # The receiver binding is a pointer (`this`); a resumable frame captures
    # it as a reference instead (`_LowerCtx.self_is_pointer`). No default: a
    # builder that forgot it would read a frame's reference as a pointer.
    pointer: bool = field(kw_only=True)

    @property
    def reads_raw_pointer(self) -> bool:
        return self.pointer and not self.deref

    def __post_init__(self) -> None:
        self._restamp_reads()


@dataclass(frozen=True)
class THIRBinOp(THIRExpr):
    """Binary operation. `resolved` carries the operator's C++ template and
    operand wrappers (from sema); `divisor_non_zero` swaps the checked div/mod
    helper for the unchecked one. `resolved` is
    None for the derived comparisons (`<= > >= !=`) and for logical `&&`/`||`
    (bool-result and/or, plus the pair-fold of an inline chained comparison),
    which sema leaves to the bare C++ operator -- the emitter renders
    `(l op r)` directly."""
    left: THIRExpr
    op: str
    right: THIRExpr
    resolved: ResolvedBinop | None
    divisor_non_zero: bool = False
    # An expression-position binop paren-wraps its result for precedence safety
    # (`x = (a + b)`); an augmented-assignment RHS is a full statement RHS that
    # needs no wrap (`x = a + b;`). False selects the latter.
    paren_wrap: bool = True
    # Per-side operand cast wraps (`{0}` templates), applied to the emitted
    # operand strings before the wrapper/template expansion: int-enum
    # operands cast to their underlying type
    # (`static_cast<int32_t>(...)`), a BigInt operand of a mixed BigInt/float
    # compare casts to the float operand's type. Computed at lowering.
    left_cast: 'str | None' = None
    right_cast: 'str | None' = None
    # Lowering's position-independent stamp for the dedicated fixed-int
    # literal arm: both operands are IntLiteral-typed NON-names
    # (literals, nested literal binops, subscripts over literal-seeded
    # containers). `_slot_literal_retype`, at the target-threading
    # positions, consumes it to rebuild the node with `template_override`.
    both_literal_int_operands: bool = False
    # When set (the rebuilt dedicated arm), emit expands this
    # target-resolved cpp_template over the bare operands -- no wrappers,
    # no parens (`::tpy::add_check<int64_t>(l, r)`).
    template_override: 'str | None' = None
    @property
    def leaves_function(self) -> bool:
        return any(template_leaves_function(t) for t in (
            self.template_override,
            self.resolved.method.cpp_template if self.resolved else None))

    @property
    def promoted_operand(self) -> int | None:
        """The operand (0 left, 1 right) the resolution's promotion
        (`ResolvedBinop.promotion`) converts into the operator's type, when
        that conversion is certified runtime code between leaves
        (`typesys.certified_primitive_promotion`); None without one."""
        rb = self.resolved
        if rb is None or rb.promotion is None:
            return None
        return certified_primitive_promotion(rb.promotion, self.left.result_type, self.right.result_type)

    def operand_position_type(self, side: int) -> TpyType | None:
        """The type operand `side` binds in the resolved dunder -- the
        receiver's owner, or the declared parameter -- which a number
        literal there converts into. None for a derived comparison, which
        has no dunder."""
        rb = self.resolved
        if rb is None:
            return None
        if side == (1 if rb.is_reverse else 0):
            owner = rb.receiver_type
            return (owner if isinstance(owner, NominalType)
                    and owner.qualified_name() == rb.method.owning_type_qname else None)
        return rb.method.params[0].type if len(rb.method.params) == 1 else None

    @property
    def certified_op(self) -> bool:
        """Whether the operation as rendered here is a certified primitive
        operation over leaves (`typesys.certified_primitive_op`). A
        promotion counts as a certified conversion of one operand
        (`promoted_operand`) feeding the operator; any other conversion
        around the operator refuses it: the widening cast of a narrower
        fixed-int operand (`ResolvedBinop.widens_operand`), an uncertified
        promotion, an operand cast, or a template that replaces the
        resolved one."""
        if (self.left_cast is not None or self.right_cast is not None
                or self.template_override is not None):
            return False
        rb = self.resolved
        if rb is None:
            return (self.op in COMPARISON_OPS
                    and certified_primitive_comparison(self.left.result_type, self.right.result_type)
                    and is_inert_leaf(self.result_type))
        if rb.widens_operand:
            return False
        operands = [self.left.result_type, self.right.result_type]
        if rb.promotion is not None:
            side = self.promoted_operand
            if side is None:
                return False
            operands[side] = rb.promotion.return_type
        return certified_primitive_op(rb.method, tuple(operands), self.result_type,
                                      receiver=1 if rb.is_reverse else 0)


# The comparisons sema may leave to the bare C++ operator.
COMPARISON_OPS = frozenset({"==", "!=", "<", "<=", ">", ">="})


@dataclass(frozen=True)
class THIRValueSelect(THIRExpr):
    """Python `and`/`or` in VALUE position: renders
    `(t ? lhs : rhs)` for `or`, `(t ? rhs : lhs)` for
    `and`, where `t` is the truthiness of the (once-evaluated) LHS and the
    RHS sits lazily inside the ternary branch (short-circuit preserved).

    A non-name LHS is held once in an argument temp, evaluated by the
    truthy test and read again by the lhs branch (`lhs_held`). `truth` is
    the LHS's truth test, which renders the LHS's evaluation (`lhs`) itself:
    the call sema built for a class value, the runtime's test of a builtin
    one; None renders the bare `lhs` (a scalar's implicit bool), or with
    `always_true` the folded bare `true` (an always-truthy record LHS --
    already evaluated here, so no THIRTruthy-style operand-effect wrap).
    `lhs_cast`/`rhs_cast`
    are the mixed-operand conversion wraps (`<cpp_result>(x)` when the
    operand C++ spellings differ); `rhs_sv` wraps a str-literal RHS
    `std::string_view(...)`. Chains nest naturally (an inner select is a
    non-name LHS taking its own temp). A non-value select is a BORROW
    lvalue aliasing the chosen operand; an rvalue non-value RHS is a
    `THIRSlotEmplace`, so the select stays an lvalue and the RHS still
    materializes lazily. At a direct-init sink a non-value select with a
    fresh operand is a VALUE prvalue instead: the fresh RHS renders bare
    and a fresh LHS, evaluated once into its temp, is moved out of it when
    chosen (`lhs_move`). Inline-isinstance LHS facts are gate-rejected."""
    lhs: 'THIRExpr'
    rhs: 'THIRExpr'
    op: str
    truth: 'THIRExpr | None' = None
    always_true: bool = False
    # The chosen arm's read (`THIRTempRead`) of the argument temp `lhs`
    # holds the left operand in once (`held_operand`); `lhs` itself is the
    # truthy test's read, which fills it.
    lhs_held: 'THIRExpr | None' = None
    lhs_move: bool = False
    lhs_cast: 'str | None' = None
    rhs_cast: 'str | None' = None
    rhs_sv: bool = False
    # The lowering's normalization decision; set by every lowering site.
    normalized: SelectResult | None = field(default=None, kw_only=True)

    @property
    def select_result(self) -> 'SelectResult | None':
        assert self.normalized is not None, "select built without its result"
        return self.normalized


@dataclass(frozen=True)
class THIRSlotEmplace(THIRExpr):
    """Storage a statement declares by name before itself and fills where
    its value is evaluated. A fresh reference-type operand of a select (a
    ternary arm, the RHS of a value `and`/`or`) whose other operand is an
    lvalue. Emit hoists
    `std::optional<cpp_type> __select_slot_N;` before the statement and
    renders `__select_slot_N.emplace(<value>)`, which returns `T&`. Both
    operands are then lvalues, so the select stays one and aliases the
    lvalue operand the way CPython does, while the fresh value is built only
    when its operand is chosen and lives as long as the enclosing block."""
    value: THIRExpr = None  # type: ignore[assignment]
    cpp_type: str = ""


@dataclass(frozen=True)
class THIRRootSlot(THIRExpr):
    """Storage declared where a name the statement binds is declared, and
    filled where its value is evaluated: the root a `with` target read
    after the statement borrows (sema's `head_enclosed_root`) -- the
    manager, or the fresh receiver a borrowed manager comes from. Its
    declaration `std::optional<T> name;` is a pre-declaration of the
    compound statement it is placed in front of (`root_slot`); renders
    `name.emplace(<constructor arguments>)` (a constructor's own arguments,
    so nothing is built twice), which returns `T&` -- or, where the slot
    may already hold a value (`build_first`), `name.emplace(<value>)`: the
    new value is built before the old one, which its arguments may read,
    is destroyed."""
    name: str = ""
    value: THIRExpr = None  # type: ignore[assignment]
    build_first: bool = False
    # DIRECT: the constructor's arguments build the value in the slot;
    # otherwise the value moves into it (the storage-write decider's fill).
    fill: 'WriteFill | None' = None


@dataclass(frozen=True)
class THIRHold(THIRExpr):
    """`init` evaluated once each time the expression is, then `body`: the
    statement expression `({ auto&& <stem>_N = init; body; })`, whose body
    reads the value through `THIRTempRead(read_id)`. The binding lives
    until the closing `})`, so the body's result is a value that does not
    borrow it (VALUE form). `read_id` None evaluates `init` for its
    effects alone (`({ (void)(init); body; })`; the body never reads its
    temporaries). `by_value` binds `auto` (a free-to-copy value read off a
    temporary that dies at the binding's `;`, a pointer held as it is now),
    `cpp_type` a declared type (the value converted once). A hold whose
    body is a hold shares its braces: the inner one is evaluated, whatever
    happens, right after the outer one. A hold under a short-circuit
    operand or a ternary arm keeps braces of its own there, which is what
    keeps its `init` behind that guard. The `N` is drawn at emission."""
    init: THIRExpr
    body: THIRExpr
    read_id: int | None = None
    stem: str = ""
    by_value: bool = False
    cpp_type: str | None = None


@dataclass(frozen=True)
class THIRIsNone(THIRExpr):
    """A `name is None` / `name is not None` identity test. On a pointer-repr
    Optional borrow name (an `Optional[record]` param or an OPTIONAL_TO_PTR
    local -- a bare `T*`) it renders the pointer comparison
    `(operand == nullptr)` / `(operand != nullptr)` -- the identity test
    over an indirect name. On a value-repr `Optional[scalar]` /
    `Optional[str]` param (`std::optional<T>` / `std::optional<std::string_view>`,
    `value_repr=True`) it renders `(!operand.has_value())` /
    `(operand.has_value())`. The operand order is canonical (the
    Optional side renders first whichever side of `is` it appears on), so the
    node carries only the Optional operand; the storage-form record sources and
    protocol slots (typed null) are gate-rejected. `result_type` is always
    bool; VALUE form.

    On an `Any` subject (`any_typeid=True`) it renders the typeid probe
    `(a.value.has_value() && a.value.type() == typeid(std::monostate))` (D15):
    the Any cell holds None as a `std::monostate` value, and an empty/moved-from
    Any is not None.

    On a union-typed NAME binding (`union_monostate=True`) it renders the
    monostate holds test `(std::holds_alternative<std::monostate>(v))` /
    `(!...)`, identical for value- and
    pointer-variant reprs (monostate is a value member in both). A
    recursive-alias WRAPPER binding (`union_wrapper=True`) reads the variant
    through `.value` (VariantAccess.variant_expr's wrapper indirection).

    On a generic `T | None` slot (`trait_repr=True`) neither spelling is
    available in the template -- the slot is an optional at a value T and a
    pointer at a reference one -- so the test renders the runtime's
    form-neutral reader `::tpy::opt_has_value(operand)`."""
    operand: THIRExpr
    negate: bool = False
    value_repr: bool = False
    any_typeid: bool = False
    union_monostate: bool = False
    union_wrapper: bool = False
    trait_repr: bool = False

    @property
    def tests_held_none(self) -> bool:
        """The operand is an optional of a recursive alias's wrapper whose
        union holds None: a held None is None too (`::tpy::opt_has_value`)."""
        outer = unwrap_qualifiers(self.operand.result_type)
        if not isinstance(outer, OptionalType):
            return False
        inner = unwrap_qualifiers(outer.inner)
        return is_recursive_alias_value(inner) and alternative_can_hold_none(inner)

    @property
    def nested_none(self) -> bool:
        """A union (or wrapper) operand whose alternative can itself be None
        (`union_holds_nested_none`): the test reads the value through
        `::tpy::value_is_none`, not only the monostate index."""
        return union_holds_nested_none(self.operand.result_type)


@dataclass(frozen=True)
class THIRIdentity(THIRExpr):
    """`a is b` / `a is not b` between two objects: the runtime's
    `::tpy::same_object(left, right)` (negated: `!...`), which compares the
    addresses at a common type and answers False for two objects of
    unrelated C++ types unless both are None. Each operand is already a
    pointer to its own object type (`TpyBinOp.identity_pointees`), converted
    through the one conversion boundary as a `T | None` pointer slot, so a
    None operand is the null pointer. Not equality: no `__eq__` runs.
    `checked`: an operand's object type is an open type parameter, so the
    render is `same_object_checked`, which refuses at C++ compile time an
    instantiation that is not known to be an object.
    `result_type` is always bool; VALUE form."""
    left: THIRExpr
    right: THIRExpr
    negate: bool = False
    checked: bool = False


@dataclass(frozen=True)
class THIRTruthy(THIRExpr):
    """A non-identity `_truthy_for_rendered` arm.

    `mode` selects one analyzer-free emit spelling. `operand` is always
    present, including in the constant-true user-record arm, which emits it as
    a discard rather than dropping it -- the render can carry effects and
    runtime checks. The bare-literal form (an already-evaluated name /
    hoisted-temp LHS) has no THIR shape: that whole
    position rejects at `valuesel.lhs_truthy`, so restore an operand-less form
    here if that gate is ever widened. `deref` is the indirect-name
    adjustment applied before the test. A class value's test is the call
    sema built, lowered as its own expression, never this node.
    `result_type` is always bool; VALUE form.
    """
    mode: TruthinessMode
    operand: THIRExpr
    deref: bool = False


@dataclass(frozen=True)
class THIROptViewArg(THIRExpr):
    """A value-repr `Optional[view]` param NAME (str or bytes) passed into
    another value-repr `Optional[view]` slot of the same family (a call arg or a
    return) -- the same-TPy-type ARG split.
    The borrow-form `std::optional<std::string_view>` /
    `std::optional<::tpy::BytesView>` binding is converted to the
    owned-storage `std::optional<std::string>` / `std::optional<std::vector<
    uint8_t>>` the slot's boundary needs: `x ? std::make_optional(<conv>(*x)) :
    std::nullopt`, where `<conv>` is `std::string` / `::tpy::Bytes` per the
    view family. Fires for the WHOLE optional (narrowed or not -- the slot
    type drives it, not the narrowed read). `result_type` is the Optional
    slot, whose inner drives the owned-copy spelling (`view_to_owned_conv`);
    VALUE form. `moved` wraps the rebuilt optional in `std::move(...)` --
    the consuming STORAGE positions' spelling (the setitem value)."""
    name: str = ""
    moved: bool = False


@dataclass(frozen=True)
class THIROwnOptRebuild(THIRExpr):
    """A pointer-repr `Optional[record]` INDIRECT name passed into an
    `Own[Optional[record]]` slot -- the null-safe Own conversion:
    `n ? std::optional<Inner>(std::move(*n)) : std::nullopt`.

    The binding is a `T*`, the slot is the owning `std::optional<T>`, so the
    pointee has to be moved into a fresh optional rather than dereferenced
    unconditionally (a null `n` would UB). `inner_cpp` is the pointee's
    spelling; `result_type` is the Optional slot. The shape sibling of
    `THIROptViewArg` -- same name-keyed ternary rebuild at an arg boundary,
    different payload conversion. VALUE form."""
    name: str = ""
    inner_cpp: str = ""


@dataclass(frozen=True)
class THIRMembership(THIRExpr):
    """A `needle in c` / `needle not in c` test whose containment is decided
    by the receiver's resolved `__contains__` (or, with none, by its
    iteration). `result_type` is always bool; VALUE form. Three spellings:

    - a native MEMBER (`@native("contains")` on dict / set): `method_cpp` is
      the member name, the emit `(c.contains(needle))`, negated
      `(!(c.contains(needle)))`.
    - `free_function`: a runtime FREE function (`@native(.., function=True)`:
      list / Array / Span's `::tpy::seq_contains`, bytes' `bytes_contains` /
      `bytes_contains_sub`), or none resolved over a native iterable
      (`method_cpp` empty: `::tpy::seq_contains`). The emit is
      `[!]fn(receiver, needle)`, the negation a bare `!` prefix. The sequence
      helper owns Python's whole containment rule (`x is e or x == e`), so
      the needle's value form is the RUNTIME's decision, not a render
      spelling here.
    - `iter_loop`: a user iterable with no `__contains__`, driven by the
      universal `__iter__`+`__next__` protocol -- the fixed
      statement-expression loop (`({ auto&& __itr = ::tpy::__iter__(recv);
      ... __found; })`), negation the same bare `!` prefix; `method_cpp`
      unused. The needle is held once ahead of the loop by the enclosing
      `THIRHold`, at the type it converted into, and read by `needle`."""
    receiver: THIRExpr
    needle: THIRExpr
    method_cpp: str
    negate: bool = False
    free_function: bool = False
    iter_loop: bool = False


@dataclass(frozen=True)
class THIRStrMembership(THIRExpr):
    """A `needle in s` / `not in` test over a str-family value (str/String/
    StrView), which has no `__contains__` member -- the `.find()` render:
    `(s.find(needle) != std::string::npos)` for `in`, `== std::string::npos`
    for `not in`. A str-LITERAL receiver is wrapped in `std::string_view(...)`
    (C string literals lack `.find`, `wrap_receiver_sv`); a name/field receiver
    reads bare. The needle (char or str value) renders bare. `result_type` is
    bool; VALUE form."""
    receiver: THIRExpr
    needle: THIRExpr
    negate: bool = False
    wrap_receiver_sv: bool = False


@dataclass(frozen=True)
class THIRTupleMembership(THIRExpr):
    """A `needle in (a, b, ...)` / `not in` test against a TUPLE LITERAL, which
    expands to an OR-chain of equality compares (no `__contains__`):
    `((needle == a) || (needle == b) || ...)`, negated as `(!(...))`. A
    single-element tuple drops the join parens (`(needle == a)`, negated
    `(!(needle == a))`). A non-trivial needle compared more than once is
    held by the enclosing `THIRHold` and read by `left`. Elements are
    value-comparable (scalar / str / bool) so `==` renders as a plain C++
    comparison. `result_type` is bool; VALUE form."""
    left: THIRExpr
    elements: tuple[THIRExpr, ...]
    negate: bool = False


@dataclass(frozen=True)
class THIRUnaryNot(THIRExpr):
    """Logical `not` over a bool-typed operand -> `(!(operand))`. Eligibility
    pins the operand to bool, where the truthiness render reduces to the
    plain value render this wraps -- so one
    emit serves value and condition position alike. `result_type` is always
    bool. Non-bool truthiness (int / Optional / `__bool__` wrappers) is not
    lowered here; the arithmetic unaries are `THIRUnaryArith`."""
    operand: THIRExpr


@dataclass(frozen=True)
class THIRUnaryArith(THIRExpr):
    """An arithmetic unary (`- + ~`) resolved to an operator dunder and
    rendered from that resolved method alone:
    `cpp_template` is the resolved method's template (`-({self})` for
    float/int negation, `::tpy::neg_check<int32_t>({self})` for a checked
    fixed-int neg) and the emitter expands it over the lowered operand. The
    folded negated-int literal and the IntEnum-negation static_cast are
    separate arms (a plain literal / `THIREnumWrap`). `resolved` is the
    resolution `cpp_template` came from."""
    cpp_template: str
    operand: THIRExpr
    resolved: ResolvedUnaryop | None = None
    @property
    def leaves_function(self) -> bool:
        return template_leaves_function(self.cpp_template)

    @property
    def certified_op(self) -> bool:
        """Whether the operation is a certified primitive operation over
        leaves (`typesys.certified_primitive_op`)."""
        return (self.resolved is not None
                and certified_primitive_op(self.resolved.method, (self.operand.result_type,),
                                           self.result_type))


@dataclass(frozen=True)
class THIRIfExpr(THIRExpr):
    """Conditional expression `a if c else b` -> `((cond) ? (then) : (else))`.
    `cond` is a truthiness position (same admitted set as if/while conditions,
    where the truthy render equals the value render or the enum wrap). Arms are
    lowered against the ternary's own resolved type, not the consumer's
    target (`branch_target = result_type`), so the node needs no
    position threading; a mixed view/owned str arm pair carries the view arm's
    `std::string(...)` materialization as a THIRFormConvert built at lowering.
    `form` is load-bearing for a str-family result: BORROW (a view result --
    both arms runtime views) drives the owned-sink copy around the WHOLE
    ternary, STORAGE (an owned rvalue) lands bare; value results are VALUE."""
    cond: THIRExpr
    then: THIRExpr
    orelse: THIRExpr
    # The lowering's normalization decision; set by every lowering site.
    normalized: SelectResult | None = field(default=None, kw_only=True)
    # The test of a ternary tested arm by arm (sema's `SelectUse.TESTED`):
    # every arm a C++ bool, each an operand's test.
    select_use: 'SelectUse | None' = field(default=None, kw_only=True)

    @property
    def select_result(self) -> 'SelectResult | None':
        assert self.normalized is not None, "select built without its result"
        return self.normalized


@dataclass(frozen=True)
class THIRFunctionIdentity:
    """`owner` is the owning record's qualified name for a method, whose
    signature then binds the receiver as parameter 0; None for a free
    function. `accessor` names which callable of a property `name` is:
    "fget" (the getter) or "fset" (the setter); None for a method or a free
    function."""
    module: str
    name: str
    owner: str | None = None
    accessor: str | None = None


@dataclass(frozen=True)
class THIRCallableSignature:
    """`params` is each parameter as its callable declares it (`ParamDecl`,
    the receiver of a method first) and `param_types` the type the call
    binds it at; `result` is the declared result (`ResultDecl`), None for
    a callable with no declaration of its own. `return_representation` is
    `typesys.return_representation` of `return_type`. None means
    unpublished (a hand-built signature), which a consumer must refuse
    rather than guess."""
    param_types: tuple[TpyType, ...]
    return_type: TpyType
    borrowed_result: THIRBorrowedRecord | None = None
    params: tuple[ParamDecl, ...] | None = None
    return_representation: Representation | None = None
    # The borrowed result has the access of the receiver bound at the call
    # (an `@auto_readonly` callable: its body is certified against a const
    # receiver, and C++ overload resolution picks the clone by receiver).
    result_follows_receiver: bool = False
    # A property getter hands back its field's own storage by reference
    # (`std::optional<T>&`, `::tpy::Union<A, B>&`) where any other callable
    # returns the pointer form by value (`property_getter_returns_storage_ref`).
    storage_reference_result: bool = False
    result: ResultDecl | None = None

    @property
    def consts(self) -> tuple[bool, ...] | None:
        """Each parameter's declared const at the type the call binds it
        (`ParamDecl.const_at`)."""
        if self.params is None:
            return None
        return tuple(d.const_at(t) for t, d in zip(self.param_types, self.params, strict=True))

    @property
    def passings(self) -> tuple[ParamPassing, ...] | None:
        """How each parameter is passed (`ParamDecl.passing_at`)."""
        if self.params is None:
            return None
        return tuple(d.passing_at(t) for t, d in zip(self.param_types, self.params, strict=True))

    def hands_over(self, result_type: TpyType) -> bool:
        """Whether a call of this signature yielding `result_type` hands the
        caller fresh storage by value (an `Own[T]` result moved out of the
        callee), never a borrow of existing storage."""
        return (isinstance(self.return_type, OwnType) and self.borrowed_result is None
                and self.return_representation is Representation.STORAGE
                and unwrap_own(self.return_type) == result_type)


@dataclass(frozen=True)
class THIRResolvedCallee:
    identity: THIRFunctionIdentity
    signature: THIRCallableSignature


class THIRStubContract(Enum):
    """What a stub declares about the C++ it binds, beyond its signature."""
    # @pure: no non-local mutation, nothing retained after return or raise
    # except an argument `args=` calls "stored".
    PURE = "pure"
    # `transient=True`: reads or writes only its arguments as their declared
    # mutability allows, keeps only those `args=` calls "stored", runs only
    # the Python code its signature shows (docs/NATIVE_INTEROP.md "Declaring
    # a transient binding").
    TRANSIENT = "transient"


@dataclass(frozen=True, eq=False)
class THIRStubIdentity:
    """A stub callee's identity: its qualified name, the parameter types it
    is instantiated at, and the declaration the call selected (the
    overload's root FunctionInfo), compared by identity -- two overloads
    instantiated at the same types are two callees, and a module function
    and a record member of one qualified name never meet."""
    qualified_name: str
    param_types: tuple[TpyType, ...]
    declaration: FunctionInfo

    def __eq__(self, other: object) -> bool:
        return (isinstance(other, THIRStubIdentity) and self.declaration is other.declaration
                and self.qualified_name == other.qualified_name and self.param_types == other.param_types)

    def __hash__(self) -> int:
        return hash((self.qualified_name, self.param_types, id(self.declaration)))


@dataclass(frozen=True)
class THIRBoundCall:
    """How a call bound to a resolved stub renders over its receiver and
    args, read off the FunctionInfo: `cpp_template` expanded, else the
    `native_function_name` free function with the receiver prepended, else
    the member call `receiver.method_cpp(args)`. The subscript twin of
    THIRMethodCall's three dispatch fields."""
    method_cpp: str
    native_function_name: str | None = None
    cpp_template: str | None = None
    @property
    def leaves_function(self) -> bool:
        return template_leaves_function(self.cpp_template)


@dataclass(frozen=True)
class THIRStubCallee:
    """The declared facts of a `@native` / `@cpp_template` callee -- a free
    function, a builtin type's `__init__`, or a method of a native builtin
    type -- read off its FunctionInfo; there is no body to derive anything
    from. `signature.return_type` is the constructed type for an
    initializer. `contract` None means the stub declares nothing beyond its
    signature.

    A method stub (`receiver`) binds the call's INSTANTIATED receiver as
    parameter 0 (`readonly[0]` is the method's `@readonly`), followed by
    the declared parameters substituted at the receiver's type arguments.
    `mutates_elements` is the method's `@native(args={"self": "writes"})`: it
    replaces elements in place and moves none; a mutating method without
    it may move or free every element. Never set on a method that declares
    no write.
    `bound_arguments` are the type arguments the method's protocol-bounded
    type parameters bind (`sort[T: Comparable]` on `list[int32]` binds
    int32): the stub's runtime code dispatches the bound's operations on
    them.
    `constructs_result` says the call builds its result (a builtin type's
    initializer), so an owned result shares no storage with the arguments.
    Never set on a method stub.
    `result_origins` are the parameters (indices into `signature`, so the
    receiver of a method stub is 0) whose storage the result may be or
    lie in, as the declaration says: `result=` "borrow" / "element", the
    native accessor's receiver borrow, or a template rendering its one
    argument (`int(x)` renders `x`). With none the result is fresh. The
    declaration is published as written (`stub_result_origins`); MIR's
    method summary reads it only for a result returned by reference or as
    a view (`_method_stub_summary`)."""
    identity: THIRStubIdentity
    signature: THIRCallableSignature
    contract: THIRStubContract | None
    mutates_elements: bool = False
    receiver: bool = False
    bound_arguments: tuple[TpyType, ...] = ()
    constructs_result: bool = False
    result_origins: frozenset[int] = frozenset()

    @property
    def readonly(self) -> tuple[bool, ...] | None:
        """The const the stub declares per parameter: its signature's
        (`THIRCallableSignature.consts`)."""
        return self.signature.consts


@dataclass(frozen=True)
class THIRCall(THIRExpr):
    """Call to a plain free function, or -- when `callee_expr` is set -- to a
    computed callable (`make_adder(10)(5)`, `fns[i](x)`): the callee renders
    parenthesized ahead of the arg list (`(make_adder(10))(5)`). `callee`
    is empty there.

    Otherwise `callee` is the source name, and the emitter renders
    `escape_cpp_name(callee)(args)` ONLY for the `"local"` callee kind -- a
    C++ local no namespace can name (a nested def's frame lambda, a
    `Callable`/`Fn` value).

    `callee_cpp` (when set) is the callee's PRE-RENDERED absolute spelling
    (`::tpyapp::mod::f` -- `free_callee_cpp`): the emitter renders it
    verbatim over the args. EVERY call to a module-level function carries
    one, same-module and cross-module alike, because a qualified-id is what
    keeps ADL from pulling a same-named `std::`/`::tpy::` template into the
    overload set. (A C-linkage callee also rides this slot, carrying its RAW
    unqualified symbol: its `extern "C"` re-declaration is namespace-scoped,
    so a `::` would miss it.) Mutually exclusive with
    `native_name`/`cpp_template`; `callee` stays the source name for the dump.

    `native_name` (when set) is a runtime-helper C++ symbol -- the
    fi-resolved `@native` free function the call binds (e.g. `tpy::__len__`
    for `len(c)`, `tpy::__hash__` for `hash(x)`): the emitter renders
    `qualify_native_name(native_name)(args)` instead of the bare callee, so the
    dispatch keys on the resolved symbol, not the source name (a user function
    that happens to be named `len` has `native_name=None` and stays a plain
    call).

    `cpp_template` (when set) is a scalar type-constructor call's resolved
    `__init__` template (`int32(x)` -> `::tpy::int_cast_check<int32_t>({0})`),
    already fully substituted by sema ({cpp} / class type params) so only
    positional `{0}, {1}, ...` placeholders remain -- lowering enforces that.
    The emitter expands it over the args with no receiver; `callee` is the
    source type name, kept for the dump only.

    `template_args_cpp` (when set) is a generic TPy callee's explicit
    template-arg list, pre-rendered at lowering
    (`type_arg_cpp` per arg -- explicit, so no C++ deduction runs against
    `param_val_or_ref_t<T>` slots): the emitter renders
    `callee<T1, T2>(args)` over the plain or `callee_cpp` spelling. Never
    combined with `native_name`/`cpp_template`, which take no explicit
    template args."""
    callee: str
    args: tuple[THIRExpr, ...]
    native_name: str | None = None
    cpp_template: str | None = None
    callee_cpp: str | None = None
    callee_expr: 'THIRExpr | None' = None
    template_args_cpp: tuple[str, ...] | None = None
    resolved_callee: THIRResolvedCallee | None = None
    # The declared facts of a stub callee; exclusive with `resolved_callee`,
    # which describes a callee with a TPy body.
    stub_callee: THIRStubCallee | None = None
    # The callee is a TYPE, not a function: a builtin conversion, an
    # enum-from-value, a module-qualified constructor. Those lower to a call
    # node rather than a THIRCtorCall, so the arm that resolved the callee
    # records it -- nothing downstream can tell from the render.
    constructs: bool = False
    # A borrow-declared call's verdict (`TpyCallLike.result_form`): the emitter
    # wraps a BORROW in `::tpy::assert_lent`, which stops the C++ build when
    # the callee hands back a value instead of a reference.
    result_form: ResultForm = ResultForm.NOT_DECLARED
    # An `Own[R]` result materialized for its full expression (a field
    # receiver, a discarded statement); as on THIRCtorCall.
    full_expression_storage: THIROwnedRecord | None = None
    @property
    def leaves_function(self) -> bool:
        return template_leaves_function(self.cpp_template)

    @property
    def _spells_its_argument(self) -> bool:
        """A constructor whose template renders its argument unchanged
        (`renders_its_argument`: `float32(x)` of a float32 `x` is `x`): its render has
        the argument's type."""
        return renders_its_argument(self.cpp_template) and len(self.args) == 1

    @property
    def rendered_type(self) -> 'TpyType | None':
        if self._spells_its_argument:
            return self.args[0].rendered_type
        return self.result_type

    def as_member_literal(self, member: TpyType,
                          spell: 'Callable[[int], str]') -> 'THIRExpr | None':
        if self._spells_its_argument:
            return self.args[0].as_member_literal(member, spell)
        return None


@dataclass(frozen=True)
class THIRUnionArgLift(THIRExpr):
    """A temp-free call arg lifted inline into a pointer-variant union slot:
    a `None` literal renders the monostate
    member (`std::variant<...>{std::monostate{}}`, `value=None`), a
    member-typed record name the address-of lift (`std::variant<...>{&(name)}`;
    `deref` prepends the pointer-local/receiver indirect-name deref --
    `&((*p))` / `&((*this))`). An already-union value converts through
    `THIRUnionConvert`, never here.

    `variant_cpp` is the slot's pointer-variant spelling, fixed at lowering:
    const-pointee (`::tpy::Union<const A*, ...>`) for a deep-const slot (a
    `readonly[...]` annotation or the callee's declared const,
    `ParamDecl.const`), the mutable spelling otherwise. Beyond that split the member
    render is const-blind (it spells the callee's variant
    whatever the source's const-ness -- a const source into a MUTABLE slot is
    a miscompile, see BUGS.md). BORROW
    form -- the variant aliases the named source; a fresh member's object
    is lent as a temporary of its full expression (`value` a
    `THIRInlineTemp`)."""
    variant_cpp: str
    value: THIRExpr | None = None  # None -> the monostate member
    deref: bool = False
    # The member a record object is lent as, sema's landing (None for the
    # monostate and for a union value passed on).
    member: 'TpyType | None' = None


@dataclass(frozen=True)
class THIROptionalPtrArg(THIRExpr):
    """A temp-free value lowered to a pointer the slot binds -- a pointer-repr
    `Optional[record]` slot (`const A*` / `A*`) or a protocols-only union ctor
    slot whose `&`-lift arm reuses this node (a record / Span name into
    `Iterable[...] | Spannable[...] | None`, `addr_of`). A call arg or a
    return value -- the same renders at both: a `None` literal renders
    `nullptr` (`value=None`; the typed-null spelling is protocol-only, and
    Optional protocol slots are gate-rejected), a record / Span name the
    address-of (`&(name)`, `addr_of`), and a storage-form Optional field read
    the `::tpy::optional_to_ptr(...)` lift (`lift`). An already-pointer name (an F2 pointer-local, a
    pointer-repr Optional binding) passes bare and never builds this node;
    the ctor-rvalue face hoists a `THIRArgTemp` with its `addr_of` wrap
    instead. The spelling is const-blind: `optional_to_ptr` selects its
    const overload from the source, `&(...)`/`nullptr` are shared, so no
    deep-const threading is needed (unlike the union lift). BORROW form --
    a pointer the slot binds."""
    value: THIRExpr | None = None  # None -> nullptr
    addr_of: bool = False
    lift: bool = False

    @property
    def reads_raw_pointer(self) -> bool:
        return True

    def __post_init__(self) -> None:
        self._restamp_reads()


@dataclass(frozen=True)
class THIRCtorCall(THIRExpr):
    """A user-record constructor call rvalue (`A(7)`), admitted
    only as a call arg: into an `Own[union]` value-variant slot (bare), as a
    method arg into a const same-record ref slot (`a.combine(A(9))` -- the
    method arg loop inlines the expansion, unlike the free-fn rvalue-temp
    arm), or as a `THIRArgTemp` init (the free-fn same-record ref-slot
    hoist). Renders
    `type_cpp(args)` with the RAW source
    name (no `escape_cpp_name`; lowering-enforced) for a same-module record, or
    the `record_qualification` spelling (`::ns::Name`) for an imported
    one. Args are value scalars into plain scalar slots, str-slice
    sources into view slots, or record rvalues into same-nominal record slots
    (a MUTATED ref slot carries a
    `THIRArgTemp`, a const slot the inline prvalue expansion); every other
    special arm is gate-excluded. STORAGE form -- a fresh self-contained
    value the slot's variant converting ctor consumes."""
    type_cpp: str
    args: tuple[THIRExpr, ...] = ()
    # @native_c POD aggregate init: `::Name{args}`.
    brace_init: bool = False
    # Only inline materialization sites have full-expression backing.
    full_expression_storage: THIROwnedRecord | None = None

    @property
    def builds_from_args(self) -> bool:
        return not self.brace_init


@dataclass(frozen=True)
class THIRVarargPack(THIRExpr):
    """A `*args` call-site pack (sema's `TpyVarargPack`): the trailing
    positional args collected into a stack
    `std::array` temp wrapped in `::tpy::varargs<E>(...)`.

    - Empty pack -> `::tpy::varargs<E>()` (no temp).
    - A sole `*expr` unpack -> the container forwarded directly:
      `::tpy::varargs<E>(inner)` for a spanlike source (`span_fn` None), or
      `::tpy::varargs<E>(::tpy::as_span(inner))` / `as_mut_span` for a
      non-span container (`span_fn` set) -- `star_source` is the lowered inner.
    - Otherwise the per-arg array (`array`): an argument temp holding the
      `THIRVarargArray` of the elements, `std::array<E, N>` of value
      elements or `std::array<E*, N>` of reference ones (`is_ref`). Like
      any argument temp it is declared before the statement, banked where
      the pack is evaluated under a condition, or seated where the keep
      plan says.

    `elem_cpp` is the `varargs<...>` element spelling (`const T` for a
    readonly slot). Element exprs render position-blind (no target is
    threaded into the pack loop). VALUE form -- the pack is a fresh rvalue the
    slot consumes."""
    elem_cpp: str
    is_ref: bool = False
    star_source: 'THIRExpr | None' = None
    span_fn: str | None = None
    # The argument temp holding the per-arg array (`THIRVarargArray`).
    array: 'THIRExpr | None' = None


@dataclass(frozen=True)
class THIRVarargArray(THIRExpr):
    """The per-arg array of a `*args` pack (`THIRVarargPack.array`), the
    initializer of the argument temp that holds it: its elements in brace
    order, value elements bare, reference elements (`is_ref`) as addresses
    (`&x`) of lvalues or of the argument temps holding fresh ones."""
    is_ref: bool = False
    elements: tuple[THIRExpr, ...] = ()


class SeatLifetime(Enum):
    """How long the storage of a temporary lives, as the statement's keep
    plan decides (`frame_seat.plan_keeps`)."""
    # A temporary of the full expression that builds it, which nothing
    # held past it borrows.
    FULL_EXPRESSION = auto()
    # A temp the statement declares.
    STATEMENT = auto()
    # A holder of the frame, filled where the temporary is evaluated.
    FRAME = auto()
    # A name the statement binds and reads after it borrows it (sema's
    # `head_enclosed_root`): a slot of the scope enclosing the statement.
    ENCLOSING = auto()


@dataclass(frozen=True)
class THIRArgTemp(THIRExpr):
    """A call arg hoisted into a `__tmp_N` declaration flushed before the
    enclosing statement, rendering as the bare temp name at the arg position
    (or `std::move(__tmp_N)` when `move`). Three admitted rows: a
    member-valued scalar into a value-union slot
    (`std::variant<...> __tmp_N = <arg>;`, the union value branch),
    a same-module record-ctor rvalue into a same-nominal ref slot
    (`A __tmp_N = A(7);`, the free-call `is_ref_param + is_temporary_expr`
    arm), an lvalue into an `Own[T]` slot (`auto __tmp_N = <arg>;` +
    the `move` wrap -- the arg copy+move cascade; a movable NAME at
    its last use skips the temp via `THIRMove` instead), and a record-ctor
    rvalue into a pointer-repr `Optional[record]` slot (`A __tmp_N = A(7);`
    + the `addr_of` wrap -- the optional-pointer temporary face), and a
    record temporary whose `__iter__` returns a separate iterator at a native
    iterator callee's slot (`Noisy __tmp_N = Noisy(2);`, so the combinator
    borrows it and stays movable). Only
    the flushable statement positions admit it. Condition temps require
    actual declaration scopes: a while head reconstructs them per iteration,
    and a temp-bearing elif nests the remaining chain in an else block.

    Carries NO temp number: numbering is emit-time via the TempSink (the
    `__slot_N` precedent), drawing real numbers from the `ctx.temps`
    counter, which numbers per emitted C++ function. `cpp_type` is the declared C++ type rendered at
    lowering (`None` -> `auto`, `TempState.create`'s protocol arm and the
    rows whose init type has no spelling); `brace_init` selects `{init}`
    over `= init`.
    `form` says how the temp reads at the arg position: VALUE for
    the value-union row (like a same-union name) and for a scalar Own-slot
    payload, BORROW for the record ref-slot row (a record lvalue the ref
    param binds) and the optional-ptr `addr_of` row, STORAGE for a moved
    RECORD Own-slot payload (a self-contained value the slot consumes)."""
    init: THIRExpr
    cpp_type: str | None = None
    brace_init: bool = False
    move: bool = False
    addr_of: bool = False
    # The id a read of this temp (`THIRTempRead`) names it by, for a temp
    # its statement holds (`held`); None for a temp read where it stands.
    read_id: int | None = None
    # The AUDITED defer fact: the movable argument passed
    # to `TempState.create`/`create_typed` for this row, decided at lowering.
    # None = the row is UNAUDITED -- it never answered the question, so the
    # conditional-operand exit check rejects it there rather than let it
    # land at the enclosing statement.
    movable: 'bool | None' = None
    # A temp a resumable body keeps past a suspension -- a compound head's
    # kept argument, a factory argument a callee frame keeps -- in a HEAD_ARG
    # holder of the frame, emplaced where the argument is evaluated (under
    # its condition, per `with` item) in place of a declaration before the
    # statement. It lives until emplaced again or the frame dies
    # (destruction timing is no contract).
    frame_holder: 'THIRFrameHolder | None' = None
    # The keep plan's lifetime for the argument it holds (`held_temp`);
    # None for storage no argument's value borrows.
    lifetime: 'SeatLifetime | None' = None
    # A seat of a value built in place: banked into a conditional region,
    # it is constructed in the storage of a `::tpy::elided_slot<T>`
    # with its initializer written in place (`in_place_fill`).
    fills_in_place: bool = False
    # An operand its statement reads again (`held_operand`): bound
    # `auto&& t = init;` where its statement always evaluates it (which
    # extends a prvalue and names an lvalue) and wherever it does not fill
    # in place -- every temp `init` holds declared before the statement
    # with it; banked into a conditional region, held in a slot of the type
    # and value category C++ deduces (`deduces_type`), unless `cpp_type`
    # names the type.
    held: bool = False
    # Storage a statement-bound operand rule declares, where no temp stood
    # before those rules: the seat of a fresh object an operand reads
    # (`seated_operand`), a value select's held left operand
    # (`hold_lowered`), a `*args` pack's array. The frame tuple-unpack
    # alias gate (`_hoists_arg_temp`) does not count it
    # (BUGS.md#tuple-literal-arg-unpack-borrow-dangles).
    operand_storage: bool = False

    def with_held(self, convert: 'Callable[[THIRExpr], THIRExpr]'
                  ) -> 'THIRExpr | None':
        return replace(self, init=convert(self.init))

    @property
    def deduces_type(self) -> bool:
        """Whether, banked, its slot takes the type and value category C++
        deduces for `init` (`deduced_slot`): over `init`'s own text, or
        over the call alone where `init` is an `@error_return` unwrap
        (`::tpy::unwrapped_t_of`)."""
        return self.held and self.fills_in_place and self.cpp_type is None

    @property
    def binds_eagerly(self) -> bool:
        """Whether a held operand is bound before its statement with every
        temp it holds, banked or not -- one its region cannot bank
        (BUGS.md#held-operand-nested-unwrap-eager)."""
        return self.held and not self.would_bank()

    def would_bank(self) -> bool:
        """Will the conditional-operand machinery BANK this temp into the
        region (an uninit `std::optional<T>` slot plus a deferred
        `emplace`) instead of hoisting it eagerly at the enclosing
        statement? Asks the shared `banks_in_region` predicate over exactly
        what the emit hands it: the audited `movable` fact (an UNAUDITED
        row emits `movable=False`) and the slot spelling (a `None`
        cpp_type is the `auto` row, which no `std::optional` can name); a
        seat built in place (`fills_in_place`) banks whatever it is."""
        return self.fills_in_place or banks_in_region(self.cpp_type or "auto",
                                                      bool(self.movable))


@dataclass(frozen=True)
class THIRTempRead(THIRExpr):
    """A read of an argument temp (`THIRArgTemp.read_id`) its statement
    declares before its expression (`THIRExprStmt.held`,
    `THIRSetItem.held`), rendering its name: a value one statement
    evaluates once and reads at several positions (an augmented subscript's
    receiver and key, read by its getter and its setter)."""
    read_id: int = 0


@dataclass(frozen=True)
class THIRInlineTemp(THIRExpr):
    """Storage a call argument needs, realized inline as a temporary of the
    full expression: a fresh argument lives for the statement that
    evaluates it, whatever its parameter, so nothing is hoisted to extend
    it. `cpp_type` set constructs the parameter's type from the value
    explicitly (`::tpy::Union<A, B>(3)`: a bare member would leave the
    callee's overload set to C++'s own ranking); `mutable` binds the
    temporary where C++ takes only an lvalue -- a parameter its callee
    writes -- through `::tpy::as_mut_lvalue`, and `addr_of` passes its
    address (a pointer parameter), through the same helper."""
    value: THIRExpr
    cpp_type: str | None = None
    # The construction is `cpp_type{value}` rather than `cpp_type(value)`.
    brace_init: bool = False
    mutable: bool = False
    addr_of: bool = False
    # The keep plan's lifetime for it; only a full-expression temporary is
    # realized inline (a kept one is seated instead).
    lifetime: 'SeatLifetime | None' = None

    def with_held(self, convert: 'Callable[[THIRExpr], THIRExpr]'
                  ) -> 'THIRExpr | None':
        return replace(self, value=convert(self.value))

    def with_construction_spelled(self, render: 'Callable[[TpyType], str]'
                                  ) -> THIRExpr:
        return replace(self, cpp_type=render(self.result_type))


# The read id of a tuple's lambda-bound source (`THIRTupleLiteral.bound`):
# every such lambda names its parameter alike, and an element reads only
# its own literal's parameter, so one id serves them all.
BOUND_SOURCE_READ = -1


@dataclass(frozen=True)
class THIRLent:
    """A tuple held in storage its statement renders itself -- an owning
    slot, a loop's step, a frame's one-shot holder -- lent element by
    element: `lent` reads that holder through the `THIRTempRead`
    `read_id`, which the emitter names by the holder's spelling."""
    read_id: int
    lent: THIRExpr


@dataclass(frozen=True)
class THIRCopy(THIRExpr):
    """A copy-construct of a reference-typed source -- the rvalue `T(x)` an
    `Own[T]` sink takes, spelled by the explicit `copy(x)` builtin and by the
    IMPLICIT copy an owning slot performs on a borrowed source alike.
    `cpp_type` is the payload's C++ spelling, a record's or a container's.
    The representation-special sources are NOT this node: a pointer-repr
    Optional peels, a ptr-variant union converts, a pointer-repr-element
    tuple builds per element. `as_lvalue`: the source is a temporary an
    explicit `copy()` copies, read as an lvalue (`::tpy::as_lvalue`) so the
    copy runs its copy constructor rather than moving out of it."""
    value: THIRExpr = None  # type: ignore[assignment]
    cpp_type: str = ""
    as_lvalue: bool = False


@dataclass(frozen=True)
class THIRConsumingIter(THIRExpr):
    """An object given up to its consuming `__iter__` (`self: Own[Self]`):
    a `for` loop's source at its last use or fresh, an explicit
    `own_iter(x)`. Every consuming variant has one C++ entry, the runtime's
    `::tpy::own_iter` overload set (a container's consuming iterator, a
    record's `&&` member): `::tpy::own_iter(<value>)`, `value` the object as
    given up -- a moved name or place, or a prvalue. The result is a fresh
    iterator, which a loop captures owning (`auto __obj_N =`)."""
    value: THIRExpr


@dataclass(frozen=True)
class THIRMove(THIRExpr):
    """A movable owned name consumed at its last use: renders
    `std::move(<value>)`. Created for an `Own[T]` call-arg slot
    (the arg `_maybe_move` arm) and for the resumable return leaf's
    direct-ready move (containers/records/expensive values move out of the
    completing frame; the emit hook unwraps it at pre-finally sites).
    Lowering creates it only when the movability + last-use facts fire
    (the working movable set + sema's `is_last_use`); the
    non-movable lvalue shape hoists a `THIRArgTemp` copy instead."""
    value: THIRExpr

    @property
    def unmoved(self) -> THIRExpr:
        return self.value


@dataclass(frozen=True)
class THIRDecayCopy(THIRExpr):
    """`auto(<value>)` -- the C++23 decay-copy: a still-live STORAGE
    binding at an rvalue-ref owned-tuple slot copies into a prvalue (the
    warned Own-arg copy; sema rejected the @nocopy case)."""
    value: THIRExpr


class THIRClosureKind(Enum):
    LAMBDA = auto()
    NESTED_DEF = auto()


@dataclass(frozen=True)
class THIRClosureIdentity:
    """Occurrence within the immediate enclosing body, independent of eligibility."""
    index: int
    kind: THIRClosureKind


class THIRCaptureSourceKind(Enum):
    PARAMETER = auto()
    LOCAL = auto()
    RECEIVER = auto()


class THIRCaptureRelation(Enum):
    SCALAR_BINDING = auto()
    SCALAR_SNAPSHOT = auto()
    RECORD_REFERENT = auto()
    RECEIVER_ALIAS = auto()


@dataclass(frozen=True)
class THIRCaptureSlot:
    closure: THIRClosureIdentity
    index: int


@dataclass(frozen=True)
class THIRCapture:
    """Selected capture storage and access; a snapshot is readonly inside the closure."""
    slot: THIRCaptureSlot
    source_name: str
    source_kind: THIRCaptureSourceKind
    type: TpyType
    relation: THIRCaptureRelation
    readonly: bool


@dataclass(frozen=True)
class THIRLambda(THIRExpr):
    """A lambda expression -- a C++ closure:

        <capture>(<params>) -> <result> { return <body>; }    (value return)
        <capture>(<params>) { <body>; }                       (void return)

    `capture_cpp` is the full `[...]` list, from sema's lambda facts. The
    body is a single lowered expression, lowered against `result`; a void
    one drops the trailing type and renders as a bare statement."""
    capture_cpp: str
    params: 'tuple[THIRLambdaParam, ...]'
    result: ResultDecl
    body: THIRExpr
    closure_id: THIRClosureIdentity | None = None
    # None is unavailable; () proves no captures, not absence of global effects.
    captures: tuple[THIRCapture, ...] | None = None
    # A by-value capture is the closure's own copy, which the body may call
    # a mutable member on: the call operator is not `const`.
    mutable: bool = False


@dataclass(frozen=True)
class THIRBaseQualifier:
    """The class whose member a call on `self` runs non-virtually
    (`super().m()`, `Base.m(self)` -> `this->Base::m()`): `base` the
    ancestor as typed (instantiated for a generic base), `cpp` its C++
    spelling."""
    base: TpyType
    cpp: str

    @classmethod
    def of(cls, parent: TpyType) -> 'THIRBaseQualifier':
        """The qualifier naming `parent`, the ancestor sema resolved the
        call to (`super_parent_type` / `unbound_self_parent_type`)."""
        return cls(parent, parent.to_cpp())

    def member_cpp(self, method_cpp: str, targs: 'tuple[str, ...] | None') -> str:
        """The member a call names through this base: `Base::m`, and for
        a member template `Base::template m<U>` (a dependent base names
        it through `template`)."""
        if not targs:
            return f"{self.cpp}::{method_cpp}"
        return f"{self.cpp}::template {method_cpp}<{', '.join(targs)}>"


@dataclass(frozen=True)
class THIRMethodCall(THIRExpr):
    """Method call on a builtin-container or user-record receiver, carrying the
    facts the call render dispatches on, materialized at lowering from the
    resolved FunctionInfo. Emit tries the arms in order: `cpp_template`
    (expanded with the receiver + args, e.g. `xs.sort()` -> `std::stable_sort(
    xs.begin(), xs.end())`), else `native_function_name` (a `@native(...,
    function=True)` free-function symbol with the receiver prepended as the
    first argument, e.g. `xs.pop()` -> `::tpy::pop_back(xs)`), else the plain
    member call `receiver.method_cpp(args)` (`method_cpp` is the `@native`
    member rename or the escaped source name, e.g. `xs.append(v)` ->
    `xs.push_back(v)`; `a.combine(b)` -> `a.combine(b)`).

    Lowering admits only pass-through shapes -- a
    bare-name receiver, value-scalar args into scalar / `Own[scalar]` slots
    (plain scalar only for user records: their non-template callees temp+move
    an Own[scalar] arg), str-slice args into non-Own str-family slots, and
    record names into non-Own same-record slots (all copied/viewed bare, no
    move / lift / temp; an `Own[str]` slot's owned-copy or `std::move(__tmp_N)`
    temp is gate-excluded) -- so the emit is a pure function of the node.
    `is_arrow` renders a user-record F2 pointer-local receiver's member access
    (`p->get()`), like THIRFieldAccess; container receivers are never
    pointer-locals. A `Ptr[T]` VALUE receiver's Deref call rides the same two
    arms, picked by sema's `ptr_non_null` fact: proven non-null -> `is_arrow`
    (`p->m(args)`), unproven -> a `THIRNoneCheck` receiver. An UNPROVEN
    receiver (pointer-repr Optional borrow, or that Ptr value) is a
    `THIRNoneCheck` (`::tpy::none_attr(p, "method").method(args)`), read with
    `.` (the check yields a reference). An owned-str result (`xs.pop()`, S5)
    is STORAGE form, landing bare in owned sinks."""
    receiver: THIRExpr
    method_cpp: str
    args: tuple[THIRExpr, ...]
    native_function_name: str | None = None
    cpp_template: str | None = None
    is_arrow: bool = False
    # A generic method call's explicit template args
    # (`b.transform<::tpy::BigInt>(42)`), spelled
    # at lowering via render_type over the inferred args. Composes with a
    # checked receiver (`::tpy::none_attr(p, "conv").conv<int32_t>(3)`).
    method_targs_cpp: tuple[str, ...] | None = None
    # A USER Deref-wrapper method call: N `.__deref__()` calls between the
    # receiver and the member call (`r.sum()` -> `r.__deref__().sum()`),
    # for a non-pointer receiver. A
    # pointer-local receiver joins the FIRST hop with `->`
    # (`g->__deref__().push_back(3)`, is_arrow); still exclusive with a
    # checked receiver (the check yields a reference).
    deref_chain: int = 0
    # A consuming method's receiver move (`std::move(b1).take()` --
    # the is_consuming wrap). Lowering admits a bare
    # non-narrowed NAME receiver; a pointer-local one moves its deref
    # (`std::move(*w).take()` -- the emit folds is_arrow into the deref).
    move_receiver: bool = False
    # The declared facts of a native builtin type's method stub (the
    # receiver is parameter 0); None for any other callee. Analysis only:
    # no render reads it.
    stub_callee: THIRStubCallee | None = None
    # The user record method this call statically runs, the same fact its
    # definition publishes (the receiver is parameter 0); exclusive with
    # `stub_callee`. Analysis only: no render reads it.
    resolved_callee: THIRResolvedCallee | None = None
    # A borrow-declared method's verdict, as `THIRCall.result_form`.
    result_form: ResultForm = ResultForm.NOT_DECLARED
    # The access the receiver is emitted at -- the one C++ picks a const or
    # mutable overload by -- decided once at the call; set exactly when
    # `resolved_callee` is. Analysis only: no render reads it.
    receiver_access: THIRBorrowedRecord | None = None
    # An `Own[R]` result materialized for its full expression; as on
    # THIRCtorCall. Analysis only: no render reads it.
    full_expression_storage: THIROwnedRecord | None = None
    # A base-qualified call on `self` names the member it runs
    # non-virtually (`this->Base::m()`); None for any other call.
    qualifier: THIRBaseQualifier | None = None
    @property
    def leaves_function(self) -> bool:
        return template_leaves_function(self.cpp_template)

    def __post_init__(self) -> None:
        checked = isinstance(self.receiver, THIRNoneCheck)
        assert not (checked and self.is_arrow)
        assert not (self.deref_chain and checked)
        # The template and free-function renders interpolate the receiver
        # as a value, so neither spells a deref hop.
        assert not ((self.cpp_template is not None
                     or self.native_function_name is not None)
                    and self.deref_chain)
        # move_receiver composes with is_arrow (a pointer-local receiver
        # moves its deref: `std::move(*w).take()`), never with the checked
        # or user-Deref chains.
        assert not (self.move_receiver
                    and (checked or self.deref_chain))

    @property
    def receiver_through_pointer(self) -> bool:
        """Whether emit reaches the member THROUGH the receiver pointer
        (`recv->m()`, or move_receiver's `std::move(*recv)` fold). The
        cpp_template and native-free-function arms interpolate the receiver
        into a VALUE slot and never read `is_arrow`, so a pointer receiver
        must arrive already dereferenced there."""
        return (self.is_arrow and self.cpp_template is None
                and self.native_function_name is None)

    @property
    def binding(self) -> THIRBoundCall:
        return THIRBoundCall(method_cpp=self.method_cpp,
                             native_function_name=self.native_function_name,
                             cpp_template=self.cpp_template)

    @property
    def renders_plain_member_call(self) -> bool:
        """Whether the call renders `receiver.method_cpp(args)` and nothing
        else: no template, native symbol, explicit template arguments,
        deref chain or None check, or receiver move."""
        return not (self.cpp_template is not None or self.native_function_name is not None
                    or self.method_targs_cpp is not None or self.deref_chain
                    or isinstance(self.receiver, THIRNoneCheck)
                    or self.move_receiver)


def deref_hops_cpp(is_arrow: bool, hops: int) -> str:
    """The `__deref__()` calls a member of a user Deref wrapper is reached
    through, after the receiver (`r.__deref__().sum()`); a pointer
    receiver joins the first hop with `->` (`g->__deref__().push_back(3)`)."""
    return (("->" if is_arrow else ".") + "__deref__()"
            + ".__deref__()" * (hops - 1))


def record_rvalue_storage(expr: THIRExpr) -> THIROwnedRecord | None:
    """The storage of its full expression a record rvalue is materialized
    in: a construct's, or the owned result of a call that hands one over.
    None for any other node, or one THIR granted no such storage."""
    if isinstance(expr, (THIRCtorCall, THIRCall, THIRMethodCall)):
        return expr.full_expression_storage
    return None


@dataclass(frozen=True)
class THIRContainerLiteral(THIRExpr):
    """A container-literal local initializer, emitted per the sema-RESOLVED
    container family in `result_type` (the vector-vs-array decision for a list
    literal -- sema's PendingListType resolution -- is already final at lowering).
    The scalar element branches:

    - list / `Array[T, N]` -> `{e1, e2}` (brace-init consumed by the spelled
      decl type); an empty LIST spells the type (`std::vector<T>{}`, the
      T*-assignment-ambiguity guard)
    - dict -> `::tpy::ordered_map<K, V>({{k1, v1}, ...})`; empty -> `()`
    - set -> `::tpy::ordered_set<T>({e1, e2})`; empty -> `()`

    `values` is used only by the dict family (zipped with `elements` as keys).
    Elements are value scalars, str/bytes-slice values (S5/S6: a view-form
    source into an owned element slot arrives wrapped in the view->owned
    `THIRFormConvert` -- `std::string(x)` / `::tpy::Bytes(x)`), enums,
    Optional[scalar] (a None element is the STORAGE-form `std::nullopt`
    literal), value-tuple literals (`THIRTupleLiteral`), nested list literals
    (a nested `THIRContainerLiteral`; a demoted-Array outer adds the extra
    aggregate brace level), and F1 records (ctor rvalues and names; a movable
    name at its last use arrives wrapped in `THIRMove`).

    `make_container` is the non-copyable / last-use-movable
    switch: std::initializer_list elements are const, so a `std::move` in a
    brace-init would silently copy -- the emit uses the reserve+emplace
    helpers instead (`::tpy::make_vector<elem_cpp>(...)` for list, the
    element type spelled via the resolver at lowering;
    `::tpy::make_ordered_map`/`make_ordered_set` for dict/set, spelled from
    result_type like the brace arms). std::array aggregate-init moves fine,
    so the Array family never sets it. The union / protocol element branches
    are gate-excluded. A copying storage lift (a temporary the brace-init
    would copy once more) takes the switch too, where its position allows
    (`_ExprUse.copy_lift_make`).

    `typed_brace_cpp` applies `typed_brace_init` at the positions whose
    consumer cannot list-init from a bare brace: a template that cannot
    deduce it (the dict-comp `insert_or_assign` value slot) and the ctor
    member-init cell, a paren direct-init where the brace would be an
    argument to the field type's own constructors (`xs({1})` into a
    `vector<BigInt>` picks the size constructor). The resolver-rendered
    destination type, prefixed onto the render ONLY when it starts with `{`
    (the make_container / empty-list spellings are already
    self-describing).

    `bare_empty` drops the empty-LIST type spelling: at an immediate
    container-element slot the outer brace supplies the element type, so `{}`
    deduces there and the T*-assignment ambiguity the spelling guards against
    cannot arise. It presumes a BRACE-init parent -- under `make_container`
    each element deduces from its own argument, and lowering rejects an empty
    element there rather than emitting an undeducible `{}`."""
    elements: tuple[THIRExpr, ...]
    values: tuple[THIRExpr, ...] = ()
    make_container: bool = False
    elem_cpp: str | None = None
    typed_brace_cpp: str | None = None
    bare_empty: bool = False

    @property
    def renders_bare_brace(self) -> bool:
        """Whether the literal renders as a bare brace (`{1, 2}`), which
        only an assignment or a declaration of the spelled type deduces:
        a list or `Array` literal with no self-describing spelling."""
        if self.typed_brace_cpp is not None or self.make_container:
            return False
        t = unwrap_qualifiers(self.result_type)
        if is_dict(t) or is_set(t):
            return False
        if not self.elements and is_list(t):
            return self.bare_empty
        return True


@dataclass(frozen=True)
class THIRListRepeat(THIRExpr):
    """`[elems] * count`. Element children lower
    through the container-element wraps with the move SUPPRESSED (one source is
    copied into every slot; a move would use-after-move slots 1..N-1). The emit
    dispatches on `result_type`'s family (like `THIRContainerLiteral`):

    - list (materialized) ->
      `::tpy::from_range<result_cpp>(::tpy::repeat_range<elem_cpp>(count, {elems}))`
    - `Array[T, N]` -> the `({ ... array_from_index ...; })` statement-expression
      (the comprehension array-demotion arm). One element:
      `elem_cpp __rep_N = e0;` + `[&](std::size_t) -> elem_cpp { return __rep_N; }`;
      k>1: `std::array<elem_cpp, k> __rep_N{elems};` +
      `[&](std::size_t __i_N) -> elem_cpp { return __rep_N[__i_N % k]; }`. The
      `__rep_N` index draws the per-function `iter_counter` at EMIT (a
      single draw for the whole shape), so it is NOT baked into the node.

    - lazy `ListRepeatType` -> the bare `repeat_range` (no `from_range` wrap):
      the unmaterialized `[v] * n` binding.

    `count_bigint` appends `.to_fixed_check<int32_t>()` (repeat_range's count is
    int32_t). `count`/`result_cpp` are unused by the Array shape (the size rides
    `array_size_cpp` in the template)."""
    elements: tuple[THIRExpr, ...] = ()
    count: 'THIRExpr | None' = None
    count_bigint: bool = False
    elem_cpp: str = ""
    result_cpp: str = ""
    array_size_cpp: str = ""
    lazy: bool = False


@dataclass(frozen=True)
class THIRTupleLiteral(THIRExpr):
    """A value-tuple literal `(a, b)` at a fully-targeted slot -- the
    all-VALUE-elements path (`has_ref_elements`
    False): the spelled `std::tuple<...>{e1, e2}` render, position-independent
    (return / decl init / call arg). `result_type` is the SLOT TupleType, so
    the spelled type is the target's resolved element list. Elements are
    value scalars
    or owned-str values, lowered per element slot (`_lower_container_elem`:
    target-typed literal retypes -- the BigInt ctor wraps / float32 `f`
    suffix -- and the S1 view->owned `std::string(x)` wrap for view-form str
    sources). Ref/const-ref element captures, borrow element slots
    (pointer-repr Optional / record refs), TypeParamRef elements, and
    target-less positions are gate-excluded.

    The same node builds a tuple a CONVERSION takes element by element
    (`convert`'s tuple arm): each element is the converted read of one
    element of the source. `spelled` is then the slot's declared tuple
    where the slot holds its elements in their borrow form (a result's
    `std::tuple<A*, int32_t>`, `own_return_t<T>` at an `Own[T]` element),
    spelled `to_cpp_return` (const pointees with `spelled_const`); None
    spells the storage `result_type`. `bound` is a source that is no place,
    evaluated once where it is written: the parameter of a captureless
    one-parameter lambda invoked on it binds it
    (`[] TPY_ALWAYS_INLINE_ATTR (auto&& __t) { return <literal>; }(<source>)`), so it lives to
    the end of the full expression, and the elements read that parameter
    (`THIRTempRead` of `BOUND_SOURCE_READ`)."""
    elements: tuple[THIRExpr, ...]
    tuple_layout: THIRTupleLayout | None = field(default=None, kw_only=True)
    spelled: 'TpyType | None' = field(default=None, kw_only=True)
    spelled_const: bool = field(default=False, kw_only=True)
    bound: 'THIRExpr | None' = field(default=None, kw_only=True)

    def with_elements(self, convert: 'Callable[[int, THIRExpr], THIRExpr]'
                      ) -> 'THIRExpr | None':
        return replace(self, elements=tuple(
            convert(i, el) for i, el in enumerate(self.elements)))


@dataclass(frozen=True)
class THIRBorrowTupleLiteral(THIRExpr):
    """A tuple literal at a BORROW-form slot (`std::tuple<..., T*>`) -- the
    ref-element path reduced to its lvalue subset:
    value elements render bare into their value slots, pointer-repr
    lvalue-NAME elements lift `&(name)` (an already-pointer name passes
    bare). `spelled_cpp` is the slot spelling from the slot-info ladder
    (`std::tuple<int32_t, Box*>`), carried whole because the borrow spelling
    is per-element-mode, not derivable from `result_type.to_cpp()`.
    `addr_of[i]` marks the elements the emit wraps `&(...)`. `elem_wraps[i]`
    is the third element treatment: a positional `{0}` render template (the
    generic slot's `::tpy::to_val_or_ptr<val_or_ptr_t<T>>({0})` wrap,
    computed at lowering like THIRCoerce's TEMPLATE shape); empty tuple for
    the borrow-only callers, and exclusive with `addr_of[i]` per element.
    An rvalue element is held in a statement temporary whose address it
    takes (`THIRArgTemp.addr_of`)."""
    spelled_cpp: str
    elements: tuple[THIRExpr, ...]
    addr_of: tuple[bool, ...]
    elem_wraps: tuple[str | None, ...] = ()
    tuple_layout: THIRTupleLayout | None = field(default=None, kw_only=True)
    # The element slot spellings `spelled_cpp` is made of.
    elem_cpps: tuple[str, ...] = field(default=(), kw_only=True)

    def __post_init__(self) -> None:
        assert not any(w is not None and a
                       for w, a in zip(self.elem_wraps, self.addr_of))

    def with_elements(self, convert: 'Callable[[int, THIRExpr], THIRExpr]'
                      ) -> 'THIRExpr | None':
        return replace(self, elements=tuple(
            convert(i, el) for i, el in enumerate(self.elements)))


@dataclass(frozen=True)
class THIRRecordCopy(THIRExpr):
    """An explicit `copy(x)` of an F1 record rendered as the copy-ctor call
    `T(x)`. Reachable today
    only as a pointer-repr tuple-literal ELEMENT (the MIL tuple cell); every
    other admitted `copy()` position unwraps to the bare source instead
    (direct-init / MIL copies implicitly). `cpp_type` is the copied record's
    spelled type (`arg_type.to_cpp()`)."""
    value: THIRExpr
    cpp_type: str


@dataclass(frozen=True)
class THIRArrayComprehension(THIRExpr):
    """A list comprehension sema demoted to `Array[E, N]`: no loop, a
    `::tpy::array_from_index<E, N>` call whose per-index lambda constructs
    each slot.

    `arm` "range" (a filter-less comp over a literal-proven range; the stop
    bound is encoded in N, never rendered):

        ::tpy::array_from_index<E, N>([&](std::size_t __i_N) -> E {
            <counter> var = start + <counter>(__i_N) * (step);
            return <element>; })

    `arm` "source" (a sized Array source borrowed once, then indexed):

        ({ auto[&] __obj_N = <iterable>;
           ::tpy::array_from_index<E, N>([&](std::size_t __i_N) -> E {
               <binding of var | unpack targets off __obj_N[__i_N]>
               return <element>; }); })

    The element flushes its temps inside the lambda, before the `return`."""
    arm: str = ""                         # "range" | "source"
    var: str = ""                         # loop var (source name)
    array_elem_cpp: str = ""              # the array element spelling
    array_size_cpp: str = ""              # the N template arg spelling
    element: 'THIRExpr | None' = None
    # range arm
    counter_cpp: str = ""
    range_start: 'THIRExpr | None' = None  # None for 1-arg range
    range_step: 'THIRExpr | None' = None   # None for 1/2-arg range
    # source arm
    elem_type: 'TpyType | None' = None    # loop-var binding type
    # The variable's clause record; its `loop_binding` is how the per-slot
    # lambda binds it (an owned element is always a copy of the indexed
    # one). None for an unpack head.
    binding: 'BindingRepr | None' = field(
        default=None, kw_only=True, compare=False, repr=False)
    iterable: 'THIRExpr | None' = None
    iterable_lvalue: bool = True
    # An unpack clause's head (a per-target `THIRTupleUnpack`), binding its
    # targets off `var`, which the lambda binds to the indexed element.
    head: 'THIRStmt | None' = None
    # A REFERENCE loop variable of an open `T` element: the borrow form
    # its deduced binding takes its const from (`deduced_borrow_arg`).
    deduced_borrow: str | None = None


@dataclass(frozen=True)
class THIRComprehensionBlock(THIRExpr):
    """A comprehension whose loop is an ordinary statement body -- a GCC
    statement expression around it:

        ({ <container_cpp> __result; <body> std::move(__result); })

    `body` is plain THIR: a THIRForEach / THIRForRange (rendered by the
    statement emitter, which spells the reserve via its `presize`), one
    nested THIRIf per filter -- so a later filter runs only when the earlier
    ones passed -- and a THIRCompInsert leaf. The body flushes its own
    temporaries in a statement region of its own, so a comprehension is a
    flush position for everything inside it wherever it sits (a ctor
    member-init cell included) -- except its first loop's source
    (`source_in_enclosing`), which Python evaluates in the enclosing scope:
    its temps land at the enclosing statement and outlive the block. A
    walrus pre-declaration lands there too: PEP 572 binds the target in the
    enclosing scope.
    An Array-demoted comprehension has no loop: THIRArrayComprehension."""
    kind: str = ""                        # "list" | "set" | "dict"
    container_cpp: str = ""
    body: tuple['THIRStmt', ...] = ()


@dataclass(frozen=True)
class THIRGenExpr(THIRExpr):
    """The CREATION of a generator expression (`x > 0 for x in xs`): a call of
    the frame factory of the generator function sema built for it
    (`frame_factory_cpp`). The body -- the loop, the filters, the yield -- is
    that function's and lowers like any generator body; this node carries only
    what the expression contributes where it is written:

    * the SOURCE (`iterable`), evaluated here. BORROWED (`owned_source` False
      -- an lvalue: a name, a field, a borrow-returning call) it is handed over
      by reference. OWNED (every rvalue: a container literal, a dict view, a
      native combinator, a generator call, an `Own[container]` call, a range)
      it is built IN PLACE inside the frame from a factory
      (`f(std::in_place, [&]() { return <iterable>; }, ...)`), so no source is
      moved on the way in and a source with no move constructor still gets
      there.
      A `range(...)` source is neither: its bounds (`range_args`) go in by
      value and the body loops over a range of them, so the frame walks plain
      counters.
    * the reads of the enclosing names the body captures (`frame_captures`),
      each bound as a reference field.

    A frame is movable until its first pull, like its source -- so an owning
    consumer (another lazy combinator taking the genexpr as its rvalue
    argument) may move it. One source is PINNED (`pinned_source`): a
    combinator owning a record temporary whose `__iter__` returns a separate
    iterator, which no arg temp can lift out of a genexpr's source; its frame
    has no move constructor and is rejected at an owning boundary
    (`genexpr.pinned_into_owning`)."""
    iterable: 'THIRExpr | None' = None
    owned_source: bool = False
    # The frame cannot be moved, not even before the first pull: decided by
    # the source route, consumed by the owning-boundary reject.
    pinned_source: bool = False
    frame_factory_cpp: str = ""
    range_args: tuple = ()
    frame_captures: tuple = ()


# The conversion of a value into the union member sema landed it in, where
# the value's own render is not that alternative's C++ type: a prvalue of
# the member (`static_cast<int64_t>(c)`).
UNION_MEMBER_COERCION = "union_member"
# A subclass object lent as the base member sema landed it in: a reference
# to the object as that base (`static_cast<const Mid&>(leaf)`).
UNION_MEMBER_OBJECT_COERCION = "union_member_object"


@dataclass(frozen=True)
class THIRCoerce(THIRExpr):
    """A sema-inserted coercion made explicit on the IR. Two emit shapes:

    * PASSTHROUGH (`wrap is None`): the literal-into-typed-slot pair
      (`int_literal_to_fixed_int`, `float_literal_to_float`) and the identity
      positions of the str-family cross-type coercions (see lower.py
      `_coerce_disposition`), so the inner expression renders directly in the
      target type.
    * TEMPLATE (`wrap` set): the scalar-cast family (`static_cast<float>({0})`
      and friends), and the overload pin's spelled forms (`optional_engage`,
      a `str_to_strview` view of an evaluated str) -- the coercion rendered
      as a positional `{0}` template computed at lowering, where the target
      type's C++ spelling is at hand.

    A MATERIALIZING position (`std::string(x)`) never reaches this node -- it
    lowers to the view->owned `THIRFormConvert` instead. `form` is the wrapped
    expression's form (a scalar cast changes type, never the value's shape),
    EXCEPT a view-target coerce (`*_to_strview`), whose value is a view into
    the source's buffer whatever the source's form -- it sets BORROW itself."""
    expr: THIRExpr
    coercion_name: str
    wrap: 'str | None' = None
    # The further operands the wrap places at `{1}`, `{2}`, ...: an `Any`
    # box's truth test and integer read of its payload.
    operands: 'tuple[THIRExpr, ...]' = ()
    # A non-union value converted into a union (or into an Optional whose
    # payload is one): the member sema landed it in, read from the
    # receiving boundary's record (`sema.landings`).
    member: 'TpyType | None' = None

    @property
    def uncoerced(self) -> THIRExpr:
        return self.expr.uncoerced

    @property
    def rendered_type(self) -> 'TpyType | None':
        if self.wrap is None:
            return self.expr.rendered_type
        return self.member if self.member is not None else self.result_type

    def into_member(self, member: TpyType,
                    convert: 'Callable[[THIRExpr], THIRExpr]'
                    ) -> 'THIRExpr | None':
        if (self.member is not None
                and unwrap_readonly(self.member) == unwrap_readonly(member)):
            # Landed already in this member (a value reaching two readers of
            # one boundary).
            return self
        target = unwrap_readonly(self.result_type)
        if isinstance(target, OptionalType):
            target = unwrap_readonly(target.inner)
        if not isinstance(target, (UnionType, RecursiveAliasInstanceType)):
            return None
        if self.wrap is not None:
            # Sema's coercion renders into the member already.
            return replace(self, member=member)
        inner = convert(self.expr)
        # A passthrough carries its inner's form.
        return replace(self, expr=inner, member=member, form=inner.form)

    def moved_under_coercions(self) -> THIRExpr:
        return replace(self, expr=self.expr.moved_under_coercions())

    def with_copy_spelled(self, cpp: str) -> THIRExpr:
        return replace(self, expr=self.expr.with_copy_spelled(cpp))

    def _conversion(self) -> str:
        """One classification of the coercion for a loan model: "certified",
        "passthrough", or the reason it is neither. Decided here once, so no
        consumer can read two facts that disagree.

        Certified: a runtime conversion between leaves
        (`typesys.certified_primitive_conversion`) under a declared rule
        whose result is a NEW value -- the target is an inert leaf, which
        holds no borrow, or an owned leaf the `wrap` template builds
        (`::tpy::BigInt({0})`, `{0}.to_fixed_check<..>()`). Passthrough: a
        declared, non-borrow-only rule with no `wrap` that renders a member
        of a view family in place as the family's owned type, itself an owned
        leaf (`scalar_leaves.view_compatible`: a `String`, or a `StrView` at a
        `str` view parameter) -- the source's storage IS the value, lent at a
        borrowing sink and copied at an owning one. A literal source is
        compile-time data, not a conversion; a borrow-only rule renders a view
        whatever its target type says; any other passthrough into an owned
        leaf aliases its source and is no conversion at all."""
        rule = coercion_rule(self.coercion_name)
        target, source = self.result_type, self.expr.result_type
        if (rule is None or rule.borrow_only or isinstance(self.expr, THIRLiteral)
                or isinstance(source, (IntLiteralType, FloatLiteralType))):
            return "unsupported coercion"
        family = view_family_of(target)
        if (self.wrap is None and family is not None and target == family.owned_type
                and is_owned_leaf(target) and view_compatible(family.view_type, source)):
            return "passthrough"
        if not certified_primitive_conversion(source, target):
            return "unsupported coercion"
        if is_inert_leaf(target) or (is_owned_leaf(target) and self.wrap is not None):
            return "certified"
        return "conversion aliases its source"

    @property
    def conversion_refusal(self) -> str | None:
        """Why the coercion is not a certified conversion, None when it is; a
        passthrough is refused here as an alias, since only a consumer that
        asks `owned_passthrough` first may admit it."""
        kind = self._conversion()
        if kind == "certified":
            return None
        return "conversion aliases its source" if kind == "passthrough" else kind

    @property
    def owned_passthrough(self) -> bool:
        """The source read in place as its family's owned type (see `_conversion`)."""
        return self._conversion() == "passthrough"

    @property
    def certified_conversion(self) -> bool:
        return self._conversion() == "certified"


@dataclass(frozen=True)
class THIREnumMember(THIRExpr):
    """Type-level enum member access `E.A` -> `E::A`. `cpp` is the full
    rendered spelling (enum_cpp_name over the current module + the @native
    member rename map), computed at lowering where the module context lives."""
    cpp: str


@dataclass(frozen=True)
class THIRConceptTest(THIRExpr):
    """A compile-time protocol-isinstance condition -- the concept
    constraint an `if constexpr` tests (`::tpy::Sized<T_items>`, the
    Optional[Protocol] `!std::same_as<T_x, std::nullptr_t>` special, or
    either under `(!...)` negation). `cpp` is the full rendered spelling,
    computed at lowering via the codegen concept renderer hook
    (`concept_constraint`)."""
    cpp: str


@dataclass(frozen=True)
class THIRClassConstant(THIRExpr):
    """Class-constant read `C.X` / `c.X` / `mod.C.X` -> the bare qualified
    static (`C::LIMIT`, `::tpyapp::m::Limits::MAX`, `C<int32_t>::X`). `cpp`
    is the full spelling composed at lowering (native rename, generic
    instantiation, cross-module qualification).
    An effectful / runtime-checked INSTANCE
    receiver carries `recv_eval` (the statement-expression wrapper:
    `({ <recv>; C::LIMIT; })`): a `THIRNoneCheck` for the unproven-Optional
    check, rendered as it is, or an effectful receiver with `recv_wrap`
    `static_cast<void>({0})`, the effect discard -- the receiver_eval
    split). `form`
    follows the constant's type like a name read: a `StrView` constant is a
    view (BORROW -- owned-str sinks copy it)."""
    cpp: str
    recv_eval: 'THIRExpr | None' = None
    recv_wrap: 'str | None' = None

    def __post_init__(self) -> None:
        assert (self.recv_wrap is not None
                or self.recv_eval is None
                or isinstance(self.recv_eval, THIRNoneCheck))


@dataclass(frozen=True)
class THIRModuleVar(THIRExpr):
    """Module-variable read `mod.X` / `pkg.sub.X` -> the fixed spelling from
    the source module's registration (`::tpyapp::pkg::state::LIMIT`, a
    native_global's `::engine::score`), composed at lowering from the
    registry's VariableInfo. A dedicated leaf (not a THIRName) so no
    local-name-keyed sink can mistake it for a binding."""
    cpp: str
    global_binding: THIRGlobalBinding | None = None


@dataclass(frozen=True)
class THIREnumWrap(THIRExpr):
    """An enum-value render through a `{0}` wrap computed at lowering:

      * `.value`         -- `static_cast<U>({0})` (U = the underlying type);
      * `.name`          -- `::tpy::EnumUtil<E>::name({0})` (a static-storage
                            `string_view`; BORROW form, so owned-str sinks
                            fire the S1 view->owned copy);
      * IntEnum `-x`     -- `(-static_cast<U>({0}))`;
      * IntEnum truthy   -- `(static_cast<U>({0}) != 0)` (condition / `not`);
      * `E[name]`        -- `::tpy::EnumUtil<E>::from_name({0})` (name-lookup
                            subscript; `{0}` is the str index).

    A PLAIN-enum truthiness test is always true, so its wrap is
    `(static_cast<void>({0}), true)` -- the value is a constant but the
    operand still evaluates. Every arm fills the `{0}` slot, so `operand` is
    never absent."""
    wrap: str
    operand: THIRExpr


@dataclass(frozen=True)
class THIRFieldAccess(THIRExpr):
    """Field read `receiver.field` / `receiver->field`.

    `field_cpp` is the rendered C++ member name (escape + any native rename
    resolved at lowering); `is_arrow` selects `->` over `.` for a pointer/global
    receiver. `form` is the field's value form: `STORAGE` for every member
    with a form axis -- a record, an Optional, a union, a storage tuple -- since
    a member IS the field's own storage (a consumer lifts it to a borrow via
    `THIRFormConvert`, the F1 `optional_to_ptr` read being the first); the
    str/bytes view axis for a view-family member; `VALUE` for a value scalar.

    An unproven `Optional` (or `Ptr`) receiver is a `THIRNoneCheck`
    (`::tpy::none_attr(receiver, "field").field`): the check yields a
    reference, so the access after it is always `.` -- a checked receiver and
    `is_arrow` are mutually exclusive.

    `narrowed_deref` wraps the WHOLE access in `(*...)`: a sema-NARROWED
    `Optional` field read (declared `std::optional<T>` storage, analyzed
    non-Optional) unwraps unconditionally in value positions. Plain-assign
    targets and the `print_optional_val` wrap read the bare storage instead;
    those consumers strip the flag.

    `deref_chain` (>0) inserts N `__deref__()` calls between the receiver and
    the field -- a field access through a USER Deref-style wrapper
    (`r.x` -> `r.__deref__().x`). A
    pointer-local receiver (proven narrowed-Optional / F2-reseated `T*`)
    joins the first hop with `->` via `is_arrow`
    (`r->__deref__().x`), like the method twin."""
    # The step names the pointee's storage, not part of its receiver
    # (`value_category.pointee_step`), decided once from the parse node.
    pointee_step: bool = field(default=False, kw_only=True, compare=False)
    receiver: THIRExpr
    field_cpp: str
    field_identity: THIRFieldIdentity | None = field(default=None, kw_only=True)
    is_arrow: bool = False
    narrowed_deref: bool = False
    deref_chain: int = 0
    # A member of a temporary read as an lvalue (`::tpy::as_lvalue`), so the
    # copy sema declared of it copies rather than moving out of the xvalue.
    as_lvalue: bool = False

    def __post_init__(self) -> None:
        checked = isinstance(self.receiver, THIRNoneCheck)
        # The check yields a reference, read with `.`.
        assert not (checked and self.is_arrow)
        # The user-Deref chain never coexists with the runtime check;
        # `is_arrow` MAY join it (the indirect first hop).
        assert not (self.deref_chain and checked)
        self._restamp_reads()

    @property
    def reads_unwrapped(self) -> bool:
        return self.narrowed_deref

    @property
    def receiver_through_pointer(self) -> bool:
        """Whether emit reaches the member THROUGH the receiver pointer
        (`recv->field`, or the first hop of a user-Deref chain), so a
        receiver that dereferences itself would compose into the ill-formed
        `(*recv)->field`. A checked receiver is exclusive with `is_arrow`."""
        return self.is_arrow


@dataclass(frozen=True)
class THIRSubscript(THIRExpr):
    """Subscript read `receiver[index]`, dispatched at emit on the receiver's
    resolved type family (tuple vs container).

    Tuple -- `std::get<N>(receiver)`. `index` is a `THIRLiteral` holding the element
    offset, already normalized to a non-negative int at lowering (a negative literal
    `t[-1]` folds by the tuple arity). `bounds_safe` is unused (a validated const offset
    is trivially in-bounds). `form` records the element's shape -- `VALUE` for a
    value-scalar element, `BORROW` for a
    plain-record element (a `T*`/`T&` consumed by one member access, whose `->` vs `.`
    the field access decides) or an `Optional` element off a borrow tuple param (a
    nullable `T*`), and `STORAGE` for an `Optional` element off a storage-tuple alias
    (a `std::optional<T>` lifted to a borrow via `THIRFormConvert`/`optional_to_ptr`
    at the consuming `THIRNoneCheck`).

    Container (list / dict), str-family (`s[i]` -> char), or bytes-family
    (`b[i]` -> uint8) -- a runtime
    index/key lookup, `form` VALUE (a value-scalar / char element), BORROW
    for a record element (the `T&` the dunder yields), STORAGE for an
    Optional / union / storage-tuple element (the element slot's own
    storage). A str element/value read (`xs[i]` on `list[str]`, `d[k]` on a str-valued dict,
    S5) carries its resolved shape instead: BORROW when the read's view var
    resolved `StrView` (drives the S1 owned-sink `std::string(x)` copy),
    STORAGE when it resolved owned (bare -- the `const std::string&` element
    copies implicitly at owned sinks). `index` is
    the lowered index expression. The read renders the stamped variant's
    binding (`bound_getitem`: `::tpy::__getitem__(receiver, index)`,
    `::tpy::bytes_getitem(...)`, a template or a member call), or, when
    sema's value-range analysis proved the index in range (`bounds_safe`),
    the unchecked twin its element-access contract names
    (`unchecked_getitem`: `receiver[static_cast<std::size_t>(index)]`).
    The index is a value
    scalar (a runtime-BigInt one arrives pre-wrapped in its
    `.to_fixed_check<int32_t>()` THIRCoerce from lowering) or, for an
    owned-str-keyed dict, a
    str-slice expr rendered bare in the key slot (the static-storage literal
    pin fires only for view-typed keys, which the gate excludes)."""
    # As `THIRFieldAccess.pointee_step`.
    pointee_step: bool = field(default=False, kw_only=True, compare=False)
    receiver: THIRExpr
    index: THIRExpr
    tuple_index: int | None = field(default=None, kw_only=True)
    bounds_safe: bool = False
    # A GENERIC tuple element read (`p[0]` on `tuple[T, T]`): the val_or_ptr
    # slot reads through `::tpy::tuple_elem_ref(std::get<N>(p))` (deref at
    # instantiation for non-value T) -- the TypeParamRef arm.
    elem_ref: bool = False
    # A user-record `__getitem__` subscript -> the record's generated C++
    # `operator[]`, spelled bare `receiver[index]` over the plainly-rendered
    # index (no size_t cast -- the operator takes the user's declared key type,
    # like the concrete-user-record / fi-fallback arms).
    record_getitem: bool = False
    # Every other container read: the binding of the `__getitem__` variant
    # sema stamped (`TpySubscript.dunder`), rendered over the receiver and
    # the key (`l[k]` -> `l.at(k)`, `::tpy::__getitem__(xs, i)`). A
    # protocol receiver, which stamps no variant, carries its dunder
    # fallback's. None on a store target, which renders its setter.
    bound_getitem: THIRBoundCall | None = None
    # The variant declares the element-access contract
    # (`FunctionInfo.element_access`): the read names the element slot, a
    # place, rather than calling class code.
    element_access: bool = False
    # The unchecked twin that contract names: rendered instead of
    # `bound_getitem` when `bounds_safe` proves the index in range.
    unchecked_getitem: THIRBoundCall | None = None
    # A borrow-form tuple's pointer-repr element consumed as its REFERENT
    # (`std::get<N>` yields the element `T*`; a `T&` alias bind needs
    # `(*std::get<N>(t))`) -- the deref twin of THIRName's flag.
    deref: bool = False
    # The receiver tuple holds this element as a pointer (`std::get<N>`
    # yields `T*`): decided from the receiver's element layout where the
    # read is built. A BORROW-form record element of a tuple holding it by
    # value yields `T&` and is no pointer.
    elem_pointer: bool = False
    # An iterator step's lent element read as its object: the step holds it
    # as a pointer, a reference or a `val_or_ref<T>`, which
    # `unwrap_ref(tuple_elem_ref(...))` reads alike.
    step_elem: bool = False

    @property
    def reads_raw_pointer(self) -> bool:
        return (self.tuple_index is not None and self.elem_pointer
                and not self.deref)

    def pointee_read(self) -> 'THIRExpr | None':
        return replace(self, deref=True) if self.reads_raw_pointer else None

    @property
    def leaves_function(self) -> bool:
        return any(b is not None and b.leaves_function
                   for b in (self.bound_getitem, self.unchecked_getitem))

    def __post_init__(self) -> None:
        self._restamp_reads()

    @property
    def certified_op(self) -> bool:
        """Whether the read is a certified primitive element read of an owned
        leaf (`typesys.certified_primitive_subscript`): no tuple projection,
        record dunder, Optional unwrap or generic element reference."""
        return (self.tuple_index is None and not self.record_getitem
                and self.element_access and not self.elem_ref
                and not self.deref
                and certified_primitive_subscript(self.receiver.result_type, self.index.result_type,
                                                  self.result_type))


@dataclass(frozen=True)
class THIRNoneCheck(THIRExpr):
    """The one runtime None check: `value` -- a receiver, an operand or a
    callee sema could not prove non-None -- yields its referent, or raises
    CPython's exception for the operation `use` names (sema's `NoneUse`,
    decided where it warns *Potential None access*):
    `::tpy::none_attr(p, "x")`, `::tpy::none_item(xs)`,
    `::tpy::none_operand(n, "+", "int")` / `("int", "+", n)` / `("-", n)`,
    `::tpy::none_call(h.cb)`.

    `value` is the raw Optional -- a nullable `T*` or a whole
    `std::optional<T>` (either picks its runtime overload), never an
    already-dereffed read. `result_type` is the PEELED type (qualifiers
    kept), so every consumer sees the value, not the Optional; a CALL
    check's result is the callee's proxy, called by the enclosing
    `THIRCall`."""
    value: THIRExpr
    use: NoneUse


@dataclass(frozen=True)
class THIRStrSlice(THIRExpr):
    """A str/bytes slice off a str/bytes-family receiver, emitted via the
    sema-resolved slice `__getitem__`'s `@cpp_template` expanded over the
    receiver and the slice argument (the slice arm;
    the template carried on the node makes the emit family-neutral -- bytes
    carries `::tpy::bytes_slice` / `::tpy::bytes_stepped_slice`). Three index
    shapes:

      * non-stepped `s[a:b]` -- `::tpy::str_slice({self}, {0})` over a
        `::tpy::BasicSlice{lo, hi}` initializer; a `std::string_view` /
        `::tpy::BytesView` VIEW result (`form` BORROW).
      * stepped `s[a:b:c]` (`stepped`) -- `::tpy::str_stepped_slice` over a
        `::tpy::Slice{lo, hi, step}` initializer; the family's OWNED type
        (`std::string` / `std::vector<uint8_t>`, `form` STORAGE), landing
        bare in every owned sink.
      * slice-typed variable index `s[sl]` (`index`) -- the index expression
        rendered bare into the template (`::tpy::str_slice(s, sl)`); the
        view/owned result follows the resolved overload (basic_slice -> view,
        slice -> owned).

    The receiver is a str/bytes name, a str/bytes-family field off an
    F1-record receiver, or an eligible owned/view-returning call (all render
    bare into `{self}`). An absent bound renders `std::nullopt`.
    A VIEW result is consumed at view sinks or
    materialized at an owned sink by the view->owned `THIRFormConvert` keyed
    on the BORROW form -- str: a sema `strview_to_str` TpyCoerce (decl init /
    return) lowered via `_coerce_disposition` to `std::string(...)`; bytes: a
    coerce-less owned decl init wrapped `::tpy::Bytes(...)` at lowering
    (an owned bytes RETURN arrives as the gate-rejected `bytesview_to_bytes`
    coerce, which is not lowered yet). Bounds are
    eligible fixed-int value exprs rendered bare (a BigInt bound's
    `.to_fixed_check` narrow is gate-excluded)."""
    receiver: THIRExpr
    cpp_template: str
    lower: THIRExpr | None = None
    upper: THIRExpr | None = None
    step: THIRExpr | None = None
    stepped: bool = False
    index: THIRExpr | None = None
    @property
    def leaves_function(self) -> bool:
        return template_leaves_function(self.cpp_template)


@dataclass(frozen=True)
class THIRIsinstance(THIRExpr):
    """`isinstance(v, A)` / `isinstance(v, (A, B))` over a routed union
    value -> `std::holds_alternative<M>(v)`, or `::tpy::holds_any<M...>(v)`
    for the multi-member form, over value or pointer variants (F4 U3). `member_cpps` are the final
    template args (the `*` suffix and `const` prefix already applied for
    pointer variants at lowering, like VariantAccess._type_arg);
    `subject` is the tested value -- a name read with the narrowed alias
    deliberately skipped, or any other subject's operand, read once (a
    tuple's members fold in `::tpy::holds_any<A, B>(v)`);
    `wrapper` reaches a recursive-alias wrapper's variant (`.value`)."""
    subject: THIRExpr
    member_cpps: tuple[str, ...]
    wrapper: bool = False
    union_test: THIRUnionTest | None = field(default=None, kw_only=True)
    # The member's alternative index, for a union whose members share a C++
    # type (`UnionType.shares_alternative`): told apart by index alone.
    alt_index: int | None = field(default=None, kw_only=True)


@dataclass(frozen=True)
class THIRDynCast(THIRExpr):
    """The pointer a polymorphic isinstance narrows its subject to:
    `cpp_template` is the cast composed at lowering by the shared
    `narrow_cast_rhs` chokepoint over `{0}`, which renders the `subject`
    (`&`-taken when `address_of`: the subject reads as the object, not as
    a pointer to it)."""
    subject: THIRExpr
    cpp_template: str
    address_of: bool = False


@dataclass(frozen=True)
class THIRDynIsinstanceMulti(THIRExpr):
    """The no-alias form of a polymorphic isinstance --
    `isinstance(v, (A, B))` -> `::tpy::isinstance_any_of<const A, const B>(v)`,
    one member or several: the `subject` is read once, inside the test's
    full expression, as the object or a pointer to it; `member_cpps` are
    the casts' targets (`narrow_cast_member`). No extraction alias exists
    (the branch fact is the checked union)."""
    subject: THIRExpr
    member_cpps: tuple[str, ...]


@dataclass(frozen=True)
class THIRAnyIsinstance(THIRExpr):
    """`isinstance(v, A)` / `isinstance(v, (A, B))` over an Any-typed subject
    (D15) -> the typeid check, reading `v` once:

        (v.value.type() == typeid(T))
        ::tpy::any_isinstance<A, B>(v)

    -- the isinstance Any branch. `subject` is the tested value, as the
    variant sibling `THIRIsinstance`'s."""
    subject: THIRExpr
    member_cpps: tuple[str, ...]


@dataclass(frozen=True)
class THIRDynIsinstance(THIRExpr):
    """Polymorphic isinstance over a @dynamic-dispatch subject (a dyn-protocol
    ref or polymorphic base class) -> the C++17 if-init render, emitted
    whole inside the if-condition parens:

        [const ]Sub* __p_ptr = <narrow_cast_rhs>; (__p_ptr != nullptr)

    `decl_cpp` is the cast pointer's declared type, `cast` its initializer
    (a `THIRDynCast`, or one sequenced after the walrus it tests, a
    `THIRHold`);
    `ptr_local` is the pre-bound cast pointer every branch read of the
    subject renders through (`(*__p_ptr)` via THIRName.cpp)."""
    decl_cpp: str
    ptr_local: str
    cast: THIRExpr


@dataclass(frozen=True)
class THIRNarrowedRead(THIRExpr):
    """A condition-position read of an isinstance-narrowed subject (F4 U4
    compound conditions): no extraction alias exists yet, so the read renders
    as the bare get -- `(*std::get<A*>(v))` (a member the subject holds by
    pointer, `member_pointer`; parenthesized for member access) /
    `std::get<T>(v)` (a member held by value). The expression sibling of
    `THIRNarrowAlias` (same structural fields); only ever produced inside a
    compound narrowing condition, after its isinstance leaf."""
    variant_cpp: str
    member_cpp: str
    member_pointer: bool
    union_extraction: THIRUnionExtraction | None = field(default=None, kw_only=True)
    # Read by alternative index (`THIRIsinstance.alt_index`).
    alt_index: int | None = field(default=None, kw_only=True)


def open_local_last_cpp(t_cpp: str, value_cpp: str) -> str:
    """An open-result pointer local's last-use read: at a value storage
    type its pointee is the local's own slot, which the sink takes over."""
    return f"::tpy::open_local_last<{t_cpp}>({value_cpp})"


class OpenTSink(Enum):
    """Which `T` storage an open-`T` parameter-form value is converted for
    (`THIRFormConvert` over an open `T`): a store builds `T`
    (`param_to_storage`), a return keeps a reference instantiation's
    borrow (`param_to_return`), an assignment into existing `T` storage
    hands over what the storage assigns from (`param_to_assign`)."""
    STORAGE = auto()
    RETURN = auto()
    ASSIGN = auto()
    # An argument at an open-`T` parameter of a callee at the same
    # instantiation: borrowed at `T = P`, owned at `T = Own[P]`.
    PASS = auto()
    # A fresh value (no borrow) at an open `T` result: `val_or_ref_t<T>`
    # is a reference at a reference instantiation, which would bind the
    # temporary, so that instantiation is ill-formed; the value is the
    # prvalue as it is.
    FRESH_RETURN = auto()

    @staticmethod
    def fresh_return_check(t_cpp: str) -> str:
        """The FRESH_RETURN instantiation check over the open `T` `t_cpp`,
        ill-formed where the result is a reference."""
        return f"::tpy::fresh_return<{t_cpp}>()"

    def render(self, t_cpp: str, value_cpp: str, last: bool = False,
               slot_last: bool = False, handoff: bool = False) -> str:
        """The runtime conversion of `value_cpp` for this sink; `last`: the
        read is the parameter's last use, which an `Own[X]` instantiation
        hands over instead of copying; `slot_last`: the read is an
        open-result pointer local's last use, whose pointee at a value
        storage type is the local's own slot (`open_local_last`), which
        every sink takes over; `handoff`: the compiler hands the parameter
        on where nothing reads it again (a frame constructor, a forwarder,
        a reassigned parameter's prologue, a direct `return x;`), which
        moves wherever the slot holds a value (`param_handoff`)."""
        if self is OpenTSink.FRESH_RETURN:
            # A `return` emits the check as its own statement; any other
            # host keeps a prvalue operand a prvalue through the comma.
            return f"({self.fresh_return_check(t_cpp)}, {value_cpp})"
        if handoff:
            moved = value_cpp
            if slot_last:
                # An open-result local dead after the read: its own slot
                # moves where it holds a value, as the twin's `return acc;`.
                moved = f"::tpy::open_local_handoff<{t_cpp}>({moved})"
            if last or not slot_last:
                moved = f"::tpy::param_handoff<{t_cpp}>({moved})"
            if self is OpenTSink.PASS:
                return moved
            assert self in (OpenTSink.STORAGE, OpenTSink.RETURN), self
            helper = ("param_to_storage" if self is OpenTSink.STORAGE
                      else "param_to_return")
            return f"::tpy::{helper}<{t_cpp}>({moved})"
        if slot_last:
            value_cpp = open_local_last_cpp(t_cpp, value_cpp)
        helper = ({OpenTSink.STORAGE: "param_consume",
                   OpenTSink.RETURN: "param_to_return_last",
                   OpenTSink.ASSIGN: "param_consume",
                   OpenTSink.PASS: "param_pass_last"}
                  if last else
                  {OpenTSink.STORAGE: "param_to_storage",
                   OpenTSink.RETURN: "param_to_return",
                   OpenTSink.ASSIGN: "param_to_assign",
                   OpenTSink.PASS: "param_pass"})[self]
        return f"::tpy::{helper}<{t_cpp}>({value_cpp})"


@dataclass(frozen=True)
class THIRFormConvert(THIRExpr):
    """An explicit borrow<->storage form conversion (IR_DESIGN "THIRFormConvert").

    Preserves the type FAMILY and changes `form` (vs `THIRCoerce`, an emit
    passthrough that changes only the type). Within a view family the
    view->owned copy may also respell the type (`StrView` -> `str`/`String`,
    the materializing str-family coercions): the respelling IS the form change
    materialized in the type system, carried on `result_type`, and the
    `std::string(x)` emit stays one chokepoint. F1 covers the Optional
    storage->borrow read (`::tpy::optional_to_ptr`).

    `materialize` tags the "copy a VIEW into an owning buffer" meaning where
    lowering DECIDES it. For every type but `bytearray` the runtime helper is
    a pure function of (family(result_type), value.form -> form, is_const,
    move), and `None` keeps that derivation. `bytearray` breaks it -- the one
    owned member of a view family that is a REFERENCE type, so a borrow-form
    `bytes` value is a span while a borrow-form `bytearray` value is an
    object reference; the same (family, BORROW->STORAGE) pair thus has two
    correct renders (`::tpy::Bytes(view)` vs move/copy the object) and
    a bytearray-result STORAGE convert MUST carry an explicit True/False
    (validate.py enforces it).

    An OPEN-`T` result type is the third shape: the value arrives in the
    instantiation's PARAMETER form (`param_val_or_ref_t<T>`, a view for `str`
    and `bytes`) and the sink spells `T` storage, so the construction is
    explicit -- `::tpy::param_to_storage<T>` -- keyed on `T` alone.
    `open_t_sink` picks the return sink's sibling
    (`::tpy::param_to_return<T>`), which must NOT copy at a reference-typed
    instantiation: there `val_or_ref_t<T>` is `T&` and an owned temporary
    would dangle; or the assignment's (`::tpy::param_to_assign<T>`), which
    builds nothing where the storage assigns from the parameter form.

    A tuple never takes this node: a tuple converts element by element
    (`THIRTupleLiteral` over its element reads, `convert.per_element`)."""
    value: THIRExpr
    is_const: bool = False
    move: bool = False
    materialize: 'bool | None' = None
    open_t_sink: OpenTSink = OpenTSink.STORAGE
    # The read is a bare open-`T` parameter's last use (sema's
    # `is_last_use`): an `Own[X]` instantiation hands the value over.
    open_t_last: bool = False
    # The read is an open-result pointer local's last use
    # (`Source.slot_last`, `OpenTSink.render`).
    open_slot_last: bool = False
    # The read is a parameter the C++ hands on directly (a direct
    # `return x;`, which the twin moves implicitly): `OpenTSink.render`'s
    # `handoff`.
    open_t_handoff: bool = False
    # An open-`T` BORROW into a slot that spells it through its trait (a
    # tuple element's `val_or_ptr_t<T>`): the instantiation decides the
    # address-of or the value (`::tpy::to_val_or_ptr`). None: the bare
    # address-of of a reference read.
    trait: 'TraitAbi | None' = None
    # A STORAGE construction of the record `result_type` from an object of
    # a subclass: it takes the base part -- copied (`static_cast<const
    # B&>(x)`), or with `move` moved out of an rvalue (`static_cast<B&&>(..)`)
    # -- since building the base from the subclass itself picks a user
    # constructor taking the subclass over the copy or the move.
    base_copy: bool = False
    # A BORROW into a generic `T | None` parameter's trait form (`trait`
    # OPT_VAL_OR_PTR) of an Optional the call holds for it
    # (`::tpy::opt_from_fresh`): the instantiation points into it or takes
    # its value, as a fresh trait local's first binding does.
    from_fresh: bool = False

    def __post_init__(self) -> None:
        if isinstance(unwrap_qualifiers(self.result_type), TupleType):
            raise ValueError("a tuple converts element by element, never "
                             "through a form conversion")


class UnionStep(Enum):
    """What one alternative of a union becomes at the target holder of a
    `THIRUnionConvert`, decided by the pair of member forms at the two
    holders (`member_is_pointer`)."""
    # A monostate, or a pointer handed on (gaining const on its pointee).
    PASS = "pass"
    # The address of the stored alternative (storage -> borrow).
    REF = "ref"
    # A copy of the pointee (borrow -> storage).
    DEREF = "deref"
    # The pointee moved out (borrow -> storage of pointees the source owns
    # and gives up).
    TAKE = "take"

    @staticmethod
    def between(from_ptr: bool, to_ptr: bool) -> 'tuple[UnionStep, ...]':
        """The steps an alternative held by pointer (`from_ptr`) or by
        value at the source may take to its form at the target (`to_ptr`):
        the copying one first; none where the form does not change."""
        return _UNION_STEPS_BETWEEN[from_ptr, to_ptr]

    @staticmethod
    def for_member(m: TpyType, source: UnionType, target: UnionType, *,
                   source_borrow: bool, target_borrow: bool
                   ) -> 'tuple[UnionStep, ...]':
        """The steps member `m` may take from its form at the `source`
        holder to its form at `target` (`between`); a monostate passes,
        whatever the forms."""
        if is_void_like_type(m):
            return (UnionStep.PASS,)
        return UnionStep.between(source.member_is_pointer(source_borrow, m),
                                 target.member_is_pointer(target_borrow, m))


_UNION_STEPS_BETWEEN: dict[tuple[bool, bool], tuple[UnionStep, ...]] = {
    (True, True): (UnionStep.PASS,),
    (False, True): (UnionStep.REF,),
    (True, False): (UnionStep.DEREF, UnionStep.TAKE),
    (False, False): (),
}


@dataclass(frozen=True)
class THIRUnionSlotLift:
    """The borrow a pointer-variant local takes of its `__slot_N` storage:
    `THIRUnionConvert`'s target and steps, carried on the statement that
    declares or reseats the slot, whose operand has no THIR expression.
    `is_const`: the local is the read borrow."""
    target: TpyType
    steps: tuple[UnionStep, ...]
    is_const: bool = False


@dataclass(frozen=True)
class THIRUnionConvert(THIRExpr):
    """A union converted to another form of itself -- storage <-> borrow,
    mutable -> const borrow -- alternative by alternative, by INDEX: one
    `UnionStep` per member of `holder`, the source's declared union (the
    one its C++ spells: a narrowed read keeps its storage's alternatives),
    in its `union_members` order. `source_form` is the form the source
    holds the union in (BORROW: the pointer variant; STORAGE: the union's
    own). The target is `result_type` at `form` (BORROW spells the pointer
    variant, `is_const` its const-pointee spelling; STORAGE the union's
    own). Built only by `convert._union_plan`, which decides all three;
    renders `::tpy::union_convert<Target, Plan>(value)`."""
    value: THIRExpr
    steps: tuple[UnionStep, ...]
    holder: UnionType
    source_form: Form
    is_const: bool = False

    @property
    def borrows(self) -> bool:
        """The result points into the source's own storage (a `REF`
        step): the source must outlive it."""
        return UnionStep.REF in self.steps

    @property
    def move(self) -> bool:
        """The conversion moves the source's pointees out (a `TAKE`)."""
        return UnionStep.TAKE in self.steps

    @property
    def copies(self) -> bool:
        """The conversion copies the source's pointees (a `DEREF`)."""
        return UnionStep.DEREF in self.steps


# A form conversion wraps one value (`.value`) and carries `move` / `form`:
# the nodes a reader peeling "the value a conversion converts" lists.
FORM_CONVERSIONS = (THIRFormConvert, THIRUnionConvert)


# --- Statements ---


class THIRStoragePlacement(Enum):
    SCOPE = auto()
    BODY = auto()


@dataclass(frozen=True)
class THIRWrapperDefault:
    alternative: int
    value: bool | int | float | str | None  # the first member's `TypeDef.zero_value`


def binding_cpp_name(name: str, rec: 'BindingRepr | None') -> str:
    """The C++ name of binding `name` for a node that carries its record
    instead of a `THIRName` (`THIRName.spell`): the record's spelling only
    when the record is that name's."""
    return THIRName.spell(name, rec.cpp_name if rec is not None
                          and rec.name == name else None)


class HoistDecl(NamedTuple):
    """A hoisted predeclaration line `cpp_type name<init>;`. `init` is the
    placeholder suffix (`typesys.placeholder_suffix`), empty for a bare
    `T x;`."""
    name: str
    cpp_type: str
    init: str = ""
    # The binding table's record of the hoisted name (a hoist the record
    # declares; None for a predecl built by hand).
    binding: 'BindingRepr | None' = None

    @property
    def cpp_name(self) -> str:
        """The declared C++ name."""
        return binding_cpp_name(self.name, self.binding)


@dataclass(frozen=True)
class THIRHoistedBinding:
    """An emitted predeclaration does not make the source binding available."""
    name: str
    type: TpyType
    borrowed_record: THIRBorrowedRecord | None = None
    optional_layout: THIROptionalLayout | None = None
    tuple_layout: THIRTupleLayout | None = None
    union_layout: THIRUnionLayout | None = None
    physical_default: THIRWrapperDefault | None = None
    placement: THIRStoragePlacement = THIRStoragePlacement.SCOPE
    initially_assigned: bool = False
    optional_record_storage: THIRBorrowedRecord | None = None


@dataclass(frozen=True)
class THIRVarDecl(THIRStmt):
    """Local declaration with initializer (`name: T = init`).

    `cpp_type` is the rendered C++ declaration type for non-value locals (where
    `resolved_type.to_cpp()` is insufficient -- e.g. the inner type of a
    pointer-local Optional); None for the value-scalar slice (emit defaults to
    `resolved_type.to_cpp()`). `form` is the coarse semantic form of the local --
    `BORROW` for the F1 `T&` alias / `T*` optional-read locals -- and drives the
    insertion rule. `cpp_local_representation` is the `LocalCppForm` analog
    carried verbatim: non-semantic COMPATIBILITY metadata that selects the exact
    C++ slot shape (REF_ALIAS `T&` vs OPTIONAL_TO_PTR `T*`); no other node
    may depend on it."""
    binding: 'BindingRepr | None' = field(
        default=None, kw_only=True, compare=False, repr=False)
    name: str
    optional_layout: THIROptionalLayout | None = field(default=None, kw_only=True)
    union_layout: THIRUnionLayout | None = field(default=None, kw_only=True)
    union_literal: THIRUnionLiteral | None = field(default=None, kw_only=True)
    resolved_type: TpyType
    alias_binding: THIRAliasBinding | None = field(default=None, kw_only=True)
    storage_borrow: THIRBorrowedRecord | None = field(default=None, kw_only=True)
    owned_storage: THIRBorrowedRecord | None = field(default=None, kw_only=True)
    storage_placement: THIRStoragePlacement | None = field(default=None, kw_only=True)
    tuple_layout: THIRTupleLayout | None = field(default=None, kw_only=True)
    tuple_storage_alias: THIRTupleStorageAlias | None = field(default=None, kw_only=True)
    init: THIRExpr | None = None
    cpp_type: str | None = None
    form: Form = Form.VALUE
    is_const: bool = False
    cpp_local_representation: 'LocalBinding | None' = None
    # Without `init`: the declarator suffix of a slot declared before its
    # first value (`storage_write.placeholder`).
    placeholder: str = ""
    # A nullable borrow-tuple decl (`t: tuple[..] | None = make_pair(..)`)
    # bound from an owning call: the storage spelling of the function-local
    # `std::optional<...>` slot the rvalue emplaces into, which the decl
    # aliases through `btuple_lent`. The statement twin of
    # THIRWalrus.slot_cpp.
    btuple_slot_cpp: str | None = None
    # With `btuple_slot_cpp`: cpp_type is the optional spelling, the init
    # emplaces into the slot and the decl takes the slot's payload lent
    # (`std::optional<B>{B{..}}`).
    btuple_lent: 'THIRLent | None' = None
    # The borrow-tuple slot this decl fills (`btuple_slot_cpp`), which its
    # owning-call reseats refill (see THIRAssign.own_slot).
    own_slot: THIRRebindSlot | None = field(
        default=None, kw_only=True, compare=False, repr=False)
    # A deduced (`auto`) borrow of an open `T` element: `T`'s borrow form,
    # which the declaration takes its const from
    # (`borrow_like_cpp`, `deduced_borrow_arg`).
    deduced_borrow: str | None = field(default=None, kw_only=True)

    @property
    def bound_name(self) -> str:
        return self.name

    @property
    def binding_slot_cpp(self) -> 'str | None':
        """What the binding's one owning-call slot holds, which this decl
        fills first (see THIRWalrus.slot_cpp), else None."""
        return self.btuple_slot_cpp


class PtrSlotKind(Enum):
    """Source shape of a pointer-repr local's slot-hoist declaration/reseat.

      * `OPT_NONE`     -- `x: T | None = None` -> `T* x = nullptr;`.
      * `OPT_RVALUE`   -- `x: T | None = T(...)` -> a direct `T __slot_N` init
                          slot + `T* x = &__slot_N;`. Rvalue reseats ride
                          THIRAssign's storage verdict (`rebind_storage`).
      * `UNION_RVALUE` -- `v: A | B = A(...)` -> value-variant `__slot_N` +
                          `union_convert<.., ref_all>(__slot_N)`.
      * `UNION_ADDR`   -- `v: A | B = name` (concrete-member lvalue) ->
                          `variant<A*, B*> v{&(name)};`.
      * `DYN_PROTOCOL` -- `p: P = Concrete(...)` for a @dynamic protocol P ->
                          a concrete/adapter `__slot_N{init}` + a protocol
                          `Base* p = &__slot_N;` (the direct/adapter
                          arm).
                          `cpp_type` is the SLOT spelling (concrete, or the
                          `Adapter<Base, Concrete>` for a structural conformer);
                          `base_cpp` is the protocol base pointer spelling.
    """
    OPT_NONE = auto()
    OPT_RVALUE = auto()
    UNION_RVALUE = auto()
    UNION_ADDR = auto()
    DYN_PROTOCOL = auto()
    # Escape-hoist PLAIN-record pointer-locals (the classifier's OTHER, the
    # pointer path's rvalue branches):
    #   * `RECORD_RVALUE` -- a name-reassigned (not rvalue-reassigned) local
    #     with a record-rvalue init: `T __slot_N = init;\nT* x = &__slot_N;`
    #     (the REBIND_SLOT render minus the rebind slot -- reseats copy
    #     pointers, never rvalues).
    #   * `RECORD_HOISTED` -- a HOISTED local's decl inside a loop/branch:
    #     the `std::optional<T> __slot_N;` pre-decl rides the function-top
    #     hoist lines and the decl re-emplaces per execution
    #     (`T* x = &*::tpy::slot_write(__slot_N, init);`).
    RECORD_RVALUE = auto()
    RECORD_HOISTED = auto()
    # `p: Optional[P] = Conformer(...)` for a @dynamic P: the slot types at
    # the rvalue's class (`val_cpp` -- inheriting conformer, implicit
    # upcast) or `auto` (structural conformer, monomorphized: the pointer
    # deduces the concrete class and calls dispatch statically); the
    # pointer line is `auto* p = &__slot_N;` either way.
    OPT_PROTO_RVALUE = auto()
    # `p2: P = p1` / `p2 = p1` where p1 is already an erased protocol pointer:
    # copy the alias, no slot -- `Base* p2 = &(*p1);` (decl) / `p2 = &(*p1);`
    # (reseat). `base_cpp` carries the protocol base; `init`/`value` is the
    # deref'd source.
    DYN_PROTOCOL_ERASED = auto()
    # `s = make_some()` where the callee returns an Own-declared storage
    # optional: materialize the whole `std::optional<T>` in a slot and lift
    # the pointer binding (`std::optional<T> __slot_N = make_some();`
    # `T* s = ::tpy::optional_to_ptr(__slot_N);` -- the is_opt_field
    # slot machinery). `cpp_type` carries the pointee spelling.
    OPT_STORAGE_CALL = auto()
    # Resumable frame body: an rvalue reseat of a pointer-form frame local
    # materializes in its prescanned FRAME-FIELD slot (one per write site,
    # `_prescan_resumable_ptr_slots`; an inline/case-block slot would die at
    # the next suspension) -- `saved = &*(__ptr_slot_fN = Point(9));`.
    # `val_cpp` carries the field name.
    FRAME_RVALUE = auto()
    # Address-of an lvalue, in BOTH directions of the decl/reseat pair:
    #   * as a RESEAT -- `items = base;` -> `items = &(base);`
    #     (the address-of catch-all);
    #   * as a DECL -- a reassigned container-ELEMENT borrow local, `p =
    #     ps[0]` -> `P* p = &(::tpy::__getitem__(ps, 0));`. The decl draws a
    #     rebind slot when a later RVALUE reseat needs one, so unlike the
    #     reseat flavor it CAN call `next_slot()`.
    # A THIRFormConvert cannot carry either: a non-value name / element READ
    # is already BORROW form, so the convert would be the no-op node the
    # validator rejects; the `&(...)` lives in this kind's emit instead
    # (the UNION_ADDR precedent).
    PTR_ADDR = auto()
    # Module-init initializing write of a NON-VALUE global (`items:
    # list[int32] = [...]` at top level). The name is already declared at
    # namespace scope (`std::vector<int32_t>* items{};`), so only the slot
    # carries a type: `static T __global_slot_N = init;` + `items =
    # &__global_slot_N;` -- the "first rvalue assignment (e.g. global
    # init)" branch, whose `static` and slot prefix both come from the
    # global scope.
    GLOBAL_RVALUE = auto()
    # The three module-init sibling writes of a NON-VALUE global, all
    # pointer-local rebind branches at global scope: a later rvalue
    # write reusing the slot GLOBAL_RVALUE allocated
    # (`g = &(__global_slot_N = init);`), a `None` source (`g = nullptr;`),
    # and a pointer-slot-global source, which is already a `T*` and copies
    # bare (`g = other;`).
    GLOBAL_REBIND = auto()
    GLOBAL_NULL = auto()
    GLOBAL_PTR_COPY = auto()
    # The HOISTED flavor of GLOBAL_RVALUE: `check_escape` hoisted this
    # global, so its slot must stay re-assignable -- a function-top
    # `static std::optional<T> __global_slot_N;` the write lifts through
    # (`g = &*(__global_slot_N = init);`). `val_cpp` carries the pointee T.
    GLOBAL_HOIST_RVALUE = auto()


# The reseat kinds whose emitter drains pending temps before the write, so
# a temp-bearing value is legal there (the validator's flushable-position
# fact). The bare-name kinds (DYN_PROTOCOL_ERASED, GLOBAL_PTR_COPY)
# and the valueless ones stay out; a new kind is classified here, next to
# its declaration.
FLUSHING_REBIND_KINDS = frozenset({
    PtrSlotKind.PTR_ADDR,
    PtrSlotKind.FRAME_RVALUE,
    PtrSlotKind.DYN_PROTOCOL, PtrSlotKind.GLOBAL_HOIST_RVALUE,
    PtrSlotKind.GLOBAL_REBIND,
})

@dataclass(frozen=True)
class THIRPtrLocalDecl(THIRStmt):
    """First declaration of a pointer-repr local backed by the `__slot_N`
    hoist machinery (the slot-hoist family): a pointer-repr `Optional[T]`
    local (`T* x` over a hoisted storage slot) or a pointer-variant union
    local (`::tpy::Union<A*, B*>` over a value-variant slot).

    `cpp_type` is the POINTEE spelling for the OPT_* kinds (`T` of `T* x`)
    and the full pointer-variant spelling for the UNION_* kinds. `val_cpp`
    is the value-variant spelling backing a UNION slot (None for OPT_*,
    whose slots reuse `cpp_type`). An rvalue reseat of the name decides its
    own storage (`THIRAssign.rebind_storage` / `THIRPtrLocalRebind`)."""
    binding: 'BindingRepr | None' = field(
        default=None, kw_only=True, compare=False, repr=False)
    name: str
    optional_layout: THIROptionalLayout | None = field(default=None, kw_only=True)
    union_layout: THIRUnionLayout | None = field(default=None, kw_only=True)
    union_literal: THIRUnionLiteral | None = field(default=None, kw_only=True)
    resolved_type: TpyType
    alias_binding: THIRAliasBinding | None = field(default=None, kw_only=True)
    storage_borrow: THIRBorrowedRecord | None = field(default=None, kw_only=True)
    owned_storage: THIRBorrowedRecord | None = field(default=None, kw_only=True)
    storage_placement: THIRStoragePlacement | None = field(default=None, kw_only=True)
    kind: 'PtrSlotKind' = PtrSlotKind.OPT_NONE
    init: THIRExpr | None = None
    cpp_type: str | None = None
    val_cpp: str | None = None
    # The decl sits in a block nested in its scope (a branch / loop / handler
    # body), so it runs zero or more times per entry of the scope and its slot
    # cannot be the scope's once-initialized one: a GLOBAL_RVALUE slot is a
    # plain block local (no `static`), a DYN_PROTOCOL slot the function-top
    # `std::optional` the decl emplaces.
    branch_scope: bool = False
    # DYN_PROTOCOL only: the protocol base pointer spelling (`Base` of
    # `Base* p`), distinct from `cpp_type` (the concrete/adapter SLOT spelling).
    base_cpp: str | None = None
    # RECORD_HOISTED: how the hoisted slot takes the value (the
    # storage-write decider's fill, `WriteFill.WRITE` or a brace's ASSIGN).
    fill: 'WriteFill | None' = None
    # `const T*` (not `T*`): the pointee is a readonly source; only the
    # pointer line takes the prefix -- the rebind `std::optional<T>` slot
    # stays non-const.
    is_const: bool = False
    # OPT_STORAGE_CALL of a generic `T | None` local: its trait spelling
    # (`opt_val_or_ptr_t<T>`), which takes the slot's value by its
    # instantiation's form (`::tpy::opt_from_fresh`). `cpp_type` is then
    # the slot's payload. None for a pointer local.
    opt_trait_cpp: str | None = None
    # PTR_ADDR of a local holding an open `T` result (`open_result`): the
    # `T` spelling its binding is decided by per instantiation
    # (`::tpy::init_result<T>` over a slot of its own -- a reference
    # re-pointed at, a value snapshotted into the slot). None otherwise.
    open_t: str | None = None
    # With `open_t`: the pointee's spelling, the BORROW form of `T`
    # (`const C` at `T := readonly[C]`), where `cpp_type` is the slot's.
    ptr_cpp: str | None = None
    # UNION_RVALUE: the borrow the local takes of its `__slot_N`.
    slot_lift: THIRUnionSlotLift | None = field(default=None, kw_only=True)

    @property
    def bound_name(self) -> str:
        return self.name


# The pointer-local reseats written as the single assignment of the name
# (see `binding_write_parts`); the others write through a slot or the
# pointee, or in several steps.
_PTR_KINDS_ASSIGNING_THE_NAME = frozenset((
    PtrSlotKind.PTR_ADDR, PtrSlotKind.GLOBAL_NULL,
    PtrSlotKind.GLOBAL_PTR_COPY, PtrSlotKind.DYN_PROTOCOL_ERASED))


@dataclass(frozen=True)
class THIRPtrLocalRebind(THIRStmt):
    """A write of a pointer local the one assignment of a value does not
    spell (`kind`): the address of an lvalue (`p = &(x);`), a @dynamic
    protocol's slot, a resumable frame field's fill, a module global's
    static slot. `val_cpp` is the slot spelling a kind fills."""
    binding: 'BindingRepr | None' = field(
        default=None, kw_only=True, compare=False, repr=False)
    name: str
    optional_layout: THIROptionalLayout | None = field(default=None, kw_only=True)
    union_layout: THIRUnionLayout | None = field(default=None, kw_only=True)
    union_literal: THIRUnionLiteral | None = field(default=None, kw_only=True)
    alias_binding: THIRAliasBinding | None = field(default=None, kw_only=True)
    storage_borrow: THIRBorrowedRecord | None = field(default=None, kw_only=True)
    kind: 'PtrSlotKind'
    value: THIRExpr | None = None
    val_cpp: str | None = None
    # Where an rvalue reseat writes (sema's alias-rebind verdict): IN_PLACE
    # through the pointer, OWN into a slot private to this site. Read by
    # the GLOBAL_REBIND, GLOBAL_HOIST_RVALUE and FRAME_RVALUE kinds. None:
    # not an rvalue reseat of a reference local (allocate as the kind's
    # first write).
    rebind_storage: 'RebindStorage | None' = None
    # How a slot of the write's own takes the value (the storage-write
    # decider's fill).
    fill: 'WriteFill | None' = None
    # A FRAME_RVALUE binding of an open-result local: the C++ spelling of
    # its open `T` (`THIRAssign.open_reseat`).
    open_reseat: 'str | None' = None
    # The slot `own_slot_cpp` asks for (see THIRAssign.own_slot).
    own_slot: THIRRebindSlot | None = field(
        default=None, kw_only=True, compare=False, repr=False)

    @property
    def assigns_the_name(self) -> bool:
        """Whether the write is the one C++ assignment `name = <pointer>`,
        which evaluates to the rebound name itself."""
        return self.kind in _PTR_KINDS_ASSIGNING_THE_NAME

    @property
    def bound_name(self) -> str:
        return self.name

    @property
    def own_slot_cpp(self) -> 'str | None':
        """What the storage of its own this write fills holds, else None:
        a module global's write unless it writes in place or has no spelled
        slot type."""
        if self.kind in (PtrSlotKind.GLOBAL_REBIND,
                         PtrSlotKind.GLOBAL_HOIST_RVALUE):
            if self.rebind_storage is RebindStorage.IN_PLACE:
                return None
            return self.val_cpp
        return None


@dataclass(frozen=True)
class THIRImportInit(THIRStmt):
    """A module-init import statement's `__tpy_init()` chain. `calls` holds the
    fully-qualified callee spellings in emit order, resolved before lowering
    as `ModuleInfo.init_calls`; an
    import that chains into nothing lowers to a plain no-op instead, keeping
    only its source comment."""
    calls: tuple[str, ...] = ()


class WriteFill(Enum):
    """How a slot write lands its value -- decided once, by the storage-write
    decider (`thir/lower/storage_write.decide_write`), which also refuses a
    relocating landing of a value that is not movable."""
    # A pointer local re-points at a lent value: `p = &v`.
    REPOINT = auto()
    # Built at its declaration: `T x = v;` (elided).
    DIRECT = auto()
    # `x = v`: a value-type local, an in-place write through the pointer
    # (`(*p) = v`), a bare brace into an owning slot.
    ASSIGN = auto()
    # Into an owning optional slot through `::tpy::slot_write`, which
    # assigns an assignable payload and rebuilds one without assignment.
    WRITE = auto()
    # `slot.emplace(v)`: a pointer-union's storage (its alternative may
    # change), a `@dynamic` adapter slot, a resumable frame's `frame_slot`.
    EMPLACE = auto()


class SlotLift(Enum):
    """How a rebound pointer local re-points at what its storage now
    holds, by what that storage holds."""
    # Nothing re-points: the storage is the binding itself.
    NONE = auto()
    # The pointee itself, always engaged: `p = &*(slot = v)`.
    ADDRESS = auto()
    # A whole Optional, which may be empty:
    # `p = ::tpy::optional_to_ptr(slot = v)`.
    OPTIONAL = auto()
    # A whole union value:
    # `u = ::tpy::union_convert<::tpy::Union<A*, B*>, ::tpy::uc::ref_all>(*slot)`.
    VARIANT = auto()
    # A generic `T | None` local's instantiation form
    # (`opt_val_or_ptr_t<T>`), whose storage of its own holds the value at
    # a pointer form only; at a value form the local takes it:
    # `::tpy::opt_write_fresh(p, slot, v)`.
    OPT_TRAIT = auto()


@dataclass(frozen=True)
class WriteStamp:
    """The storage-write decider's answer for one slot write: how the value
    lands (`fill`) and how a pointer local re-points at it (`lift`)."""
    fill: WriteFill
    lift: SlotLift = SlotLift.NONE


@dataclass(frozen=True)
class THIRAssign(THIRStmt):
    """Assignment to an already-declared local (`name = value`) or, for the F2b
    borrow->storage write, to a record field (`recv.field = value`). `target` is
    a THIRName for the former and a THIRFieldAccess for the latter; emission
    renders the target expression directly, so both shapes share one node.

    A class-constant write (`C.X = v` / `obj.X += v`) uses a THIRClassConstant
    target (the bare qualified lvalue) and, when the receiver has observable
    cost, carries `recv_eval` (a `THIRNoneCheck`, or an effectful receiver
    with `recv_wrap` `static_cast<void>({0})`): the receiver eval emits as
    a leading statement so the qualified name stays a real
    lvalue (a statement-expression wrap would be an rvalue)."""
    target: THIRExpr
    # A name target's record (`stamp_bindings`): a rebind slot the assign
    # re-fills is the record's.
    binding: 'BindingRepr | None' = field(
        default=None, kw_only=True, compare=False, repr=False)
    optional_record_assignment: THIRBorrowedRecord | None = field(default=None, kw_only=True)
    optional_layout: THIROptionalLayout | None = field(default=None, kw_only=True)
    union_layout: THIRUnionLayout | None = field(default=None, kw_only=True)
    union_literal: THIRUnionLiteral | None = field(default=None, kw_only=True)
    value: THIRExpr
    alias_binding: THIRAliasBinding | None = field(default=None, kw_only=True)
    storage_borrow: THIRBorrowedRecord | None = field(default=None, kw_only=True)
    recv_eval: 'THIRExpr | None' = None
    recv_wrap: 'str | None' = None
    # A nullable borrow-tuple reseat from an OWNING tuple call
    # (`t: tuple[..] | None`; `t = make_pair(9)`): the rvalue emplaces into
    # the binding's one owning slot (`own_slot`, holding `slot_cpp`), and
    # the name takes the payload `btuple_lent` under the optional spelling
    # `btuple_opt_cpp` (`t = std::optional<B>{B{..}};`) -- the reseat
    # sibling of THIRVarDecl.btuple_slot_cpp.
    btuple_lent: 'THIRLent | None' = None
    btuple_opt_cpp: 'str | None' = None
    # An rvalue reseat of a pointer-local (`p = Point(2)` over `T* p`):
    # sema's alias-rebind verdict says where the object lands -- IN_PLACE
    # (`(*p) = <rvalue>;`, the superseded object dies here) or OWN (a slot
    # private to this site, `p = &*::tpy::slot_write(__slot_N, <rvalue>);`).
    # `slot_cpp` spells the pointee for the OWN slot. None on every other
    # assign.
    rebind_storage: 'RebindStorage | None' = None
    slot_cpp: 'str | None' = None
    # A binding of an open-result local (`BindingConstruct.OPEN_RESULT`),
    # the C++ spelling of its open `T`: a reference result re-points the
    # local (`reseat_result<T>`), a by-value one fills its slot.
    open_reseat: str | None = None
    # How the storage takes the value (the storage-write decider's fill):
    # a pointer-family local's rvalue rebind through storage of its own
    # (`statements._fresh_pointer_write`), with how the local re-points at
    # it, or (no `rebind_storage`) a hoisted owning optional's write
    # (`::tpy::slot_write(x, v)`). `inline_slot`: the storage is
    # declared at the write itself (`V __slot_N = v;`), not anchored --
    # a pointer-union local whose declaration took no rebind slot
    # (BUGS.md#union-inline-slot-block-scoped-reseat).
    fill: 'WriteFill | None' = None
    relift: SlotLift = SlotLift.ADDRESS
    inline_slot: bool = False
    # SlotLift.VARIANT: the borrow the local takes of the storage the
    # value was written into.
    slot_lift: 'THIRUnionSlotLift | None' = field(default=None, kw_only=True)
    # With `fill`, in a resumable frame: the frame field the ptr-slot
    # prescan reserved for the site, the storage in place of one of its own
    # (see THIRErrorReturnBind.frame_slot).
    frame_slot: 'str | None' = field(default=None, kw_only=True)
    # With `frame_slot`: the write site the prescan reserved it for (the
    # parse node `THIRResumableFrame.ptr_slot_map` keys).
    frame_site: object = field(default=None, kw_only=True, compare=False,
                               repr=False)
    # The slot this write fills (`own_slot_cpp`, or the borrow-tuple slot
    # an owning-call reseat refills), stamped by the lowering
    # (`StorageSlots`).
    own_slot: THIRRebindSlot | None = field(
        default=None, kw_only=True, compare=False, repr=False)
    # The values the statement evaluates once, in order, before the write:
    # argument temps it declares, which the write reads again by name
    # (`THIRTempRead`) -- an augmented attribute target's receiver.
    held: tuple['THIRArgTemp', ...] = field(default=(), kw_only=True)

    @property
    def bound_name(self) -> 'str | None':
        return self.target.name if isinstance(self.target, THIRName) else None

    @property
    def binding_slot_cpp(self) -> 'str | None':
        """What the binding's one owning-call slot an owning-call reseat
        of a borrow tuple refills holds (`slot_cpp`), else None."""
        if self.btuple_lent is None or not isinstance(self.target,
                                                            THIRName):
            return None
        return self.slot_cpp

    @property
    def own_slot_cpp(self) -> 'str | None':
        """What the storage of its own this write fills holds (an OWN
        rvalue reseat of a pointer local), else None."""
        if (not isinstance(self.target, THIRName)
                or self.btuple_lent is not None
                or self.rebind_storage is not RebindStorage.OWN
                or self.inline_slot or self.frame_slot is not None):
            return None
        return self.slot_cpp

    @property
    def declares_local(self) -> bool:
        """Whether the write declares a local of its own (`inline_slot`),
        so it is statements, not one expression."""
        return self.inline_slot


def builds_assigned_record(value: THIRExpr) -> bool:
    """Whether `value` builds the record an `optional_record_assignment`
    writes: a construct, a copy, a move, or a subclass's base part, in
    storage form. A move keeps its source's form, so a move out of a
    borrowed element builds no record."""
    if not (isinstance(value, (THIRCtorCall, THIRCopy, THIRMove))
            or (isinstance(value, THIRFormConvert) and value.base_copy)):
        return False
    if isinstance(value, THIRMove):
        return value.form is value.value.form
    return value.form is Form.STORAGE


@dataclass(frozen=True)
class THIRSetItem(THIRStmt):
    """A container subscript write `c[k] = v`. `target` is the lowered
    subscript node (receiver + index + `bounds_safe`); the write renders the
    binding of the `__setitem__` variant sema stamped (`setter`:
    `::tpy::__setitem__(c, k, v);`, `::tpy::bytearray_setitem(...)`) or --
    when sema proved the index in [0, len) -- the unchecked twin its
    element-access contract names (`unchecked_setter`:
    `c[static_cast<std::size_t>(k)] = v;`).
    An augmented `c[k] OP= v` lowers to the same node with `value` the
    synthetic `c[k] OP v` binop and `bounds_safe` forced off on BOTH reads
    -- the augmented form never takes the bounds-safe form. `value` is a flushable position (arg temps hoist
    before the line, like an assign value).

    `stub_callee` is the receiver type's resolved `__setitem__` stub (the
    overload the index selects) when that type is a native builtin; None
    otherwise. Analysis only: no render reads it."""
    target: 'THIRSubscript'
    value: THIRExpr
    setter: THIRBoundCall
    unchecked_setter: THIRBoundCall | None = None
    stub_callee: THIRStubCallee | None = None
    # The values the statement evaluates once, in order, before the write:
    # argument temps it declares, which the write reads again by name
    # (`THIRTempRead`) -- an augmented subscript's receiver and key parts.
    held: tuple['THIRArgTemp', ...] = ()


@dataclass(frozen=True)
class THIRSliceAssign(THIRStmt):
    """A slice assignment `c[a:b] = v` / `c[a:b:s] = v` -> the sema-resolved
    slice `__setitem__`'s @native free function (`::tpy::list_set_slice`,
    `::tpy::bytearray_set_stepped_slice`, ...) over the receiver, the slice
    initializer, and the RHS. `receiver` is what the slice gate admits (a
    declared name -- a pointer-rung one read through its deref -- a field, a
    module var, or a call handing back a list), lowered as the dunder's
    `{self}`. The slice initializer is built like `THIRStrSlice`'s
    bound arm (`::tpy::BasicSlice{lo, hi}` / `::tpy::Slice{lo, hi, step}`,
    `stepped` per the source syntax; an absent bound -> `std::nullopt`).
    `value` is the lowered RHS (a move at last use rides on it); a non-empty
    array-literal RHS takes the `std::vector<E>{...}` type prefix
    (`value_vector_cpp`) that the checked helper needs to deduce its Range (a
    bare brace-init deduces nothing). `native_name` is the unqualified stub
    name, qualified
    at emit."""
    receiver: THIRExpr
    native_name: str
    value: THIRExpr
    lower: THIRExpr | None = None
    upper: THIRExpr | None = None
    step: THIRExpr | None = None
    stepped: bool = False
    value_vector_cpp: str | None = None


@dataclass(frozen=True)
class THIRFrameSlotWrite(THIRStmt):
    """A write to a resumable frame_slot local -- `name.emplace(value);` (R1c).

    A non-value coro/generator local is stored as `tpy::frame_slot<T>`; both
    the first init and every reassign write through `.emplace()`, which
    destroys any prior payload before constructing the new one. `value`
    renders normally (its arg temps flush before the emplace line, like a
    THIRAssign value). `cpp_type` is the slot's element C++ type, used only
    to apply the `typed_brace_init` prefix when the value renders
    as a bare brace-init (`{n, n}` -> `std::array<int32_t, 2>{n, n}`, so it
    binds to `emplace`'s forwarding ref); a record-ctor value (non-brace)
    ignores it."""
    binding: 'BindingRepr | None' = field(
        default=None, kw_only=True, compare=False, repr=False)
    name: str
    value: THIRExpr
    cpp_type: str | None = None

    @property
    def bound_name(self) -> str:
        return self.name


@dataclass(frozen=True)
class THIRCoroHandleMove(THIRStmt):
    """A NAME-source write into a concrete-coro handle slot (`d = c`):
    the two-line pair `d.emplace(std::move(*c));` + `c.reset();` --
    optional's move-ASSIGN is deleted when the frame holds reference
    members, so emplace move-CONSTRUCTS from the source payload and the
    source then resets. A self-write is a Python no-op and never
    constructs this node."""
    binding: 'BindingRepr | None' = field(
        default=None, kw_only=True, compare=False, repr=False)
    target: str
    source: str

    @property
    def bound_name(self) -> str:
        return self.target


@dataclass(frozen=True)
class THIRResumableReturn(THIRStmt):
    """A `return` of a routed resumable body: the leaf of a return
    terminator's slot, and a return nested in a NON-SUSPENDING leaf
    compound (the CFG only splits compounds at suspensions, so
    `if n <= 1: return 1` stays a whole leaf TpyIf).

    Return SCAFFOLDING (done-state, Poll wrap, finally-chain walk,
    pending-return slots) is printer emission in every position; this node
    carries what THIR lowered for it. The emitter hands the node itself to
    `_EmitState.resumable_return_hook`, and the printer's return makers
    render from it: `value` is the lowered operand (None for a bare return,
    or at a slot that takes none); `deferred` the capture recipe of a
    sema-stamped finally-deferred return (None exactly when unstamped:
    the lowering rejects a stamped shape it has no recipe for);
    `has_operand` whether the source return names an operand;
    `hosts_temps` whether the value may carry a temporary the printer
    flushes ahead of the line that renders it (the payload slot's
    placement, `result_hosts_temps`)."""
    has_operand: bool = True
    value: 'THIRExpr | None' = None
    deferred: 'THIRStmt | None' = None
    hosts_temps: bool = False


@dataclass(frozen=True)
class THIRStmtSeq(THIRStmt):
    """A fixed sequence emitted as consecutive statements -- the resumable
    leaf seam's carrier when ONE parse-tree leaf lowers to more than one THIR
    statement (the early-return narrowing `if` + its post-if extraction
    alias, emitted inline after the close brace).
    Carries no loc of its own (its caller-side source comment is a no-op);
    each child emits its own comment inline."""
    stmts: tuple[THIRStmt, ...] = ()


@dataclass(frozen=True)
class THIRStrAppend(THIRStmt):
    """In-place append to an owned-str local -- `t += v;` (S3). Two source
    shapes share it: the str `+=` statement and the `x = x + y` self-append
    peephole (fired at a decl-reassign/assign whose RHS concat's left operand
    is the target).
    `target` is the local's source name; `value` renders bare --
    `std::string::operator+=` accepts string_view / const char* / string /
    an owned concat result alike, so no form wrap arises. A str-FIELD append
    (`recv.field += v`) carries the lowered field lvalue on `target_expr`
    instead; the emit prefers it over `target`."""
    binding: 'BindingRepr | None' = field(
        default=None, kw_only=True, compare=False, repr=False)
    target: str
    value: THIRExpr
    target_expr: 'THIRExpr | None' = None

    @property
    def bound_name(self) -> 'str | None':
        return self.target or None


@dataclass(frozen=True)
class THIRReturn(THIRStmt):
    value: THIRExpr | None = None
    # The return sits in a region whose exits run a finally / `__exit__`
    # chain: the result lands in a temporary of the return type, the chain
    # runs, and the temporary is returned.
    staged: bool = False


@dataclass(frozen=True)
class THIRFinallyDeferredReturn(THIRStmt):
    """A sema-stamped finally-deferred return of a named local: bind a
    pointer to the local's storage
    BEFORE the inline finally chain, materialize the value out of it AFTER,
    so finally mutations of the local stay visible in the returned object
    (CPython's pending return is an alias).

    `capture` is the local's OWN render, not the pointer RHS: a resumable
    frame slot spells `(*name)`, and leaving that render to emit is what lets
    a C++-local shadow of the frame field suppress the peel. `indirect` adds
    the `(*p)` lvalue wrap a pointer-bound local
    needs before the address-of; `optional_move` picks the materialize arm
    (`::tpy::ptr_to_optional_move(p)` vs `std::move(*p)`). A union result
    converts the moved object at the member sema landed it in: `materialize`
    is that conversion of the temp read `read_id`, which names `(*p)`. The
    `__tpy_retp_N` name draws from the emit-side iter counter.

    A resumable frame carries the same node through its leaf seam rather than
    emitting it: the Poll wrap and done-state transition around the capture
    are skeleton emission in every position."""
    capture: 'THIRExpr | None' = None
    indirect: bool = False
    optional_move: bool = False
    materialize: 'THIRExpr | None' = None
    read_id: int | None = None
    # A bare `x: T` parameter's capture: the `T` spelling its materialize
    # is decided by per instantiation (`::tpy::param_to_return_last<T>`,
    # moved at `T = Own[X]`, lent at `T = P`). None otherwise.
    open_t: str | None = None
    # A returned tuple literal: the rebuilt tuple's spelling and one part per
    # member, in the literal's evaluation order. `capture` is None then.
    tuple_cpp: str | None = None
    tuple_parts: 'tuple[DeferredTuplePart, ...]' = ()


class DeferredPartKind(Enum):
    """How one member of a finally-deferred tuple return is held across the
    chain.

      * `CAPTURE` -- a deferred owned local: `auto* p = &(b);` before, then
                     `std::move(*p)` (or `(*p)` for an earlier occurrence of
                     a name the tuple holds twice) in the rebuilt tuple.
      * `TEMP`    -- any other member, evaluated before the chain into
                     `T __tpy_rete_N = <member>;` and moved out after.
      * `INLINE`  -- a scalar literal: nothing to evaluate early.
      * `TUPLE`   -- a nested literal holding a deferred member: its own
                     parts, rebuilt as `cpp_type{...}` after the chain."""
    CAPTURE = auto()
    TEMP = auto()
    INLINE = auto()
    TUPLE = auto()


@dataclass(frozen=True)
class DeferredTuplePart:
    kind: DeferredPartKind
    expr: 'THIRExpr | None' = None
    # TEMP: the element slot's spelling; TUPLE: the nested tuple's spelling.
    cpp_type: str | None = None
    # TEMP: a `{0}` template the member's render is spliced into (the borrow
    # literal's `&({0})` lift); None renders it bare.
    wrap: str | None = None
    indirect: bool = False
    move: bool = True
    parts: 'tuple[DeferredTuplePart, ...]' = ()


@dataclass(frozen=True)
class THIRNarrowAlias(THIRStmt):
    """The isinstance-narrowing extraction alias (F4 U3): declared at branch
    entry, or -- for the early-return implicit else -- at statement level
    right after the `if`. The variant arm:

        auto& __v = *std::get<A*>(v);        (member held by pointer)
        const auto& __v = std::get<T>(v);    (member held by value; const
                                              for value-type params)

    Reads of the narrowed source inside the alias's scope lower to
    `THIRName(alias)`; the isinstance condition keeps reading the original
    variant. `member_cpp` is the final template arg (const/`*` applied for
    a member held by pointer, `member_pointer`). Never carries a source
    comment -- the alias is written between the brace and the first
    statement's comment."""
    alias: str
    variant_cpp: str
    member_cpp: str
    member_pointer: bool
    const_ref: bool
    union_extraction: THIRUnionExtraction | None = field(default=None, kw_only=True)


@dataclass(frozen=True)
class THIRDynNarrowAlias(THIRStmt):
    """The polymorphic cast-and-cache extraction alias, the poly sibling of
    `THIRNarrowAlias`:

        [const ]Sub& __v = *dynamic_cast<[const ]Sub*>(&v);

    emitted at STATEMENT level after an early-return guard (`if not
    isinstance(v, Sub): return/raise`) or a narrowing assert -- the poly
    arm with persistent=True. The cast
    is composed at lowering via the shared `narrow_cast_rhs` chokepoint (dynamic_cast, or `dyn_adapter_cast`
    for a structural conformer of a @dynamic protocol), anchored to the
    subject's ORIGINAL declared type so a re-narrowing chain keeps the same
    cast input. Never carries a source comment."""
    alias: str
    member_cpp: str
    cast: 'THIRDynCast'
    is_const: bool


@dataclass(frozen=True)
class THIRAnyNarrowAlias(THIRStmt):
    """The Any-narrowing extraction alias (D15), the Any sibling of
    `THIRNarrowAlias`:

        [const ]T& __v = std::any_cast<[const ]T&>(v.value);

    declared at branch entry; reads of the narrowed subject inside the
    alias's scope lower to `THIRName(alias)`; the outer Any cell survives
    unchanged. The type is spelled explicitly, not `auto&`. `is_const` is
    the subject's access, as `THIRDynNarrowAlias.is_const`. Never carries a
    source comment."""
    alias: str
    subject_cpp: str
    member_cpp: str
    is_const: bool = True


@dataclass(frozen=True)
class THIRFrameNestedDef(THIRStmt):
    """A nested `def` at its statement position inside a RESUMABLE frame
    body: the function itself is a frame MEMBER (signature + struct decl
    stay gen_async scaffolding, callable from every resume case; the member
    BODY lowers into the leaf of the frame's nested-def slot and emits via
    the leaf seam), so the statement renders only the
    `// def {name}: frame member` marker line under its ordinary source
    comment. `loc` drives the source comment; the marker spells the PYTHON
    name (the comment is unescaped -- a keyword-colliding def like
    `double` stays `double` there)."""
    name: str = ""


@dataclass(frozen=True)
class THIRNoOpStmt(THIRStmt):
    """A statement that emits no C++ code -- a `pass` or a docstring in a
    constructor body (M3c-trivia). It carries no payload; its only effect is to
    make `THIRConstructor.body` non-empty so the emitter writes ` {\n    }`
    instead of ` {}`."""


class ParamCopyKind(Enum):
    """How a body copies a parameter it rebinds out of its incoming
    storage."""
    # The storage copies itself.
    PLAIN = auto()
    # A view (or None) into its owned form.
    VIEW = auto()
    # An open `T`'s parameter form into its storage.
    OPEN_STORAGE = auto()


@dataclass(frozen=True)
class THIRParamCopy(THIRStmt):
    """The mutable owned copy of a reassigned const-ref param --
    `std::string s = std::string(__param_s);` at the top of the body,
    before any statement (loc stays None: the copies are comment-free, ahead
    of the first statement's source comment). The signature declares the
    incoming storage of parameter `name` under a name of its own
    (`incoming_storage_names`), so body reads keep the plain name, and a
    view parameter's keep their view-form renders, the owned local
    converting implicitly at every view sink."""
    name: str
    type: TpyType
    kind: ParamCopyKind


@dataclass(frozen=True)
class THIRDelVar(THIRStmt):
    """`del x[, y]` where at least one name needs the early-destruction
    move-sink -- `{ auto __del_sink = std::move(name); }`
    (one block per sunk name, in source order). `sinks` holds
    `(cpp_name, deref, nullable)` triples: `deref` derefs a pointer-local
    first (`std::move(*name)` -- the sink moves the pointee, not the
    pointer), `nullable` only where it points at something
    (`if (name) { ... }`, an Optional local that may hold None). Skipped
    names (trivially destructible / bound by reference / referred to by
    another name) emit nothing; a del whose EVERY name skips lowers to
    THIRNoOpStmt instead."""
    sinks: tuple[tuple[str, bool, bool], ...] = ()


@dataclass(frozen=True)
class THIRCloseLocal(THIRStmt):
    """Close generator locals now -- `name.reset();` per name, on a plain
    function's `std::optional` and a resumable frame's `frame_slot` alike:
    the generator is destroyed in place (running a pending `finally`) and
    the name holds nothing. `del` of such a local lowers here. Never a
    move: a started frame cannot move."""
    names: tuple[str, ...] = ()


@dataclass(frozen=True)
class THIRDelItem(THIRStmt):
    """Multi-target `del` -- a per-target loop: one call statement line per
    target, in source order. Both del forms sema desugars to a call ride
    here: `del d[a], e[b]` (`::tpy::__delitem__(recv, key);`) and
    `del a.x, b.y` through a user `__delattr__` (`a.__delattr__("x");`).
    A single-target del keeps the plain THIRExprStmt render (identical
    bytes); this node exists because one source statement emits N lines."""
    calls: tuple[THIRExpr, ...] = ()


@dataclass(frozen=True)
class THIRBreak(THIRStmt):
    """`break` -- a bare `break;`, or an emit-side reroute: an enclosing
    else-loop makes it
    `goto __after_else_N` (skipping the else block), an intervening match
    switch `goto __loop_break_N`, and enclosing finally frames inline their
    cleanup first (a terminating finally suppresses the tail)."""


@dataclass(frozen=True)
class THIRContinue(THIRStmt):
    """`continue` -- a bare `continue;` (the finally-chain caveat of THIRBreak
    applies; C++ continue passes through a switch, so no label case exists)."""


@dataclass(frozen=True)
class THIRIf(THIRStmt):
    """if / elif / else. An elif chain is an else_body of a single THIRIf.

    Slice: no branch-local first declarations. Conditions are simple
    comparisons or the F4 U3 isinstance form; U3 narrowing arrives as a
    `THIRNarrowAlias` leading each narrowed branch (lowering resolved the
    read renames), so the emitter still needs no scope machinery.

    `else_is_nested` is the elif-flattening gate: an elif whose
    outer `else_type_facts` carry a concrete extraction cannot flatten to
    `} else if (...)` (the alias must be declared inside the else block), so
    the chain breaks and the inner if emits as a nested statement --
    `} else {` + its own source comment + `if (...)` one level deeper
    (the `_facts_have_concrete` gate).

    `hoist_decls` mirrors `THIRTry.hoist_decls`: a var first-declared in a
    branch and definitely-assigned-after is predeclared `{cpp_type} v;` at
    the chain head, the in-branch assigns lowering as bare reassigns
    against the slot. The
    cpp_type carries the full spelling per flavor: `T` for a value var,
    `std::optional<T>` for a single-bind non-value (OPTIONAL_STORAGE), a
    `T*` / `Base*` pointer-local for reassigned non-values and @dynamic
    protocols. `hoisted_bindings` records semantic facts for eligible
    predeclarations; incomplete inventories are not usable for analysis.
    The narrowing-condition path never carries hoists (deferred)."""
    condition: THIRExpr
    then_body: tuple[THIRStmt, ...]
    else_body: tuple[THIRStmt, ...] = ()
    else_is_nested: bool = False
    hoist_decls: tuple[HoistDecl, ...] = ()
    hoisted_bindings: tuple[THIRHoistedBinding, ...] = ()
    # A protocol-isinstance condition compiles to a CONCEPT test: the
    # keyword renders `if constexpr`. Per-node -- an
    # elif chain can mix constexpr and runtime members.
    is_constexpr: bool = False
    # The value sema proved the condition always has (`TpyIf.decided`):
    # it is still evaluated, and the arm it rules out is empty.
    decided: bool | None = None


@dataclass(frozen=True)
class THIRWhile(THIRStmt):
    """while loop. Slice: comparison condition or the F4 U4
    `while isinstance(...)` form (the loop-entry extraction arrives as a
    `THIRNarrowAlias` leading the body, exactly like a narrowed if branch),
    reassign-only body -- a plain C++ `while (cond) { ... }`. `orelse` is the
    while/else block: a bare `{...}` after the loop + its `__after_else_N:;`
    label (a break jumps the label, skipping the block). `hoist_decls`
    mirrors `THIRForEach.hoist_decls`: a var first-declared in the body
    and read after the loop predecls before it."""
    condition: THIRExpr
    body: tuple[THIRStmt, ...]
    orelse: tuple[THIRStmt, ...] = ()
    hoist_decls: tuple[HoistDecl, ...] = ()
    hoisted_bindings: tuple[THIRHoistedBinding, ...] = ()
    # The value sema proved the head always has (`TpyWhile.decided`).
    decided: bool | None = None


@dataclass(frozen=True)
class THIRNestedDef(THIRStmt):
    """A nested function definition -- a lambda:

        auto <name> = <capture_cpp>(<params>)[ -> <result>] {
            <body>
        };

    `capture_cpp` is spelled at lowering purely from sema's node facts
    (captured_names / escapes / ref_captures / move_captures -- THIR does
    no capture analysis of its own). The body is lowered under
    the nested function's own per-function state (its signature, its
    prescan return slots, fresh classification sets) over the outer
    `declared`."""
    name: str
    capture_cpp: str
    signature: 'THIRNestedSignature'
    body: tuple[THIRStmt, ...]
    # The line of its `def`, by which sema's trait-form record names its
    # result (`own_copy.OptTraitSlot`).
    def_line: 'int | None' = None
    closure_id: THIRClosureIdentity | None = None
    # An unsupported capture invalidates the complete inventory.
    captures: tuple[THIRCapture, ...] | None = None
    # The body's first lines: the alias binding each storage-captured
    # parameter's name to the value the capture list holds.
    capture_prologue: tuple[str, ...] = ()
    # Holds a by-value or moved capture (`THIRLambda.mutable`).
    mutable: bool = False


@dataclass(frozen=True)
class THIRAssert(THIRStmt):
    """Assert statement with constant folding and lazy computed messages.

        if (!(<cond>)) ::tpy::raise_assertion_error(["<msg>"]);

    A str-literal message keeps its raw text for escaping at emit; a computed
    message is a THIR expression evaluated inside the failing branch.
    An isinstance-narrowing assert is followed by a persistent
    `THIRNarrowAlias` statement appended by `_lower_stmts` (the same
    statement-level pass as the early-return post-if alias); a re-assert on
    an already-extracted subject carries the sema-folded `true` condition
    (`THIRLiteral`) and a suffix-bumped alias."""
    condition: THIRExpr
    message: str | THIRExpr | None = None
    fold_constant: bool = False

    @property
    def always_holds(self) -> bool:
        """A constant-true assert: it emits nothing."""
        return (self.fold_constant and isinstance(self.condition, THIRLiteral)
                and self.condition.value is True)


@dataclass(frozen=True)
class THIRForRange(THIRStmt):
    """`for <var> in range(...)` lowered to a C-style counter loop.

    `start` is None for
    `range(stop)` (implicit 0). A non-literal bound is hoisted by the emitter
    into a `__start_N`/`__stop_N` temp, where N is the per-function loop index
    off `ctx.iter_counter`; `*_is_literal` carries the
    inline-vs-hoist decision (`start_is_literal` is unused when `start` is None).

    `step_kind` selects the emit arm: `plus_one` (`i < stop; ++i`, also a
    literal +1 step), `unit_neg` (`i > stop; --i`, literal -1 step), `literal_pos`
    / `literal_neg` (a non-unit literal step -- upfront overflow check then
    `i +/-> stop; i += step`), or `variable` (a fixed-int-name step captured into
    `__step_N`, nonzero + overflow checks, ternary direction condition). `step`
    carries the lowered step expr for the three non-unit arms, None otherwise.

    Slice: fixed-int counter, loop var not used after the loop, bounds
    restricted to bare literal / name / arith / call, step restricted to
    a bare (negated) int literal or a bare fixed-int name. `orelse` is the
    for/else block (see THIRWhile)."""
    binding: 'BindingRepr | None' = field(
        default=None, kw_only=True, compare=False, repr=False)
    var: str
    elem_type: TpyType
    stop: THIRExpr
    start: THIRExpr | None = None
    start_is_literal: bool = True
    stop_is_literal: bool = True
    body: tuple[THIRStmt, ...] = ()
    step: THIRExpr | None = None
    step_kind: str = "plus_one"
    orelse: tuple[THIRStmt, ...] = ()
    # A rebind of an existing value-type local (sema's `hoist_loop_var`): the
    # counter binds a hidden `__range_N` and the body opens with `var = __range_N;`
    # so post-loop reads see the last value, not the post-increment overshoot.
    hoist_loop_var: bool = False
    # Body writes must not alter induction, even for a target local to the loop.
    target_written: bool = False
    # Branch-first-declared value locals used after the loop (sema's
    # `PlacementTable.ahead_of`): `{cpp_type} {name};` predecls before the loop.
    # Includes the loop var itself when `hoist_loop_var`.
    hoist_decls: tuple[HoistDecl, ...] = ()
    hoisted_bindings: tuple[THIRHoistedBinding, ...] = ()
    # A container the loop reserves to its trip count once the bounds are
    # captured (a list comprehension's result): the capture names are the
    # emitter's, so only the loop can spell the reserve.
    presize: 'str | None' = None
    # A comprehension's first loop: Python evaluates its source in the
    # enclosing scope, so the source's temps belong to the statement the
    # comprehension sits in and outlive the comprehension's block.
    source_in_enclosing: bool = False


class TupleSourceBind(Enum):
    """How a tuple-target THIRTupleUnpack's source binds to the `__tup_N`
    holder:

        RVALUE -> auto __tup_N = <source_expr>;
    """
    RVALUE = auto()


class TupleElemBind(Enum):
    """How one element of a tuple-target unpack lands in the pointer tuple
    the local is (`THIRTupleElemTarget`):

        OWNED  -> the element's object takes storage of its own, the
                  scalar reference local's: at the first binding the site's
                  slot (`T __slot_N = std::move(<get>);` + `&__slot_N`),
                  later `_rvalue_reseat` on the element pointer (IN_PLACE
                  `(*std::get<i>(t)) = std::move(<get>);`, OWN
                  `std::get<i>(t) = &*::tpy::slot_write(__slot_N,
                  std::move(<get>));`)
        BORROW -> the element pointer re-points at the holder's
                  (`std::get<i>(t) = <get>;`)
        VALUE  -> a value element moves out of the holder
    """
    OWNED = auto()
    BORROW = auto()
    VALUE = auto()


@dataclass(frozen=True)
class THIRTupleElemTarget:
    """One element of a tuple-target unpack: its index, its bind, and for an
    OWNED element the storage verdict (None: the first binding's own slot)
    and the object's C++ type; in a resumable frame the frame field its
    object takes (`field`, None: in place) and whether that object is a
    frame field's fill (`fill`)."""
    index: int
    elem_type: TpyType
    bind: TupleElemBind
    storage: 'RebindStorage | None' = None
    slot_cpp: str | None = None
    # See THIRAssign.own_slot (declared before `field`, which shadows the
    # dataclass helper in the class body).
    own_slot: THIRRebindSlot | None = field(
        default=None, kw_only=True, compare=False, repr=False)
    field: str | None = None
    fill: 'WriteFill | None' = None

    @property
    def own_slot_cpp(self) -> 'str | None':
        """What the storage of its own a later binding's OWNED element
        fills holds, else None (the first binding's own slot, an in-place
        write, a frame field)."""
        if (self.bind is not TupleElemBind.OWNED or self.storage is None
                or self.storage is RebindStorage.IN_PLACE
                or self.field is not None):
            return None
        return self.slot_cpp


@dataclass(frozen=True)
class THIRTupleUnpack(THIRStmt):
    """A tuple unpack `a, b = <source>` -- a statement's, a for head's, a
    comprehension clause's -- in one of two modes.

    PER-TARGET mode (`per_target`): each target is the write the scalar
    binding `x = <element i>` takes (`writes`, one per non-discard target,
    its value the element read converted at the target's slot), reading
    the elements off the source place itself or off the statement's
    holder: `holder` evaluated once into `auto&& __tup_N` (`holder_ref`,
    an lvalue) or `auto __tup_N` (a value), which the element reads name
    by `holder_read` (`THIRTempRead`). A None target is the `_` discard.

    TUPLE-TARGET mode (`tuple_target` set, `targets` empty): the binding
    `t = <rvalue>` of a rebound tuple local held as the pointer tuple. The
    RVALUE holder evaluates the whole right-hand side first, then each
    element lands per its `elem_targets` entry (TupleElemBind). With
    `tuple_decl_cpp` the statement is the local's first declaration: the
    owned elements' slots, then `<tuple_decl_cpp> t{...};`."""
    # One record per target, in target order.
    bindings: 'tuple[BindingRepr | None, ...]' = field(
        default=(), kw_only=True, compare=False, repr=False)
    # TUPLE-TARGET mode: the record of the tuple the statement binds.
    tuple_binding: 'BindingRepr | None' = field(
        default=None, kw_only=True, compare=False, repr=False)
    source: str
    targets: tuple[str | None, ...]
    target_cpps: tuple[str | None, ...]
    source_expr: 'THIRExpr | None' = None
    source_bind: TupleSourceBind = TupleSourceBind.RVALUE
    tuple_target: 'THIRName | None' = None
    elem_targets: tuple[THIRTupleElemTarget, ...] = ()
    tuple_decl_cpp: str | None = None
    # PER-TARGET mode (the class docstring).
    per_target: bool = False
    holder: 'THIRExpr | None' = None
    holder_ref: bool = False
    holder_read: int | None = None
    writes: tuple[THIRStmt, ...] = ()

    def __post_init__(self) -> None:
        if self.per_target:
            if self.source_expr is not None or self.tuple_target is not None:
                raise ValueError("a per-target unpack carries its holder and "
                                 "its target writes only")
            if (self.holder is None) != (self.holder_read is None):
                raise ValueError("a holder is read by its read id")
            return
        if self.holder is not None or self.writes:
            raise ValueError("holder and writes belong to a per-target unpack")
        if self.source_expr is None or self.tuple_target is None:
            raise ValueError("an unpack is per-target, or binds a tuple "
                             "target off its RVALUE holder")
        if (self.source_bind is not TupleSourceBind.RVALUE
                or self.targets or not self.elem_targets):
            raise ValueError(
                "a tuple target takes the RVALUE holder and element "
                "targets only")
        for t in self.elem_targets:
            if t.bind is not TupleElemBind.OWNED:
                continue
            if t.slot_cpp is None:
                raise ValueError("an owned element needs its slot type")
            if self.tuple_decl_cpp is not None and t.storage is not None:
                raise ValueError(
                    "a first declaration's owned element takes its own "
                    "slot, never a reseat verdict")


@dataclass(frozen=True)
class THIRForEach(THIRStmt):
    """`for <var> in <container>` over a NativeIterable (list / set / dict / Span /
    Array), lowered to the canonical begin/end iterator loop:

        auto& __obj_N = <container>;
        auto __beg_N = __obj_N.begin();
        auto __end_N = __obj_N.end();
        for (; __beg_N != __end_N; ++__beg_N) {
            <elem> <var> = *__beg_N;   // value-scalar loop var (loop_var_binding)
            auto&& <var> = *__beg_N;   // record loop var (a borrow alias)
            // body
        }

    `elem_type` is the loop var's type -- a value scalar, char, or str (a typed copy;
    a str loop var is usage-resolved at lowering to `std::string_view` or an owned
    `std::string` copy, both spelled by `loop_var_binding`) or an
    F1-record (a borrow alias: `auto&&`, or `const auto&` when `const_loop_var`). For
    list/set/Span/Array it is the element; for dict the key (`for k in d` -- a
    scalar, or a str for an owned-str-keyed dict, S5); for a str-family iterable
    (str/StrView, NativeIterable[char]) it is char
    (`char c = *__beg_N;`); for a bytes-family iterable (bytes/BytesView,
    NativeIterable[uint8]) it is uint8 (`uint8_t x = *__beg_N;`, the same
    value-scalar typed copy). `N` is the
    per-function loop index (off `ctx.iter_counter`). The binding line is
    the loop variable's record's `loop_binding` (`binding`), which the
    planner decides from the element type, sema's `const_loop_var` (inert
    for a cheap value scalar, `const auto&` vs `auto&&` for a record), the
    hoist and the consuming route. Slice: a name
    container, a str/bytes-family field off an F1-record receiver (both C++
    lvalues: `iterable_lvalue`, the `auto& __obj_N =` capture), or an eligible
    str- or container-returning call (str and `Own[...]` container returns are
    rvalues: `iterable_lvalue=False`, the owning `auto __obj_N =` capture; a
    borrow container return is an lvalue -- `is_lvalue_iterable`'s call arm;
    bytes-returning calls stay gate-excluded); loop var not reassigned/moved
    (a record alias can't reseat) and not used after the loop. Any
    `list`/`dict`/`set`/`Span`/`Array` param of a fully-concrete element reaches
    here (the param is admitted structurally -- signatures are emitted by the
    skeleton; the loop var binds through the shared `loop_var_binding`, and
    the element USE gates decide). Generators
    / user iterators (the
    `__iter__`/`__next__` fallback), `dict.items()` / tuple-unpack, and hoisted loop vars
    ride later cells."""
    binding: 'BindingRepr | None' = field(
        default=None, kw_only=True, compare=False, repr=False)
    var: str
    elem_type: TpyType
    iterable: THIRExpr
    body: tuple[THIRStmt, ...] = ()
    const_loop_var: bool = False
    iterable_lvalue: bool = True
    orelse: tuple[THIRStmt, ...] = ()
    # A str-literal iterable (`for ch in "abc"`) wraps the rendered literal in
    # `std::string_view(...)` -- C string literals include the NUL terminator,
    # which the view trims.
    str_literal_iterable: bool = False
    # A consuming (own_iter) loop: the elem binds `auto&&` into the
    # move-iterator storage whatever its type -- loop_var_binding's
    # consuming arm.
    consuming: bool = False
    # A loop var used after the loop (sema's `hoist_loop_var`): the per-iteration
    # binding assigns the predeclared slot (`s = *__beg_N;`) instead of declaring
    # a fresh local, so the post-loop read sees the last element.
    hoist_loop_var: bool = False
    # A hoisted ptr-repr tuple loop var was predeclared in BORROW form, so the
    # per-iteration assign takes the step lent element by element.
    hoisted_step: 'THIRLent | None' = None
    # Branch-first-declared value locals used after the loop (see THIRForRange).
    hoist_decls: tuple[HoistDecl, ...] = ()
    hoisted_bindings: tuple[THIRHoistedBinding, ...] = ()
    # The frame field that OWNS this loop's source, and the field's own C++
    # type. Set for a loop inside a resumable body whose source is a fresh
    # value AND whose body can bind an element into borrowing frame storage:
    # the capture is `__for_src_N.emplace(<src>)` and the iterators range over
    # `(*__for_src_N)`, because such a binding outlives the state block an
    # `auto __obj_N` would die with. Decided by the resumable frame prescan,
    # which is the pass that places the field: the frame's LOOP holder.
    frame_src_field: 'THIRFrameHolder | None' = None
    # A container reserved to the source's size right after the capture
    # (a list comprehension over a sized source; see THIRForRange).
    presize: 'str | None' = None
    # The reserve asks the source whether it can tell what it has left
    # (`::tpy::reserve_if_sized`): a consuming iterator, which may be a
    # user iterator class with no count to give.
    presize_if_sized: bool = False
    # See THIRForRange.
    source_in_enclosing: bool = False
    # The head declares temporaries the statement keeps until it ends
    # (`declares_temporaries`): the statement opens one scope of its own
    # for them, which the names it binds stay outside of. Decided at
    # lowering; the temporary planner and the emitter read it.
    head_scope: bool = False
    # A REFERENCE loop variable of an open `T` element: the borrow form
    # its deduced binding takes its const from (`deduced_borrow_arg`).
    deduced_borrow: str | None = None


@dataclass(frozen=True)
class THIRForIterProto(THIRStmt):
    """`for <var> in <iterator-source>` over the universal `::tpy::__iter__`
    protocol loop:

        [{]                                    # rvalue source: brace scope
        auto& __src_N = <iterable>;            # `auto` for an rvalue source
        auto&& __itr_N = ::tpy::__iter__(__src_N);
        for (;;) {
            auto __r_M = __itr_N.__next__();
            if (!__r_M.has_value()) break;
            <loop_var_binding(elem, var, ::tpy::unwrap_ref(*__r_M))>
            // body
        }
        [}]

    The rvalue brace scope reproduces CPython's refcount-drop scoping (a
    temporary source dies at loop exit -- observable when the iterator owns
    cleanup). `N`/`M` are two consecutive draws off the per-function loop
    index. Slice: a plain/imported
    free generator call (rvalue: `iterable_lvalue=False`, the owning `auto`
    capture) or a user-iterator local name (lvalue: `auto&`); the loop var
    binds through the shared `loop_var_binding`, same contract as
    `THIRForEach`."""
    binding: 'BindingRepr | None' = field(
        default=None, kw_only=True, compare=False, repr=False)
    var: str
    elem_type: TpyType
    iterable: THIRExpr
    body: tuple[THIRStmt, ...] = ()
    const_loop_var: bool = False
    iterable_lvalue: bool = True
    orelse: tuple[THIRStmt, ...] = ()
    # The frame field owning this loop's source -- see THIRForEach.
    frame_src_field: 'THIRFrameHolder | None' = None
    # See THIRForRange.
    source_in_enclosing: bool = False
    # The source is an owning element parameter: the iterator is the one
    # its declared type says the argument gives -- its consuming iterator
    # when the caller handed it over, the one it lends otherwise
    # (`::tpy::handover_iter<decltype(xs)>(xs)`).
    owning_source: bool = False
    # The head declares temporaries the statement keeps until it ends
    # (`declares_temporaries`): the statement opens one scope of its own
    # for them, which the names it binds stay outside of. Decided at
    # lowering; the temporary planner and the emitter read it.
    head_scope: bool = False
    # Pre-declarations emitted in front of the loop (see THIRForEach).
    hoist_decls: tuple[HoistDecl, ...] = ()
    # See THIRForEach.
    deduced_borrow: str | None = None


class WithTargetArm(Enum):
    """Which as-target binding arm a `with` item takes -- decided
    at lowering. The value-typed REUSE arm stays gate-rejected: it would
    assign `&(__enter__())` into a value slot -- the BUGS.md
    ill-formed with-target-reuse family.

      * `NONE`       -- no target: `__ctx_N.__enter__();`
      * `VALUE`      -- value enter type: `auto <name> = __ctx_N.__enter__();`
      * `REF`        -- reference enter type: `auto& <name> = ...;`
      * `PTR_DECL`   -- fresh reassigned record target:
                        `T* <name> = &(__ctx_N.__enter__());` (the name joins
                        the F2 pointer-locals; `target_cpp` carries `T`)
      * `ASSIGN_PTR` -- reuse of a prior with's pointer-local target:
                        `<name> = &(__ctx_N.__enter__());`
      * `ASSIGN`     -- a value target the statement pre-declares outside
                        the scope it opens for its head (`head_scope`):
                        `<name> = __ctx_N.__enter__();`
      * `SCOPED_REF` -- a reference target that scope binds and the code
                        after it reads: `auto& <name> = ...;` aimed at by a
                        `T* __with_target_N` declared before the scope
                        (`target_cpp` carries `T`), through which the name
                        is bound again after it
      * `FRAME_SLOT` -- resumable frame_slot target (leaf `with`):
                        `<name>.emplace(__ctx_N.__enter__());`
      * `FRAME_FIELD` -- resumable plain frame-field target (leaf `with`):
                        `<name> = __ctx_N.__enter__();` (the name's storage
                        IS the frame member -- no local decl)
      * `FRAME_POINTER` -- resumable pointer-form frame target (leaf
                        `with`): a by-value result lands in the item's own
                        frame field, `<name> = &*(<field> = __ctx_N.__enter__());`
                        (`target_field`), a lent one is aimed at,
                        `<name> = &(__ctx_N.__enter__());`
    """
    NONE = auto()
    VALUE = auto()
    REF = auto()
    PTR_DECL = auto()
    ASSIGN_PTR = auto()
    ASSIGN = auto()
    SCOPED_REF = auto()
    FRAME_SLOT = auto()
    FRAME_FIELD = auto()
    FRAME_POINTER = auto()


@dataclass(frozen=True)
class THIRWithItem:
    """One `with` context manager: the manager binding + as-target facts.

    `manager_borrowed` mirrors sema's fact (an lvalue non-value manager binds
    `auto& __ctx_N = ...`; an rvalue owns via `auto`). `deref_manager` is the
    already-pointer-source deref (`*(...)`) for a borrowed manager rendered as
    `T*` (an F2 pointer-local name) -- the `_already_pointer_source` answer for
    the admitted subset. `can_suppress` / `takes_exc_val` are sema's
    `__exit__` facts (bool return / an `exc_val: Optional[BaseException]`
    second param); they pick the catch arms and the exc argument spellings.
    `target_cpp` is the PTR_DECL / SCOPED_REF arm's pointee type, pre-rendered at lowering
    (`lc.render_type`, the same source as an F2 borrow local's cpp_type).
    `frame_ctx` is the
    resumable leaf twin: the WITH_CONTEXT holder homing the owned manager
    in the frame (`THIRResumableFrame.with_owned_ctx_map`, declared by the
    printer), rendering `<holder>.emplace(...)` + the `auto& __ctx_N` bind
    through it; None keeps the plain bind."""
    binding: 'BindingRepr | None' = field(
        default=None, kw_only=True, compare=False, repr=False)
    ctx_expr: THIRExpr
    manager_borrowed: bool
    deref_manager: bool
    target: 'str | None'
    target_arm: WithTargetArm
    can_suppress: bool
    takes_exc_val: bool
    target_cpp: 'str | None' = None
    frame_ctx: 'THIRFrameHolder | None' = None
    # With `frame_ctx`: how the frame field takes the owned manager (the
    # storage-write decider's fill).
    manager_fill: 'WriteFill | None' = None
    # FRAME_POINTER over a by-value `__enter__` result: the frame's PTR_SLOT
    # holder the object lands in.
    target_field: 'THIRFrameHolder | None' = None
    # A FRAME_SLOT / FRAME_FIELD / FRAME_POINTER target: how it takes the
    # `__enter__()` result (the storage-write decider's fill).
    target_fill: 'WriteFill | None' = None


@dataclass(frozen=True)
class THIRWith(THIRStmt):
    """A sync `with` statement:

        auto[&] __ctx_N = <manager>;
        [<target binding>]
        try {
            <body>
            __ctx_N.__exit__({}, nullptr|{}, {});   // unless the layer terminates
        } catch (::tpy::BaseException& __exc_N) {   // only if suppress/exc_val
            if (!__ctx_N.__exit__({}, &__exc_N, {})) throw;   // can_suppress
            __ctx_N.__exit__({}, &__exc_N, {}); throw;        // else
        } catch (...) {
            __ctx_N.__exit__({}, nullptr|{}, {});
            throw;
        }

    Multiple items nest one try/catch layer per manager (innermost `__exit__`
    first). `N` draws from the module-cumulative `ctx.with_counter` via the
    emit-side counter sink. `body_terminates`
    is the `stmts_terminate(stmt.body)` fact, computed at lowering; the
    emitter folds it with the items' `can_suppress` flags into the per-layer
    normal-exit elision (`layer_terminates` propagation).
    While emitting the body, each layer sits on the emit-state finally-frame
    stack so `return`/`break`/`continue` inside the body render the inline
    `__exit__` chain. The
    async / resumable-generator lowerings of `TpyWith` are different emit
    shapes entirely and stay gate-rejected (the function gate).

    `hoist_decls` mirrors `THIRTry.hoist_decls`: a value var first-declared
    in the body and read after the statement pre-declares `{cpp} {name};`
    before the first manager binding."""
    items: tuple[THIRWithItem, ...] = ()
    body: tuple[THIRStmt, ...] = ()
    body_terminates: bool = False
    hoist_decls: tuple[HoistDecl, ...] = ()
    # The head declares temporaries the statement keeps until it ends
    # (`declares_temporaries`): the statement opens one scope of its own
    # for them, which the names it binds stay outside of. Decided at
    # lowering; the temporary planner and the emitter read it.
    head_scope: bool = False


@dataclass(frozen=True)
class THIRExceptHandler:
    """One `except` clause. Throw tier: a C++ catch arm -- `cpp_type` is the
    handler's exception type pre-rendered at lowering (`error_return_to_cpp`
    over the sema-qualified name); None is the bare `except:` -> `catch (...)`.
    `binding` is the `as` name (raw; emit escapes) -- the catch parameter IS
    the binding, `catch (const T& <binding_cpp>)`, no extra decl. Return
    tier: the single goto-dispatch handler -- `source_display` carries the
    SOURCE exception spelling for the `// except E:` comment (the
    un-rendered name), and a `binding` reads through the emitted
    `auto& <binding_cpp> = *__err_opt_N;` alias instead of a catch
    parameter. `binding_cpp` is the capture's own C++ name (the handler
    body's reads of `binding` spell it), never the Python name: a finally
    copied into the handler writes the function's variable of that name."""
    cpp_type: 'str | None'
    binding: 'str | None'
    binding_cpp: 'str | None'
    body: tuple[THIRStmt, ...] = ()
    source_display: 'str | None' = None


@dataclass(frozen=True)
class THIRTry(THIRStmt):
    """A sync `try` statement -- the finally_only and throw tiers.

    finally_only (no handlers) is the unified shape:

        <hoist decls>       // plain-value predecls
        {
            try {
                <try body>
            } catch (...) {
                <finally body>      // frame popped: inner exits walk OUTER frames
                throw;              // unless finally_terminates
            }
            <finally body>          // unless body_terminates
        }

    throw: a real C++ try with one catch arm per
    handler, `else` jumping past via `goto __after_else_N` (N from the
    module-cumulative `ctx.try_except_counter` through the emit-side sink),
    the whole try/except wrapped in the finally frame above when a finally
    is present.

    return: the goto dispatch around @error_return
    calls -- one outer brace, an optional `std::optional<E> __err_opt_N;`
    when the (single) handler binds, the try body emitted with the emit
    state's `try_except_label`/`try_except_err_opt` live (each fallible call
    inside renders its `goto __except_N` capture against them), else body,
    `goto __after_try_N;`, the labeled handler body (in_except_tier
    "return", so a bare `raise` re-raises as `return make_unexpected(...)`),
    `__after_try_N:;` -- all wrapped in the finally frame when a finally is
    present. `err_opt_cpp` pre-renders the binding's error type for the
    `__err_opt_N` decl (None when the handler has no binding).

    `hoist_decls` is the sema hoist (`PlacementTable.ahead_of(stmt)`) rendered at
    lowering as `(name, cpp_type)` pairs in sema's sorted order -- names spell
    RAW (no escape). The finally body re-emits at every exit
    site through the emit-state finally-frame stack (the with frames' stmt-list
    generalization): counters keep advancing per copy. `finally_terminates`
    is the last-stmt
    raise/return fact; `body_terminates` is the terminates fact of whatever
    the finally frame wraps -- `try_terminates_ignoring_finally` in every
    tier -- driving the normal-path finally elision. It deliberately excludes
    the finally's own termination: the finally runs last on every exit path,
    so folding it in (as whole-statement `stmts_terminate` does) would elide
    the fall-through copy of an always-raising/returning finally and stop it
    running at all. The async/resumable lowerings stay gate-rejected."""
    tier: TryTier = TryTier.FINALLY_ONLY
    try_body: tuple[THIRStmt, ...] = ()
    handlers: tuple[THIRExceptHandler, ...] = ()
    else_body: tuple[THIRStmt, ...] = ()
    finally_body: tuple[THIRStmt, ...] = ()
    hoist_decls: tuple[HoistDecl, ...] = ()
    body_terminates: bool = False
    finally_terminates: bool = False
    err_opt_cpp: 'str | None' = None


@dataclass(frozen=True)
class THIRRaise(THIRStmt):
    """A raise. `raise_expr` is the lowered operand: a construction
    (`raise X(args)`, lowered as any construction is) or a value (`raise e`,
    `raise make_error()`). `cpp_type` is the type form's class (`raise X` of
    a class built with nothing written), rendered `<cpp>{}`. Neither set is
    bare `raise` -> `throw;` (a C++ rethrow; sema restricts placement) --
    EXCEPT inside a return-tier handler body, where the emit state's
    in_except_tier makes it re-raise as
    `return ::tpy::make_unexpected(std::move(*__err_opt_N));`.

    The raised object renders as: `return_tier` (a ReturnException inside an
    @error_return body) -> the finally-aware
    `return ::tpy::make_unexpected(<object>);`, never a C++ throw;
    `via_virtual` -> `<object>{.__deref__()*deref_depth}.__raise__();`, the
    class's dispatching `__raise__` -- set for a @virtual_raise class and for
    every value operand, whose dynamic Throwable type the vtable preserves (a
    direct `throw expr` would slice a borrow source); otherwise
    `throw <object>;` (a fresh construction: static and dynamic types
    coincide). `deref_depth` mirrors sema's `.__deref__()` count for a
    `Box[Throwable]` source.

    `cause` is the `from` clause's expression statement, run after the
    object is built and before it is raised; a fresh object built ahead of
    it is held (`held`, the statement's held temp) and raised from the
    temp -- moved into a throw or `make_unexpected`."""
    cpp_type: 'str | None' = None
    via_virtual: bool = False
    return_tier: bool = False
    raise_expr: 'THIRExpr | None' = None
    deref_depth: int = 0
    # A return-tier raise or re-raise returns: `THIRReturn.staged`.
    staged: bool = False
    cause: 'THIRStmt | None' = None
    held: tuple['THIRArgTemp', ...] = ()


@dataclass(frozen=True)
class THIRErrorReturnUnwrap(THIRExpr):
    """An @error_return call in EXPRESSION position -- the statement-expression
    unwrap: `({ auto __er_N = <call>; <check>
    ::tpy::unwrap_ref_move(*__er_N); })` for a value-type result, and
    `::tpy::unwrap_step(({ ...; std::move(*__er_N); }))` otherwise
    (`value_form` folds the `ret_type.is_value_type()` verdict at
    lowering). The check renders from the emit state: goto-except inside a
    return-tier try body (with the `as`
    capture when the handler binds), propagate inside an @error_return body,
    panic otherwise. `__er_N` draws from the module-cumulative
    try_except_counter sink. `result_type` is the callee's SUCCESS type."""
    call: THIRExpr
    value_form: bool = True

    @property
    def leaves_function(self) -> bool:
        # Its check returns, or jumps to a handler.
        return True


@dataclass(frozen=True)
class THIRErrorReturnBind(THIRStmt):
    """A var-decl / name-assign whose init is a DIRECT @error_return call --
    the statement-level unwrap block:

        [<cpp_type>* <name>;]           // first binding, pointer local
        {
            auto __try_tmp_N = <call>;
            <check>                     // goto-except / propagate / panic
            <name> = ::tpy::unwrap_ref_move(*__try_tmp_N);
        }

    A first binding of a value local is initialized from the block instead:

        <cpp_type> <name> = ({ auto __try_tmp_N = <call>; <check>
                               ::tpy::unwrap_ref_move(*__try_tmp_N); });

    `decl_cpp` is the declaration's pre-rendered C++ type (`unwrap_ref_type(
    fi.return_type).to_cpp()`), None when the name is
    already declared (a reassign, or a try-hoisted local). `ptr_rebind`
    switches the bind line to a rebind-slot pointer reseat
    (`<name> = &*::tpy::slot_write(__slot_N,
    ::tpy::unwrap_ref_move(*__try_tmp_N));`) --
    the `_ptr_from_rvalue_slot` arm.
    `alias_bind` switches it to the borrow-aliasing pointer bind
    (`<name> = &(::tpy::unwrap_ref(*__try_tmp_N));` -- an aliasing result
    into a hoisted pointer target -- the aliases-and-pointer-local arm). Other aliasing-result target shapes and slot-less pointer
    targets are gate-rejected. `name` is raw; emit escapes. A non-None
    `target` replaces the name on the bind line with the rendered lvalue
    (`this->p = ::tpy::unwrap_ref_move(*__try_tmp_N);` -- the non-name
    branch, rendered as a plain lvalue)."""
    binding: 'BindingRepr | None' = field(
        default=None, kw_only=True, compare=False, repr=False)
    name: str
    call: THIRExpr
    decl_cpp: 'str | None' = None
    ptr_rebind: bool = False
    # With `ptr_rebind`: the reseat's storage verdict and OWN slot pointee
    # spelling (see THIRAssign.rebind_storage).
    rebind_storage: 'RebindStorage | None' = None
    slot_cpp: 'str | None' = None
    # With `ptr_rebind`: an open-result local's write (`THIRAssign.open_reseat`).
    open_reseat: 'str | None' = None
    # With `open_reseat` in a resumable frame: the frame field the ptr-slot
    # prescan reserved for the site, the slot in place of one of its own.
    frame_slot: 'str | None' = None
    alias_bind: bool = False
    target: 'THIRExpr | None' = None
    # How the bound local or its slot of its own takes the checked value
    # (the storage-write decider's fill).
    fill: 'WriteFill | None' = None
    # Its propagate check returns: `THIRReturn.staged`.
    staged: bool = False
    # See THIRAssign.own_slot.
    own_slot: THIRRebindSlot | None = field(
        default=None, kw_only=True, compare=False, repr=False)

    @property
    def bound_name(self) -> str:
        return self.name

    @property
    def own_slot_cpp(self) -> 'str | None':
        """What the storage of its own the pointer bind fills holds, else
        None (an in-place write, or no pointer bind)."""
        if (not self.ptr_rebind or self.target is not None
                or self.frame_slot is not None
                or self.rebind_storage is RebindStorage.IN_PLACE):
            return None
        return self.slot_cpp


@dataclass(frozen=True)
class THIRErrorReturnDiscard(THIRStmt):
    """An @error_return call in statement position, result discarded:

        {
            auto __try_tmp_N = <call>;
            <check>                     // goto-except / propagate / panic
        }
    """
    call: THIRExpr
    # Its propagate check returns: `THIRReturn.staged`.
    staged: bool = False


@dataclass(frozen=True)
class THIRMatchBinding:
    """A capture / `as` name bound to the whole subject in a scalar-tier
    arm. `mode` folds the value-subject arms at lowering:
    'assign' (a hoisted / pre-declared local -- plain `name = subject;`,
    including a hoisted pointer-local aliasing a pointer-repr subject),
    'assign_addr' (a hoisted pointer-local aliasing a value lvalue subject
    -- `name = &(subject);`), 'assign_move' (a hoisted owned-optional slot
    moving from a materialized rvalue subject -- `name =
    std::move(subject);`), 'copy' (sema's `bind_by_value` free-copy scalar
    -- `auto name = subject;`), 'ref' (`auto& name = subject;`),
    'frame_emplace' (a resumable dispatch-hook capture into a frame_slot
    local -- `name.emplace(subject);`, re-keyed from the frame facts by
    `_hook_mode_binding`). The name is raw; emit escapes. `from_case_var` (union tier) binds against the
    arm's `__case_{i}` extraction alias (or the composed `std::get` when
    no alias was drawn) instead of the subject. A FIELD capture
    (`case C(f=name)`) carries `subject_suffix=".f"`: the emit composes
    `{prefix}{base}{suffix}` for the RHS, the base being the subject (record
    tiers) or the alias
    (union tiers). NESTED sub-patterns extend the same composition:
    `subject_prefix` carries the left half of a `std::get<T>(...)` wrap
    (a union-field guard's extraction); mode 'field_alias' is the
    `auto& __field_{base}_{f} = ...;` temp drawn for keyword captures under
    a union-field guard -- its NAME is
    derived at emit from the runtime base spelling (`name` holds the
    FIELD name), and later rows reach it via `base_name`, which switches
    a row's base from the subject to a previously-bound name (a field
    alias, or an `as` name whose nested keywords bind through it)."""
    binding: 'BindingRepr | None' = field(
        default=None, kw_only=True, compare=False, repr=False)
    name: str
    # 'assign' | 'assign_addr' | 'assign_move' | 'copy' | 'ref'
    # | 'frame_emplace' | 'field_alias'
    mode: str
    from_case_var: bool = False
    subject_suffix: str = ""
    subject_prefix: str = ""
    base_name: 'str | None' = None
    # field_alias rows only: the PLAIN field path accumulated between the
    # base and this guard (e.g. ".v" for `W(v=A(n=...))` where `v` is a
    # non-union field). The temp name derives from the accumulated path --
    # the emit composes `{base}{alias_path}` before sanitizing, or the name
    # would drop those segments.
    alias_path: str = ""
    # 'assign_move' only: how the hoisted owning optional takes the moved
    # subject (the storage-write decider's fill).
    fill: 'WriteFill | None' = None


@dataclass(frozen=True)
class THIRMatchArmEntry:
    """One source `case` inside a THIRMatchArm group. `binding` is the arm
    block's
    first line (a `case x:` capture or a `case <pattern> as z:` name);
    `guard` is the lowered guard, rendered raw (`if (guard)`) -- bool-typed
    and call-free by the gate, so no truthy wrap and no temp flush point
    needed. `loc` feeds the source comment (only each group's FIRST entry
    is commented; the chain tiers comment every arm -- their groups
    are single-entry)."""
    body: tuple[THIRStmt, ...] = ()
    loc: 'SourceLocation | None' = None
    binding: 'THIRMatchBinding | None' = None
    # `case x as y:` binds the whole subject TWICE. These render on the
    # lines before `binding`, off the same base, each with its own folded
    # mode (the two names need not share a hoist verdict).
    pre_bindings: tuple[THIRMatchBinding, ...] = ()
    guard: 'THIRExpr | None' = None
    # Resumable MatchDispatch mode: the arm BODY lives in the state machine
    # (an ordinary block chain the printer walks), so `body` stays empty and
    # the emit calls the printer's arm hook with the arm's source case at
    # the body point instead. None for sync matches.
    arm_case: 'TpyMatchCase | None' = field(default=None, compare=False)
    # Union tier: the arm's numeric variant index (`_variant_index` over
    # the wrapper's full member ordering, computed at lowering) and the
    # `__case_{i}` extraction alias -- emitted as
    # `auto& __case_i = [*]std::get<idx>(subject);` when sema narrowing
    # (or a field binding, deferred) needs it; arm-body reads of the
    # subject were renamed to the alias at lowering (the U3 mechanic).
    variant_index: 'int | None' = None
    case_alias: 'str | None' = None
    # Record/union field sub-patterns. `field_conds` are the field-condition
    # literal arms as (prefix, suffix) pairs around the runtime
    # base spelling (only known at emit: `__match_subject_N` for the record
    # tiers, `__case_{idx}` for the guarded-union tier) -- the emit composes
    # `{prefix}{base}{suffix}`, `&&`-joined. `field_bindings` are the
    # keyword captures (`subject_suffix` carries the `.field` accessor).
    # `or_conds` marks an or-pattern arm of condition-only class
    # alternatives: one (possibly empty after the wildcard-alt clear /
    # empty-alt skip) tuple of cond groups, `||`-joined in parens; None for
    # non-or arms. Or-arms never carry bindings (they are dropped --
    # gate-rejected, see BUGS.md).
    field_conds: tuple[tuple[str, str], ...] = ()
    field_bindings: tuple[THIRMatchBinding, ...] = ()
    or_conds: 'tuple[tuple[tuple[str, str], ...], ...] | None' = None
    # Optional-chain tiers (if_elif_optional[_guarded]): the arm condition as
    # an ||-join -- a tuple of (paren, pieces)
    # groups, each piece a (prefix, suffix) pair around the subject spelling
    # (the null/has-value tests and the `(*subj) == lit` / `(*subj).f == lit`
    # compares reference the subject once each), pieces `&&`-joined per group,
    # a group parenthesized iff `paren` (or-pattern alternatives, except the
    # bare null alternative). None is the always-matching wildcard/capture
    # arm (`{` / `} else {`, and the guarded tier's bare block).
    opt_conds: 'tuple[tuple[bool, tuple[tuple[str, str], ...]], ...] | None' \
        = None
    # Polymorphic tiers (poly_if_elif / poly_guarded). A class arm carries
    # `poly_cast` -- the C++17 if-init `Sub* __mpoly_i = <cast>` as a
    # (prefix, suffix) pair around the subject spelling (the cast RHS goes
    # through the shared `narrow_cast_rhs` chokepoint at lowering, so
    # dynamic_cast vs dyn_adapter_cast and const-ness are folded) -- plus
    # `poly_ref_decl`, the fully-rendered `Sub& __case_i = *__mpoly_i;`
    # alias line (`case_alias` names it for bindings and the narrowed
    # subject reads). An or-pattern arm carries `poly_or_conds`: one
    # pre-rendered `(<cast> != nullptr)` (prefix, suffix) pair per
    # alternative, `||`-joined at emit. The poly-guarded tier composes
    # `field_conds` around the ALIAS (like the guarded-union tier), not
    # the subject.
    poly_cast: 'tuple[str, str] | None' = None
    poly_ref_decl: 'str | None' = None
    poly_or_conds: 'tuple[tuple[str, str], ...] | None' = None
    # The `stmts_terminate` fact of the source case body (set by the
    # lowering's `_case_entry`): the goto tiers write no
    # `goto __match_end_N`, the switch tiers no `break;`, after a body
    # that never falls out.
    body_terminates: bool = False
    # The value sema proved the guard always has (`TpyMatchCase.decided`):
    # a guard decided False never enters the arm, so it runs for its
    # effects alone and the next arm follows.
    decided: bool | None = None


@dataclass(frozen=True)
class THIRMatchArm:
    """One arm GROUP of a scalar-tier THIRMatch. `labels` are
    per-alternative spellings pre-rendered at lowering: for the switch
    tiers, C++ case labels (`_enum_member_cpp` for enum members, or a bare
    int spelling; an or-pattern carries one label per alternative, stacked
    `case A:` lines sharing one block); for the if/elif tiers,
    a comparison RHS (the emit composes
    `{subject} == {rhs}`, ||-joined for or-patterns). Empty `labels` is the
    always-match arm -> `default:` (grouped last) or the chain's
    `} else {` / bare `{` block. The chain
    tiers keep one source case per group (source order); the switch tiers
    merge same-label cases into one group whose `entries` emit as a guard
    chain (guarded-first, unguarded-last --
    sema's duplicate-case check enforces the order)."""
    labels: tuple[str, ...] = ()
    entries: tuple[THIRMatchArmEntry, ...] = ()


@dataclass(frozen=True)
class THIRMatch(THIRStmt):
    """A `match` statement -- the unguarded scalar tiers: the switch tiers
    (M1: switch_enum / switch_primitive) in their no-guard/no-capture shape,
    and the if/elif tier
    (M2: bool/BigInt/float/str subjects below the str switch-dispatch
    threshold) as an unguarded `==` chain --
    source-order arms, wildcard as the final `} else {`, no end label, no
    counter draw beyond the subject, and no `default:`/`break;` (a chain is
    not a switch, so `break` in an arm needs no goto escape either). The
    switch shape:

        <hoist decls>                       // plain-value predecls
        auto& __match_subject_N = <subj>;   // auto for rvalue subjects
        switch (__match_subject_N) {
        // case A:
        case A: {
            <body>
            break;                          // unless <body> terminates
        }
        default: break;                     // synthetic, non-exhaustive only
        }
        ::std::unreachable();               // exhaustive + all arms terminate

    `N` draws from the per-function emit-state match counter --
    `ctx.match_counter` resets per function in `reset_scope` (the
    iter_counter precedent), NOT the module-cumulative with/try sinks. The
    emitter brackets the switch with the emit-state `switch_depth` (zeroed
    around loop bodies) so a `break` in an arm
    body inside a loop renders the `goto __loop_break_M` escape (M off
    the per-function iter_counter, the label after the loop's close brace)
    instead of a switch-eating bare `break;`. Guards, captures/as bindings,
    the if-elif tiers, and every non-scalar subject stay gate-rejected;
    guarded groups' second counter draw (`__match_end_N` / `__match_default_N`)
    never happens in this tier."""
    # 'switch_enum' | 'switch_primitive' | 'if_elif' | 'if_elif_guarded'
    # | 'switch_union' | 'guarded_union' | 'if_elif_record' | 'guarded_record'
    # | 'optional_partition' | 'if_elif_optional' | 'if_elif_optional_guarded'
    # | 'switch_str' | 'poly_if_elif' | 'poly_guarded'
    strategy: str = "switch_enum"
    subject: 'THIRExpr | None' = None
    subject_ref: bool = True          # auto& (lvalue subject) vs auto
    # A `None` subject binds nothing (`subject` is None): what it runs, if
    # anything, is this statement, evaluated once before the first arm.
    subject_effect: 'THIRStmt | None' = None
    arms: tuple[THIRMatchArm, ...] = ()
    hoist_decls: tuple[HoistDecl, ...] = ()
    # The head declares temporaries the statement keeps until it ends
    # (`declares_temporaries`): the statement opens one scope of its own
    # for them, which the names it binds stay outside of. Decided at
    # lowering; the temporary planner and the emitter read it.
    head_scope: bool = False
    is_exhaustive: bool = False
    emit_unreachable: bool = False    # is_exhaustive AND every arm terminates
    synthetic_default: bool = False   # no wildcard AND not exhaustive
    # The needs_default_goto fold: a user default exists
    # AND some labeled group is entirely guarded -- its chain's last `else`
    # is `goto __match_default_N;` onto the `default: __match_default_N: {`
    # label, N drawing the second per-function counter bump (before the
    # switch head).
    default_goto: bool = False
    # switch_union: per variant index, whether the subject holds that
    # member by pointer -- `*std::get<I>(...)` vs `std::get<I>(...)`
    # (`UnionType.member_is_pointer` at the subject's holder).
    member_pointers: tuple[bool, ...] = ()
    # switch_union: a recursive-alias wrapper subject dispatches through
    # its `.value` variant member (`switch (subj.value.index())`, `std::get`
    # over `subj.value`); it holds no member by pointer.
    wrapper_value: bool = False
    # optional_partition (O1): the optimized-Optional shape over a
    # pointer-repr `Optional[F1-record]` name subject. The None prefix arm
    # (body/loc; bindings gate-rejected -- a None-arm `as` is a sema error
    # and a full-Optional capture defeats the partition) emits inside
    # `if (subj == nullptr) { ... } else {`; None here is the no-None-arm
    # form (`if (subj != nullptr) {`). The else block draws the
    # `__match_inner_N` deref alias (SAME counter value as the subject --
    # both numbered off one bump) and `arms` holds the single
    # always-match inner arm (the no-field
    # `{ }` block; sema's unreachable-arm rule caps the unguarded inner
    # dispatch at one). Its binding binds vs the inner alias.
    none_entry: 'THIRMatchArmEntry | None' = None
    # optional_partition: the None test the split takes on the subject, as
    # THIRIsNone decides it -- the null compare of a pointer subject by
    # default, a value Optional's `has_value` (`none_value_repr`), or on a
    # subject whose C++ type depends on a type parameter the runtime's
    # form-neutral reader `opt_has_value` (`none_trait_repr`).
    none_value_repr: bool = False
    none_trait_repr: bool = False
    # optional_partition, value-repr widening (O2): `inner_strategy` selects
    # the multi-arm inner dispatch over the `__match_inner_N` alias --
    # 'switch_enum' / 'switch_primitive' reuse the grouped-switch emit,
    # 'if_elif' the unguarded `==` chain (the inner-dispatch calls). None
    # keeps the O1 single-arm shape.
    inner_strategy: 'str | None' = None
    # The chain-optional tiers (if_elif_optional / if_elif_optional_guarded)
    # cover the non-partitioned
    # Optional subject shapes: per-arm pre-rendered conditions ride each
    # entry's `opt_conds`; a class arm's field captures bind against the
    # `(*subj)` deref (the emit's base for `field_bindings`); a whole-subject
    # binding with `from_case_var` binds the deref, without it the full
    # Optional (sema's binds_full_optional). The unguarded tier is the plain
    # chain (`if`/`} else if`/`} else`); the guarded tier the standalone-if +
    # `goto __match_end_N` shape (second counter draw), guards nested inside
    # the arm block after the bindings.
    #
    # switch_str -- a discriminator dispatch (a str
    # subject at or above STRING_SWITCH_THRESHOLD unguarded literal
    # alternatives): the guarded-literal prefix arms (`str_guarded`,
    # standalone `if (subj == "lit") {` blocks + the goto tail), the
    # discriminator switch over `subj.size()` (`str_disc_kind` 'length') or
    # `static_cast<unsigned char>(subj[i])` behind a `size() >= i+1` guard
    # ('char_at', `str_disc_param` = i), `arms` as buckets in ascending
    # disc-value order (labels[0] pre-rendered via `case_label`; each entry
    # one (case, string) pair -- an or-arm's body re-lowered per alternative
    # like the union or-bind), and the trailing wildcard/capture arms
    # (`str_trailing`, block + goto tail). The end label draws the second
    # per-function counter bump, like the guarded tiers.
    str_disc_kind: 'str | None' = None
    str_disc_param: 'int | None' = None
    str_guarded: tuple[THIRMatchArmEntry, ...] = ()
    str_trailing: tuple[THIRMatchArmEntry, ...] = ()


class PrintForm(Enum):
    """How a `print()` argument is wrapped in the `std::cout << ...` chain --
    decided at lowering from the arg's resolved type, so the emitter renders the
    chosen wrapper without re-inspecting types (the common-arg subset).

      * `RAW`     -- direct `<<` (a wider fixed-int, or a `THIRStrLiteral`).
      * `INT8`    -- `static_cast<int>(...)`, so an 8-bit int isn't printed as a char.
      * `BOOL`    -- `::tpy::print_bool(...)` (Python-style `True`/`False`).
      * `FLOAT`   -- `::tpy::print_float(...)` (Python-style float formatting).
      * `FLOAT32` -- `::tpy::print_float(static_cast<double>(...))` (the float
        overload takes double).
      * `BYTES`   -- `::tpy::BytesPrinter(...)` (Python-style `b'...'` repr).
      * `VARARGS` -- `::tpy::VarargsPrinter(...)` on a whole `*args` body
        view, which Python prints tuple-style.
      * `VALUE_GENERIC` -- `::tpy::ValuePrinter(...)` on an open type-param
        value, which dispatches the formatting at runtime (the TypeParamRef
        arm; a `bool` T must print True/False, not 1/0).
      * `LIST`/`SET`/`DICT` -- the container-printer wraps; currently only
        comprehension args take these.
      * `OPT_VAL` -- `::tpy::print_optional_val(...)` on the whole (bare,
        un-narrowed) value-repr `Optional[int/char/str]` (the value-repr
        Optional arm, plain form).
      * `OPT_PTR` -- `::tpy::print_optional(...)` on a bare pointer-repr
        `Optional[F1-record]` NAME (the pointer-repr arm, CTAD form:
        a record inner streams via its own operator<<, no Formatter).
      * `EACH` -- a `*xs` star segment: `::tpy::PrintEach(...)` over the
        borrowed sequence, each element written with the arg's `star_elem`
        wrap. Its length is known only at run time, so a chain holding one
        renders through `::tpy::PrintJoin`, which owns the separators.
    """
    RAW = auto()
    INT8 = auto()
    STR = auto()  # `::tpy::__str__(...)` -- a union-typed arg (std::variant
                  # has no operator<<; the per-alternative visitor dispatch),
                  # or an @native enum (no operator<< is emitted for it)
    BOOL = auto()
    FLOAT = auto()
    FLOAT32 = auto()
    BYTES = auto()
    LIST = auto()
    SET = auto()
    DICT = auto()
    TUPLE = auto()  # `::tpy::TuplePrinter(...)` -- a value-tuple name arg
    VARARGS = auto()
    VALUE_GENERIC = auto()
    BYTEARRAY = auto()  # `::tpy::ByteArrayPrinter(...)` -- a bytearray name
    OPT_VAL = auto()
    OPT_VAL_FMT = auto()  # `print_optional_val<FMT, INNER>(...)` -- an inner
                          # whose C++ type has no plain operator<< (container /
                          # tuple / bytes / bytearray) needs an explicit
                          # Formatter; FMT rides `opt_fmt_cpp`
    OPT_PTR = auto()
    OPT_PTR_FMT = auto()  # the pointer-repr twin, `print_optional<FMT, INNER>`
    EACH = auto()


@dataclass(frozen=True)
class THIRPrintArg:
    """One `print()` argument: the lowered expression + how the emitter wraps it.
    `print_form` is named distinctly from `THIRExpr.form` (the unrelated
    borrow/storage axis) to keep the two from being conflated. `opt_inner_cpp`
    carries the Optional inner's C++ spelling for the templated
    `OPT_VAL_FMT`/`OPT_PTR_FMT` wrappers (None
    for every other form); `opt_fmt_cpp` the Formatter for both.
    `deref` streams the referent of a pointer-shaped read (`(*std::get<1>(t))`
    -- a borrow-tuple record element): print is a VALUE position, so the
    pointer the element read hands back has to be dereferenced here rather
    than by a member access.

    An `EACH` arg's `star_elem` is the wrap of ONE element: its `expr` is the
    placeholder the per-element formatter binds (`__e`), so every element
    form renders through the same arms a positional arg takes."""
    expr: THIRExpr
    print_form: PrintForm
    opt_inner_cpp: str | None = None
    deref: bool = False
    opt_fmt_cpp: str | None = None
    star_elem: 'THIRPrintArg | None' = None


@dataclass(frozen=True)
class THIRPrintChain(THIRExpr):
    """The `std::cout << a0 << " " << a1 << ... << "\\n"` chain as an
    EXPRESSION -- the body of a void print-call lambda (the enclosing
    THIRLambda adds the `;`). Plain `print(args)` only: the
    default sep/end literals, no file/flush kwargs -- those shapes
    reject."""
    args: tuple[THIRPrintArg, ...] = ()


@dataclass(frozen=True)
class THIRPrint(THIRStmt):
    """A `print(<args>)` statement. Default sink `std::cout`; a `file=` kwarg
    rides `sink_expr` and emits `::tpy::as_ostream(<sink>) << ...` (the sink
    expr lowers in value position, so a pointer-typed
    global like `sys.stderr` renders `(*...)`). The slice admits the
    `sep=`/`end=`/`file=` kwargs (sep/end a str literal or a resolved str-value
    NAME) and excludes `flush=`. Emits `<sink> << a0 << SEP << a1 << ...
    << END;`. A literal separator/end rides `sep_value`/`end_value` (the
    Python VALUE, rendered via cpp_string_literal_expr; None suppresses the
    token entirely -- the empty-literal
    skip); a runtime one rides `sep_expr`/`end_expr` and wins over the value
    slot. An EVALUATED kwarg source (anything but a literal or a plain name)
    rides a THIRArgTemp there, so the chain's repeated sep token reads one
    evaluation, ordered after the args.
    Every chain ends in the `::tpy::check_signals` manipulator: print is a
    Ctrl-C check point, raised after the line is written.
    Each arg carries its PrintForm wrap (scalar/str/bytes/enum forms,
    the container/tuple printer wraps, records raw); args outside the wrap
    set reject."""
    args: tuple[THIRPrintArg, ...] = ()
    sep_expr: 'THIRExpr | None' = None
    end_expr: 'THIRExpr | None' = None
    sep_value: 'str | None' = " "
    end_value: 'str | None' = "\n"
    sink_expr: 'THIRExpr | None' = None
    # A literal `flush=True` appends `<< std::flush` after the end token
    # runtime flush values reject.
    flush: bool = False


@dataclass(frozen=True)
class THIRCompInsert(THIRStmt):
    """The insert leaf of a THIRComprehensionBlock body, into the block's
    `__result`: `push_back(element)` (list), `insert(element)` (set),
    `insert_or_assign(key, value)` (dict). Its operands' temporaries flush
    right above it, once per iteration that reaches it.

    `key_first` (a dict whose value moves the loop var): insert_or_assign
    leaves its two arguments unsequenced, so a key reading the moved-from
    loop var would be a use-after-move -- the key evaluates into a
    `__dk_N` local first:

        auto __dk_N = <key>;
        __result.insert_or_assign(std::move(__dk_N), <value>);"""
    kind: str                             # "list" | "set" | "dict"
    element: 'THIRExpr | None' = None
    key: 'THIRExpr | None' = None
    value: 'THIRExpr | None' = None
    key_first: bool = False


@dataclass(frozen=True)
class THIRExprStmt(THIRStmt):
    """A bare expression statement evaluated for its side effects (`foo(x)`).
    Currently only a same-module free-function call reaches here (via the
    call-lowering admission checks, statement position -- a discarded scalar
    or `None` return); the emitter renders `<expr>;`."""
    expr: THIRExpr
    # A discarded expression statement (`n < 2`, `p.x`, `n + 1`, a bare
    # name or literal) renders `(void)(<expr>);`: the operands still
    # evaluate, but without the cast GCC's -Wunused-value rejects the pure
    # forms under -Werror. A discarded CONSTRUCTION (`Tick(k)`, `str(s)`)
    # takes it too: `T(name);` in statement position declares `name`.
    # Lowering decides this per row -- the render must not re-derive it by
    # inspecting the expression's shape.
    void_cast: bool = False
    # The values the statement evaluates once, in order, before the
    # expression: argument temps it declares, which the expression reads
    # again by name (`THIRTempRead`) -- an augmented subscript's receiver
    # and key parts.
    held: tuple['THIRArgTemp', ...] = ()


# --- Function / module ---


@dataclass(frozen=True)
class THIRParam:
    name: str
    type: TpyType
    borrowed_record: THIRBorrowedRecord | None = None
    optional_layout: THIROptionalLayout | None = None
    union_layout: THIRUnionLayout | None = None
    tuple_layout: THIRTupleLayout | None = None
    # The parameter as its callable declares it; None when unpublished (a
    # hand-built body).
    decl: ParamDecl | None = None
    # The source expression a compiler-made parameter stands for (a
    # generator expression's source, built where the expression is
    # written), which a diagnostic spells it by; None for a declared one.
    source_span: SourceLocation | None = field(default=None, compare=False)
    # The body rebinds the parameter and its passed form cannot be
    # reassigned (`param_needs_copy_for_reassign`): the body holds an owned
    # copy (a sync body's `THIRParamCopy`, a frame's owned field).
    rebound_owned: bool = False

    @property
    def passing(self) -> ParamPassing | None:
        """How the signature passes it: as declared."""
        return None if self.decl is None else self.decl.passing


@dataclass(frozen=True)
class THIRLambdaParam:
    """A lambda's parameter, and the position that decides how it is
    declared: as a `def` does, over an iterable's element, or as a
    `std::function` does."""
    param: THIRParam
    position: Position


@dataclass(frozen=True)
class THIRNestedSignature:
    """A nested def's parameters and result as it declares them."""
    params: tuple[THIRParam, ...]
    result: ResultDecl


def incoming_storage_names(root: 'THIRFunction | THIRConstructor | THIRResumableLeaves | THIRResumableFrame'
                           ) -> dict[str, str]:
    """The C++ name `root`'s signature gives each parameter its body
    rebinds (`THIRParam.rebound_owned`). None for a resumable frame: its
    owned field keeps the parameter's name."""
    if not isinstance(root, (THIRFunction, THIRConstructor)):
        return {}
    return {p.name: incoming_param_name(p.name) for p in root.params if p.rebound_owned}


def declares_error(signature: 'THIRCallableSignature | THIRNestedSignature | None') -> bool:
    """Whether a body lowered under `signature` hands its errors back as
    values (`@error_return`). None is a body with no declaration of its
    own (a constructor being lowered, a hand-built body)."""
    return (signature is not None and signature.result is not None
            and signature.result.error is not None)


@dataclass(frozen=True)
class THIRFunctionLayout:
    """Per-function codegen layout facts (from sema's per-function scan).

    Empty for the straight-line value-scalar slice; the fields exist so the
    emitter reads layout off THIR rather than the analyzer as coverage grows.
    """
    hoisted_locals: frozenset[str] = frozenset()
    movable_locals: frozenset[str] = frozenset()
    reassigned_locals: frozenset[str] = frozenset()


@dataclass(frozen=True)
class THIRFunction:
    """A function body. One whose signature declares an error
    (`declares_error`) returns a success value: bare `return` renders
    `return {};` and a void body appends the trailing `return {};` (unless
    `body_terminates` -- the `stmts_terminate` fact of the source body,
    computed at lowering -- says the end is unreachable)."""
    name: str
    params: tuple[THIRParam, ...]
    return_type: TpyType
    body: tuple[THIRStmt, ...]
    layout: THIRFunctionLayout
    body_terminates: bool = False
    receiver: THIRBorrowedRecord | None = None
    # The contract the body lowers under; with a `resolved_callee` it is that
    # callee's signature object. None only for a hand-built body.
    signature: THIRCallableSignature | None = None
    resolved_callee: THIRResolvedCallee | None = None
    # The mutable clone of an `@auto_readonly` def: it publishes the
    # identity its const clone defines, but is not that definition.
    access_twin: bool = False
    temp_plan: THIRTempPlan | None = None
    # None means unpublished (a hand-built body), never an empty inventory.
    storage_facts: THIRStorageFacts | None = None
    # The trait-form `T | None` results and locals sema refuses per
    # instantiation, by (name, declaring line, scope)
    # (`FunctionInfo.opt_trait_slots`); None for a body with no record.
    opt_trait_slots: 'frozenset[OptTraitKey] | None' = None


def declared_param_type(typ: TpyType) -> TpyType:
    """A parameter's type without its reference and access wrappers. An
    explicit `@readonly` / `@pure` method body reads its parameters as
    readonly while the callee signature keeps the declared type; the
    access is the passing's fact, compared separately."""
    return unwrap_ref_type(unwrap_readonly(unwrap_ref_type(typ)))


def receiver_param(receiver: THIRBorrowedRecord) -> THIRParam:
    """A method's receiver as the parameter 0 its callee signature binds,
    passed at the receiver's access."""
    return THIRParam("self", receiver.type, borrowed_record=receiver,
                     decl=receiver_decl(receiver.type, receiver.readonly))


def effective_params(root: 'THIRFunction | THIRConstructor | THIRResumableLeaves | THIRResumableFrame'
                     ) -> tuple[THIRParam, ...]:
    """The parameters a callee signature of body `root` binds, in order: the
    receiver of a method body first, then the declared parameters."""
    return body_header(root).bound_params


@dataclass(frozen=True)
class THIRMilInit:
    """One member-initializer-list entry, rendered `field_cpp(value)` (or
    `field_cpp(std::move(value))` when `move`).

    `field_cpp` is the C++ member name (escape resolved at lowering, like
    `THIRFieldAccess.field_cpp`); `value` is the field's initializer expression
    (a borrow/storage form convert -- `ptr_to_optional` -- arrives as a
    `THIRFormConvert` on `value`). `move` wraps the value in `std::move` -- an
    own-param source consumed at its last use (M3b-move); it is MIL-local (the
    general auto-move stays deferred) and never co-occurs with a `ptr_to_optional`
    convert (an own source skips that arm)."""
    field_cpp: str
    value: THIRExpr
    move: bool = False
    field_identity: THIRFieldIdentity | None = None


@dataclass(frozen=True)
class THIRBaseInit:
    """A base-class initializer in a derived constructor's member-init-list:
    `Base(args)`, emitted before the field inits (M3d). `base_cpp` is the base's
    rendered C++ name (`super_parent_type.to_cpp()`); `args` are the lowered
    `super().__init__(...)` argument
    expressions, rendered at emit (M3d-1 admits eligible-scalar args only).
    `base` is the base's identity, spelled as a layout's ancestors are."""
    base_cpp: str
    args: tuple[THIRExpr, ...]
    base: NominalType


@dataclass(frozen=True)
class THIRConstructor:
    """A lowered constructor: only the member-init-list + body tail that
    `gen_record_decl` emits, NOT the signature (the skeleton emits that --
    only the body/tail comes from THIR).

    `mil_inits` are the hoisted field initializers in source order; `base_inits`
    are the base-class initializers (M3d; empty for a flat record); `body` is the
    non-init constructor body (M3c). The M3a slice is pure-MIL -- every field init
    hoists, so `body` is empty and the emitted C++ body is `{}`.

    `record_name` and `params` model the constructor faithfully but are not
    read by the tail-only emitter (the skeleton emits the signature); they are
    the inputs a future signature-emit increment would consume."""
    record_name: str
    params: tuple[THIRParam, ...]
    mil_inits: tuple[THIRMilInit, ...]
    base_inits: tuple[THIRBaseInit, ...] = ()
    body: tuple[THIRStmt, ...] = ()
    record_layout: THIRRecordLayout | None = None
    temp_plan: THIRTempPlan | None = None
    storage_facts: THIRStorageFacts | None = None
    # As `THIRFunction.opt_trait_slots`, the `__init__` body's.
    opt_trait_slots: 'frozenset[OptTraitKey] | None' = None
    # The construction result the `__init__` declares (`result_decl`), a
    # generic record's included; None on a hand-built constructor.
    result: ResultDecl | None = None


@dataclass(frozen=True)
class THIRInheritedConstructor:
    """A record with no `__init__` of its own that constructs through its
    one direct struct base's constructors (`using Base::Base;`): the
    record's layout and the base whose constructor runs. Published only for
    a record that adds nothing the base's constructor does not build -- no
    own fields and no own special members."""
    record_layout: THIRRecordLayout
    base: NominalType


@dataclass(frozen=True)
class THIRResumeExtraction:
    """What a resume case's re-extraction of one narrowing subject is
    spelled from, decided from the frame's facts: the subject's declared
    type (the frame's receiver fact for its `self`), whether it is that
    receiver, the polymorphic cast's const and pointer argument (the body's
    one decision, `_poly_cast_context`, with the inner type of the source
    it casts from), whether it already reads as a
    pointer, the frame field it reads (a forwarded alias reads its
    parameter's) and whether that field is a `frame_slot`, and, for a
    variant subject, whether a value or wrapper parameter binds the alias
    const, the members it holds by pointer and whether those pointees are
    const."""
    declared: TpyType | None
    # The type of the frame field itself, None for a subject that is no
    # parameter or frame local (the receiver).
    slot_type: TpyType | None
    receiver: bool
    cast_const: bool
    cast_arg: str
    source_inner: TpyType | None
    indirect: bool
    storage: str
    slot_backed: bool
    param_const: bool
    # Per narrowed fact a resume state stamps on the subject, whether the
    # subject holds that member by pointer (`UnionType.member_is_pointer`
    # at its binding's holder); empty for a subject that is no union.
    member_pointer: 'Mapping[TpyType, bool]'
    ptr_const: bool


@dataclass(frozen=True)
class THIRResumableLeaves:
    """A published frame's lowered leaves, published when the body's
    leaves are lowered -- after the frame (`THIRResumableFrame`) and its
    decisions, which they read.

    `leaves` maps each of the frame's leaf slots (`THIRLeafSlot`) to its
    lowering, whose form is fixed by the slot's role: a statement for a
    block / raise / finally-helper statement, an expression for a
    condition, a header expression or an await operand, a
    `THIRResumableReturn` for a return, the argument tuple of an inline
    await, a `THIRLent` loop step, the `THIRMatch` of a suspending match,
    and a nested def's member statements. A slot the printer reaches with
    no leaf is a lowering / printer disagreement and a hard error, never a
    silent skip.

    `params` are the frame's parameters (`THIRResumableFrame.params`, its
    names and types) completed with the layout facts the binding table
    decides as the leaves lower; the frame itself is never changed after it
    is published. `signature` is the contract the body lowers under."""
    frame: 'THIRResumableFrame'
    leaves: 'IdentityMap'
    params: tuple[THIRParam, ...] = ()
    signature: THIRCallableSignature | None = None
    # The yield slot's placement: a value or owning slot may flush a
    # temporary ahead of its `return`; one that lends hands out a pointer the
    # temporary would not outlive, so it hosts none.
    yield_hosts_temps: bool = False
    # The extraction alias each narrowing subject gets when a resume case
    # re-establishes its fact (keyed by the subject name). The lowering is
    # the only speller: the printer reads this rather than re-deriving a
    # name from the frame layout, so body reads and printer declarations
    # cannot disagree.
    narrow_aliases: 'Mapping[str, str]' = field(default_factory=dict)
    # The manager, `async for` source and await operand slots whose source
    # already renders as a `T*` (a pointer local or global, a `Ptr[T]`
    # value): the printer binds or derefs the render as it is, never
    # through `&(...)`.
    pointer_sources: IdentitySet = field(default_factory=IdentitySet)
    # The loop source slots the leaf hands over bare for a narrowed
    # value-Optional name or field: the printer unwraps the render `(*v)`.
    unwrapped_sources: IdentitySet = field(default_factory=IdentitySet)
    # Each try region handler's `as` capture -> the C++ name its catch
    # parameter declares (`BindingRepr.cpp_name`), which the handler body's
    # reads spell.
    capture_cpp: 'IdentityMap' = field(default_factory=IdentityMap)
    # The borrowed await operands whose declared type is an owned erased
    # handle (`Own[P]` of a dynamic protocol): the sub-future points at the
    # handle's payload.
    owned_erased_operands: IdentitySet = field(default_factory=IdentitySet)
    # Per narrowing subject, what its resume-case extraction is spelled
    # from (`THIRResumeExtraction`); the printer writes the declaration.
    resume_extractions: 'Mapping[str, THIRResumeExtraction]' = field(
        default_factory=dict)
    # The HEAD_ARG holders the leaves fill (`THIRArgTemp.frame_holder`), in
    # the order they were given: the printer declares a field for each.
    head_holders: 'tuple[THIRFrameHolder, ...]' = ()
    # Every frame struct this body's frame embeds by value: the frame's own
    # (`THIRResumableFrame.embedding_edges`) and its holders'
    # (`THIRFrameHolder.embeds`), which the struct order reads.
    embedding_edges: 'tuple[tuple[str, str | None], ...]' = ()


@dataclass(frozen=True)
class THIRBodyHeader:
    """What a body declares to its callers, read the same way off every
    body root (`body_header`): its name, its declared parameters, the
    receiver a method binds ahead of them, and the contract it lowers under
    (None where none is published)."""
    name: str
    params: tuple[THIRParam, ...]
    receiver: THIRBorrowedRecord | None
    signature: THIRCallableSignature | None

    @property
    def bound_params(self) -> tuple[THIRParam, ...]:
        """The parameters a call binds, in order: the receiver first."""
        return (self.params if self.receiver is None
                else (receiver_param(self.receiver), *self.params))


def body_header(root: 'THIRFunction | THIRConstructor | THIRResumableLeaves | THIRResumableFrame'
                ) -> THIRBodyHeader:
    """The one reading of a body root's header: a function's, a
    constructor's, or a resumable frame's (its leaves, or the frame before
    its leaves are lowered). A constructor binds no
    receiver -- its `self` is the record it builds and hands back
    (`constructor_signature`); a frame's contract is its leaves'."""
    if isinstance(root, THIRFunction):
        return THIRBodyHeader(root.name, root.params, root.receiver, root.signature)
    if isinstance(root, THIRConstructor):
        return THIRBodyHeader(f"{root.record_name}.__init__", root.params, None,
                              constructor_signature(root) if root.result is not None else None)
    if isinstance(root, THIRResumableLeaves):
        return replace(body_header(root.frame), params=root.params,
                       signature=root.signature)
    return THIRBodyHeader(root.func.name, root.params, root.receiver, None)


def constructor_signature(ctor: THIRConstructor) -> THIRCallableSignature:
    """The callable a constructor is: a function of its parameters handing
    the caller its record by value (`Own[R]`), built where the caller
    receives it: the result its lowering published (`THIRConstructor.result`)."""
    result = ctor.result
    assert result is not None, f"Internal error: constructor of '{ctor.record_name}' publishes no result"
    decls = tuple(p.decl for p in ctor.params)
    return THIRCallableSignature(
        tuple(unwrap_ref_type(p.type) for p in ctor.params), result.type,
        params=decls if all(d is not None for d in decls) else None,
        return_representation=return_representation(result.type),
        result=result)


def hoists_declaration(node: THIRNode) -> bool:
    """Whether `node`'s render declares something before its enclosing
    statement: an arg temp, a slot emplace, or a walrus target. The one
    definition the lowering's factory (`_hoisted`) and the validator's
    no-statement checks share."""
    return (isinstance(node, (THIRSlotEmplace, THIRWalrus))
            or (isinstance(node, THIRArgTemp) and node.frame_holder is None))


def replaced_node(root: THIRNode, old: THIRNode, new: THIRNode) -> THIRNode:
    """`root` with the node `old` -- by identity, wherever it sits under
    `root` -- replaced by `new`."""
    return mapped_node(root, lambda n: new if n is old else None)


def mapped_node(root: THIRNode,
                replacement: 'Callable[[THIRNode], THIRNode | None]'
                ) -> THIRNode:
    """`root` with each node under it (itself included) for which
    `replacement` gives a node replaced by that node; a replaced node's
    children are not visited."""
    new = replacement(root)
    if new is not None:
        return new
    changes: dict[str, object] = {}
    for f in dc_fields(root):
        if not f.init:
            continue
        v = getattr(root, f.name)
        if isinstance(v, THIRNode):
            r = mapped_node(v, replacement)
            if r is not v:
                changes[f.name] = r
        elif isinstance(v, tuple) and any(isinstance(x, THIRNode) for x in v):
            items = tuple(mapped_node(x, replacement)
                          if isinstance(x, THIRNode) else x for x in v)
            if any(a is not b for a, b in zip(items, v)):
                changes[f.name] = items
    return replace(root, **changes) if changes else root


def iter_children(node: THIRNode) -> Iterator[THIRNode]:
    """The THIR nodes `node` holds directly, in field order -- through a
    sequence nested in a sequence too (a chained comparison's per-operand
    root tuples)."""
    for f in dc_fields(node):
        v = getattr(node, f.name)
        if isinstance(v, THIRNode):
            yield v
        elif isinstance(v, (list, tuple)):
            yield from _sequence_children(v)


def subtree_has(node: THIRNode, pred: 'Callable[[THIRNode], bool]') -> bool:
    """Whether `pred` holds for `node` or any node inside it
    (`iter_children`)."""
    stack: list[THIRNode] = [node]
    while stack:
        n = stack.pop()
        if pred(n):
            return True
        stack.extend(iter_children(n))
    return False


def may_leave_function(node: THIRNode) -> bool:
    """Whether any node in `node`'s subtree may leave the function it sits
    in (`THIRNode.leaves_function`): what neither a never-called lambda nor
    a declaration ahead of a later one may hold."""
    return subtree_has(node, lambda n: n.leaves_function)


def _sequence_children(items: 'list | tuple') -> Iterator[THIRNode]:
    for item in items:
        if isinstance(item, THIRNode):
            yield item
        elif isinstance(item, (list, tuple)):
            yield from _sequence_children(item)
        elif dataclasses.is_dataclass(item) and not isinstance(item, type):
            # MIL/base-init cells (THIRMilInit / THIRBaseInit) are
            # plain dataclasses holding THIR exprs.
            yield from iter_children(item)


def own_flush_children(node: THIRNode) -> 'tuple[THIRNode, ...]':
    """The children of `node` that flush their own temps: every statement of
    a comprehension's body, an Array comprehension's element (flushed
    inside its per-index lambda), an Array source comprehension's head --
    a comprehension's first loop source included -- and a lambda's body,
    whose temps are declared inside the closure."""
    if isinstance(node, THIRComprehensionBlock):
        return node.body
    if isinstance(node, THIRLambda):
        return (node.body,)
    if isinstance(node, THIRArrayComprehension):
        # The source arm's unpack head is a statement of the lambda body.
        return tuple(c for c in (node.element, node.head) if c is not None)
    return ()


def declares_temporaries(heads: 'tuple[THIRExpr | None, ...]') -> bool:
    """Whether a compound statement's head declares an anonymous temporary
    its statement holds (`hoists_declaration`, a name it binds -- a walrus
    target, a select's slot -- aside): the statement then opens a scope of
    its own, which the temporaries live in until it ends. A child that
    flushes its own temps (`own_flush_children`) declares them inside
    itself."""
    stack: list[THIRNode] = [h for h in heads if h is not None]
    while stack:
        node = stack.pop()
        if (hoists_declaration(node)
                and not isinstance(node, (THIRWalrus, THIRSlotEmplace))):
            return True
        skip = own_flush_children(node)
        stack.extend(c for c in iter_children(node)
                     if not any(c is k for k in skip))
    return False
