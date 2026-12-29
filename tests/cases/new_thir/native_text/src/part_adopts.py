# What a native function takes over may be gone before the other operands are worked out: whatever
# reads the variable runs first. Where the function makes the text it takes over anew, the lines
# show one that would be shorter otherwise.
from tpy import *
from tpy.extern import native


# By value: the parameter is made as soon as the argument is worked out.
@native(cpp_template='[](std::string a, std::string b) {{ return a.append(b); }}(std::string({0}), std::string({1}))', transient=True, result={"a": "adopts"})
def by_value(a: str, b: str) -> str: ...

# The one that is taken over stands behind the other.
@native(cpp_template='[](std::string b, std::string a) {{ return a.append(b); }}(std::string({0}), std::string({1}))', transient=True, result={"a": "adopts"})
def behind(b: str, a: str) -> str: ...

@native(cpp_template='std::string({0}).append({1})', transient=True, result={"a": "adopts"})
def in_text(a: str, b: str) -> str: ...

@native("tpy::str_concat", transient=True, result={"a": "adopts"})
def by_reference(a: str, b: str) -> str: ...

@native(cpp_template='[](std::string a, size_t n) {{ return a.append(n, char(46)); }}(std::string({0}), static_cast<size_t>({1}))', transient=True, result={"a": "adopts"})
def dots(a: str, n: int32) -> str: ...

@native(cpp_template='[](std::string a, std::string b, std::string c) {{ return a.append(b).append(c); }}(std::string({0}), std::string({1}), std::string({2}))', transient=True, result={"b": "adopts"})
def three(a: str, b: str, c: str) -> str: ...

@native(cpp_template='[](std::string a, std::string b, std::string c) {{ return a.append(b).append(c); }}(std::string({0}), std::string({1}), std::string({2}))', transient=True, result={"a": "adopts", "b": "adopts"})
def two_of_three(a: str, b: str, c: str) -> str: ...

# A view of what it is given.
@native(cpp_template='std::string_view({0}).substr(0, static_cast<size_t>({1}))', transient=True)
def cut(s: str, n: int32) -> str: ...

@native(cpp_template='(static_cast<void>({2}), ::tpy::str_concat({0}, {1}))', transient=True, result={"a": "adopts"})
def append(a: str, b: str, n: int32) -> str: ...

# What is given to a protocol may be a number, too.
@native(cpp_template='std::string(::tpy::repr_of({0}))', transient=True, result={"x": "adopts"})
def shown(x: readonly[Equatable]) -> str: ...


def on_either_side(s: str):
    t = s + "."
    t = by_value(t, t + "!")
    print(t)
    t = s + "."
    t = behind(t + "!", t)
    print(t)
    t = s + "."
    t = in_text(t, t + "!")
    print(t)
    t = s + "."
    t = by_reference(t, t + "!")
    print(t)
    t = s + "."
    # Two readers around it.
    t = three(t + "<", t, ">" + t)
    print(t)


def of_a_number(s: str):
    t = s + "."
    t = dots(t, len(t))
    print(t)


def nested(s: str):
    t = s + "."
    u = s + ":"
    t = by_value(t, by_value(u, u + "-") + t)
    print(t)
    # Nobody reads `t` here, so nothing runs before the rest.
    t = by_value(t, s + ",")
    print(t)


def in_conditions(s: str, c: bool):
    t = s + "."
    if by_value(t, t + "!") == s + "." + s + ".!":
        print("an if")
    t = s + "."
    print(c and behind(t + "!", t) == s + "." + s + ".!")
    t = s + "."
    while len(dots(t, len(t))) < 60:
        t = dots(t, len(t))
    print(t)
    t = s + "."
    # Each round has a new text, which only the condition reads.
    rounds = 0
    while len(dots(t, len(t))) > 40:
        t = "short"
        rounds += 1
    print(rounds)
    t = s + "."
    print("a" < by_value(t, t + "!") <= s + "." + s + ".!")
    t = s + "."
    n = 0
    for i in range(len(dots(t, len(t)))):
        n += 1
    print(n)


def in_an_or(s: str, c: bool):
    t = s + "."
    print(c or by_value(t, t + "!") == s + "." + s + ".!")
    t = s + "."
    if c:
        print("an if")
    elif by_value(t, t + "!") == s + "." + s + ".!":
        print("an elif")


def returned(s: str) -> str:
    t = s + "."
    return by_value(t, t + "!")


def of_a_parameter(t: str):
    t = t + "."
    t = by_value(t, t + "!")
    print(t)


def two_at_once(s: str):
    t = s + "."
    u = s + ":"
    # The third reads both.
    t = two_of_three(t, u, t + u)
    print(t)


def mark(n: int32) -> int32:
    print(n)
    return n


def saved_anyway(s: str) -> str:
    t = s + "."
    # The view of `t` is saved for the order of the marks, so `t` is handed over without a copy.
    return append(t, cut(t, mark(6)), mark(2))


def to_a_protocol(s: str, n: int, k: int32, x: float):
    t = s + "."
    m = n * n
    print(shown(s))
    print(shown(t))
    print(shown(s + "!"))
    print(shown(n))
    print(shown(m))
    print(shown(n + 1))
    print(shown(int(k)))
    # These have nothing to take over.
    print(shown(k))
    print(shown(k + 1))
    print(shown(k > 1))
    print(shown(x + 1.0))
    print(shown(5))


def adopts():
    s = "a text longer than fifteen"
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
    to_a_protocol(s, 100000000000000000000, 7, 1.5)
