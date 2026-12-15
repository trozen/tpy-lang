"""
Per-qname TypeDef registry.

Each builtin qname has one `TypeDef` describing its intrinsic behaviour
(formatter, value-type status, Send/Sync, subscript semantics, per-
category payloads for records / protocols / enums / factories).  Sema
and codegen dispatch on qname via `type_def_of(t)` plus the `is_*`
predicates in this module, rather than `isinstance` on specific
subclasses.  See docs/ARCHITECTURE.md for the design rationale.

Only per-qname intrinsic data lives here.  Args-dependent behaviour
(e.g. `is_send` for `list[T]` depends on `T`) is expressed via callable
fields (`is_send: bool | Callable[[type_args], bool]`).
"""

from __future__ import annotations

import math
import struct
import dataclasses
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import TYPE_CHECKING, Any, Callable, Iterator, Optional, Union

from . import qnames
from .compilation_context import get_current_compiler, require_current_compiler

if TYPE_CHECKING:
    from tpyc.typesys import TpyType, RecordInfo, ProtocolInfo, TypeParamKind, MethodSignature, NominalType
    from tpyc.typesys import FunctionInfo


class TypeCategory(Enum):
    """Coarse category for fast dispatch. Mirrors the natural grouping
    of current subclasses; refine granularity as sema/codegen call sites
    reveal what they actually need to distinguish."""
    FIXED_INT = auto()
    BIG_INT = auto()
    FLOAT = auto()
    BOOL = auto()
    CHAR = auto()
    STR = auto()          # str, String, StrView
    BYTES = auto()        # bytes, bytearray, BytesView
    SLICE = auto()        # slice, basic_slice
    VOID = auto()
    LIST = auto()
    DICT = auto()
    DICT_VIEW = auto()    # dict_keys, dict_values, dict_items
    SET = auto()
    ARRAY = auto()
    SPAN = auto()
    VARARGS = auto()      # tpy.varargs -- the body view of a *args parameter
    ITERATOR = auto()     # SpanIter
    RANGE = auto()
    RECORD = auto()
    PROTOCOL = auto()
    ENUM = auto()
    # Structural wrappers that need factory / arity lookup alongside the
    # nominal TypeDefs. Currently used only by `tpy.Ptr` -- Ptr is a
    # structural wrapper (instances are PtrType, not NominalType), but
    # the parser/sema resolver still needs to find its param_kinds and
    # construct PtrType via a factory, so the entry lives here to keep
    # all factory-table data in a single registry. No `_is_cat` predicate
    # tests this category; Ptr values never hit NominalType dispatch.
    STRUCTURAL_WRAPPER = auto()


# The families whose every builtin operation (a copy, a comparison, a hash,
# formatting, an element read, destruction) is runtime code.
RUNTIME_VALUE_CATEGORIES = frozenset({
    TypeCategory.FIXED_INT, TypeCategory.BIG_INT, TypeCategory.FLOAT,
    TypeCategory.BOOL, TypeCategory.CHAR, TypeCategory.STR,
    TypeCategory.BYTES, TypeCategory.SLICE, TypeCategory.VOID,
    TypeCategory.ENUM,
})
# The builtin containers: their operations are runtime code apart from what
# their elements run.
RUNTIME_CONTAINER_CATEGORIES = frozenset({
    TypeCategory.LIST, TypeCategory.DICT, TypeCategory.DICT_VIEW,
    TypeCategory.SET, TypeCategory.ARRAY, TypeCategory.SPAN,
    TypeCategory.VARARGS, TypeCategory.RANGE,
})


class CppDefaultInit(Enum):
    """What C++ default construction of a type's storage form does -- the
    one fact behind a record's `X() = default;` and a base or field built
    without arguments. Ordered, so a composite's verdict is the `meet` of
    its parts'."""
    NONE = 0        # not default-constructible, or not known to be
    USER_INIT = 1   # legal, but it runs a record's user `__init__`
    INERT = 2       # legal, and runs no user code

    def meet(self, other: 'CppDefaultInit') -> 'CppDefaultInit':
        return self if self.value <= other.value else other


class ParamPassing(Enum):
    """How a parameter of a type is passed in the generated C++ -- the
    convention `to_cpp_param` / `to_cpp_const_param` spell, as a fact a
    consumer can read without parsing the spelling."""
    VALUE = "value"          # by value in the type's own storage form
    VIEW = "view"            # by value, as a distinct view over the type's
                             #   owning storage form (`str` -> string_view)
    CONST_REF = "const_ref"  # `const T&`
    MUT_REF = "mut_ref"      # `T&`
    OWN = "own"              # `T&&` -- an ownership transfer of a reference type
    POINTER = "pointer"      # a borrow pointer passed by value (`T*`, `Union<A*, B*>`)
    TRAIT = "trait"          # a template-dependent form (`param_val_or_ref_t<T>`, ...)


@dataclass(frozen=True)
class IntTraits:
    """Fixed-width integer traits: width + signedness.

    `min_value` / `max_value` are computed from bits+signed; no need to
    store them."""
    bits: int
    signed: bool

    @property
    def min_value(self) -> int:
        return -(2 ** (self.bits - 1)) if self.signed else 0

    @property
    def max_value(self) -> int:
        if self.signed:
            return 2 ** (self.bits - 1) - 1
        return 2 ** self.bits - 1


def _round_int_to_bits(v: int, bits: int) -> int:
    """`v` rounded to `bits` significant bits, ties to even."""
    n = abs(v)
    shift = n.bit_length() - bits
    if shift <= 0:
        return v
    q, r = divmod(n, 1 << shift)
    half = 1 << (shift - 1)
    if r > half or (r == half and q & 1):
        q += 1
    return (q << shift) if v >= 0 else -(q << shift)


@dataclass(frozen=True)
class FloatTraits:
    """Floating-point traits: width (32 or 64)."""
    bits: int

    @property
    def significand_bits(self) -> int:
        """IEEE 754 binary32 / binary64 precision: every integer of at most
        this many bits converts to the type exactly."""
        return 24 if self.bits == 32 else 53

    @property
    def max_finite(self) -> float:
        """The largest finite value of the type."""
        max_exp = 127 if self.bits == 32 else 1023
        return (2.0 - 2.0 ** (1 - self.significand_bits)) * 2.0 ** max_exp

    def rounded(self, v: float | int) -> float:
        """`v` rounded to the type (an infinity when it is past the largest
        finite value by half a unit or more), as a Python float. An int past
        every float is an infinity, as a float literal past it is."""
        if isinstance(v, int):
            try:
                v = float(v)
            except OverflowError:
                v = math.inf if v > 0 else -math.inf
        if self.bits == 64:
            return v
        try:
            return struct.unpack("f", struct.pack("f", v))[0]
        except OverflowError:
            return math.copysign(math.inf, v)

    def takes_int(self, v: int) -> bool:
        """Whether int `v` converts to the type as one value whichever way
        it gets there: rounded once at the type's precision, as a
        fixed-width int converts, and through a double, as an `int` does --
        which CPython's `float(v)` must return."""
        try:
            via_double = self.rounded(float(v))
        except OverflowError:
            return False
        if self.bits == 64:
            return True
        try:
            once = float(_round_int_to_bits(v, self.significand_bits))
        except OverflowError:
            once = math.copysign(math.inf, v)
        return self.rounded(once) == via_double

    def spell(self, v: float) -> str:
        """`v` as the shortest decimal that reads back as the same value of
        the type."""
        if self.bits == 64:
            return repr(v)
        target = self.rounded(v)
        for digits in range(1, 17):
            text = f"{v:.{digits}g}"
            if self.rounded(float(text)) == target:
                return text
        return repr(v)


@dataclass(frozen=True)
class EnumInfo:
    """Enum payload attached to TypeDef.enum.

    Carries the members / member_values / underlying_type / is_int_enum
    fields that previously lived on the EnumType / IntEnumType subclasses.
    Both enum flavors share TypeCategory.ENUM; `is_int_enum` gates the
    int-arithmetic surface.
    """
    members: tuple[str, ...]
    member_values: tuple[tuple[str, int], ...]
    underlying_type: "TpyType"
    is_int_enum: bool
    module_name: str | None = None
    # An `IntEnum` (CPython's ReprEnum): its str() and format() are the
    # member's value; an `int, Enum` mixin keeps `E.MEMBER` like a plain Enum.
    str_is_value: bool = False
    is_native: bool = False
    native_name: str | None = None  # canonical ::-prefixed C++ qname for @native enums
    # Per-member C++ enumerator-name override (Python name -> C++ name).
    # Empty for tpy-defined enums; populated for @native enums where
    # `MEMBER = native_member("cpp_name")` was used. Members without an
    # entry use their Python name as the C++ name.
    cpp_member_names: tuple[tuple[str, str], ...] = ()
    # True for @native enums whose values were spelled as explicit integer
    # literals (the user asserts they know the C++ values). Codegen emits
    # per-member static_assert pinning each TPy-declared value to the C++
    # side. False for auto()/native_member() (no assertion; C++ is the truth).
    has_explicit_values: bool = False
    # The companion record carrying the enum body's methods, or None. The
    # enum itself stays record-free, so no record gate mistakes it for one.
    companion: "Optional[RecordInfo]" = None

    @property
    def member_value_map(self) -> dict[str, int]:
        return dict(self.member_values)

    @property
    def cpp_member_name_map(self) -> dict[str, str]:
        return dict(self.cpp_member_names)


@dataclass(frozen=True)
class NativeMembers:
    """The storage members a native container or container view declares
    through its stub, as positions among the type's own type parameters:
    `element` is the parameter its readonly `__iter__` yields, `value` the
    other parameter its `__getitem__` returns (None when a subscript yields
    the element itself or the type has no subscript). `keyed` says a
    subscript is addressed by a member (a key) rather than by position.
    `cursor` is False when iteration yields both members at once (a tuple),
    which no single element binds."""
    element: int
    value: Optional[int]
    keyed: bool
    cursor: bool


