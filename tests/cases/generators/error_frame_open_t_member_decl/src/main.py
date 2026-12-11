# A generator local bound to an open-`K` field of a list element's record has
# no form yet, as in a plain function (BUGS.md#generic-ptr-member-decl-refused):
# refused, not aliased (BUGS.md#generator-open-t-field-of-element-alias-rejects).
from typing import Iterator

from tpy import Comparable, int32


class Ent[K: Comparable]:
    Key: K

    def __init__(self, k: K):
        self.Key = k


class Box[K: Comparable]:
    ents: list[Ent[K]]

    def __init__(self):
        self.ents = list()

    def walk(self) -> Iterator[Ent[K]]:
        i = 0
        while i < len(self.ents):
            k: K = self.ents[i].Key  # tpyc: error(/decl\.slot_type/)
            yield self.ents[i]
            if i < len(self.ents) and not (self.ents[i].Key < k):
                i += 1


def main() -> None:
    bx = Box[int32]()
    bx.ents.append(Ent[int32](3))
    bx.ents.append(Ent[int32](5))
    for e in bx.walk():
        print(e.Key)


main()
