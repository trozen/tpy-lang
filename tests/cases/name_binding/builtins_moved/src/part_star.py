# The same names through a star import.
from tpy import *
from typing import *


def size(f: TextIO) -> int:
    return len(f.read())


def main() -> None:
    w = open_text("star.txt", "w")
    w.write("star")
    w.close()
    with open("star.txt") as f:
        print("star:", size(f))