@dataclass
class TypeDef:
    """Per-qname behavior record. All fields describe properties intrinsic
    to the qname (not to a particular instance's type_args).

    `is_send` / `is_sync` are Optional: None means "fall through to default
    NominalType behavior" (which matches is_value_type for most types).
    An explicit bool overrides with a fixed answer (dict views force False).
    A callable `(type_args) -> bool` computes per-instance (list, dict, set,
    Array -- Send/Sync depend on element types).

    `cpp_formatter` overrides NominalType.to_cpp's default `{name}<{args}>`
    rendering without the stub: when the C++ spelling is more than the
    stub's `@native` name plus its arguments (Array's size), or when the type
    is rendered before its stub is attached (list, Span). The dict views have
    none and are spelled from their stubs.

    `param_cpp_formatter` overrides the default to_cpp_param_type() computation
    (value types = to_cpp(); non-value = to_cpp() + "&"). Set for primitives
    whose parameter rendering differs from their value rendering -- e.g.
    builtins.str renders as std::string but is passed as std::string_view.

    TypeDef is non-frozen so that category-specific payloads (`record`,
    `protocol`) can be attached after construction during sema registration.
    Static (module-init) TypeDefs for builtins are populated once by
    `_populate()` and then treated as effectively read-only; dynamic
    attachments go through `attach_dynamic_type_def()` and are reset by
    `clear_dynamic_type_defs()` between compilations.
    """
    qname: str
    category: TypeCategory
    is_value_type: bool = False
    # Marshals across the CPython @export boundary (copy-in). Declared here so
    # admission is one per-type fact rather than re-derived from C++ type
    # strings -- which can't tell `bytes` from `bytearray` (both stringify to
    # std::vector<uint8_t>, but only the immutable value type marshals).
    boundary_marshal: bool = False
    # Constructing this type only tests its argument for truth (`bool(x)`),
    # so the argument is analysed as a condition: an `and` / `or` / ternary
    # there needs no one value type.
    ctor_arg_truth_test: bool = False
    # A binding declared to return this type converts its host result to
    # it: the host spelling (an integer a C++ member returns) behaves as
    # another TPy value -- a `bool` is `True` or `False`, a `float` no
    # integer -- than the TPy function with the same signature returns.
    binding_result_cast: bool = False
    # CPython's constructor reads keyword arguments as entries (`dict(x=1)`
    # is `{'x': 1}`), a construction TPy does not build: a keyword there is
    # refused as that restriction, never bound to a parameter.
    ctor_keywords_are_entries: bool = False
    subscript_borrows: bool = False
    # Value type whose every value is a borrow handle into storage it does
    # not own (StrView, Span, dict views, ...). Set only from the stub's
    # `@native(..., borrowing_view=True)`; read through is_borrowing_view_type
    # by every borrow-fact and view-lifetime consumer.
    is_borrowing_view: bool = False
    # Iterating this type yields PROXY reference tuples (operator* returns
    # std::tuple<const K&, V&> by value, e.g. dict_items): the tuple itself
    # is a prvalue (cannot be address-taken), but its elements reference
    # stable storage. Resumable-frame for-loops must bind the loop element
    # by lending it element by element instead of `&(*it)`. Set only from
    # the stub's `@native(..., iter_yields_ref_tuple_proxies=True)`.
    iter_yields_ref_tuple_proxies: bool = False
    is_send: Optional[Union[bool, Callable[[tuple], bool]]] = None
    is_sync: Optional[Union[bool, Callable[[tuple], bool]]] = None
    cpp_formatter: Optional[Callable[[tuple], str]] = None
    param_cpp_formatter: Optional[Callable[[tuple], str]] = None
    # Mutable param form. Used by to_cpp_param when the param is detected
    # mutated. Only needed when param_cpp_formatter encodes the const form
    # (e.g. bytearray's `const std::vector<uint8_t>&`); otherwise the
    # mutable form falls back to param_cpp_formatter.
    param_mut_cpp_formatter: Optional[Callable[[tuple], str]] = None
    # The convention `param_cpp_formatter` spells, for a value type whose
    # param form is not a by-value copy of its storage form. None leaves it
    # to the default: a value type passes VALUE, a reference type a
    # reference (const or not per the signature's const verdict).
    param_passing: Optional[ParamPassing] = None
    # The owned C++ storage neither converts nor assigns from the type's own
    # view form (`::tpy::Bytes` takes a `BytesView` only through its explicit
    # constructor, where `std::string` takes a `string_view` in both), so a
    # view source reaches an owned slot through a spelled copy.
    owned_from_view_explicit: bool = False
    # A value holds no borrowed leaf and has no storage a compiler-introduced
    # borrow can point into, and it passes and returns by value: a loan can
    # neither start, pass through nor end at it (`typesys.loan_class`).
    loan_inert: bool = False
    # A value owns an opaque buffer and nothing else: it holds no borrow, a
    # compiler-introduced borrow can point into its storage, and copying,
    # moving or destroying it runs no hook and has no effect a program can
    # observe beyond allocation (`typesys.loan_class`).
    owned_leaf: bool = False
    # A value owns the values of its type arguments as elements in storage
    # of its own (a native container): it holds what they hold, and a
    # compiler-introduced borrow can point into its elements
    # (`typesys.loan_class`). Set only from the stub's
    # `@native(..., elements=True)`.
    owns_elements: bool = False
    # Which type arguments an element-owning type or a borrowing view stores
    # or views as members; latched when the stub's record is registered
    # (`latch_native_members`), None until then and for any other type.
    native_members: Optional[NativeMembers] = None
    # Copying an owned leaf can throw a C++ exception (a standard
    # container's `bad_alloc`), which a bare `except:` catches. A type whose
    # allocation failure is a panic declares False (docs/EXCEPTION_DESIGN.md
    # "MemoryError").
    # Fails closed: a type whose copies cannot throw declares False itself.
    copy_may_raise: bool = True
    # The runtime's comparison operators accept every fixed-width int
    # operand, so a comparison sema leaves to the bare C++ operator between
    # this type and a fixed-width int is the runtime's own code.
    compares_fixed_ints: bool = False
    # Every operator dunder the type's stub declares is a primitive
    # operation: it reads its operands, retains nothing and runs no user
    # code, though it may raise (checked arithmetic) and may allocate a
    # fresh result (allocation failure follows `copy_may_raise`). Printing a
    # value goes through the runtime's formatter, so no user method runs
    # there either.
    primitive_ops: bool = False
    # The Python value of the type's value-initialized storage (`T{}`), for
    # a primitive whose zero a fact must name; None when not declared.
    zero_value: Any = None
    # element_of(type_args) -> "element type produced by iterating this type".
    # Overrides NominalType.get_element_type's default (first TpyType arg).
    # Needed when the raw first type_arg needs reshaping -- e.g. Span/SpanIter
    # strip readonly[T] for a value element (a by-value read drops const) but
    # keep it for a reference element (the borrow must stay readonly).
    element_of: Optional[Callable[[tuple], "TpyType"]] = None
    # Array/Span need explicit type targets for literal initializers (see
    # NominalType.needs_explicit_element_target). Default is False.
    needs_explicit_element_target: bool = False
    # False for compiler-internal builtins (e.g. tpy.varargs): the annotation
    # resolver rejects the name outside its own defining stub module.
    user_spellable: bool = True
    # Primitive-specific: copy cost and reassign semantics. Matters for
    # parameter passing (const T& for expensive copies) and for the codegen
    # pattern that emits a local mutable copy when a const-ref parameter
    # is reassigned in the body.
    is_expensive_copy: bool = False
    param_needs_copy_for_reassign: bool = False
    # Native heap-owning container of T whose layout the compiler cannot
    # introspect (list, dict, set, plus user @native records that opt in via
    # @native(indirecting=True)). Consulted by cycle detection to break
    # recursive size cycles. User TPy records with Ptr[T] / list[T] / ...
    # fields do not set this -- their indirection is inferred structurally
    # from the field walk.
    is_indirecting: bool = False
    # The runtime type's default construction (see `CppDefaultInit`), for a
    # builtin whose C++ type the compiler cannot introspect; None leaves the
    # verdict to the record walk (`typesys.cpp_default_init`), which answers
    # NONE for a builtin without one.
    cpp_default_init: Optional[CppDefaultInit] = None
    # Category-specific trait payloads.
    int_traits: Optional[IntTraits] = None
    float_traits: Optional[FloatTraits] = None
    # Category-specific payloads attached at sema-registration time.
    # `record` carries RecordInfo for RECORD-category TypeDefs; `protocol`
    # carries ProtocolInfo for PROTOCOL-category TypeDefs. Builtin
    # container / primitive categories (LIST, DICT, FIXED_INT, ...) may
    # also gain a `record` payload when their @builtin_type stub registers
    # a RecordInfo (e.g. list, dict -- the stub contributes methods).
    # `enum` carries EnumInfo for ENUM-category TypeDefs (populated when
    # an Enum or IntEnum is registered). The IntEnum/Enum distinction is
    # `enum.is_int_enum`; both share TypeCategory.ENUM.
    record: Optional[Any] = None
    protocol: Optional[Any] = None
    enum: Optional[EnumInfo] = None
    # Generic-instantiation payload.
    #
    # `param_kinds` is the arity + kind (TYPE vs INT) of each type
    # parameter, stored as a tuple so static registry entries are
    # effectively immutable. An empty tuple means "no type args expected"
    # (primitive singleton); a non-empty tuple means "exactly this many
    # args, of these kinds, required". The parser/sema arity-validation
    # path and the resolver's generic instantiation both consult this
    # field.
    #
    # `type_factory` constructs a TpyType instance from resolved type args
    # (e.g. `lambda t: make_list(t)` for `builtins.list`). Primitive
    # entries take zero args and return the singleton; structural wrappers
    # (tpy.Ptr) build a fresh instance. None means "no factory" -- used
    # for dynamic RECORD/PROTOCOL/ENUM entries whose construction goes
    # through sema registration, not a factory callable.
    param_kinds: tuple["TypeParamKind", ...] = ()
    # The type parameters' names, as the stub's record declares them; empty
    # until that record attaches (a primitive or a stub-less factory).
    param_names: tuple[str, ...] = ()
    type_factory: Optional[Callable[..., "TpyType"]] = None


_type_defs: dict[str, TypeDef] = {}

# Dynamic per-compilation slice splits two ways:
#
#   compiler.dynamic_type_defs: dict[str, TypeDef]
#   compiler.dynamic_created_qnames: set[str]
#       Purely-dynamic TypeDefs (user `user_mod.Widget`, etc.) whose
#       qname doesn't appear in the static `_type_defs`. Per-compilation:
#       created on first attach, rolled back wholesale at
#       `clear_dynamic_type_defs()` (which the next compilation calls).
#
#   _dynamic_attached_qnames: set[str]  (module-level, below)
#       Qnames in the STATIC `_type_defs` whose record/protocol/enum
#       payload was mutated by some compilation (e.g. `builtins.list`
#       whose @builtin_type stub produces a RecordInfo). The tracker is
#       module-level because the mutation itself targets the shared
#       static dict and survives the originating compiler. Payload
#       reset on the next `clear_dynamic_type_defs()` call.
#
# This keeps the static registry (populated once at module load by
# `_populate()`) independent from per-compilation state. The mutation of
# the static TypeDef on attach is a known shared-state weakness left
# from the pre-Compiler-instance design; addressed when sema stops
# writing payloads back into the static registry (a separate cleanup
# tracked in `docs/IR_DESIGN.md`).
_dynamic_attached_qnames: set[str] = set()

# Read-only sentinels for "no active compilation" lookups, mirroring the
# previous module-global empty-default behavior so unit tests that exercise
# the static registry without spinning up a Compiler still work.
_EMPTY_DYNAMIC_TYPE_DEFS: dict[str, TypeDef] = {}


def _dynamic_type_defs_view() -> dict[str, TypeDef]:
    """Return the active compiler's dynamic_type_defs, or an empty dict."""
    compiler = get_current_compiler()
    if compiler is None:
        return _EMPTY_DYNAMIC_TYPE_DEFS
    return compiler.dynamic_type_defs


def register(td: TypeDef) -> None:
    if td.qname in _type_defs:
        raise ValueError(f"Duplicate TypeDef registration: {td.qname}")
    _type_defs[td.qname] = td


def get_type_def(qname: str) -> Optional[TypeDef]:
    td = _type_defs.get(qname)
    if td is not None:
        return td
    return _dynamic_type_defs_view().get(qname)


