"""Small programs over objects of plain classes for the tests of the analysis. `C` has a number
`n` and a text `name`, `D` a number `n`, and `O` two objects of `C`: `i` and `j`."""

from __future__ import annotations

from dataclasses import replace

from analyze_samples import G, LIBRARY, f
from thir_samples import I32, STR, UNIT, borrow, call, func, init_of, num, op, read, text, through
from tpy_thir import (
    Block, Borrow, Call, ClassDecl, ClassId, ClassType, Copy, ExprStmt, Field, FieldDecl, FuncId,
    FunctionDecl, FunctionKind, Global, GlobalDecl, Local, Module, Move, ParamDecl, Pointee,
    Program, Read, Ref, Return, Stmt, Store, Type, Value, check, number,
)

C, D = ClassType(ClassId("main", "C")), ClassType(ClassId("main", "D"))
O = ClassType(ClassId("main", "O"))
REF, OTHER, OUTER = Ref(C), Ref(D), Ref(O)
# A variable of the module for each class.
GC, GD, GO = (Global("main", None, name) for name in ("gc", "gd", "go"))
C_INIT = init_of(C.id, ("n", I32), ("name", STR))
D_INIT = init_of(D.id, ("n", I32))


def new(n: int = 1, name: str = "x") -> Call:
    return call(C_INIT.id, num(n), text(name), new=True)


def new_d(n: int = 1) -> Call:
    return call(D_INIT.id, num(n), new=True)


def new_o() -> Call:
    return call(O_INIT.id, new(), new(2, "y"), gives=O, new=True)


def lend(name: str, value: Value | None = None) -> Block:
    """A new object, kept in the variable `name`, as a reference."""
    return Block((Store(Local(name), value or new()),), borrow(name))


def make(name: str, value: Value | None = None) -> Stmt:
    return Store(Local(name), value or new())


def move(name: str) -> Move:
    return Move(Local(name))


def copy(of: Value) -> Copy:
    return Copy(of)


def get(place: str) -> Read:
    """`p.n`: of an object. `*q.n`: of what `q` refers to. `@gc.n`: of the module's. `o.i.n`: of an
    object in another one."""
    return Read(at(place))


def at(place: str) -> Field:
    name, first, *more = place.split(".")
    if name.startswith("@"):
        found = Field(Pointee(Read(Global("main", None, name[1:]))), first)
    else:
        found = through(name[1:], first) if name.startswith("*") else Field(Local(name), first)
    for field in more:
        found = Field(found, field)
    return found


def part(place: str) -> Borrow:
    """The object in a field, as a reference."""
    return Borrow(at(place))


def put(place: str, value: Value | int = 5) -> Store:
    return Store(at(place), num(value) if isinstance(value, int) else value)


def method(name: str, *more: tuple[str, Type], of: ClassType = C, result: Type = UNIT,
           readonly: bool = False, body: tuple[Stmt, ...] = ()) -> FunctionDecl:
    return FunctionDecl(FuncId(of.id.module, of.id.name, name), (
        ParamDecl("self", Ref(of, readonly)),
        *(ParamDecl(n, t, owned=isinstance(t, ClassType)) for n, t in more)), result, body,
        FunctionKind.METHOD, may_interrupt=False)


def to(fn: FunctionDecl, *args: Value) -> Call:
    return call(fn.id, *args, gives=fn.result)


def run(fn: FunctionDecl, *args: Value) -> ExprStmt:
    return ExprStmt(to(fn, *args))


O_INIT = FunctionDecl(
    FuncId("main", "O", "__init__"), (
        ParamDecl("self", OUTER), ParamDecl("a", C, owned=True), ParamDecl("b", C, owned=True)),
    UNIT, (Store(at("*self.i"), move("a")), Store(at("*self.j"), move("b"))), FunctionKind.INIT,
                      may_interrupt=False)
# `self.n = 9`, `self.name = "renamed"`, `return self`, and one that gives what it is given.
RESET = method("reset", body=(put("*self.n", 9),))
RENAME = method("rename", body=(Store(at("*self.name"), text("renamed")),))
CHAIN = method("chain", result=REF, body=(put("*self.n", 9), Return(read("self"))))
SAME = func("itself", ("p", REF), result=REF, body=(Return(read("p")),))
LOOKS = func("looks", ("p", Ref(C, True)), result=I32, body=(Return(get("*p.n")),))
# It gives the object of the module. Not in every program: it names that variable.
THAT = func("that", ("p", REF), result=REF, body=(Return(Read(GC)),))
MIX = func("mix", ("p", REF), ("q", REF), result=I32, body=(
    put("*p.n"), Return(get("*q.n"))))
HELPERS = (C_INIT, D_INIT, O_INIT, RESET, RENAME, CHAIN, SAME, LOOKS, MIX)


def program(*functions: FunctionDecl) -> Program:
    """The numbers are there, and nothing in it breaks a rule of THIR."""
    given = {fn.id for fn in functions}
    # Nobody can copy an object whose end runs code.
    ends = {fn.id.owner for fn in functions if fn.id.name == "__del__"}
    ends |= {"O"} if "C" in ends else set()

    def copyable(c: ClassType) -> tuple[str, ...] | None:
        return None if c.id.name in ends else ()

    p = Program((Module("lib"), Module("main")), tuple(
        number(fn) if fn.native is None else fn
        for fn in (*LIBRARY, *(h for h in HELPERS if h.id not in given), *functions)),
        (ClassDecl(C.id, (), (FieldDecl("n", I32), FieldDecl("name", STR)),
                   copyable=copyable(C)),
         ClassDecl(D.id, (), (FieldDecl("n", I32),), copyable=copyable(D)),
         ClassDecl(O.id, (), (FieldDecl("i", C), FieldDecl("j", C)),
                   copyable=copyable(O))), (),
        (GlobalDecl(G, I32), GlobalDecl(GC, REF), GlobalDecl(GD, OTHER), GlobalDecl(GO, OUTER)),
        "main")
    assert check(p) == ()
    return p


def function(p: Program, name: str = "f") -> FunctionDecl:
    return next(fn for fn in p.functions if fn.id.name == name and fn.id.module == "main")


def in_module(*body: Stmt, **locals: Type) -> FunctionDecl:
    """The code of a module, which alone may give one of its variables an object."""
    got = f(*body, result=UNIT, params=(), **locals)
    return replace(got, id=FuncId("main", None, "__init__"))

