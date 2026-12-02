# A subclass's own truth test is lost when the value is passed as its base
# (static dispatch): warned at the boundary. A @dispatch set picks its
# Truthy variant by the truth dunders a type defines.
from enum import IntEnum
from typing import Sized
from tpy import int32, Truthy, dispatch
from fixtures import Color, Mode


class LoudBytes(bytes):
    def __bool__(self) -> bool:
        return True


class LenBase:
    def __len__(self) -> int32:
        return 0


class BoolSub(LenBase):
    def __bool__(self) -> bool:
        return False


class PlainBase:
    pass


class TruthSub(PlainBase):
    def __bool__(self) -> bool:
        return True


class Mix:
    def __bool__(self) -> bool:
        return True


class Mixed(PlainBase, Mix):
    # the truth test comes from the second base
    pass


class LenOne:
    def __len__(self) -> int32:
        return 1


class LenBool(LenOne, Mix):
    # a __bool__ anywhere in the MRO comes before the first base's __len__
    pass


class Num(IntEnum):
    ZERO = 0


def as_bytes(b: bytes) -> bool:
    return bool(b)


def as_len_base(b: LenBase) -> bool:
    return bool(b)


def as_plain_base(b: PlainBase) -> bool:
    return bool(b)


def as_mix(b: Mix) -> bool:
    return bool(b)


def as_len_one(b: LenOne) -> bool:
    return bool(b)


@dispatch
def kind(x: Truthy) -> str:
    return "truthy"


@dispatch
def kind(x: Sized) -> str:
    return "sized"


@dispatch
def kind2(x: Truthy) -> str:
    return "truthy"


@dispatch
def kind2[T](x: T) -> str:
    return "other"


def boundaries() -> None:
    # each value tests the same either way here, so the output agrees
    print("bound bytes", as_bytes(LoudBytes(b"x")))  # tpyc: warning(/'LoudBytes' passed as 'bytes'/)
    print("bound len", as_len_base(BoolSub()))  # tpyc: warning(/'BoolSub' passed as 'LenBase'/)
    print("bound plain", as_plain_base(TruthSub()))  # tpyc: warning(/'TruthSub' passed as 'PlainBase'/)
    print("bound mixin", as_plain_base(Mixed()))  # tpyc: warning(/'Mixed' passed as 'PlainBase'.*'Mix.__bool__'/)
    # passed as the base its truth test comes from: nothing is lost
    print("bound mixin base", as_mix(Mixed()))  # tpyc: ok
    print("bound len bool", as_len_one(LenBool()))  # tpyc: warning(/'LenBool' passed as 'LenOne'.*'Mix.__bool__'/)


def dispatched() -> None:
    # str defines no __bool__: its Sized variant; range defines one
    print("dispatch", kind("a"), kind(range(2)), kind(3))  # tpyc: ok
    # None and an int-valued enum member define __bool__, a plain Enum not
    print("dispatch none enum", kind(None), kind(Num.ZERO), kind2(Mode.ON), kind2(Color.RED))  # tpyc: ok


def main() -> None:
    boundaries()
    dispatched()
