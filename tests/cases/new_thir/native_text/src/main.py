# The C++ text of a native function is one value, takes whole arguments, and runs them
# in Python's order wherever the text has them.
from tpy import *
from tpy.extern import native


@native(cpp_template='{0} * 10 - {1}')
def joined(a: int32, b: int32) -> int32: ...

@native(cpp_template='void({1}), {0}')
def first(a: int32, b: int32) -> int32: ...

@native(cpp_template='{0} + 1')
def after(a: int32) -> int32: ...

@native(cpp_template='[](auto a, auto b) {{ ::std::cout << b << a << "\\n"; }}({0}, {1})')
def show(a: int32, b: int32) -> None: ...

@native(cpp_template='({1} * 10 + {0})')
def turned(a: int32, b: int32) -> int32: ...

# Nothing calls these two, so it does not matter that they cannot be called yet.
@native
def __init__(n: int32) -> None: ...

@native
def unused(n: int32) -> int32: ...


G = 4


def say(n: int32) -> int32:
    global G
    G += 1
    print(n)
    return n


def same(n: int32) -> int32:
    return n


def one_value(n: int32) -> int32:
    # Each argument is one value in the text, whatever stands around it there.
    print(joined(n + 1, -1))
    print(joined(after(n), after(n)))
    x = first(n, 9)
    after(x)
    show(n + 1, 2)
    return same(first(x, 8)) * after(n)


def in_order(n: int32) -> None:
    # The arguments run in the order of the call, not of the text or the parameters.
    print(turned(say(8), say(9)))
    print(turned(b=say(3), a=n))
    print(turned(b=G, a=n + 1))
    print(turned(b=G, a=say(6)))
    print(turned(b=say(5), a=say(6)))


print(one_value(5))
in_order(1)
print(turned(b=say(7), a=8))
