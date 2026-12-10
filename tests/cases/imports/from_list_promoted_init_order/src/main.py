# Submodules a from-list promotes -- of a nested package, of a relative
# from-list -- initialize where their statement loads them, as CPython
# runs their top-level code.
import part_nested
import rel.user


def main() -> None:
    part_nested.main()
    rel.user.main()


main()
