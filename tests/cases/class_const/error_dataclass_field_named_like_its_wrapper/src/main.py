# `kind: kind = 7` names the field's own value, bound first: refused
# (BUGS.md#dataclass-classvar-alias-shadowed-refused).
from dataclasses import dataclass
from typing import ClassVar as kind


@dataclass
class C:
    n: int = 0
    kind: kind = 7  # tpyc: error(/Type mismatch in field 'kind'/)


def main() -> None:
    print(C())


main()
