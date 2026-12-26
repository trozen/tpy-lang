# Protocol System for TurboPython - Design Sketch

## Status

| Phase | Scope | Status |
|-------|-------|--------|
| **Phase 1** | Simple protocols (Sized), user-defined protocols, C++20 concept generation | Done |
| **Phase 2** | Protocol matching in sema for function params | Done |
| **Phase 3** | Generic protocols (`Sequence[T]`), type param substitution | Done |
| **Phase 4** | `NativeIterable[T]` marker protocol, `extends` declaration | Done |
| **Phase 5** | `Self` type in protocols, recursive substitution | Done |
| **Phase 6** | Compiler trait protocols (`MutableSequence`, `NativeRangeConstructible`, `Spannable`) | Done |
| **Phase 7** | User-defined protocols (moved to Phase 1) | Done |
| **Phase 8** | Python-compatible `Iterable[T]`/`Iterator[T]` with `__iter__`/`__next__` | Planned |
| **Phase 9** | Dynamic protocol dispatch (`@dynamic`, vtables, zero-allocation stack dispatch). See `DYNAMIC_PROTOCOL_DESIGN.md` | Partial (steps 1-5; return types pending) |

## Overview

Protocols enable structural subtyping (compile-time duck typing). A type matches a protocol if it has the required methods, without explicit inheritance. This is Python's `typing.Protocol` (PEP 544) and similar to Go interfaces.

## 1. User-facing syntax (Python-compatible)

```python
from typing import Protocol

class Sized(Protocol):
    def __len__(self) -> int32: ...

class Iterable(Protocol[T]):  # Generic protocol
    def __iter__(self) -> Iterator[T]: ...

class SupportsAdd(Protocol):
    def __add__(self, other: Self) -> Self: ...

# Usage in type annotations
def process(items: Sized) -> int32:
    return len(items)

def sum_all(items: Iterable[int32]) -> int32:
    total: int32 = 0
    for x in items:
        total += x
    return total
```

## 2. Module system definition (for builtins)

```python
# tpyc/modules/protocols.py

from tpyc.modules import BuiltinModule, ProtocolDef, MethodSig
from tpyc.typesys import INT32

module = BuiltinModule("typing")

# Simple protocol
module.protocol("Sized", methods=[
    MethodSig("__len__", params=[], returns=INT32),
])

# Generic protocol
module.protocol("Iterable", type_params=["T"], methods=[
    MethodSig("__iter__", params=[], returns=GenericRef("Iterator", "T")),
])

# Protocol with Self type
module.protocol("SupportsAdd", methods=[
    MethodSig("__add__", params=[ParamDef("other", Self)], returns=Self),
])
```

## 3. Type system additions

```python
# tpyc/typesys.py

@dataclass(frozen=True)
class NominalType(TpyType):
    """A user-defined type (record or protocol).

    During parsing, is_protocol defaults to False (unknown).
    After registration in sema, is_protocol is set correctly.
    """
    name: str
    type_args: tuple[TpyType | int, ...] = ()
    is_protocol: bool = False

    @property
    def is_record(self) -> bool:
        return not self.is_protocol

    def with_protocol_flag(self, is_protocol: bool) -> 'NominalType':
        """Return a copy with is_protocol set."""
        if self.is_protocol == is_protocol:
            return self
        return NominalType(self.name, self.type_args, is_protocol)
```

## 4. Semantic analysis

```python
# tpyc/sema.py - in type checking

def _check_type_compatible(self, arg_type: TpyType, param_type: TpyType) -> bool:
    # Direct match
    if arg_type == param_type:
        return True

    # Protocol matching (structural)
    if isinstance(param_type, NominalType) and param_type.is_protocol:
        return self.protocols.type_conforms_to_protocol(arg_type, param_type)

    # ... other rules
```

