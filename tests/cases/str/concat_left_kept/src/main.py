# `+` of str and bytes never changes a left operand still in use: one with a name,
# in a container or in a field, that of a temporary object included (its `__del__` prints it).
from typing import Iterator

from tpy import BytesView, String


def make() -> str:
    return "a text made by a call, "


def make_bytes() -> bytes:
    return b"bytes made by a call, "


class Holder:
    text: str
    data: bytes

    def __init__(self) -> None:
        self.text = "a text held by a field, "
        self.data = b"bytes held by a field, "


class Dying:
    text: str
    data: bytes

    def __init__(self) -> None:
        self.text = "a text of a temporary, "
        self.data = b"bytes of a temporary, "

    def __del__(self) -> None:
        print("del:", self.text, self.data)


def str_fresh(x: str) -> None:
    print("str fresh:", make() + "x")  # a call's result on the left
    print("str fresh, param:", make() + x)
    print("str fresh, both:", make() + make())
    print("str fresh, char:", make() + x[0])


def str_chain(a: str, b: str, c: str) -> None:
    print("str chain:", a + b + c)  # the first result is the second's left
    print("str chain, left:", a)
    print("str chain, right group:", a + (b + c))
    print("str chain, again:", a + b + a + b)


def str_named(h: Holder) -> None:
    t = make()
    u = t + "extended by this text"  # t is read afterwards: it stays as it was
    print("str named:", u)
    print("str named, left:", t)
    print("str twice:", t + t)
    print("str twice, left:", t)
    print("str field:", h.text + t)
    print("str field, left:", h.text)
    xs = [t]
    print("str element:", xs[0] + t)
    print("str element, left:", xs[0])


def str_chosen(c: bool) -> None:
    u = make()
    print("str conditional:", (u if c else make()) + "y")  # u is only one arm
    print("str conditional, left:", u)
    print("str or:", (u or "z") + u)
    print("str or, left:", u)
    print("str walrus:", (w := make()) + "x")
    print("str walrus, left:", w)


# CPython runs `__del__` inside the statement, TPy at its end: the result is
# bound first and printed later, so both print the same.
def dying_field(c: bool) -> None:
    r = Dying().text + "!"  # the field is read again by `__del__`
    print("dying str:", r)
    r = (Dying().text if c else Dying().text) + "!"
    print("dying str, conditional:", r)
    b = Dying().data + b"!"
    print("dying bytes:", b)


def view_of_left() -> None:
    xs = [make_bytes()]
    tail: BytesView = xs[0]
    print("bytes, right views left:", xs.pop() + tail)


kept = make()


def str_global() -> None:
    print("str global:", kept + "x")
    print("str global, left:", kept)


def frame_texts() -> Iterator[str]:
    t = make()
    yield t + "x"  # t lives on in the generator
    yield t


def string_left(n: int, x: str) -> None:
    print("String fresh, constructor:", String("a String without a name, ") + x)
    print("String fresh:", str(n) + " is a long number")
    s = String("a String with a name, ")
    print("String named:", s + "extended")
    print("String named, left:", s)


def bytes_fresh(x: bytes) -> None:
    print("bytes fresh:", make_bytes() + b"x")
    print("bytes fresh, param:", make_bytes() + x)
    print("bytes fresh, both:", make_bytes() + make_bytes())
    print("bytes fresh, empty:", make_bytes() + b"")


def bytes_chain(a: bytes, b: bytes, c: bytes) -> None:
    print("bytes chain:", a + b + c)
    print("bytes chain, left:", a)


def bytes_named(h: Holder) -> None:
    t = make_bytes()
    u = t + b"extended by these bytes"
    print("bytes named:", u)
    print("bytes named, left:", t)
    print("bytes twice:", t + t)
    print("bytes twice, left:", t)
    print("bytes field:", h.data + t)
    print("bytes field, left:", h.data)


def with_bytearray() -> None:
    ba = bytearray(b"a bytearray with a name, ")
    print("bytearray left:", ba + b"bytes on the right")  # the result is a bytearray
    print("bytearray left, after:", ba)
    print("bytearray right:", make_bytes() + ba)
    print("bytearray right, after:", ba)


def main() -> None:
    h = Holder()
    str_fresh("a parameter's text")
    str_chain("the first long text, ", "the second long text, ", "the third")
    str_named(h)
    str_chosen(True)
    dying_field(True)
    view_of_left()
    str_global()
    for t in frame_texts():
        print("str in a generator:", t)
    string_left(123456789012345678901234567890, "a parameter's text")
    bytes_fresh(b"a parameter's bytes")
    bytes_chain(b"the first long bytes, ", b"the second long bytes, ", b"the third")
    bytes_named(h)
    with_bytearray()


main()
