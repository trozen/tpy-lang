# New THIR, MIR and C++ printer -- Design

**Status (2026-12-24): model, structure and route agreed; a throwaway prototype ran; the old pipeline is deleted on branch
`new-thir` and nothing stands in its place yet: every program stops in `tpyc/backend.py`.** It is to replace today's lowering (`tpyc/thir/lower/`), THIR, MIR and C++ printer, on trial: the checkpoint in "The route" decides whether it
goes on. Sema stays and gains the facts it lacks. Building starts on the user's go.
Today's IRs are described in [IR_DESIGN.md](IR_DESIGN.md).

**Prototype.** Python through today's sema to C++ and LLVM, compared with CPython. No program needed a new node. Of 60 programs
written without knowledge of the model, on their first run: C++ 36 right and none wrong, LLVM 35 right and one crash,
today's compiler 15 right and 4 different (41 do not build). The rest used a type or function the prototype lacks (17), are
refused by today's compiler too (5) or hit prototype bugs (2). Real library code (`heapq`, `bisect`, the date parsing) is
right on both. Not tried: threads, most native bindings, the interop boundary, most of the library.

**Goal.** Each decision is made once: sema publishes facts, a small THIR states the operations, MIR decides lifetimes,
saved operands and storage, and the printers choose only the spelling. The IRs serve three outputs: C++, Wasm, and
binaries through LLVM.

## Structure

Five packages of one uv workspace, each with its declared dependencies and one public interface (`__init__.py` with
`__all__`; private modules start with `_`). Users still install one `tpy-lang`. [68]

| Package | Holds | May use |
|---|---|---|
| `tpy_thir` | data: THIR nodes, types, checker, text form | nothing |
| `tpy_mir` | data: MIR nodes, and `MirResult` per function | `tpy_thir` |
| `tpy_lower` | sema -> THIR | `tpyc` (sema), `tpy_thir` |
| `tpy_analyze` | THIR -> MIR and `MirResult` | `tpy_thir`, `tpy_mir` |
| `tpy_cpp` | THIR and `MirResult` -> C++ | `tpy_thir`, `tpy_mir` |

- `tpyc/` keeps the parser, sema and the driver. `tpyc/backend.py` is its only file that knows the new packages;
  `tpy_lower` reads `tpyc` in one file. LLVM and Wasm come later as packages on the two data ones.
- A package's tests run in an environment that holds only its declared dependencies, so an undeclared import fails.
  `tpy_lower`: its THIR runs in an interpreter and is compared with CPython; `tpy_analyze`: THIR in, results out as text;
  `tpy_cpp`: THIR and results in, C++ out.
- THIR is checked at the handover; a missing result is an error. A part never works around another part's gap: the part that
  owes the fact provides it. `tpy_cpp` reads no MIR nodes.
- A new dependency between packages, or a change of the node set, is the user's decision. File sizes are looked at after
  every slice.
- Known limits: Python lets a private module be imported; `tpy_lower` can reach the driver, since it shares `tpyc/` with
  sema.

## The route

- **Fork** [63]: branch `new-thir`, pushed, starts at the commit that adds this document, after the 0.8.0 release; its
  first commit deletes the old lowering, THIR, MIR and printer. Work happens on short branches, each through the same review
  steps as on master, then added as one commit; the user looks at the programs that work and their C++ at the end of each
  slice [69]. Master is merged in regularly; nothing goes back before the switch.
- **Meanwhile on master** [58]: sema, binder, macros, library and runtime go on. The old lowering, MIR and printer get
  only regressions and bugs that block somebody.
- **Slices** [60], with the real library from the first day: (1) small programs; (2) several modules, a class bound to C++,
  compile errors; (3) `*args` of objects, return through `with` / `finally` in generators, `return` in `async with`;
  (4) what the 500 tests need; (5) the checkpoint. LLVM after it.
- **Facts from sema** [61]: sema decides what a program means, copies included. The lowering only reads; a copy sema did not
  name stops the compiler with an error. A missing fact is added to sema first, on master.
- **Equal to today** [62]: the same output and panics; what compiles today compiles; the same error on the same line, except
  "not yet supported by C++ code generation"; no more copies or allocations unless approved. C++ text and MIR's warnings may
  differ. Exception: 67.