**Intersection protocols.** A non-generic protocol with no methods or fields of
its own and no C++ concept is the intersection of its parents: a type conforms
when it conforms to every parent, each decided by that parent's own rule. This
is what lets one type-parameter bound ask for two things --
`class ComparableValue(Comparable, ValueType, Protocol): ...` is "comparable
and a value type" -- since a marker parent (`ValueType`) and a rule-based one
(a tuple is `Comparable` when its elements are) are both honoured, where a
structural walk over the inherited methods would skip them. A protocol that
declares members of its own keeps the structural check over its own and its
inherited members.
Either way the protocol itself is checked at its declaration
(`subprotocol_conformance_issues`): its effective members and fields must meet
each parent's, at the arguments it names, by the member rule a class is held to.

**Marker protocols.** A member-less protocol with a C++ concept is a marker:
conformance is a compiler fact, not a method walk. `ValueType` admits the
types with value semantics (`is_value_type()`), plus records that declare it.
`ReferenceType` is its mirror: a type a function returns as a C++ reference to
the object itself -- the `returns_cpp_reference_shape` predicate, after
`readonly`, `Ref` and `Send` / `Sync` are stripped. Class instances that are
not value types, `list`, `dict`, `set`, `Array` and `bytearray` conform; value
types, tuples (even of class instances), `Optional` / unions, `Own[T]`,
protocol-typed values and callables do not, and a declared `extends` cannot
change that. That is the rule for a VALUE at a protocol-typed parameter; a
type argument `Own[X]` meets every bound -- these markers included -- as `X`
does, since a bound constrains the type the instantiation owns
(`ProtocolChecker.satisfies_bound`, the one bound predicate; the C++ concepts
test `::tpy::storage_t<T>`). An open `T` conforms when its bound does, for both markers;
`ReferenceType` also through a non-value class bound (`T: Node`: no subclass of
a class is a value type) and through a `U: T` chain ending at such a bound,
which `ValueType` does not follow. Each
has its intersection with `Comparable` -- `ComparableValue` and
`ComparableRef` -- for a function that returns one of its arguments' elements
by value or by reference. A composite bound that fails only on its marker
says so (*...: 'X' is not a value type*, *...: 'X' is not a reference type*);
when the overloads that refused a type asked for both halves -- `min` over
tuples holding a class instance, where the value and the reference overloads
both fail -- the note says it is neither: *Type 'tuple[Node, int]' does not
satisfy 'ValueType' required by 'min': 'tuple[Node, int]' is neither a value
type nor a reference type*.
In C++ the `ReferenceType` concept refuses only a value type, answering a
borrow slot (`val_or_ref<X>`) by its referent; sema has already decided the
bound.

## 5. Codegen (C++ concepts or templates)

### Option A: C++20 Concepts

```cpp
// Generated for Sized protocol
template<typename T>
concept Sized = requires(T& t) {
    { t.__len__() } -> std::convertible_to<int32_t>;
};

// Function using protocol
template<Sized T>
int32_t process(T& items) {
    return items.__len__();
}
```

### Option B: SFINAE (C++17 compatible)

```cpp
// Type trait for Sized
template<typename T, typename = void>
struct is_sized : std::false_type {};

template<typename T>
struct is_sized<T, std::void_t<decltype(std::declval<T>().__len__())>>
    : std::true_type {};

// Function using enable_if
template<typename T, std::enable_if_t<is_sized<T>::value, int> = 0>
int32_t process(const T& items) {
    return items.__len__();
}
```

### Chosen Implementation: Free Function Dispatch (C++20 Concepts)

The implementation uses **Option A (C++20 Concepts)** with a **free function dispatch** pattern to bridge Python's dunder methods with C++ standard library types:

```cpp
// In tpy/protocols.hpp - free functions for __len__

// Overloads for std types (which don't have __len__ method)
template<typename T>
int32_t __len__(const std::vector<T>& x) { return static_cast<int32_t>(x.size()); }

template<typename T, std::size_t N>
int32_t __len__(const std::array<T, N>& x) { return static_cast<int32_t>(x.size()); }

template<typename T>
int32_t __len__(std::span<const T> x) { return static_cast<int32_t>(x.size()); }

// Default template for user types with __len__() method
template<typename T>
    requires requires(const T& t) { { t.__len__() } -> std::convertible_to<int32_t>; }
int32_t __len__(const T& x) { return x.__len__(); }

// Sized concept uses the free function
template<typename T>
concept Sized = requires(const T& t) {
    { tpy::__len__(t) } -> std::convertible_to<int32_t>;
};
```

