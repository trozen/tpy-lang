# A filled `T()` default bound to a value type is built in place; bound to a
# container or an Optional it is a fresh object lent for the call.
from tpy import int32, readonly

from fixtures import Cell


def size[T](c: T = T()) -> int32:
    return 1


def val_default[T](c: T = T()) -> T:
    return c


def absent[T](x: T | None = T()) -> bool:
    return x is None


def second[T](a: T, b: T = T()) -> T:
    return b


def from_readonly(c: readonly[Cell]) -> int32:
    # A `readonly[Cell]` binding constructs the class, as a `Cell` one does.
    return second(c).n  # tpyc: ok


class Gen:
    def plain[T](self, x: T = T()) -> T:
        return x

    def absent[T](self, x: T | None = T()) -> bool:
        return x is None


class Of[T]:
    def plain(self, x: T = T()) -> T:
        return x

    def absent(self, x: T | None = T()) -> bool:
        return x is None


def main() -> None:
    # A fill with a type that is no plain class warns
    # (BUGS.md#type-param-default-warns-at-gap-fill).
    print("value", val_default[int32](), val_default[tuple[int32, str]]())  # tpyc: warning(/T\(\) default-construction syntax is not supported in CPython/)
    # container and Optional bindings: lent as the written construction is
    print("reference", size[list[Cell]](), size[Cell | None]())  # tpyc: warning(/T\(\) default-construction syntax is not supported in CPython/) warning(/T\(\) default-construction syntax is not supported in CPython/)
    # at a `T | None` slot the filled default is a constructed T, not None
    print("optional", absent[tuple[int32, int32]](), absent[int32]())  # tpyc: warning(/T\(\) default-construction/)
    print("readonly", from_readonly(Cell()))
    # methods: a method's own `T` and its class's `T` construct the
    # instantiation, at a plain and at a `T | None` slot, as the function does
    g = Gen()
    print("methods", g.plain[tuple[int32, int32]](), g.absent[tuple[int32, int32]](),  # tpyc: warning(/T\(\) default-construction/)
          g.absent[list[int32]]())  # tpyc: warning(/T\(\) default-construction/)
    o = Of[tuple[int32, int32]]()
    print("class methods", o.plain(), o.absent(), Of[list[int32]]().absent())  # tpyc: warning(/T\(\) default-construction/)
