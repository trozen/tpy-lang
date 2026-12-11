# An imported `type` alias whose original name is a builtin's (`q.str`,
# bound to bytes) is the alias, not the builtin class: isinstance() refuses
# it instead of testing `str`.
from q import str as Text


def check(x: Text) -> bool:
    return isinstance(x, Text)  # tpyc: error(/does not accept the type alias 'Text'/)


print(check(b"a"))
