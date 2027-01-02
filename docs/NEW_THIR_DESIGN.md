# New THIR, MIR and C++ printer -- Design

**Status (2026-12-30): model, structure and route agreed; a throwaway prototype ran. On branch `new-thir` the old pipeline is
deleted. Built: the two data packages, `tpy_thir` and `tpy_mir`; of `tpy_lower` the declarations of functions and classes,
and bodies over `int`, fixed-size integers, floats, `bool`, `str` and `bytes`, with `while` and loops over `range(..)`,
and with objects of plain classes [116], also with `__del__` and `@nocopy` [119]; `tpy_analyze` and `tpy_cpp` for the same
bodies.
`tpyc/backend.py` runs them one after the other. Everything else in a
program is an error at its line that names it ("compiling a class with a base class is not supported yet").** The checker accepts what
small programs need and refuses the forms that have no rules yet. The pipeline is to replace the old lowering
(`tpyc/thir/lower/`), THIR, MIR and C++ printer, on trial: the checkpoint in "The route" decides whether it goes on. Sema
stays and gains the facts it lacks.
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
`__all__`; `tpyc/test_layering.py` refuses an import of what is inside another package). Users still install one `tpy-lang`. [68]

| Package | Holds | May use |
|---|---|---|
| `tpy_thir` | data: THIR nodes, types, checker, text form | nothing |
| `tpy_mir` | data: MIR nodes, and `MirResult` per function | `tpy_thir` |
| `tpy_lower` | sema -> THIR | `tpyc` (sema), `tpy_thir` |
| `tpy_analyze` | THIR -> MIR and `MirResult` | `tpy_thir`, `tpy_mir` |
| `tpy_cpp` | THIR and `MirResult` -> C++ | `tpy_thir`, `tpy_mir` |

- `tpyc/` keeps the parser, sema and the driver. `tpyc/backend.py` is its only file that knows the new packages;
  `tpy_lower` reads `tpyc` in one folder (`sema/`). LLVM and Wasm come later as packages on the two data ones.
- Inside a package: `model/` the definitions, `queries/` what follows from them, `text/` the text form, `check/` the checker;
  each imports only those before it (`layers.FOLDERS`, tested). `tpy_lower` has no model of its own: `sema/` reads the
  compiler, `declarations.py` builds.
- What a package imports is held to its declared dependencies by `tpyc/test_layering.py`. Tests of `tpy_lower`: what sema
  says of a program and its THIR agree; `tpy_analyze`: THIR in, results out; `tpy_cpp`: THIR and results in, C++ out. Over
  all of them, the cases of `tests/cases/new_thir` compare C++ and output, on a minimal library (`tests/README.md`), and
  `tests/test_new_thir_growth.py` holds the work done to the size of the program.
- `analyze` returns the results, and beside them the MIR nodes, for `--dump-mir` only.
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
  only regressions and bugs that block somebody. What `str` and `bytes` needed of the library, the runtime and sema was
  changed on `new-thir` instead (114).
- **Slices** [60], with the real library from the first day: (1) small programs; (2) several modules, a class bound to C++,
  compile errors; (3) `*args` of objects, return through `with` / `finally` in generators, `return` in `async with`;
  (4) what the 500 tests need; (5) the checkpoint. LLVM after it.
- **Facts from sema** [61]: sema decides what a program means, copies included. The lowering only reads; a copy sema did not
  name stops the compiler with an error. A missing fact is added to sema first, on master.
- **Equal to today** [62]: the same output and panics; what compiles today compiles; the same error on the same line, except
  "not yet supported by C++ code generation"; no more copies or allocations unless approved. C++ text and MIR's warnings may
  differ. Exception: 67.
- **Checkpoint** [62]: 500 tests drawn at random and frozen before any code; one replaced (user, 2026-12-30),
  `panic_range_overflow_positive` by `range_last_step_past_max`: the loop no longer panics. Of 400 that run, at least 360 right with memory
  checks on and none silently wrong; of 100 refused, at least 90 with the same error. Otherwise the branch is dropped. The
  switch itself needs the whole suite, and these closed (user, 2026-12-24):
  BUGS.md#moved-into-local-moved-under-alias, BUGS.md#bool-select-local-moved-under-name,
  BUGS.md#with-target-manager-moved-after-block. No longer BUGS.md#yielded-local-moved-under-consumer (user, 2026-12-31): a
  yielded object is valid until the generator resumes, then the generator may move it.
  And a field of an `Own` parameter is moved at its last use, as on master, in a store, in `return s.text` and in
  `s.text + "!"` (user, 2026-12-30). Those of the function's own objects are; those of `Own` parameters are copied until the
  three bugs above are fixed (user, 2026-12-31; entry 116 and TODO.md "Fields of `Own` parameters").
  And the modules of the library are compiled whole, as those of the user are (user, 2027-01-01; entry 118).
  In one list, what the switch needs besides the 500 tests (details at each place):
  - the whole suite passes;
  - BUGS.md#moved-into-local-moved-under-alias, BUGS.md#bool-select-local-moved-under-name,
    BUGS.md#with-target-manager-moved-after-block;
  - fields of `Own` parameters are moved at their last use: TODO.md "Fields of `Own` parameters";
  - what MIR warns about objects and their ends: TODO.md "What MIR has to catch about objects", and with it
    BUGS.md#loop-field-store-splits-second-name;
  - modules of the library are compiled whole: TODO.md "Modules of the library are compiled whole";
  - the C++ operators of a class are back: TODO.md "Left over from objects in fields and loops";
  - `str(x)` accepts what `print(x)` accepts: TODO.md, the entry of that name;
  - the forms that `print` does not do yet (inside an expression, `file=`, `flush=`, `*xs`): TODO.md "What the `print`
    macro does not do yet"; and BUGS.md#overload-param-type-leaks-into-operands;
  - the first text of a name that gets another object is moved, and a move assignment of `::tpy::Bytes` swaps, both as on
    master or better: TODO.md "Left over from `int` without limit" and "Left over from `str` and `bytes`".

  `scripts/new_thir/run_frozen.py` runs them and gives each a verdict; the tests are
  listed in `tests/new_thir_checkpoint.json`.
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

1. THIR names a library function by its declaration, never how it is done: `call list.append[P](borrow xs, move a)`. Each
   output finds its own implementation from the declaration. For C++ that is today's `@native` / `@cpp_template`; for native code and Wasm,
   later, today's runtime behind C functions or a body written in TPy. No C++ text on a THIR node.
2. What a native function does is in its declaration (`transient=`, `args=`, `result=`; not `@pure`, which goes away), by one
   rule for ours and the user's; no part of the compiler knows a library function or a container by name. Not declared: it may
   change anything. `transient=True`: its own C++ touches only its arguments, keeps nothing but what `args=` marks "stored"
   or the result borrows, and runs only the Python code that its signature shows: creating, copying, moving and destroying
   the values it takes over, changes or returns; the methods its protocols name; functions passed in. Not every method of the
   classes in its arguments: a function that runs others needs a protocol, or stays undeclared. Signal handlers, threads and
   I/O are outside the promise. MIR counts the code that the signature shows, each with exactly what it changes. "May raise"
   cannot be declared yet. Until the library says all this on `@native`, `@pure` is read in one place, the `sema/` folder of
   `tpy_lower`. [75]
3. Arithmetic and comparison of numbers belong to the language: `Op`, with its checks named. In today's library the check is
   hidden in C++ text (`::tpy::add_check<int32_t>`), where only the C++ output could use it.
   What sema recorded decides it, not the types of the operands: a comparison of two numbers, or an operator method of a
   built-in number type (`Level.LOW + a` of an `IntEnum` runs `int32.__add__`). The library does not mark these methods, and
   the C++ text they carry today is not read: changing it changes nothing. `wrap_add` and the like are ordinary calls. [101]
4. A type may declare a faster way to do the same thing, and an output uses it when it can. Two exist: `NativeIterable` (walk
   the elements without `__next__`) and `element_access=` (index without a check, once sema proved the index in range).
5. The built-in types, too, have their C++ names from their classes: `@native("std::string") class str`. A program in THIR
   has a declaration for each of them (`BuiltinDecl`), and no output has a list of its own. [115]

Loops [72]: `for x in xs` never costs more than today's loop, in any output. THIR has the one `ForEach`; the C++ output
prints `begin` / `end` for every type declared `NativeIterable` and steps with `__next__` only for the others, and for a
type that is its own iterator (`SpanIter`): a loop over that one uses it up. Always stepping with `__next__` was measured
14-16 times slower on `list[str]` (each step copies the text) and about 4 times slower at `-O0`. Which loops can go over
the elements themselves stands on the loop, `Walk.direct`, as sema decides it: by the class whose `__iter__` runs, or by the
type of a parameter declared `NativeIterable`. [100] A container changed during
its loop is a warning, never a run-time check, and only where the compiler can name the change: which line adds to or
removes from it. An unknown call gives none. A function that is wrong only when it gets one object twice (`extend(a, a)`) is
warned at that call. The loops this leaves silent are a tracked gap in "safe by default". [76]

