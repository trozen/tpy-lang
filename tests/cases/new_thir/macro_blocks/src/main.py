# Macros that give statements: where the call stands alone or is all of a `return`. This file: each
# form of the call, the order of the arguments, one macro in another, and the code of the module.
from tpy import *
from bm import (
    clamp, count, grow, is_small, nothing, pair, said, same, show, show_twice, shown_clamp,
)
from part_loops import loops
from part_text import texts
from part_types import types

# A name like those that the compiler gives the variables of macros.
py__tpy_m_x = 70
N = 5
G = "the text of the module"
B = b"the bytes of the module"
big: int = 10 ** 20


def number(n: int32) -> int32:
    print("number")
    print(n)
    return n


def alone(n: int32):
    print("alone")
    show(n + 1)
    # Nothing is declared for a constant, so there are no braces.
    show(3)
    # Nobody uses the result, or there is none.
    clamp(n)
    same(n)
    nothing(n)


def returned(n: int32) -> int32:
    return clamp(n * 2)


def returned_at_once(n: int32) -> int32:
    return same(n)


def returned_chain(n: int32) -> bool:
    return is_small(number(n))


def written_chain(n: int32) -> bool:
    # A block that no macro made is statements here, too.
    return 0 < number(n) < 10


def leaves(n: int32):
    print("leaves")
    if n > 1:
        # Of a macro without a result: the function ends here.
        return show(n)
    elif n > 0:
        return nothing(n)
    print("goes on")


def order():
    print("order")
    # Each argument runs once, in the order that it is written, before the statements.
    pair(number(1), number(2))
    # One that the macro never reads runs, too.
    nothing(number(3))
    same(number(4))


def nested(n: int32) -> int32:
    print("nested")
    show_twice(n)
    show_twice(number(n + 1))
    # The value of the inner macro is that of the outer one.
    return shown_clamp(n + 20)


def under(n: int32):
    print("under")
    if n > 3:
        show(n)
    else:
        show(-n)
    while n > 3:
        n -= 1
        show(n)


def replaced(s: str) -> str:
    global G
    G = "another text of the module"
    return s


def module_variables():
    print("module variables")
    # A look at each is enough: nothing changes them here.
    show(G)
    show(B)
    show(big)
    # The second argument changes the variable, so the first one is a copy.
    pair(G, replaced("from the call"))
    show(G)


def names(py__tpy_m_x: int32):
    print("names")
    __tpy_m_x = 60
    show(4)
    show(py__tpy_m_x)
    show(__tpy_m_x)


def main():
    alone(1)
    print("returned")
    print(returned(4))
    print(returned(50))
    print(returned_at_once(6))
    print(returned_chain(2))
    print(returned_chain(30))
    print(written_chain(2))
    leaves(2)
    leaves(1)
    leaves(0)
    order()
    print(nested(1))
    under(5)
    under(2)
    module_variables()
    names(50)
    types()
    loops()
    texts()


main()
# The variables of a macro are none of the module's.
print("module")
show(py__tpy_m_x)
show(N + 1)
clamp(N)
if N > 4:
    show_twice(N)
for i in range(2):
    count(N)
    show(i)
# Texts: a look at a variable of the module, a copy where an argument changes it, and one of
# the macro that grows.
show(G)
pair(G, replaced("from the module"))
grow(G, 2)