This approach:
- Keeps `std::vector` as-is (no wrapper types, no performance penalty)
- Enables both built-in types and user types to satisfy the same protocols
- Uses `tpy::__len__(x)` uniformly in generated code for `len(x)` calls
- Allows user-defined concepts to also use the free function dispatch

## 6. `len()` using protocols

```python
# tpyc/modules/builtins.py

from tpyc.typesys import NominalType

# Sized protocol type for len() parameter
SIZED = NominalType("Sized", is_protocol=True)

module.function("len", overloads=[
    MethodDef(
        params=[ParamDef("x", SIZED)],
        returns=INT32,
        cpp="tpy::__len__({0})",  # Uses the free function dispatch
    ),
])
```

The semantic analyzer checks if the argument type conforms to `Sized` by verifying it has a `__len__` method with the correct signature. The codegen simply uses the `tpy::__len__()` free function which has overloads for all standard container types.

## 7. Data structures summary

```python
@dataclass
class ProtocolInfo:
    """Protocol metadata in the TypeRegistry."""
    name: str
    methods: list[MethodSignature]
    type_params: list[str] = field(default_factory=list)
    parent_protocols: list[str] = field(default_factory=list)

@dataclass
class MethodSignature:
    name: str
    params: list[tuple[str, TpyType]]
    return_type: TpyType

@dataclass(frozen=True)
class NominalType(TpyType):
    """Unified type for records and protocols."""
    name: str
    type_args: tuple[TpyType | int, ...] = ()
    is_protocol: bool = False  # True for protocols, False for records
```

## 8. Built-in protocols

| Protocol | Methods | Used by | Status |
|----------|---------|---------|--------|
| `Sized` | `__len__` | `len()` | ✅ Working |
| `Sequence[T]` | `__len__`, `__getitem__` | indexing | ✅ Working |
| `MutableSequence[T]` | `__len__`, `__getitem__`, `__setitem__` | subscript assignment validation | ✅ Working |
| `NativeIterable[T]` | (marker) | `for` loops | ✅ Working |
| `NativeRangeConstructible[T]` | (marker) | range construction | ✅ Working |
| `Spannable[T]` | `__span__` | `for` loops, `Span[T]`/`ReadOnlySpan[T]` coercion | ✅ Working |
| `Iterable[T]` | `__iter__` | user-extensible iteration | Phase 8 |
| `Iterator[T]` | `__next__` | iteration | Phase 8 |
| `Hashable` | `__hash__` | `hash()`, dict keys | Working |
| `SupportsInt` | `__int__` | `int()` coercion | Planned |
| `SupportsIndex` | `__index__` | indexing | Planned |

## 9. Compiler Traits (Data-Driven Type Behavior)

A key goal is enabling types to be fully defined in source code, without hardcoded compiler references. Protocols provide the mechanism: types declare their capabilities, and the compiler queries these declarations instead of checking `isinstance(type, SomeType)`.

**Status**: Module-defined types use `ModuleType` with no hardcoded type classes in the compiler. The type's behavior (C++ codegen, methods, protocol conformance) is entirely driven by its module definition in `tpyc/modules/`.

### Built-in Trait Protocols

```python
from typing import Protocol

class HasLength(Protocol):
    """Types that support len()."""
    def __len__(self) -> int32: ...

class Iterable(Protocol[T]):
    """Types that can be iterated over."""
    def __iter__(self) -> Iterator[T]: ...

class ConstructibleFromRange(Protocol[T]):
    """Types that can be constructed from a range/iterator."""
    @classmethod
    def from_range(cls, items: Iterable[T]) -> Self: ...

class SubscriptableRead(Protocol[T]):
    """Types that support read-only indexing: x[i]."""
    def __getitem__(self, index: int32) -> T: ...

class SubscriptableMut(SubscriptableRead[T], Protocol[T]):
    """Types that support mutable indexing: x[i] = value."""
    def __setitem__(self, index: int32, value: T) -> None: ...
```

