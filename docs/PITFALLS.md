# Pitfalls

Rules about the language and the generated code that keep being broken past a green suite and
a clean review. A class enters the list on its second hand catch; every entry here has several.
Each states the invariant, a real example -- the source shape, the wrong emit or output and the
right one, self-contained so it stays true after the fix -- and how to check it. A `BUGS.md`
slug trails an example only while that bug is open; the fix removes the pointer and leaves the
example.

`/tpy-fix-bug`, `/tpy-add-feature` and the review agents walk this list; the "Check" line is
what they do, not what they read.

---

## Semantics

### `silent-copy-vs-alias`

**Rule.** A reference type is never copied where CPython would alias. Where TPy semantics make
a copy unavoidable, the compiler warns and the user silences the warning with an explicit
`copy()`. A copy that neither warns nor is spelled is a defect.

**Example.** `V = Box(2)` and `G: tuple[Box, Box] = (V, V)` at module level, then `G[0].n = 42`.
Wrong: `extern std::tuple<Box, Box> G` (owning storage), so `V.n` prints 2 under TPy and 42 under
CPython, with no diagnostic. Right: the form the scalar global `G: Box = V` already takes, a
borrow slot `Box* G`, as the local tuple does -- `std::tuple<Box*, Box*> G{}`, bound bare at
module init; from a MIXED call (`make_mixed(V)` -> `tuple[Own[Box], Box]`) the same tuple of
pointer slots, aimed at the call's value parked in a static as the scalar parks its object.

**Check.** Mutate the object after the boundary (return, yield, param, field store, container
insert, global) and print a field that shows whether the mutation reached the original, under
TPy and CPython. Read-only output is parity-blind. Then read the emitted C++ at the boundary:
a copy constructor, or a by-value slot where the scalar form is a pointer, is the defect.

### `copy-warning-at-wrong-site`

**Rule.** A "copies X" warning fires only where the emitted C++ actually copies, and every
actual copy of a reference type has a warning or an explicit `copy()`. Both directions.

**Example.** `s[0] = z` where `s` is a user class with `def __setitem__(self, index: int32,
value: Data)`. The emit is `::tpy::__setitem__(s, 0, z)`, a by-reference pass, yet the line warns
"copies Data into container; use copy()"; the copy, if any, is the callee's own `self.a = value`,
which warns on its own line. Inverse: `self.u = v` in a constructor with `v: Own[A | B]` used to
warn the same way although the member-init emits `u(std::move(v))`, so a `copy()` written to
silence it would have added the copy the warning claimed (fixed: the warning is projected from the
source record, which moves the parameter).
(open: `BUGS.md#setitem-copy-warning-at-call-site`)

**Check.** For every line under a copy warning, open the emitted C++ at that line and find the
copy construction. A const-ref bind or a `std::move` under a copy warning is the defect; a
`copy()` whose removal would only change the warning is the defect too.

### `tuple-equals-scalar`

**Rule.** A one-element tuple has exactly the semantics of the scalar it wraps (aliasing,
copying, ownership, storage form, view-ness), and an N-tuple has, element-wise, the semantics
each element would have alone. Changing a return type from `Obj` to `(Obj, int)` must not
change how `Obj` behaves.

The same rule holds for a union: each member of `A | B` at position P behaves exactly as `A`
(resp. `B`) would alone at P, so a union member takes the form a tuple element of its type takes
there -- a reference member the `T*` stand-in, a value member held as its scalar is (`int32 | Node`
at a local or parameter is `::tpy::Union<Node*, int32_t>`, never a pointer to an `int32`). A union
of one member is that member (`Node | Node` is `Node`). Changing `x: Node` to `x: Node | int32`
must not change how the `Node` behaves, nor `x: int32` to `x: int32 | Node` how the int does.

