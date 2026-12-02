# Truth tests a call nests in another call's argument, boxes, protocols,
# iterators, pointers and consuming dunders, each the explicit call.
from typing import Any, Self, Sized
from tpy import int32, Own, Ptr, take_ptr

# Every M.__bool__ call counts here: a truth dunder reads its object.
calls: list[int32] = [0]


class M:
    def __init__(self, v: bool) -> None:
        self.v = v

    def __bool__(self) -> bool:
        calls[0] += 1
        return self.v


class Ix:
    def __index__(self) -> None:
        print("never read")
        return None


class Tok:
    def __init__(self, v: bool) -> None:
        self.v = v

    def __bool__(self: Own[Self]) -> bool:
        return self.v

    def __len__(self) -> int32:
        return 1


def nested(xs: list[M]) -> None:
    # a filter nested in another call's argument tests its elements
    print("nested", len(list(filter(None, xs))), str(any(xs)), calls[0])  # tpyc: warning(/copies M elements/)
    ys = list(filter(None, xs))  # tpyc: warning(/copies M elements/)
    print("nested decl", len(ys), calls[0])


def named_iter(xs: list[M]) -> bool:
    # a named iterator's elements are its source's
    it = reversed(xs)
    return any(it)  # tpyc: ok


def ptr_truth(p: Ptr[M]) -> bool:
    # the pointee's dunder through the present pointer
    return bool(p)  # tpyc: ok


def consumed() -> None:
    k = Tok(True)
    # a local's last use is the consuming call's: moved, no copy
    print("consumed", bool(k), bool(Tok(False)))  # tpyc: ok


def tok_sized(x: Sized) -> bool:
    # a protocol parameter reaches the conformer's consuming __bool__, not
    # its __len__
    return bool(x)  # tpyc: ok


def main() -> None:
    xs = [M(True), M(False)]
    nested(xs)
    b: Any = Ix()  # tpyc: ok
    print("box unused", 7)
    m = M(True)
    print("named iter", named_iter(xs), calls[0])
    print("ptr", ptr_truth(take_ptr(m)), ptr_truth(Ptr[M]()), calls[0])
    consumed()
    t = Tok(False)
    print("consumed sized", tok_sized(t), tok_sized(Tok(True)))
