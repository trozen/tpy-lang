# A default_factory spelled through an import alias of a class other than the
# field's type does not build the field's type, so it is refused.
from dataclasses import dataclass, field
from builtins import dict as Rows
from tpy import int32


@dataclass
class Shelf:
    xs: list[int32] = field(default_factory=Rows)  # tpyc: error(/default_factory 'Rows' does not match field type/)


def main() -> None:
    print(len(Shelf().xs))


main()