def attach_dynamic_type_def(
    qname: str,
    category: "TypeCategory",
    *,
    record: Optional["RecordInfo"] = None,
    protocol: Optional["ProtocolInfo"] = None,
    enum: Optional[EnumInfo] = None,
    is_value_type: Optional[bool] = None,
) -> TypeDef:
    """Attach a RecordInfo / ProtocolInfo / EnumInfo payload to the TypeDef
    for qname.

    Creates a new TypeDef with the given category if none exists (purely
    dynamic case: user records/protocols/enums whose qname isn't in the
    static registry). If a TypeDef already exists (e.g. `builtins.list`
    whose @builtin_type stub also produces a RecordInfo), the existing
    category is preserved and only the payloads are set.

    `is_value_type` overrides the default (False) when creating a new
    TypeDef -- needed for enums (which are value types) because the base
    NominalType.is_value_type() consults TypeDef.is_value_type.

    Returns the TypeDef for convenience.
    """
    compiler = require_current_compiler()
    # `record` is typed Optional[RecordInfo] for production callers, but a
    # handful of registry unit tests pass an opaque sentinel (`object()`) to
    # exercise dict-level behavior without constructing a full RecordInfo --
    # tolerate that by treating a missing attribute as "not indirecting".
    record_is_indirecting = bool(getattr(record, "is_indirecting", False))
    # Order: static first (preserve mutation of pre-existing builtin
    # TypeDefs), then per-compiler dynamic (subsequent attaches in the
    # same compile hit the existing dynamic entry).
    td = _type_defs.get(qname)
    if td is None:
        td = compiler.dynamic_type_defs.get(qname)
    if td is None:
        td = TypeDef(
            qname=qname, category=category,
            record=record, protocol=protocol, enum=enum,
            param_names=tuple(getattr(record, "type_params", ())),
            is_value_type=(is_value_type if is_value_type is not None else False),
            is_indirecting=record_is_indirecting,
        )
        _latch_declared_native_flags(td, record)
        compiler.dynamic_type_defs[qname] = td
        compiler.dynamic_created_qnames.add(qname)
    else:
        if record is not None:
            td.record = record
            td.param_names = tuple(getattr(record, "type_params", ()))
            # Stub-declared indirection (@native(..., indirecting=True))
            # latches onto the existing static TypeDef so the cycle walker can
            # consult one uniform flag for builtins and user @native records.
            if record_is_indirecting:
                td.is_indirecting = True
            _latch_declared_native_flags(td, record)
        if protocol is not None:
            td.protocol = protocol
        if enum is not None:
            td.enum = enum
        if qname in _type_defs:
            _dynamic_attached_qnames.add(qname)
    return td


# Facts a native stub declares through `@native(...)` kwargs; the record
# attribute and the TypeDef field share each name.
_DECLARED_NATIVE_FLAGS = ("is_borrowing_view", "owns_elements", "iter_yields_ref_tuple_proxies")


class _ViewTemplateFormatter:
    """`cpp_formatter` of a one-argument borrowing view (Span, varargs,
    SpanIter): names its C++ template and spells a `readonly[T]` argument by
    the borrowing-view rule (`const T`). The rule is applied without reading
    the TypeDef because these views are rendered outside a compilation too
    (unit contexts), before their stub is latched; `latch_declared_native_flags`
    checks that the stub declares the fact the formatter assumes and the same
    C++ name."""

    def __init__(self, cpp_name: str) -> None:
        self.cpp_name = cpp_name

    def __call__(self, args: tuple) -> str:
        from tpyc.typesys import template_type_arg_cpp
        # A native borrowing view's facts (`template_args_cpp`).
        elem = template_type_arg_cpp(args[0], identity=False, storage=True,
                                     const_readonly=True,
                                     render=lambda a: a.to_cpp())
        return _spell_std(f"{self.cpp_name}<{elem}>")


def _latch_declared_native_flags(td: TypeDef, record: object) -> None:
    for flag in _DECLARED_NATIVE_FLAGS:
        if getattr(record, flag, False):
            setattr(td, flag, True)


def latch_declared_native_flags(qname: str, record: object) -> None:
    """Latch a builtin stub's declared flags onto its static TypeDef as soon
    as the stub is parsed; `attach_dynamic_type_def` latches them again at
    registration, and `clear_dynamic_type_defs` resets both."""
    td = _type_defs.get(qname)
    if td is None:
        return
    if isinstance(td.cpp_formatter, _ViewTemplateFormatter):
        if not getattr(record, "is_borrowing_view", False):
            raise RuntimeError(
                f"builtin stub for {qname} must declare "
                f"@native(..., borrowing_view=True): its C++ formatter spells "
                f"readonly[T] as `const T` by the borrowing-view rule")
        stub_name = getattr(record, "native_name", None)
        if stub_name != td.cpp_formatter.cpp_name:
            raise RuntimeError(
                f"builtin stub for {qname} declares @native({stub_name!r}) "
                f"but its C++ formatter spells "
                f"{td.cpp_formatter.cpp_name!r}")
    if not any(getattr(record, f, False) for f in _DECLARED_NATIVE_FLAGS):
        return
    _latch_declared_native_flags(td, record)
    _dynamic_attached_qnames.add(qname)


def latch_native_members(td: TypeDef, members: Optional[NativeMembers]) -> None:
    """Record the storage members a native stub declares on its TypeDef;
    a static TypeDef's are reset by `clear_dynamic_type_defs`."""
    td.native_members = members
    if td.qname in _type_defs:
        _dynamic_attached_qnames.add(td.qname)


_DECLARED_NATIVE_FACTS = (*_DECLARED_NATIVE_FLAGS, "native_members")


def declared_native_facts() -> dict[str, dict[str, object]]:
    """Every fact the builtin stubs of the last compilation declared, per
    static qname: for a unit context that models a compilation's bodies
    without running one (`restore_declared_native_facts`)."""
    facts = {q: {f: getattr(td, f) for f in _DECLARED_NATIVE_FACTS} for q, td in _type_defs.items()}
    return {q: declared for q, declared in facts.items() if any(declared.values())}


def restore_declared_native_facts(facts: dict[str, dict[str, object]]) -> None:
    for qname, declared in facts.items():
        td = _type_defs[qname]
        for fact, value in declared.items():
            setattr(td, fact, value)
        _dynamic_attached_qnames.add(qname)


def clear_dynamic_type_defs() -> None:
    """Reset dynamic attachments. Called from `clear_all_compilation_state`
    so per-compilation RECORD/PROTOCOL/ENUM TypeDefs don't bleed across runs."""
    compiler = get_current_compiler()
    if compiler is not None:
        # Per-compiler dynamic TypeDefs go away entirely.
        compiler.dynamic_type_defs.clear()
        compiler.dynamic_created_qnames.clear()
    # Pre-existing static TypeDefs that any compilation mutated need
    # their payloads reset so the next compilation starts clean. The
    # tracker is module-level (the mutation outlived its originating
    # Compiler instance) so this cleanup runs regardless of whether
    # a compiler is currently active.
    for qname in _dynamic_attached_qnames:
        td = _type_defs.get(qname)
        if td is not None:
            td.record = None
            td.param_names = ()
            td.protocol = None
            td.enum = None
            # Matches record/protocol/enum: the static `_populate` entries
            # never opt in to indirection, so resetting to False here mirrors
            # the static default. Re-attachment via the next compilation's
            # stub will re-set it.
            td.is_indirecting = False
            for flag in _DECLARED_NATIVE_FLAGS:
                setattr(td, flag, False)
            td.native_members = None
    _dynamic_attached_qnames.clear()


def type_def_of(t: "TpyType") -> Optional[TypeDef]:
    # type_args for parameterized types can contain plain ints (Array[T, N])
    # so predicates called in generic-matching code see non-TpyType values.
    # Mirror isinstance(t, XxxType)'s "quietly False" behavior.
    #
    # PERF TODO: called from every is_*_type predicate; each call does
    # hasattr + qualified_name() dispatch + dict.get. Since NominalType
    # singletons never change TypeDef, the lookup result could be cached on
    # the instance at construction (one lookup per singleton, O(1) attribute
    # thereafter), turning tag-based predicates back into a ~single-instruction
    # frozenset-style check. Consider once post-mypyc profiling identifies
    # predicate dispatch as a bottleneck.
    if t is None or not hasattr(t, "qualified_name"):
        return None
    qn = t.qualified_name()
    if not qn:
        return None
    td = _type_defs.get(qn)
    if td is not None:
        return td
    return _dynamic_type_defs_view().get(qn)


def find_factory_by_simple_name(name: str) -> Optional[TypeDef]:
    """Scan the default search roots (`builtins`, then `tpy`) for a TypeDef
    with the given simple name and a registered `type_factory`. Returns the
    first match or None. Mirrors the old
    `modules.type_resolution.lookup_generic_type` behavior."""
    for module in ("builtins", "tpy"):
        td = _type_defs.get(f"{module}.{name}")
        if td is not None and td.type_factory is not None:
            return td
    return None


def find_factory_in_module(name: str, module: str) -> Optional[TypeDef]:
    """Lookup a TypeDef by simple name within a specific module. Mirrors
    the old `modules.type_resolution.lookup_generic_type_in_module`."""
    td = _type_defs.get(f"{module}.{name}")
    if td is not None and td.type_factory is not None:
        return td
    return None


def factory_qnames_in_module(module: str) -> list[str]:
    """Enumerate qnames with a registered `type_factory` whose module
    prefix matches. Replaces `modules.type_resolution.get_type_factory_names`."""
    prefix = f"{module}."
    return [qn for qn, td in _type_defs.items()
            if qn.startswith(prefix) and td.type_factory is not None]


def resolve_send_sync(field, type_args: tuple) -> Optional[bool]:
    """Resolve a TypeDef.is_send / is_sync field to a concrete bool.

    Returns None if the field is None (caller should fall through to default
    NominalType behavior). Calls the callable when the field is a Callable.
    """
    if field is None:
        return None
    if isinstance(field, bool):
        return field
    return field(type_args)


# --- Predicates -----------------------------------------------------------
#
# Qname-based replacements for the pre-migration `isinstance(t, FooType)`
# dispatch.  All container / primitive / enum subclasses have been
# collapsed into `NominalType`, so these predicates go through TypeDef.

def _is_cat(t: "TpyType", cat: TypeCategory) -> bool:
    # A `Literal` value classifies as its base type: `Literal[True]` is a
    # bool to every consumer. A PendingViewType delegates qualified_name()
    # to its family but is not yet a value of it.
    from tpyc.typesys import LiteralType, PendingViewType
    if isinstance(t, LiteralType):
        t = t.base_type
    if isinstance(t, PendingViewType):
        return False
    td = type_def_of(t)
    return td is not None and td.category is cat


def _is_concrete_cat(t: "TpyType", cat: TypeCategory) -> bool:
    """Narrower form of _is_cat: require a NominalType instance.

    For qnames shared with a Pending* subclass (list/dict/set -- the pending
    forms have `qualified_name()` returning the builtin qname), the caller
    almost always means the concrete NominalType, not the PendingListType /
    PendingDictType / PendingSetType sibling which has its own fields and
    hasn't been resolved yet."""
    from tpyc.typesys import NominalType
    return isinstance(t, NominalType) and _is_cat(t, cat)