**Example.** `def mk() -> tuple[Own[Box], int32]`, then `t = mk()` / `x, k = t` / `x.n = 9` /
`print(t[0].n)`. Wrong: `auto __tup_1 = t;`, a whole-tuple copy the elements then move out of,
so TPy printed 1 where CPython prints 9, with no warning -- the target was tagged owned off the
element's declared `Own` alone, while the scalar twin (`t = mk()` off `-> Own[Box]`, then
`x = t`) asks whether the USE consumes the source and binds `Box& x = t` when it does not.
Right: the same question at the unpack, so a live source is lent element by element
(`&(std::get<0>(t))`) and its elements alias, and only the last-use source moves. Same axis, other shapes: `def f(x: Own[Box])` renders `Box&&` and the body may
move `x`, while the `Own` element of `def f(p: tuple[Own[Box], Box])` (then a
`const std::tuple<Box, Box*>&`) could be neither unpacked, consumed nor written through; `xs.append(v)` at `list[Box]` warns and copies, while at
`list[tuple[Box, Box]]` the literal `xs.append((v, v))` was a hard error, a local `xs.append(t)` an
unsupported-construct reject and only the call result `xs.append(make(v))` warned like the scalar;
`a: str = v` is `std::string_view a = v` while `t: tuple[str] = (v,)` is
`std::tuple<std::string>(std::string(v))`.
(open: `BUGS.md#consume-own-element-of-mixed-tuple`, `BUGS.md#str-tuple-element-local-owned`)
Union: `def get_u(h: Holder) -> Node | int32: return h.u` (a `Node | int32` field holding 5) renders
`return ::tpy::union_convert<::tpy::Union<Node*, int32_t*>, ::tpy::uc::ref_all>(h.u);`, a pointer to the field's int, so `r = get_u(h); h.set_u(9)`
leaves `r` reading 9 where CPython keeps 5 -- and after `h.set_node(42)` it reads the `Node` through
an `int32_t*`; the scalar twin `-> int32` returns `h.n` by value
(open: `BUGS.md#union-value-member-borrowed-from-field`).

**Check.** Wrap the subject in `(x,)` and `(x, 1)` -- and, for a union, give it a second member
of the other kind (`x | Node` for a value, `x | int32` for a reference) -- and diff the variants'
emitted C++ for the subject at the same position: a different storage form, deref, view or move
verdict is the defect.

### `same-construct-every-position`

**Rule.** A construct has the same semantics and the same emitted shape wherever it can appear:
free function, method, constructor, module-level statement, generator body, async body,
comprehension, closure, context-manager body, `try`/`finally`, `@error_return` body, `match`
arm. Across the value shapes too -- scalar, tuple, `Optional`, union, `str`/`bytes`, `Own[T]`,
`readonly[T]`, `Ptr`/`Span`, `Box`/`Rc` -- and across the slot kinds: local, param, return,
field, container element, global (a global cell that diverges is filed against TODO.md's
"Module scope is the body of __tpy_init" design entry, not patched per shape: globals rank
last). And across the SPELLINGS of the construct: bare name,
module-qualified, nested class, aliased import, the result of a macro expansion.
And across the BINDING FORMS of one name -- assignment, unpack, `for` head, walrus, `match`
capture, `with ... as`, `except ... as`: a fact about a variable (its storage, whether it owns)
belongs to the variable's binding record, never to the form that bound it.
And across the ARGUMENT SPELLINGS of one value: name, field, element, property read, call
result, literal, `a or b` / `a and b`, ternary, walrus. `or`, `and` and a ternary pick one of
their operands, so over two existing objects the result is that object, not a fresh value.
The compiler decides each fact once and every position consumes that decision; a position with
its own copy of the logic is where the next divergence lives.

**Example.** `return h.get()` at an `Own[Obj]` return, where `get` returns a borrow. Wrong: a
hard error at the return slot while the same call at an `Own` parameter, a container insert or a
field store only warned and copied; the return position carried a verdict of its own. Right:
one verdict at every owning slot, the warning "copies Obj into owned storage; use copy()" and
the copy, decided where the slot's ownership is decided and consumed by each position.
Binding forms: `mv = "m"` at module level, then `for mv in mk(): pass` inside an `if` with
`mk() -> Own[list[str]]`, then `print(mv)`. Wrong: `std::string_view mv;` pointing into the
loop's temporary list, garbage on print -- "a module variable owns its text" was a flag each
binding form set, and the loop head did not. Right: `std::string mv;`, decided once in the
view-vs-owned predicate from the variable's module-slot fact.
Argument spellings: `ag = walk(la or lb)` with `def walk(it: Iterable[int32]) -> Iterator[int32]`,
then `la.append(5)` and `print(sum(ag))`. Wrong: the `or` was classed as a fresh value, so the
generator frame held a silent copy and printed 3 where CPython prints 8. Right: the frame holds
`la` itself, `walk(((::tpy::__len__(la) != 0) ? la : lb))`, as `walk(la)` would, and the append
warns "Mutation of 'la' while borrowed" as it does for the bare name.

**Check.** For the construct under change, compile the same subject at two positions other
than the one the reporter saw, and at each other spelling of it (`T(x)`, `mod.T(x)`,
`Outer.T(x)`, a call macro that expands to it), and diff the emitted C++ for the subject.
For a fact about a variable, bind the variable by each binding form above and diff its
declaration; grep the change for the fact read or set per form.
For a verdict on an argument ("existing object or fresh value"), pass each argument spelling
above at a plain call and at a generator or async call, and diff the emitted argument.
A difference is the defect. A fix that touches several consuming sites instead of the deciding
site is the same defect in the compiler -- and so is a verdict read off the source spelling
when the lowered node already carries the answer.

### `conditional-operand-evaluates-in-place`

