# A from-import from a module still being imported warns where CPython copies
# a binding the module declares again later, or one its final `__all__` drops
# (BUGS.md#cycle-from-import-reads-final-binding). Both bindings answer alike.
import na
import sa
import aa
import ka
import nb
import sb
import ab
import kb


def main() -> None:
    print("named", nb.get())
    print("star", sb.get())
    print("all", ab.get())
    print("kinds", kb.get())


main()
