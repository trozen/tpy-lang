# Nocopy only through a kept Send marker over a @nocopy class: copying is refused, the
# marker is looked through (LANGUAGE_FEATURES.md "Nocopy propagation").
from tpy import Own, Send, ValueType, copy, int32

from tokens import Token

type M[T] = Send[T]


class Base[T]:
    field: T


class Mid[U: ValueType](Base[M[tuple[Token, U]]]):
    pass


class Closed(Mid[int32]):
    pass


def clone(c: Closed) -> Own[Closed]:
    return copy(c)  # tpyc: error(/Cannot copy non-copyable type 'Closed' \(parent 'Mid\[int32\]' is non-copyable\)/)


print(1)
