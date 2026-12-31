# A module that calls its own `print`.
from part_plain import plain


def print(x: str, y: str) -> None:
    plain("own " + x + y)


def run() -> None:
    print("a", "b")
