# A value type does not instantiate a `ReferenceType`-bounded class: its
# body's `is` would have no identity to compare.
from tpy import ReferenceType


class Map[V: ReferenceType]:
    items: list[V]

    def __init__(self) -> None:
        self.items = []

    def has(self, v: V) -> bool:
        for x in self.items:
            if x is v:
                return True
        return False


m = Map[int]()  # tpyc: error(/does not satisfy bound 'ReferenceType'/)
print(m.has(1))
