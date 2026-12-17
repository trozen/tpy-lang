# A macro may add or remove a `yield`: whether a def is a generator follows
# its body as the last macro left it, for every kind of def a macro reaches.
from typing import Iterator
from tpy import int32
import part_call
import part_declared
import part_defaults
import part_iter
import part_kept_chain
import part_reuse
import part_shared
from genmac import (MakeGen, add_items, add_plain_iter, body_yield3,
                    drop_nested_yield, drop_yield)


# Free function: the macro turns the body into `yield 3` -- a generator.
@body_yield3
def gen() -> Iterator[int32]:  # tpyc: ok
    pass


# Free function: the macro removes the `yield` -- a plain function.
@drop_yield
def plain() -> int32:  # tpyc: ok
    yield 1
    return 5


class Holder:
    def __init__(self, n: int32) -> None:
        self.n = n

    # Method made a generator by its macro.
    @body_yield3
    def three(self) -> Iterator[int32]:  # tpyc: ok
        pass

    # A staticmethod generator is refused; the macro removes its `yield`.
    @staticmethod
    @drop_yield
    def seven() -> int32:  # tpyc: ok
        yield 0
        return 7


# A nested generator is refused; the macro removes the nested `yield`.
@drop_nested_yield
def outer() -> int32:
    def inner() -> int32:  # tpyc: ok
        yield 0
        return 9
    return inner()


# Class macro: `ast.function` and the quoted spelling both add generators.
@add_items
class Pair:
    def __init__(self, a: int32) -> None:
        self.a = a


# Class macro: an `__iter__` built without `is_method` returns
# `iter(range(3))` -- a method of the class, so no generator is needed.
@add_plain_iter
class Range3:  # tpyc: ok
    def __init__(self) -> None:
        pass


def main() -> None:
    print("free_gen", list(gen()))
    print("free_plain", plain())
    print("method_gen", list(Holder(1).three()))
    print("static_plain", Holder.seven())
    print("outer_plain", outer())
    # Builder: the emitted function's quoted body yields.
    m = MakeGen()
    g = m.build()
    print("builder_gen", list(g))
    # A macro observes a quoted def's yield before expansion (prints 10).
    o = MakeGen()
    n = o.observe()
    print("observer", n)
    p = Pair(5)
    print("class_macro_gen", list(p.items()))
    print("quoted_gen", list(p.tens()))
    print("added_plain_iter", [x for x in Range3()])
    part_defaults.main()
    part_iter.main()
    part_shared.main()
    part_reuse.main()
    part_call.main()
    part_kept_chain.main()
    part_declared.main()


main()