**Rule.** An operand of a conditionally evaluated position -- the right side of `or` / `and`, a
ternary arm, a comprehension filter or element, an `assert` message, the later links of a
chained comparison -- is evaluated exactly when CPython evaluates it, and exactly once. Nothing
of it (a temp, an owned copy, a call, a property read) materializes before its guard has run,
and no operand is spelled twice in the emit to serve it.

**Example.** `(xs.pop() > 0) or take(xs)` with `take(xs: Own[list[int32]])`. Wrong: `auto
__tmp_1 = xs;` declared above the `||`, so the call sees the list before the pop where CPython
sees it after, and the copy is paid when the right side never runs. Right: the temp is created
inside the right operand's own region, after the guard. Earlier hits of the same class: a
container literal and a comprehension as the right operand of `or`, hoisted above the guard the
same way; a chained comparison whose middle operand is a `@property` read, with the getter
spelled twice so it ran twice and out of order.

**Check.** Put a side effect in the guard that the operand can observe (a `pop`, a counter, a
print) and run under both interpreters. Then read the emitted C++ of the statement for a
`__tmp` declaration, a copy or a call above the `||`, `&&`, `?:` or filter it belongs to, and
for an operand expression that appears twice.

### `generic-equals-monomorphic-twin`

**Rule.** A generic body instantiated at `T = X` has exactly the semantics, diagnostics and
emitted form of the same body written with `X` spelled directly. The type parameter is a
placeholder, not a further value shape: a form or ownership verdict taken while `T` is still
unresolved and not retaken at the instantiation is where the twin drifts.

**Example.** `def find[T](xs: list[T], v: T)` called as `find(names, k)` with `k: str` USED to
spell the slot `const std::string&` and buy the caller an owned copy, because `str` and `String`
shared `std::string` and a trait keyed on the C++ type could not tell their parameter forms
apart. Each of the four str/bytes types owns a C++ type now, so `param_val_or_ref_t<T>` at that
slot IS the twin's `std::string_view` -- the fix was to make the two spellings distinct, not to
carry the form beside `T`. The three slots that render CONST (a `readonly[T]` param, a
`@readonly` method's `T`, a constructor's) went with it: they spell `param_val_or_cref_t<T>`, the same
parameter form const-qualified only where it is a mutable reference, because `const T&` binds
neither a view NOR anything a generic BODY could materialize -- there `T` is not fixed yet.
The `T | None` RESULT was the same class: committed to `T*` for every instantiation, it dangled
at a value `T` and did not compile returning the body's own `T | None` parameter; it now takes
the parameter's trait (`opt_val_or_ptr_t<T>`), the twin's value Optional or pointer per
instantiation. Same class, still open: an open-`T` ORDERING compare has no form-neutral render,
so it fails to compile at `T = bytes`.

**One ACCEPTED divergence, decided deliberately** -- the owning-slot copy contract
(`tpyc/sema/own_copy.py`). The twin names the type it copies, once per concrete type; the generic
warns once at its own line in the hedged form (`may copy T into owned storage if not a value
type`), including where the program only ever instantiates it at value types, and does not name
the type at all. That is on purpose: a library author has no instantiation to consult and copyable
is TPy's default, so the declaration is the only place the contract can be stated. `copy()` and a
`T: ValueType` bound silence it; a non-copyable instantiation (`@nocopy`, or a record with
`__del__`) promotes the same line to the twin's error. Do not "fix" this drift back toward
the twin -- see `docs/LANGUAGE_FEATURES.md`, "the copy contract of a generic body". The same
contract covers `max` / `min` / `next` over a protocol-typed source in a generic body (`xs:
Iterable[T]` holds a hedged copy; `xs: list[T]` is the container spelling).
(open: `BUGS.md#generic-own-slot-borrow-call-unwarned`,
`BUGS.md#generic-dispatch-fallback-frozen-at-open-t`,
`BUGS.md#generic-open-t-eq-ill-formed`,
`BUGS.md#generic-tuple-yield-slot-borrow-form`,
`BUGS.md#generic-unpack-relay-borrow-tuple-step`,
`BUGS.md#generic-step-part-alias-yield-rejects`,
`BUGS.md#open-t-head-target-rebind-twin-gap`,
`BUGS.md#generic-hole-at-view-t-keeps-view` -- the concrete body owns a copy, the generic one
keeps the view) The language contract is
`docs/LANGUAGE_FEATURES.md` "Generic Functions".

**Check.** For a changed rule that a generic body can reach, write the monomorphic twin at the
instantiation the case uses and diff the emitted C++ for the subject and the diagnostics; a
different form, verdict or warning is the defect, and a temporary, copy or allocation the twin
does not pay is a different form. Where the corpus spells only the generic,
the twin is a probe.

### `binding-equals-user-function-twin`

