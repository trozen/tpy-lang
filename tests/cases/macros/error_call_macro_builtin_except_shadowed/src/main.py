# A builtin form in an `except` the macro builds, where the caller binds
# that name, is refused (TODO.md "Macro references carry their binding").
from bm import catch_builtin


class ValueError(Exception):
    pass


def main() -> None:
    print(catch_builtin())  # tpyc: error(/call macro 'catch_builtin' names builtin 'ValueError' where the caller binds 'ValueError'/)


main()
