# Native Interop -- Design Document

TurboPython can import existing C/C++ functions/types and export its own functions with C linkage. This enables embedding TPy code in C/C++ projects and calling external libraries without bindings or wrappers.

## Overview

Two decorators and module-level directives form the core of the system:

```python
from tpy.extern import native, export
```

- `@native` -- import a C/C++ entity (function, class, global) into TPy
- `@export(binding="C")` -- export a TPy function with C linkage
- `__tpy__ = {"mod": "native"}` -- mark a module as declaration-only (no generated code beyond its init)

## Progress

| Feature | Status |
|---------|--------|
| `@native` -- import C++ function | **Done** |
| `@native("ns::func")` -- qualified C++ name | **Done** |
| `@native(binding="C")` -- import C function | **Done** |
| `@native(binding="C")` -- import C struct | **Done** |
| `@native(cpp_return_type=T)` -- declare wider C++ return for narrowing cast | **Done** |
| `@native` class -- import C++ class (fields, stub methods) | **Done** |
| Every method of a `@native` class is a binding, decorated or not | **Done** |
| `@native(cpp_template="...")` -- bind a C++ template; `@cpp_template("...")` is its alias (respelling the stubs and dropping the alias: TODO.md "One binding decorator") | **Done** |
| `@native("factory", function=True)` on `__init__` -- factory-style constructor | **Done** |
| `@native("MyArena", indirecting=True)` -- attest heap indirection for cycle detection | **Done** |
| `@native("MyCursor", borrowing_view=True)` -- declare a value type's values borrow handles (lifetime-checked) | **Done** |
| `@native("MyRing", elements=True)` -- declare a class owns its type arguments' values as elements | **Done** |
| `@native(result={...})` / `@native(args={...})` (and on `@cpp_template`) -- the binding contract: what the result holds of each argument, what a method does with an argument | **Done** |
| `@native("put", args={"self": "writes"})` -- declare a native method replaces elements in place and moves none | **Done** |
| `@native("clock", transient=True)` / `@cpp_template("...", transient=True)` -- declare a binding that touches only its arguments, keeps only what `args=` calls "stored" or `result=` declares borrowed and runs only the Python code its signature shows | **Done** |
| `@native("wait", checks_signals=True)` / `@cpp_template("...", checks_signals=True)` -- declare a binding that is a Ctrl-C check point | **Done** |
| `native_field("cpp_name")` -- per-field C++ rename on `@native` classes | **Done** |
| `@native` enum -- import C++ `enum class` | **Done** |
| `native_member("cpp_name")` -- per-member C++ rename on `@native` enums | **Done** |
| `@export(binding="C")` -- export TPy function | **Done** |
| `native_global()` -- import C/C++ global variable | **Done** |
| `__tpy__` `"mod": "native"` | **Done** |
| `__tpy__` `"includes": ["header"]` | **Done** |
| `__tpy__` `"includes": [{"header": "header", "platform": "linux"}]` | **Done** |
| `__tpy__` `"links": ["lib"]` | **Done** |
| `__tpy__` `"links": [{"lib": "lib", "platform": "linux"}]` | **Done** |
| Cross-module native imports | **Done** |
| Package re-exports of native functions | **Done** |
| Include propagation from native modules | **Done** |
| Auto-prefix `@native` with `cpp_namespace` (bare or rename without `::`) | **Done** |
| Absolute opt-out via `@native("::name")` or `@native("ns::name")` | **Done** |
| Call-site `::` qualification for `@native` functions | **Done** |
| Duplicate symbol detection | **Done** |
| `@export(binding="C")` class -- export C struct | Planned |
| C header generation (`--emit-c-header`) | Planned |
| Callback function pointers | Open |
| Auto-bindgen from C headers | Open |
| Variadic C functions | Open |

---

## Importing: `@native`

Declares a C/C++ entity that exists elsewhere. The compiler uses it for type-checking and codegen but generates no code for the entity itself. The actual definition must be available via a `__tpy__` `"includes"` entry or the external build system.

### Functions

```python
from tpy.extern import native

# C++ function (default binding)
@native("physics::calculate_force")
def calc_force(mass: float, accel: float) -> float: ...

# C function
@native("SDL_Init", binding="C")
def sdl_init(flags: int32) -> int32: ...

# Bare @native -- uses Python name as C++ name
@native
def global_func(x: int32) -> int32: ...
```

