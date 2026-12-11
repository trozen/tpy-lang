# A `type` alias as an inline union operand after a class that matches the
# subject is refused, as in a tuple
# (BUGS.md#isinstance-alias-after-matching-class-refused).
type Text = str


def check(x: str) -> bool:
    return isinstance(x, str | Text)  # tpyc: error(/does not accept the type alias 'Text'/)


print(check("a"))
