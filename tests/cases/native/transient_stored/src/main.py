# What a binding keeps of its arguments (`transient=True`, `args=` "stored"),
# and the static view a text literal arrives as (`part_kept`, `part_form`, `part_str`).
from typing import Iterator
from tpy import Own, StrView, int32, readonly
from tpy.extern import native, cpp_template

import part_form
import part_kept
import part_str


@native("std::vector<std::string_view>")
class Bag:
    def __init__(self) -> None: ...

    @cpp_template("({self}.push_back({0}), std::string({1}))",
                  transient=True, args={"item": "stored"})
    def put(self, item: StrView, label: StrView) -> str: ...

    @native("at", transient=True)
    @readonly
    def at(self, i: int32) -> StrView: ...


class Label:
    text: str

    def __init__(self) -> None:
        self.text = "label" * 4


def fresh() -> Own[Label]:
    return Label()


# function: the read argument is a view of a temporary
def function(name: str) -> None:
    b = Bag()
    print("function", b.put(name, fresh().text))  # tpyc: ok
    print("function", b.put(label=fresh().text, item=name))  # tpyc: ok
    print("function", b.at(0), b.at(1))


# generator: the read argument is a literal, the stored one outlives the frame
def lines(item: StrView) -> Iterator[str]:
    b = Bag()
    yield b.put(item, "first")
    yield b.put(label="second", item=item)
    yield str(b.at(0)) + str(b.at(1))


# generator: neither literal gets a frame slot; the bag outlives the frame
def literal(b: Bag) -> Iterator[str]:
    yield b.put("stored text long enough for the heap", "read")
    yield str(b.at(0))


# module-level statement: a literal at a binding, both spellings
print("module", part_form.kind("abc"), part_form.pick(StrView("abc")))


def main() -> None:
    name = "name" * 10
    function(name)
    for s in lines(name):
        print("generator", s)
    b = Bag()
    for s in literal(b):
        print("literal", s)
    fillers = part_kept.churn()
    # the kept view reads the literal, not a string freed with the frame
    print("literal", b.at(0), len(fillers))
    part_kept.main()
    part_form.main()
    part_str.main()


main()