def is_list(t: "TpyType") -> bool:           return _is_concrete_cat(t, TypeCategory.LIST)
def is_dict(t: "TpyType") -> bool:           return _is_concrete_cat(t, TypeCategory.DICT)
def is_set(t: "TpyType") -> bool:            return _is_concrete_cat(t, TypeCategory.SET)
def is_array(t: "TpyType") -> bool:          return _is_cat(t, TypeCategory.ARRAY)
def is_span(t: "TpyType") -> bool:           return _is_cat(t, TypeCategory.SPAN)
def is_varargs(t: "TpyType") -> bool:        return _is_cat(t, TypeCategory.VARARGS)
def is_dict_view(t: "TpyType") -> bool:      return _is_cat(t, TypeCategory.DICT_VIEW)
def is_range(t: "TpyType") -> bool:          return _is_cat(t, TypeCategory.RANGE)
def is_iterator_adapter(t: "TpyType") -> bool: return _is_cat(t, TypeCategory.ITERATOR)


def _is_qn(t: "TpyType", qname: str) -> bool:
    # As `_is_cat`: a `Literal` value is its base type's.
    from tpyc.typesys import LiteralType, PendingViewType
    if isinstance(t, LiteralType):
        t = t.base_type
    if isinstance(t, PendingViewType):
        return False
    td = type_def_of(t)
    return td is not None and td.qname == qname


def is_span_iter(t: "TpyType") -> bool: return _is_qn(t, "tpy.SpanIter")


# Primitive predicates.  Prefer these over ad-hoc `isinstance` on the
# primitive subclasses (which no longer exist) or direct qname
# comparisons; they go through the TypeDef registry uniformly.

def is_fixed_int_type(t: "TpyType") -> bool:  return _is_cat(t, TypeCategory.FIXED_INT)
def is_big_int_type(t: "TpyType") -> bool:    return _is_cat(t, TypeCategory.BIG_INT)
def is_bool_type(t: "TpyType") -> bool:       return _is_cat(t, TypeCategory.BOOL)
def is_char_type(t: "TpyType") -> bool:       return _is_cat(t, TypeCategory.CHAR)
def is_float_category(t: "TpyType") -> bool:  return _is_cat(t, TypeCategory.FLOAT)
def is_str_category(t: "TpyType") -> bool:    return _is_cat(t, TypeCategory.STR)
def is_bytes_category(t: "TpyType") -> bool:  return _is_cat(t, TypeCategory.BYTES)
def is_slice_category(t: "TpyType") -> bool:  return _is_cat(t, TypeCategory.SLICE)


def is_free_copy_scalar(t: "TpyType") -> bool:
    """A value type whose copy is a trivial register move with no heap
    allocation: fixed-width ints, bool, char, float, enums. Excludes BigInt
    and str (owned but heap-backed) and all views/reference types. Used where
    a copy is acceptable only if it is free (e.g. binding a match capture by
    value to avoid a dangling reference must not pessimize the common path).
    """
    return (is_fixed_int_type(t) or is_bool_type(t) or is_char_type(t)
            or is_float_category(t) or is_enum_type(t))


def zero_value_of(t: "TpyType") -> Any:
    """The Python value of `t`'s value-initialized storage, when its TypeDef
    declares one (`TypeDef.zero_value`)."""
    td = type_def_of(t)
    return td.zero_value if td is not None else None


def is_boundary_marshallable(t: "TpyType | None", allow_void: bool = False) -> bool:
    """Whether `t` crosses the CPython @export boundary (copy-in). Single
    admission rule shared by the sema validator and the glue emitter's drift
    assert. A missing return type (no annotation / `-> None`) is a legal
    return -- the wrapper hands back None -- but never a valid parameter type.
    Own[T] only transfers ownership of T, so it marshals iff T does.
    """
    from tpyc.typesys import VoidType
    if t is None:
        return allow_void  # no return annotation -> the wrapper hands back None
    if allow_void and isinstance(t, VoidType):
        return True  # `-> None` resolves to VoidType, not None
    inner = _boundary_inner(t)
    td = type_def_of(inner)
    # An @export class is admitted through the same per-type fact the scalars
    # use: sema sets boundary_marshal on its (dynamic) TypeDef. This is the BASE
    # rule -- scalar/str/bytes leaves + @export classes/enums -- kept by the
    # exposed-CLASS getset FIELD and enum boundaries, where container
    # marshalling is not wired. Function AND method params/returns additionally
    # admit containers; see is_function_boundary_marshallable.
    return td is not None and td.boundary_marshal


def is_function_boundary_marshallable(t: "TpyType | None",
                                      allow_void: bool = False) -> bool:
    """The @export function and exposed-class method/__init__ param/return
    boundary: the base rule plus list/dict/set/tuple of marshallable elements
    (O(n) recursive copy-in/out). Containers are not wired at the exposed-class
    getset FIELD or enum boundaries, so those keep the base
    `is_boundary_marshallable`."""
    inner = _boundary_inner(t) if t is not None else t
    if inner is not None:
        # Optional[T] is T's own crossing behind a None gate, at this
        # boundary only: the getset FIELD path (base rule) and a container
        # ELEMENT position have no gate emit, so neither peels it.
        opt = boundary_optional_inner(inner)
        if opt is not None:
            inner = opt
        elems = _container_element_types(inner)
        if elems is not None:
            return all(_is_marshallable_element(e) for e in elems)
    return is_boundary_marshallable(inner, allow_void)


def _container_element_types(t: "TpyType") -> "list[TpyType] | None":
    """The element/key/value types of a list/dict/set/tuple, else None. list/set
    expose one element type, dict its (key, value), tuple its fixed sequence."""
    from tpyc.typesys import TupleType
    if isinstance(t, TupleType):
        return list(t.element_types)
    if is_list(t) or is_set(t):
        return [a for a in t.type_args if not isinstance(a, int)][:1]
    if is_dict(t):
        return [a for a in t.type_args if not isinstance(a, int)][:2]
    return None


def _is_marshallable_element(t: "TpyType") -> bool:
    """Whether `t` may appear as a container element/key/value: a scalar/str/
    bytes leaf, a nested marshallable container, or an exposed enum/class
    (marshalled per-element through its module type handle). An exposed CLASS in
    a Hashable-required position (a `set` element or dict key) is already
    rejected upstream by the general Hashable check -- a class doesn't conform to
    Hashable -- so no boundary-specific guard is needed here; an exposed enum
    conforms and marshals in any position. (A cross-module exposed element passes
    this shape check but is rejected with a located error in the validator, which
    owns the module context.)"""
    inner = _boundary_inner(t)
    if _container_element_types(inner) is not None:
        return is_function_boundary_marshallable(inner)  # nested container
    if is_exposed_class(inner) or is_exposed_enum(inner):
        return True
    td = type_def_of(inner)
    return td is not None and td.boundary_marshal


def _boundary_peel(t: "TpyType") -> "tuple[TpyType, bool]":
    """(bare type, owned): strip the Own (ownership transfer), Ref
    (auto-inserted borrow form at param/return boundaries), and Readonly
    (immutable-borrow) wrappers so the boundary predicates see the bare
    marshalled type, and say whether an Own was among them. A class param
    arrives as Ref[Counter] (or readonly[Counter] for a comparison-dunder-style
    non-mutating param), an owning return as Own[Counter]; all marshal iff the
    inner type does. Constness itself is a separate codegen concern (the C++
    reference's const-ness), not something these type-identity predicates
    need; ownership is the one wrapper fact they do read."""
    from tpyc.typesys import OwnType, RefType, ReadonlyType
    inner = t
    owned = False
    while isinstance(inner, (OwnType, RefType, ReadonlyType)):
        owned = owned or isinstance(inner, OwnType)
        inner = inner.wrapped
    return inner, owned


def _boundary_inner(t: "TpyType") -> "TpyType":
    """The bare marshalled type behind Own/Ref/Readonly (see _boundary_peel)."""
    return _boundary_peel(t)[0]


def boundary_optional_inner(t: "TpyType | None") -> "TpyType | None":
    """The bare `T` of an `Optional[T]` boundary type (Own/Ref/Readonly
    peeled on both sides of the Optional), else None. ONE peel for every
    site that gates on None and then asks T -- admission, the form checks,
    the copy warnings, the glue's marshal-in / call-return arms and its
    alias candidates -- so no site re-derives the shape. Which form the
    gate takes is the Optional's own `uses_pointer_repr()` (`T*` over a
    reference inner, `std::optional<T>` over a value one), never re-decided
    here; an `Own` spelled INSIDE the Optional is `boundary_optional_owns`."""
    from tpyc.typesys import OptionalType
    if t is None:
        return None
    inner = _boundary_inner(t)
    return (_boundary_inner(inner.inner) if isinstance(inner, OptionalType)
            else None)


def boundary_optional_owns(t: "TpyType | None") -> bool:
    """Whether an Optional boundary type spells ownership transfer of its
    inner -- `Own[Optional[T]]` or `Optional[Own[T]]` -- which the param
    validator rejects for a class exactly as it rejects `Own[Cls]`."""
    from tpyc.typesys import OptionalType
    if t is None:
        return False
    inner, owned_outside = _boundary_peel(t)
    if not isinstance(inner, OptionalType):
        return False
    return owned_outside or _boundary_peel(inner.inner)[1]


def boundary_optional_is_pointer(t: "TpyType | None") -> bool:
    """Whether an Optional boundary type crosses in its `T*` form: a
    reference inner (an exposed reference class, a list/dict/set) and not
    under `Own[...]`, which forces the value form (`std::optional<T>`) on
    any inner. The pointer form is a live borrow -- an alias candidate at a
    param, the identity/view ladder at a return; the value form is a copy
    either way. False for a non-Optional."""
    from tpyc.typesys import pointer_repr_optional
    return pointer_repr_optional(t) is not None


def is_span_boundary_param(t: "TpyType | None") -> bool:
    """Whether `t` is a Span[T]/Span[readonly[T]] @export FUNCTION PARAMETER
    the buffer-protocol marshaller can bind: T is a fixed-width int or `float`
    (float64) -- the numeric element types the CPython buffer protocol
    (PyObject_GetBuffer) can format/itemsize-check against. Span never crosses
    as a RETURN type (v1 buffer input is param-only; a function hands back
    numeric data via list[T] instead), so this is a separate predicate checked
    only at param sites -- never folded into is_function_boundary_marshallable,
    whose admission is direction-symmetric for every other boundary type."""
    from tpyc.typesys import ReadonlyType, unwrap_readonly
    if t is None:
        return False
    inner = _boundary_inner(t)
    if not is_span(inner):
        return False
    elem = inner.type_args[0]
    if isinstance(elem, ReadonlyType):
        elem = unwrap_readonly(elem)
    return is_fixed_int_type(elem) or is_float64_type(elem)


def is_exposed_class(t: "TpyType | None") -> "bool":
    """True if `t` resolves to a user record exposed as a CPython type (`@export`
    in an ext_module). Distinguishes a class boundary (PyType_FromSpec, marshalled
    via class_bridge) from a scalar/str/bytes boundary at the glue emit site.
    Strips Own/Ref wrappers. Returns False when no compiler context is set.
    """
    if t is None:
        return False
    td = type_def_of(_boundary_inner(t))
    return td is not None and td.record is not None and td.record.exposed_to_host