**Rule.** A `@native` or `@cpp_template` binding has exactly the call semantics, diagnostics and
emitted form of a TPy function with the same signature: the bound C++ is assumed to have the
signature TPy renders for that function, so a `-> T` result is a reference, `-> Own[T]` a fresh
value, and each parameter takes its rendered form. `@native("f")` and
`@cpp_template("f({0}, ...)")` are the same binding. The contract keywords (`result=`, `args=`)
are information for MIR and the copy and lifetime checks; a keyword or the binding kind that
changes the C++ form is where the twin drifts. What a call accepts, copies or moves comes from the
signature on both sides: a parameter a user function's body only reads may render `const T&` as
an optimization, but its bare `T` still refuses a `readonly` argument; a stub has only its
signature, so a parameter it does not modify is declared `readonly[T]`.

**Example.** A free `@native` function `def get_owner() -> Owner` bound to a C++ function
returning `Owner&`: `a = get_owner()` is copied, `Owner a = ::get_owner();`, while the TPy twin
`def get_owner() -> Owner: return _OWNER` and `@cpp_template("::get_owner()")` both bind
`Owner& a`. `a.n = 2` reaches the owner under the twins and is lost under the `@native`
spelling, with no diagnostic. Right: the `@native` call binds the reference, as its
twins do. Same class, still open: a `result=` keyword picks the C++ result form per call
(a copy at one call of a callee, a reference at another); a `@native @readonly` method returning
`-> Node` acts as an implicit `@auto_readonly` where its TPy twin is refused; a `str` argument to
a non-`@pure` binding demotes views of it to an owned `std::string` the twin does not allocate.

**Check.** For a changed rule a binding can reach, write the binding's user-function twin (same
signature, a body returning what the C++ returns) and its `@cpp_template` twin, and diff the
emitted C++ at the call and the diagnostics; a copy, temporary or form the twin does not have
is the defect.

### `stdlib-type-is-an-ordinary-type`

