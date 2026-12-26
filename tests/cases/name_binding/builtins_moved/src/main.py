# The names TPy adds beside the builtins live in `tpy`, and `TextIO` / `BinaryIO`
# in `typing`, as in CPython: each is a type and a function once imported.
from typing import BinaryIO, TextIO
import typing
from tpy import (
    Own, Range, basic_slice, dict_items, dict_keys, dict_values, int32, open_binary, open_text,
)
import part_own_names
import part_star


def log(out: TextIO, text: str) -> None:
    out.write(text)


# The qualified spelling names the same class.
def first_line(f: typing.TextIO) -> str:
    return f.readline()


def dump(out: BinaryIO, data: bytes) -> None:
    out.write(data)


class Journal:
    def write_all(self, out: TextIO, lines: list[str]) -> None:
        for line in lines:
            out.write(line + "\n")


def files() -> None:
    with open("moved.txt", "w") as f:
        log(f, "one\n")
        Journal().write_all(f, ["two", "three"])
    with open("moved.txt") as f:
        print("file:", first_line(f).strip(), first_line(f).strip())
    with open("moved.bin", "wb") as b:
        dump(b, b"abc")
    r = open_binary("moved.bin")
    print("binary:", len(r.read()))
    r.close()
    t = open_text("moved.txt")
    print("text:", t.read().strip().replace("\n", " "))
    t.close()


# A mode of the other kind is refused before the file is opened, so its text
# is still there.
def modes() -> None:
    try:
        open_binary("moved.txt", "w").close()
    except ValueError as e:
        print("binary:", e)
    try:
        open_text("moved.txt", "wb").close()
    except ValueError as e:
        print("text:", e)
    with open_text("moved.txt") as t:
        print("kept:", len(t.read()))


# A field holding a file, which only a move can fill.
class Keeper:
    out: TextIO

    def __init__(self, out: Own[TextIO]) -> None:
        self.out = out


def keep() -> None:
    k = Keeper(open("kept.txt", "w"))
    k.out.write("field")
    k.out.close()
    with open("kept.txt") as f:
        print("field:", f.read())


def total(r: Range[int32]) -> int32:
    n = 0
    for i in r:
        n += i
    return n


# Only compiled: a view argument has no lowering yet
# (BUGS.md#dict-view-argument-rejected).
def count(ks: dict_keys[str, int32], vs: dict_values[str, int32],
          its: dict_items[str, int32]) -> int32:
    n = 0
    for k in ks:
        n += len(k)
    for v in vs:
        n += v
    for k, v in its:
        n += len(k) * v
    return n


def cut(xs: list[int32], at: basic_slice) -> int32:
    return len(xs[at])


def main() -> None:
    files()
    modes()
    keep()
    print("range:", total(range(4)), isinstance(range(4), Range))
    print("slice:", cut([1, 2, 3, 4], basic_slice(1, 3)))
    part_star.main()
    part_own_names.main()


main()