Functions must have a `...` (stub) body. The optional string argument specifies the C/C++ symbol name. See [Rename resolution](#rename-resolution) below for how the string interacts with `cpp_namespace`.

### The calling contract

The compiler calls a binding exactly as it would call a TPy function with the same signature, and assumes it behaves as one. The C++ receives the form each parameter's declared type maps to ([Supported types](#supported-types)): a text literal at a `StrView` parameter arrives as a `std::string_view`. Meeting the contract is the binding author's responsibility. The C++ may take another type as long as no program can tell: a `const std::string_view&`, a template, a type a `std::string_view` converts to. C++ that takes `const char*` or `std::string&` does not fit a `StrView` or `str` parameter: take a `std::string_view` and build the string in C++.

Known exceptions:

- Outside a concrete overload set, a text literal at a binding's `str` parameter arrives as a character array, which a template or an overload set in the C++ can tell from a view (BUGS.md#generic-binding-set-no-literal-pin).
- A few arguments that are no literal arrive at a `StrView` or `StrView | None` parameter, owned or not, in another C++ type than the declared one; only C++ that deduces or overloads on the type can tell (BUGS.md#binding-strview-param-owned-str-local, BUGS.md#contains-union-needle-not-built).
- A number literal at a binding's fixed-width parameter (`int64`, `uint8`, `int64 | None`) arrives as a C++ `int`; only C++ that deduces or overloads on the type can tell (BUGS.md#binding-fixed-width-literal-arrives-int).
- In a plain function, a conditional of two `StrView("...")` literals at a `StrView` parameter arrives as a `const char*`, which picks a C++ `bool` overload over the view (BUGS.md#strview-literal-select-binding-bool-overload).
- **Freed memory:** in a generator or coroutine, a binding that keeps the view it receives can be left reading freed memory, with no diagnostic, when that view comes from a literal passed at another binding's `str` parameter (BUGS.md#generic-binding-set-no-literal-pin) or from a local or loop variable that holds a literal (BUGS.md#frame-literal-local-owned-string-dangles). In any function, so can a literal passed at a TPy function's `str | int32` parameter that returns a view of it (BUGS.md#union-str-literal-view-dangles), a literal bound by a walrus in the argument, `b.add((w := "text"))` (BUGS.md#str-walrus-copies-or-rejects), and `"text" if flag else None` passed at a `StrView | None` parameter, or at the `str | None` parameter of a TPy function that returns a view of it (BUGS.md#literal-or-none-select-owned-string-dangles). A literal passed directly at a `StrView` parameter is safe to keep.

The contract covers a structural protocol parameter (`def size(s: Sized)`) too: a `str` / `bytes` literal arrives there as its view, `std::string_view("xx")` / `::tpy::bytes_literal(...)`, at every spelling (call, method, operator, `in`, subscript, `del`), a `function=True` member's included.

### Classes

Import existing C++ classes or C structs. No struct definition is generated -- the compiler trusts the external type exists.

```python
# C++ class with methods
@native("b2::Vec2")
class Vec2:
    x: float
    y: float
    def length(self) -> float: ...
    def dot(self, other: Vec2) -> float: ...
    @staticmethod
    def zero() -> Own[Vec2]: ...        # factory: returns a fresh value (see below)
    @native("mag")                      # method rename
    def magnitude(self) -> float: ...

# C struct (aggregate initialization)
@native("SDL_Rect", binding="C")
class Rect:
    x: int32
    y: int32
    w: int32
    h: int32

# Opaque handle -- no fields
@native("SDL_Window")
class Window: ...
```

All methods on a `@native` class must be stubs (`...` body). Non-native methods on a native class are an error.

Every method of a `@native` class is a binding, decorated or not: an
undecorated method binds the C++ member of its own name, as a bare
`@native` does, and every spelling -- undecorated, `@native`,
`@native("name")`, `@native("fn", function=True)`, `@cpp_template(...)` --
behaves as the TPy method with the same signature would; only how the call
is spelled differs. The signature is the contract: a result lends from the
operands the signature lets it point into (a temporary argument is
warned), a parameter whose type lends writable storage (`Iterator[Cell]`,
`Span[Cell]`, a reference type) may be written through, an `Own[T]` over a
reference type is `T&&` (the caller copies a live argument and moves the
copy in), and the call runs code unless the method is `@pure` -- except
at two readers that still read the binding's spelling (TODO.md "one write
record per executed call"): a membership test through a `__contains__`
with a symbol name, `function=True` or a template keeps its narrowings
(an undecorated or bare `@native` one ends them), and a comparison
dunder (`__eq__`, `__lt__`, ...) spelled `function=True` or by a template
is folded away in a test decided by `and False`
(BUGS.md#template-operator-dunder-decided-test-folded). An explicit call
in such a test still runs, whatever its spelling, and so do an
undecorated or bare `@native` comparison dunder and every arithmetic
dunder (`if (p + 1) and False` calls a templated `__add__`).
Constructing the class (`C(...)`) binds its C++ constructor the same way;
a TPy subclass inheriting a native `__init__` constructs the class TPy
writes, whose inherited C++ constructors take the arguments as that
`__init__` declares them (`Text("x")` for `class Text(str)` renders
`Text(std::string_view("x"))`). What a binding may write through a parameter is read off its
signature, as for the TPy function with that signature: a reference-type
parameter is written unless it is spelled `readonly[...]` or the binding
is `@readonly` / `@pure` (what the C++ declaration happens to say does not
matter; spell `readonly[T]` for a parameter the binding does not modify).
The C++ target must honour that signature with every overload it offers:
the argument reaches C++ as the caller holds it, so a mutable argument at a
`readonly[...]` slot selects a non-const overload where the target has one.
A target whose non-const overload writes, or behaves differently from its
const sibling, breaks the binding's contract; bind the const overload
explicitly (`@cpp_template("f(static_cast<const T&>({0}))")`).
A value record -- a TPy one or a `@native` value class, by its declared
fields and bases -- is read through its fields (a `Span[int32]` field lends
writable storage) and a borrowing view through its type arguments. A
protocol parameter not spelled `readonly[...]` is answered per call by
the argument type's own members, as for the TPy twin -- at a `@readonly` /
`@pure` binding too, whose declaration covers only what the binding does
itself -- at the readers of the call's write record (the caller's
const-ness, a loop or comprehension variable, a closure's capture). The
borrowed-container warning, the loop-frame check and the argument-copy
warning still read the callee's declaration and mutation facts: a binding
writes every argument at a parameter not spelled `readonly[...]` unless it
is `@readonly` / `@pure` and has a symbol name, `function=True` or a
template, or is a bare `@native` free function or method. An
undecorated method's `@readonly` silences none of the three; its `@pure`
silences the loop-frame check (a `@pure` callee writes nothing there,
whatever its spelling) but not the borrowed-container or argument-copy
warning (BUGS.md#borrow-warning-binding-reads-signature; TODO.md "one
write record per executed call" moves them onto the record); a TPy function
writing a protocol parameter only through its protocol is answered the
same way, so the binding and its twin agree. At a generic protocol slot
(`Iterable[T]`) the members are still the argument type's own (a list's
`__iter__` reads). A `@dynamic` protocol, one inside an Optional, tuple
or union, a forwarded protocol parameter (also from a closure) and an
argument whose members do not resolve (a protocol, a type parameter or
`Any` arm of its declared union, a generator expression's frame) are
taken as written. An `Own[...]` parameter over a handle
still reaches what it views (`Own[Span[int32]]` writes the viewed list). A binding's C++ `const`
follows its signature, as a TPy function's does.
`super().m()` / `Base.m(self)` into a member binding is the qualified base
call (`this->Base::m()`), which bypasses a subclass's override of a C++
virtual; a free-function or template binding takes the base part as its
receiver, so a template that itself calls the member virtually still
reaches the override -- the compiler cannot see the C++ it expands to.
An operator dunder is reached by its operator, so a rename
(`@native("add") def __add__`) is refused; bind it undecorated, with a bare
`@native`, or as a free function.
`x in b` is the call `b.__contains__(x)` for every spelling, with one
exception: a `__contains__` bound to a C++ lookup of its own -- a free
function or a member named other than the dunder -- taking a needle it
does not own (`Own[T]`) compares the needle as written (TODO.md
"Membership is the `__contains__` call"). A renamed member C++ picks
among a `@dispatch` set again -- a member or a free function -- is the
call, so its needle is pinned at the variant TPy picked, as
`b.__contains__(x)` pins it.

`@native(cpp_template="...")` binds a C++ template instead of a symbol (it
takes no name, `function=`, `binding=` or `cpp_return_type=`);
`@cpp_template("...")` is an alias of it.

**Return convention -- `-> V` vs `-> Own[V]` (reference-type returns).** For a reference-type `V` (a class / container), the TPy return annotation declares the C++ return convention, and the compiler trusts it:

- `-> V` means the C++ method returns `V&` (a reference into the receiver or other stable storage). A call result bound to a local *aliases* that storage -- `p = obj.get()` binds `V*`/`V&`, and mutations through `p` reach the original (matching `dict.setdefault`, container `__getitem__`).
- `-> Own[V]` means the C++ method returns a fresh `V` by value (a factory / a moved-out value). The result is owned; binding it copies/moves, no aliasing.
- `-> readonly[V]` means the C++ method returns `const V&`. The result aliases that storage and cannot be written through.

This is the same contract user-defined methods follow, so there is no native special case. An operator method is no exception: its receiver is implicitly readonly (except in an undecorated `__rand__`, `__ror__`, `__rxor__`, `__rlshift__` or `__rrshift__`), its result is as declared (`Node operator+(...) const` is `def __add__(self, o: Node) -> Own[Node]`, `const Node& operator-() const` is `def __neg__(self) -> readonly[Node]`). The consequence is a hard requirement on the binding author: a method whose C++ returns by value (e.g. a `static Vec2 zero()` factory) **must** be declared `-> Own[V]`. Declaring it bare `-> V` makes codegen bind a reference to a destroyed temporary -- a dangling pointer (or, for a `@nocopy` `V`, a C++ build error). There is currently no compiler check that a bare `-> V` native method actually returns `V&`; it is the author's contract to honor. Free `@native` *functions* follow the same contract: `@native def make() -> Node` renders `Node& x = ::make();`, so a C++ function returning `Node` by value fails the C++ build (*cannot bind non-const lvalue reference*) until the stub says `-> Own[Node]` -- never a silent copy.

**Construction:**
- C++ classes: constructor call syntax -- `Vec2(1.0, 2.0)` -> `b2::Vec2(1.0, 2.0)`
- C structs (`binding="C"`): aggregate init -- `Rect(0, 0, 800, 600)` -> `SDL_Rect{0, 0, 800, 600}`

The class-level `@native(name)` is enough for both `MyClass(args)` (call form) and `e = MyClass(args)` (assignment form) -- both lower to `name(args)` directly. Annotating `__init__` with its own `@native` is only required when the constructor maps to a **different** C++ symbol than the class type itself (a factory function); see below.

**Factory-style constructors (`@native("factory", function=True)` on `__init__`).** When the Python class type doesn't have a directly-callable C++ constructor and instances are produced by a free-function factory, declare each constructor stub with its own `@native(..., function=True)`. The `function=True` flag tells codegen to emit a free-function call (`factory(args)`) instead of treating the name as a class type:

```python
# a size argument has no matching buffer constructor, so it names a factory
@native("::tpy::Bytes")
class bytes:
    @native("tpy::bytes_from_size", function=True)
    def __init__(self, n: int32) -> None: ...

    @native("tpy::bytes_from_int_iterable", function=True)
    def __init__(self, x: Iterable[int32]) -> None: ...
```

Generated code: `bytes(10)` -> `tpy::bytes_from_size(10)`. Multiple `__init__` overloads each pick their own factory. Reach for this when the class's natural C++ constructor doesn't exist or doesn't match Python's call shape; otherwise the bare class-level `@native` is sufficient.

**Per-field rename (`native_field`).** When the external C/C++ field name differs from the Python name (e.g. C struct `sin_family`/`sin_port` conventions, or C++ `m_x` member-prefix conventions), use `native_field("cpp_name")` in the field's default-value slot:

```python
from tpy.extern import native, native_field

# C++ class: friendlier Python names over m_-prefixed C++ members
@native
class Vec2:
    x: int32 = native_field("m_x")
    y: int32 = native_field("m_y")

# C struct binding (e.g. under lib/tpy/_bindings/): expose POSIX field names
# under idiomatic Python names
@native("sockaddr_in", binding="C")
class SockAddrIn:
    family: uint16 = native_field("sin_family")
    port:   uint16 = native_field("sin_port")
```

Field reads and writes emit the renamed C/C++ member (`v.x` -> `v.m_x`, `a.port` -> `a.sin_port`). The rename is inherited: accessing the field through a TPy-level subclass of the `@native` class resolves it too (e.g. a user subclass of `OSError` reads `.errno` -> `error_number`); a subclass redeclaring the same field name shadows the rename and binds its own plain member (sema warns). Constructor calls are positional (aggregate init for C structs, constructor args for C++ classes) so the rename does not affect construction. `native_field` is rejected on non-`@native` classes and requires exactly one positional string literal argument. A module-qualified call (`import tpy.extern as ex` then `ex.native_field("m_x")`) is the same binding.

**Truth of a `@native` class.** `if h:`, `bool(h)` and every other truth test of a `@native` class run the `__bool__` (else `__len__`) its stub declares, called as the explicit `h.__bool__()` resolves it (its overload, its defaults, its declared result type, at the class's type arguments), under whatever C++ spelling it binds -- a rename (`@native("is_open") def __bool__(self) -> bool`), a `@cpp_template`, a `function=True` free function, a defaulted parameter filled from the stub, a C `int` result read as the declared `bool` -- and a class whose stub declares neither is true, whatever its C++ type offers (an `explicit operator bool`, an emptiness). The test is that explicit call, built and analyzed by sema and rendered as the call renders, so its refusals are the call's (a required argument, two tying overloads). That holds wherever the class is known: an Optional or a `Ptr` of it (a no-dunder pointee is tested non-null only, never dereferenced, so an opaque incomplete struct works), a union holding it, `map(bool, ..)` over its elements, an `Any` boxing it. Nothing is declared for the C++ type, so two bindings of one C++ type keep their own truth. Inside a generic, and over the elements `all` / `any` / `filter(None, ..)` test, the C++ type answers instead -- its `explicit operator bool`, else a `__bool__` member, else a free `__bool__` (its result converted), else a `__len__` member, else True -- which can differ from the stub silently (BUGS.md#native-truth-erased-in-generics).

**`@native` ValueType placeholders.** A slot declared before its first value (a name first assigned in both branches of an `if`, a generator frame local, a module global, ...) is built as `::MyHandle h{};`: value-initialized by the type's C++ default constructor (an aggregate's fields come out zero). The type must have one, and it may run where the program never constructs a value -- keep it cheap and free of observable side effects (no printing, no global state), the same contract a TPy-defined `ValueType`'s zero-argument `__init__` carries (LANGUAGE_FEATURES "Placeholders run the default constructor"). A module global's placeholder is a namespace-scope object, so that constructor runs during C++ static initialization, before `main` and before the module's other globals are bound -- it must not depend on them (BUGS.md#valuetype-global-default-ctor-static-init). Codegen emits `static_assert(std::is_default_constructible_v<::MyHandle>, "@native ValueType 'Handle' needs a default constructor: ...")` beside the type's `tpy::is_value_type` specialization, so a type without one fails the C++ build at that line rather than inside some later use. A generic `@native` `ValueType` is checked per instantiation by C++ itself.

### Global variables

```python
from typing import Final
from tpy.extern import native_global

# C++ global
score: int32 = native_global("engine::score")

# C global
frame_count: int32 = native_global("DG_FrameCount", binding="C")

# C global array (decays to pointer)
data: Ptr[int32] = native_global("shared_data", binding="C", array=True)

# Bare -- uses Python name as the global C++ symbol
# (native globals emit at :: regardless of the module's cpp_namespace,
# matching C ABI conventions for externally-linked variables)
tick: int32 = native_global()

# Read-only global
limit: Final[int32] = native_global("engine::limit")
```

Global imports must be at module level and require a type annotation. Generated C++:

```cpp
// C++ global
namespace engine { extern int32_t score; }

// C global
extern "C" int32_t DG_FrameCount;

// C global array
extern "C" int32_t shared_data[];

// Final: declared const
namespace engine { extern const int32_t limit; }
```

A `Final[T] = native_global(...)` is declared `extern const T`, so the C++ definition must be const too. A const namespace-scope variable has internal linkage unless declared `extern`, so the definition either has the `extern` declaration in scope (include the header that declares it) or carries `extern const` itself:

```cpp
namespace engine { extern const int32_t limit = 64; }
```

Bind a C global that changes at run time without `Final`: the const declaration lets the C++ compiler assume the object never changes.

References to imported globals emit the C/C++ name directly: `print(frame_count)` -> `std::cout << DG_FrameCount`.

### Enums

```python
__tpy__ = {"includes": ["native_types.hpp"]}
from enum import Enum, auto
from tpy.extern import native, native_member


@native("cfg::Mode")
class Mode(Enum):
    NONE_MODE = native_member("None")  # C++ side has `None` (Python keyword)
    AUTO = native_member("Auto")
    MANUAL = native_member("Manual")


@native("ns::E")
class E(Enum):
    A = auto()                          # C++ name = TPy name (`A`)
    B = auto()


@native("ns::Tag")
class Tag(Enum):
    Alpha = 100                         # explicit values are verified
    Beta = 200                          # against the C++ side via
    Gamma = 300                         # per-member static_assert
```

`@native` enums bind to an existing C++ `enum class`; no enum declaration is generated and no `operator<<` is emitted (avoids conflict with user-provided one). The module's `__tpy__` `"includes"` must make the C++ enum type visible.

**Two value-declaration modes.** The TPy-declared value is either *implicit* (via `auto()` or `native_member()`) -- in which case the C++ side is the source of truth and `e.value` reads `static_cast<underlying>(e)` directly -- or *explicit*, in which case codegen emits a per-member `static_assert` pinning the TPy-declared value to the C++ side. A mismatch fails at C++ compile time with a clear "does not match" message rather than silently miscompiling. Use explicit values when you want to document the binding's expected values in TPy source; use `auto()` when you don't want to mirror them.

**`native_member("cpp_name")` aliases the TPy-side member name** when the C++ enumerator is a Python keyword (`None`, `True`, `False`), a TPy keyword, or follows a different naming convention. Member access (`Mode.NONE_MODE`) emits the C++ enumerator (`::cfg::Mode::None`); reflection (`m.name`, `Mode["NONE_MODE"]`) keeps the TPy-side name. Only valid inside `@native` enum bodies; takes a single positional string literal.

**Iteration via reflection.** `match`, `e.name`, `e.value`, `Mode(v)`, and `Mode["MEMBER"]` all work across the binding boundary via `tpy::EnumUtil<E>` generated alongside each `@native` enum.

**Restrictions.**
- Only `@native` is allowed on enum classes; other decorators and any `@native` kwargs (`binding=`, `function=`, `cpp_return_type=`) are rejected.
- `auto()` is idiomatic; `native_member("cpp_name")` is also implicit. Explicit integer values are accepted and are verified against the C++ side via a per-member `static_assert` in the generated `.cpp`. Mixing `auto()`/`native_member()` with explicit integers in the same body is rejected.
- Methods in a `@native` enum body are rejected, as bodied methods on a `@native` class are: a `@native` type is declaration-only. Use a module-level function taking the enum.
- Nested `@native` enums (inside a class body) are not supported. Declare them at module top level using the fully-qualified C++ name (e.g. `@native("ns::Container::Kind") class Kind(Enum): ...`) -- the qname encodes the C++ nesting, so TPy structure does not need to mirror C++ structure.
- `IntEnum` with an explicit mixin (`class E(int8, Enum):`) selects the underlying integer type; it must match the C++ side's underlying type.
- Multiple TPy modules binding to the same C++ enum produce duplicate `EnumUtil<E>` definitions at link time (same constraint as duplicate `@native` records). Declare each binding in one TPy module and import from there.

### Generic classes

```python
@native("std::vector")
class StdVector(Generic[T]):
    def push_back(self, val: T) -> None: ...
    def size(self) -> int32: ...
```

### Declaring heap indirection: `indirecting=True`

Cycle detection in recursive type aliases (`type Tree = Lit | Box[Tree]`) needs to know whether a wrapper type contains its element by value (would form an infinite-size cycle) or via pointer indirection (breaks the cycle). For TPy records the compiler infers this structurally by walking the record's fields -- a `_ptr: Ptr[T]` field is recognized as indirecting without any annotation. For `@native` records whose internal storage is opaque to TPy (no fields declared, or fields that hide the indirection in a C++ template), declare the kwarg:

```python
@native("my::Arena", indirecting=True)
class Arena[T]:  # C++ stores T behind a unique_ptr / arena handle
    ...
```

With this, `type Tree = Leaf | Arena[Tree]` compiles. Without it, the compiler treats `Arena[T]` as a by-value container and rejects the alias.

The same fact orders the header's class definitions: a class is defined after every class its layout stores inline, and an `indirecting=True` binding's arguments are not stored inline, so `items: Arena[Later]` adds no order. A binding over a heap container that omits the kwarg has its arguments ordered as if stored inline, which can move a class definition past one a body in another struct relies on (BUGS.md#deduced-return-member-body-uses-later-declaration).

Used in the stdlib by `list`/`dict`/`set` (see `lib/tpy/tpy/_builtins/_{list,dict,set}.py`). Don't reach for it on records whose TPy field declarations already expose a `Ptr`-typed (or other indirecting) field -- the structural walk handles those.

### Declaring a borrow handle: `borrowing_view=True`

A native VALUE type whose every value points into storage it does not own --
a string view, a span, a cursor or iterator over a container -- declares it:

```python
@native("my::Cursor", borrowing_view=True)
class Cursor(ValueType):
    @native("get")
    def get(self) -> int32: ...
```

The compiler then lifetime-checks the type's values wherever the stdlib views
(`StrView`, `BytesView`, `Span`, `SpanIter`, the dict views, which all
declare the same kwarg) are checked: returning or yielding one that borrows a
local or a temporary is an error (`Cannot return Cursor referencing a local or
temporary`), and a native method returning one is taken to borrow its
receiver. WHAT a value borrows is decided at the producing call (the method's
receiver, the view constructor's first argument), not by the declaration.
A USER view's own constructor is not yet recognized as borrowing its
arguments: `return Cursor(xs)` with `xs` a parameter is rejected as if it
borrowed a temporary. Return a view from a method (`buf.cursor()`) instead;
the constructor rule is tracked in TODO.md ("View constructors borrow their
arguments; a view root is durable by its emitted storage").

The kwarg describes a TYPE whose every value borrows. A handle that borrows
only for some producing calls must not declare it: the runtime iterator
`copy_iter()` returns borrows a source passed as an lvalue but moves in and
owns any temporary source -- a container, a view, a record or an iterator
(`copy_iter(make())`, `copy_iter(map(f, xs))`) -- so as a borrowing view it
would reject or warn about the owning form. That borrow depends on the
argument's value category and belongs to the producing call -- the
callable-level borrow annotation below (`result=`), which
`copy_iter()` does not use yet (TODO.md, "Callable-level borrow annotation for
native stubs").

The obligation is the stub author's: an unannotated native value type is
treated as OWNING its data, so forgetting the kwarg on a handle type means its
values are copied and returned with no lifetime check at all. The kwarg is
rejected on a reference type (a class without the `ValueType` marker, which is
borrow-checked as a reference already) and on a function-level `@native`.

A TPy record that merely HOLDS a view field declares nothing and is not
checked (`BUGS.md#record-view-field-escapes-local-buffer`).

The fact also decides how a generic handle spells a `readonly[T]` type
argument: a `borrowing_view` template gets `const T` (a handle over readonly
elements is the const handle -- `Window[readonly[Node]]` renders
`my::Window<const Node>`, as the runtime's dict views specialize on it), while
every other native template keeps `T` (`Bag[readonly[Node]]` renders
`my::Bag<Node>`): a storage template owns its elements, and C++ containers
and allocators reject a const element type. The readonly-ness of a storage
template's element is enforced by sema alone.

### The C++ types of the built-in types

The library names the C++ type of every built-in type, with `@native` on its
class: `str`, `bytes`, `int`, `int8` to `uint64`, `float`, `float32` and `bool`.
(`char` has one, too, but nothing that uses a `char` compiles yet.)
The views of a `str` and of `bytes` have the names of `StrView` and `BytesView`.
This is the one place for the type of all that the compiler itself writes:
variables, parameters, results, conversions and constants of `int`. To use
another C++ type, change the name there:

```python
@native("my::Text")
class str(...): ...

@native("my::TextView", borrowing_view=True)
class StrView(...): ...
```

```cpp
::my::Text f(::my::TextView s) {
    ::my::Text t = ::my::Text(s);
```

The type has to be visible through `tpy.hpp`, which all generated code includes.
A module cannot bring a header for it: a call of a native function whose module
names one (`"includes"`) is refused for now.

The library's own code for a function names C++ types, too: `tpy::BigInt::abs`,
`std::string(::tpy::repr_of({0}))`, the ranges, `lib/tpy/math.py` and others,
some 40 lines. Another type has to work with them, or these lines change, too:

    grep -rnE "BigInt|std::string|tpy::Bytes" lib/tpy

Only the name is declared. The generated code uses the operations of today's
type, so another one has to have them, too. The C++ compiler reports what is
missing. It does **not** report these, which give wrong results:

- a `str` or `bytes` whose assignment from its view does not work where the view
  looks into the same object: `t = first_of(t, 9)` is one;
- an `int` whose `/` and `%` round otherwise than Python's `//` and `%`, or do not
  raise `ZeroDivisionError` themselves: the generated code does not look for a 0;
- a number of fixed size, a float or `bool` that is a class of its own (below).

No test holds the following lists to what the generated code does.

**The type of `str` or `bytes`** needs:

- a constructor without arguments, a copy and a move;
- conversions that need no word in the code: for `str` from `"x"` (`return "a"`),
  and from what the functions of the library return (`return s + "x"`):
  `::tpy::str_concat` a `std::string`, or a `::tpy::String` for a type that is
  derived from that, `::tpy::bytes_concat` a `::tpy::Bytes`;
- constructors that the code names, which may be explicit: from its view, and from
  `"x"sv` or a `::tpy::BytesView`, which `::tpy::bytes_literal` returns;
- an assignment from all of these and from itself, none of them ambiguous, also
  from a view that looks into the same object;
- comparisons with itself, with its view, with constants and with what the
  functions of the library return.

`s += "x"` makes the text longer in place only where its type is `std::string` or
`::tpy::String`, for bytes `::tpy::Bytes`. The functions of the library copy a text
of any other type each time, also of one that is derived from these.

**The type of `StrView` or `BytesView`** needs:

- a constructor without arguments, a copy and an assignment;
- conversions that need no word in the code: from the type it looks at, from
  `std::string_view` or `::tpy::BytesView`, from what the functions of the library
  return, and for `StrView` from `"x"`;
- comparisons with all of these.

**The type of `int`** needs:

- a constructor without arguments, also as `{}`, that makes a 0, and construction
  and assignment by copy and by move;
- a conversion from `::tpy::BigInt` that needs no word in the code: functions of
  the library return one, as `abs`;
- a constructor from every number type of fixed size, and
  `from_str("123")`, a static function, for a constant that no signed number of
  64 bits can be;
- `+`, `-`, `*` and the unary `-`. What they return becomes an `int` without a word
  in the code, and can itself do all that is listed here: `a + b * c` has no
  `int` in between;
- `/` and `%`, with the same result types, that round as Python's `//` and `%` and
  raise `ZeroDivisionError` themselves;
- `++`, `--` and `+=`, whose results are not used;
- all comparisons, also with a plain `0`;
- `to_fixed_check<T>()`, also of a const one, which raises `OverflowError`;
- `::tpy::truediv` and `::tpy::range_check_step_nonzero<T>` have to take it.

All of them have to be accepted by the functions that the library itself binds
for the type (`print`, `len`, `hash`, the methods), as their declarations say. Most
of those for a text or bytes take a `std::string_view` or a `::tpy::BytesView`: a
conversion to it that needs no word in the code does for these.

**A number of fixed size, `float`, `float32` or `bool`** may only be given another
name of the same C++ type (`using Real = double;`). Nothing checks this:
`std::numeric_limits<T>::infinity()` is 0 for a type it does not know.

A constant of `int` is written with the declared name, `::my::Int(5)`. Those of
`str` and `bytes` are always `"x"`, `"x"sv` and `::tpy::bytes_literal("x", 1)`.

### The binding contract: `result=` and `args=`

A binding behaves as the TPy function with the same signature: its C++
must have the signature TPy renders for that user-function twin (parameter
forms, `V&` for a bare reference-type result, `V` by value for `Own[V]`),
for `@native` and `@cpp_template` alike, and a C++ that does not is a
binding error, never a convention the compiler guesses around. What the
signature cannot say -- what the body does with its arguments -- is
declared on its own `@native` or `@cpp_template`, one schema for both,
keyed by parameter NAME (`"self"` for a method's receiver). These
declarations are information for the lifetime and copy checks only; they
do not change the C++ forms, with two exceptions: the per-call result
form of a declared "borrow" / "element", which TODO.md "One rule for a
result borrowed from a temporary" removes; and an argument at an
"adopts", which is written as `std::move(t)`, as a view or as it is
("Taking over a fresh argument" below):

| Keyword | Value | Says |
|---|---|---|
| `result=` | `"borrow"` | the result IS the argument (or lives inside its storage) |
| `result=` | `"element"` | the result is handed out by ITERATING the argument |
| `result=` | `"adopts"` | the result may take a FRESH argument over (on a method `self` only; below) |
| `result=` | `"none"` | the result holds nothing of the argument |
| `args=` | `"writes"` | (`self` only) the method replaces elements in place and moves none ("Declaring element storage") |
| `args=` | `"compared"` / `"stored"` | the method only compares the argument with what it holds, or holds it from then on ("Declaring element storage") |

Any other value, a key that is not a parameter, or a key written twice (a
dict literal would keep only its last value) is a declaration error. A stub
carries one binding decorator, `@native` or `@cpp_template`, so its contract
is written once (*Method 'g' cannot have both @native and @native*): a second
decorator would replace the first one's name, call form and contract.
When `result=` declares a `"borrow"` or an `"element"`, it names EVERY
parameter that can lend storage (a reference type, an open `T`, a view, a
`str` / `bytes`, a callable whose environment may hold references) --
`"none"` where the result holds nothing of it -- so a binding never
declares only part of what its result borrows: *result= does not say what
the result holds of 'key' (str); add "key": "none" if nothing*. A
value-type parameter (`int32`, `bool`) is never required. `"none"` is read
only there (an unlisted argument is not borrowed); in a map declaring
neither -- only `"adopts"` -- it is refused (*result= gives 'b' "none" on
'f', which has no effect unless the map also declares a "borrow" or
"element"*), and such a map names only what it adopts.

### Declaring what a result borrows: `result=` "borrow" / "element"

A free binding whose C++ hands back one of its arguments says so by naming
the parameters its result may come from (read as a union -- the result is
one of them):

```python
from tpy.extern import native, cpp_template

@native(result={"a": "borrow", "b": "borrow"})
def pick(a: Node, b: Node) -> Node: ...      # C++: Node& pick(Node&, Node&)

@native(result={"items": "element"})
def first(items: Iterable[Node]) -> Node: ...  # C++: a reference to an element

@cpp_template("::lib::pick({0}, {1})", result={"a": "borrow", "b": "borrow"})
def pick2(a: Node, b: Node) -> Node: ...
```

`"borrow"` names parameters the result IS (or lives inside the storage of);
`"element"` names parameters the result is handed out by ITERATING. (These
values replaced the `borrows=` / `element_of=` keywords, which replaced a
separate decorator -- the facts belong to the binding they describe.
`@cpp_template` folds into `@native` the same way: it is an alias of
`@native(cpp_template=...)`; TODO.md, "One binding decorator".)

The call then behaves as the bodied twin `def pick(a, b): return a` does
wherever every named argument LENDS: `n = pick(x, y)` binds `Node& n =
pick(x, y);`, a write through `n` reaches the argument, and a readonly
argument gives a readonly result. The operands become mutable whenever the
result is, as a generic returning its parameter does (even `m = pick(a, b);
return m.v` takes `Node& a, Node& b`); declare them readonly to keep them
const. A `"borrow"` argument lends when its form
proves it outlives the call -- a name, a field or subscript of one, a call
that itself lends, a view a call hands back (`d.values()`); a temporary
(`pick(x, Node())`) or a method read off a temporary does not, and a
conditional operand is refused
(`BUGS.md#borrow-call-walrus-conditional-operand-rejects`). An `"element"` argument lends only when it is
a CONTAINER (a list, a dict's values, a `Span`): an iterator never lends --
its step is valid only until the next one, a generator may rebind the object
it yielded -- and neither does a class whose `__iter__` builds an iterator.

Where an argument does not lend, the result is a fresh value: read in place
(`pick(x, Node()).v`, an argument) it copies nothing -- except where the
C++ hands back a copy (an `"element"` parameter declared `Iterable`,
given an iterator or a generator: the callee walks it with an iterator of its
own, gone at the return). Passed to a parameter the callee writes, that copy
is what the callee writes, and it says so (`copies Node into argument 'p'
of 'f(...)'; use copy() to make this explicit`); a parameter only read takes
it silently. A binding, an
owning slot or a generator / coroutine frame that holds it copies, which
that sink reports -- `copies Node into local 'n'; use copy() to make this
explicit` at a local, `... into the frame of 'f(...)'` for a frame, the
field / `Own` slot's own words elsewhere (`copy(...)` makes the copy
explicit; a non-copyable type is an error). When every named argument is a
fresh owner nothing can see the copy, and nothing is said. Returning such a
value through a borrowing `-> Node` is the dangling-return error. A
value-type result (`int`, `str`, a tuple) is a value at every call (the
lifetime analysis still reads a declared origin of one used in place:
"One declaration has two readers" below). An
owned element slot -- a tuple / list / set / dict literal element, a list /
set comprehension element, a dict-comprehension value, an item store, an
empty container's first store / `append` / `add` (its element type is the
owned payload, never a reference) --
holds a COPY of a reference-type result (a class or a `list` / `dict` /
`set` / `bytearray`) whatever its form, borrow included, when the slot's
type is the result's own, or an `Optional` of it at a literal element
(`[pick(x, y) for _ in r]` -> `push_back(Node(::tpy::assert_lent(pick(x,
y))))`), warned where the copy is observable (`copies Node into owned
storage`, `... (tuple element 0)` for a tuple local). Not admitted yet: a
union element slot holding the result as one member, an `Optional`
comprehension element, an owned element in a generic body over an open
`T`, and a tuple local assigned more than once that holds an element of
its own (the copied element is refused in words,
`BUGS.md#ptr-tuple-literal-element-rejects`). Holding the alias needs a
name, `n = pick(x, y)` then `(n, 1)`.

Two refusals key on the declaration, so they hold for EVERY binding that
declares a `"borrow"` / `"element"`, not only the builtin `min` / `max` / `next`: an augmented
assignment whose target holds the call (`pick(x, y).v += 1`) is refused --
the render would run the call twice -- and where the C++ hands back a copy,
a write through it in place is the lost-write error.

The C++ must match: a reference into a `"borrow"` argument (with a const
overload for const arguments), and for `"element"` a reference into a
container's element; for a source walked through `__next__`, a value when
the parameter is an `Iterable` (the builtin `min` / `max` helpers) and a
reference valid until the caller's next step when it is the caller's
`Iterator` (`next`), which only an in-place use reads. A call the compiler
binds as a borrow renders wrapped in `::tpy::assert_lent(...)`, so a
declared binding whose C++ returns by value stops the C++ build with "a call
the compiler bound as a borrow returns a value; return a reference, or
declare the stub's result Own[...]". A free function without the
declaration takes its signature's form too: a bare `-> V` is `V&`.

Without a declaration, a stub's result lends as its TPy twin's could
(`stub_result_lenders`, one rule for free functions, methods, static
methods, generics, `@native` and `@cpp_template`): a result that points --
a reference, a pointer, an Optional / union of references, a view, an
iterator -- may borrow the receiver and every argument whose type can hold
its referent (for a view, any argument with storage behind it: a reference
type, a view, a `Ptr`, a string or byte buffer), except an argument `args=`
places. A generic stub's declaration lends from every argument an open `T`
may be; each call reads its own instantiation. An argument can hold the
referent unless it cannot lend at all (a number, an `Own[...]` argument),
the result points at a value and the argument is a scalar nothing points
into, or the result points at a class object and nothing the argument
reaches is a reference type, an open `T` or a part that may hold a pointer
(an opaque native class, a view field) -- no class relation is asked, so
a method `find(self, k: Key) -> Node` lends from an unrelated `Key` too and
warns a temporary key; `args={"k": "compared"}` is the lever that says the
binding keeps nothing of it.

A bodyless METHOD stub declares the same way, `self` naming the receiver:

```python
@native
class Node:
    @native(result={"other": "borrow"})
    @readonly
    def pick(self, other: Node) -> Node: ...   # C++: Node& pick(Node&) const

@native("::Bag", elements=True)
class Bag[T](NativeIterable[T]):
    @native("first", result={"self": "element"})
    @readonly
    def first(self) -> T: ...                  # a reference to an element
```

The call takes the same borrow-or-value decision a free binding's call does,
the receiver lending as an argument would. The declaration REPLACES the
receiver borrow an undeclared native method infers from its signature, so a
method that names only `other` says its result does not borrow the
receiver: `ro.pick(x)` on a `readonly` receiver with a mutable `x` is a
mutable `Node&`. The builtin `dict.get(key, default)` is declared
`result={"default": "borrow", "self": "element", "key": "none"}`: over a reference-type value it
hands back the stored object or the default itself, as CPython does
(`m = d.get("a", fb)` binds `P& m`; a temporary default is read in place, and
a local holding it copies, warned). `self` is refused on a `@staticmethod` /
`@classmethod` (no receiver) and on a method taking `self: Own[Self]` (the
receiver is moved into the call); a borrow is refused on an operator
method (`__x__`) and a `@property`, which are reached through syntax of their
own that does not take the declaration yet. A native method WITHOUT a
`result=` infers that a result which may point borrows the receiver AND
every other operand that can lend -- the worst case, so a binding handing
back an argument is safe without a declaration: `t = p.pick(Node(1))` over
an undeclared `def pick(self, other: Node) -> Node` warns *Result borrows
from temporary argument 'other'*, and `r = p.pick(n); r.v = 5` writes `n`.
An operand its `args=` names ("compared" / "stored": the method only
compares it with what it holds, or holds it from then on) is not one the
result borrows, and neither is any operand when the result holds no
pointer (`set.__iand__`, `str.removeprefix(prefix)` and `bytearray.__iadd__`
say so). Requiring a declaration where the result could borrow several
sources (the ambiguity rule) is deferred (TODO.md, "Borrow-declaration elision and the ambiguity rule for
native stubs"). A declared result that is a value type HOLDING a class
instance (an Optional, union or tuple of one) is refused: the by-value C++
result would copy the instance. In a generic body, a call whose result is
an open `T` -- bare, or held in an Optional, union or tuple (`V | None`) --
is decided before instantiation as a copy: the C++ hands it back by value,
and a holder warns in the generic hedge (*may copy V | None into local 'm'
if not a value type*). A concrete class beside an open `T`
(`tuple[T, Box]`, `list[V] | None`) is refused as its concrete twin is:
that copy is certain whatever `T` turns out to be.

Each name must be a parameter of the binding whose argument can hold storage
the result borrows (a reference type, an open `T`, a view, a `str`, a callable
whose environment may hold references, a value holding a pointer such as a
`Ptr`, a `String` passed by reference); an unknown name, a scalar
parameter, or the declaration on a function with a body is an error. A view
result over a `String` is the borrow it is (`@native(result={"s":
"borrow"}) def view_of(s: String) -> StrView`: returning it over a
temporary is refused). `"borrow"` may also name an owned value the C++
passes by reference (`int` as `const BigInt&`) when the result is an owned
value too: `min(a: int, b: int) -> int` binds `std::min`, which hands back
one of its arguments. A view result over an `int`, and a value passed by
copy (`int32`), are refused: neither holds storage the result could
borrow. The
builtin `min` / `max` (`"borrow"` for two or three operands, over `int` as
over a reference type, `"element"` for one iterable), `round(number: int)`
(`result={"number": "borrow"}`, its template renders the argument) and
`next(it, default)` (`"default": "borrow"`, `"iterator": "element"`) are declared this
way. The declaration says what the result borrows, not that the borrow is
sound: as with every native signature, the stub author answers for the C++
actually returning one of the named arguments.

One declaration has two readers. Sema reads it for the binding FORM: a
declared borrow at a value-shaped result (`int`, `str`) is still a value, so
a local holding `min(a, b)` is a copy. The lifetime analysis (MIR) reads it
for storage IDENTITY: used in place, before any copy, the result IS the named
argument, so `set_and_read(r, min(r.n, b))`, where the callee writes `r`
while it reads `k`, warns as passing `r.n` itself would. For MIR a body-less
binding's result is FRESH unless its declaration says where it comes from:
a `result=` "borrow" / "element", a native method's inferred receiver borrow, or
a template that renders its one argument (`{0}` / `({0})`: `int(x)` renders
`x`), which is always its argument (at a method, `{0}` is the first
declared parameter, not `self`). The declaration is believed as written, for
`@native` and `@cpp_template` alike: `@native("std::min", result={"a": "borrow", "b": "borrow"})
def smin(a: str, b: str) -> str` is one of its arguments, and a declaration
that does not match its C++ is the declaration's defect (nothing checks it
yet: BUGS.md#undeclared-binding-reference-result-taken-fresh). A native
container method's result returned by value is fresh, as before: MIR reads
a method's origins only for a result returned by reference or as a view.
Only `dict.get(k, default)` declares an origin at such a result, exact at a
reference `V` only (at a `str` value the C++ builds a new `std::string`;
TODO.md "Make `dict.get(k, default)`'s declaration match its C++"). So `set_v(h, repr(p))` keeping a view of `repr`'s
temporary past its statement is a dangling-view warning, and
`@cpp_template("std::string({0})", transient=True) def duplicate(s: str) ->
str` is a fresh string. An undeclared binding whose C++ nevertheless returns
a reference into an argument breaks this contract, for sema and MIR alike
(no render check catches it yet:
BUGS.md#undeclared-binding-reference-result-taken-fresh).

#### Readonly results: spelled as on the TPy twin

A method stub's result access is its signature's, as for the TPy method with
the same signature: `@readonly def get(self) -> Node` is a const member
returning `Node&` (not tied to the receiver), and `@readonly` makes every
non-value parameter readonly (`const Node&`). An accessor whose result
follows its receiver -- the const C++ overload handing back const access --
spells `@auto_readonly`, as its twin does: `@auto_readonly def get(self, key:
readonly[K]) -> auto_readonly[V] | None` (`dict.get`), `@auto_readonly def
ptr(self) -> Ptr[auto_readonly[T]]` (`UninitStorage.ptr`). A binding whose C++
builds a new object returns `Own[X]` (`bytearray.strip()`).

#### Taking over a fresh argument: `result=` "adopts"

A lazy binding whose result keeps an argument (an iterator over it) may own
a TEMPORARY argument instead of borrowing it: its C++ has an rvalue overload
that moves the argument into the result. `"adopts"` names those parameters
on the `@native` / `@cpp_template` of a free function, and `"self"`, the
receiver, on that of a method:

```python
@cpp_template("::lib::walk({0})", result={"items": "adopts"})
def walk[T](items: Iterable[T]) -> Iterator[T]: ...
```

A fresh argument there (`walk(make())`) is passed as it is and the result
owns it: the call keeps nothing of its storage, so the caller holds no
temporary for it and nothing warns that it dies; the loans the argument
carries stay (`walk(reversed(xs))` still borrows `xs`, and `xs.append(1)`
while the result is alive warns). A named argument (`walk(xs)`) is lent as
the signature says, but for a variable of the type `str`, `bytes` or `int`
that has a value of its own and that nothing reads again: that is taken over,
too, unless a loop over numbers counts in that variable itself, as it still adds
to it. One that only looks at the value of another is lent: `v` in
`v = a; return v + "!"` with a parameter `a: str`. A class instance whose `__iter__` builds a separate
iterator is still bound to a local first, since the iterator may point into
it and the result could not move. The builtin `iter`, `enumerate`, `zip`,
`map`, `filter` and `reversed` declare it on their iterable parameters
(the function argument is not named: the map declares no borrow). A name
must be a parameter that can hold storage; a `@native` class refuses the
keyword.

On a method only `"self"` takes the value; another parameter is refused, and
so is `"self"` on a static, class or consuming method. The builtin `+` of `str` and `bytes` declares it:

```python
@native("tpy::str_concat", function=True, transient=True, result={"self": "adopts"})
def __add__(self, other: str) -> str: ...
```

The declaration is a permission: an argument is taken over only where the
binding's C++ has an rvalue overload that does so. For a result of the type
`str`, `bytes` or `int` it is also a promise: that is always a value of its own,
never a view of what the function was given or a reference to it, whether it
took that over or not. (An iterator that `zip(xs)` gives does point into the
list `xs`, which is only lent.) The C++ may take
the argument by reference or by value (`std::string a`, or a new
`std::string({0})` in the text of a template): whatever else in the call reads
the variable that is handed over is worked out before the call.
`str_concat` and `bytes_concat` have one, which makes the left text longer and
gives a value of its type. C++
picks an rvalue overload for a field of a temporary object too (`H().text`),
and the object's `__del__` would then see the field emptied. So the compiler
passes an rvalue only where nobody needs the value any more. Of a type that
cannot be modified (`str`, `bytes`, `int`) that is what a function with a body,
or a native one that adopts, has just made, or a variable with a value of its
own that is not read again, as `std::move(t)`. Besides, it is a value that is
worked out before the rest of the statement and kept until the call, as the left
sum in `(a + b) + (c + d)`: nothing else reads what it is kept in. So is a field
of an object without a name, as `H().text`, where nothing runs at the end of
that object. What a native function gives that adopts nothing
may be a view of what it was given, so it is passed as a view, as is anything
else that has no name in C++.

A parameter declared `int` may not say "adopts": registration refuses it, as an
`int` holds no storage that a result could point into. So an `int` value is
taken over only at a parameter that asks for a protocol, as
`x: readonly[Representable]`. A number of a fixed size, a float or a `bool` has
nothing to take over and is passed there as to any other binding.

Declare it only where the result holds nothing of a receiver it does not take
over: a result that still points into its receiver (a view or an iterator over
it) borrows it.

### Declaring element storage: `elements=True` and `args={"self": "writes"}`

A native container -- a class whose values own the values of its type
arguments in storage of their own -- declares it on the class, and each
method that replaces elements without moving any declares that on the
method:

```python
from typing import Iterator
from tpy import int32, Own, NativeIterable, readonly, pure
from tpy.extern import native

@native("my::Ring", elements=True)
class Ring[T](NativeIterable[T]):
    @native("tpy::__iter__", function=True)
    @pure
    @readonly
    def __iter__(self) -> Iterator[T]: ...      # the element member: T

    @native("tpy::__getitem__", function=True)
    @pure
    @readonly
    def __getitem__(self, i: int32) -> T: ...   # a positional subscript yields the element

    @native("put", args={"self": "writes"})
    def put(self, i: int32, v: Own[T]) -> None: ...   # replaces an element in place

    @native("push")
    def push(self, v: Own[T]) -> None: ...      # undeclared: may move or free every element
```

`elements=True` says a borrow can point into the type's elements -- a loop
variable, a reference to a record element -- so the borrow analysis models
them as storage of their own, apart from the container's structure.
`args={"self": "writes"}` says the method writes elements in place and moves
none, so iterators and references to the other elements stay valid (the
element it overwrites is replaced under any reference to it): sema does not warn
when it is called on a container being iterated, where `push` above warns
(`Mutation of 'r' while iterating over it ('push' invalidates the
iterator)`). A mutating method (neither `@readonly` nor `@pure`) that
declares nothing may replace elements and also move or free every one of
them; that is what an undeclared method means, so there is no value for a
structure write -- `"writes"` is the only effect `self` takes. The declaration is trusted
on a method of any `@native` class, whether or not the class declares
`elements=True`: a container whose element is no type parameter (a
`Bag(NativeIterable[int32])`) cannot declare its elements, and this is its
only way to say a write keeps iterators valid. Each use is an audit of the
binding: the stdlib declares
`elements=True` on `list`, `dict`, `set` and `Array`, and
`args={"self": "writes"}` on `dict.__setitem__` and `list`'s integer-index
`__setitem__` (its slice overloads stay undeclared).

**`args=` "stored" / "compared".** A method names, among its arguments,
those it holds from then on (`"stored"`: `append`, `add`, `__setitem__`,
`update`, `setdefault`, ...) or only compares with what it holds or hands
back (`"compared"`: `get`, `pop`'s key and default, `discard`,
`__contains__`, ...); one method never declares both. A "stored" argument
is kept also where the binding is `transient` or `@pure` ("Declaring a
transient binding"); a method called through its operator (`b + x` for
`__add__`) does not get that check yet
(BUGS.md#operator-stored-operand-temporary-dangles). Where the argument's
type is one of the container's type parameters (its element, key or value)
or a container of them, the declaration also decides literals: a container
literal whose numbers are not decided yet (`xs = [1, 2]`) is widened by a stored value and requires a compared one to fit; a method
declaring neither decides its numbers first. The widening reads the builtin
`list`, `dict` and `set` stubs; a `"compared"` argument also warns when its
key narrows into the element type (*lookup key narrows from int64 to
int32*), which the `Span` / `Array` `__contains__` stubs declare too. On a `__contains__`,
`"compared"` also says that a number needle is compared with the elements by
value, so `in` follows the comparison rule (docs/LANGUAGE_FEATURES.md
"Comparison"): a needle of a wider type enters as it is, and one no type
compares exactly with the elements is refused.

**`element_access=True` / `element_access=<twin>` (`@native` and
`@cpp_template`).** Declared per variant on a `__getitem__`, `__setitem__` or
`__delitem__` binding, it says the variant performs the container's own
operation on the slot the key names -- a read, an assignment or insertion, a
removal -- including the key's hash / equality and the documented
`IndexError` / `KeyError`, and nothing else (no callback, no signal
checkpoint, no value check). Three states:

- absent (or `False`): the variant is an ordinary call;
- `True`: plain element access, never replaced (`dict`'s three dunders,
  `list.__delitem__`);
- a method name: plain element access whose named twin -- a `@cpp_template`
  method of the same class taking the variant's arguments and, for a read,
  returning its result (readonly aside) -- performs the same operation
  without the bounds check. The twin may replace the variant only where the
  index is proven in `0 <= i < len(self)` (`list` / `Array` / `Span` /
  `varargs` / `str` / `bytes` / ... name `unchecked_get`, and their integer
  `__setitem__` `unchecked_set`). A generic class's twin may spell its type
  parameters and `{cpp}`, resolved at the receiver as the variant's own
  binding is (`::ne::raw<{T}>({self}, {0})`).

  The twin is named by reference, not by a string, so editors resolve it
  (go-to-definition, rename; a typo is an undefined name):

  ```python
  @native("my::Ring")
  class Ring:
      @cpp_template("{self}.raw({0})")
      @readonly
      def unchecked_get(self, index: int32) -> Cell: ...

      @native("at", element_access=unchecked_get)
      def __getitem__(self, index: int32) -> Cell: ...
  ```

  The name is bound in the class body when the decorator runs only if the
  twin is defined ABOVE the variant; below it, CPython raises `NameError`
  (or binds a module-level name of that spelling), so the compiler rejects
  it: *element_access names 'unchecked_get', which is not defined above
  '__getitem__' in class 'Ring'*. A string (`element_access="unchecked_get"`)
  is rejected too (*expects method name or bool*).

Registration pairs each variant with its twin once and stores it on the
variant. A variant takes a twin of its own access -- a readonly variant a
`@readonly` (or `@pure`) twin, a mutable one a mutable twin -- whose result
is not more readonly than the variant's; an `@auto_readonly` twin gives each
half of an `@auto_readonly` getter its own. It also takes one only when
`len(x)` measures the class's `__len__` -- its own or the one it inherits --
the length the proof is about:
`len(x)` renders the runtime's `__len__` dispatch, which reaches a `__len__`
bound to that dispatch itself (`@native("tpy::__len__", function=True)`) or a
member spelled `__len__` (`@native("__len__")`, called by the runtime's
generic overload with its checks), and not a renamed binding
(`@native("size")`). A variant with no such twin -- a mutable `@auto_readonly`
half beside a `@readonly`-only twin, or a class whose `__len__` is renamed --
has none and keeps its checked binding at a proven index.

The keyword is open to any user binding, not only the stdlib; a method with a
TPy body cannot declare it (a binding has none). Like the rest of a binding,
the contract is trusted, not checked: a twin that reads outside the slot or
does more than the declared operation is undefined behavior the binding
introduced, so declaring a twin is an unsafe opt-in of the binding's author. Registration rejects it on
any other method, and a twin that is missing, not a `@cpp_template`, whose
parameters or result differ, or that a readonly variant names without
accepting a readonly receiver. Slice variants declare nothing. Every
subscript resolves as its dunder call and stamps the winner; the analyses
ask the winner's contract (`typesys.element_access(sub, kind)`, or
`element_access_getitem` for a question about the type): a contract read is
a storage place to the value-category, may-interrupt and augmented-hold
analyses and a container literal's own part, and the builtin family's
admission in code generation keys on it. Every subscript renders from its
winner: the variant's own binding (`::tpy::__getitem__(xs, i)`,
`::tpy::bytearray_setitem(b, i, v)`, `r.at(i)`), or, where the index is
proven in range, the twin's template (`xs[static_cast<std::size_t>(i)]`,
`::ne::raw<::ne::Cell>(r, j)` for the user binding above). A variant without
the contract renders its binding as the call it is, proven index or not --
a read, a store and an augmented store alike (`p[k] = 5` -> `p.put(k, 5)`).

**Members.** Which type arguments are elements is read off the stub, never
off the type's name:

- The ELEMENT is the type parameter the class's readonly `__iter__` yields
  (`-> Iterator[T]`). A consuming `__iter__` (not `@readonly`) does not count.
- A `__getitem__` returning the element is a positional subscript (`list`,
  `Array`, `Span`).
- A `__getitem__` returning ANOTHER type parameter declares the VALUE member
  and must be keyed by the element: `dict[K, V]` iterates `K` and declares
  `def __getitem__(self, key: readonly[K]) -> V`.
- Members are positions among the type parameters, so `dict[str, str]` has
  two members of one type.

A `borrowing_view=True` type declares the members it views the same way,
without `elements=True` (a view owns nothing): `dict_values[K, V]` yields
`V`, and `dict_items[K, V]`, whose `__iter__` yields `tuple[K, V]`, views
both members and binds no single-element cursor. `SpanIter`, whose
`__iter__` returns itself, declares none.

**Rejections.** At parse time: `args=` on a class or a free function;
`elements=` on a method or a free function; an `args=` effect other than
`"writes"` / `"compared"` / `"stored"`, `"writes"` on an argument other than
`self`, or `"compared"` and `"stored"` on one method; `args={"self":
"writes"}` beside `@readonly`, `@pure` or `@auto_readonly` (in any decorator
order), or on a `@staticmethod` or `@classmethod` (no receiver). When the class is registered, `elements=True` is
rejected when no readonly `__iter__` yields one of the class's own type
parameters, together with `borrowing_view=True`, when two readonly `__iter__`
overloads yield different parameters, when `__getitem__` overloads return
different parameters, when a positional `__getitem__` returns a parameter
other than the element, when a `__getitem__` is keyed by a parameter
`__iter__` does not yield, and when a `__getitem__` sits beside an
`__iter__` that yields a tuple of two members. A `borrowing_view=True`
class is not obliged to declare members: one whose declarations disagree
in any of these ways is accepted and simply declares none, so the analysis
does not model it.

**Current limit.** On a user `@native` type, an element read into a local
(`p = r[0]`), a scalar element's `return r[0]` and a subscript write
(`r[0] = v`) are rejected by C++ code generation before any analysis reads
the facts (THIR reject sites `decl.slot_type`, `subscript.recv_type`,
`setitem.family`; `BUGS.md#native-getitem-ptr-result-rejects`). Today the
declarations serve loops over the type, field reads through a subscript
(`r[0].x`), a record element's `return r[0]` and method calls. A subscript renders
through the C++ its `__getitem__` stub binds, as the explicit
`r.__getitem__(0)` call does: `@native("at")` gives `r.at(0)`, a
`@cpp_template` expands, and `@native("ns::fn", function=True)` gives
`ns::fn(r, 0)`.

### Declaring a transient binding: `transient=True`

A function or method binding whose C++ touches nothing but its arguments
declares it on the binding itself, `@native` or `@cpp_template`:

```python
@native("tpy::time_time", transient=True)
def time() -> float: ...
```

`transient=True` promises three things about the bound C++:

- **It touches only its arguments.** Its own operations read or write no
  TPy storage except its arguments, as their declared mutability allows.
  Process state (files, the environment, a clock) is not TPy storage.
- **It keeps nothing undeclared.** It keeps no reference into the caller's
  storage after return or raise, except through the arguments of a method
  that `args=` declares "stored" and what its result is declared to borrow.
  Copying text into the environment keeps nothing.
- **It runs only the Python code its signature shows**, as instantiated at
  the call: creating, copying, moving and destroying values of the types in
  it that it takes over, changes or returns (a readonly argument is only
  read); the methods its protocols name; and the functions it is passed.

It may raise builtin exceptions. A binding that calls any other method,
also one of a concrete class in its signature, takes a protocol that names
the method, or stays undeclared. Where the code is hidden (a `Callable`, a
`@dynamic` protocol), the call may change anything, as an undeclared one
may.

"stored" covers the argument it names, which is treated as if the binding
were not `transient`; every argument the C++ keeps is named:

```python
@cpp_template("({self}.push_back({0}), std::string({1}))",
              transient=True, args={"item": "stored"})
def put(self, item: StrView, label: StrView) -> str: ...
```

`b.put(name, fresh().text)` compiles, since `label` is only read;
`b.put(fresh().text, name)` is refused, since the view would outlive the
temporary. A free function that retains a reference independently of its
result has no way to say so (`args=` is for methods) and stays undeclared; a
constructor declares "stored" as any method does.

The promise says nothing about signal handlers, other threads, or input and
output; `checks_signals=True` is declared on its own.

`pure` implies it, though some `@pure` library stubs run methods their
signature does not show. It is published as a stub callee's `TRANSIENT`
contract for MIR's stub call contract, and sema's retention verdict reads it
as "keeps no copy of an argument `args=` does not call stored" (see "What a
binding keeps of its arguments" below). Each use is an audit of the binding.
The kwarg is a bool literal; it is rejected on a class-level `@native` (it
describes a call, not a type's values) and on a binding that carries a TPy
body. A binding that
reads or writes process state -- the file system, the environment, a file
descriptor, a clock (`os.mkdir`, `os.getcwd`, `time.monotonic`) -- takes
`transient=True`, never `@pure`: sema reads `@pure` as "writes nothing and
touches no process state".

### What a binding keeps of its arguments

A binding without a body has no code the compiler can read, so whether it
keeps an argument past the call -- which decides whether a VIEW of storage
the statement kills may be handed to it (below) and whether the argument is
a transient use -- is read off its SIGNATURE and the binding keywords above,
never off its name. Three channels:

- **The result.** What `result=` "borrow" / "element" declare (a declared borrow
  at a value-shaped instantiation is a fresh value); an `Iterator[T]` return
  keeps its reference arguments, except a fresh one at a parameter named
  `"adopts"`, which it owns (see "Taking over a fresh argument: `result=` "adopts""
  below); a reference or view result keeps the
  receiver of a method and the lendable arguments of a free binding; a
  borrowing view's constructor keeps its first argument; an owned result
  that may hold a pointer (`list(views) -> list[StrView]`) carries the
  pointers of the arguments whose values may hold one. `transient=True` and
  `pure` do not suppress this channel.
- **Copies.** A binding may write anything and keep a copy of every value
  it is handed (`@readonly` is no exemption: it may stash into a global),
  and a copy of a pointer is the pointer. So an argument is kept when its
  parameter's value -- or the elements, keys and values it hands over,
  `Own` peeled, a protocol by its type arguments -- may hold a pointer:
  `list[StrView].extend` keeps its argument's views, `list[Box].extend`
  keeps nothing of a `Box`. A `@native` record's declared fields do not
  describe its C++ storage, so a value of one counts as possibly holding a
  pointer -- unless it is declared `elements=True`, which says it owns its
  type arguments' values and holds only what they hold. `transient=True` and `pure`
  promise no copy of an argument unless `args=` says "stored".
  The channels add up: a binding whose result keeps a view argument
  (`result={"text": "borrow"}`) may keep a copy of it as well.
- **Addresses: never.** A binding never keeps the address of a plain
  reference parameter (or of any part or backing storage of it), nor the
  view behind a `str` / `bytes` parameter. One that does says so in the
  parameter's TYPE: `Ptr[T]`, `StrView`, `Span[T]`. A `@native` method
  declared `push(self, text: str)` whose C++ stores the `std::string_view`
  is a wrong binding; spelled `text: StrView`, `s.push(mk().name)` is
  refused because the view would outlive the temporary. (A keyword naming
  the kept parameters is a later extension: TODO.md, "`retains=`".)

A temporary's own storage at a kept parameter is refused too, as
`arg.lends_from_temporary`, by the same rule that refuses a `StrView` local
or container element bound to a temporary: `sink.stash(mk().text)` at
`stash(self, text: StrView)` would keep a view of a field of the dying
`mk()`. Refused alike: `StrView(mk().text)`, `mk().ch.text` behind a
getter, `make_str()`, `mk().text.strip()`, `mk().names[0]` and a
conditional with such an arm; accepted: a local, a parameter, `self.text`,
a global and a literal. A subscript key is the dunder call's argument, so
`sink[mk().text]` at `__getitem__(self, text: StrView)` is refused as
`sink.__getitem__(mk().text)` is.

Only a VIEW slot is refused. A kept `Ptr[T]` parameter keeps the address it
is handed, and a pointer to a field of a temporary compiles there with no
diagnostic: `s.stash_ptr(mk().ch.vsub)` at
`stash_ptr(self, p: Ptr[readonly[ValSub]])`, where `vsub` is a `ValueType`
field read through a getter, as `p: Ptr[readonly[ValSub]] = mk().ch.vsub`
does and as both did in their method spelling already
(BUGS.md#getter-off-temporary-kept-silently: lifetime is MIR's to warn, never
a refusal); so does a getter's borrow at a keeping argument
(`vs.extend(mk().vw)` for a getter returning `list[StrView]`). A view held
INSIDE a `ValueType` is not
followed through the value (BUGS.md#value-carried-view-of-temporary-kept).

A `*args` pack is the call's own storage and is never kept; its ELEMENTS
follow the copies channel at the element type: `total(*xs: int32)` keeps
nothing, and `keep(*xs: StrView)` given `StrView(mk().text)` is refused.

A generic binding's `T` instantiated at `str` is a `str` parameter, whose
view the binding never keeps -- but it may arrive in C++ as a
`std::string_view`, so a binding that keeps a `T` value must not keep it
when `T` is `str` (copy it into owned storage instead).

A binding declaring `-> T | None` over an open `T` returns
`::tpy::opt_val_or_ptr_t<T>` (`opt_val_or_cptr_t<T>` for a `readonly[T]`
payload or a const overload), the form a TPy function with that signature
returns: `std::optional<X>` holding a copy at a value `X`, `X*` at a
reference one, as `tpy::dict_get` does for `dict.get(k)`. A binding that
returns a bare `T*` fails the C++ build at a value instantiation; build the
value with `::tpy::to_val_or_ptr<::tpy::opt_val_or_ptr_t<T>>(x)` and the
empty one with `::tpy::none_of<::tpy::opt_val_or_ptr_t<T>>()`, the None a
TPy function's generic slot takes (an empty `std::optional` at the Optional
form, the null pointer at the pointer one).

### Declaring a check point: `checks_signals=True`

A binding whose C++ may raise a pending Ctrl-C -- it calls
`::tpy::check_signals()` or throws `KeyboardInterrupt` itself -- declares
it on the binding, `@native` or `@cpp_template`:

```python
@native("tpy::time_sleep", checks_signals=True)
def sleep(seconds: float) -> None: ...
```

The compiler reads it when it decides whether a cleanup body run under
C++ `noexcept` (`__del__`, `__move__`, `__hash__`, an abandoned frame's
cleanup) is inert: a call to a marked stub makes the body open a
`::tpy::DeferSignals` scope, so the check point defers instead of
terminating the process, while an unmarked stub over inert arguments
leaves the body scope-free. Every runtime function that calls
`check_signals()` on its success path must therefore be bound by a marked
stub; an unmarked one reached from an inert-looking `__del__` terminates on
a Ctrl-C. The `EINTR` check in `raise_mapped_os_error` makes every
errno-raising `os` stub a check point on that path; only the retry loops
(`read_fd`, `write_fd`, `waitpid`) are marked today
(`BUGS.md#eintr-check-point-in-inert-cleanup-body`). The kwarg is a bool literal,
rejected on a class-level `@native` and on a binding that carries a TPy
body, like `transient`.

### Narrowing C++ returns: `cpp_return_type=T`

`@native` declares an exact-match binding to a C++ symbol -- the TPy signature must match the C++ side. When the C++ side returns a wider type than the TPy declared return (e.g. `std::vector::capacity()` returns `size_t`, but the user wants an `int32` view), use `cpp_return_type=T` to tell codegen the underlying type:

```python
@native("std::vector")
class Vec[T]:
    @property
    @native("capacity", cpp_return_type=uint64)  # capacity() returns size_t
    def cap(self) -> int32: ...

# Codegen emits:  static_cast<int32_t>(v.capacity())
```

Without `cpp_return_type`, the implicit narrowing would trip `-Wconversion` / `-Wsign-conversion` at the use site. With it, codegen wraps the call in `static_cast<DECLARED_TPY_RETURN>(...)` so the conversion is explicit. Works on both methods and free functions. The annotated value is a TPy type name (e.g. `uint64`), imported as for an annotation; the cast target is always the declared TPy return type.

For more involved transformations (computed expressions, multi-step conversions), use `@cpp_template` instead -- it gives full control over the emitted call expression.

### Inline C++ templates: `@cpp_template`

`@cpp_template("...")` (from `tpy.extern`) replaces a call with an inline C++ expression. The template body substitutes placeholders:

- `{self}` -- the receiver (instance methods and property accessors; an error in a free function, a `@staticmethod`, a `@classmethod` and `__init__`)
- `{0}`, `{1}`, ... -- the runtime parameters in declaration order: the positional ones (defaulted ones included), then the `*args` pack, the keyword-only ones and the `**kwargs` object
- `{cpp}` -- the C++ spelling of the (substituted) return type
- `{T}` / type-param names -- substituted with the inferred type argument, as the function's template argument (`const C` at `T := readonly[C]`); a binding that constructs or stores a `T` spells `::tpy::storage_t<{T}>`

```python
@cpp_template("std::rotl<uint32_t>({0}, {1})")
def rotl32(x: uint32, n: int32) -> uint32: ...
```

To emit a **literal** C++ brace (aggregate-init, a lambda body, a scope, a GCC statement-expression), double it -- `{{` -> `{` and `}}` -> `}`, matching Python's `str.format` convention:

```python
# Emits: []() { return a + b; }()
@cpp_template("[]() {{ return {0} + {1}; }}()")
def lambda_sum(a: int32, b: int32) -> int32: ...
```

A lone unescaped brace, an empty `{}` and a `{N}` past the last parameter are refused at parse time.

**Every runtime parameter appears exactly once.** Each runtime-value placeholder (`{self}` and every `{N}` of the signature) is the argument expression pasted in, with no evaluate-once binding, so the template decides how often the argument runs. The compiler refuses a template that repeats one -- the argument would run twice, and a repeated side-effecting receiver makes `std::stable_sort({self}.begin(), {self}.end())` undefined (the two evaluations can view different containers) -- and one that leaves one out, which would never run it, where the TPy function with the same signature does. A template that needs only the selection a parameter makes (`filter(None, xs)`) spells the discard: `(static_cast<void>({0}), ::tpy::builtin_filter_truthy({1}))`. Type placeholders (`{cpp}`, `{T}`) are inert and may repeat freely. An empty (or all-blank) template is refused, in both spellings (*@cpp_template requires the template text*): it binds no C++ at all. When you need an evaluated argument more than once, bind a typed C++ helper with `@native` -- it evaluates each argument once by construction.

The rule counts placeholders, not evaluations: a placeholder under `?:`, `&&` / `||`, `sizeof`, `decltype` or inside a C++ comment is the template's own statement of when (or whether) the argument runs, and the compiler takes it as written.

---

## Exporting: `@export`

Compiles a TPy function and emits it with C linkage so it can be called from C/C++ code.

```python
from tpy.extern import export

# Export with C linkage
@export("app_init", binding="C")
def init() -> None:
    print("initialized")

# Bare -- uses Python name as C symbol
@export(binding="C")
def app_tick(dt: float) -> None:
    update_state(dt)
```

The function must have a body (not `...`). The optional string argument specifies the C symbol name. `binding="C"` is required.

Every type in the signature must be C-representable -- see "C-linkage signatures" under [Supported types](#supported-types). In particular `str`, `bytes`, containers and TPy classes are rejected; strings and buffers cross as `Ptr[readonly[uint8]]` and are converted explicitly.

Generated C++:

```cpp
extern "C" void app_init() {
    std::cout << "initialized" << "\n";
}
```

**Defaults seen from C++.** A parameter default that is a constant is the
C++ default argument of the generated declaration (`int32_t f(int32_t c = 3);`).
One computed at each call (`def a(d: Dur = Dur(20))`, see LANGUAGE_FEATURES.md
"Default parameter and field values") is not, nor is any default before it:
`int64_t a(Dur d);`. Every TPy call passes it; C++ code calling a generated
function or method directly passes it too. (An `extern "C"` export writes no
C++ default arguments at all.) A class whose constructor takes no argument
keeps its zero-argument C++ constructor, delegating with the defaults
(`K() : K(Dur(20)) {}`).

### Classes (planned)

Export a TPy class with C-compatible layout:

```python
@export(binding="C")
class GameState:
    score: int32
    level: int32

    def reset(self) -> None:
        self.score = int32(0)
        self.level = int32(1)
```

Would generate:

```cpp
extern "C" {
    struct GameState { int32_t score; int32_t level; };
    void GameState_reset(GameState* self);
}
```

### Ctrl-C in a host program (`--no-main`)

A standalone TPy program's generated `main()` (`tpy::run_main`, which also
turns an uncaught `SystemExit` into the exit status) sets process-wide
dispositions (`tpy::process_startup()`): the uncaught-exception terminate handler, SIGPIPE
ignored, and the SIGINT layer that turns Ctrl-C into `KeyboardInterrupt` (see
the "Ctrl-C (SIGINT) -> `KeyboardInterrupt`" entry under
[Error Handling](LANGUAGE_FEATURES.md#error-handling)). A `--no-main` build
(TPy code linked into a C/C++ host, or a CPython extension module) installs none
of them: the host owns its signals, and a `sys.exit()` reaches the host's
call of `__tpy_main` as a thrown `tpy::SystemExit` (`<tpy/system.hpp>`;
`tpy::exit_status(e)` reports it as a standalone program does and returns the
status).
Ctrl-C then does whatever the host's
disposition says, and `time.sleep` / `input()` / blocking sockets /
`subprocess` waits and pipes in TPy code are not interruptible. (`asyncio.run` still installs a SIGINT handler for the
duration of the run, whatever the host's disposition, and restores the
host's afterwards; BUGS.md#ext-asyncio-run-ignores-host-sigint-handler.)

A host that wants Ctrl-C delivered into TPy code opts in with one of two calls
from `<tpy/core.hpp>`:

```cpp
// Arm Ctrl-C delivery; the calling thread becomes the one that receives
// KeyboardInterrupt. Installs TPy's SIGINT handler unless the argument is
// false. Returns false on failure.
bool tpy::install_interrupt_handler(bool install_sigint_handler = true);

// For a host that keeps its own SIGINT handler (armed above with false): call
// this from that handler -- it is async-signal-safe -- to request delivery.
void tpy::request_interrupt() noexcept;
```

Arming is once per process: a repeated `install_interrupt_handler()` keeps the
first call's target thread. It can add TPy's SIGINT handler (a `true` call
after a `false` one installs it then, replacing the host's), but never removes
one: a `false` call after a `true` one leaves TPy's handler in place.

The interrupt then surfaces as a `tpy::KeyboardInterrupt` C++ exception (a
`std::exception`) thrown out of whichever TPy call was running on that thread,
at its next interruptible operation. Threads spawned through `tpy.thread` block
the asynchronous signals so the kernel delivers them to the target thread;
host-created threads should do the same if they may run while TPy code waits.

TPy code's `signal.signal` needs the layer armed this way: without it, and
under the arming an `asyncio.run` makes for its own duration, it raises
`ValueError`. Its handlers run on the target thread at the check points, and
their exceptions come out of the TPy call as C++ exceptions like the
`KeyboardInterrupt`. A host that keeps its own SIGINT handler keeps it under
`signal.signal(SIGINT, h)` too; its `tpy::request_interrupt()` then runs `h`.

A host context that must not throw (a C callback, a destructor) can call TPy
code inside a deferral scope from `<tpy/core.hpp>`:

```cpp
{
    tpy::DeferSignals defer;  // RAII; nests, not copyable or movable
    tpy_callback();           // no KeyboardInterrupt in here
}
```

While a scope is open on the target thread, check points do not raise,
`time.sleep` / `input()` / blocking sockets / `subprocess` waits and pipes run
to completion without waking for Ctrl-C, and an `asyncio.run` started inside handles no SIGINT. The Ctrl-C
stays pending and is raised at the first check point after the scope closes,
in whatever TPy call next reaches one. Generated code opens the same scope in
a body that runs under `noexcept` (`__del__`, `__move__`, `__hash__`, a
dropped generator's cleanup) unless the compiler proved the body cannot reach
a check point. A second Ctrl-C while the first is still pending
terminates the process, as it does outside a scope. Nothing raises a Ctrl-C
that is still pending when no further check point runs: a standalone program
exits normally with it unraised, and in a `--no-main` host it waits for the
next TPy call that reaches a check point (only the disarm that ends an
`asyncio.run`-armed layer clears it).

#### Compiling the layer out (`--no-signals`)

A host that wants none of this builds with `tpyc --no-signals`, which adds the
C++ define `TPY_NO_SIGNALS` to every compile. The generated code is the same;
the runtime changes under the define:

- `tpy::check_signals()`, called after every print, and
  `tpy::DeferSignals` are empty, so `print`, `sys.stdout` / file I/O and
  cleanup bodies carry no check and no thread-local access.
- `time.sleep` and `input()` are the plain calls, a socket wait polls the
  socket alone, `JoinHandle.join()` is a plain join, `subprocess.Popen.wait()`
  is a plain `waitpid` and its pipes read and write without a wait in front,
  and worker threads are spawned without touching the signal mask.
- Nothing installs a SIGINT handler: a generated `main()` leaves SIGINT at its
  inherited disposition (the terminate handler and `SIGPIPE` ignore stay), and
  `asyncio.run` in a host installs none for the run. No signal becomes a
  `KeyboardInterrupt`; `signal.raise_signal(SIGINT)` takes the process's
  disposition. A `KeyboardInterrupt` the program raises itself is unaffected.
- An `asyncio.run` whose tasks all wait with no timer and no I/O registered
  raises `RuntimeError` (`asyncio.run: no progress possible`) instead of
  blocking: without a SIGINT to wait for, nothing could ever wake it. Runs
  that handle no SIGINT for another reason (an inherited ignore, a run off
  the interrupt target thread) already behave this way.
- `tpy::install_interrupt_handler()` and `tpy::request_interrupt()` are not
  declared.

The define is an ABI switch for the runtime headers, so it goes on every
translation unit that includes them: the generated sources, the runtime's own
`.cpp` files and the host's. `tpyc -b` does that for its own build; a build
from `sources.cmake` applies `TPYC_COMPILE_DEFINITIONS` to the whole target
(`target_compile_definitions(myapp PRIVATE ${TPYC_COMPILE_DEFINITIONS})`).
A translation unit compiled with the define does not link against
`signal_impl.cpp` compiled without it (undefined `tpy_signals_compiled_out`):
that runtime could still be armed and raise `KeyboardInterrupt` through
cleanup bodies whose deferral scope was compiled empty. The option does not
apply to the REPL.

What stays in an opted-out build, next to the syscalls it sits beside: a
blocking socket operation still tries without waiting and then polls, and
`asyncio.run` still asks once whether to watch for SIGINT and is told no.

### Building from `sources.cmake`

`sources.cmake` sets `TPYC_COMPILE_OPTIONS` to `-ffp-contract=off`: without it
the C++ compiler may fuse `a * b + c`, and float results can differ from
CPython's. Templates and inline functions compile in the including file, so it
goes on every translation unit that includes the generated headers
(`target_compile_options(myapp PRIVATE ${TPYC_COMPILE_OPTIONS})`). Target
options land after `CMAKE_CXX_FLAGS`, so a `-ffp-contract=fast` there does not
win; a host that wants fusing leaves the line out. The bundled C libraries' own
CMake targets do not get it.

---

## Module settings (`__tpy__`)

A module's settings are one dict literal, `__tpy__`, after the docstring and
before the imports. The full schema and every rejection are in
`docs/LANGUAGE_FEATURES.md` ("Module Settings: `__tpy__`").

```python
"""Game type bindings."""
__tpy__ = {"mod": "native",
           "cpp_namespace": "game",
           "includes": ["<game/types.hpp>"],
           "links": ["SDL2"]}
```

### `"mod": "native"`

Marks a module as declaration-only. No `.hpp` is generated, and a `.cpp` only to hold its init (below). All `@native` entities are for type-checking only. Its `"includes"` are propagated to importing modules. Module-level statements are limited to imports, bare declarations (`name: T`) and `native_global(...)` bindings (plus a docstring or `pass`); any other statement is rejected, since no generated code would run it.

Importing a native module still runs the modules it imports, in its import order, once, as for any module: when one of them does work, the native module gets a generated .cpp holding only its init, an ordinary function in the `tpynative::<module>` namespace (never the binding's `cpp_namespace`), and each importer declares it and calls it from its own init. Like a regular module's init it is defined once per binary, so each binary or CPython extension module keeps its own run-once guard.

Each module that should be declaration-only must declare `"mod": "native"` itself -- it does not propagate from package `__init__.py` to child modules.

See [Rename resolution](#rename-resolution) below for how `@native` renames interact with `cpp_namespace`.

`@export` is not allowed in native modules (they are declaration-only).

### `"cpp_namespace": "ns"`

Overrides the C++ namespace for the module's generated code (default: `tpyapp::module_name`). Also drives the [rename resolution](#rename-resolution) rule for `@native` entities in the module.

### `"includes"`

Each entry adds an `#include` directive. Quoted paths use `#include "..."`, angle-bracket paths use `#include <...>`. An entry dict takes an optional platform filter, a `sys.platform` value: `"linux"`, `"darwin"` (macOS), `"win32"` (Windows) or `"freebsd"`. The filter names the BUILD TARGET, not the machine running tpyc: a filtered include is rendered under `#if defined(TPY_PLATFORM_<NAME>)` (`TPY_PLATFORM_LINUX`, `_DARWIN`, `_WIN32`, `_FREEBSD`). `runtime/cpp/include/tpy/target_platform.hpp` defines exactly one of them from the target compiler's predefined macros (none on Android or iOS, which also define `__linux__` / `__APPLE__`), and `sys.platform` reads the same macro, so a guard and `sys.platform` always agree.

```python
__tpy__ = {"includes": ["mylib/types.h",
                        "<SDL2/SDL.h>",
                        {"header": "<sys/time.h>", "platform": "linux"}]}
```

In native modules, includes propagate transitively into any consumer whose generated C++ reaches a type defined in this module -- whether named explicitly in the consumer's imports or surfaced only through field/method chains on imported types. Native-to-native chains follow the same rule: a hand-written native header that forward-declares a type from another native module does not need to be edited; the consumer header pulls in both. In regular modules, includes go into the module's own generated header.

### `"links"`

Each entry passes `-l<name>` to the linker. An entry dict takes an optional platform filter (the same `sys.platform` values as `"includes"`), or `"managed": True` to resolve a registered third-party library instead (`tpyc --<lib>=bundled|system|auto|none`). The filter names the BUILD TARGET: a build keeps the entry when its compiler targets that platform, and `sources.cmake` keeps it under an `if(CMAKE_SYSTEM_NAME STREQUAL ...)` condition, in declaration order; a repeated name links at its first entry the target admits, in both.

```python
__tpy__ = {"links": ["SDL2",
                     {"lib": "ws2_32", "platform": "win32"},
                     {"lib": "pthread", "platform": "linux"}]}
```

Links are collected from all modules in the dependency graph.

---

## Cross-module imports

Native entities imported in one module can be used in another via normal Python imports:

```python
# types.py (native module)
__tpy__ = {"mod": "native",
           "cpp_namespace": "game",
           "includes": ["<game/types.hpp>"]}

@native
class Player:
    name: str
    score: int32
```

```python
# main.py (regular module)
from types import Player

def greet(p: Player) -> None:
    print(p.name)
```

The compiler propagates `<game/types.hpp>` to `main.hpp` so the C++ type is available.

The other direction -- hand-written C++ (an `@native` companion `.cpp`, or an
external caller) that iterates a TPy generator -- must include the module's
`<mod>_inl.hpp` after its `<mod>.hpp`. A small generator's `__next__` is
defined only there, `inline`, so a TU that includes just the header compiles
but fails to link.

---

## Symbol naming

All decorators accept an optional string argument for the C/C++ symbol name:

```python
@native("SDL_Init", binding="C")      # Python: sdl_init, C: SDL_Init
def sdl_init(flags: int32) -> int32: ...

@export("Helper_Add", binding="C")     # Python: helper_add, C: Helper_Add
def helper_add(x: int32) -> int32:
    return x + int32(1)
```

### Rename resolution

The rename string interacts with the module's `"cpp_namespace"` setting (if any). The rule covers both the no-rename case (`@native`) and the explicit-rename case (`@native("name")`), and applies to module-level `@native` functions, records, and protocols. C-linkage (`binding="C"`) and `@builtin_type` records are exempt -- their symbol names are unchanged by this rule.

| Form | Interpretation | Emitted C++ (with `"cpp_namespace": "mylib"`) |
|------|----------------|-------------------------------------------|
| `@native` (no rename) | relative to `cpp_namespace` | `::mylib::PythonName` |
| `@native("foo")` (no `::` in string) | relative to `cpp_namespace` | `::mylib::foo` |
| `@native("a::b")` (contains `::`) | absolute -- `cpp_namespace` ignored | `::a::b` |
| `@native("::foo")` (leading `::`) | absolute to global scope | `::foo` |

**Rule of thumb:** any `::` in the rename string opts out of the namespace prefix. Use `@native("::libc_name")` to bind to libc or other global-scope symbols from inside a namespaced module (e.g. `@native("::socket")` in a module with `"cpp_namespace": "tpystd::_bindings::posix_socket"`).

```python
__tpy__ = {"cpp_namespace": "engine::core",
           "includes": ["<engine/core/types.hpp>"]}

from tpy.extern import native

@native                          # -> ::engine::core::Session
class Session: ...

@native                          # -> ::engine::core::init_scope
def init_scope() -> None: ...

@native("init_scope_v2")         # -> ::engine::core::init_scope_v2 (relative)
def init_scope2() -> None: ...

@native("other::Thing")          # -> ::other::Thing (absolute, contains ::)
class Thing: ...

@native("::global_helper")       # -> ::global_helper (absolute, leading ::)
def global_helper() -> None: ...
```

### Call-site qualification

All `@native` function calls (C++ linkage) emit their symbol absolute-qualified -- codegen prepends `::` at every call site. This prevents C++ unqualified lookup from binding to a namespace member, class method, or ADL hit before finding the intended external symbol. C-linkage `@native(binding="C")` and `@export(binding="C")` are exempt: their declarations are namespace-scoped `extern "C"`, so the prefix would force global-scope lookup and miss the declaration.

## Errors

| Condition | Error |
|-----------|-------|
| `@native` with real body | `must have '...' body` |
| `@export` with `...` body | `must have a body` |
| Two binding decorators (`@native`, `@cpp_template`, `@export`) on one function or method, in any pairing | `cannot have both @native and @export` (naming the two decorators) |
| Same native symbol declared twice | `duplicate extern symbol 'name'` |
| Non-stub method on `@native` class | `methods on @native class must be stubs` |
| `native_global()` inside a function | `can only be used at module level` |
| `native_global()` without type annotation | `requires a type annotation` |
| `@export` in a native module | `@export not allowed in a native module ("mod": "native")` |
| Non-C-representable type in a `binding="C"` signature | `is not representable in the C ABI` (plus a per-family remedy) |
| `*args` on a `binding="C"` function | `variadic parameters are not supported on a C-linkage function` |
| Non-C-representable type on a `binding="C"` `native_global` | `is not representable in the C ABI` |
| `@native("name")` on an operator dunder (`__add__`, `__eq__`, ...) | `cannot rename operator method '__add__': the operator calls it` |
| `@native(cpp_template=...)` with a name, `function=`, `binding=` or `cpp_return_type=` | `a template binds no symbol` |
| `@native(cpp_template=...)` on a class or enum | `only valid on a function or method stub` / `keyword arguments are not allowed on enum` |

## Supported types

Native functions can use any type with a direct C++ mapping:

| TPy type | C/C++ type |
|----------|-----------|
| `int8/16/32/64` | `int8_t/16/32/64_t` |
| `uint8/16/32/64` | `uint8_t/16/32/64_t` |
| `float` / `float64` | `double` |
| `float32` | `float` |
| `bool` | `bool` |
| `str` | `std::string` (param: `std::string_view`) |
| `StrView` | `std::string_view` |
| `None` (return) | `void` |
| `Ptr[T]` | `T*` |
| `Ptr[readonly[T]]` | `const T*` |
| `Span[T]` | `std::span<T>` |

**Fixed-width arguments from unbounded values:** converting a BigInt (or any
wider value) into a fixed-width native argument (`int64(x)`, `int32(x)`, ...)
panics uncatchably when out of range. Stdlib code calling `@native` functions
must range-check the value and raise the appropriate catchable exception
BEFORE the conversion -- the same validate-in-BigInt-first discipline used
for record field stores applies to native-call arguments (see the timestamp
guard in `lib/tpy/datetime.py::_from_epoch_us` for the pattern; the missing
guard there was a review-caught uncatchable-panic bug).

### C-linkage signatures

The table above is the C++-linkage surface. A `binding="C"` signature -- `@native(binding="C")`, `@export(binding="C")`, `native_global(..., binding="C")` -- is emitted verbatim into an `extern "C"` declaration, so it is restricted further: sema rejects any type a C caller cannot spell.

**Permitted:** fixed-width integers (`int8`..`uint64`), `float32`, `float`, `bool`, `char`, `Ptr[T]` for any `T` (including `Ptr[None]` -> `void*` and a pointer to a `@native(binding="C")` struct), `T | None` where `T` is a reference type (pointer repr -- `-> Widget | None` is the nullable-handle idiom and emits the same `Widget*` as `Ptr[Widget]`, at a parameter as at a return), `@native` enums (the bound C/C++ header owns the spelling), and `None` in return position (`void`). `readonly[...]` and `Own[...]` around any of these is permitted -- neither changes the C spelling of a value type.

**Rejected:** `int` (`BigInt`), `str` / `StrView` / `String`, `bytes` / `bytearray`, `list` / `Span` / `Array`, `tuple`, `T | None` over a value type (`int32 | None` is `std::optional`), unions (a variant, even where its alternatives are pointers), TPy classes, a plain (non-`@native`) enum (a C caller could pass a non-member integer; cross it as its underlying integer -- `.value` out, `Mode(v)` in, which checks membership), a `@native(binding="C")` struct passed **by value** (it emits `S&`, a C++ reference), `Own[S]` over a reference type (`S&&`), and `*args`.

The `array=True` form of `native_global` checks its **element** type instead -- `extern "C" <element> <name>[];` names the element rather than passing it, so a `@native(binding="C")` struct is permitted there (`pts: Ptr[Point] = native_global("g_pts", binding="C", array=True)` emits `extern "C" Point g_pts[];`) although the same struct by value in a signature is not.

Without the gate these emitted C++ types no C header can express (`const ::tpy::BigInt&`, `std::vector<int32_t>&`, `::SDL_Rect&`) or -- worse -- a signature that compiled and then silently misbehaved: a `str` param respells to `const char*` at the signature while the body still renders against `std::string_view`, so `s == "hello"` compared the incoming pointer against a literal's address and was always false.

**`@native(binding="C")` class fields and stub methods are deliberately not gated.** tpyc emits nothing for them -- they mirror a declaration the author's own C header owns -- so they stay under the ordinary `@native` "the author asserts the C side" contract. The gate covers only what tpyc itself writes into an `extern "C"` declaration.

#### Strings and buffers by hand

There is no marshaling layer, so the conversion is explicit and visible in the signature. A C string crosses as `Ptr[readonly[uint8]]`, converted through `tpy.unsafe`:

```python
from tpy import int32, Ptr, String, uint8, readonly
from tpy.extern import export, native
from tpy.unsafe import unsafe_cstr, unsafe_str_from_cstr

@export(binding="C")
def greet(name: Ptr[readonly[uint8]]) -> None:
    print(unsafe_str_from_cstr(name))    # const char* -> owned str

@native("puts", binding="C")
def puts(s: Ptr[readonly[uint8]]) -> int32: ...

def shout(msg: String) -> None:
    puts(unsafe_cstr(msg))               # String -> null-terminated const char*
```

`unsafe_cstr` takes `String` (owned), not `str`, because only the owned form carries the null terminator `std::string` guarantees; `unsafe_ptr`'s `str` overload points into view storage that has none. The returned pointer is valid only while the `String` lives, so bind the string to a name before the call rather than building it inline.

A byte buffer or a sequence takes the ordinary C shape, written out: `Ptr[readonly[uint8]]` / `Ptr[T]` plus an explicit length parameter. Generating that shape (and the return direction, which needs an ownership policy) is the deferred marshaling work tracked in `TODO.md`.

---

## Other decorators

These are orthogonal to the import/export system and remain unchanged:

| Decorator | Purpose |
|-----------|---------|
| `cpp_template("...")` | Inline C++ template expansion; takes `transient=True` and `checks_signals=True` like `@native` (see "Declaring a transient binding", "Declaring a check point") |
| `pure` (from `tpy`) | No non-local mutation, no I/O, nothing retained after return or raise except an argument `args=` calls "stored" and what the result is declared to borrow; implies `readonly`. Read by sema's borrow-argument check, mutation call edges, the with-exit and loop-hold write checks (`sema/loop_frames.py`) and `sema/receiver_calls.call_mutates_receiver`, and published as a stub callee's `PURE` contract for MIR's stub call contract, which admits it only at inert or owned-leaf arguments of builtin TypeDefs (a protocol or callable parameter bound to user code refuses: `@pure` was never audited for "runs no user code") |
| `native(..., args={"self": "writes"})` | Marks a native method as replacing elements in place and moving none, so it invalidates no iterator (see "Declaring element storage") |
| `value_ptr_coercion` | Type coercion annotation |
| `virtual_raise` | Class marker: its hand-written C++ `__raise__` dispatches (is not `throw *this`), so `raise X(args)` routes through it instead of the fresh-throw peephole. Not inherited. Used by `OSError`'s errno -> subclass mapping |

---

## Future ideas

### Calling an overloaded TPy function from C++

Known limitation today: hand-written C++ should not call an overloaded TPy
function. Each variant of a free overload set is emitted under a generated
name (`describe__Dog`, `area__Box__v0`, see `docs/OVERLOAD_DESIGN.md` "C++
names of variants") that follows the parameter types and declaration order,
and `@export` / `binding="C"` reject overloaded names. A stable entry point
would be an explicit, user-chosen C++ name per variant.

### C header generation

Generate a standalone C header from `@export(binding="C")` declarations:

```bash
tpyc --emit-c-header src/game.py -o game_api.h
```

### Auto-bindgen from C headers

Parse C headers and generate `@native` declarations automatically:

```bash
tpyc --bindgen /usr/include/SDL2/SDL.h -o sdl.py
```

### Callback function pointers

Pass TPy functions as C callbacks:

```python
@native("qsort", binding="C")
def qsort(base: Ptr[None], count: int32, size: int32,
           cmp: CCallback[[Ptr[readonly[None]], Ptr[readonly[None]]], int32]) -> None: ...
```

### Variadic C functions

Support for `printf`-style variadic calls (design TBD).

### String and buffer marshaling

Automatic conversion between TPy types and C types at the FFI boundary, in both the argument and the return direction (`str` <-> `const char*`, `bytes` / `list[T]` <-> `T*, size_t`).

Half of this once existed by accident and has been withdrawn: a `str` param on a `binding="C"` function respelled to `const char*` in the signature while the body kept rendering against `std::string_view`, which miscompiled string reads silently. A signature respell alone is therefore not the feature -- a real conversion has to run on both sides of the call. Those types are rejected outright today (see "C-linkage signatures"), and the designed replacement is a generated wrapper function rather than an entry prologue, since only a wrapper can change arity (`bytes` -> `(const uint8_t*, size_t)`) or marshal a return value. Tracked in `TODO.md`.
