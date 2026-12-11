# isinstance() beside type aliases that stay admitted: the `tpy` package's
# float64 (a class here, not a TypeAliasType) and a closed generic recursive
# alias.
from tpy import Own, float64, int32
from tpy import float64 as Renamed
from tpy import float64 as Any
from tpy import Ptr

type Tree[T] = T | list[Tree[T]]


class Box[T]:
    def __init__(self, v: Own[T]) -> None:
        self.v = v


def is_wide(x: float64 | str) -> bool:
    # The `tpy` alias float64 is tested as its class.
    return isinstance(x, float64)  # tpyc: ok


def renamed_tpy(x: float64 | str) -> bool:
    # A `tpy` alias renamed to a builtin's name is still float64.
    return isinstance(x, Renamed)  # tpyc: ok


def renamed_any(x: float64 | str) -> bool:
    # Renamed to `Any`, it is still float64, not the typing special form.
    return isinstance(x, Any)  # tpyc: ok


def pattern_float64(x: float64 | str) -> bool:
    # A class pattern of a `tpy` alias matches as its class.
    match x:
        case float64():
            return True
        case _:
            return False


def pattern_renamed(x: float64 | str) -> bool:
    match x:
        case Renamed():
            return True
        case _:
            return False


type PTree[T] = T | Ptr[PTree[T]]


def ptr_tree(x: PTree[str]) -> bool:
    # A recursive alias reached through its own Ptr member is closed here.
    return isinstance(x, bytes)  # tpyc: ok


def closed(x: Box[int32] | list[Tree[int32]]) -> bool:
    # A closed instantiation of a generic recursive alias's member.
    return isinstance(x, Box)  # tpyc: ok


def leaf() -> Own[Box[int32]]:
    return Box(1)


def main() -> None:
    print("alias_float64", is_wide(2.5), is_wide("a"))
    print("alias_closed", closed(leaf()))
    print("alias_renamed_tpy", renamed_tpy(2.5), renamed_tpy("a"))
    print("alias_renamed_any", renamed_any(2.5), renamed_any("a"))
    print("alias_patterns", pattern_float64(2.5), pattern_float64("a"),
          pattern_renamed(2.5), pattern_renamed("a"))
    t: PTree[str] = "leaf"
    print("alias_ptr_tree", ptr_tree(t))
    print("float_literal", isinstance(1.5, float64), isinstance(1.5, float))
