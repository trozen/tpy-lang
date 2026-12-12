# A macro's reference to the enclosing definition's parameter is refused
# from inside a lambda between the definition and the call: the expansion
# would read the lambda's own `m` (TODO.md "Macro references carry their
# binding").
from typing import Callable

from hm import show_tag


class Mod:
    def __init__(self, tag: str) -> None:
        self.tag = tag


def rows(m: Mod) -> str:
    f: Callable[[int], str] = lambda m: show_tag()  # tpyc: error(/macro 'show_tag' refers to parameter 'm' of the enclosing definition from inside a lambda, comprehension or generator expression/)
    return f(1)


print(rows(Mod("r")))
