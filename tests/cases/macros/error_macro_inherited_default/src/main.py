# A class macro that edits an inherited field's default in place is refused:
# the parent's other subclasses read that default too.
from dataclasses import dataclass

from tpy import int32
from inhmac import adjust


@dataclass
class P:
    x: int32 = 17


@adjust
class C(P):  # tpyc: error(/^macro 'adjust' cannot set the default of inherited field 'x' of 'C'; redeclare 'x' on 'C' with that default$/)
    pass


def main() -> None:
    print(C().x)


main()