def is_exposed_enum(t: "TpyType | None") -> "bool":
    """True if `t` resolves to an `@export` enum (exposed in an ext_module as a
    CPython enum type). Distinguishes an enum-value boundary (marshalled member
    <-> C++ enum via enum_bridge) from the scalar boundary at the glue emit site.
    `boundary_marshal` is set on the enum's TypeDef only when it is exposed, so
    a non-exposed enum (no CPython type to round-trip through) is not admitted."""
    if t is None:
        return False
    td = type_def_of(_boundary_inner(t))
    return td is not None and td.enum is not None and td.boundary_marshal


def is_internal_boundary_field(name: str) -> bool:
    """A field whose name begins with `_` never crosses the CPython interop
    boundary as an attribute (neither an exposed-class getset nor an exception
    data-field). It stays live C++ payload state but is invisible to Python --
    the compiler enforces what Python's own `_private` convention only advises.
    The rule is uniform across every attribute site, with no override, so a
    single predicate gates them all."""
    return name.startswith("_")


def boundary_cpp_type(t: "TpyType | None") -> str:
    # The boundary cpp type used by the glue emitter (a missing return type is
    # 'void'); admission is is_boundary_marshallable. Shared so the sema
    # validator and the glue emitter derive it identically.
    return t.to_cpp() if t is not None else "void"


def boundary_type_name(t: "TpyType | None") -> str:
    # The offending type as the user wrote it, for the unmarshallable
    # diagnostic -- the TPy rendering (`StrView`), not the C++ one
    # (`std::string_view`). Own/Ref/readonly wrappers are stripped so the name
    # matches the annotation; a missing return type reads as `None`.
    return str(_boundary_inner(t)) if t is not None else "None"


def boundary_unmarshallable_msg(name: str, what: str, type_name: str,
                                kind: str = "function") -> str:
    # `what` is "return" / "parameter '<name>'" (function) or "field '<name>'" /
    # "method '<name>' return" (class). Shared so the sema diagnostic and
    # codegen's drift assert read identically. An exposed class itself is a
    # valid boundary type, so it never appears as the offending `type_name`.
    # The first line is the diagnosis; the supported set is an indented
    # continuation so the short error scans on its own.
    return (f"@export {kind} '{name}': {what} of type '{type_name}' cannot "
            f"cross the CPython boundary yet\n"
            f"  supported types: the fixed-width ints, int, float, bool, str, "
            f"bytes, @export classes/enums defined in this module; "
            f"list/dict/set/tuple of those as function/method params/returns "
            f"(not fields); Optional[T] over any of those as a function/method "
            f"param/return, and over a scalar/str/bytes/@export enum/value "
            f"class as a field (not a container element); a "
            f"numeric Span as a param only (return numeric data as list[T])")


# Single-qname primitive predicates.
def is_str_type(t: "TpyType") -> bool:     return _is_qn(t, "builtins.str")
def is_string_type(t: "TpyType") -> bool:  return _is_qn(t, "tpy.String")
def is_str_view_type(t: "TpyType") -> bool: return _is_qn(t, "tpy.StrView")
def is_float64_type(t: "TpyType") -> bool: return _is_qn(t, "builtins.float")
def is_float32_type(t: "TpyType") -> bool: return _is_qn(t, "tpy.float32")
def is_bytes_type(t: "TpyType") -> bool:   return _is_qn(t, "builtins.bytes")


def is_owned_in_coro_frame(t: "TpyType") -> bool:
    """A `str` / `bytes` param -- bare or `str | None` / `bytes | None` -- is
    captured OWNED in a coroutine/generator frame (the view is copied into owned
    storage -- `std::string` / `tpy::bytes`, wrapped in `std::optional` for the
    nullable forms -- at frame construction), not stored as a borrow that would
    dangle across a suspension. Single source of truth so the consumers can't
    drift: the frame builder's `classify_param_kind` routes these to
    `FrameCaptureKind.OWNED_COPY` (an owned init-capture), copying in via
    `view_owned_copy_init`, and sema excludes them from a generator's
    result-borrow set (`generator_borrow_param_indices`). Explicit view types
    (`StrView`, `BytesView`, `Span[T]`) have no owned counterpart, so they are
    NOT here -- they stay borrowed (the user opted into view semantics)."""
    from tpyc.typesys import OptionalType
    inner = t.inner if isinstance(t, OptionalType) else t
    return is_str_type(inner) or is_bytes_type(inner)


def view_to_owned_conv(t: "TpyType") -> str:
    """The C++ spelling that copies a view into `t`'s owned storage form.

    It is `t`'s OWN C++ type name: every owned buffer type constructs from its
    family's view (`std::string` from a `std::string_view`, `::tpy::Bytes` and
    `::tpy::ByteArray` from a `std::span<const uint8_t>`), so the conversion is
    the type, not a helper beside it -- nothing here knows a runtime symbol.
    `t` is the OWNED type (Optional callers pass the inner)."""
    return t.to_cpp()


def has_view_param_form(t: "TpyType") -> bool:
    """True when `t`'s PARAM form is a DISTINCT view type over its own owning
    storage form -- `str` (`std::string_view` over `std::string`) and `bytes`
    (`::tpy::BytesView` over `::tpy::Bytes`) today.

    Read off the passing fact (`TpyType.param_passing`), which a TypeDef
    declares next to its param formatter, so a future family joins by
    declaring `ParamPassing.VIEW` there. `String` and `bytearray`
    are NOT this shape: their param form is a reference TO the storage form,
    which an owned lvalue binds.

    Each of the four has its OWN C++ type, so a generic `T` slot instantiated
    at one of them already resolves the twin's parameter form from the runtime
    trait; the fact no longer implies a call-site materialization.

    The fact matters wherever a slot is spelled with the STORAGE form while
    the argument renders in the param form -- a generic `T` parameter, whose
    C++ resolves the convention from the instantiation's C++ type and so
    cannot see the TPy param form. Such an argument owes an owned
    materialization, spelled by `view_to_owned_conv`."""
    return t.param_passing() is ParamPassing.VIEW


def view_owned_copy_init(t: "TpyType", arg: str) -> str:
    """Full C++ expression copying a borrow-form view param `arg` into its owned
    storage form, for a coro-frame ctor-init.
    Optional-aware: `str | None` / `bytes | None` copy the inner only when
    present (the nullable borrow `optional<view>` -> owned `optional<owned>`),
    since `span -> vector` / `string_view -> string` is not implicit through
    `std::optional`. Only valid for `is_owned_in_coro_frame` types. Single source
    so the frame builder and gen_async share the spelling."""
    from tpyc.typesys import OptionalType
    if isinstance(t, OptionalType):
        conv = view_to_owned_conv(t.inner)
        return f"{arg} ? std::make_optional({conv}(*{arg})) : std::nullopt"
    return f"{view_to_owned_conv(t)}({arg})"


def is_bytearray_type(t: "TpyType") -> bool: return _is_qn(t, "builtins.bytearray")
def is_bytes_view_type(t: "TpyType") -> bool: return _is_qn(t, "tpy.BytesView")
def is_basic_slice_type(t: "TpyType") -> bool: return _is_qn(t, "tpy.basic_slice")
def is_slice_type(t: "TpyType") -> bool:   return _is_qn(t, "builtins.slice")


# Value types that carry an interior pointer into source storage.
# Returning one that borrows from a local would dangle, so these participate
# in dangling-reference and provenance tracking alongside reference types.
def is_spanlike_view(t: "TpyType") -> bool:
    """Span or the *args body view -- contiguous views sharing body-operation
    and borrowing-provenance semantics. Distinct from `is_span` (real
    `std::span` only), which gates std::span emission and span coercion that
    varargs must NOT satisfy."""
    return is_span(t) or is_varargs(t)


def declares_borrowing_view(td: Optional[TypeDef]) -> bool:
    """The declared borrowing-view fact, read here only: by the lifetime rules
    through `is_borrowing_view_type` and by the readonly template-argument
    render through `spells_readonly_arg_const`."""
    return td is not None and td.is_borrowing_view


def is_borrowing_view_type(t: "TpyType") -> bool:
    return declares_borrowing_view(type_def_of(t))


def iter_view_overloads(record: "RecordInfo") -> "list[FunctionInfo]":
    """The `__iter__` overloads `record` runs -- its own, else the nearest
    ancestor's in its MRO (`method_definer_in_mro`) -- that hand
    out a borrowing view of its storage (`ArrayList`'s `SpanIter`)."""
    from tpyc.typesys import method_definer_in_mro, unwrap_readonly
    found = method_definer_in_mro(record, "__iter__", record_info_of)
    overloads = found[1].get_method_overloads("__iter__") if found else []
    return [m for m in overloads
            if m.return_type is not None
            and is_borrowing_view_type(unwrap_readonly(m.return_type))]


def owned_from_view_explicit(t: "TpyType") -> bool:
    td = type_def_of(t)
    return td is not None and td.owned_from_view_explicit


def iter_yields_ref_tuple_proxies(t: "TpyType") -> bool:
    td = type_def_of(t)
    return td is not None and td.iter_yields_ref_tuple_proxies


# Trait accessors. Return the dataclass or None if the type isn't in the
# corresponding category. Callers should prefer these over reading .bits /
# .signed / .min_value / .max_value from subclasses directly.

def int_traits_of(t: "TpyType") -> Optional[IntTraits]:
    td = type_def_of(t)
    return td.int_traits if td is not None else None


def float_traits_of(t: "TpyType") -> Optional[FloatTraits]:
    td = type_def_of(t)
    return td.float_traits if td is not None else None


def record_info_of(t: "TpyType") -> Optional["RecordInfo"]:
    """Return the RecordInfo payload attached to this type's TypeDef, if any.

    Returns None for types without a TypeDef or without an attached record
    (structural wrappers, primitives, user records with no public qname, ...)."""
    td = type_def_of(t)
    return td.record if td is not None else None


def protocol_info_of(t: "TpyType") -> Optional["ProtocolInfo"]:
    """Return the ProtocolInfo payload attached to this type's TypeDef, if any."""
    td = type_def_of(t)
    return td.protocol if td is not None else None


def protocol_getitem(protocol: "TpyType") -> "tuple[MethodSignature, ProtocolInfo] | None":
    """`protocol`'s `__getitem__` requirement and the protocol it is read
    through; None when it declares none."""
    info = protocol_info_of(protocol)
    sig = (next((m for m in info.methods if m.name == "__getitem__"), None)
           if info is not None else None)
    return (sig, info) if sig is not None else None


def return_exception_marker(record: "RecordInfo") -> "NominalType | None":
    """The `ReturnException` marker among the protocols `record` itself lists,
    or None. The one place that spells the test: the marker does not propagate
    through inheritance, so only the record's OWN protocols count."""
    for proto in record.implemented_protocols:
        if proto.qualified_name() == qnames.RETURN_EXCEPTION:
            return proto
    return None


