# A factory default at a field is the field's `self.f = factory()`: a view
# field takes no fresh `str` (its storage dies at the statement's end), as
# the written `self.vo = str()` takes none. The owned `str | None` field
# takes it.
from dataclasses import dataclass, field
from tpy import StrView


@dataclass
class Holder:
    vo: StrView | None = field(default_factory=str)  # tpyc: error(/Cannot bind StrView \| None field 'vo' to a temporary view source/)

    def __init__(self) -> None:
        pass


def main() -> None:
    print(Holder().vo is None)


main()
