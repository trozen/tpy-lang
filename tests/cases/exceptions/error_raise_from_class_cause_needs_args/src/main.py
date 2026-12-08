# A class cause is instantiated with no arguments, as CPython does; one whose
# __init__ needs an argument is refused (CPython: TypeError at the raise).
class Tagged(Exception):
    def __init__(self, tag: str) -> None:
        super().__init__(tag)


def fail() -> None:
    raise ValueError("v") from Tagged  # tpyc: error(/expects 1 argument/)


def main() -> None:
    try:
        fail()
    except ValueError as e:
        print("caught", e)


main()