def record_base_cpp(record: "RecordInfo", parent: "NominalType",
                    render: "Callable[[NominalType], str] | None" = None) -> str:
    """The C++ spelling of `parent` as a base class of `record`.

    A return exception lists `Exception` among its Python bases because CPython
    only raises BaseException subclasses, but its C++ struct derives from the
    non-throwable value base the `ReturnException` marker names (`@native` on
    the stub), so it stays a plain value outside the Throwable hierarchy.
    `render` spells an ordinary parent where the caller has its own type
    renderer; the default is the type's own `to_cpp()`.
    """
    if (record.is_return_exception and not record.is_native
            and parent.qualified_name() == qnames.EXCEPTION):
        marker = return_exception_marker(record)
        info = protocol_info_of(marker) if marker is not None else None
        # Falling back to `::tpy::Exception` here would silently make the
        # struct a Throwable again.
        assert info is not None and info.cpp_concept, (
            f"ReturnException stub names no C++ value base for '{record.name}'")
        return info.cpp_concept
    return render(parent) if render is not None else parent.to_cpp()


def is_subtype(sub: "RecordInfo | ProtocolInfo | None",
               supertype: "ProtocolInfo | None") -> bool:
    """Return True if ``sub`` is a nominal subtype of the protocol
    ``supertype`` (by its qualified name, never its short name).

    The single source of truth for nominal subtype queries. Membership is
    a set lookup against ``sub.transitive_supertypes`` (populated once at
    registration; see sema/registration.py). Filters callers may want on
    top -- ``is_dynamic`` on the matching protocol, ``is_native`` on the
    record, structural conformance via collected methods -- are layered
    at the call site, not baked into the cache.

    Strict: a protocol is not its own subtype, so the kernel stays pure
    ancestor lookup; callers that want reflexivity check identity first.
    """
    if sub is None or supertype is None:
        return False
    return supertype.qualified_name() in sub.transitive_supertypes


def type_param_subst(reference: "NominalType",
                     info: "ProtocolInfo | RecordInfo | None",
                     ) -> "dict[str, TpyType]":
    """`info`'s type parameters bound to the type arguments `reference`
    names: for `class Foo[U](Iterable[U])`, the reference `Iterable[U]`
    gives {Iterable.T -> U}. Empty when `info` is unknown (a forward ref)
    or not generic. INT-kind arguments (`Array[T, N=8]`) are skipped: only
    `TpyType` substitution reads the map."""
    from tpyc.typesys import TpyType
    if info is None or not info.type_params or not reference.type_args:
        return {}
    return {name: arg for name, arg in zip(info.type_params, reference.type_args)
            if isinstance(arg, TpyType)}


def protocol_mro(info: "ProtocolInfo", *, strict: bool = False,
                 _visiting: "frozenset[str]" = frozenset(),
                 ) -> "list[NominalType]":
    """The protocol ancestors of `info` in Python's method resolution order
    (C3, self excluded), each spelled in `info`'s own type parameters:
    `class Leaf[V](Mid[V])` over `class Mid[U](Base[U])` gives
    `[Mid[V], Base[V]]`. A member is the first declaration along
    `[info] + protocol_mro(info)`. Read at query time, not from
    `transitive_supertypes`, which misses an import-cycle peer's parents
    (BUGS.md#protocol-closure-misses-cycle-peer-parents), and memoized on
    the compiler until a protocol registers (`protocol_registered`). Where
    no C3 order exists (the protocol's declaration is refused for it) it is
    the direct parents alone, unless `strict`, which raises
    C3LinearizationError."""
    from tpyc.typesys import C3LinearizationError
    cache = protocol_cache("mro", info)
    qname = info.qualified_name()
    if not strict and cache is not None and None in cache:
        return cache[None]
    # A malformed parent cycle (rejected elsewhere) must terminate.
    if qname in _visiting:
        return []
    visiting = _visiting | {qname}
    try:
        order = _protocol_c3(info, visiting)
    except C3LinearizationError:
        if strict:
            raise
        # The declaration is refused for it (`_check_subprotocol_substitutes`);
        # until then the direct parents stand in, unmerged.
        order = list(info.parent_protocols)
    if cache is not None:
        cache[None] = order
    return order


def _protocol_c3(info: "ProtocolInfo", visiting: "frozenset[str]") -> "list[NominalType]":
    from tpyc.typesys import NominalType, TpyType, c3_over_parents, substitute_type_params_structural

    def ancestors_of(parent: TpyType) -> list[TpyType]:
        parent_info = protocol_info_of(parent)
        if parent_info is None or not isinstance(parent, NominalType):
            return []
        subst = type_param_subst(parent, parent_info)
        return [substitute_type_params_structural(e, subst) if subst else e
                for e in protocol_mro(parent_info, _visiting=visiting)]
    return [e for e in c3_over_parents(info.parent_protocols, ancestors_of)
            if isinstance(e, NominalType)]


class ProtocolCaches:
    """The compiler's memo of protocol answers: per protocol, one table per
    kind, keyed within as its reader chooses. An answer about a protocol
    reads only that protocol and its ancestors, so it stands until one of
    them registers (`protocol_registered`)."""

    def __init__(self) -> None:
        self._entries: dict[str, dict[str, dict]] = {}
        # A protocol's qname -> the cached protocols that inherit it, as
        # their declarations said when their entry was made.
        self._dependents: dict[str, set[str]] = {}

    def table(self, kind: str, info: "ProtocolInfo") -> dict:
        qname = info.qualified_name()
        entry = self._entries.get(qname)
        if entry is None:
            entry = self._entries[qname] = {}
            for ancestor in _declared_ancestors(info):
                self._dependents.setdefault(ancestor, set()).add(qname)
        return entry.setdefault(kind, {})

    def evict(self, qname: str) -> None:
        self._entries.pop(qname, None)
        for dependent in self._dependents.pop(qname, ()):
            self._entries.pop(dependent, None)

    def clear(self) -> None:
        self._entries.clear()
        self._dependents.clear()


def protocol_ancestors(info: "ProtocolInfo"
                       ) -> "Iterator[tuple[str, ProtocolInfo | None]]":
    """Each protocol `info` inherits through its declared parents, once per
    qname, with its ProtocolInfo -- None for a parent that does not resolve
    (yet), whose own parents are then unknown. Terminates on a malformed
    cycle in `parent_protocols`."""
    seen: set[str] = set()
    todo = list(info.parent_protocols)
    while todo:
        parent = todo.pop()
        parent_info = protocol_info_of(parent)
        qname = (parent_info.qualified_name() if parent_info is not None
                 else parent.qualified_name())
        if qname is None or qname in seen:
            continue
        seen.add(qname)
        yield qname, parent_info
        if parent_info is not None:
            todo.extend(parent_info.parent_protocols)


def _declared_ancestors(info: "ProtocolInfo") -> "set[str]":
    """The qnames of every protocol `info` inherits through its declared
    parents. An unresolved parent -- an import-cycle peer not declared yet
    -- still counts: its registration must evict this entry."""
    return {qname for qname, _ in protocol_ancestors(info)}


def protocol_cache(kind: str, info: "ProtocolInfo") -> "dict | None":
    """The compiler's memo of `info`'s answers of one `kind`
    (`ProtocolCaches`); None outside a compilation."""
    caches = getattr(get_current_compiler(), "protocol_caches", None)
    return None if caches is None else caches.table(kind, info)


def protocol_registered(qname: str) -> None:
    """Protocol `qname`'s declaration was registered or completed (an
    import-cycle peer's skeleton filled in): the answers memoized for it and
    for every protocol inheriting it are dropped; every other protocol's
    stand."""
    caches = getattr(get_current_compiler(), "protocol_caches", None)
    if caches is not None:
        caches.evict(qname)


def restate_signature(method: "MethodSignature", subst: "dict[str, TpyType]",
                      substitute: "Callable[[TpyType, dict[str, TpyType]], TpyType]",
                      ) -> "MethodSignature":
    """`method` with `subst` applied to its parameter and return types by
    `substitute` (a structural walk, or sema's `substitute_types`)."""
    if not subst:
        return method
    return dataclasses.replace(
        method,
        params=[(n, substitute(t, subst)) for n, t in method.params],
        return_type=substitute(method.return_type, subst))


def methods_at_reference(
    methods: "list[MethodSignature]", reference: "NominalType",
    info: "ProtocolInfo | RecordInfo",
    substitute: "Callable[[TpyType, dict[str, TpyType]], TpyType]",
) -> "list[MethodSignature]":
    """`info`'s own `methods`, in its type-parameter scope, restated at its
    inheritance reference `reference`: `Base[int32]` turns
    `get(self) -> T` into `get(self) -> int32`."""
    subst = type_param_subst(reference, info)
    if not subst:
        return methods
    return [restate_signature(m, subst, substitute) for m in methods]


def protocol_effective_methods(
    info: "ProtocolInfo",
    at: "Callable[[list[MethodSignature], NominalType, ProtocolInfo], list[MethodSignature]] | None" = None,
) -> "list[MethodSignature]":
    """The members of protocol `info`: per name the first declaration
    along `[info] + protocol_mro(info)`, so a redeclaration shadows what it
    inherits and a diamond resolves as CPython resolves it. ``at`` restates
    an ancestor's own methods at its entry (its type parameters bound to
    the entry's arguments, spelled in `info`'s parameters)."""
    by_name = {m.name: m for m in info.methods}
    for ancestor in protocol_mro(info):
        ancestor_info = protocol_info_of(ancestor)
        if ancestor_info is None:
            continue
        methods = (ancestor_info.methods if at is None
                   else at(ancestor_info.methods, ancestor, ancestor_info))
        for method in methods:
            by_name.setdefault(method.name, method)
    return list(by_name.values())


def protocol_effective_fields(
    info: "ProtocolInfo",
    substitute: "Callable[[TpyType, dict[str, TpyType]], TpyType]",
) -> "list[tuple[str, TpyType]]":
    """The fields of protocol `info`, its ancestors' included: per name the
    first declaration along `[info] + protocol_mro(info)`, an ancestor's
    restated by `substitute` at its entry (spelled in `info`'s parameters),
    as `protocol_effective_methods` does for methods."""
    by_name: dict[str, tuple[str, TpyType]] = {
        name: (name, t) for name, t in info.fields}
    for ancestor in protocol_mro(info):
        ancestor_info = protocol_info_of(ancestor)
        if ancestor_info is None:
            continue
        subst = type_param_subst(ancestor, ancestor_info)
        for name, t in ancestor_info.fields:
            if name not in by_name:
                by_name[name] = (name, substitute(t, subst) if subst else t)
    return list(by_name.values())


def protocol_ancestor_at(protocol: "NominalType", ancestor: "NominalType",
                         ) -> "NominalType | None":
    """`ancestor`'s class as protocol `protocol` (itself included) inherits
    it, at the type arguments `protocol`'s declarations instantiate it with
    at `protocol`'s own arguments: `class Child[T](Base[list[T]], Protocol)`
    makes `Child[int32]` a `Base[list[int32]]`. None when it does not
    inherit it. Memoized as `protocol_mro` is."""
    from tpyc.typesys import NominalType, same_class, substitute_type_params_structural
    if same_class(protocol, ancestor):
        return protocol
    info = protocol_info_of(protocol)
    if info is None:
        return None
    cache = protocol_cache("ancestor", info)
    key = (protocol, ancestor.qualified_name())
    if cache is not None and key in cache:
        return cache[key]
    found: "NominalType | None" = None
    for entry in protocol_mro(info):
        if same_class(entry, ancestor):
            subst = type_param_subst(protocol, info)
            at = substitute_type_params_structural(entry, subst) if subst else entry
            found = at if isinstance(at, NominalType) else None
            break
    if cache is not None:
        cache[key] = found
    return found


