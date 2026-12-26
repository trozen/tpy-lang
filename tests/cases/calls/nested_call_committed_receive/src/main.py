# A constructor or conversion nested in an overloaded or generic call's
# argument checks its own arguments at the committing slot, like any call
# argument, not only under the outer call's probe: one section per call
# path.
from typing import Iterable
from tpy import int8, int32, int64, Own, copy, dispatch


def keep(x: Own[int32]) -> bool:
    return bool(x % 2)


@dispatch
def take(b: bool) -> int:
    return 1 if b else 0


@dispatch
def take(b: str) -> int:
    return 2


def size[T](values: list[T]) -> int:
    return len(values)


class Node:
    def __init__(self, n: int32) -> None:
        self.n = n


class Wrap:
    def __init__(self, v: int8 | int64) -> None:
        self.v = v


def drain[T](xs: Iterable[Own[T]], seed: list[T]) -> list[T]:
    for x in xs:
        seed.append(x)
    return seed


def constructors(xs: list[int32]) -> None:
    # each constructor path over an argument that takes its elements over: one
    # checked only at the probe leaves codegen no hand-over record for them
    print("explicit_filter", len(list[int32](filter(keep, xs))))
    print("str_drain", take(str(drain(xs, []))))
    print("bool_drain", take(bool(drain(xs, []))))
    print("isinstance_drain", take(isinstance(drain(xs, []), str)))
    # a reference element: the copy into the list is reported
    node = Node(5)
    print("ref_element", len(list([node])), node.n)  # tpyc: warning(/copies Node into owned storage/)
    # a class as the callback, its parameter a union
    boxes = list(map(Wrap, [1, 2, 3]))
    print("class_factory", len(boxes), boxes[2].v)


def main() -> None:
    xs: list[int32] = [1, 2, 3]
    # generic builtin constructor inside an overloaded call
    print("sum_list_range", sum(list(range(5))))
    # its argument's callable takes its elements over
    print("len_list_filter", len(list(filter(keep, xs))))
    print("len_set_range", len(set(range(6))))
    print("sorted_list_range", len(sorted(list(range(7)))))
    n = len(list(range(8)))
    print("bound_len", n)
    # the explicit generic constructor
    print("explicit_list", len(list[int32](range(9))))
    print("dict_zip_filter", len(dict(zip(xs, filter(keep, xs)))))
    print("list_map", len(list(map(keep, xs))))
    # a generic function in place of len
    print("generic_size", size(list(filter(keep, xs))))
    # a user generic taking its elements over, no callback
    print("user_drain", len(list(drain(xs, []))))
    # the template constructor str(...) and the copy() intrinsic
    print("str_list", str(list(filter(keep, xs))))
    print("copy_list", len(copy(list(filter(keep, xs)))))
    # a truth-tested constructor argument and an isinstance subject
    print("bool_range", take(bool(range(5))), take(isinstance(range(6), int)))
    constructors([1, 2, 3])


main()
