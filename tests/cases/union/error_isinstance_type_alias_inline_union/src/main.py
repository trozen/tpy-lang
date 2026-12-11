# A `type` alias as an operand of an inline union isinstance() type is
# refused: CPython raises TypeError at it (a TypeAliasType is no class).
from tpy import int32

type Text = str


def check(x: str | int32) -> bool:
    return isinstance(x, Text | int32)  # tpyc: error(/does not accept the type alias 'Text'/)


print(check("a"))
