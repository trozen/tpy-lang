# Forms of the from-import-from-a-running-module warning: a module importing
# from itself, a `typing.overload` set split by the import (warned), a
# `@dispatch` set split by it (not), and a star name dropped and redeclared
# (BUGS.md#cycle-from-import-reads-final-binding).
import selfq
import da
import oa
import wa
import db
import ob
import wb


def main() -> None:
    print("self", selfq.get())
    print("dispatch", db.get())
    print("overload", ob.get())
    print("dropped", wb.get())


main()