def protocol_is_ancestor_at(protocol: "NominalType", ancestor: "NominalType",
                            ) -> "bool | None":
    """Whether protocol `protocol` is an `ancestor` at exactly `ancestor`'s
    type arguments (`protocol_ancestor_at`): `Cell` and `Own[Cell]` are
    different arguments. A bare `ancestor` asks for its class at any
    arguments. None when it does not inherit `ancestor`'s class at all."""
    found = protocol_ancestor_at(protocol, ancestor)
    if found is None:
        return None
    return not ancestor.type_args or found.type_args == ancestor.type_args


def enum_info_of(t: "TpyType") -> Optional[EnumInfo]:
    """Return the EnumInfo payload attached to this type's TypeDef, if any.

    Every enum registered by sema has a TypeDef entry (sema/registration.py
    assigns each enum a qname, including `__main__.<name>` for entry-point
    enums). Returns None for non-enum types."""
    td = type_def_of(t)
    return td.enum if td is not None else None


def is_enum_type(t: "TpyType") -> bool:
    """True for any enum -- both plain Enum and IntEnum."""
    return _is_cat(t, TypeCategory.ENUM)


def is_int_enum_type(t: "TpyType") -> bool:
    """True for IntEnum specifically; False for plain Enum and non-enums.

    IntEnum shares TypeCategory.ENUM with plain Enum; the distinction is
    `enum.is_int_enum`."""
    info = enum_info_of(t)
    return info is not None and info.is_int_enum


def is_value_text_enum_type(t: "TpyType") -> bool:
    """True for an enum whose str() and format() are its member's value (an
    `IntEnum`); a plain Enum or an `int, Enum` mixin writes `E.MEMBER`."""
    info = enum_info_of(t)
    return info is not None and info.str_is_value


def _spell_std(cpp: str) -> str:
    from tpyc.typesys import spell_std
    return spell_std(cpp)


# --- Population -----------------------------------------------------------

def _populate() -> None:
    TC = TypeCategory
    # Every runtime type below default-constructs to an empty / zero value
    # except the iterator adapter SpanIter (it has no default constructor)
    # and varargs.
    _INERT = CppDefaultInit.INERT

    # Fixed-width integers (signed + unsigned). Value types. cpp_formatter
    # renders as int{bits}_t / uint{bits}_t derived from int_traits.
    def _int_cpp(bits: int, signed: bool):
        name = f"int{bits}_t" if signed else f"uint{bits}_t"

        def fmt(args) -> str:
            # A spelling that must survive any name in scope: a C++
            # parameter or local may be named `int32_t` too.
            from tpyc.typesys import qualifying_std_scalars
            return (_spell_std(f"std::{name}") if qualifying_std_scalars()
                    else name)
        return fmt

    for bits in (8, 16, 32, 64):
        for signed in (True, False):
            prefix = "int" if signed else "uint"
            qn = f"tpy.{prefix}{bits}"
            register(TypeDef(
                qn, TC.FIXED_INT, is_value_type=True, boundary_marshal=True,
                cpp_default_init=_INERT, loan_inert=True, primitive_ops=True, zero_value=0,
                cpp_formatter=_int_cpp(bits, signed),
                param_cpp_formatter=_int_cpp(bits, signed),
                int_traits=IntTraits(bits=bits, signed=signed),
            ))

    # BigInt: heap-backed, expensive to copy, passed by const reference.
    register(TypeDef(
        "builtins.int", TC.BIG_INT, cpp_default_init=_INERT, is_value_type=True, boundary_marshal=True,
        cpp_formatter=lambda args: "::tpy::BigInt",
        param_cpp_formatter=lambda args: "const ::tpy::BigInt&",
        param_passing=ParamPassing.CONST_REF,
        is_expensive_copy=True, param_needs_copy_for_reassign=True,
        owned_leaf=True, primitive_ops=True, compares_fixed_ints=True, zero_value=0,
        # Declared, not defaulted: BigInt's own allocation failure is a panic,
        # though `from_str` still allocates through a throwing vector
        # (BUGS.md#bigint-from-str-bad-alloc-throws).
        copy_may_raise=False,
    ))

    # Floats.
    register(TypeDef(
        "builtins.float", TC.FLOAT, cpp_default_init=_INERT, is_value_type=True, boundary_marshal=True,
        loan_inert=True, primitive_ops=True, zero_value=0.0,
        cpp_formatter=lambda args: "double",
        param_cpp_formatter=lambda args: "double",
        float_traits=FloatTraits(bits=64), binding_result_cast=True,
    ))
    register(TypeDef(
        "tpy.float32", TC.FLOAT, cpp_default_init=_INERT, is_value_type=True,
        loan_inert=True, primitive_ops=True, zero_value=0.0,
        cpp_formatter=lambda args: "float",
        param_cpp_formatter=lambda args: "float",
        float_traits=FloatTraits(bits=32), binding_result_cast=True,
    ))

    # Bool and char.
    register(TypeDef(
        "builtins.bool", TC.BOOL, cpp_default_init=_INERT, is_value_type=True, boundary_marshal=True,
        loan_inert=True, primitive_ops=True, zero_value=False,
        ctor_arg_truth_test=True, binding_result_cast=True,
        cpp_formatter=lambda args: "bool",
        param_cpp_formatter=lambda args: "bool",
    ))
    register(TypeDef(
        "tpy.char", TC.CHAR, cpp_default_init=_INERT, is_value_type=True,
        loan_inert=True, primitive_ops=True, zero_value="\0",
        cpp_formatter=lambda args: "char",
        param_cpp_formatter=lambda args: "char",
    ))

    # String family. All flavors report is_value_type=True; String and str
    # are heap-backed and expensive to copy, StrView is a lightweight view.
    # element_of returns CHAR so iteration / for-each over any str-family
    # type yields char.
    def _char_elem(args):
        from tpyc.typesys import CHAR
        return CHAR

    register(TypeDef(
        "builtins.str", TC.STR, cpp_default_init=_INERT, is_value_type=True, boundary_marshal=True,
        cpp_formatter=lambda args: _spell_std("std::string"),
        param_cpp_formatter=lambda args: _spell_std("std::string_view"),
        param_passing=ParamPassing.VIEW,
        is_expensive_copy=True, param_needs_copy_for_reassign=True,
        owned_leaf=True, primitive_ops=True, copy_may_raise=True, zero_value="",
        element_of=_char_elem,
    ))
    register(TypeDef(
        "tpy.String", TC.STR, cpp_default_init=_INERT, is_value_type=True,
        cpp_formatter=lambda args: "::tpy::String",
        param_cpp_formatter=lambda args: "const ::tpy::String&",
        param_passing=ParamPassing.CONST_REF,
        is_expensive_copy=True, param_needs_copy_for_reassign=True,
        owned_leaf=True, primitive_ops=True, copy_may_raise=True, zero_value="",
        element_of=_char_elem,
    ))
    register(TypeDef(
        "tpy.StrView", TC.STR, cpp_default_init=_INERT, is_value_type=True,
        is_send=False, is_sync=True,
        cpp_formatter=lambda args: _spell_std("std::string_view"),
        param_cpp_formatter=lambda args: _spell_std("std::string_view"),
        element_of=_char_elem,
    ))

    # Bytes family. bytes/bytearray are heap-backed (each its own class over
    # std::vector<uint8_t>, so a trait keyed on the C++ type can tell them --
    # and list[uint8] -- apart), BytesView borrows (its own class over
    # std::span<const uint8_t>, for the same reason against
    # Span[readonly[uint8]]). Element type is uint8.
    def _u8_elem(args):
        from tpyc.typesys import UINT8
        return UINT8

    register(TypeDef(
        "builtins.bytes", TC.BYTES, cpp_default_init=_INERT, is_value_type=True, boundary_marshal=True,
        cpp_formatter=lambda args: "::tpy::Bytes",
        param_cpp_formatter=lambda args: "::tpy::BytesView",
        param_passing=ParamPassing.VIEW, owned_from_view_explicit=True,
        is_expensive_copy=True, param_needs_copy_for_reassign=True,
        owned_leaf=True, primitive_ops=True, copy_may_raise=True, zero_value=b"",
        element_of=_u8_elem,
    ))
    register(TypeDef(
        # A mutable buffer is a reference type (like list/dict/set): locals and
        # field/return reads alias rather than deep-copy the buffer, matching
        # CPython. bytes stays value-like (immutable, so a copy is unobservable).
        "builtins.bytearray", TC.BYTES, cpp_default_init=_INERT,
        # Send (owns a plain u8 buffer, no shared refs) but not Sync (mutable),
        # same as list[int32]; the reference-type default is non-Send, so spell
        # it out.
        is_send=True, is_sync=False,
        cpp_formatter=lambda args: "::tpy::ByteArray",
        param_cpp_formatter=lambda args: "const ::tpy::ByteArray&",
        param_mut_cpp_formatter=lambda args: "::tpy::ByteArray&",
        is_expensive_copy=True, param_needs_copy_for_reassign=True,
        element_of=_u8_elem,
    ))
    register(TypeDef(
        "tpy.BytesView", TC.BYTES, cpp_default_init=_INERT, is_value_type=True,
        is_send=False, is_sync=True,
        cpp_formatter=lambda args: "::tpy::BytesView",
        param_cpp_formatter=lambda args: "::tpy::BytesView",
        element_of=_u8_elem,
    ))

    # Slice types (value types, no subscript). basic_slice is tpy-specific
    # (no CPython analog); slice is the CPython built-in.
    register(TypeDef(
        "tpy.basic_slice", TC.SLICE, cpp_default_init=_INERT, is_value_type=True,
        cpp_formatter=lambda args: "::tpy::BasicSlice",
        param_cpp_formatter=lambda args: "::tpy::BasicSlice",
    ))
    register(TypeDef(
        "builtins.slice", TC.SLICE, cpp_default_init=_INERT, is_value_type=True,
        cpp_formatter=lambda args: "::tpy::Slice",
        param_cpp_formatter=lambda args: "::tpy::Slice",
    ))

    # Containers.
    # subscript_borrows reflects the current subclass .subscript_borrows().
    # Span itself does NOT set subscript_borrows=True in the current code
    # (its subscript returns the element by reference, not a borrow view);
    # see typesys.py SpanType -- inherits the TpyType default.
    # list[T]: is_send from element, is_sync always False (mutable); cpp
    # emits std::vector<T>; subscript_borrows (element view of container).
    register(TypeDef(
        "builtins.list", TC.LIST, cpp_default_init=_INERT,
        subscript_borrows=True,
        is_send=lambda args: args[0].is_send(),
        is_sync=False,
        cpp_formatter=lambda args: _spell_std(f"std::vector<{args[0].to_cpp()}>"),
    ))

    # dict[K, V]: send requires BOTH key and value Send; sync always False
    # (mutable container). Subscript d[k] returns V (type_args[1]); default
    # NominalType.get_element_type would return K (first type_arg), so use
    # element_of to override. cpp: ::tpy::ordered_map<K, V>.
    register(TypeDef(
        "builtins.dict", TC.DICT, cpp_default_init=_INERT,
        subscript_borrows=True, ctor_keywords_are_entries=True,
        is_send=lambda args: args[0].is_send() and args[1].is_send(),
        is_sync=False,
        cpp_formatter=lambda args: f"::tpy::ordered_map<{args[0].to_cpp()}, {args[1].to_cpp()}>",
        element_of=lambda args: args[1],
    ))

    # set[T]: is_send depends on element (set is safe to transfer across
    # threads only when its element is); is_sync always False (mutable
    # container). C++ name diverges: set[T] -> ::tpy::ordered_set<T>.
    register(TypeDef(
        "builtins.set", TC.SET, cpp_default_init=_INERT,
        is_send=lambda args: args[0].is_send(),
        is_sync=False,
        cpp_formatter=lambda args: f"::tpy::ordered_set<{args[0].to_cpp()}>",
    ))

    # Dict views: value_type=True but is_send/is_sync forced False (they
    # borrow from the parent dict). The C++ spelling comes from the stubs'
    # own `@native("tpy::dict_*_view")`.
    register(TypeDef("builtins.dict_keys",   TC.DICT_VIEW, cpp_default_init=_INERT, is_value_type=True,
                     is_send=False, is_sync=False))
    register(TypeDef("builtins.dict_values", TC.DICT_VIEW, cpp_default_init=_INERT, is_value_type=True,
                     is_send=False, is_sync=False))
    register(TypeDef("builtins.dict_items",  TC.DICT_VIEW, cpp_default_init=_INERT, is_value_type=True,
                     is_send=False, is_sync=False))
    register(TypeDef(
        "builtins.Range", TC.RANGE, cpp_default_init=_INERT, is_value_type=True,
        cpp_formatter=lambda args: f"::tpy::Range<{args[0].to_cpp()}>",
    ))

    # Array[T, N]: fixed-size, value-like (not heap-backed). type_args is
    # (element, size) where size is int or integer-kind TypeParamRef.
    # cpp: std::array<T, N>; is_send/is_sync propagate from element.
    def _array_cpp(args: tuple) -> str:
        from tpyc.typesys import template_args_cpp
        args_cpp = template_args_cpp("Array", get_type_def("tpy.Array"), args,
                                     lambda a: a.to_cpp())
        return _spell_std(f"std::array<{args_cpp}>")

    register(TypeDef(
        "tpy.Array", TC.ARRAY,
        subscript_borrows=True,
        is_send=lambda args: args[0].is_send(),
        is_sync=lambda args: args[0].is_sync(),
        cpp_formatter=_array_cpp,
        needs_explicit_element_target=True,
    ))
    # Span[T] / Span[readonly[T]]: value-type view; never Send (borrows);
    # Sync only for readonly variant whose element is Sync.
    _span_cpp = _ViewTemplateFormatter("std::span")

    def _span_is_sync(args: tuple) -> bool:
        from tpyc.typesys import ReadonlyType, unwrap_readonly
        elem = args[0]
        if isinstance(elem, ReadonlyType):
            return unwrap_readonly(elem).is_sync()
        return False

    def _readonly_view_elem(args: tuple):
        # Element type for a Span/SpanIter view. Keep readonly[T] on an
        # element holding a reference (a tuple with a record element
        # included) so a write through it is caught by the readonly-mutation
        # gate at sema, not only by C++ const; strip it where it protects
        # nothing, where a by-value read drops const anyway (else
        # numeric/value consumers see readonly[int32] and reject).
        from tpyc.typesys import ReadonlyType, canonical_readonly
        elem = args[0]
        if isinstance(elem, ReadonlyType):
            return canonical_readonly(elem)
        return elem

    _span_elem = _readonly_view_elem

    register(TypeDef(
        "tpy.Span", TC.SPAN, cpp_default_init=_INERT,
        is_value_type=True,
        is_send=False,
        is_sync=_span_is_sync,
        cpp_formatter=_span_cpp,
        element_of=_span_elem,
        needs_explicit_element_target=True,
    ))

    # varargs[T] / varargs[readonly[T]]: the body view of a *args parameter.
    # Span-like (value-type contiguous view, never Send, borrows) but a
    # DISTINCT category so it is not is_span -- it deliberately exposes no
    # conversion to std::span (the runtime tpy::varargs<T> can't), so passing
    # a vararg to a Span[T] parameter is rejected at sema instead of failing
    # the C++ build. Shares Span's readonly-element handling.
    _varargs_cpp = _ViewTemplateFormatter("::tpy::varargs")

    register(TypeDef(
        "tpy.varargs", TC.VARARGS,
        is_value_type=True,
        is_send=False,
        is_sync=_span_is_sync,
        cpp_formatter=_varargs_cpp,
        element_of=_readonly_view_elem,
        needs_explicit_element_target=True,
        user_spellable=False,
    ))

    # Iterator adapter. SpanIter forces is_send/is_sync=False (borrows from
    # the underlying span).
    _span_iter_cpp = _ViewTemplateFormatter("::tpy::SpanIter")

    register(TypeDef("tpy.SpanIter", TC.ITERATOR, is_value_type=True,
                     is_send=False, is_sync=False,
                     cpp_formatter=_span_iter_cpp,
                     element_of=_readonly_view_elem))

    # Async Waker: TPy-owned `ValueType` class in `tpy/coro/__init__.py`.
    # Static entry required because the `WAKER` singleton in `typesys.py`
    # is bound at module load (before sema attaches the RecordInfo), so
    # any pre-sema query of value-ness consults this entry directly.
    register(TypeDef(
        "tpy.coro.Waker", TC.RECORD, is_value_type=True,
        # Its all-defaulted `__init__` is its default constructor, as the
        # record walk (`typesys.cpp_default_init`) says of the stub.
        cpp_default_init=CppDefaultInit.USER_INIT,
        is_send=False, is_sync=False,
        cpp_formatter=lambda args: "::tpystd::coro::Waker",
    ))

    # `tpy::MovableAtomic` inherits `std::atomic`'s value-initializing default
    # ctor, which its stub `__init__` (one required value) cannot declare.
    register(TypeDef(
        "tpy.atomic._RawAtomic", TC.RECORD, cpp_default_init=_INERT,
    ))

    _populate_factories()


