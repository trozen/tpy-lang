# The generic class whose field spells the alias's members at its argument.
from tpy import int32


class Wrap[T]:
    xs: list[tuple[T, int32] | bool]
