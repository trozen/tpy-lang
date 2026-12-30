# Readonly and Const Design

## Status

| Phase | Scope | Status |
|-------|-------|--------|
| **Phase 1** | `@readonly` decorator (function/method level), implicit readonly dunders, parameter-rooted mutation enforcement, local alias tracking, C++ const generation | Done |
| **Phase 2** | `readonly[T]` type modifier, type-embedded enforcement, expression propagation, control-flow merging, dual const/non-const overloads | Done |
| **Phase 3** | `@auto_readonly` decorator: dual C++ overloads (non-const + const) for user-defined methods; const return type specified via explicit `auto_readonly[T]` annotation on element types | Done |
| **Future** | `@readonly` desugaring, protocol-level readonly contracts, automatic inference from method body, escape analysis for sound narrowing | Planned |

## Problem Statement

TurboPython needs a way to express and enforce immutability of references. This
enables:

1. **Narrowing safety** -- if a call is readonly, it is unlikely to invalidate
   Optional narrowing facts established before the call. (This is best-effort
   today -- see Known Limitations for soundness gaps.)

2. **C++ const correctness** -- readonly parameters and methods map to `const`
   in C++, enabling concept conformance (e.g., `Sized` requires
   `__len__() const`).

3. **API contracts** -- callers can see at a glance which parameters a function
   may mutate.

## Target Design: `readonly[T]` type modifier

`readonly[T]` is a type-level modifier that means "immutable reference to T."
It maps to `const T&` in C++. This follows C++ and Rust semantics: constness
is a property of the reference, not the object.

```python
from tpy import int32, readonly

class Point:
    x: int32
    y: int32

    def __init__(self, x: int32, y: int32):
        self.x = x
        self.y = y

# Per-parameter readonly annotation
def distance(a: readonly[Point], b: readonly[Point]) -> float:
    dx = a.x - b.x
    dy = a.y - b.y
    return (dx * dx + dy * dy) ** 0.5

# Mixed mutability: source is readonly, dest is mutable
def copy_into(src: readonly[Point], dest: Point) -> None:
    dest.x = src.x
    dest.y = src.y
```

### Core rules

