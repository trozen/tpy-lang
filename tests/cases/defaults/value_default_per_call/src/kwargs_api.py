# TypedDicts unpacked as `**kw` whose names collide where they are called:
# one with a builtin, which the callers' modules do not import; one with a
# `@native` class a caller's module declares.
from typing import TypedDict, Unpack
from tpy import int32


class ValueError(TypedDict):
    a: int32


def run(**kw: Unpack[ValueError]) -> int32:
    return kw["a"]


class Opts(TypedDict):
    dose: int32


def get(**kw: Unpack[Opts]) -> int32:
    return kw["dose"]
