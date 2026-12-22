# One expression set on two fields, as a factory on the first only: each field
# keeps its own flag, so the second is refused as the written `b: Item = Item()`.
from tpy import int32
from facmac import share


class Item:
    v: int32

    def __init__(self) -> None:
        self.v = 1


@share
class Pair:
    a: Item
    b: Item  # tpyc: error(/^Default field value must be a constant expression .*compute it in .__init__.$/)


def main() -> None:
    print(Pair().a.v)


main()
