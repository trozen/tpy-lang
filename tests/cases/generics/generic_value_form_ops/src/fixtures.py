# Records the observer sections compare: equality from @dataclass (so a None
# operand answers False under CPython too), ordering from `__lt__` alone.
from dataclasses import dataclass
from tpy import int32


@dataclass
class Rec:
    n: int32

    def __lt__(self, o: 'Rec') -> bool:
        return self.n < o.n


@dataclass
class Other:
    m: int32


# Records every `__ne__` call, so a section can show the declared one ran.
NE_LOG: list[int32] = []


class NeRec:
    def __init__(self, n: int32) -> None:
        self.n = n

    def __eq__(self, o: 'NeRec') -> bool:
        return self.n == o.n

    # Not the negation of `__eq__`: `!=` must call it, as CPython does.
    def __ne__(self, o: 'NeRec') -> bool:
        NE_LOG.append(self.n)
        return True


# Orders by `__le__` alone, so `>=` reflects onto it.
class LeOnly:
    def __init__(self, n: int32) -> None:
        self.n = n

    def __le__(self, o: 'LeOnly') -> bool:
        return self.n <= o.n


# Orders by `__ge__` alone, so `<=` reflects onto it.
class GeOnly:
    def __init__(self, n: int32) -> None:
        self.n = n

    def __ge__(self, o: 'GeOnly') -> bool:
        return self.n >= o.n


# Orders by `__gt__` alone, so `<` reflects onto it.
class GtOnly:
    def __init__(self, n: int32) -> None:
        self.n = n

    def __gt__(self, o: 'GtOnly') -> bool:
        return self.n > o.n


# A rich comparison answering a number, not a bool.
class Scored:
    def __init__(self, v: int32) -> None:
        self.v = v

    def __lt__(self, o: 'Scored') -> int32:
        return self.v + o.v

    def __eq__(self, o: 'Scored') -> int32:
        return self.v
