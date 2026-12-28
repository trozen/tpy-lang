# A parameter of the type `int`: the function that assigns it does so to its own.
from tpy import *


def factorial(n: int) -> int:
    r: int = 1
    while n > 1:
        r = r * n
        n = n - 1
    return r


def assigned_first(n: int) -> int:
    n = 5
    n = 300000000000000000000
    return n


def assigned_in_one_branch(n: int, yes: bool) -> int:
    if yes:
        n += 1
    return n


def assigned_by_a_loop(n: int) -> int:
    for n in range(3):
        pass
    return n


def recursive(n: int, depth: int32) -> int:
    if depth == 0:
        return n
    before = n
    n = n * 3
    after = recursive(n, depth - 1)
    return after + n + before


def with_default(n: int = 100000000000000000000) -> int:
    n += 1
    return n


def only_read(a: int, b: int) -> int:
    return a * b


def passes_on(a: int) -> int:
    return only_read(a, a) + factorial(only_read(a, 1))


def new_(n: int, int32_t: int) -> int:
    # Names that C++ keeps for itself.
    int32_t += n
    return int32_t


def parameters():
    print(factorial(30))
    x: int = 100000000000000000000
    print(assigned_first(x))
    print(assigned_in_one_branch(x, True))
    print(assigned_in_one_branch(x, False))
    print(assigned_by_a_loop(x))
    print(recursive(x, 4))
    # Nothing that was called has changed it.
    print(x)
    print(with_default())
    print(with_default())
    print(with_default(x))
    print(passes_on(20))
    x = factorial(assigned_in_one_branch(20, True))
    print(x)
    print(new_(x, x))
