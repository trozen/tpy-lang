# A from-import from a running module across a `@dispatch` set: a self star
# import of the set is quiet; a variant in another module and a
# redeclaration behind a non-literal `__all__` warn
# (BUGS.md#cycle-from-import-reads-final-binding).
import xa
import za
import zb
import la
import xb
import zc
import lb


def main() -> None:
    print("self star", xb.get())
    print("other module", zc.get())
    print("all not literal", lb.get())


main()
