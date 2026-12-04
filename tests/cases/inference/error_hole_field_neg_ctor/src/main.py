# A field's `_` takes its type only from a default the field typer types
# exactly; a negated constructor is not one, so the type must be written.
from tpy import int64


class C:
    x: _ = -int64(5)  # tpyc: error(/takes its type from its default, which for now must be an int, float, bool or str literal/)

    def __init__(self) -> None:
        pass


print(C().x)
