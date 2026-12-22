# A call macro that sets a field's default is refused at the call: it reads
# fields, and only a class macro changes a class.
from dataclasses import dataclass

from tpy import int32
from setmac import bump


@dataclass
class P:
    x: int32 = 17


def main() -> None:
    print(bump(), P().x)  # tpyc: error(/^macro 'bump' cannot set the default of field 'x' of 'P': a call macro reads fields and cannot change the class$/)


main()
