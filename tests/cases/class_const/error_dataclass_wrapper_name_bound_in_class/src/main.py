# A class-body `kind` shadows the imported `ClassVar` alias, so `value: kind`
# is refused (BUGS.md#dataclass-classvar-alias-shadowed-refused).
from dataclasses import dataclass
from typing import ClassVar as kind


@dataclass
class C:
    kind: int = 3
    value: kind = 7  # tpyc: error(/Type mismatch in field 'value'/)


def main() -> None:
    print(C(kind=3, value=7))


main()