def _populate_factories() -> None:
    """Attach `param_kinds` + `type_factory` to the TypeDefs registered
    above, and register the one structural-wrapper entry that has no
    other TypeDef (`tpy.Ptr`).

    Typesys is imported lazily here because `typesys.py` imports
    `TypeCategory` from this module at its top level.  By the time
    `_populate_factories` runs, typesys is either fully loaded or
    mid-load with its singletons / `make_*` factories already defined
    (the `type_def_registry` import sits on typesys's last page)."""
    from tpyc.typesys import (
        TypeParamKind,
        PtrType, ReadonlyType,
        make_list, make_dict, make_dict_keys_view, make_dict_values_view,
        make_dict_items_view, make_set, make_array, make_span,
        make_span_iter, make_range, WAKER,
        FLOAT32, FLOAT, BIGINT, BOOL, CHAR, STR, STRING, STRVIEW,
        BYTES, BYTEARRAY, BYTESVIEW, BASIC_SLICE, SLICE,
        INT8, INT16, INT32, INT64, UINT8, UINT16, UINT32, UINT64,
    )
    TYPE = TypeParamKind.TYPE
    INT = TypeParamKind.INT
    TC = TypeCategory

    def _ptr_factory(t):
        # Normalize readonly[T] arg: Ptr[readonly[T]] stores ReadonlyType(T)
        # as the pointee, matching the resolver's current construction path.
        if isinstance(t, ReadonlyType):
            return PtrType(t.wrapped, is_readonly=True)
        return PtrType(t)

    # tpy.Ptr is the only factory-reachable structural wrapper. Register
    # it with category STRUCTURAL_WRAPPER so the registry is the single
    # source of factory truth. is_value_type mirrors PtrType.is_value_type()
    # for the conformance check that iterates over canonical instances.
    #
    # The type_resolver's `tpy:Ptr` structural-wrapper branch (canonical
    # walker-tagged name) fires before generic-factory resolution for a
    # `Ptr` imported from `tpy`; an annotation spelling a re-export of it
    # (`from side import Ptr`, where `side` imports it from `tpy`) misses
    # that branch and resolves through `_ptr_factory` in
    # `_resolve_generic_type_from_ref`. The factory is also reached via
    # `find_factory_by_simple_name` existence checks (parser
    # subscript-as-value, sema "requires: from tpy import Ptr" hint), an
    # arg-less `Ptr()` at an annotated slot (sema's `factory_of_binding`
    # of the name's binding) and the FACTORY_SNAPSHOT conformance tests.
    # The ReadonlyType normalization above matches the resolver's own
    # Ptr handling so both paths stay semantically interchangeable if
    # the structural branch ever goes away.
    register(TypeDef(
        "tpy.Ptr", TC.STRUCTURAL_WRAPPER,
        is_value_type=True,
        param_kinds=(TYPE,),
        type_factory=_ptr_factory,
    ))

    # Nominal-type entries: attach param_kinds + type_factory onto the
    # TypeDefs already registered by `_populate()`. Order mirrors the
    # former `_get_type_factories` table so reviewers can diff the two.
    _factories: list[tuple[str, tuple, Callable[..., "TpyType"]]] = [
        ("builtins.list",        (TYPE,),      lambda t: make_list(t)),
        ("builtins.dict",        (TYPE, TYPE), make_dict),
        ("builtins.dict_keys",   (TYPE, TYPE), make_dict_keys_view),
        ("builtins.dict_values", (TYPE, TYPE), make_dict_values_view),
        ("builtins.dict_items",  (TYPE, TYPE), make_dict_items_view),
        ("builtins.set",         (TYPE,),      make_set),
        ("builtins.Range",       (TYPE,),      make_range),
        ("tpy.Array",            (TYPE, INT),  lambda t, n: make_array(t, n)),
        ("tpy.Span",             (TYPE,),      lambda t: make_span(t)),
        ("tpy.SpanIter",         (TYPE,),      make_span_iter),
        ("tpy.coro.Waker",       (),           lambda: WAKER),
        ("tpy.float32",          (),           lambda: FLOAT32),
        ("tpy.char",             (),           lambda: CHAR),
        ("tpy.String",           (),           lambda: STRING),
        ("tpy.StrView",          (),           lambda: STRVIEW),
        ("builtins.int",         (),           lambda: BIGINT),
        ("builtins.float",       (),           lambda: FLOAT),
        ("builtins.bool",        (),           lambda: BOOL),
        ("builtins.str",         (),           lambda: STR),
        ("builtins.bytes",       (),           lambda: BYTES),
        ("builtins.bytearray",   (),           lambda: BYTEARRAY),
        ("tpy.BytesView",        (),           lambda: BYTESVIEW),
        ("tpy.basic_slice",      (),           lambda: BASIC_SLICE),
        ("builtins.slice",       (),           lambda: SLICE),
    ]
    for qn, kinds, fac in _factories:
        td = _type_defs[qn]
        td.param_kinds = kinds
        td.type_factory = fac

    for singleton in (INT8, INT16, INT32, INT64, UINT8, UINT16, UINT32, UINT64):
        qn = singleton.qualified_name()
        td = _type_defs[qn]
        td.param_kinds = ()
        # Bind `singleton` by default-argument so each lambda closes over
        # its own value instead of the loop variable's final value.
        td.type_factory = (lambda s=singleton: s)


_populate()
