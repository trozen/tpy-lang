# A store takes over what a variable has that nobody needs afterwards, of every type that is
# expensive to copy. Here: stores to fields and variables of the module; `part_kept`: the copies.
from tpy import *
from part_counters import counters
from part_kept import kept
from part_locals import locals_
from part_macros import macros
from part_saved import saved

G = "of the module"
B = b"of the module"
big: int = 1


class Doc:
    text: str
    raw: bytes
    size: int

    def __init__(self, text: str) -> None:
        self.text = text
        self.raw = b""
        self.size = 0

    def rename(self, a: str) -> None:
        name = a + ", renamed"
        self.text = name


def to_fields(d: Doc, a: str, b: bytes, n: int) -> None:
    out = a + ", in a field"
    # Of each type the last use.
    d.text = out
    raw = b + b", in a field"
    d.raw = raw
    size = n * n
    d.size = size


def to_the_module(a: str, b: bytes, n: int) -> None:
    global G, B, big
    out = a + ", in the module"
    G = out
    raw = b + b", in the module"
    B = raw
    size = n * n
    big = size


def changes() -> str:
    global G
    G += "+"
    return "changed"


def changes_bytes() -> bytes:
    global B
    B += b"+"
    return b"changed"


def saved_from_the_module() -> None:
    global G
    # `G` is read before it changes, once for each sum.
    print(G + changes())
    print(G + changes() + changes())
    G = G + changes()
    print(G)
    print(B + changes_bytes())
    print(B)


def saved_in_a_condition(a: str) -> int32:
    n = 0
    # Saved anew in each round.
    while G + changes() != a and n < 3:
        n += 1
    return n


def kept_in_the_module(d: Doc) -> None:
    # A variable of the module is never given away: others may read it.
    d.text = G


def of_a_parameter(d: Doc, t: str) -> None:
    # It has its own text from here on.
    t += ", longer"
    d.text = t


def on_one_way(d: Doc, a: str, c: bool) -> str:
    t = a + ", on one way"
    if c:
        # On this way nobody reads `t` again, on the other one `return` does.
        d.text = t
        return "stored"
    return t


def then_filled_again(d: Doc, a: str) -> str:
    t = a + ", the first"
    # What is read later is another text.
    d.text = t
    t = a + ", the second"
    return t


def stops(d: Doc, a: str) -> None:
    t = a + ", until it stops"
    while True:
        # Behind this no round comes.
        d.text = t
        break


def main():
    d = Doc("empty")
    to_fields(d, "a text", b"some bytes", 10 ** 20)
    print(d.text)
    print(d.raw)
    print(d.size)
    d.rename("a text")
    print(d.text)
    to_the_module("a text", b"some bytes", 10 ** 20)
    print(G)
    print(B)
    print(big)
    saved_from_the_module()
    print(saved_in_a_condition("another text"))
    kept_in_the_module(d)
    print(d.text)
    print(G)
    of_a_parameter(d, "a parameter")
    print(d.text)
    print(on_one_way(d, "a text", True))
    print(on_one_way(d, "a text", False))
    print(d.text)
    print(then_filled_again(d, "a text"))
    print(d.text)
    stops(d, "a text")
    print(d.text)
    locals_()
    saved()
    macros()
    counters()
    kept()


main()
