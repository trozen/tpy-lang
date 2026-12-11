# A `type` alias anywhere in an isinstance() tuple is refused, also after a
# class that matches every value, where CPython never reaches it
# (BUGS.md#isinstance-alias-after-matching-class-refused).
type Text = str


def check(x: str) -> bool:
    return isinstance(x, (str, Text))  # tpyc: error(/does not accept the type alias 'Text'/)


print(check("a"))
