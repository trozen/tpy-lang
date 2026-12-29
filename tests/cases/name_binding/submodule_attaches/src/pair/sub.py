# The package defines this module's name too.
__tpy__ = {"cpp_namespace": "apart::pair_sub"}


class Box:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


def who() -> str:
    return "pair.sub"
