# The truth test is built where the tested value is analyzed: inside the
# narrowing an `and` applies, once per test, with CPython's result checks.
from tpy import Own
import part_async
import part_builtin_tested
import part_consuming
import part_placement
import part_results
import part_selects
import part_tested
import part_unions
import part_value_chains


class A:
    def __init__(self, v: bool) -> None:
        self.v = v

    def __bool__(self) -> bool:
        print("A.__bool__")
        return self.v


class B:
    def __init__(self, n: int) -> None:
        self.n = n

    def __len__(self) -> int:
        print("B.__len__")
        return self.n


def union_and(u: A | B) -> bool:
    # the test of `u` runs on the member the isinstance narrowed it to
    if isinstance(u, A) and u:  # tpyc: ok
        return True
    return False


def optional_and(o: A | None) -> bool:
    # the narrowed `o` is tested with no further None check
    if o is not None and o:  # tpyc: ok
        return True
    return False


def optional_tested(o: A | None) -> tuple[bool, bool]:
    # `bool(...)` / a used `not` keep the narrowing an `if` keeps
    return bool(o is not None and o), not (o is not None and o)  # tpyc: ok


def mk(v: int) -> Own[A] | None:
    if v == 0:
        return None
    return A(v > 1)


def optional_rvalue() -> None:
    for i in range(3):
        # a fresh Optional tested once, its payload's __bool__ called
        if mk(i):
            print("rvalue", i, "yes")
        else:
            print("rvalue", i, "no")
    f0 = True
    if f0 and mk(2):  # tpyc: ok
        print("rvalue and yes")


def main() -> None:
    u1 = union_and(A(True))
    u2 = union_and(A(False))
    u3 = union_and(B(1))
    print("union and", u1, u2, u3)
    o1 = optional_and(A(True))
    o2 = optional_and(None)
    print("optional and", o1, o2)
    t1 = optional_tested(A(True))
    t2 = optional_tested(None)
    print("optional tested", t1, t2)
    optional_rvalue()
    part_results.main()
    part_selects.main()
    part_placement.main()
    part_consuming.main()
    part_tested.main()
    part_unions.main()
    part_async.main()
    part_builtin_tested.main()
    part_value_chains.main()


main()
