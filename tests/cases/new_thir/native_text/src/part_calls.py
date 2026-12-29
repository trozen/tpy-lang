# Calls of native functions, bound by a C++ name or by a C++ text, with every type and every form
# of argument: a parameter, a variable with a value of its own, a view, a constant, `a + b`.
# The arguments that are variables of a module are in main.py.
from tpy import *
from tpy.extern import native


@native("tpy::bytes_from_str")
def bytes_of(s: str) -> bytes: ...

@native("tpy::bytes_hex")
def hex_of(b: bytes) -> str: ...

@native("tpy::bytes_find")
def find(b: bytes, part: bytes) -> int32: ...

@native("tpy::BigInt::abs")
def abs_int(n: int) -> int: ...

@native("std::abs")
def abs_int32(n: int32) -> int32: ...

@native("std::fabs")
def abs_float(x: float) -> float: ...

@native(cpp_template='std::string({0}).append(1, char(33))')
def louder(s: str) -> str: ...

@native(cpp_template='[](::tpy::BytesView b) {{ return ::tpy::Bytes(b.rbegin(), b.rend()); }}({0})')
def reversed_bytes(b: bytes) -> bytes: ...

@native(cpp_template='({0}).pow({1})')
def power(n: int, times: int) -> int: ...

@native(cpp_template='({0} * 2)')
def twice(n: int32) -> int32: ...

@native(cpp_template='({0} / 2)')
def half(x: float) -> float: ...

# The parameter is a protocol, as those of the real `repr` and `hash`.
@native(cpp_template='std::string(::tpy::repr_of({0}))')
def shown(x: readonly[Equatable]) -> str: ...

@native("tpy::__hash__")
def hashed(x: readonly[Equatable]) -> uint64: ...


def texts(s: str, u: str):
    own = s + u
    view = s
    print(bytes_of(s))
    print(bytes_of(own))
    print(bytes_of(view))
    print(bytes_of("a constant"))
    print(bytes_of(s + u))
    print(louder(s))
    print(louder(own))
    print(louder(view))
    print(louder("a constant"))
    print(louder(s + u))
    # Lent, not taken over.
    print(own)


def some_bytes(b: bytes, c: bytes):
    own = b + c
    view = b
    print(hex_of(b))
    print(hex_of(own))
    print(hex_of(view))
    print(hex_of(b"a constant"))
    print(hex_of(b + c))
    print(reversed_bytes(b))
    print(reversed_bytes(own))
    print(reversed_bytes(view))
    print(reversed_bytes(b"a constant"))
    print(reversed_bytes(b + c))
    print(find(own, c))
    print(own)


def ints(n: int, m: int):
    own = n + m
    view = n
    print(abs_int(n))
    print(abs_int(own))
    print(abs_int(view))
    print(abs_int(-100000000000000000000))
    print(abs_int(n + m))
    print(power(n, 2))
    print(power(own, 2))
    print(power(view, 2))
    print(power(-100000000000000000000, 2))
    print(power(n + m, 2))


def small_ints(n: int32, m: int32):
    own = n + m
    print(abs_int32(n))
    print(abs_int32(own))
    print(abs_int32(-3))
    print(abs_int32(n + m))
    print(twice(n))
    print(twice(own))
    print(twice(-3))
    print(twice(n + m))


def floats(x: float, y: float):
    own = x + y
    print(abs_float(x))
    print(abs_float(own))
    print(abs_float(-1.5))
    print(abs_float(x + y))
    print(half(x))
    print(half(own))
    print(half(-1.5))
    print(half(x + y))


def of_a_protocol(s: str, b: bytes, n: int, k: int32, x: float):
    own = s + "!"
    data = b + b"!"
    view = s
    print(shown(s))
    print(shown(own))
    print(shown(view))
    print(shown("a 'constant'"))
    print(shown(s + "!"))
    print(shown(b))
    print(shown(data))
    print(shown(b"a 'constant'"))
    print(shown(b + b"!"))
    print(shown(n))
    print(shown(n + 1))
    print(shown(int(-100000000000000000000)))
    print(shown(k))
    print(shown(k + 1))
    print(shown(x))
    print(shown(k > 1))
    # The same value in a variable, a view, a constant or without a name; that of `k` is another.
    print(hashed(own) == hashed(s + "!"))
    print(hashed(view) == hashed("a text longer than fifteen"))
    print(hashed(data) == hashed(b + b"!"))
    print(hashed(b) == hashed(b"some bytes, more than fifteen"))
    print(hashed(n) == hashed(n + 1 - 1))
    print(hashed(k) == hashed(k + 1))
    print(hashed(x) == hashed(x + 0.0))


def results(s: str, b: bytes, n: int32):
    # Kept and made longer, as any text of its own.
    t = louder(s)
    t += "?"
    print(t)
    data = reversed_bytes(b)
    data += b"?"
    print(data)
    r = shown(s)
    r += louder(r)
    print(r)
    # Passed on.
    print(louder(louder(s) + "-"))
    print(hex_of(bytes_of(louder(s))))
    print(reversed_bytes(reversed_bytes(b)))
    print(shown(shown(b)))
    # Numbers in an expression.
    print(abs_int32(-n) * 2 + twice(abs_int32(n - 9)))
    print(len(louder(s)) + find(b, b"bytes") - abs_int32(n))
    print(power(abs_int(-7), 30) + 1)
    print(abs_float(half(-5.0)) - 0.5)


def in_statements(s: str, n: int32):
    if louder(s) == s + "!" and twice(n) > n:
        print("an if")
    t = s
    while len(louder(t)) < 32:
        t = louder(t)
    print(t)
    for i in range(abs_int32(-3)):
        t = louder(t + shown(i))
    print(t)


def calls():
    s, u = "a text longer than fifteen", " and more"
    b, c = b"some bytes, more than fifteen", b" and more"
    print("texts")
    texts(s, u)
    print("some_bytes")
    some_bytes(b, c)
    print("ints")
    ints(-100000000000000000000, -1)
    print("small_ints")
    small_ints(-20, 5)
    print("floats")
    floats(-2.5, 1.0)
    print("of_a_protocol")
    of_a_protocol(s, b, -100000000000000000000, 7, 2.5)
    print("results")
    results(s, b, 4)
    print("in_statements")
    in_statements(s, 4)
