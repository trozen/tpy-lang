# A plain class-body `kind = 3` shadows the imported `ClassVar` in a later
# `value: kind`: refused (BUGS.md#dataclass-classvar-alias-shadowed-refused).
from dataclasses import dataclass
from typing import ClassVar as kind


@dataclass
class C:
    kind = 3
    value: kind = 7  # tpyc: error(/Type mismatch in field 'value'/)


def main() -> None:
    print(C())


main()
