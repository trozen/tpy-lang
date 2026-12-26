# Importing a function that returns a class does not bind the class's name.
from shapes import make


def width(b: Box) -> int:  # tpyc: error(/Unknown type: Box/)
    return b.w


print(width(make()))
