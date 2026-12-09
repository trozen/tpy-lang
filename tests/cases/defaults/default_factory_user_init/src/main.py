# A dataclass with a user `__init__` that leaves a factory field unset: the
# factory never runs (it runs only in a synthesized `__init__`), and the
# field holds its type's empty value. A known divergence, not intended
# behavior: CPython leaves the attribute unset
# (BUGS.md#dataclass-user-init-factory-field-set).
from dataclasses import dataclass, field
from tpy import int32


@dataclass
class Made:
    # The empty values the field initializers hold: None and [].
    v: str | None = field(default_factory=str)  # tpyc: ok
    xs: list[int32] = field(default_factory=list)  # tpyc: ok
    y: int32 = 0

    def __init__(self, y: int32) -> None:
        self.y = y


def main() -> None:
    m = Made(3)
    m.xs.append(m.y)
    print(m.v is None, m.v == "", m.xs, Made(4).xs)


main()
