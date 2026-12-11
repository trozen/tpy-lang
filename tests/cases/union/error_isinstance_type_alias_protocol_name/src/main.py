# A module `type` alias named like a protocol (`Sized`) is the alias, not
# the protocol: isinstance() refuses it rather than testing the protocol.
from typing import Sized as HasLen

type Sized = str


def f(x: HasLen) -> bool:
    return isinstance(x, Sized)  # tpyc: error(/does not accept the type alias 'Sized'/)


print(f("a"))
