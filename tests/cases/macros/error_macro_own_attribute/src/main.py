# A macro setting an attribute that is no field of a node is refused: one of its
# own (caught by the macro and shown as a warning) and a misspelled field.
from tpy import int32
from mac import mark


@mark
def f() -> int32:  # tpyc: warning(/'mark' sets 'note', which is no field/) error(/'mark' sets 'vlaue', which is no field/)
    return 7


print(f())
