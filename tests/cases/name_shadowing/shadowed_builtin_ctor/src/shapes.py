# Classes named like builtin generic factories, imported by part_imported.
from tpy import int32


class Range:
    v: int32

    def __init__(self) -> None:
        self.v = 1


class list:
    v: int32

    def __init__(self) -> None:
        self.v = 2


class Span:
    v: int32

    def __init__(self) -> None:
        self.v = 3


class Array:
    v: int32

    def __init__(self) -> None:
        self.v = 4


class Ptr:
    v: int32

    def __init__(self) -> None:
        self.v = 5
