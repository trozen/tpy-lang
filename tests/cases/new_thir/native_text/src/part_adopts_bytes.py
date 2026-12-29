# What a native function takes over may be gone before the other operands are worked out: whatever
# reads the variable runs first. Where the function makes the value it takes over anew, the lines
# show one that would be shorter otherwise.
from tpy import *
from tpy.extern import native


# By value: the parameter is made as soon as the argument is worked out.
@native(cpp_template='[](::tpy::Bytes a, ::tpy::Bytes b) {{ a.insert(a.end(), b.begin(), b.end()); return a; }}(::tpy::Bytes({0}), ::tpy::Bytes({1}))', transient=True, result={"a": "adopts"})
def by_value(a: bytes, b: bytes) -> bytes: ...

# The one that is taken over stands behind the other.
@native(cpp_template='[](::tpy::Bytes b, ::tpy::Bytes a) {{ a.insert(a.end(), b.begin(), b.end()); return a; }}(::tpy::Bytes({0}), ::tpy::Bytes({1}))', transient=True, result={"a": "adopts"})
def behind(b: bytes, a: bytes) -> bytes: ...

@native(cpp_template='[](::tpy::Bytes&& a, ::tpy::BytesView b) {{ a.insert(a.end(), b.begin(), b.end()); return ::tpy::Bytes(a); }}(::tpy::Bytes({0}), {1})', transient=True, result={"a": "adopts"})
def in_text(a: bytes, b: bytes) -> bytes: ...

@native("tpy::bytes_concat", transient=True, result={"a": "adopts"})
def by_reference(a: bytes, b: bytes) -> bytes: ...

@native(cpp_template='[](::tpy::Bytes a, size_t n) {{ a.insert(a.end(), n, 46); return a; }}(::tpy::Bytes({0}), static_cast<size_t>({1}))', transient=True, result={"a": "adopts"})
def dots(a: bytes, n: int32) -> bytes: ...

@native(cpp_template='[](::tpy::Bytes a, ::tpy::Bytes b, ::tpy::Bytes c) {{ return ::tpy::bytes_concat(::tpy::bytes_concat(a, b), c); }}(::tpy::Bytes({0}), ::tpy::Bytes({1}), ::tpy::Bytes({2}))', transient=True, result={"b": "adopts"})
def three(a: bytes, b: bytes, c: bytes) -> bytes: ...

@native(cpp_template='[](::tpy::Bytes a, ::tpy::Bytes b, ::tpy::Bytes c) {{ return ::tpy::bytes_concat(::tpy::bytes_concat(a, b), c); }}(::tpy::Bytes({0}), ::tpy::Bytes({1}), ::tpy::Bytes({2}))', transient=True, result={"a": "adopts", "b": "adopts"})
def two_of_three(a: bytes, b: bytes, c: bytes) -> bytes: ...

# A view of what it is given.
@native(cpp_template='::tpy::BytesView({0}).first(static_cast<size_t>({1}))', transient=True)
def cut(s: bytes, n: int32) -> bytes: ...

@native(cpp_template='(static_cast<void>({2}), ::tpy::bytes_concat({0}, {1}))', transient=True, result={"a": "adopts"})
def append(a: bytes, b: bytes, n: int32) -> bytes: ...

@native(cpp_template='std::string(::tpy::repr_of({0}))', transient=True, result={"x": "adopts"})
def shown(x: readonly[Equatable]) -> str: ...


def on_either_side(s: bytes):
    t = s + b"."
    t = by_value(t, t + b"!")
    print(t)
    t = s + b"."
    t = behind(t + b"!", t)
    print(t)
    t = s + b"."
    t = in_text(t, t + b"!")
    print(t)
    t = s + b"."
    t = by_reference(t, t + b"!")
    print(t)
    t = s + b"."
    # Two readers around it.
    t = three(t + b"<", t, b">" + t)
    print(t)


def of_a_number(s: bytes):
    t = s + b"."
    t = dots(t, len(t))
    print(t)


def nested(s: bytes):
    t = s + b"."
    u = s + b":"
    t = by_value(t, by_value(u, u + b"-") + t)
    print(t)
    # Nobody reads `t` here, so nothing runs before the rest.
    t = by_value(t, s + b",")
    print(t)


def in_conditions(s: bytes, c: bool):
    t = s + b"."
    if by_value(t, t + b"!") == s + b"." + s + b".!":
        print("an if")
    t = s + b"."
    print(c and behind(t + b"!", t) == s + b"." + s + b".!")
    t = s + b"."
    while len(dots(t, len(t))) < 60:
        t = dots(t, len(t))
    print(t)
    t = s + b"."
    # Each round has a new text, which only the condition reads.
    rounds = 0
    while len(dots(t, len(t))) > 40:
        t = b"short"
        rounds += 1
    print(rounds)
    t = s + b"."
    print(b"a" < by_value(t, t + b"!") <= s + b"." + s + b".!")
    t = s + b"."
    n = 0
    for i in range(len(dots(t, len(t)))):
        n += 1
    print(n)


def in_an_or(s: bytes, c: bool):
    t = s + b"."
    print(c or by_value(t, t + b"!") == s + b"." + s + b".!")
    t = s + b"."
    if c:
        print("an if")
    elif by_value(t, t + b"!") == s + b"." + s + b".!":
        print("an elif")


def returned(s: bytes) -> bytes:
    t = s + b"."
    return by_value(t, t + b"!")


def of_a_parameter(t: bytes):
    t = t + b"."
    t = by_value(t, t + b"!")
    print(t)


def two_at_once(s: bytes):
    t = s + b"."
    u = s + b":"
    # The third reads both.
    t = two_of_three(t, u, t + u)
    print(t)


def mark(n: int32) -> int32:
    print(n)
    return n


def saved_anyway(s: bytes) -> bytes:
    t = s + b"."
    # The view of `t` is saved for the order of the marks, so `t` is handed over without a copy.
    return append(t, cut(t, mark(6)), mark(2))


def to_a_protocol(s: bytes):
    t = s + b"."
    print(shown(s))
    print(shown(t))
    print(shown(s + b"!"))


def adopts_bytes():
    s = b"a text longer than fifteen"
    print("on_either_side")
    on_either_side(s)
    print("of_a_number")
    of_a_number(s)
    print("nested")
    nested(s)
    print("in_conditions")
    in_conditions(s, True)
    in_conditions(s, False)
    print("in_an_or")
    in_an_or(s, True)
    in_an_or(s, False)
    print("returned")
    print(returned(s))
    print("of_a_parameter")
    of_a_parameter(s)
    print("two_at_once")
    two_at_once(s)
    print("saved_anyway")
    print(saved_anyway(s))
    print("to_a_protocol")
    to_a_protocol(s)