`for i in range(..)` is the one named exception to "no library name in the compiler" [74]. One place in the lowering asks
whether the function sema resolved is the builtin `range` and writes the counting form of `ForEach`, "count from a to b by s"
(a step of 0 raises `ValueError`). MIR and the outputs know only the counting loop; comprehensions and generators are ordinary
loops before that check; any other use of `range` is an ordinary value. A test keeps it to that one place. Walking `Range`
like a container was measured 2-11 times slower than today's counting loop.

A counting loop has one form in THIR and one in C++ [110]:

    for i in range(n):              int32_t __stop0 = n;
        print(i)                    for (int32_t i = 0; i < __stop0; ++i) { .. }

    for i in range(n):              int32_t __stop0 = n;
        i += 10                     for (int32_t __i0 = 0; __i0 < __stop0; ++__i0) {
        print(i)                        int32_t i = __i0; ..

    for i in range(a, b, s):        int32_t __start0 = a; int32_t __stop0 = b; int32_t __step0 = s;
        print(i)                    ::tpy::range_check_step_nonzero<int32_t>(__step0);
                                    for (int32_t i = __start0; __step0 > 0 ? i < __stop0 : i > __stop0;
                                         i = ::tpy::range_step(i, __step0)) { .. }

## The model

Numbers in brackets refer to the decisions below; "MIR's answers" are what `MirResult` holds. `[detail]` marks a rule filled in while writing the model down.

Python source -> sema -> lowering -> THIR -> shared steps -> { C++ printer (THIR + MIR's answers) ; MIR -> LLVM / Wasm }
THIR says what the program does: no C++, no lifetime. [28]

### Types (THIR's own, translated once from sema's) [19]
Fixed ints, floats, bool, char, str, bytes, int (big), unit; Union, Tuple; `ClassType` with type
arguments (list, Box, `String`, the views `StrView` and `BytesView` ... are classes); `Ref(t, readonly)`; `TypeVar T`; `Borrowed(T, readonly)` (the value at a value
type, else a reference, a readonly one if so declared); any exception (`Exc`); Callable; a @dynamic protocol. Ref
composes inside Union / Tuple. [11a, 46]
`A | None` is a Union with None as an ordinary member: there is no Optional beside it. A member is there once, also after a
`T` is replaced, so `T | None` at `int32 | None` is `int32 | None`. The C++ forms are the printer's: `std::optional` or a
pointer where one member stands beside None. Where this document says Optional, it means such a Union. [78]
Built: the numbers (`FixedInt`, `Float`, `BigInt`), bool, char, str, bytes, big int, unit, `ClassType`, `Ref`, `TypeVar`, `Borrowed`.
A protocol is written as a `ClassType` too: as the type of a value whose class is hidden behind it (`Iterator[T]`), and as a
bound. The others (Union, Tuple, `Exc`, Callable, @dynamic protocols) have no type yet, and a declaration that needs one is
left out as not supported. So is a declaration for whose meaning THIR has no exact words, so that what is written down is always what sema answers: `Own[..]` or `readonly[..]` inside the type arguments of a class
(`dict[K, Own[V]]`), a readonly parameter that wants its elements handed over (`readonly[Iterable[Own[T]]]`), a parameter
that is lent a value that is never copied (`SpanIter[T]`), a protocol with fields, and the constructor from nothing of a class that has one only
for some type arguments. Not in the code yet are the nodes `FunctionValue`, `Lend`, `Elem`, `Payload`, `Is`, `Switch`, `Raise`, `Try` and `Yield`: each comes with
the step that needs it, together with its rules and tests. The targets `Dynamic` and `Indirect` of a Call are not there yet either. Refused are a call of what a protocol asks for and a
loop over a parameter declared with a protocol.
- Value types (numbers, bool, str, bytes, big int, user ValueType classes, tuples per element) are READ: the value at that
  moment. For str / bytes / big int MIR picks the storage: a view when nothing can change the original while it is in use and
  it lives long enough, else (or unsure) an own copy. A user value type has no view, always a plain copy. A tuple element
  behaves exactly as its scalar. [35]
- Nothing is stored, moved out or handed to a loop target that may change it through a readonly reference. One of two
  references (`Choose`), one of them readonly, is readonly. So is a reference read out of a field of a readonly object, and an
  element that a loop over a readonly container lends, whatever `__iter__` declares. An iterator that a program holds by hand
  has the type its declaration gives, and there `Iterator[&P]` from a `readonly list[P]` is not caught.
- A value type is read, a class with one owner is not: a value class that cannot be copied is moved or borrowed. A bare `T` is
  read only where its `kind` says it is a value type; everywhere else it is copied, moved or borrowed.
- A type parameter, of a class or a function, has a `kind`, sema's answer to what may be put in for it: any type, a value
  type (`T: ValueType`), a class of objects (`T: ReferenceType`), or a number that is not negative (the length of an `Array`).
  A type argument has to be of that kind; a type parameter used as an argument has to promise it. Beside it stands the
  `bound` as declared, a type: a protocol, a class, a built-in type or another type parameter. The two are not one: a bound
  that is a protocol below `ValueType` does not make it a value type, an object of a plain class may be given, and is lent.
  [83]
- A readonly object may be given for `x: T` and for `x: Own[T]`: `T` is then a readonly reference. For a parameter declared
  with a protocol it is refused where the parameter is given the thing itself (`xs: Iterable[Own[T]]`). Where it is only
  lent, `def f(x: Looks)` and `def f[I: Looks](x: I)` are one declaration in THIR; sema refuses a readonly object for the
  first and accepts it for the second, and the checker accepts both.
- Parameter and return forms depend on the type alone, never on bodies or analysis: str and bytes -> the C++ type of their
  view (`std::string_view`, `::tpy::BytesView`), int -> `const ::tpy::BigInt&`, `-> str` owned, a user value type by value.
  [35, 115]

### What sema decided stands in the program [77]
The lowering writes down what sema decided, and the checker looks it up and holds the program against it. The checker never
works out such a fact itself.
- A class: whether it is a value class, and whether it can be copied; for a container a condition on its type parameters
  ("a list can be copied if `T` can"). The kind and the bound of each type parameter.
- A call: the type of its result. For every argument whose parameter wants elements handed over (`Iterable[Own[T]]`), what
  happens to them: nothing, because they are handed over or are values; copied; or it depends on `T`.
- A loop: the type arguments of `iter` and `next`, the type of an element, and whether the target borrows, copies or takes it.
- An operation: its result type, always.

What is checked:
- `Copy`, a plain read and a lent `T` with a type put in all use the one recorded answer about copying; a class with its own
  `__copy__` is copied only by a call.
- A call gives its declared result with the type arguments put in, or a readonly reference to the same: what stands inside
  it is never more readonly. A reference that by the declaration comes from something readonly, or through a readonly field on
  the way to it, is readonly. `new` gives the object being made; without `new` an `__init__` needs an object it may change.
- `iter` takes the walked value and `next` what `iter` gives, by the rule for every argument; they are an `__iter__` and a
  `__next__`. An element lent through a readonly source is readonly.
- An argument says what happens to its elements exactly when its parameter wants them handed over: it is given the thing
  itself, and a step of its protocol gives, for good, what may be an object.
- A bound names only what is declared, with the right number of arguments, and does not lead back to itself. A protocol
  extends protocols only. What it asks for has no body, and `self` there is of the type `Self`, which nothing else may use.
- Only the code of its module stores to a final global, at one place that is in no loop. A value that a global is declared
  with (`GlobalDecl.value`, that of a constant or a class variable) counts as that one store. Of a module only what is final
  is declared with one; a class variable always is. [84, 116, 117]
- What a global, a field or a parameter starts with has its type, and is made of nothing that runs code of the program. A
  field and a parameter read only constants, a global any other that has such a value, and none leads back to itself. [117]
- A class does not contain itself, also not by way of the fields of other classes. [116]
- Nothing is written or moved through a readonly reference. A comparison gives a bool, arithmetic a number.

Not noticed, on purpose: a type argument that does not satisfy its bound, and a wrong number type written by
the lowering. Tests of the lowering compare both with sema. Nor that a function with a result ends
without a `return`: that shows in the blocks of MIR.
The rest is seen by the C++ compiler and the comparison with CPython.

### THIR nodes (34, of them 25 in the code)

| Place (6) | Meaning |
|---|---|
| `Local`, `Global(module, owner, name)` | a variable of the function; a module name, or with an owner a class variable [31] |
| `Field(p, name)`, `Elem(p, i)`, `Payload(p, alt)` | a part of a place: a field, a tuple element, an Optional / Union member |
| `Pointee(value)` | follows a known `Ref`, never calls; refused on a bare `T` [18] |

| Value (15) | Meaning |
|---|---|
| `Literal(value, type)` | a constant |
| `FunctionValue(func)` | a function used as a value: `double` in `apply(double, 3)` |
| `Read(place)` | the value at that moment; the place keeps it. Only for values, not for objects |
| `Move(place)` | what the place holds, taken out of it; never through a readonly reference |
| `Borrow(place)` | always a reference, a number included |
| `Lend(place)` | lends a `T` in generic code and gives `Borrowed(T)`: with a value type put in it is a `Read`, with a class a `Borrow`. Only where the type depends on a type parameter |
| `Copy(borrowed value)` | a second changeable object: reference types and Optional / Union / Tuple holding them; refused when something it owns cannot be copied [19] |
| `Op(op, args, checks, type)` | built-in arithmetic and comparison, with its checks and its result type; what it gives refers to no operand |
| `Logic(and / or)` | true / false only; `a or b` giving an object is `Block` + `Choose` |
| `Call(target, type_args, args, type, elements, order)` | see the targets below; `elements`: what happens to the elements that a parameter wants handed over [30]; `order`: the order the arguments run in, where it is not that of the parameters [104] |
| `Construct` | a class from ready fields, a tuple, or a fixed `Array` |
| `Convert(value, type, checked)` | the same value as another type. Now: between two numbers, widening included, and within str, char and the classes `like` a str, or bytes and the classes `like` it; the result may refer to `value`. A text literal is always a `str`, a bytes literal `bytes`: a `StrView` made of one is a `Convert`. Later: wrap, inject alt, as a @dynamic protocol, as a base, as Callable, downcast after `Is` |
| `Is(value, alt / class)` | which member or class a value has |
| `Choose(c, a, b)` | one of two values |
| `Block(stmts, value)` | statements, then a value: a step that an expression needs first, or what a call macro gives; where it has no result, `None` or what its last statement works out |

| Statement (13) | Meaning |
|---|---|
| `Store(place, value)`, `Clear(local)` | assign; end the binding (`del`) |
| `ExprStmt(value)` | compute and discard |
| `If`, `While`, `ForEach(local, source, body)` | the source is `Walk(value, iter, next, their type arguments, element, use, direct)` or `Count(start, stop, step)` [72, 74] |
| `Switch` | on a whole number, an enum or a union [23] |
| `Break`, `Continue`, `Return`, `Yield` | |
| `Raise(value / current)`, `Try(body, handlers, finally)` | thrown and returned errors alike [24] |

A statement stands inside a value only within Block, never an await / yield: the lowering splits those expressions. [46]

Rules
- Call targets: Fixed(function), Dynamic(protocol or overridden method), Indirect(value). Methods are functions whose first
  argument is `self`. What a protocol asks for is called like any function, with the type that has the protocol put in for
  `Self`: `call Shape.area[Self=T](x)`; which class's method runs follows from that type. The checker refuses such a call until generics come. A user's `__init__`, `__deref__`, `__copy__`, `__str__`, `__iter__` is always a visible Call. Arguments complete, positional.
- One mark on a Call, `new`: the target is an `__init__`, which is given the new object and not shown it as an argument; the
  value is that object, of the type the constructor belongs to, built-in ones (`int`, `str`) included, whether or not `self`
  is declared readonly. `int64(x)` of a number is no call but a `Convert`. [111] Where sema showed that an index is in range, the lowering calls the function of the library that does
  not check it (`element_access=`); the program then simply names that one. [93]
- A class without an `__init__` has a declared one if sema lets it be made from nothing, so a new object is always a Call of a
  constructor, whose body makes the objects in its fields. What a field starts with by itself (`n: int32 = 3`) belongs to
  the field, `FieldDecl.default`, and is no store in a constructor. A class variable is a `GlobalDecl` with the class as its
  owner; its value, `GlobalDecl.value`, is there before any code runs, and so is that of a constant of a module. These two and
  the default of a parameter, `ParamDecl.default`, are start values: worked out of constants, the names of constants and
  operations on them, with no numbers on their nodes [117]. A class may have several
  constructors, or none that THIR can say. What belongs to a class or
  a protocol is what names it as its owner; the class does not list it.
- A function is named by its module, its owner, its name and a number among those of the same name. The number is good for
  one compile only and is never stored longer. The text form shows it as `f#2`, or the types where they tell enough. [82]
- What stands in place of a body says who provides the function: statements; `NativeFunction`, with what it does, the names the
  outputs have for it; or nothing, for a method that
  a protocol asks for, and a body that is not lowered yet. A class has fields or is a `NativeClass`; that of a built-in type
  is a `BuiltinDecl`, which says the type and the names the outputs have for it [115]. Only a native function
  declares effects, and only a native class says that its objects may refer to what they do not own: otherwise the body and
  the fields say it. One query answers that for every type, from the fields, the mark and the type arguments. [79, 81]
- A parameter that takes its argument over says so (`owned`): `Own[str]` and `str` have one type and are two overloads. An
  object by value is always owned.
- A parameter declared as a protocol (`xs: Iterable[P]`) is a type parameter of its own. Whether an argument satisfies the
  protocol is sema's answer. The protocol is the bound of the type parameter, and its argument says who owns what it hands
  out: `Iterable[T]` hands its elements over, `Iterable[borrowed T]` lends them. A loop over such a parameter is not
  supported yet. [80]
- An iterator over objects comes in two forms: `__iter__` of a borrowed container gives `Iterator[Borrowed(T)]`, of one that is
  given away `Iterator[T]`. `__next__` gives the iterator's argument in both. In a call on a value whose class is hidden
  behind a protocol, `Self` is the protocol.
- Module code takes no parameters, returns nothing and belongs to its module. A program starts with the code of its entry
  module; the order in which the modules are listed has no meaning. [85]
- The order in which functions, classes, protocols and globals are listed has no meaning either: which has to be known before
  which is the business of the C++ output. The lowering lists them in source order, the methods of a class (properties among
  them) too, so that a dump reads as the source; what a macro adds comes last in its class or file. The numbers of overloads
  follow the same order. Parameters, fields, statements and arguments do have an order that means something. [86]
- A hidden local is stored exactly once, unless it is declared as a flag: a bool that remembers how the body went.
- Both sides of a comparison have the same type; the checker refuses any other [111]. So have the operands of an
  arithmetic `Op` and its result, except for `/`, shifts and powers [112]. The type of the result is sema's: for `int8 + int8`, an `int32`, both
  operands are converted to it first; `int32 / int32` gives a `float`; `&`, `|`, `^` and the shifts give whole numbers. An `Op` names only checks that its operation and
  result can have at all: `overflow` for a fixed-size result of `+ - * // **`, `<<` and negation, and for `/` of two `int` [113], `zero_division` for `/ // %`,
  `range` for a shift and a power. A `Convert` to a whole number is checked unless it is known that the number
  fits [112]; the lowering knows it where every value of the one type is one of the other. One to a float is checked only
  from an `int`, which may be too large for it [113].
- Copy of a class with its own `__copy__` is refused (write the Call). Nested copies, and == / hash / str of Optional / Union
  / Tuple, are one generated function per type, made by a shared step. On T it stays Copy; a read at a value type. [19, 46]
- Order: left to right; a read takes the value at that moment. The lowering saves nothing but the middle of a chain
  (next item) and what stands before a conversion that may fail [113], does no alias analysis. Where
  Python's order is not that of the parameters (keywords), the `Call` says it: `call two(add(i, 2), add(i, 1)) order [1, 0]`.
  A default comes after all that is written; it is a start value, so nobody can tell. [21, 104, 117]
- `a < b < c` is an `and` of two ordinary comparisons. A middle value that is a constant or a local, parameters included, is
  read twice; any other one goes into a hidden local, which stays, and what stands to its left into one before it:
  `block { _h0 = say(1); _h1 = say(2) => and(lt(_h0, _h1), lt(_h1, say(3))) }`. [106]
- The statements of a call macro (`TpyBlock`) are one `Block` that is all of an `ExprStmt` or a `Return`: the caller's own statement,
  with the macro's result as the value. The bare `return` of `return m()`, with an `m` that gives nothing, stands behind it. At the end
  of the Block the names of the macro end. `tpy_analyze` takes the steps of a Block that is all of a statement's value as statements
  of their own, and `tpy_cpp` prints such a Block as statements, whatever made it, in braces where it declares a variable; one inside
  a larger expression is `({ ... })`. (2026-12-29)
- `xs[i] = v` runs `v` first, then `xs` and `i`; so does every store. For a class with `__setitem__` it is one Call [116]; the
  containers come with indexing.
- `d[k].n += f(d)`: the target object is looked up once, first, and held as a borrow; then the old value is read; then the
  right side; then the store. A user get / set pair: two Calls, receiver and key once. [47]
- The callee is the first operand (`d.f(d.replace())` calls the old f). Unpacking secures every right side before the first
  store. `__init__` takes the not yet built self (so does `super().__init__`); its stores run in source order. [13, 21, 38]
- A fresh value where a reference is taken: a hidden local, `block { _h = ...; => f(&_h) }`, at that place. [20] How long such
  an object lives is MIR's answer: as long as anything may refer to it, which can be past the end of the block.
- A local whose type is a class is the object itself if the function stores it at exactly one place and what is stored there
  is a new object or a copy. Any other local that names an object is a reference, and so is every variable of a module.
- One Raise / Try for thrown and returned errors; the class decides. A returned error is caught only by its own name, else
  declared by the function, else refused; `except Exception` / bare `except` catch thrown ones only; both kinds of handler may
  stand in one Try; finally runs for both. Bare raise only inside a handler. Loop else = a flag. A ForEach ends when its
  `__next__` raises StopIteration (that call only). [24, 42, 46]
- `with` = Try, a catch-all handler, one hidden handler per error the body can return (`__exit__` always gets the error), and
  a finally guarded by an "exception seen" flag. [detail, 42]
- Refused before THIR: reading a possibly unset name (also `e` after its handler), non-constant defaults, an object field
  whose class cannot be made from nothing where sema does not see that `__init__` sets it, a visible move of a started
  frame. [41, 44, 46]
- Module code is an ordinary function, every module name a Global (the names of a macro's statements are Locals of it), run once
  ("already ran" check); import = a call. [31, 46]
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
  constructor, `call new list.__init__(I)[T=A, I=Array[A,2]](elements nothing construct
  Array[A,2](move a, move b))`. `[]` is the constructor without arguments. Sema picks and checks the constructor from the
  settled type, never through the name `list`, and records it. `Construct` itself never runs library code or allocates.
  Building the elements directly in the container's memory is a faster way the class may declare later (rule 4). `set` and
  `dict` literals work the same way; a dict's array holds tuples, `Array[tuple[K, V], N]`, so it waits for those. The C++
  comes from the template on the constructor's stub, and the array prints typed as in any call:
  `::tpy::construct<std::vector<T>>(std::array<T, 2>{a, b})`. CPython hashes elements of a large set or dict literal before
  all of them are evaluated; that difference is to be filed. [73]
- A partly moved tuple is taken apart first. Half-built object: finished fields destroyed,
  its `__del__` not run. `print` is expanded by a macro. [30, 46]
- The compiler knows no swap: `a[i], a[j] = a[j], a[i]` on classes copies, warned. [38]

### Numbers and answers [26]
Every statement and value has a number unique in its function, not part of equality, kept by rebuilding steps and concrete
copies; MIR nodes name the THIR number they came from. Nodes are never modified. Answers = one table per kind, one owner,
filled once; a missing answer is an error. Built: slots, fills, means, holds, drops, saves, storage, counter (what a counting
loop counts in), moves (whether the result of a native function may take over what it is given, and a store, a `return`
or a bound of a loop over numbers what a variable or a field of the function's own object has [114, 116, 119]), fails,
and `leading`, the stores that initialize the fields in a constructor.

### MIR [26-29, 34, 36]
Shares THIR's types, places, Store, Clear and values (operands only a read, a move or a literal). Own: blocks; goto, branch, switch (also on
an exception's class), return, fail(_e); Invoke(into, Call | failing Op or Convert | Copy that runs a `__copy__`, ok -> bb,
returned _e -> bb, thrown _e -> bb);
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
    part was moved out ends part by part without it (never a class with its own `__del__`); [34, 54] Not built yet: the
    printer leaves the ends to C++, and no table of drops is filled [119];
 3. effects per function, drops visible (globals included; may raise); until there are drops, what an end does counts where
    its object is made or replaced [119];
 4. operands to save: a later one may write what an earlier reads, an earlier one what a later reads, or both have visible
    effects / may raise; unsure = yes. One rule for the arguments of a call and the operands of an operator, in the order in
    which they run. A call whose arguments run in another order than its parameters stand has those saved that anybody could
    notice. Two checks of the compiler's own that raise the same class of error (two overflows, not an overflow and a division by 0) may run in either order: which of them
    is told is left open. The call itself may change a variable whose `int` it is given: that one is saved, too [113].
    Saving a class operand is never a copy: it stays a reference, warned. [104]
Other answers: set certainly / maybe / not at a point, also fields of self in `__init__` [detail]; what continues after a
`finally`; view or own copy per str / bytes / big-int parameter and local. [35, 46, 113, 114]
Loops refill one slot: build the new object aside, destroy the old, move the new in; a failed build keeps the old. [39]
Unknown calls (native, Dynamic, Indirect): may change anything mutable they can reach and any global; may keep what the types
allow: not warned at the call, and no life is lengthened for it; a native that keeps an argument declares it. Warned instead
where a function that stores a plain borrowed parameter somewhere lasting becomes a Callable or a @dynamic object; `Ptr[T]`
in both signatures says it. [20, 30, 40, 53]
A call that replaces or destroys something it was given, or reached through it, and uses it after that is warned at the
caller; two different known element numbers never clash (a declaration says which parameter is the number of the element). A
change either replaces something or resizes it (adds or removes elements); declarations and summaries use the same two words,
and both say whether a function writes something out. [40, detail]
Generators: creating, advancing and dropping one have summaries from its body; what it keeps is secured at creation; its
fields = what the resumed or the abandoned path needs, handled and pending errors included. The summary also says what the
frame still refers to at a stop: whoever changes that and resumes it is warned; async across functions is not. [36, detail]
Warnings, never errors for now, no object copies, no extended lives: a borrow used after its object was replaced or ended (a
warned program may then touch freed memory; which become errors is decided once, nearer 1.0). Copies saving str / bytes / big
ints, and Converts that allocate, are reported only in `@noalloc` functions. [39, 40, 46]
Which stores share a slot, the declaration order and the refill drops are answers too, for both outputs. The finished form
(drops, set flags, one local per stored object, saved copies) goes to LLVM / Wasm.

### C++ printer
Reads THIR plus the answers, decides nothing about lifetime, order or what follows a finally. Each named local in the
block MIR chose, a temporary in its statement. The C++ text of a native function is only filled in, never looked into [105].
A type is written with the name that the library declares; the printer's own are `void` and the `int64_t` in a large constant
of `int`. The constants of texts are its own, too. [115]
Returned errors: std::expected + goto to the handler; thrown: throw / catch; one finally for both. Closures and frame
classes stay inside their function's body unless the header needs them. [24, 32]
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
- **13, 21** (21 amended by 104) Operands run left to right, as in CPython. The lowering saves nothing; MIR says what must be
  saved.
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
- **44** (2026-12-31, replaces "is set in the leading section") A constructor is its initializer list, then ordinary
  statements. An object field that is not in the list starts as a placeholder. That is an object made by a constructor of
  its own, `explicit P(::tpy::Placeholder)`, which every class has and which never runs `__init__`; the objects in it are
  placeholders, too. A field that `__init__` leaves out on some way keeps it, and sema warns.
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
- **77** (2026-12-24) The checker rests on sema's facts: they are written into the program, and the checker looks them up and
  never works one out ("What sema decided stands in the program"). What has no exact words in THIR is left out as not
  supported. Tests of `tpy_lower` compare every recorded fact with sema's own answer.
- **78** (2026-12-24) One type for `Optional` and unions, `Union` with None as a member; the C++ forms stay.
- **79** (2026-12-24) Every declaration has the fields that mean something for it, and no others: parameters, locals and
  fields are three classes, words from a fixed set are enums, and what an output provides stands in place of the body or the
  fields (`NativeFunction`, `NativeClass`). A class no longer says that it owns its elements, can be walked directly or is an
  iterator: the types say it, and for a loop the loop [100]. `Array` stays an ordinary class with one mark, `fixed_array`.
- **80** (2026-12-24) A protocol is a declaration of its own, with what it asks for written over `Self` and the protocols it
  extends. A parameter declared with one is a type parameter with the protocol as its bound. @dynamic protocols come later.
- **81** (2026-12-24) "May refer to what it does not own" is said by a native class only, and asked in one place. Effects stand
  on native functions only; their paths keep the step to an element, to be measured once MIR exists.
- **82** (2026-12-24) Overloads are told apart by a number, not by how their parameters are spelled.
- **83** (2026-12-24) A type parameter has a `bound`, any type, and beside it sema's answer `kind`: `ANY`, `VALUE`, `OBJECT` or
  `NUMBER`.
- **84** (2026-12-24) A global may be `final`: the name never gets another value. It says nothing about the object behind it.
- **85** (2026-12-24) The order of the modules of a program means nothing: running starts with the code of the entry module, and
  an import is a call of the other module's code at its place, which runs once.
- **86** (2026-12-24) The declarations are listed in source order, which means nothing beyond the numbers of overloads: every
  output finds the order it needs by itself.
- **87** (2026-12-24) Taking an object out of its place is a node of its own, `Move`, beside `Read`, `Borrow` and `Copy`: a read
  leaves the place as it was, a move empties it, and what the two may be used on differs.
- **88** (2026-12-24) Generic code has no nodes of its own beyond what depends on a type parameter: lending a `T` (`Lend`, comes
  with the generics of the user).
- **89** (2026-12-24) A `Literal` is a constant and always has a type. A function used as a value is a node of its own.
- **90** (2026-12-24) The constructor call of a list literal carries no mark: the array prints like any argument.
- **91** (2026-12-24) There is no target `Proto`: the method of a protocol is a declared function without a body, called with a
  type put in for `Self`. Whether `Dynamic` is needed is settled with `@dynamic` protocols; `super().area()` and
  `shape.area()` name the same function there, and only the second is picked at run time.
- **92** (2026-12-24) One node for every conversion, `Convert`. It is no `Op`: what it gives may refer to what it was given.
- **93** (2026-12-24) An index proved to be in range is no mark on the call but a call of the unchecked function.
- **94** (2026-12-24) `Clear` and `ForEach` hold a `Local`, as `Store` does, not its name.
- **95** (2026-12-25) How something can fail is a `Failure`; `Fail` is the end of a MIR block that leaves with an error.
- **96** (2026-12-25) What a call does has one form, `Effects`: declared for a library function, worked out by MIR for one with
  a body, whose `Summary` adds the lines of the changes, the methods it runs, and what it changes while it walks something.
  The summary is for people: it is worked out only when asked for, beside the results, and no output reads it.
- **97** (2026-12-25) A list of statements of THIR is named by a `BodyId`; a block is always one of MIR.
- **98** (2026-12-25) The checker runs in every compile. What it finds is a mistake of the compiler: the build stops and says
  so, with the line of the user's source.
- **99** (2026-12-25) The text form is only written, there is no reader of it. It leaves nothing out, and a test holds that:
  a program or a result with another value anywhere has another text.
- **100** (2026-12-25, corrects 79) Whether a loop can go over the elements without `__next__` is a mark on the loop. 79 said the
  protocols of the class say it, but no declaration records them; a mark on the native `__iter__` would miss a parameter
  declared `NativeIterable`, whose loop names only what the protocol asks for.
- **47** The target of `d[k].n += f(d)` is looked up once, before `f` runs. If `f` moves or replaces it: a warning.

**Nodes**
- **18** Statements and values are separate kinds. A user's `__deref__` is always a visible Call.
- **19** One `Copy` node. A class's own `__copy__` is a Call; nested copies are one generated function per type.
- **20** Named and temporary objects follow one lifetime rule, decided by MIR.
- **23** `Switch` takes a whole number, an enum or a union.
- **24** One `Raise` and one `Try` for thrown and returned errors; the class decides which.
- **30** (amended by 91, 104) One `Call` with four targets: Fixed, Proto, Dynamic, Indirect. `print` is expanded by a macro.
- **31** Module code is an ordinary function; `Global` is a place.
- **32** Closures are small classes, printed inside the function they belong to, not in a header by themselves.
- **33** `await` has no node: a loop of poll and `Yield`.
- **46** (provisional) The small additions: `Clear` for `del`; `Construct` only from ready fields; a function used as a value (`FunctionValue`);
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
- **101** (2026-12-25) An operator is an `Op` when sema picked an operator method of a built-in number type; no mark in the library.
- **102** (2026-12-25) A name of the program stays as it is in C++, but: `_` after a word or type of C++ and after a known macro
  (`errno_`; a list, and prefixes where machines differ), `py` before a shape that C++ keeps for itself (`py_CACHE`, `py__x`).
  One function for every kind of name and for module names, where `std` and `tpy` get a `_`, too. It looks at one name alone,
  so a name seen from outside never depends on the rest of its module, and different names stay different. Special methods,
  names exported to C and an explicit `cpp_namespace` stay as written. No `_` on every capital name, no `#ifdef` checks. The
  function is `escape_cpp_name` in `tpyc/cpp_names.py`; the backend hands it to the printer, which imports nothing of `tpyc`.
  The printer writes no macro. Known gap: BUGS.md#unlisted-macro-replaces-name.
- **103** (2026-12-25, withdrawn by 104) A hidden local could have no place, its value then being worked out where it is read.
  Every output had to undo what the lowering had written.
- **104** (2026-12-26, amends 21 and 30) A `Call` states the order its arguments run in, in a field of its own; absent = the
  order of the parameters. The analysis alone decides what is saved, by one rule for calls and operators; the lowering makes
  no hidden locals for order, but those of a chain (106), and every slot is a place. `two(b=i + 1, a=i + 2)` is `two(i + 2, i + 1)` in C++: nobody can
  notice the difference; of `two(b=a(), a=b())` the first is saved.
- **105** (2026-12-26) The C++ text of a binding is a function written in another form: each argument runs once, always, before
  anything the text does itself, and the author of the binding answers for that. The compiler neither reads nor checks the
  text. The analysis does not know that a call is one; the printer fills in the placeholders. Nothing in THIR or MIR may
  depend on texts: some day only functions and intrinsics stay.
- **106** (2026-12-26) No node of its own for `a < b < c`, see "Rules". Later a local that a nested function assigns counts
  among the middle values that are stored.
- **107** (2026-12-26) The analysis says at which statement a variable is declared and whether that statement gives it its first
  value; the printer does not look for the place. A local read before it is set is refused by sema alone: the analysis does
  not check it again. A variable of a module is not always refused: BUGS.md#annotated-global-without-value-reads-zero.
- **108** (2026-12-26) In C++ a variable is written short in its own module, and in full where the function has one of that name.
  A function is always written in full: C++ also looks for the name of a called function where the types of the arguments
  come from, and `swap(a, b)` of two lists ran `std::swap`.
- **109** (2026-12-26) The Python stands above the C++ as the old printer had it: the whole definition above a function, its
  signature above the declaration, the statements of a module above `__tpy_init`. Nothing stands between the statements.
- **110** (2026-12-26) One loop over numbers; only where it counts differs, and the analysis says so (`counter`). It counts
  in the variable itself where that is declared inside the loop, so that nothing outside uses it, and nothing in the body
  stores to it; a loop inside over the same name does. Two loops one after the other over one name share its one C++
  variable, and both count in hidden ones: a variable of the program is never split into several. Otherwise in a hidden
  counter, which each round copies into the variable: right in every case, so also where it is unclear. Start, stop and step
  run once each, in this order, before the loop. A step that is computed, or written as 0, is checked for 0 and compared both
  ways; any other number goes one way. By another step than 1 or -1 the number after
  the last may not fit a type of fixed size: `range_step` gives the limit of the type then, which ends the loop, too [112]. The
  variable of a loop in THIR is one of the function: for one of the module a hidden one counts, and each round stores it.
  `for .. else` is refused as `while .. else` is.
- **111** (2026-12-27) The lowering writes every conversion between numbers out. Arithmetic is done in the type of its
  result, and the operands are converted to it: `uint8 + 1` is an addition of two `int32`. Only for `/` of two whole numbers
  they stay whole, as the one type that the method sema picked takes: it gives the float next to the exact quotient, which
  the quotient of two floats is not always. A
  comparison is one of two numbers of the same type: the method that sema picked says which, for constants, too, and the
  lowering decides nothing. Of two types it is the one that has every value of the other
  (`int32 < int64` compares two `int64`, `uint8 < 300` two `int32`); where neither has, sema refuses the program. A whole divisor that is known not to be 0 is not checked for it, except in
  `x //= n`, where sema does not say it; the runtime's functions for floats always look. That a signed number is not negative, so that it fits an unsigned type, sema says only in C++ text,
  which nobody reads: such a conversion is checked. Arithmetic on constants is Python's own; what fails there is left to fail
  when it runs.
- **112** (2026-12-27) A node says all there is to know: no output decides what an operation means, as in which type it is
  done. Both operands of arithmetic have the type of the result; only `/` of two whole numbers of one type gives a float.
  Shifts and powers get their rule with their lowering. A check that is missing means that this is known not to fail, never
  that a number wraps around. Every operation on floats is rounded by itself, `a * b + c` twice. A loop over numbers goes
  over exactly Python's numbers and fails only for a step of 0. A constant is exactly one of its type: the lowering rounds a
  `float32`. A bool converts to a number, but no number to a bool: `bool(x)` is a test. The lowering converts only where
  sema says so. One place is left where it does not: the variable of a loop over numbers that has another type than these.
- **113** (2026-12-27) `int` has no limit, and is a value like any other number. What it shares is never seen.
  What follows about references, copies and views holds for each value type that is expensive to copy (`expensive_to_copy`:
  copying may allocate). `int` is the first that is built; for a value class see 35 and the unit about classes.
  - A parameter is a `const BigInt&`. The caller makes sure that the number stays the same until the call is done: an argument
    that is a variable of the module is saved where the call itself may change it, besides 104. So is what a native function
    gives, whose C++ may hand out the number of such a variable: as a function in TPy it gives a new one. This depends on
    whether the function is native, never on its C++ text, and so amends 105, by which the analysis does not know that a call
    is one. A local needs nothing, as nobody else changes it. A function that stores to its parameter starts with a copy,
    `__param_n` being what it was given.
  - That rule holds for a function that runs to its end at once. A generator or an async function has to own its `int`
    parameters, and a local must not look at a variable of the module across a `yield` or `await`. For the unit about frames.
  - A local looks at the variable whose value it is given (`const BigInt& b = a`) if it is stored to once, where it is declared,
    and nothing writes that variable from there to the end of the list of statements that the local lives in. Else, and where
    the value is new, it has its own. `r = r * n; x = r` in a loop: `x` looks, as each round has a new `x`. The analysis
    answers this for every parameter and local of the type (`storage`).
  - What is saved is a copy, never a view; only a text constant of a class is a view, as it never changes [116]. No copy is
    warned. `@noalloc` is not checked until the check for all types exists. A function of the library that declares
    `transient=True`, as the `print` of the test library does, changes no variable, so what it is given is not copied for it.
  - A constant is one of the type at once, also as an argument. A number of fixed size beside an `int` is converted, which
    never fails; the other way is checked. `/` of two `int` gives the float next to the exact quotient, as in 111, and
    fails where that is too large for a float, which is its check `overflow`. The functions behind `//`, `%` and `/` always
    look for a 0 themselves, whatever is known of the divisor.
  - A loop over numbers may be one over `int`, as `range` of a `uint8` and a negative step is, too. Start, stop and step are
    kept before it, written numbers included where each round needs them; a step of 1 or -1, a written start and a constant
    with a name [117] stand in the loop.
    What is kept is moved out of its variable or field where nobody needs that any more, else copied (`moves`): each of the
    three has its value before the next is read. A start that is kept is moved into what the loop counts in.
    There is no limit that the next number could pass. The variable of a loop always has its own number.
  - An `int` that becomes a `float` gives the one next to it. That is a checked `Convert`, `static_cast<double>(k)`, as it
    raises OverflowError where none is: it fails as what raises an exception does, not as an overflow (2027-01-01).
    An operator converts when both of its operands are there. So in `n + f()` the lowering puts the `f()`, and what of `n`
    could change until then, into hidden variables: `block { _h0 = call f() => add(convert checked f64(read n), read _h0) }`.
    It does not where the right operand is made of reads and operations that cannot fail, nor where it converts an `int`
    itself (`n + m * x`): both raise the same error. A start value has no steps, and there nobody can tell.
  - Refused still: conversions of a float to an `int`, shifts, powers, bit operators, and the truth of an `int`.
- **114** (2026-12-28) `str` and `bytes`. What 113 says of a value type that is expensive to copy holds for them. A parameter is
  always a view (`std::string_view`, `::tpy::BytesView`), a result always a text of its own.
  - A view can be pointed elsewhere, a reference to an `int` cannot: `view_can_change` says so of the type. So a local or a
    parameter that is stored to in several places is a view, too, if each store gives it a constant or the value of a
    variable that is there as long as it, and that nothing writes from its declaration to the end of the list of statements
    it lives in, for a parameter in the whole function. To point a view elsewhere counts as a write of it.
  - The result of `+` may use the memory of its left text, made longer. The library declares it (`result={"self": "adopts"}`),
    and in THIR it stands in the one field `NativeFunction.adopts`: the numbers of the parameters. C++ would take over
    whatever has no name, whoever still needs it. So the analysis answers for each such operand (`moves`), and there are two
    that it allows: what another call has just made, as an inner `+`, but not what a native function gives that adopts
    nothing, as that may be a view of what it was given; and what a variable with a text of its own has, or a field of an
    object of the function [116], if nobody needs that any more. Nothing reads it before the next store to it, on any way,
    itself or by a view that looks at it: a view keeps it as long as something still reads the view, not to the end of its
    list of statements (user, 2026-12-31). Of its own statement only the right side reads it, and gives a new text. A loop
    that counts in its variable reads that on the way to the next round, as C++ adds to it. `out += x` in a loop and
    `result = out` behind it make `out` longer in place. What others have, too, is handed over only where it gets the
    result at once: a variable of the module in `G = G + x`, a field of what the function is given in
    `p.name = p.name + x`, where the object is found by a name (2026-12-30). No view of it is in use then. Every other
    operand is given as a variable or, by the printer, as a view: `std::string_view{..}`.
  - An operand that may be a view of `t`, as in `t + t`, would have to be saved, which copies the same text: `t` is lent then.
    One that is saved for Python's order has a text of its own, and `t` is handed over.
  - `std::move(t)` may empty `t` before the other operands are worked out: where the function takes it by value, or its C++
    text makes a new text of it. C++ says nothing of the order, and nothing asks a function which kind it is. So every
    other operand of that call that reads `t`, itself or in a function that it calls, is saved, on either side of `t`:
    `t = t + (t + "!")` is `std::string __s0 = ::tpy::str_concat(t, "!"sv); t = ::tpy::str_concat(std::move(t), __s0);`.
    What conflicts with it and runs before it is saved already, by the rule for all operands. The answers come in this order:
    what is saved for Python's order, which variables are handed over, what is saved for that, and which operands without a
    name are new.
  - A saved operand is needed for that operand alone (105), so a function that adopts takes it over: `(a + b) + (c + d)` is
    `::tpy::str_concat(std::move(__s0), ::tpy::str_concat(c, d))` (user, 2026-12-30). `moves` says no for it, as its answer is
    about the value itself, and whatever takes that takes the variable it is saved in. `never_modified` is not asked here,
    whatever the type: a variable is saved by a copy, anything else is worked out into `__s0`, and nobody else has that.
  - A store takes over what a variable of the function has, or a field of its own object, if nobody needs that afterwards:
    `d.text = out`, `G = out`, and `b = out` where `b` has its own, are `= std::move(out)` (user, 2026-12-30). So does a
    `return`: `return std::move(s.text)`. Of a variable it stays `return out`, as C++ moves that by itself. This holds for every type that is expensive
    to copy (`expensive_to_copy`), so for an `int` as well, and `moves` answers it, by the same conditions as for `+`. Two
    are different. `x = x` stays, as a text that is moved into itself is empty. And `never_modified` is not asked: a function
    that is only lent a list may keep its elements alive, but here the value lives on in its new place. Bytes in a loop that
    fills the target again are moved, too, though a copy would use the memory that is there. For each read that a store or a
    `return` gives and that has something to take over, `moves` has to have an answer. A read that no such taker asks
    about has none, and is not moved.
  - When `try` arrives: a variable of the module that is handed over is empty for a handler, if the native function raises,
    or an operand that is worked out after it. Then handing one over must ask `fails`, too. So for a variable of the
    function, or a field of its object, that a handler reads: `Needed` looks only at the way on which the call worked, not
    at `thrown`.
  - What a function that adopts gives is a value of its own, never a view, if it is a `str`, `bytes` or `int`: the declaration
    promises it. An iterator may point into the list that was only lent (`zip(xs)`).
  - `Operands` alone says which operands may be taken over: what the library declares, but for a type that is cheap to copy,
    as an `int32` where a parameter asks for a protocol. Of the operands only these have an entry in `moves`; the C++ of any
    other is that for a function that adopts nothing.
  - An operand that is a variable or has no name is handed over only if its value cannot be modified, which its type says
    (`never_modified`). A list at such a parameter is lent, as otherwise its elements would end earlier. Stores and saved
    operands do not ask, see above.
  - `t += x` is `t = ::tpy::str_concat(std::move(t), x);`, there is no second form for it. An error in `x` leaves `t` as it was.
  - A constant for a native function is `"x"sv`, as C++ compares two plain ones by their addresses. Anywhere else it is
    `"x"`, but for one with a zero byte. The runtime says what `sv` means, once, for all generated code. Constant bytes are `::tpy::bytes_literal("x", 1)`.
    A view that is stored in bytes of their own goes into the memory they have, `t = v;`, as for a text. The operator of `Bytes`
    looks whether `v` is a part of `t`, which a vector does not allow.
  - Sema settles on `StrView` for a local that it wants to hold as a view. That is its own answer to the question above, so the
    lowering takes the text and the method of `str` for it. A view that the program asks for is refused, but for a class
    constant, `s: Final[StrView] = "a"` [116].
  - `str + str` gives `str`, no `String`. A native function is called by its name where the library gives a qualified one.
    That is one path for all of them. So `ord`, `abs`, `hash`, `repr`, `pow` and a program's own native functions compile,
    too, where their parameters and results have types that do, and they stay (2026-12-29). A `readonly` parameter that asks
    for a protocol only, as that of `repr`, has the type of what it is given.
  - The operands of `t += x` that sema lets pass and Python does not, as `b += s`, are the error of `b + s` here.
  - This changed on `new-thir` and not on master: `+` of `str`, `StrView` and `char` gives a `str`; the `+` of `str` is called
    by its name; that of `bytes` is `transient`; the C++ `str_concat` and `bytes_concat` make a left text longer; `Bytes`
    can be assigned a view; and sema's check of what the box of an `Any` takes.
  - Refused still: methods, elements, slices, loops over a text, its truth, conversions, f-strings, `*`, `in`, `String`,
    `StrView` (but as a class constant [116]), `BytesView`, `char`, `bytearray`, `Own[str]`, `Own[bytes]`.
- **115** (2026-12-29) The type of what the compiler itself writes for a built-in type has one place, its class in the library:
  `@native("::tpy::BigInt") class int`. This holds for all of them: `str`, `bytes`, `int`, the numbers of fixed size, the
  floats and `bool`. `char` has its declaration, too, but the printer still refuses the type.
  - The library's own code for a function names C++ types of its own (`tpy::BigInt::abs`, `std::string(::tpy::repr_of({0}))`).
    Whoever changes the name of a class needs a type that works with these lines, or changes them, too.
  - `Program.builtins` has one `BuiltinDecl` for each that the library declares, whether the program names it or not: the
    quotient of two `int32` is worked out in `int64`. So it says, too, which type a class is that methods belong to.
  - The view of `str` and `bytes` has the name of its class, `StrView` or `BytesView`: the `NativeClass` that is `like` the
    type and has `carries_ref`, of which there is one at most (`NativeClass.view_of`). These two are in every program.
    A type whose view cannot be pointed elsewhere (`view_can_change`), as `int`, is lent as `const T&`. Without a name for
    the view the printer refuses a `str`, as a reference would not do what the analysis takes for granted.
  - The library declares names, no operations. Another C++ type offers what today's does, and the C++ compiler tells what is
    missing, but not what does something else. The list is in `docs/NATIVE_INTEROP.md` "The C++ types of the built-in
    types". A number of fixed size, a float or `bool` may only have another name of the same C++ type:
    `std::numeric_limits` of a class compiles and gives 0. Nothing checks that.
  - A name stands with `::` before it, as the program may have a function of the same name. Not so in `std::`, and not where
    the name begins with a word of C++ (`long int`, `double`) or with `int32_t` and the like, which no name of a program is.
  - A constant of `int` is made with the declared name: `::tpy::BigInt(5)`, `::tpy::BigInt::from_str(..)`. Those of texts stay
    the printer's (`"x"`, `"x"sv`, `::tpy::bytes_literal("x", 1)`): the library has no way to declare them.
- **116** (2026-12-30, fields that hold objects and what follows from them 2026-12-31) Objects of plain classes compile:
  classes of the program, fields that hold numbers, `bool`, texts, bytes, `int` or objects of such classes, class
  variables that hold any of these but objects, methods, and objects as parameters, results, locals and variables of a module.
  - An object lives in the innermost list of statements around all that may refer to it. `slots` says which of these it is:
    made in place (`P(1).bump(4)`), a variable before its statement (`P __q0 = P(1); P& q = same(__q0);`), an empty place
    further out (`std::optional<P> __q0; if (c) { q = &*::tpy::slot_write(__q0, P(2)); }`), or, where a function or another
    module names the variable of the module that refers to it, there for good (`static P __p0 = P(1); p = &__p0;`).
    A variable that only the code of its module names is like a local, also in a loop.
  - A new object in a loop for a name that lives longer than the loop has one place, which each round fills again [39]:
    `q = &*::tpy::slot_write(__q0, P(i));`. Where the object of an earlier round is still in use the result differs from
    CPython's; the warnings for that are MIR's (TODO.md, "What MIR has to catch about objects").
  - An object in a field is part of the outer one, as in C++ (`struct O { P p; };`): `o.p = P(2)` stores in place.
  - A new object of a class that cannot be moved (`@nomove`) is refused in the lowering, wherever it stands: an empty place
    further out gets its object by a move. That is more than needed, and stays until such an object can be made in the place.
  - A name for an object is `P& q` in C++ if it gets one object, where it is declared; else `P* q`. A variable of a module is
    always `P*`. A parameter `Own[P]` is `P&&`: the object stays where it is until the function takes it from there.
  - Where a statement gives a reference, or stores to a variable that only looks at the value (`s = second(f(p), g(q)).name`),
    what is saved stands in front of the statement, never in `({ .. })`: C++ would copy the object or the text, and `s` would
    look at a copy that is gone.
  - A saved text, `int` or bytes that is itself what a store or `return` gives is moved there (`= std::move(__s0)`), as nothing
    else reads it. So it is as an argument that a function adopts [114]; as any other argument it stays.
  - A field of an object that the function made is moved at its last use, as a variable is [114]: `d.text = std::move(s.text)`,
    `return std::move(s.text)`, `::tpy::str_concat(std::move(s.text), "!"sv)` (user, 2026-12-31). What counts as a use: a read
    by any name of the object, a function or method that is called with it, and the object itself where it is returned or
    handed over. In a constructor all fields of `self` are needed behind its end. A store through a name that may be one of
    two objects ends the need for neither. It stays a copy where C++ would copy anyway, through a reference that is
    `readonly`; and where the object may be one that others have: what the function is given, as an `Own[..]`, too, and an
    object that a variable of the module may refer to. An object that the function hands over itself is still its own on
    another way through the function, and so is the new one that the name gets afterwards.
  - So a field of a parameter `Own[..]` is copied, where master moves it: sema lets a caller hand an object over that another
    name still refers to (BUGS.md#moved-into-local-moved-under-alias), and the move would empty the text under that name
    (user, 2026-12-31). `Refers.owned` says which objects may be one that was handed over. To come before the switch [62].
  - A constructor gives the fields in `leading` their values before its body, the rest in it. A field that is not in `leading`
    has its default until then (`int32_t m{3};`), else a zero or a placeholder [44], and keeps it if `__init__` does not
    store it, which sema warns about. In a placeholder the defaults are not made: `explicit P(::tpy::Placeholder) : m{} {}`.
  - A class variable is a member, `static inline int32_t count{0};`, and is named with its class: `P::count`,
    `::tpyapp::shapes::P::count` from another module. Through a call, `made().count`, the call runs first. A `Final` is
    `static constexpr int32_t n = 5;` as on master, an `int` `static inline const ::tpy::BigInt n = ..;`. A text is
    `static constexpr std::string_view s = "..";`, also one that is declared as a `StrView` or that sema holds as one
    (`t: Final = s`). So reading it makes no `std::string`, through a call neither: `show(({ made(); P::s; }))`. A local
    that is given one looks at it, and one that is saved is `std::string_view __s0 = ..;`.
  - An operator on an object is a `Call` of the method that sema recorded, in Python's order: `a.__eq__(b)`,
    `!a.__eq__(b)` for `!=` without a `__ne__`, `b.__lt__(a)` for `a > b`, where `a` still runs first. The C++ operators
    (`friend bool operator==`) wait until containers or C++ code need them, and are back before the switch. Special
    methods keep their names [102].
  - The truth of an object is its `__bool__`, else `::tpy::len_truth(a.__len__())`, else true. `if a and b`, `bool(a and b)`
    and `not (a and b)` test each operand once: `a.__bool__() && b.__bool__()`. As a value, CPython tests one that decides
    before the last a second time (BUGS.md#bool-select-tests-selected-once).
  - `a[k] = v` runs `v`, `a`, `k`. `a[k] += v` runs `a` and `k` once, then `__getitem__`, `v` and `__setitem__`, each of which
    gets the key as the type it takes. A `__getitem__` that gives an object is two methods for sema, the second for a
    readonly object, and two in C++: `P& __getitem__(int32_t k);` and `const P& __getitem__(int32_t k) const;`. So is a
    method with `@auto_readonly`. Which of the two runs is read off the object where the name is readonly only here: a name
    that is given a readonly object anywhere is readonly everywhere, while sema picked by the object of the moment.
  - In a class its fields and methods hide what the module has, in a function its parameters and locals do. A variable or class
    that is hidden is written in full (`::app::main::P`), in the heads, too.
  - Structs and signatures are in the header, and so are the bodies of methods, as `inline`. A header includes those of the
    modules whose classes, functions and variables these name or work with. Where headers would include each other, a class
    of the other module is only declared (`struct P;`), and the bodies of these modules go to the `.cpp`.
  - `P(n);` declares a variable `n` in C++. Where the new object is a statement of its own, also the last one in `({ .. })`,
    it is `(void)(P(n));`. The same holds for a text, bytes or an `int` that is made there.
  - Refused in `tpy_cpp`, because only C++ is in the way: an `__init__` that takes only an object of its own class, which is
    how C++ copies; a field, method or class variable with the name of its class; a method with the name of a
    field; a class `std` or `tpy`,
    as the output writes these names without `::`; a macro call that runs statements and then gives an
    object, which `({ .. })` copies.
  - Two parameters of one class are always taken as maybe one object, so `show(y.name, update(x, y))` copies `y.name`. A text
    that could stay a view is copied then; the result is never wrong.
  - `s = p.name` is a view if nothing may write `name` of any object that `p` may be, from there to the end of the list of
    statements that `s` lives in, and these objects are there as long as `s`. Else it is a copy.
  - An operand that may be the field that is handed over is saved first: `p.name = p.name + (q.name + "!")` works out the
    right one before `p.name` may be empty, as `q` may be `p`.
  - The analysis relies on sema, which copies the object of a variable of the module that is given to an `Own` (`take(g)`,
    `return g`, also by way of a local), with a warning: the function changes its own one, and a view of `g.name` stays right.
  - The analysis relies on sema, which refuses `G = p` in a function for a variable `G` of the module: nothing asks whether
    an object that a function was lent is still there after it.
  - A function that reads a variable of the module before it holds an object is undefined behavior, as on master.
  - No warnings are given yet but those of sema: none for a copy or a reference that only the analysis knows of.
  - Refused still. Classes: one in another class, with a base or type parameters, `ValueType`,
    and those of C++. In a class: defaults that are no constants, fields and class variables of any other type than
    those above (an object in a class variable, too), and two classes that each need the other one first [117].
    Methods: properties, static and `@native` ones, special ones but `__init__`, the comparisons, `__bool__`,
    `__len__`, `__getitem__`, `__setitem__` and `__del__` [119], several of one name, with type parameters, those that take
    `self: Own[Self]`, and a comparison that gives no `bool`. With objects: `is`, `print`, arithmetic, `p or q` as a value,
    `copy()`, `del`, a call of `__init__` by its name, functions of C++ that take or give one, and another object for a
    parameter `Own[P]`.
- **117** (2027-01-01) A constant keeps its name. A `Final` of a module or class that holds a number, `bool` or text is one
  constant in THIR and in C++, and whatever uses it reads it by that name: bodies, other modules, other constants, and the
  defaults of fields and parameters. Nothing is folded but arithmetic on written numbers alone.
  - In C++ it is in the header: `inline constexpr int32_t TWICE = ::tpy::mul_check<int32_t>(BASE, 2);`, for a class
    `static constexpr`. What C++ cannot work out while compiling is `inline const`: an `int`, `/` of two whole numbers
    (`BASE / 2`), a float made a whole number (`int32(RATE)`), a comparison of texts, and what reads one of these. It then has its value before `main` runs, and an
    overflow in it ends the program there (BUGS.md#runtime-final-static-init-order).
  - It may be anything that only works out a value: constants, operators, conversions, `and`, `or`, `not`, and a native
    function that is known to do no more than that, as the one behind `NAME == "abc"`. Each of them may fail.
    A field or a default reads only constants, a class variable also other class variables, by what they start with.
  - A default has the value in place of the name where sema keeps no name (`-K`), and where the constant need not fit
    (`n: int8 = K` of an `int32`); `n: int64 = K` converts it.
  - A call still has every argument: `f()` of `def f(n: int32 = BASE)` is `f(BASE)`. The C++ declaration has the default as
    well, for the host, where C++ allows it: every parameter behind it has one, too, and what it names is known there. So
    it has none where a header or class would have to come before one that needs it first. A constructor that could be called
    with an object of its own class alone has none at all: C++ would copy objects with it.
  - A class stands behind those whose constants it names and whose objects it holds. Where that leads in a circle, defaults
    of parameters do not count; if it still does, the classes are refused. Functions stand behind all classes.
  - A name in a default or start value means what it does where it is written: above the class's own `BASE` that of the
    module, below it the class's. A method that reads `BASE` gets that of the module.
  - A module, or a function of it by `global`, that writes a name which an import brings as a variable is refused at the
    write, for a star import too: in Python the name is the other module's variable until the write runs, and its own from
    then on, where C++ would have two. TODO.md "Module names, write unit" decides that for the language.
  - A module of the user has all its constants in C++, read or not, and one that cannot be said is refused where it is
    written [118]. A module of the library has them if a function with a body or a class of it is used, or one of its
    constants is read; there, one that cannot be said is refused where it is read or is the default of a function.
- **118** (2027-01-01, user) Every module of the user is compiled whole, as the main one is: its functions, classes and
  constants are in C++, used or not, a class that no object can be made of, too. It is asked all that the main one is, what it
  runs itself included, and what is not supported is refused at its own line. So a constant that fails does so before `main`,
  as the import does in Python, also where nobody reads it. Only the main one has code that runs: another with such code is
  refused where it is imported, and its variables where they are used.
  - A module of the library is compiled as far as the program uses it, as most of them hold something that is not supported
    yet; nothing can be refused there that the user could change. That ends with the switch (TODO.md "Modules of the library
    are compiled whole").
  - A module is of the library if it comes from a folder that is searched for libraries, one given by `-L` as well, wherever
    that folder lies; the main module never is (`is_users` in `tpyc/backend.py`).
- **119** (2027-01-01) `__del__` and `@nocopy`. An object ends where C++ ends it, in the place that `slots` gives it, and its
  `__del__` runs there, once. `__del__` is an ordinary method in THIR, found by its name; nothing calls it, and the end of
  an object runs its own and those of all objects in it (`Index.run_at_end`).
  - What an end reads and changes counts where its object is made or replaced, not where it ends, until the unit that brings
    the warnings fills `drops`. That is enough for whoever asks whether something stays the same over a part of the program,
    a view of a text or a saved operand. An object that ends in that part (1) was made in it, by a call that counts; or
    (2) was made before, in the same or an outer list of statements, and then ends after the view; or (3) was made before and
    is replaced in it, by a store that counts; or (4) was handed on in it: to a local or field of whoever takes it, a store
    that counts there and reaches the caller with what the function does, or back by `return`, where the caller's call counts.
    `del x` will end an object out of order, so it has to count by itself.
  - What a `__del__` reads of its object is needed up to the end of every block of MIR, as the object ends in one of
    them: also in a function that is never left. So `KEPT = d.name` copies if `__del__` reads `name`, and still moves if `name`
    gets another value in the same block. The price: a copy also where a call or a check stands between.
    The object that a constructor makes does not end in it: where the constructor fails its own `__del__` does not run. Those
    of the objects in its fields do, so what they read counts there as everywhere.
  - After an error the ends of the function's own objects show what has been written, as shared variables do. So of two
    operands where one may fail and the other writes what such an end reads, the first is saved (`Doing.read_at_ends`).
  - A saved operand that is a text of an object without a name is taken out of it only if no end reads it (`Keep.TAKEN`).
  - A part of an object without a name that is only lent has no answer in `moves`, and C++ would still move it into a native
    function that takes it by value. So the printer keeps it in the object wherever something runs at its end.
  - No error leaves a `__del__`: it stops the program. So an end never fails, and may write something out.
  - In C++ the class has `bool __tpy_owned_`, which the destructor asks. A move hands it over as it is, so a placeholder
    runs no `__del__`, moved on or not. `@nocopy` without `__del__` has its copies deleted and its moves defaulted.
    Nothing is written for a class that only holds such objects.
  - `__del__` may be interrupted by Ctrl-C only after it is done: `FunctionDecl.may_interrupt`, from sema, says where C++
    needs a guard for that.
  - Refused still: `del x`, `__move__`, `__copy__`, `super().__del__()`.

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

**C++ spellings, to delete at the switch** (`tpy_cpp` reads the library or has its own):
- `typesys.py`: the unread `*_cpp` helpers, `RenderEnv` with `ModuleRenderEnvs`, `qualifying_shadowed_*`,
  `expand_fi_template`, `container_to_str_template`, `placeholder_suffix`, `polymorphic_*`, `member_pointers`.
- `type_def_registry.py`: `record_base_cpp`, `view_owned_copy_init`, `zero_value_of`, `cpp_member_name_map`;
  `frame_capture.param_type_cpp`; `emitted_members.py`: `dynamic_protocol_param`, `frame_struct_is_template`, `receiver_suffix`; `value_category.py`:
  `const_*`, `frame_temp_elem_plan`; `parse/nodes.py`: `TpyAwait.suspension_index`, `TpyReturn.finally_deferred_*`.
- Not yet unread: the C++ names of the built-in types (`_populate`, `type_def_registry.py`), which the library declares, too.
  Sema still asks them. `proven_cast` (`sema/int_narrowing.py`), `resolve_cpp_template_type_params` (`sema/calls.py`) and
  `_fixed_int_widening_wrap` (`sema/operators.py`) write C++ for the old printer and go with it. `_cpp_param_key`
  (`sema/registration.py`) asks whether two overloads of a method would take the same C++ types: that has to be asked
  another way first.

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

- `transient=True`: how a call that checks for signals counts (it counts as changing nothing: as "may change anything" it would
  hold a copy of a text around every `print`; BUGS.md#print-text-changed-by-signal-handler), and what copying or destroying an element of a user's `@native` class may run.
- What the library declares is read too kindly in two ways: no declaration says that a function writes something out (`os`,
  `time`), which `print` does not need, as it gives nothing that could stand beside another call; and `@pure` is believed of
  functions that run methods their signature does not show (dict and set lookups, `repr` of containers, `all`, `any`).
  Functions of the real library that are bound by a qualified name compile since 114 (`abs`, `ord`, `hash`, `repr`, `pow`),
  so what they declare is believed already.
- Slices with a bound left out (`xs[:2]`) need Optional, which has no type yet.
- The import-cycle check judges by where the old printer placed a record's members, in the header or in the `.cpp`
  (`body_in_cycle_member_header` in `tpyc/header_members.py`). `tpy_cpp` decides it again when it prints
  (`_Printer.each_other` in `program.py`): in a cycle all bodies go to the `.cpp`. Step 2 did not decide who owns
  the rule. Open: whether `tpy_cpp` says what a header holds and the check asks it, and what the check has to refuse then,
  as an object in a field still needs all of the other class.
- `return` inside `async with`: the prototype stopped with a missing answer; slice 3 tests whether 36 holds.
- Later sema changes: 52's refusal; a slice of numbers that aliases its list (`ys = xs[1:]; ys[0] = 5`), CPython copies; a
  class instance turned into a `Callable` is copied without a warning; "the temporary is destroyed at end-of-statement" for
  `q = same(P(1))` is wrong here, as the object lives as long as `q`.
- Text given to an `Own[T]` parameter should be moved in; the prototype copies it.