### How the Compiler Uses Traits

Instead of hardcoded type checks like:

```python
# OLD: hardcoded in compiler
if isinstance(arg_type, (ArrayType, ListType)):
    # generate len() call
```

The compiler queries the type's protocol conformance:

```python
# NEW: data-driven
if arg_type.conforms_to(HasLength):
    # generate len() call
```

### Type Declarations with Traits

Types declare their capabilities through two parallel mechanisms:

**1. Structural conformance** - types that have all required methods automatically conform:
```python
# ArrayList has __len__ and __getitem__, so it conforms to Sequence[T]
class ArrayList(Generic[T, N]):
    def __len__(self) -> int32: ...         # -> conforms to Sized
    def __getitem__(self, i: int32) -> T: ...  # + __len__ -> conforms to Sequence[T]
    def __setitem__(self, i: int32, v: T) -> None: ...
```

**2. Explicit extends** - for marker protocols with no methods:
```python
# In module system, types declare protocol conformance
module.type("list", ..., extends=["NativeIterable[T]", "Spannable[T]"])
module.register_type(STR, ..., extends=["NativeIterable[char]"])  # str is not Spannable
```

This design allows:
- **Protocols with methods** (Sized, Sequence) use structural conformance
- **Marker protocols** (NativeIterable) use explicit `extends` declaration
- Both mechanisms work together - a type can use both

### Coercion via Protocols

Implicit coercions are driven by protocol conformance:

```python
def takes_span(s: Span[int32]) -> None: ...

arr: Array[int32, 3] = [1, 2, 3]
takes_span(arr)  # OK: Array extends Spannable[int32]

lst: list[int32] = [1, 2, 3]
takes_span(lst)  # OK: list extends Spannable[int32]

s: str = "hello"
takes_span(s)  # ERROR: str does not extend Spannable
```

Generated C++:
```cpp
void takes_span(std::span<const int32_t> s);

// std::span accepts contiguous ranges implicitly
takes_span(arr);
takes_span(lst);
```

### Benefits

1. **Extensibility**: New container types work automatically if they implement the right protocols
2. **Maintainability**: No need to update compiler code for each new type
3. **Transparency**: Type capabilities are visible in source code
4. **User types**: Users can define types that integrate with builtins (`len()`, `for`, etc.)

### Trait Resolution at Compile Time

Protocol conformance is checked statically. The compiler:

1. Parses protocol definitions (from `typing` or user code)
2. For each type, collects its method signatures
3. When checking `conforms_to(Protocol)`, verifies all required methods exist with compatible signatures
4. Generates C++ code based on the protocol's codegen rules

No runtime vtables or dynamic dispatch—everything resolves to direct method calls.

## 10. Implementation phases

1. **Phase 1**: Simple protocols (Sized) - no generics, no Self ✅ **COMPLETE**
   - Built-in `Sized` protocol with `tpy::__len__` free function dispatch
   - User-defined protocols with `class Name(Protocol):` syntax
   - Protocol conformance checking in semantic analysis
   - C++20 concept generation for both built-in and user-defined protocols
   - Template function generation for protocol-typed parameters
2. **Phase 2**: Protocol matching in sema for function params ✅ **COMPLETE** (included in Phase 1)
3. **Phase 3**: Generic protocols (`Sequence[T]`) ✅ **COMPLETE**
   - Generic protocol definitions with type_params in ProtocolInfo
   - NominalType with type_args for instantiated generic protocols
   - Type parameter substitution in protocol conformance checking
   - Parameterized C++20 concept generation (e.g., `tpy::Sequence<int32_t>`)
   - Indexing support for protocol-typed variables
   - Validation: bare generic protocols (e.g., `Sequence` without type args) are compile errors
   - Type-parameter bounds (`class P[T: ValueType](Protocol)`) resolve as a record's
     (`TypeRegistrar._resolve_type_param_bounds`, protocol bounds only) and ride on
     each `TypeParamRef` of the protocol's members and parents. Every spelled type's
     arguments are checked against their generic's declared bounds by one walker
     (`TypeOperations.check_type_args`): types spelled while the analysis layer's
     declarations register queue their bound check, which the layer pass
     (`SemanticAnalyzer.check_declared_bounds`) drains before any body. A bound renders
     nothing: the concept's parameter stays `typename`
