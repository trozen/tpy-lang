# What the parts share: protocols and functions that say nothing about the
# number types of their argument.
from typing import Protocol, Sized
from tpy import Hashable, Representable, Stringable, readonly


# A user's protocol of the same kind.
class Txt(Stringable, Protocol):
    pass


def show(tag: str, x: readonly[Stringable]) -> None:
    print(tag, str(x))


def rshow(tag: str, x: readonly[Representable]) -> None:
    print(tag, repr(x))


def same_hash(tag: str, x: readonly[Hashable]) -> None:
    print(tag, hash(x) == hash(x))


def size(tag: str, x: readonly[Sized]) -> None:
    print(tag, len(x))


def text(x: readonly[Txt]) -> str:
    return "<" + str(x) + ">"