| On a `readonly[T]` reference     | Allowed?                              |
|----------------------------------|---------------------------------------|
| Read fields                      | Yes                                   |
| Write fields                     | No                                    |
| Call readonly methods             | Yes                                   |
| Call non-readonly methods         | No                                    |
| Pass to `readonly[T]` param      | Yes                                   |
| Pass to mutable `T` param        | No                                    |
| Subscript read (`x[i]`)          | Yes (returns `readonly[Elem]`)        |
| Subscript write (`x[i] = v`)     | No                                    |
| Rebind the variable (`x = other`) | Yes (changes the reference, not the object) |
| Write through a `Ptr[T]` / `Span[T]` field (`x.p.n = 1`) | Yes (the pointee is not the object's storage) |
| Write through a `Ptr[readonly[T]]` / `Span[readonly[T]]` | No |

### Value types are unaffected

Value types (`int32`, `bool`, `float`, `str`, `char`, etc.) are always copies.
`readonly[int32]` is valid syntax but has no effect -- the parameter is a copy
regardless. This means you never need to annotate value-type parameters with
`readonly`.
The same holds for every copy that holds no reference: a value record
(`ValueType`), a value-repr `Optional` / union, a `Ptr` or `Span` handle.
`readonly` over one is dropped where `@readonly` makes a parameter readonly and
where a type is substituted (`typesys.make_readonly` / `canonical_readonly`); an
explicitly spelled `readonly[int32]` stays in the signature, and several checks
still refuse it where the bare type is accepted
(BUGS.md#explicit-value-readonly-refused). A handle's referent (`Ptr[readonly[T]]`) is not a
copy and keeps it, and a `readonly[...]` FIELD is a slot that cannot be reassigned -- a field
inferred from `self.x = x` in `__init__` takes the parameter as spelled, so a
`readonly[int32]` parameter makes a field that cannot be reassigned.

### `@readonly` decorator (shorthand)

`@readonly` on a function or method means "all non-value-type parameters are
treated as readonly." It enforces the same mutation restrictions as
`readonly[T]` on each parameter. `@pure` does the same: every parameter of a
`@pure` or `@readonly` callable is readonly, on a free function as on a
method -- fixed parameters, `*args` elements and `**kwargs` values -- decided
once from the declaration, never from the body (C++ `const P&`,
`varargs<const P>`). A body writing one is refused where it writes.

A readonly argument may be passed to every parameter readonly by
declaration, as to the spelled `readonly[P]` twin: a parameter of a
`@readonly` / `@pure` callable or one spelled `readonly[...]`, whatever its
type -- a class, a protocol, a type parameter, an Optional or other union,
a tuple, an `Array`, a `*args` pack (an element, or a readonly pack
forwarded with `*ps`) -- and whoever writes the callable's C++: a bodiless
`@readonly` `@native` / `@cpp_template` binding commits its C++ to const
operands as the TPy function with its signature does (its declaration is
the ABI contract, so `poke(b: Box)` binds `poke(const Box&)`). So
`@readonly def g(p: P): return f(p)` builds when `f` is `@readonly def
f(p: P)` or `def f(p: readonly[P])`. An isinstance-narrowed readonly name
keeps its readonly at the call and meets the same checks as the
un-narrowed name: passing a narrowed readonly `P` to a `Callable`
parameter needs a declared-readonly `P.__call__`, as the un-narrowed name
already did. A `@readonly` library binding's `Iterable[T]` parameter takes
a readonly container this way and hands its elements back readonly
(`iter(self.items)` in a `@readonly __iter__` builds, as do `enumerate`,
`zip`, `sum`, `sorted` and `str.join` over a readonly list; a write through
an element is refused). A readonly tuple at a tuple parameter whose
`Own[...]` element sits beside value or `readonly[...]` elements
(`tuple[int32, Own[P]]`, `tuple[readonly[P], Own[P]]`) takes a copy,
warned, as at a mutable parameter, and a readonly `tuple[P, Own[P]]`
forwarded to the same type moves whole; beside a borrowed reference
element not itself `readonly[...]` (a readonly `tuple[P, P]` at `tuple[P,
Own[P]]`) the conversion does not build yet, in either spelling
(BUGS.md#readonly-tuple-own-part-gpp). Keyword arguments and a
`**d` argument build the TypedDict alike at `**kw: Unpack[readonly[TD]]`
and at a `@readonly` callee's `**kw: Unpack[TD]`. A `**kw` forwarded with
`**kw` runs into the explicit `Unpack[readonly[TD]]` and stays refused into
a `@readonly` callee's `**kw`
(BUGS.md#readonly-arg-at-whole-readonly-callee-refused).

The signature is not changed. The argument check asks
`FunctionInfo.param_unwritten_by_declaration` and admits the argument as at
`readonly[P]` (overload ranking, copies and lending as for the twin).
Protocol conformance, `@dynamic` slot agreement, requirement admission,
protocol type-argument inference and the concept / virtual renders read
each parameter as declared (`declared_param` in `tpyc/typesys.py`: its core
type with its own `readonly[...]` peeled, and whether it is readonly by
declaration), so a `@readonly` member meets a `readonly[P]` requirement and
the reverse, and two `@dynamic` parents declaring one slot in the two
spellings agree. The special-method signature checks (the name of
`__getattr__` / `__setattr__` / `__delattr__`, the `__exit__` slots) and
the `@overload` stub-to-implementation check compare the core as well: an
`@overload` copy takes its stub's parameter as the stub declares it and its
body is checked against that, so a `readonly[P]` stub over a `P`
implementation is a `@readonly` stub's twin. A copy's signature, its
parameters' and receiver's readonly included, is its stub's alone: the
implementation's own readonly does not reach it. So an implementation
parameter readonly by declaration (`p: readonly[P]`, or `@readonly` on the
implementation, its `**kwargs` pack included) needs a readonly stub
parameter, in either spelling: a stub declaring it plain is refused
("declare it readonly on the stub too"), even when the body only reads it,
since checking the body against the implementation's own declaration is
not done (BUGS.md#overload-impl-readonly-unchecked). A stub parameter
readonly protects nothing in is exempt, judged at each stub's parameter
under the stub's bounds, part by part through a tuple, Optional or union:
a concrete value type, a `ValueType` annotation, or a `T` whose own bound
is `ValueType` itself. A bound reaching `ValueType` only through another
type parameter (`U: T`), a value class or a protocol inheriting
`ValueType` as the bound is no such declaration, since a reference type
may satisfy it, and is refused. The receiver is exempt too: it follows the stub. Readonly protects nothing over a callable, so a `Callable`
/ `Fn` parameter is never readonly by declaration, under `@readonly` or
spelled `readonly[Callable[...]]`: it is the plain callable parameter
(`const std::function<...>&`), and a call through a plain `Callable`
parameter reaches the caller's stateful callable (a `Callable | None` one
runs a copy, BUGS.md#stateful-callable-store-copy-silent). `@dispatch` variant
names and identity read the parameter's declared core (`show(p: readonly[P])`
is `show__P`, and a variant differing from another only in parameter-level
access is the same signature, refused); overrides see the parameter as written. The
function used as a value sees its spelled twin's type: `@readonly def
area(p: P)` is `Fn[[readonly[P]], int32]`, as `def area(p: readonly[P])`
is. Where such a parameter binds a type parameter it binds the core `X`,
since the callable takes a plain `X` too: `min(ps, key=area)` and
`keep(area)` (`def keep[T](f: Callable[[T], int32])`) bind `T = P`,
however many readonly parameters agree. A protocol argument's conformer
binds the same way: a member parameter readonly by declaration at a
requirement's plain `x: T` binds `T = P` (`apply(reader, p)` at `def
apply[T](r: Reader[T], p: T)`), and a readonly argument at `p` raises it
as below (`apply(reader, ro_p)` binds `T = readonly[P]`). A firm `readonly[X]` source
raises the binding to `readonly[X]`: a readonly argument (`run(area,
ro_p)`), an expected type spelling it (`k: Callable[[readonly[P]], int32]
= keep(area)`) or an explicit type argument (`keep[readonly[P]](area)`).
So `k = keep(area); k(ro_p)` is refused (*Cannot pass readonly[P] as
mutable P*), the callable alone leaving `T = P`; either lever admits it.
A call's destination binds what the arguments leave open, as for any
generic call; one step after it raises a binding only a readonly callable
gave: when every match of the result against the destination, an Optional
destination's payload or each union member that binds it over the same
core binds `readonly[X]`, it becomes `readonly[X]` (`f: Callable[[readonly[P]],
int32] | None = keep(area)`, `b: list[Q] | list[readonly[P]] =
make(area)`); the payload and the members are matched only when the
call's result type is not itself an Optional or union. Nothing else is
read from that match, so it changes no width, default or other type
argument:
`x: tuple[int32, float32] = duo(area, 16777217.0)` (`def duo[T, U](f:
Callable[[T], int32], x: U) -> tuple[int32, U]`) keeps `U = float` and
is refused, as the call without the callable is. A bare `T` result
into a `readonly[P]` destination binds `T = P`, since the raise reads the
destination with its qualifiers removed: `def lend() -> readonly[P]: return
get(read)` compiles at `def get[T: Writer](f: Callable[[T], int32]) -> T`,
and is sound, a `P` converting to `readonly[P]`. An
expected type reaches no awaited call and no tuple assignment's value, and
an overloaded callee's parameter hints no argument (unless the annotated
result leaves a single candidate, whose parameter does), so, with `akeep` the
`async def` twin of `keep`, `g: Callable[[readonly[P]], int32] = await
akeep(area)`, `use(await akeep(area))`, `f, n = keep(area), 1` with
declared targets and `consume(keep(area), p)` at an overloaded `consume`
are refused until an explicit type argument (`keep[readonly[P]](area)`,
`akeep[readonly[P]](area)`) spells it
(BUGS.md#overload-arg-shared-param-hint-deferred).
A generic call nested in another's argument has no expected type: it is
typed before the outer call, so `apply_first(wrap_list(area), ro_p)`
(`def apply_first[T](cbs: list[Callable[[T], int32]], p: T)`) is refused
(*Cannot infer type arguments*); an annotation (`cbs: list[Callable[
[readonly[P]], int32]] = wrap_list(area)`) or `wrap_list[readonly[P]](area)`
admits it. Only the parameter's own top level is soft,
and only for a callable whose signature adapts (a named function, an
`Fn`, any callable at an `Fn` slot): an erased `Callable` value binds as
spelled, and so does a type parameter inside the parameter
(`list[readonly[P]]` at `Callable[[list[T]], int32]` binds
`T = readonly[P]`, under `@readonly` too: the parameter's own
`readonly[...]` is its access, what it spells inside its type).

```python
@readonly
def observe(b: Box) -> int32:
    return b.value
# Equivalent enforcement to:
# def observe(b: readonly[Box]) -> int32:
```

For methods, `@readonly` makes `self` readonly, which maps to a `const` method
in C++:

```python
class Box:
    @readonly
    def value(self) -> int32:
        return self._value
    # C++: int32_t value() const { return _value; }
```

**Note on return types:** the declared return type is the contract (see
"The return type is the contract" below), whatever makes the method readonly:
`@readonly`, an implicitly readonly dunder, `@pure`, a frozen class. A
readonly method that returns its own storage must declare it
`-> readonly[T]`; returning what a `Ptr` field points at, `-> T` hands out a
mutable `T&` from a `const` method. A free `@pure` or `@readonly` function is
the same: returning a parameter needs `-> readonly[P]`, and a fresh
`Own[...]` value returns as any function's does.

A method that never mutates `self` but declares nothing is not `const` in
C++: the spelling follows the declaration only. `def pick(self, other: B) ->
Rec: return other.m` is `Rec& pick(B& other)`, the same signature the
free-function spelling gets. Sema still records that it leaves its receiver
unwritten (the write fact `receiver_unwritten`) for its effect questions.
Only the declared `@readonly` makes every parameter readonly and with it
whatever the return borrows from them.

Forms:
- `@readonly` -- all params are readonly
- `@readonly(True)` -- same as above (explicit)
- `@readonly(False)` -- opt out of implicit readonly (for dunders)

### `self: readonly[Self]` (the receiver alone)

`self: readonly[Self]` declares only the receiver readonly: the method is
callable on a readonly receiver (and on a mutable one), and every other
parameter keeps its own access. It is the const half of the pair
`self: auto_readonly[Self]` makes, alone:

```python
class Src:
    def fill(self: readonly[Self], out: list[int]) -> None:
        out.append(self.n)
    # C++: void fill(std::vector<BigInt>& out) const;
```

It is refused on `__init__` / `__del__`, together with `@readonly`,
`@readonly(False)` or `@auto_readonly`, and (not yet supported) on a protocol
method. Such a method meets a `@readonly` protocol requirement exactly when
its `@readonly` twin would mean the same: each other parameter already is
what `@readonly` makes it -- `readonly[...]`, or a type readonly protects
nothing in (a value, or a handle such as `Ptr[T]` / `Span[T]`, through which
readonly is shallow, see "Pointers and spans are access boundaries"); a
tuple, Optional, union or `*args` pack counts by its elements
(`tuple[int32, readonly[Box]]` meets it). A
`list[int]` parameter makes it miss the requirement; spelling it
`readonly[list[int]]` meets it. Beside `@pure`, `self: readonly[Self]` and
`self: auto_readonly[Self]` are redundant and `@pure` wins: every operand is
readonly, as beside `@auto_readonly`. Its parameters are not readonly by the method's readonly-ness, so a
readonly argument does not pass as a mutable parameter of it.

### Implicit readonly on dunders

Most dunders naturally don't mutate their arguments. These are implicitly
`@readonly` without annotation:

```
__len__  __getitem__  __str__  __repr__  __hash__
__eq__  __ne__  __lt__  __le__  __gt__  __ge__
__add__  __sub__  __mul__  __truediv__  __floordiv__  __mod__  __pow__
__radd__  __rsub__  __rmul__  __rtruediv__  __rfloordiv__  __rmod__  __rpow__
__and__  __or__  __xor__  __lshift__  __rshift__
__neg__  __pos__  __invert__
```

Opt out with `@readonly(False)` for dunders that mutate state:

```python
class CachedLookup:
    @readonly(False)
    def __getitem__(self, idx: int) -> int:
        self._cache_hits += 1
        return self._data[idx]
```

`__bool__` and `__len__` are the exception: an overload the truth test can
call (a call with no argument binds to it) cannot opt out -- *__bool__
must not modify the object: __bool__ and __len__ are always readonly;
move the state change into a named method*, on a class, a `@native` stub
or a protocol requirement. An `@auto_readonly` one is legal: its mutable
half runs the readonly half's body. A consuming `self: Own[Self]` one is no exception:
its readonly form is legal, its `@readonly(False)` form refused. An
overload that needs an argument (a `**kw: Unpack[TD]` with a required key
included) may still write.

The six comparison dunders (`__eq__`, `__ne__`, `__lt__`, `__le__`,
`__gt__`, `__ge__`) are readonly as a whole: an undecorated one makes its
receiver and its argument readonly (a spelled `self: readonly[Self]` does
not narrow that to the receiver, and `@auto_readonly` or `self:
auto_readonly[Self]` gives the same one readonly variant, no mutable half),
and one declared `@readonly(False)`, with a consuming `self: Own[Self]` (or
`auto_own[Self]` on a protocol requirement) or taking an `Own` argument of a
reference type -- under an Optional, as a `*args` element, an open type
parameter included; an `Own` of a value type at any depth, a `ValueType`
bound or a ValueType record moves nothing and is accepted -- is refused at
its `def` (a protocol requirement once the value records are known;
`BUGS.md#comparison-consuming-operand-refused`) -- *__eq__ must
not modify its operands: comparison methods (__eq__, __ne__, __lt__,
__le__, __gt__, __ge__) are always readonly; move the state change into a
named method*, on a class, a generic class, a `@native` stub or a protocol
requirement. A union, `min` / `max` / `sorted` and a container's `==`
compare readonly operands, so a writing one would answer only where both
operands happen to be writable. A documented restriction: CPython allows a stateful comparison.

The implicit call a dunder stands for (`c[i]`, `k in c`, `for x in c:`,
`async for x in c:`, `with c:` in a plain body, `c(x)`, `if c:`, `abs(c)`, a
member reached through `c`'s `__deref__`, `c` passed where a span is taken
through its `__span__`) is a method call on the
receiver for readonly purposes: a function that only reads `c[i]` still
takes `c` mutable, and a `readonly[...]` record receiver rejects a dunder
that is not DECLARED readonly at each of them with *Cannot call
non-readonly method '__iter__' on readonly reference: 'Bag.__iter__' is not
declared readonly -- ...*. The verdict is the dunder's declaration, the same
in every module and taken at the call (`receiver_calls.readonly_receiver_may_run`,
which an explicit `c.method()`, `super()` and `Parent.m(self)` ask too): an
implicitly readonly dunder from the list above, `@readonly`, `@pure`,
`self: readonly[Self]`, or the readonly half of an `@auto_readonly` pair; a
static or class method takes no receiver and always runs. An undecorated
`__span__` is the readonly half of its implicit pair and runs; one declared
`@readonly(False)` is refused at the conversion: *Cannot pass readonly[Buf]
as Span[readonly[int32]] in argument 's': 'Buf.__span__' is declared
@readonly(False), so it does not run on a readonly receiver*. An unannotated `__iter__` that neither mutates nor
lends is refused on a readonly receiver until it says `@readonly`, and is not
`const` in C++: what sema proves of its body is never part of the method's
type. A `@readonly(False)` opt-out or a `@dynamic`-protocol
override stays non-const and is rejected. A readonly `await c`, `async with
c:` and a `with c:` inside a generator or `async def` are refused as not an
awaitable / manager: the resumable frame's slot for the operand has no
readonly form yet. One gap remains: a readonly protocol
or type-parameter param (`readonly[Iterable[int32]]`, `readonly[T]`)
iterated over a record with a mutating `__iter__` still fails in C++
(BUGS.md#readonly-protocol-param-mutating-iter-cpp-error). One helper
(`tpyc/sema/receiver_calls.py`) holds the receiver effects of every implicit
spelling.

An arithmetic or unary operator on a readonly object of a user class (`x + 1`,
`1 + x`, `-x`) is the explicit call of its dunder too: the readonly variant of
a pair runs, a `@readonly(False)` one is refused, and a result borrowed from
the object is readonly. This holds however the operand is reached: a name, a
field, a field of an element or of a call result, a temporary or a select. An
owned object and a readonly field are plain storage in C++, so the call passes
them as `static_cast<const T&>(...)`; an explicit `p.m.go()` does the same
(`receiver_storage_const`). Past a user `__deref__` (`h.m`, `h.own().m`) the
cast is always there: `__deref__` hands its object out as mutable as it
declares, even where the handle is readonly. The rule does not hold inside a
`@property` getter that returns part of `self`: read on such an object the
getter runs in its mutable form, and an operator on `self.m` there runs the
mutating variant. `for`, `with` and `abs()` on such an object run it too
(BUGS.md#implicit-call-on-readonly-storage-runs-mutating). In a generic body
an explicit call on a `readonly[T]` field runs the mutating variant as well
(BUGS.md#generic-readonly-field-call-runs-mutating); an operator there is
refused. An element or a lent call result that is the operand itself
(`-xs[0]`, `-lend(x)`) does not lower, readonly or not
(BUGS.md#subscript-elem-record, BUGS.md#arith-borrow-return-operand-rejects).

Refused:

- `x op= v` on a readonly `x`, whichever dunders the class has: it writes `x`.
  On a `ValueType` record it rebinds the name only, and runs.
- `1 | x`, `1 & x`, `1 ^ x`, `1 << x` and `1 >> x` with an undecorated
  reflected dunder, which is not implicitly readonly
  (BUGS.md#reflected-bitwise-dunders-not-implicit-readonly).
- `x ** v` (BUGS.md#user-record-pow-renders-std-pow), and the conversion of a
  readonly operand through its `__int__`, which may write it.
- `a + b` of two readonly objects when `a`'s class has `__add__`, whatever it
  declares to take, and one of these holds: `b`'s class or an ancestor of it
  has an `__radd__` that takes `a` (one the class hides included), which the
  C++ operator may run where Python does not
  (BUGS.md#binop-forward-sema-reflected-friend-cpp); or `b`'s class is a
  strict subclass of `a`'s and has an `__radd__` that `a`'s class does not,
  its own or a nearer ancestor's, whatever it takes: Python asks it first
  (BUGS.md#compare-subclass-reflected-priority).
- `a + b` of two readonly objects of one class with only `__radd__`, which
  Python never asks there.

  In these cases, with one readonly operand sema looks only at the other one's
  method. What runs is C++'s choice: a mutating `__radd__` of a readonly `b`
  may run and write it, with no diagnostic
  (BUGS.md#binop-forward-sema-reflected-friend-cpp).
- An operand typed as a protocol or a type parameter
  (BUGS.md#readonly-operand-truth-and-operator-rejected), and the operators of
  a readonly `list`, `set` or `dict` (BUGS.md#readonly-list-concat-rejects).

A comparison does not try the reflected method of a readonly operand
(BUGS.md#scalar-compare-readonly-operand-gpp).

### Local variable deduction

An UNANNOTATED local bound from a readonly expression takes its access for
non-value types:

```python
@readonly
def f(p: Point) -> None:
    alias = p           # alias: readonly[Point] (deduced)
    alias.mutate()      # ERROR: non-readonly method on readonly ref
    v = p.x             # v: int32 (value type, no readonly needed)
    inner = p.box       # inner: readonly[Box] (non-value field of readonly)
```

One C++ slot holds one access: an unannotated local bound to a readonly and
a mutable value (`alias = p; alias = Point(0, 0)`, or sibling arms that
disagree) is refused (`decl.reseat_source`; TODO.md "An unannotated local with
readonly and mutable bindings deduces readonly").

### Local annotations

An ANNOTATED local's type is its annotation exactly, readonly included, as a
parameter's: every binding of it (declaration, rebind, sibling arm, walrus,
tuple unpack, `for` head, `with ... as`) is checked against the annotation
with the value's readonly kept, by the parameter's own check
(`check_type_compatible` / `coerce_expr`, tuple projection and `copy()`
remedy included):

```python
def f(ro: readonly[A], m: A, xs: list[A], c: bool) -> None:
    p: A | None = ro            # ERROR: Cannot pass readonly[A] as mutable A | None
                                #   in variable 'p' -- declare it 'readonly[A] | None'
                                #   or drop the annotation
    r: readonly[A] = m          # const A& r = m;  (a write through r is refused)
    s: readonly[A] | None = None
    if c:
        s = ro
    else:
        s = find(xs)            # const A* s: holds readonly and mutable sources
```

A local's `Optional[readonly[T]]` resolves to `readonly[T | None]`, the form a
parameter's readonly Optional takes. The fold is local-only: done at the
declaration (`resolve_decl_type`), and on both sides of the one check a value
meets a local or parameter at (`check_type_compatible`), so a field's
`Optional[readonly[A]]` read binds a `readonly[A] | None` local or parameter
and refuses an `A | None` one with the readonly remedy; inside a readonly slot
a readonly part is admitted (`readonly[tuple[A, int32]]` takes a
`tuple[readonly[A], int32]` field). At a field and a container type argument
the two spellings still differ (BUGS.md#optional-readonly-spellings-diverge-at-fields). `readonly[T]` on a value type is
`T` (`canonical_readonly`), so `Optional[readonly[int32]]` is `int32 | None`.
A `_` takes the value's access at its position: a tuple's hole at its own
element, an element spelled whole keeps its own access. A recursive-alias
local built from a member value holds a copy of it (the wrapper is built from
the member) and every binding of an annotated one warns the copy through the
parameter's check (`check_alias_member_arg`); over an open `T` the landing is
decided per instantiation, so the deferred copy verdict hedges.
Sema publishes the declared-readonly locals per function
(`function_declared_readonly_locals`); the binding planner seeds their slots
const in its const fixpoint (`_plan_const`), so a slot holding readonly and
mutable sources is `const T*` and every reader takes the planned record.

An OWNED readonly name -- a local declared readonly bound from a fresh value
(`r: readonly[Rc[A]] = Rc.new(A(5))`), an `Own[readonly[T]]` parameter, an
unannotated local of a readonly owned call result -- calls the readonly
variant of a method set (`r.clone()` runs the `@auto_readonly` const clone,
`static_cast<const Rc<A>&>(r).clone()`): readonly in TPy is not const C++
storage, so sema pins the const variant for every receiver
(`pins_const_receiver`) and lowering drops the cast where the receiver's
storage is const already (`receiver_storage_const`, which answers a path
rooted in a name holding its object itself -- a value local, an owned
tuple, a generator or coroutine frame's value slot, an `Own[T]` parameter
-- by that name's record, not its readonly type).

A holder of a readonly object never gives it away (2026-12-16): its object
is readonly by the holder's choice, and moving it out is a change. Every
owning sink copies from it as from a borrowed readonly -- warned, or
refused for a `@nocopy` type -- last use or not, into storage declared
readonly too. The verdict is per READ and per LEAF: one decider,
`read_gives` (`tpyc/sema/compatibility.py`, over `typesys.readonly_at` of
the read's unpeeled flow type), answers whether a read may hand a leaf on;
it leaves the ownership fact (`BindingOwnership`) as it is, since the
holder still owns its storage, and since readonly-ness is per flow point
(one arm of an `if` binding a readonly result, the other a mutable one)
it is no per-name fact. The owning sinks ask it per leaf through the
record builder (`name_moves`), the whole-name claims ask whether some leaf
may go (`gives_some`), and an unpack binds a kept leaf by reference. Sema
records each name read's kept leaves once, beside its last use
(`SemanticContext.read_keeps`, settled to the leaves the binding owns), and
a `del` statement's unbound-only names (`del_keeps`); the lowering reads
those facts -- `_moves_here`, the movable-locals fallbacks, the per-path
`check_record_move` and the THIR validator (`Source.keeps`) -- and never
decides readonly-ness itself. A mixed tuple (`tuple[Own[readonly[A]],
Own[N]]`) hands its mutable leaf on: the record is MIXED and the existing
element-by-element conversion (`elementwise_plan`) copies the kept leaf and
moves the other.

A FRESH `Own[readonly[T]]` result never reaches mutable owning storage
(2026-12-16, "refuse"): ONE check at `_check_type_compatible`, at the
committed slot only, refuses it through the readonly-to-mutable message
builder (`fresh_readonly_leaf`, judged per supplier leaf -- a select's arm,
a value `and` / `or` operand, a tuple literal's member -- each NEW by
`origin`), with the remedy `copy(...)` or a name of its own -- none for a
fresh tuple source, nor for a container an owning element slot declared
readonly takes over (*into an owning iterable*), whose copy and holder do
not lower at every sink yet; a name bound to it is a holder. Every owning sink presents its unpeeled (source, slot)
pair to it: an argument, a return, a field or element store, an `Any` box,
a container element (`stored_elem_type`, which decides what an inferred
container holds: its own mutable copy of what a holder lends, a new
readonly leaf as it is, and asks the same check through
`fresh_readonly_refusal`). An owning element slot (`owning_element_slot`)
consumes the container it is given, so it owns its root: a mutable one
refuses a readonly container at its access check, named or fresh (an
`Own[readonly[X]]` reaching a slot that does not take it over owned is held
readonly, as a name holding it is); one viewed readonly
(`readonly[Iterable[Own[A]]]`) copies a holder's elements, and the fresh
check refuses a fresh readonly container there. Storage declared readonly
takes a fresh value directly, and an unannotated container keeps its
readonly elements. An
`Own[X]` tuple leaf under an outer readonly is not held readonly, as the
scalar `readonly[Own[X]]` is not
(BUGS.md#outer-readonly-over-own-not-readonly). A generic `Own[T]` at
`T = readonly[X]` still collapses the readonly (TODO.md "Keep readonly
through generic substitution").

Cost: a field read off `self` in a `@readonly` method -- and in the
implicitly readonly dunders (`__len__`, `__eq__` and the other comparisons,
arithmetic, `__hash__`, `__repr__`), where the user wrote no `readonly` -- is
readonly, so `cur: Node | None = self.head` there is refused where the
unannotated `cur = self.head` works. An operator whose dunder returns an
operand lends it readonly, so `p: Cell | None = a + b` is refused where
`p = a + b` works. In an `@auto_readonly` body the const
clone sees `self` readonly, so only the unannotated local fits both clones
(the hint says "drop the annotation").

Refused: a `match` capture into a local declared readonly (no capture
lowering); in a generator or coroutine, a union local declared readonly
(`v: readonly[A | B]`), whose frame field would copy the object
(BUGS.md#frame-union-local-copies); and a tuple literal holding a reference element into a tuple
declared readonly as a whole, Optional or not: the local's tuple would copy
the element, where a parameter declared so binds it by pointer -- a lowering
gap, not a rule (BUGS.md#readonly-tuple-literal-local-copies). The
per-element spelling `tuple[readonly[X], int32]` aliases, and so does a tuple
name whose reference elements are records
(BUGS.md#declared-tuple-local-container-element-rejects).

### Dual const/non-const overloads

A method whose reference result follows its receiver gets dual
const/non-const overloads in C++: an `@auto_readonly` method, the implicit
`__deref__` / `__getitem__` / `__span__` pair with a reference result, and a
`@property` getter. A const receiver gets a const reference back, a mutable
receiver a mutable one. A `@readonly` method gets ONE `const` overload whose
result is exactly its declared return type:

```cpp
// @auto_readonly / implicit pair / property getter, non-value result:
const T& method() const;   // readonly receiver -> readonly ref
T& method();               // mutable receiver -> mutable ref

// @readonly, `-> readonly[T]` / `-> T` (a pointee) / a value:
const T& method() const;   T& method() const;   T method() const;
```

At the callsite, C++ overload resolution selects based on the receiver's
constness. Sema enforces readonly at the TurboPython level independently:

```python
def read(c: readonly[Container]) -> int32:
    return c[0]         # calls const overload, result is readonly[int32]
                        # (int32 is value type, so readonly is a no-op)

def write(c: Container) -> None:
    c[0] = 42           # calls non-const overload
```

### Interaction with Optional

`readonly[T | None]` and `readonly[T] | None` are **canonicalized to the same
internal form** by the parser. Both are rewritten to
`ReadonlyType(OptionalType(T))`. This is not a general distribution rule --
it is a specific parser normalization for the `T | None` Optional sugar.

```python
def f(p: readonly[Point | None]) -> None:
    if p is not None:
        print(p.x)      # OK: readonly read after narrowing
        p.x = 5         # ERROR: readonly
```

C++ mapping: `readonly[Point | None]` -> `const Point*` (const nullable
pointer), as a parameter and as a declared result alike: a local bound from
`-> readonly[Point | None]`, a local rebound to it and a return relaying it
are the `const Point*` alias of the source (`const Point* p = h.get();`).

Readonly is access, never shape. Whether a type is an Optional, a
pointer-repr Optional or a pointer-variant union is read through every
access and ownership wrapper in whatever order the wrappers were applied
(`typesys.repr_shape`, with the views `pointer_repr_optional` and
`union_borrow_form`; an `Own` among the wrappers selects the storage
form, so `Own[Point | None]` is not a pointer-repr Optional). Const-ness
keeps reading the `readonly` wrapper itself (`readonly_access`).

### C++ mapping summary

| TurboPython                       | C++                            |
|-----------------------------------|--------------------------------|
| `p: Point` (param)               | `Point& p`                     |
| `p: readonly[Point]` (param)     | `const Point& p`               |
| `x: int32` (param, value type)   | `int32_t x`                    |
| `x: readonly[int32]` (param)     | `int32_t x` (same, copy)       |
| `@readonly` method               | `... method() const`           |
| `readonly[Point | None]`         | `const Point*`                 |

### Narrowing integration

- Readonly calls preserve Optional narrowing facts in practice, because they
  are unlikely to mutate the tracked objects. However, this guarantee is
  **best-effort**: container-mediated aliases and global writes can invalidate
  narrowing facts that the readonly system does not track. Full soundness
  requires escape analysis, which is not yet implemented.
- Expression-identity narrowing for fields/subscripts was removed (unsound
  with threading and user-defined `__getitem__`). Narrowing only applies to
  local variable names.

### Builtins

Most builtins are readonly (they don't mutate arguments):
- `len`, `chr`, `abs`, `min`, `max`, `range`, `copy`, `print`

List/container mutation methods are NOT readonly:
- `list.append`, `list.extend`, `list.insert`, `list.pop`, `list.remove`,
  `list.sort`, `list.reverse`, `list.clear`, `list.__setitem__`

### Enforcement summary

A `readonly[T]` reference prevents:
1. Field writes: `p.x = 5`
2. Subscript writes: `p[i] = v`
3. Non-readonly method calls: `p.mutate()`
4. Passing to mutable `T` param: `mutate(p)` where `mutate(p: T)`
5. Any of the above through deduced-readonly local aliases

Allowed:
- Field reads, subscript reads, readonly method calls
- Constructing new objects
- Writing to globals
- I/O (`print`, etc.)
- Rebinding the variable itself (`p = other_point`)
- Passing value-type expressions derived from readonly refs to any function
- `copy(p)`: copying reads the source and never writes it, so a readonly
  source is valid and the result is a mutable `Own[T]` over independent
  storage. This is the spelling that reaches rule 4's mutable slot; the
  borrow itself still cannot

## Current Implementation

### Phase 1: `@readonly` decorator (function-level)

- `@readonly` annotation on functions and methods
- `@readonly(False)` opt-out syntax for dunders
- Implicit readonly on dunder methods
- Parameter-rooted mutation enforcement: field/subscript write rejection,
  non-readonly method call on param rejection, non-readonly function call with
  param-derived arg rejection
- Local alias tracking: `alias = param` propagates parameter-rooted status
  through local variables (including transitive aliases)
- `print` is readonly (I/O is fine, doesn't mutate args)
- Global writes allowed (globals are not parameters)
- Narrowing integration: readonly calls preserve facts (best-effort)
- C++ const generation from `emits_const`, which follows the declaration only
  (never inferred from the body)
- Builtins marked readonly: `len`, `chr`, `abs`, `min`, `max`, `range`,
  `copy`, `print`

### Phase 2: `readonly[T]` type modifier + type-embedded refactor

- `ReadonlyType` wrapper in type system (like `OwnType`)
- `readonly[T]` parsed in type annotations (subscript syntax)
- Maps to `const T&` in C++ for non-value types, `T` for value types
- Type-embedded enforcement (ReadonlyType carried in scope types):
  - `@readonly` wraps all non-value params with `ReadonlyType` at scope
    registration time; `readonly[T]` params carry it from annotation
  - Expression propagation: `readonly[T].field` -> `readonly[FieldType]` for
    non-value fields; `readonly[list[T]][i]` -> `readonly[T]`
  - Method resolution checks `declared_readonly` (the declaration) on
    resolved function info when receiver carries `ReadonlyType`
  - Assignment target enforcement: `isinstance(obj_type, ReadonlyType)` check
    on field/subscript write targets
  - Type compatibility rejects `readonly[T]` -> `T` for non-value types
  - Passing readonly arg to mutable param caught by `check_type_compatible()`
- Local alias deduction: an unannotated `alias = readonly_param` inherits
  `ReadonlyType` for non-value types through variable type deduction
- Control flow merging: an unannotated local bound readonly in one arm and
  mutable in another is refused at the binding (`decl.reseat_source`); an
  annotated local takes its annotation in every arm (see "Local annotations")
- `readonly[T]` as a local annotation is the local's type (see "Local
  annotations")
- `readonly[T | None]` and `readonly[T] | None` canonicalized to
  `ReadonlyType(OptionalType(T))` in parser; a local's `Optional[readonly[T]]`
  too, at its declaration (`resolve_decl_type`)
- `readonly[Protocol]` generates `const T_name&` template params in codegen
- Codegen strips `ReadonlyType` (C++ handles const via method signatures)

### Known Limitations

1. **No `@tpy.readonly` form** -- only bare `@readonly` works, not the
   qualified module form.

2. **No automatic const** -- a method is a `const` C++ member function only
   where it is declared readonly; one that never mutates `self` (transitively
   through call edges) gets only the write fact `receiver_unwritten`, which
   sema's effect questions read (2026-12-03). Neither changes what compiles: a
   readonly receiver, a `@readonly` protocol requirement or `@dynamic` slot
   and a readonly `*args` argument read only the declaration, in one module
   as across several (an overload variant matches only if its `@readonly`
   requirements and bounds are met by declaration -- also where the
   requirement is nested in a member's signature or a class-shadowed bound,
   met by a function reference's bound, or met inside a lambda body a
   candidate is tried with; another variant runs, or the no-match refusal
   notes which members fill a `@readonly` requirement without the
   declaration; a readonly argument at a mutable protocol parameter is
   refused as that).
   Two-phase: Phase 1 records direct mutations and
   call edges per body; Phase 2 propagates `self_mutated` through the
   call graph of the import component (one module, or every member of an
   import cycle) to a fixpoint. See `LANGUAGE_FEATURES.md` for the
   full rule set, including which methods are exempted (constructors,
   `__del__`, in-place operators, consuming methods, `@auto_readonly` mutable
   clones, property accessors, methods overriding non-const `@dynamic`
   virtuals, and methods whose return value is `self`'s own storage -- not
   what a `Ptr` or view `self` holds points at).

3. **Container-mediated aliases** -- resolved by type-embedded refactor.
   ReadonlyType propagates through subscript (`readonly[list[T]][i]` ->
   `readonly[T]`), field access chains, and iteration. It projects onto an
   element that is not a value type, and onto a tuple or Optional that
   HOLDS one (`typesys.py make_readonly` over `readonly_protects`, the one constructor every
   projection site asks; a `Ptr` or a view stops it), so `xs[0][1].n = v` off a
   `readonly[list[tuple[int32, Box]]]` and a write through an unpack target
   of a readonly tuple are refused like the record element's write; a
   tuple of plain values (`tuple[int32, str]`) is copied and takes no
   readonly. A tuple parameter holding a reference is readonly in a readonly
   context (an explicit `@readonly` method, an implicitly readonly dunder,
   `@pure`) like a reference parameter: `__add__(self, o: tuple[Own[Tok],
   Box])` takes `std::tuple<Tok, const Box*>&&` and refuses a write through
   the unpacked `Box`. A readonly tuple follows the scalar rule for its
   reference elements: an `Own[...]` slot (`xs.append(t)`), a container
   element (`xs[0] = t`) and a field (`self.t = t`) take a warned copy, as `ys.append(b)` and `self.g = b` copy
   a `readonly[Box]` -- unless one element of the slot is a pointer,
   which would share its object; any other mutable tuple slot checks it element by element, as the literal
   `(o[0], o[1])` is, and refuses the reference element -- a mutable
   parameter with *Cannot pass readonly[Box] as mutable Box in argument 'p'
   (tuple element 0)*, a borrowing `__setitem__` with the same message plus *-- use
   copy(t) to store a mutable copy*. List literals with
   readonly elements infer `PendingList[readonly[T]]` which rejects assignment
   to `list[T]`. Passing `readonly[list[T]]` to `list[T]` param is caught by
   type compatibility. No taint-tracking needed for these cases.

4. **Narrowing preservation is best-effort** -- readonly calls are treated as
   safe for narrowing fact preservation, but non-readonly calls conservatively
   clear subscript narrowing facts even when the container isn't passed as an
   argument (global aliasing scenario). Full soundness for all edge cases
   requires escape analysis.

6. **Declared readonly union returns do not lower** -- a `-> readonly[A | B]`
   return and every binding of one are THIR rejects
   (BUGS.md#declared-readonly-return-lowering-gaps), behind the general
   union-result gap its mutable twin `-> A | B` meets first. A readonly
   method returning a pointer-variant union borrow of its own storage has to
   declare exactly that shape.

7. **Sema/codegen mismatch for dual overloads** -- sema analyzes each method
   body once, but codegen may generate two C++ overloads (const + non-const)
   from the same body. When a readonly method's body calls other methods whose
   return types differ by constness (e.g. `self.__span__()` returning
   `Span[T]` vs `Span[readonly[T]]`), sema can only see one variant's types.
   This causes false type mismatches when the declared return type matches one
   variant but not the other. `@auto_readonly` (Phase 3) addresses this.

## Phase 3 Implementation: `@auto_readonly`

### Approach: method-expansion cloning

`@auto_readonly` is implemented by expanding each decorated method into
two ordinary methods during sema method expansion (`_clone_auto_readonly`
in `tpyc/sema/method_expansion.py`):

- **Mutable clone**: `declared_readonly=False`, `emits_const=False`, `is_auto_readonly_mutable_clone=True`,
  `clone_of` = the const clone, return type = `strip_alt(original_return_type)`
- **Const clone**: `declared_readonly=True`, `emits_const=True`, deep-copied body,
  return type = `apply_alt(original_return_type)`

`strip_alt` removes `auto_readonly[T]` annotation nodes.
`apply_alt` replaces them with `readonly[T]`. Both recurse structurally.

After cloning, both clones have `auto_readonly=False` and are treated as
ordinary methods by all subsequent compiler passes (sema, codegen).

A pair cannot fill a `@dynamic` slot: a method name is one slot of one
const-ness, so the pair's other clone would be a non-virtual sibling, and a caller
reaching it would skip the override. It is a compile error
(`DYNAMIC_PROTOCOL_DESIGN.md`, the C++ inheritance section).

### Explicit return type annotations

The const variant's return type is controlled entirely by explicit
`auto_readonly[T]` annotations inside the return type:

```
Span[auto_readonly[T]]  ->  mutable: Span[T],  const: Span[readonly[T]]
Ptr[auto_readonly[T]]   ->  mutable: Ptr[T],   const: Ptr[readonly[T]]
auto_readonly[T]        ->  mutable: T,         const: readonly[T]
```

Parts of the return type without `auto_readonly[T]` are unchanged in
both clones. Value types (copied on return) need no annotation.

### Interaction with `IMPLICIT_READONLY_METHODS`

Methods in `IMPLICIT_READONLY_METHODS` (`__len__`, `__eq__`, arithmetic
operators, etc.) are readonly by default: one `const` overload, whose
borrowed result is declared `readonly[...]` with it (see "The return type is
the contract"). The reference-returning accessors among them --
`__getitem__`, `__span__`, `__deref__` (`IMPLICIT_AUTO_READONLY_METHODS`) --
instead get the dual pair when their result is a reference: method expansion
marks the result `auto_readonly[...]` whole, as if the user wrote
`@auto_readonly`. An explicit `@readonly` opts such an accessor back into the
single const overload; `@readonly(False)` opts out of readonly entirely.

The general rule: apply `@auto_readonly` whenever the method returns a
reference type and you want the const overload to return a const variant. Mark
the parts of the return type that should become const with `auto_readonly[T]`:
`Span[auto_readonly[T]]`, `Ptr[auto_readonly[T]]`, `auto_readonly[T]`
for a bare type parameter. An unmarked reference result follows the receiver
whole. Value types (copied on return) need no annotation.

### Interaction with `@overload`

`@auto_readonly` applies per-overload. When a method has multiple
`@overload` stubs, only overloads whose return type benefits from propagation
need dual treatment. Example:

```python
class ArrayList[T, N: int]:
    @overload
    @auto_readonly
    def __getitem__(self, index: int32) -> T: ...                       # T is value-copied; no annotation needed
    @overload
    @auto_readonly
    def __getitem__(self, index: slice) -> Span[auto_readonly[T]]: ... # Span element becomes const
```

Both overloads get dual analysis. The shared implementation body is analyzed
in both contexts (mutable and const).

### Transitive calls

Works naturally. Inside the readonly variant of `__getitem__`, `self` is
readonly, so `self.__span__()` resolves to `__span__`'s readonly variant
(returning `Span[readonly[T]]`). The types flow correctly through each variant
independently.

### Usage-dependent receiver const-ness

This is the parameter WRITE FACT, not the C++ spelling: every parameter
below renders `Outer&`, since C++ `const` follows the declaration only. A
parameter read only *through* an `@auto_readonly` accessor (`Box.get`,
`Rc.get`, a `Deref.__deref__`) stays unwritten. The mutable clone of the
accessor does not mutate its receiver -- only a mutation *through* the
borrowed result does -- so the accessor call itself does not mark the
receiver param written (`receiver_calls.call_mutates_receiver`). The write is
rooted back to the receiver at the mutation site:

```python
def read(o: Outer) -> int32:  return o.b.get().v   # unwritten  (result only read)
def write(o: Outer) -> None:  o.b.get().v = 9       # written    (result field written)
def mutate(o: Outer) -> None: o.b.get().bump()      # written    (mutating method on result)
```

C++ overload resolution then selects `get()` vs `get() const` automatically
from the receiver's const-ness (a declared `readonly[Outer]` picks the const
half) -- no clone is chosen in sema or codegen.

A resumable frame has to name the result type of such a call, because a frame
field cannot be `auto` the way a sync local can, and the two halves return
different C++ types rather than one type under a `const` (`dict_items_view<K,
const V>` vs `dict_items_view<K, V>`). It names it by deduction, not by
selection: the field is spelled `decltype(<call>)` with a `std::declval`
receiver carrying the const-ness the borrow verdict gives that receiver, so
C++ overload resolution still decides which half runs -- codegen only supplies
the receiver qualifier it would have had at the call site.

Which part of a result follows the receiver is DECLARED (`FunctionInfo.following_components`,
read through `typesys.following_components` at the call's specialization -- a marker on a part
that holds no reference, `auto_readonly[T]` at `T = int32`, follows nothing). What a call lends
of its receiver is consumed by the call (a handle, `typesys.receiver_lends_handle`) and the
existing loan machinery (a reference), never by the binding site:

- **A handle's referent** (`Ptr[auto_readonly[T]]`, `Span[auto_readonly[T]]`, an `Rc`'s payload):
  every copy of the handle reaches it and nothing tracks the copies, so the CALL demotes its
  receiver (`receiver_calls.call_mutates_receiver`) -- unless its CONSUMER, the expression the
  call is a direct operand of, decides otherwise once it resolves (`context.HandleConsumer`,
  `receiver_calls.consumer_decides`): a readonly argument slot -- what the SIGNATURE says: a
  `readonly[...]` parameter, a `Ptr[readonly[T]]` or a view over readonly elements, or a
  non-value parameter of a callee DECLARED `@readonly` or `@pure` (never an inferred one; a
  `@pure` body is checked as a `@readonly` one -- except the mutable half of an `@auto_readonly` pair, `BUGS.md#pure-auto-readonly-pair-unsound` -- a bodyless `@pure` stub is trusted) -- and the haystack of `in` through a readonly
  `__contains__` take no credit; any other consumer, and a call with none, credits as before.
  An overloaded or generic call's arguments, analyzed before the winner, wait for it
  (`awaiting_consumers`). A `for` statement's or a comprehension's iterable is the same
  mechanism's loop arm: its handle is reached only through the loop variable, whose writes
  climb to the iterable (`call_mutates_receiver(handle_climbs=...)`, keyed on the loop
  variable's iteration loans, `iter_loans._loop_var_climbs`).
  A write made through a callee the loop variable is passed to reaches the iterable through
  the call edge's element step, and one inside a nested def through the same climb.
  Both the call-site demotion and the loop exemption are interim approximations of one rule:
  the receiver is mutated exactly when a write reaches it through the handle. The intended
  end state stays in sema (MIR runs after inference and cannot feed it back): (1) close the
  remaining climb gaps so the loop exemption is exact; (2) generalise the loop variable's
  trace to any local holding a handle from a declared `@auto_readonly` call, recorded by the
  order-free whole-function pre-pass, with an ALLOW-LIST of harmless uses (a value-field read,
  `is None` / comparison, a `readonly[...]` parameter, a declared or implicit `@readonly` call;
  partly landed: a handle passed STRAIGHT into a readonly slot, without a local, is exempt)
  -- every other use (a write, a non-readonly call, passing, storing, capturing, returning,
  yielding) demotes as today, so the rule stays sound and only gains precision; read-only uses
  of `Ptr`-returning accessors and of `Rc.clone` / `Weak.upgrade` then keep the receiver const.
  Beyond that, exact (annotation-free, least-solution) inference is a MIR-based re-layering:
  docs/CONST_INFERENCE_TARGET_DESIGN.md.
  An `ArrayList` / span loop variable is the element itself (the `SpanIter` step lends it), so
  a write through it reaches the container and demotes the iterated source like any loop write.
- **A reference** (the whole result, a tuple element): the call loans its receiver to whatever
  binds the result (`register_call_result_borrow` files the storage walk's `call_loans` under
  the MAY call policy, `sema/call_lends.py`; a `for` over the call files it as the iteration's
  loan), so a write through any place derived from it -- a local, a walrus, a rebind, an unpack,
  a return, a loop variable -- climbs that loan; a read-only alias leaves the receiver unwritten,
  and binds const only off a declared-readonly receiver, since C++ picks the clone by the
  receiver. A receiver that is itself a lending call
  lends what IT lends (`w.me().ref()` loans `w`, by declaration or by the inferred fact alike),
  and the THIR const verdict follows the same chain. A
  place derived through a field of the result (`x = o.b.get().leaf`) is bound eagerly: the
  receiver is demoted at that binding.

A call form is recognized by its resolved callee, so an explicit call, a subscript dispatched to
`__getitem__`, an implicit dunder and a property read all take the same path; an implicit dunder
on a readonly receiver runs the const clone, which lends nothing writable, and a subscript on a
readonly receiver is typed off that clone's result (`h[0]` off a `Ptr[auto_readonly[A]]`
`__getitem__` is a `Ptr[readonly[A]]`). Not yet: a `@property` getter with a component
marker (BUGS.md#auto-readonly-property-component-pair).

### Restrictions

- `@auto_readonly` on `__init__`, `@staticmethod`, or `@classmethod` is
  an error (no `self` to propagate through)
- `@auto_readonly` + `@readonly` on the same method is an error (they
  are different concepts)
- `@pure` remains separate (single const overload, no propagation)

## Pointers and spans are access boundaries

`readonly` protects the storage a reference names: the object, its fields,
the elements of the containers it owns. It does not reach through a `Ptr[T]`
or a `Span[T]` (or any other borrowing view): those are value-typed handles,
and what they point at is not the storage of whatever holds them. This is the
C++ rule (`T* const` derefs to a mutable `T`; a `const std::span<T>` hands out
mutable elements) and Rust's raw-pointer rule.

```python
class M:
    _a: Ptr[A]
    xs: Span[int32]

    def tick(self) -> None:       # void tick() const;
        self._a.bump()

    def poke(self) -> None:       # void poke() const;
        self.xs[0] += 1

def via_ro(m: readonly[M]) -> None:
    m._a.n += 1                   # OK: the pointee is not m's storage
    m._a = other                  # error: the field itself is m's storage
```

To protect what a handle points at, say so in its type: `Ptr[readonly[T]]`,
`Span[readonly[T]]`. A `Ptr[readonly[T]]` derefs into a `T` slot only where
that slot copies the pointee (a value `T`); a reference slot -- a local, a
return, a tuple element of a reference type -- is a type mismatch, since it
would hand the readonly pointee out mutably. `readonly[Ptr[T]]` and
`readonly[Span[T]]` protect only the handle (a copy): on a parameter they have
no effect, exactly like `readonly[int32]` (a declared signature and a
substituted result drop a readonly that protects nothing,
`typesys.canonical_readonly`); on a FIELD
they make the slot readonly -- it cannot be re-pointed after construction --
while what it points at stays writable.

```python
class H:
    ro: readonly[Ptr[A]]

    def poke(self) -> None:
        self.ro.n += 1            # OK: the pointee stays writable
        self.ro = other           # error: Cannot assign to readonly field 'ro'
```

The rule has two halves, decided once per write by the place climb's
PLACE / POINTEE questions (`storage_roots`, `tpyc/sema/storage_walk.py`);
the const walkers of every layer step the
same way (`value_category.const_place`, one step predicate,
`typesys.indirection_referent_readonly`):

- **The holder is not written.** A write whose place is reached through a
  handle read out of some object's storage (`self._a.n = 1`,
  `m.xs[0] += 1`, `self._ps[0].bump()`) does not mutate that object, so it
  neither marks the method's receiver written nor needs a mutable receiver.
- **The referent effect stays with the handle's name.** A write through a
  handle that is a local or a parameter (`p.n = 1`, `s[0].clear()`) is
  credited to that name, so the callee's facts say it writes through that
  parameter. Where the handle was FORMED over some storage -- a record
  coerced to a `Ptr`, `take_ptr(x)`, a mutable `Span` over a container -- the
  formation itself demotes that storage. A loop variable that is itself a
  handle (`for p in ps` over `list[Ptr[A]]`) is written only through its
  referent, so the write does not climb to the iterable, and a call on a
  handle receiver runs on its referent, not on the storage the handle was
  read out of.

Lifetimes are not part of this rule: a borrow taken through a handle stays
conservatively tied to the holder for the borrow checker.

The guarantees of the handle-holding library types (`Rc`, `Arc`, `Weak`,
`Box`, `Mutex`, `RwLock` and their guards) rest on their public accessors,
which declare their payload as following the receiver (`auto_readonly[T]`,
see below). Their `_`-prefixed implementation fields are private by Python
convention only: reaching `_payload` around `get()` (or around a lock)
bypasses the guarantee. A warning for such a read is planned (TODO.md).

**Receiver-polarity clone.** `Rc.clone`/`downgrade`/`upgrade` are
`@auto_readonly`: from a `readonly[Rc[T]]` handle they return a
readonly-payload handle (`Own[Rc[readonly[T]]]`), so a TPy caller cannot
launder readonly into mutable `T`. (This is sema-enforced; it is not
backstopped at the C++ type level -- `readonly` strips in `to_cpp`, so a
`@native` function handed the C++ `Rc<T>` could still reach mutable access,
the same as any `readonly`-of-reference. Tracked in `BUGS.md`.) The shared
body builds the per-overload type via
an `auto_readonly[...]` marker in the construction (`Rc[auto_readonly[T]](...)`
-> `Rc[T]` in the mutable half, `Rc[readonly[T]]` in the const half),
transformed by `_clone_auto_readonly` -- a workaround for an inference gap
(generic inference cannot bind a type parameter to a `readonly[T]`; tracked in
`BUGS.md`).

History: from 2026-02-27 to 2026-10-05 readonly was DEEP through a `Ptr`
field (a `Ptr[T]` field read through a readonly receiver became
`Ptr[readonly[T]]`), with an `unsafe_interior_mutable[Ptr[T]]` field marker to
opt bookkeeping pointers back out. Everything else (params, locals, elements,
spans) was already shallow, and const inference had to follow pointers to
match the field rule. The marker is retired: on a `Ptr` field it is an error
(it is redundant), and the name is reserved for an inline field that stays
mutable through a readonly owner (a C++ `mutable` member, TODO.md).

## The return type is the contract

A body's declared return type is exactly what its signature hands out; it is
never projected from the receiver's const-ness. `-> A` returns a mutable `A&`,
`-> readonly[A]` a `const A&`, element by element for a tuple
(`-> tuple[readonly[A], B]` is `std::tuple<const A*, B*>`). A nullable result
`X | None` follows exactly the rules of `X`: `-> tuple[readonly[A], B] | None`
is `std::optional<std::tuple<const A*, B*>>`, an unmarked
`-> tuple[A, B] | None` takes the bare twin's per-element error, and an
`@auto_readonly` or `@property` result marks it per element, as the bare tuple.

- An explicit `@readonly` method returning a pointee at `-> A` emits
  `A& get() const`.
- A readonly method returning its OWN storage at a mutable return type is an
  error: `self.own` is `readonly[A]` there, and it does not fit an `A`
  (*Cannot return readonly[A] at mutable return type 'A'; declare the return
  as 'readonly[A]'*). The same holds for a readonly callable returning a
  parameter's storage. A tuple is judged element by element, a whole tuple
  field and a tuple under an Optional included (*Cannot return readonly[P] as
  tuple element 0 at mutable return type 'tuple[P, int32]'; declare the
  return as 'tuple[readonly[P], int32]'*).
- The rule is the same whatever makes the method readonly. Where the source
  does not spell `@readonly`, the error says why: `def __neg__(self) -> V:
  return self` is *... at mutable return type 'V': '__neg__' is implicitly
  readonly; declare the return as 'readonly[V]'*; a frozen class's method
  *'start' is readonly in a frozen class*; a `@pure` one *'get' is readonly as
  @pure*. A value readonly on its own account (a readonly global, a call's
  `-> readonly[V]` result) gets no reason. The author writes
  `-> readonly[V]`, `-> Own[V]` for a fresh or copied value, or
  `@readonly(False)` on a method that hands out writable storage. A mutable
  object that is not the receiver's or an operand's (a module global, a value
  of a global container) returns at `-> V` as a writable `V&`.
- A member narrowed out of a readonly union (`if isinstance(u, A)` over
  `u: readonly[A | B]`) is `readonly[A]`, as a narrowed readonly Optional's
  inner is: it returns at `-> readonly[A]`, and at `-> A` it is the same
  error. Returned through a select or an alias it still loses the readonly
  (`BUGS.md#narrowed-readonly-member-loses-readonly`).
- A method returning a writable borrow of its own storage never gets the
  receiver write fact `receiver_unwritten`: the return marks its receiver
  written in the body's facts
  (`BUGS.md#frame-loop-returned-borrow-counts-as-write`; MIR owns the
  fix); one returning a pointee can. The fact otherwise follows the
  body for every method a declaration does not decide (consuming,
  `@readonly(False)`, a `@dynamic` override, an `@auto_readonly` mutable
  clone): constructors, in-place operators and accessors included.
- The only results that follow the receiver are the declared ones: an
  `auto_readonly[...]` marker, the implicit `__deref__` / `__getitem__` /
  `__span__` pair, a `@property` getter, and an `@auto_readonly` method with no
  marker in its result, whose reference result is marked whole. The const
  clone's own declared return carries the readonly, so the return rule holds
  in both clones. An unmarked part of a mixed result (`T | Span[auto_readonly[T]]`)
  returning the receiver's storage is an error in the const clone, and the
  fix names the marker (*mark that part 'auto_readonly[T]'*), never the
  clone's readonly projection.

**One fact: declared result access.** Whether a call's result is readonly is
read off the callee's declared return (`typesys.declared_result_readonly`),
nowhere else: sema types the call with it (so a write through it is a
located error), the signature renders it, and every binding -- a local, a
pre-declared or hoisted local, a `with` / walrus / `match` / closure /
`@error_return` binding, a tuple capture, a returned borrow's escape -- reads
it. The one other source of a const result is the receiver: a callee that
declares its whole result as following the receiver
(`typesys.result_follows_receiver_root`) is bound const where its receiver is
emitted const, since C++ picks the const clone; a bodyless native accessor
that declares a receiver borrow (`list.__getitem__`, `dict.get`) follows it
the same way.

**Per-component following.** Which parts of a result follow the receiver is
decided where the markers sit, in `_clone_auto_readonly`
(`typesys.auto_readonly_components`, stamped on both clones as
`following_components`): the whole result, a `Ptr` pointee, a `Span` element,
a tuple element, a union member. A marker on a part that holds no reference
at the call's specialization is inert (`typesys.following_components`). What a
call lends of its receiver is consumed by the call (a handle,
`typesys.receiver_lends_handle`) and the loan machinery, never by a binding
site: a handle's referent demotes the receiver at the call, a reference loans
the receiver to whatever binds the result (see "Usage-dependent receiver const-ness").

The two clones of a pair whose whole result follows the receiver are ONE
callable for THIR and MIR: they publish the receiver-neutral result
(`typesys.receiver_neutral_return`), and each call binds its access at its
own receiver (`call_contract.call_result`). A pair that differs below the
whole result (a component marker) is two callables.

## Future Roadmap

1. **`@readonly` desugaring** -- rewrite as wrapping all param types with
   `readonly[T]` (and optionally return type)
2. **Protocol-level readonly contracts** -- `Sized.__len__`,
   `Sequence.__getitem__` etc. marked readonly in protocol definition;
   conformance checking ensures implementations are readonly
4. **Automatic inference** -- deduce readonly from method body when provable
5. **Escape analysis** -- track readonly references through containers for
   sound narrowing preservation
