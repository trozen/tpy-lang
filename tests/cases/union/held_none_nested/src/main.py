# `is None` over a recursive alias holding None through another layer (type
# argument, nested wrapper, null pointer); a list of wrappers is not None.
from tpy import int32, Own
from part_ptr import ptr_main
from part_names import names_main
from part_flat import flat_main
from part_optfield import optfield_main
from part_void import void_main

type Tree[T] = T | list[Tree[T]]
type Inner[T] = T | list[Inner[T]]
type Outer = None | Inner[int32 | None] | list[Outer]
# A nested wrapper with no None alternative: only the optional is None.
type Outer2 = int32 | Inner[int32] | list[Outer2]


def opt() -> int32 | None:
    return None


def generic_held() -> Own[Tree[int32 | None]]:
    return opt()


def check_generic(x: Tree[int32 | None] | None) -> str:
    # The type argument's None is held by the wrapper.
    return "none" if x is None else "some"  # tpyc: ok


def mk_inner() -> Own[Inner[int32 | None]]:
    return opt()


def mk_outer() -> Own[Outer]:
    return mk_inner()


def check_bare(x: Outer) -> str:
    # The nested wrapper's None, on the wrapper itself.
    return "none" if x is None else "some"


def check_opt2(x: Outer2 | None) -> str:
    return "none" if x is None else "some"


def check_opt(x: Outer | None) -> str:
    # The same through an optional of the wrapper.
    return "none" if x is None else "some"


def absent[T](x: T | None) -> bool:
    return x is None


def main() -> None:
    print("generic", check_generic(generic_held()))
    o = mk_outer()
    print("nested", check_bare(o), check_opt(o))
    # A value of Outer2 is not built here (BUGS.md#nested-alias-member-literal-picks-inner).
    print("nested no none", check_opt2(None))
    xs: list[Tree[int32]] = []
    # A list of wrappers is a value, not None.
    print("list", absent(xs))
    ptr_main()
    names_main()
    flat_main()
    optfield_main()
    void_main()


main()
