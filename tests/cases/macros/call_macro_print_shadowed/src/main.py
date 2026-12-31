# A `print` a macro builds is the builtin, whatever the caller's module binds.
from hm import say


def print(x: str) -> None:
    pass


def main() -> None:
    print("mine")
    say("x")  # tpyc: ok


main()
