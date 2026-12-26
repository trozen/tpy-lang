# `args=` "stored" beside `transient=True`: the binding keeps that argument, so
# a view of a temporary's storage is refused there (docs/NATIVE_INTEROP.md).
from tpy import Own, StrView
from tpy.extern import native


@native("std::vector<std::string_view>")
class Bag:
    def __init__(self) -> None: ...

    @native("push_back", transient=True, args={"s": "stored"})
    def add(self, s: StrView) -> None: ...


class Label:
    text: str

    def __init__(self) -> None:
        self.text = "label" * 10


def fresh() -> Own[Label]:
    return Label()


def main() -> None:
    b = Bag()
    # The label dies at the end of the statement; the bag keeps the view.
    b.add(fresh().text)  # tpyc: error(/arg\.lends_from_temporary/)


main()
