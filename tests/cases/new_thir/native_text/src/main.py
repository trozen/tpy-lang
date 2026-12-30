# Calls of native functions. The C++ text of one is one value, takes whole arguments, and runs them
# in Python's order wherever the text has them. What it gives may be a view, which is copied in time.
# Here is also what needs a variable of the module, as an argument or taken over, and the calls at
# module level; the other files have the rest.
from tpy import *
from tpy.extern import native
from part_adopts import adopts, behind, by_value, dots
from part_adopts_bytes import adopts_bytes, behind as behind_bytes, by_value as by_value_bytes
from part_calls import (
    abs_float, abs_int, abs_int32, bytes_of, calls, half, hashed, hex_of, louder, power,
    reversed_bytes, shown, twice)
from part_counters import counters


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

# What these give is a view of what they are given.
@native(cpp_template='::tpy::BytesView({0}).first({1})', transient=True)
def first_bytes(b: bytes, n: int32) -> bytes: ...

@native(cpp_template='::std::string_view({0}).substr(0, {1})', transient=True)
def first_of(s: str, n: int32) -> str: ...

# Nothing calls these two, so it does not matter that they cannot be called yet.
@native
def __init__(n: int32) -> None: ...

@native
def unused(n: int32) -> int32: ...


G = 4
DATA = b"bytes of the module, longer than fifteen"
TEXT = "a text of the module, longer than fifteen"
big = int(-100000000000000000000)
RATIO = -2.5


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


def cut(b: bytes, s: str) -> None:
    global DATA, TEXT
    # Into the variable that the view looks at.
    DATA = first_bytes(DATA, 30)
    TEXT = first_of(TEXT, 30)
    print(DATA)
    print(TEXT)
    # And of a value that is gone after the statement.
    data = b + b" and more"
    text = s + " and more"
    data = first_bytes(data + b"?", 28)
    text = first_of(text + "?", 28)
    data += b"!"
    text += "!"
    print(data)
    print(text)
    # A view is printed as what it looks at.
    print(first_bytes(b, 5))
    print(first_of(s, 6))



def text_of_the_module() -> str:
    return TEXT + "?"


def data_of_the_module() -> bytes:
    return DATA + b"?"


def adopted_from_the_module(s: str) -> None:
    global DATA, TEXT
    # The call says nothing of the variable, but reads it.
    TEXT = by_value(TEXT, text_of_the_module())
    print(TEXT)
    TEXT = behind(text_of_the_module(), TEXT)
    print(TEXT)
    DATA = by_value_bytes(DATA, data_of_the_module())
    print(DATA)
    DATA = behind_bytes(data_of_the_module(), DATA)
    print(DATA)
    t = s + "."
    # What runs before the reader and changes what that needs still runs before it.
    t = dots(t, say(G) + len(t) + say(G))
    print(t)


def of_the_module() -> None:
    # Arguments that are variables of the module.
    print(bytes_of(TEXT))
    print(louder(TEXT))
    print(shown(TEXT))
    print(hashed(TEXT) == hashed(TEXT + ""))
    print(hex_of(DATA))
    print(reversed_bytes(DATA))
    print(shown(DATA))
    print(abs_int(big))
    print(power(big, 2))
    print(shown(big))
    print(abs_int32(G))
    print(twice(G))
    print(shown(G))
    print(abs_float(RATIO))
    print(half(RATIO))
    print(shown(RATIO))


print(one_value(5))
in_order(1)
print(turned(b=say(7), a=8))
cut(b"bytes that are given", "a text that is given")
adopts()
adopts_bytes()
adopted_from_the_module("a text that is given")
calls()
counters()
of_the_module()
# The same at module level.
print(louder(TEXT))
if abs_int(big) > 1 and shown(DATA) != shown(TEXT):
    print(twice(abs_int32(G - 90)))
LOUD = louder(TEXT)
LOUD += "?"
for i in range(twice(1)):
    LOUD = louder(LOUD + shown(i))
print(LOUD)
LOUD = by_value(LOUD, LOUD + ".")
print(LOUD)
DATA = b"of the module, longer than fifteen"
DATA = by_value_bytes(DATA, DATA + b".")
print(DATA)
