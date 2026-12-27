# A `transient=True` method keeps only the argument `args=` names "stored": one it
# only reads may view a temporary and gets no frame slot in a generator.
from typing import Iterator
from tpy import Own, StrView, int32, readonly
from tpy.extern import native, cpp_template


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


# generator: a stored literal gets a frame slot, the read one gets none; the bag
# dies with the frame (BUGS.md#frame-literal-stored-view-dangles)
def literal() -> Iterator[str]:
    b = Bag()
    yield b.put("stored text long enough for the heap", "read")
    yield str(b.at(0))


def main() -> None:
    name = "name" * 10
    function(name)
    for s in lines(name):
        print("generator", s)
    for s in literal():
        print("literal", s)


main()