- **Checkpoint** [62]: 500 tests drawn at random and frozen before any code. Of 400 that run, at least 360 right with memory
  checks on and none silently wrong; of 100 refused, at least 90 with the same error. Otherwise the branch is dropped. The
  switch itself needs the whole suite.
- **Tests** [66]: each package alone (seconds); language tests on a small test library (about a minute); the tests that
  already work, before each merge; the full suite at checkpoints. Today's tests are consolidated after the switch.
- **Runtime and library** [65]: today's, unchanged until the switch, except `print`, which becomes a macro on the branch [59].
  A new kind of binding declaration is the user's decision. Later: bindings for Wasm / LLVM and code chosen by target.

## How a shape is designed

THIR serves C++, native code and Wasm alike, so a shape is never designed backwards from the C++ it should print. In this
order: (1) what it means in Python, order of evaluation included; (2) which general rule covers it; a shape no rule covers is
a gap in the model, discussed as one, never closed by stretching a node or by a choice in a printer; (3) what THIR says;
(4) what MIR and each of the three outputs need from it; (5) the C++, last, with its cost measured against today's on several
bodies and element types, `str` included.

## The library in THIR [71]

1. THIR names a library function by its declaration, never how it is done: `call list.append(&xs, a)`. Each output finds its
   own implementation from the declaration. For C++ that is today's `@native` / `@cpp_template`; for native code and Wasm,
   later, today's runtime behind C functions or a body written in TPy. No C++ text on a THIR node.
2. What a native function does is in its declaration (`transient=`, `args=`, `result=`; not `@pure`, which goes away), by one
   rule for ours and the user's; no part of the compiler knows a library function or a container by name. Not declared: it may
   change anything. `transient=True`: its own C++ touches only its arguments and keeps nothing, and it runs no Python code
   except what it is passed. MIR reads that code (the methods of the classes in the argument types, destruction and fields
   included, and functions passed in) and counts all of it, each with exactly what it changes; nobody lists which native
   function runs which method. "May raise" cannot be declared yet. [75]
3. Arithmetic and comparison of numbers belong to the language: `Op`, with its checks named. In today's library the check is
   hidden in C++ text (`::tpy::add_check<int32_t>`), where only the C++ output could use it.
4. A type may declare a faster way to do the same thing, and an output uses it when it can. Two exist: `NativeIterable` (walk
   the elements without `__next__`) and `element_access=` (index without a check, once sema proved the index in range).

Loops [72]: `for x in xs` never costs more than today's loop, in any output. THIR has the one `ForEach`; the C++ output prints
`begin` / `end` for every type declared `NativeIterable` and steps with `__next__` only for the others. Always stepping with
`__next__` was measured 14-16 times slower on `list[str]` (each step copies the text) and about 4 times slower at `-O0`. A
container changed during its loop is a warning, never a run-time check, and only where the compiler can name the change: which
line adds to or removes from it. An unknown call gives none. A function that is wrong only when it gets one object twice
(`extend(a, a)`) is warned at that call. The loops this leaves silent are a tracked gap in "safe by default". [76]

`for i in range(..)` is the one named exception to "no library name in the compiler" [74]. One place in the lowering asks
whether the function sema resolved is the builtin `range` and writes the counting form of `ForEach`, "count from a to b by s"
(a step of 0 raises `ValueError`). MIR and the outputs know only the counting loop; comprehensions and generators are ordinary
loops before that check; any other use of `range` is an ordinary value. A test keeps it to that one place. Walking `Range`
like a container was measured 2-11 times slower than today's counting loop.

## The model

Numbers in brackets refer to the decisions below; "MIR's answers" are what `MirResult` holds. `[detail]` marks a rule filled in while writing the model down.