**Rule.** The compiler knows no stdlib type by name. What a type holds, constructs, moves, copies
or sends comes from a general mechanism -- a TPy class's fields at its arguments, a native's stub
declaration -- so the same type written by a user, as a TPy class or as a `@native` binding of
the same C++, gets the identical answer. The only exception is a language rule that itself
requires the knowledge: a list literal or a list comprehension produces a `list` (and a list
literal may be demoted to `Array`), a dict literal a `dict` -- construction and pending-literal
element-type resolution (CLAUDE.md "THIR and the codegen boundary"). A fact about the type once
it exists (what it holds, whether it is Send, how it constructs or moves) is never one of them. An `is_array(t)` / `is_list(t)` arm in a
fact, or a helper that knows one stdlib type's layout, is a special case its user-written twin
cannot reach (PRINCIPLES #10, #11).

**Example.** Send and default construction of `Array` are answered by per-name arms
(`is_array` in the default-construction chains, Array's TypeDef Send/Sync entries). A user binding of the same C++ type, `@native("std::array") class MyArr[T, N: int]`,
gets the opposite answers for `std::array<NS, 2>` with `NS` holding a `Ptr[int32]`:
`assert_send[Array[NS, 2]]()` is refused (`field 'p: Ptr[int32]' is not Send`) while
`assert_send[MyArr[NS, 2]]()` compiles; `class HoldA: a: Array[NoDefault, 2]` is refused at
`HoldA()` while `class HoldM: m: MyArr[NoDefault, 2]` constructs. Right: both spellings answer
from what the type declares it holds -- the stub states its inline parts, the TPy class has its
fields -- and `Array` gets no arm of its own (BUGS.md#default-construction-rule-mirrors).

**Check.** For a rule that asks what a type holds or can do, write the type twice -- a TPy class
holding the same parts and a `@native` binding of the same C++ -- and diff the verdicts and the
emitted C++ against the stdlib type; then grep the change for `is_<stdlib type>(` arms and
helpers named after one stdlib type.

### `iterating-a-protocol-param-writes-it`

**Rule.** Iterating a protocol-typed parameter calls the protocol's `__iter__`, and
`Iterable.__iter__` is not `@readonly`, so a body that only loops over `it: Iterable[T]` counts
as writing `it` -- while the same loop over `xs: list[T]` does not, because the concrete
`__iter__` is `@readonly`. Every verdict keyed on the callee's own "this parameter is written"
(the argument's form at the call, whether a `readonly[...]` argument is accepted) can therefore
differ between a protocol parameter and its concrete twin, and flips the moment the body gains a
`for`. The caller's const-ness is the one verdict that asks the argument's type instead
(`FunctionInfo.protocol_only_mutated_params` and the call edge's twin members).

**Example.** `def total(it: Iterable[int32]) -> int32` and `def ltotal(it: list[int32]) -> int32`,
both with the body `for v in it: t += v`. The twin renders `int32_t ltotal(const
std::vector<int32_t>& it)`; the protocol renders `int32_t total(T_it&& it)` and keeps `it` in
its own written set (the union `mutated_params`, which the argument's form at the call reads).
What a caller `def f(xs: list[int32])` passing `xs` gets is decided per call since 2026-11-02:
`total` writes `it` only through its protocol, and `list.__iter__` is `@readonly`, so `f` keeps
`void f(const std::vector<int32_t>& xs)`. A design that read the union as "the caller's argument
is written" -- the verdict before that split -- turned every such caller mutable, and one that
assumed "an `Iterable` parameter is read-only" promised the twin's form for every iterated
protocol argument and had to be re-planned once the written verdict was probed.

**Check.** For a design or fix that reads a protocol parameter's written verdict, probe a body
that only iterates the parameter and a body that only calls a `@readonly` method on it, and
state the verdict each gets next to the concrete twin's.

### `cpp-choice-holds-for-every-candidate`

**Rule.** A compiler verdict that changes a choice C++ makes inside a template -- which overload
a plain-name call picks, whether a concept is satisfied -- holds for EVERY candidate C++ could
pick, never only for the one sema expects it to pick. Sema's selection runs before Phase 2 infers
const-ness and does not model C++ overload resolution, so a prediction of C++'s choice is a
parallel implementation that drifts; key the verdict on all candidates instead, so C++'s choice
cannot change the result.

**Example.** `use(p: Feed)` calls `p.feed(xs)` with `Feed.feed(self, x: list[int32])`; the twin
`Twice` has a const `feed(self, x: list[int32])` and a writing `feed(self, x: Sized)` (both
`@dispatch`); `def caller(r: Twice, xs: list[int32]): return use(r, xs)`. With a mutable `r`
C++ picks the writing template and prints `20 1`; rendering the caller `const Twice& r` leaves
only the const overload viable and prints `10 0`, silently. The caller-const rule first checked
only the members the body calls (a const caller then failed the concept, which requires every
member), then predicted the selected overload twice (filtered by return type; by protocol
signature) and missed a writer each time. Right: a member counts as written when ANY same-name
non-consuming overload writes (`ProtocolChecker.protocol_members_on`), so the caller is
`int32_t caller(Twice& r, ...)` and C++ picks the same overload either way
(`tests/cases/protocols/protocol_twin_caller_const_overload`).

**Check.** For a verdict that changes a receiver's or argument's const-ness, form or type at a
template call: list the candidates C++ chooses among (every same-name overload, every member the
concept requires), make a writing / non-matching one of each kind, and confirm the verdict holds
for all of them -- a probe per candidate, not a probe of the expected pick.

### `safety-rules-sound-by-default`

**Rule.** An ownership, invalidation or borrow rule is an allow-list: a value is durable only
when a fact proves it durable, and unknown provenance means own (copy, with the copy warning) or
reject. A rule that owns or rejects only the shapes known to be hazardous is a deny-list, and
every shape it did not anticipate is a silent use-after-free. A precision rule that lets a value
stay a borrow names the fact that proves it (moved vs borrowed, `Final` vs rebindable).

**Example.** A `str` view hoisted out of the block that produced it stayed a `std::string_view`
unless its source was PROVEN block-local. Each review round found another source the rule did
not name -- an alias of a view, a nested subscript, a call result, an `elif` or `except` site, a
`match` capture -- each a view into storage dead after the block. Right: the hoisted slot stays
a view only when every root is proven durable, and owns a `std::string` otherwise; a wrong entry
then costs a copy, not memory safety. An earlier hit: `min` / `max` first returned the operand
itself whenever an operand was an lvalue -- a method read off a temporary, a conditional, a
generator's step all passed -- until the lending verdict became an allow-list of forms that
prove the storage outlives the call (`proven_lend_roots`).
A third, at a borrow `Callable` slot (2026-11): which closure captures count as "state" was
first decided by SEARCHING the capture's type for pointers -- each round found a shape the
search did not name (a record field holding a `Ptr`, a `readonly` view, a `Ptr` parameter, a
tuple-held temporary callable). Right: a capture is state unless `loan_class` proves it holds no
borrow and it holds no class instance, and a call through a callable value whose return the
contract does not cover is refused outright.

**Check.** For a rule the change adds or narrows, list what it treats as durable and the fact
behind each entry. Then probe a source outside every list (an alias, a call result, a nested
subscript, a `match` capture) and confirm the emit owns or the compiler rejects; a borrow of it
is the defect.

## Generated code

### `view-not-copy`

**Rule.** `str` and `bytes` are value types; the view-vs-owned distinction is an optimization,
not a semantics. A borrowed use takes a view (`std::string_view`, `::tpy::BytesView`);
materializing `std::string` or a byte copy where a view would do is a defect. "Would do" is
the one view rule (`docs/LANGUAGE_FEATURES.md`, String Type Semantics): a parameter, a
literal, or a slice / view method / element over a `str`, `bytes` or tuple NAME lends a view;
a field read, a container element, a loop variable's copy and an rvalue tuple's element own,
for both families, so a copy there is the rule and a view there is the defect. `Own[str]` and
`Own[bytes]` transfer nothing, and at a parameter they select the owned form (`std::string` by
value) over the view, so they are idiomatic only where the callee must own the buffer (a field
store), and a case that uses them says why.

**Example.** `def take(s: Own[str])` in a new case, called with a view. Wrong: a `std::string`
built from the argument at the call, a copy the plain `str` parameter would not make. Right:
`def take(s: str)`, a `std::string_view`, unless the callee stores the buffer in a field.

**Check.** Grep for `Own[` on a value type, and for `std::string(`, `std::string ` and
`::tpy::Bytes(` in the emitted C++ of the shape under change; each needs a position where the
type mapping requires owned storage.

### `hidden-allocation`

**Rule.** The emitted C++ heap-allocates only where the TPy type mapping requires owned
storage: a `list`, `dict`, `set` or `bytearray`; a `String` or owned `bytes` that must hold its
own buffer; a `BigInt` outside the small-int range; `Box`, `Rc`, `Arc`; an asyncio `Task`'s
boxed coroutine; a `@dynamic` protocol adapter; a thrown exception.
Everything else in the mapping is inline or borrowed and must stay that way: fixed-width
ints, `char`, `bool`, tuples, records held in fields and containers, `str` and `bytes` at
borrowed positions (views), `Span`, `Ptr`. A hidden allocation is one the mapping does not
call for: a `std::string` built from a view, a container copied to pass or return, a `BigInt`
temporary for a literal or comparison that fits a fixed width, a temporary container built
only to iterate or convert, owned storage in a tuple or optional slot where the scalar slot
would be a view or a pointer. At a design fork, an option that heap-allocates behind the user's
back to make a rare shape work is not a candidate: the rare shape gets a documented reject that
names the explicit spelling (a `Box`, an explicit `copy()`), and the condition for lifting it is
filed.

**Example.** `a: str = v` emits `std::string_view a = v` (free), but `t: tuple[str] = (v,)`
emits `std::tuple<std::string>(std::string(v))`, an allocation plus a character copy per
element, twice for `tuple[str, str]`; `bytes` pays `::tpy::Bytes(v)` per element the same way.
`a < b` on two small `int` values must compare inline payloads without building limb
vectors; floor division, remainder, `divmod`, shifts and bitwise operations also
stay allocation-free when their small inputs produce a small result.
`k in names` with `k: str` and
`names: set[str]` built a `std::string` from the view to hash it, where the container looks up
the view itself.
(open: `BUGS.md#str-tuple-element-local-owned`)

**Check.** Read the emitted C++ of the shape under change for `std::string(`, `::tpy::Bytes(`,
`std::vector<...>(`, `BigInt(` temporaries, `from_str`, `make_`, `new ` and `__tmp` locals;
each must be one the type mapping requires at that position. Where the corpus
does not reach a position, compile a probe and read its emit. For runtime operators,
also inspect the callee: unchanged operator syntax can hide temporary allocations.

### `runtime-template-kind-matrix`

**Rule.** A runtime template is instantiated with every KIND of type the compiler can hand it,
and the corpus reaches only a few of them. A change to one states, before the implementation,
which kinds it must hold for and pins each in a compiled-once self-check
(`runtime/cpp/tests/*.cpp`): for an iteration helper, a container, an inline container (whose
iterators do not survive a move), a runtime view, a self-iterator, a user record whose
`__iter__` returns a separate iterator, one returning a reference (to a member, to `*this` typed
as a base, to a const), one returning an immovable or `@nocopy` value -- each as a temporary and
as an lvalue, in every flavor the factory selects (owning, borrowing, mixed). A green suite is
not evidence for a kind no case instantiates.

**Example.** Making the owning `zip` / `enumerate` / `map` / `filter` movable passed the full
suite four times, and each review round then found a kind the previous code broke: a dict-view
temporary hit a `static_assert` written for user records; a self-iterator's `__iter__` was no
longer called; a class delegating to a base-typed member iterated nothing; a `@nocopy` iterator
returned by reference stopped compiling, because the holder copied what the old code aliased.
Right: `runtime/cpp/tests/test_owning_combinator_move.cpp` holds one leg per kind, and an
ablation of each mechanism fails a named check.

**Check.** List the kinds and flavors the changed template is instantiated with; for each, find
the self-check leg or the case section that instantiates it, and add the missing ones BEFORE
changing the header. Then break each new mechanism in a scratch copy of the header and confirm a
check fails.

### `const-source-const-loop-var`

**Rule.** A loop variable that aliases its source -- the pointer form, `&(*it)` into a `T*` --
inherits the source's const-ness. A const-rooted source (a `readonly[...]` container, a `self`
field under a const-inferred receiver) or a `readonly[T]` element (what sema's auto-readonly flip
makes the DEFAULT for a `*args` pack the body does not mutate) gives `const T*`. The two wrong
answers cost differently: a mutable `T*` is a hard C++ error, and falling back to an owning slot
compiles by copying the element every iteration where every other path aliases -- the
`silent-copy-vs-alias` defect in a second costume, in a cell that is the norm rather than a
corner.

**Example.** `def walk(xs: readonly[list[Node]]) -> Iterator[int32]: for n in xs: yield n.v;
yield n.v` -- a resumable frame, like every generator. Wrong: the frame field `Node* n`
against an advance that yields `const Node*` (g++
`invalid conversion from 'const Node*' to 'Node*'`); equally wrong, `::tpy::frame_slot<Node> n`,
which compiles and copies. Right: `const Node* n = nullptr;`. Same cell from the other two roots:
`def each(self) -> Iterator[int32]: for p in self.items:` with a const-inferred receiver, and
`def sizes(*xs: list[int32])` whose loop over the pack suspends.

**Check.** For an iteration whose source is `readonly`, a `self` field under a const receiver, or
an unmutated `*args` pack, read the loop var's frame field in the emitted C++: a non-const `T*`
is the defect, and so is an owning `frame_slot<T>` the loop's own ADVANCE writes. A
`frame_slot<T>` that nothing in the body names is not this defect -- a loop whose body does not
suspend keeps a block-local loop variable and the frame declares an unused slot beside it
(TODO.md, "Only hoist resumable-frame locals that are live across a suspension"). Then mutate the SOURCE between two pulls and
read it back through the next one under both interpreters -- a const alias shows the change, a
copy shows the stale value, and a read-only body cannot tell them apart.

### `generated-cpp-readability`

**Rule.** Generated C++ is read by the developer and by reviewers. Every `#include` of a
generated file sits in one block at its top -- none appended at the end or scattered between
definitions. A call whose arguments do not fit one line, or a comprehension body, renders one
item per line; a single emitted line should fit an editor width (about 100 columns) -- the
target for long calls and braced lists, not yet the emit (TODO.md, "Break a long
container-literal initializer across lines"). A member-init list with more than one
initializer renders one initializer per line, under a `:` indented one level past the
signature (`emit_prims.member_init_list`).

**Example.** `tests/cases/dict/nested_container_element_printers` declares one nested
`::tpy::ordered_map<std::string, ::tpy::ordered_map<std::string, int32_t>>` literal on a
single line of more than 200 columns.

**Check.** Read the changed snapshot for an `#include` outside the top block, lines far past 100
columns, and one-line multi-item lists the change introduces (a long call or braced list on one
line is the tracked TODO, not a finding against the change).

### `clang-accepts-what-gcc-accepts`

**Rule.** Generated C++ builds with every supported toolchain, clang 19 included, without
warnings. The suite builds with gcc only (the build hosts have no clang), and the nightly's
clang rows are the first place a clang-only failure shows -- a day after the merge. gcc accepts
what clang rejects in three known ways: a definition that needs a type complete before the
type's definition (gcc instantiates templates at the end of the translation unit, clang at the
point of use: a defaulted special member, a by-value return, a member access); an unused
function or friend with internal linkage (`-Wunused-function`, under `-Werror`); a constant or
literal in a condition (`-Wliteral-conversion`, `-Wconstant-logical-operand`).

**Example.** `class Add: children: list[Expr]` with `def __init__(self): self.children = []`,
then `type Expr = Lit | Add`. Wrong: the header defines `inline Add::Add() :
children(std::vector<Expr>{}) {}` before `struct Expr { ... };` -- gcc builds and runs it,
clang 19 fails with *arithmetic on a pointer to an incomplete type 'Expr'*. Right: the wrapper
struct precedes the inline bodies that need it complete. Earlier hits: a generator expression's
frame in the `.cpp` anonymous namespace with an in-class friend `operator<<` nothing called
(clang `-Wunused-function`), and a numeric literal in a truth test rendered bare, `(a || 2.5)`.

**Check.** When the change touches emit order or emitted text (`tpyc/codegen_cpp/`,
`tpyc/thir/emit.py`, `runtime/cpp/`), build with clang 19 only what the change can break: each
case whose generated C++ it alters or adds, and the review's own probes of the changed shapes --
`uv run tpy --cxx clang-19 --rebuild <case>/src/main.py`, one at a time, never the whole suite.
A clang error or warning there is a finding, even where gcc builds it. A change that touches
none of those paths needs no build.

## Diagnostics

### `no-cpp-in-diagnostics`

**Rule.** A diagnostic names Python constructs and TPy types only. The user sees Python, may
not read C++, and a second backend is planned: no `std::`, `::tpy::`, `int32_t`, `variant`,
`string_view`, pointer sigils or C++ header names in message text. A remedy the message names
(`use copy()`, `assign to a local first`) is a spelling that compiles as written: an `Own`
return over an awaited borrow told the user to copy, and `copy(await ...)` did not lower.

**Check.** Grep new diagnostic strings in `tpyc/` and the changed `diag.txt` files for those
tokens; compile the remedy every new message names. `tests/test_diag_text.py` runs the
grep over every committed `diag.txt`.

### `no-internal-names-in-diagnostics`

**Rule.** No compiler-internal identifier reaches the user: AST node class names, sema helper
names, THIR tags, reject-reason codes. Name the Python construct.

**Example.** `main.py:14: error: Unsupported sub-pattern in field binding: TpyOrPattern`
(`tpyc/sema/match.py` interpolated `type(node).__name__`; the line the diagnostic points at
already shows the user what they wrote, so the site now names nothing).

**Check.** Grep the diff for `__name__`, `type(` and `Tpy[A-Z]` inside message strings, and
the changed `diag.txt` files for `Tpy[A-Z]\w+`.

### `reject-valid-python-only-as-documented-divergence`

**Rule.** TPy rejects a program CPython runs only as a documented divergence: either a filed
gap (`BUGS.md#<slug>`) or a stricter-by-design rule recorded in `docs/LANGUAGE_FEATURES.md`.
A rejection with neither is a defect, however the diagnostic is worded. This scopes to
rejections TPy CHOOSES -- a rule of the language; a THIR "this construct is not yet supported
by C++ code generation" reject is a different class (a shape not lowered yet), disclosed by
its own diagnostic text, pinned by the `error_` case that carries it (the case is the
tripwire: it fails the day the shape lowers), and queued for a lowering arm in
`scripts/thir_migration/review/`; it needs no slug.

**Example.** Three `match` rejections landed in one branch as if they were rules, and CPython runs
all three: `case (Dog() | Cat()) as y:` over `Dog | Cat | Bird` binds `y` as the whole subject
and rejects `y.n`; `case A() | None:` over `A | B | None` errors "unsupported alternative in an
or-pattern over a union subject"; `case int32():` on `type Tree[T] = T | list[Tree[T]]` at
`Tree[int32 | str]` errors "'int32' is not a member of union". Each is now a filed gap.
(open: `BUGS.md#or-pattern-as-binding-no-join`, `BUGS.md#or-pattern-none-alt-union`,
`BUGS.md#recursive-alias-leaf-union-member-unnameable`)

**Check.** Run the rejected program under CPython (`PYTHONPATH=lib/cpy uv run python main.py`). If
it runs clean, find the slug or the documented rule; if neither exists, the rejection is the
defect.

### `no-warning-on-valid-code`

**Rule.** A warning fires only where the program has the property the warning names. A
warning on valid code is a defect; a comment explaining such a warning as expected is the
defect with a cover story.

**Example.** `case Dog() | None | _:` over `Dog | Fox | None` warns "non-exhaustive match on
'None | Dog | Fox'; missing: Fox" although an or-group containing a wildcard is a catch-all; the
case comment narrated the warning as the rule.
(open: `BUGS.md#match-exhaustiveness-or-wildcard`)

**Check.** For each warning in the diagnostics of a valid program, decide from the language
definition whether the named property holds; the surrounding comment is not evidence.

## Review rounds

### `review-fix-probed`

**Rule.** A fix written in answer to a review finding states, before it is applied, the shape
the finding names, the C++ or output the fix must produce there, and the nearest shape that
must keep working -- each checked on the current tree, not predicted -- and both shapes land as
test sections. An unprobed fix instruction is a guess about generated code, and the next round
pays for it.

**Example.** A finding: `{c!s:>3}` on a `char` builds a temporary string although the bare
`std::format("{:>3}", c)` already matches CPython. The fix "drop the string conversion for a
char under `!s` with a spec" was applied without a probe; `{c!s:.2}`, the neighbour it traded
away, then failed the C++ build (`std::format` refuses a precision on `char`), where CPython
prints `x`. The probed fix keeps `std::format("{:.2}", ::tpy::__str__(c))` for that neighbour.
The same branch lost a second round the same way: an f-string `None` arm keyed on the type
instead of the literal skipped evaluating `f"{mk().n}"`.

**Check.** For each item a review round applied, find its test section and the section for its
nearest neighbour shape in the round's commit; an item without both is unverified.
