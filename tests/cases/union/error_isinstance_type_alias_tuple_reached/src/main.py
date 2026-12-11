# A `type` alias in an isinstance() tuple is refused where CPython can reach
# it: `int` misses a `str` value, so CPython tests `Text` and raises
# TypeError. A local alias; the imported route is
# error_isinstance_imported_type_alias.
type Text = str


def check(x: int | str) -> bool:
    return isinstance(x, (int, Text))  # tpyc: error(/does not accept the type alias 'Text'/)


print(check("a"))