Python source -> sema -> lowering -> THIR -> shared steps -> { C++ printer (THIR + MIR's answers) ; MIR -> LLVM / Wasm }
THIR says what the program does: no C++, no lifetime. [28]

### Types (THIR's own, translated once from sema's) [19]
Fixed ints, floats, bool, str, bytes, int (big), unit; Optional, Union, Tuple; Class with type arguments (list, Box ... are
classes); `Ref(t, readonly)`; `Param T`; `Borrowed(T)` (the value at a value type, else a reference); any exception (`Exc`);
Callable; a @dynamic protocol. Ref composes inside Optional / Union / Tuple. [11a, 46]
- Value types (numbers, bool, str, bytes, big int, user ValueType classes, tuples per element) are READ: the value at that
  moment. For str / bytes / big int MIR picks the storage: a view when nothing can change the original while it is in use and
  it lives long enough, else (or unsure) an own copy. A user value type has no view, always a plain copy. A tuple element
  behaves exactly as its scalar. [35]
- Parameter and return forms depend on the type alone, never on bodies or analysis: str -> string_view, bytes -> BytesView,
  int -> const BigInt&, `-> str` owned, a user value type by value. [35]

### THIR nodes (31)

| Place (6) | Meaning |
|---|---|
| `Local`, `Global(name)` | a variable of the function; a module name [31] |
| `Field(p, name)`, `Elem(p, i)`, `Payload(p, alt)` | a part of a place: a field, a tuple element, an Optional / Union member |
| `Pointee(value)` | follows a known `Ref`, never calls; refused on a bare `T` [18] |

| Value (12) | Meaning |
|---|---|
| `Literal` | a constant, or a function used as a value |
| `Read(place, read / move)` | the value at that moment, or a move out of the place |
| `Borrow(place)` | always a reference, a number included; its `borrowed` form on a `T` place gives `Borrowed(T)` [detail] |
| `Copy(borrowed value)` | a second changeable object: reference types and Optional / Union / Tuple holding them [19] |
| `Op(op, args, checks)` | built-in arithmetic and comparison, with its checks |
| `Logic(and / or)` | true / false only; `a or b` giving an object is `Block` + `Choose` |
| `Call(target, type_args, args)` | see the targets below [30] |
| `Construct` | a class from ready fields, a tuple, or a fixed `Array` |
| `Convert` | wrap, inject alt, widen, as a @dynamic protocol, as a base, as Callable, downcast after `Is` |
| `Is(value, alt / class)` | which member or class a value has |
| `Choose(c, a, b)` | one of two values |
| `Block(stmts, value)` | statements, then a value |

| Statement (13) | Meaning |
|---|---|
| `Store(place, value)`, `Clear(local)` | assign; end the binding (`del`) |
| `ExprStmt(value)` | compute and discard |
| `If`, `While`, `ForEach(local, iter, next, body)` | |
| `Switch` | on a whole number, an enum or a union [23] |
| `Break`, `Continue`, `Return`, `Yield` | |
| `Raise(value / current)`, `Try(body, handlers, finally)` | thrown and returned errors alike [24] |

A statement stands inside a value only within Block, never an await / yield: the lowering splits those expressions. [46]

Rules
- Call targets: Fixed(function), Proto(T, protocol, method), Dynamic(protocol or overridden method), Indirect(value). A
  user's `__init__`, `__deref__`, `__copy__`, `__str__`, `__iter__` is always a visible Call. Arguments complete, positional.
- Copy of a class with its own `__copy__` is refused (write the Call). Nested copies, and == / hash / str of Optional / Union
  / Tuple, are one generated function per type, made by a shared step. On T it stays Copy; a read at a value type. [19, 46]
- Order: left to right; a read takes the value at that moment. The lowering saves nothing, does no alias analysis. Where
  Python's order differs (`xs[i] = v`, keywords) it writes hidden locals, from syntax alone. [21, 30]
- `d[k].n += f(d)`: the target object is looked up once, first, and held as a borrow; then the old value is read; then the
  right side; then the store. A user get / set pair: two Calls, receiver and key once. [47]
- The callee is the first operand (`d.f(d.replace())` calls the old f). Unpacking secures every right side before the first
  store. `__init__` takes the not yet built self (so does `super().__init__`); its stores run in source order. [13, 21, 38]
- A fresh value where a reference is taken: a hidden local, `block { _h = ...; => f(&_h) }`, at that place. [20]
- One Raise / Try for thrown and returned errors; the class decides. A returned error is caught only by its own name, else
  declared by the function, else refused; `except Exception` / bare `except` catch thrown ones only; both kinds of handler may
  stand in one Try; finally runs for both. Bare raise only inside a handler. Loop else = hidden flag. A ForEach ends when its
  `__next__` raises StopIteration (that call only). [24, 42, 46]
- `with` = Try, a catch-all handler, one hidden handler per error the body can return (`__exit__` always gets the error), and
  a finally guarded by an "exception seen" flag. [detail, 42]
- Refused before THIR: reading a possibly unset name (also `e` after its handler), non-constant defaults, a field without
  default constructor set outside the leading section of `__init__`, a visible move of a started frame. [41, 44, 46]
- Module code is an ordinary function, every module name a Global, run once ("already ran" check); import = a call. [31, 46]
- Closures: a class with a field per capture and `__call__`. Used only inside its function and the variable is reassigned:
  it refers to the variable: `b` is then a `Ref Box` local over hidden owning locals, the capture a `Ref(Ref Box)`; a str /
  bytes / big int captured so always owns. Escaping: its own copies, warned; `nonlocal` refused. `nonlocal` rebinding an
  object is refused in both; numbers work locally. [32, 43]
- Async: `await` = loop { poll the inner; ready -> its value; Yield; if cancelled: clear the flag, inner.cancel() once;
  not taken (the inner one already finished) -> raise CancelledError here }. The flag is also checked on resume. Cancelled
  before the first step: the body never runs.
- Generator and coroutine bodies become a class in a shared step AFTER MIR's answers: only locals needed after a stop
  become fields. A started frame does not move (else a run-time stop). [33, 36, 41, 45, 48]
- A stored Callable is one shared function object (a counted handle, still a value type): a copy shares, the old function lives
  while someone holds it. Kept inside the handle, without allocation, when it captures nothing or a little that nothing can
  change; else allocated once, plus what its captures copy. `Fn` stays a template parameter. A function that returns an error
  is refused as a Callable, `Fn` or @dynamic method: the annotation cannot say it; wrap it. [51, 55, 56]
- A name declared as a base class and bound to a new subclass object refers to a hidden local of the object's own type. A
  field holds exactly the base part, as sema allows today. [52]
- A generic `-> T` that returns a new object is refused where `T` is a class (`-> Own[T]`), as its concrete twin. [detail]
- Overloads are picked by sema; a generic body may not call an overlapping overload set with a T argument. [10]
- A list literal makes a fixed `Array` of its elements; if its settled type is a list, the array is given to that class's
  constructor: `call list.__init__(construct Array[A, 2](a, b))`. `[]` is the constructor without arguments. Sema picks and
  checks the constructor from the settled type, never through the name `list`, and records it. `Construct` itself never runs
  library code or allocates. Building the elements directly in the container's memory is a faster way the class may declare
  later (rule 4). `set` and `dict` are open: CPython starts hashing a large display before all elements are evaluated. [73]
- A partly moved tuple is taken apart first. Half-built object: finished fields destroyed,
  its `__del__` not run. `print` is expanded by a macro. [30, 46]
- The compiler knows no swap: `a[i], a[j] = a[j], a[i]` on classes copies, warned. [38]

### Numbers and answers [26]
Every statement and value has a number unique in its function, not part of equality, kept by rebuilding steps and concrete
copies; MIR nodes name the THIR number they came from. Nodes are never modified. Answers = one table per kind, one owner,
filled once; a missing answer is an error.

### MIR [26-29, 34, 36]
Shares THIR's types, places, Store and values (operands only a read or a literal). Own: blocks; goto, branch, switch (also on
an exception's class), return, fail(_e); Invoke(into, Call | failing Op, ok -> bb, returned _e -> bb, thrown _e -> bb);
suspend(value, resumed -> bb, abandoned -> bb), which counts as an unknown call; drop. `_e` is an ordinary object in a
hidden local; `except E as e` borrows it.

Passes, each once per function (recursive functions: summaries repeated until they settle [detail]):
 1. what may refer to what, with per-function summaries; what a `__del__` / `__move__` may link counts by type, wherever it
    runs; Ptr and Span carry references; a view of a str never lengthens the life of its source;
 2. each object's life = innermost statement or block holding every point where it is used, directly or through anything that
    may refer to it (which, with a `__del__`, counts as a user until destroyed); then drops are placed exactly where C++
    destroys: a named local at the end of that block, last declared first, a temporary at the end of its statement (or the
    block, when still referred to; a condition is its own statement). Objects of a block end in the reverse order of
    their creation (one whose first store cannot declare it is created, empty, at the block's start), globals too; nothing is
    reordered, and a `__del__` that may read an object already destroyed is warned. Same point in all outputs. An owner whose
    part was moved out ends part by part without it (never a class with its own `__del__`); [34, 54]
 3. effects per function, drops visible (globals included; may raise);
 4. operands to save: a later one may write what an earlier reads, an earlier one what a later reads, or both have visible
    effects / may raise; unsure = yes. Saving a class operand is never a copy: it stays a reference, warned.
Other answers: set certainly / maybe / not at a point, also fields of self in `__init__` [detail]; what continues after a
`finally`; view or own copy per str / bytes / big-int local. [35, 46]
Loops refill one slot: build the new object aside, destroy the old, move the new in; a failed build keeps the old. [39]
Unknown calls (native, Dynamic, Indirect): may change anything mutable they can reach and any global; may keep what the types
allow: not warned at the call, and no life is lengthened for it; a native that keeps an argument declares it. Warned instead
where a function that stores a plain borrowed parameter somewhere lasting becomes a Callable or a @dynamic object; `Ptr[T]`
in both signatures says it. [20, 30, 40, 53]
A call that replaces or destroys something it was given, or reached through it, and uses it after that is warned at the
caller; two different known element numbers never clash (the element parameter is a declared fact). [40, detail]
Generators: creating, advancing and dropping one have summaries from its body; what it keeps is secured at creation; its
fields = what the resumed or the abandoned path needs, handled and pending errors included. The summary also says what the
frame still refers to at a stop: whoever changes that and resumes it is warned; async across functions is not. [36, detail]
Warnings, never errors for now, no object copies, no extended lives: a borrow used after its object was replaced or ended (a
warned program may then touch freed memory; which become errors is decided once, nearer 1.0). Copies saving str / bytes / big
ints, and Converts that allocate, are reported only in `@noalloc` functions. [39, 40, 46]
Which stores share a slot, the declaration order and the refill drops are answers too, for both outputs. The finished form
(drops, set flags, one local per stored object, saved copies) goes to LLVM / Wasm.

### C++ printer
Reads THIR plus the answers, decides nothing about lifetime, order or what follows a finally. Each named local in the block
MIR chose, a temporary in its statement. Returned errors: std::expected + goto to the handler; thrown: throw / catch; one
finally for both. Closures and frame classes stay inside their function's body unless the header needs them. [24, 32]
Generics: ONE shared template with helpers choosing by type; MIR's combined answers say what can happen, the careful one holds
for every type, LLVM's concrete copies use the same. Answers are stored per type. No specializations for now. [37]
A `T` that is itself a union, or already a member, at `int32 | T`: THIR keeps the conversion into `T`; the helper and the
concrete-copy step map it member by member, by one rule. [detail]

## Decisions

In short form; a later number amends an earlier one. Points 0-2a, 8 and 10-13 were agreed on 2026-12-20, 18-48 on
2026-12-21, 51-56 on 2026-12-22. Missing numbers are about running the prototype.

**Direction**
- **0** The set of THIR nodes is agreed before any code; a new kind needs approval. Details of a node are ordinary design.
- **1, 11a** THIR says the operation and who owns the value, with no C++ in it. Ownership is in the type: `Ref` composes
  inside Optional / Union / Tuple, and every borrow or copy is a node.
- **1a** One shared THIR; the C++ printer reads THIR plus MIR's answers; LLVM and Wasm are generated from MIR. Departs from
  IR_DESIGN.md, which planned C++ from MIR too.
- **2a** A construct gets its own node only if the C++ would be clearly worse without it, or two targets have a direct
  equivalent.
- **8, 28** Prove it with a prototype first: hard cases on paper, then programs on C++ and LLVM compared with CPython.
- **16** If the pipeline is replaced, there are never two in one tree: a branch deletes the old one first, master keeps the
  old one frozen, and the switch is one merge on a bar agreed beforehand.

**Language**
- **10** A generic body may not call overlapping overloads where a `T`-dependent argument reaches the overlapping
  parameter. Overlap is read from the declarations. Its own sema unit.
- **11c, 37** A generic prints as ONE shared C++ template with helpers that choose by type; where types differ, all get the
  careful answer. Versions for one type may come later, never in a header.
- **11d** One `for` loop in THIR, always `__iter__` / `__next__`; no list special case. What C++ prints: 72.
- **12, 34** An object is destroyed exactly once, never while in use. The moment is not a language promise, but all outputs
  use the same one: where C++ destroys.
- **13, 21** Operands run left to right, as in CPython. The lowering saves nothing; MIR says what must be saved.
- **35** A value type is read like a number. MIR picks a view or an own copy for str / bytes / big int; a user value type is
  always passed by value. Parameter and return forms depend on the type alone, so the ABI is stable.
- **38** The compiler knows nothing about swaps: swapping two class elements copies, with the ordinary warning.
- **39** A loop refills one slot; an earlier round's object still in use is a warning, `copy()` is the fix. Which lifetime
  warnings become errors is decided once, nearer 1.0.
- **40** (replaces the warning in 22) An unknown call may change anything, so str / bytes / big-int operands are saved
  before it. Such copies are reported only in `@noalloc` functions.
- **41** A started generator or coroutine does not move: an error where visible, else a run-time stop. No automatic heap.
- **42** A returned error is caught only by its own name; `except Exception` catches thrown ones only. Both kinds of handler
  may stand in one `try`; `finally` and `with` run for both.
- **43** A local closure refers to the variable when it is reassigned; an escaping closure copies, warned.
- **44** A field whose class has no default constructor is set in the leading section of `__init__`. An anonymous union
  member is the known way to lift this later.
- **45, 48** Cancelling an `await` follows CPython: the cancel goes to the inner awaitable once; if that has already
  finished, `CancelledError` is raised at the outer `await`; a coroutine cancelled before its first step never runs.
- **51, 56** A stored `Callable` is one shared function object, as in CPython. No allocation for a function without captures
  or with a small unchangeable one; a captured string or list costs one when only passed and two when kept, copies none.
- **52** A local declared as a base class keeps the whole new subclass object; a field keeps the base part, as today. Later, in
  sema: refuse it in fields and containers.
- **67** A `Box` / `Rc` / `Arc` of a subclass converts to one of its base only where the receiver takes ownership or the value
  is new. `show(c)` with `c: Box[Circle]` and a borrowing `Box[Shape]` parameter is an error: pass `c.get()`, or declare `c`
  as `Box[Shape]`. Today it moves `c` out at its last use.
- **55** (follows from 24, 35, 42) A function with a returned error is refused as a `Callable`, `Fn` or @dynamic method.
- **71** (2026-12-23) How THIR talks about the library: the four rules in "The library in THIR".
- **72** (2026-12-23) No added cost on `for x in xs`, ever; a container changed during its loop is warned about, not checked.
- **73** (2026-12-23, replaces the list literal of 46) A list literal is a constructor call on a fixed array; `Construct` also
  builds an `Array`, as it does a tuple. The lowering reads the constructor sema recorded and names no container.
- **74** (2026-12-23) `for i in range(..)` is special-cased, in one place of the lowering; the only such exception.
- **75** (2026-12-23) What a call may change: one rule for all native functions (rule 2 of "The library in THIR"). Of the values
  read before such a call only str / bytes / big int are saved, as in 40; never an object, a list or a dict.
- **76** (2026-12-23) A changed container is warned about only where the change can be named. Warning wherever one is possible
  gave 81 of 207 measured loops a warning (11 with the library fully declared), 2 of them real.
- **47** The target of `d[k].n += f(d)` is looked up once, before `f` runs. If `f` moves or replaces it: a warning.

**Nodes**
- **18** Statements and values are separate kinds. A user's `__deref__` is always a visible Call.
- **19** One `Copy` node. A class's own `__copy__` is a Call; nested copies are one generated function per type.
- **20** Named and temporary objects follow one lifetime rule, decided by MIR.
- **23** `Switch` takes a whole number, an enum or a union.
- **24** One `Raise` and one `Try` for thrown and returned errors; the class decides which.
- **30** One `Call` with four targets: Fixed, Proto, Dynamic, Indirect. `print` is expanded by a macro.
- **31** Module code is an ordinary function; `Global` is a place.
- **32** Closures are small classes, printed inside the function they belong to, not in a header by themselves.
- **33** `await` has no node: a loop of poll and `Yield`.
- **46** (provisional) The small additions: `Clear` for `del`; `Construct` only from ready fields; functions as `Literal`;
  `Is` and `Convert` for subclasses; boolean-only `Logic`; `ForEach` kept for readable C++; floats; await / yield split out
  of expressions; one generated `==` / hash / str per Optional, union or tuple type; today's refusals kept.

**MIR**
- **25, 26** MIR is designed together with THIR and shares its types, places and simple values. Nodes are never modified;
  answers are tables keyed by statement and value numbers.
- **27, 34** Four passes, each once: what may refer to what; lives and drops; effects with drops visible; saves.
- **29** An exception is an ordinary object in a hidden local.
- **36** (replaces 11b) MIR sees a generator's body with a `suspend` step; the frame class is built after MIR's answers.
  Reopened if that step has to work anything out by itself.
- **53** (amends 40) A function that keeps a plain borrowed parameter is warned about where it becomes a callback.
- **54** (amends 34, 37) Objects of a block end in reverse order of creation, as in C++; no reordering, a warning instead.

## Without a reader

Deleting the old pipeline left these in shared files with no reader. They stay until the switch, so that merges from master
stay easy.

**Facts the lowering or MIR will read** (one still unread at the switch goes too):
- Set on `parse/nodes.py` nodes: most of `TruthTest`, `TpyAwait`, `TpyWithItem`, `TpyMatch*`; on `TpyBinOp`, `TpyCall`,
  `TpySubscript`, `TpyForEach`, `TpyFunction` (`genexpr_*`) those about proven checks, async protocols and typed dicts.
- `sema/`: `landings.arg_boundary`; `source_records` (`moves_whole`, `element_moves`, `copies_every_leaf`,
  `copy_permitted`); `binding_ownership` (`site_bind_kind`, `holds_open_result`, `frame_field_ownership`);
  `call_lends.callee_retains_arg`; `aug_hold.holds_by_value`; `init_effects.init_has_effects`.
- `value_category.py`: `call_result_*`, `for_source_is_rvalue`, `for_hands_source_over`; `frame_capture.py`: `capture_*`;
  `typesys.py`: `storage_move*`, `certified_primitive_*`, `passing_representation`; `TypeDef.copy_may_raise`.

**C++ spellings, to delete at the switch** (`tpy_cpp` has its own):
- `typesys.py`: the unread `*_cpp` helpers, `RenderEnv` with `ModuleRenderEnvs`, `qualifying_shadowed_*`,
  `expand_fi_template`, `container_to_str_template`, `placeholder_suffix`, `polymorphic_*`, `member_pointers`.
- `type_def_registry.py`: `record_base_cpp`, `view_owned_copy_init`, `zero_value_of`, `cpp_member_name_map`;
  `frame_capture.param_type_cpp`; `emitted_members.py`: `dynamic_protocol_param`, `frame_struct_is_template`, `receiver_suffix`; `value_category.py`:
  `const_*`, `frame_temp_elem_plan`; `parse/nodes.py`: `TpyAwait.suspension_index`, `TpyReturn.finally_deferred_*`.

## Merging master

Master keeps the old pipeline and its tests, so a merge brings back parts of it:

- Files master changed under `tpyc/{thir,mir,codegen_cpp}/`, `scripts/thir_migration/` and `scripts/mir_coverage/` are
  conflicts of the kind "deleted here": delete them again (`git rm`). `git ls-files` of these directories is empty
  afterwards.
- A new test of master that imports a deleted module: keep what it tests of sema (`tpyc/testing.py` has the compile
  helper), drop the rest.
- A case that now fails on its diagnostics: first find out on master who gives the line. Sema: our front end lost it, a
  defect of the merge. The old lowering or MIR: add it to `tests/lacking_diagnostics.txt`. A line that only moved: correct
  its number there.
- `tests/sweeps/*.expected.json`: a changed verdict is written down only when a commit of master changed it on purpose.
  Never regenerate them to get a green run.
- The reviewer definitions and skills still name the old directories; on this branch the five packages take their place.

## Open

- The import-cycle check judges by where the old printer placed a record's members, in the header or in the `.cpp`
  (`tpyc/header_members.py`). Who owns that rule must be settled before `tpy_cpp` places members.
- `return` inside `async with`: the prototype stopped with a missing answer; slice 3 tests whether 36 holds.
- Later sema changes: 52's refusal; a slice of numbers that aliases its list (`ys = xs[1:]; ys[0] = 5`), CPython copies; a
  class instance turned into a `Callable` is copied without a warning.
- Text given to an `Own[T]` parameter should be moved in; the prototype copies it.
