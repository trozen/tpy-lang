# Macro output whose types resolve only in its definition's scope (a type
# parameter, an annotated local): resolved on the expanded body, the same
# as the hand-written twin beside it.
from tpy import int32
from bodymac import forward, replace_body


def identity[T](x: T) -> T:
    return x


# A call macro builds `identity[T](x)` with the caller's type parameter.
def via_macro[T](x: T) -> T:
    return forward(x)  # tpyc: ok


def via_twin[T](x: T) -> T:
    return identity[T](x)


# A function macro's output annotates a local with the function's type
# parameter.
@replace_body(source="r: T = x\nreturn r")
def local_param[T](x: T) -> T:
    return x


def local_param_twin[T](x: T) -> T:
    r: T = x
    return r


# A function macro's output annotates a local with a written type.
@replace_body(source="n: int32 = 7\nreturn n")
def local_typed() -> int32:
    return 0


def local_typed_twin() -> int32:
    n: int32 = 7
    return n


# A function macro's output annotates a local with a generic recursive alias.
type Tree[T] = T | list[Tree[T]]


@replace_body(source="t: Tree[int32] = [4, [5]]\nmatch t:\n    case list() as branches:\n        return len(branches)\n    case _:\n        return 0")
def local_alias() -> int32:
    return 0


def local_alias_twin() -> int32:
    t: Tree[int32] = [4, [5]]
    match t:
        case list() as branches:
            return len(branches)
        case _:
            return 0


def main() -> None:
    print("generic call", via_macro[int32](7), via_twin[int32](7))
    print("local type param", local_param(7), local_param_twin(7))
    print("typed local", local_typed(), local_typed_twin())
    print("recursive alias local", local_alias(), local_alias_twin())