4. **Phase 4**: `NativeIterable[T]` protocol ✅ **COMPLETE**
   - `NativeIterable[T]` in `tpy` module for C++ range-based for loops
   - Marker protocol with `extends` declaration (no methods required)
   - Types declare conformance via `extends=["NativeIterable[T]"]` in module system
   - For-each loops work with protocol-typed parameters
   - C++20 concept `tpy::NativeIterable<ElemT>` using `std::ranges::begin/end`
   - **Note**: Python-compatible `Iterable[T]` and `Iterator[T]` deferred to Phase 8
5. **Phase 5**: `Self` type in protocols ✅ **COMPLETE**
   - `Self` type for protocol method signatures (parsed, substituted during conformance)
   - Recursive substitution for nested types like `Own[Self]`, `Ptr[Self]`
   - Validation: `Self` only allowed in protocol contexts
   - Regular (non-dunder) method calls on protocol-typed values
6. **Phase 6**: Compiler trait protocols ✅ **COMPLETE**
   - `Spannable[T]` handles `Span[T]` coercion -- types extending this protocol
     can be implicitly coerced to `Span[T]` and `Span[readonly[T]]`
   - `MutableSequence[T]` - types that support `__len__`, `__getitem__`, and `__setitem__`
     - Used by sema to validate subscript assignment (Span, str don't conform → read-only)
     - C++20 concept `tpy::MutableSequence<ElemT>`
   - `NativeRangeConstructible[T]` - types that can be constructed from a range
     - Unified `tpy::construct<Container>(arg)` dispatches via `if constexpr`:
     `from_range` (begin/end) for ranges, `collect` (__next__) for iterators; an
     overload takes a `std::array` handed over and moves each element once
     - Reserves capacity if container supports `reserve()` and range has known size
     - C++20 concept `tpy::NativeRangeConstructible<ElemT>`
     - list extends this protocol
7. ~~**Phase 7**: User-defined protocols~~ ✅ **COMPLETE** (moved to Phase 1)
8. **Phase 8**: Python-compatible `Iterable[T]` and `Iterator[T]` (future)
   - `Iterator[T]` with `__next__() -> T` + `raise StopIteration`
   - Compiler optimization: detect StopIteration pattern → efficient has_next codegen
   - `Iterable[T]` with `__iter__() -> Iterator[T]` for user-extensible iteration
   - Requires: either exceptions or `Optional[T]` type support
9. **Phase 9**: Dynamic protocol dispatch -- see `DYNAMIC_PROTOCOL_DESIGN.md`

## 11. Iteration Protocol Design

TurboPython has two iteration approaches, designed to balance Python compatibility with C++ performance.

### Design Rationale: Why Two Protocols?

**Problem**: Python's iteration model (`__iter__`/`__next__` with `StopIteration`) differs fundamentally from C++'s (`begin()`/`end()` iterators).

**Key insight**: For-loops don't actually need Python's `Iterator[T]` at the language level—C++ handles iteration automatically via `begin()`/`end()`. Manual iteration (`it = iter(x); val = next(it)`) is rare.

**Solution**: Two-tier approach:
1. `NativeIterable[T]` (now) - enables for-loops over protocol params with zero overhead
2. `Iterable[T]`/`Iterator[T]` (future) - Python-compatible, user-extensible

### Naming: Why NativeIterable, not Iterable?

We chose `NativeIterable[T]` instead of `Iterable[T]` because:

| Concern | Rationale |
|---------|-----------|
| **Reserves standard name** | `Iterable[T]` in `typing` should match Python semantics |
| **Sets expectations** | "Native" signals C++/compiler-level, not user-extensible |
| **Avoids confusion** | Users won't expect to implement `__iter__` on their types |
| **Optional divergence** | Like `int32` vs `int`, users opt into TurboPython-specific types |

### NativeIterable[T] (Current - Phase 4)

```python
from tpy import NativeIterable, int32

def sum_all(items: NativeIterable[int32]) -> int32:
    total: int32 = 0
    for x in items:
        total += x
    return total
```

**Characteristics**:
- Defined in `tpy` module (TurboPython-specific)
- **Marker protocol** - types declare conformance via `extends`, no methods required
- Uses C++ `begin()`/`end()` under the hood
- All built-in containers (list, Array, Span, str) conform via `extends`
- Users **cannot** create custom NativeIterable types (requires C++ begin/end)
- Zero overhead - compiles to C++ range-based for

**Module system declaration**:
```python
# Types declare conformance explicitly
module.type("list", ..., extends=["NativeIterable[T]"])
module.type("Array", ..., extends=["NativeIterable[T]"])
module.register_type(STR, ..., extends=["NativeIterable[char]"])
```

**Two conformance mechanisms work in parallel**:
1. **Explicit extends** - for marker protocols like `NativeIterable[T]` with no methods
2. **Structural** - for protocols with methods (like `Sequence[T]` with `__len__` + `__getitem__`)

### Iterable[T] + Iterator[T] (Future - Phase 8)

```python
from typing import Iterable, Iterator

class MyIterator(Iterator[int32]):
    def __next__(self) -> int32:
        if self.done:
            raise StopIteration
        return self.value

class MyContainer(Iterable[int32]):
    def __iter__(self) -> Iterator[int32]:
        return MyIterator(self.data)
```

**Characteristics**:
- Will be defined in `typing` module (Python-compatible)
- Uses Python's `__iter__`/`__next__` protocol
- Users **can** create custom iterable types
- Enables manual iteration: `it = iter(x); val = next(it)`

### Iterator Implementation Options (Phase 8)

Three approaches were considered for signaling iteration exhaustion:

| Option | Approach | Pros | Cons |
|--------|----------|------|------|
| **A** | `raise StopIteration` | Python-compatible | Requires exception support |
| **B** | `__next__() -> Optional[T]` | No exceptions needed | Different signature than Python |
| **C** | `has_next()` + `next()` | Works now, simple | Not Python-compatible, may need rework |

**Chosen approach**: Option A with compiler optimization.

Users write standard Python:
```python
def __next__(self) -> int32:
    if self.done:
        raise StopIteration
    return self.value
```

Compiler detects the `raise StopIteration` pattern and generates efficient C++:
```cpp
struct MyIterator {
    bool __has_next__() const { return !done; }
    int32_t __next__() { return value; }  // Only called when has_next
};

// for loop compiles to:
for (auto it = container.__iter__(); it.__has_next__(); ) {
    auto x = it.__next__();
    // body
}
```

**Benefits**:
- Python-compatible user API
- Zero-overhead C++ (no actual exceptions thrown)
- Works with CPython without harness changes

### Why Phase 8 Is Blocked

Full `Iterator[T]` support requires one of:

1. **Exception support** (`try`/`except`) - for `raise StopIteration`
2. **`Optional[T]` type** - for exception-free `__next__() -> Optional[T]`

Both are currently marked "Open" in LANGUAGE_FEATURES.md.

### Summary

| Protocol | Module | User-extensible | For-loops | Manual iteration | Status |
|----------|--------|-----------------|-----------|------------------|--------|
| `NativeIterable[T]` | `tpy` | No | ✅ | No | ✅ Phase 4 |
| `Iterable[T]` | `typing` | Yes | ✅ | Yes | Phase 8 |
| `Iterator[T]` | `typing` | Yes | N/A | Yes | Phase 8 |

