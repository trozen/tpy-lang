# The function-macro form: the macro annotates `r` with this module's
# Range, as the written `r: Range = Range()` does.
from rangemac import annotate_range
from tpy import int32


class Range:
    First: int32

    def __init__(self) -> None:
        self.First = 0


@annotate_range
def check() -> int32:
    # Subject: the macro-annotated local constructs the module's class.
    r = Range()  # tpyc: ok
    r.First = 3
    return r.First


def main() -> None:
    print("macro:", check())
