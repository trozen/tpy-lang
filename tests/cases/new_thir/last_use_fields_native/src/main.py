# A native function that takes a text by value may empty the variable or field before the other
# operands are worked out: whatever reads it runs first, also by way of a variable that looks at it.
from tpy import *
from tpy.extern import native


@native(cpp_template='[](std::string a, std::string b) {{ return a.append(b); }}(std::string({0}), std::string({1}))', transient=True, result={"a": "adopts"})
def by_value(a: str, b: str) -> str: ...

# The one that is taken over stands behind the other.
@native(cpp_template='[](std::string b, std::string a) {{ return a.append(b); }}(std::string({0}), std::string({1}))', transient=True, result={"a": "adopts"})
def behind(b: str, a: str) -> str: ...


class Doc:
    text: str

    def __init__(self, text: str) -> None:
        self.text = text

    def get(self) -> str:
        return self.text  # tpyc: warning(/returns a copy of str field 'self.text'/)


def louder(s: str) -> str:
    return s + "!"


def a_variable(a: str) -> str:
    t = a + "1"
    v = t
    w = v
    # `louder(w)` reads `t`.
    return by_value(t, louder(w))


def a_variable_behind(a: str) -> str:
    t = a + "2"
    v = t
    # The same with the other order of the operands.
    return behind(v + "!", t)


def a_field(a: str) -> str:
    s = Doc(a + "3")
    v = s.text
    w = v
    # `louder(w)` reads `s.text`.
    return by_value(s.text, louder(w))


def a_field_behind(a: str) -> str:
    s = Doc(a + "4")
    v = s.text
    # The same with the other order of the operands.
    return behind(v + "!", s.text)


def by_the_same_name(a: str) -> str:
    s = Doc(a + "5")
    # Read without another name.
    return by_value(s.text, s.text + "!")


def in_a_method(a: str) -> str:
    s = Doc(a + "6")
    # Read inside of `get`.
    return behind(s.get(), s.text)


def the_text_itself(a: str) -> str:
    s = Doc(a + "7")
    v = s.text
    # Lent, as `v` is that text.
    return behind(v, s.text)


def at_once(p: Doc, q: Doc) -> None:
    # `q` may be `p`, and is here.
    p.text = by_value(p.text, q.text + "!")


G = "of the module"


def of_the_module() -> None:
    global G
    # A variable of the module gets the result at once.
    G = by_value(G, G + "!")


def run(a: str) -> None:
    print(a_variable(a))
    print(a_variable_behind(a))
    print(a_field(a))
    print(a_field_behind(a))
    print(by_the_same_name(a))
    print(in_a_method(a))
    print(the_text_itself(a))
    p = Doc(a + "8")
    at_once(p, p)
    print(p.text)


def main():
    run("short")
    run("a text that is on the heap, ")
    of_the_module()
    print(G)


main()
