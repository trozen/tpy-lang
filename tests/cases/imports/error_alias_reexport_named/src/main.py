# An alias is imported only from the module that declares it
# (BUGS.md#alias-reexport-not-found): a named import through a module that
# itself imported it is refused, until re-exports are admitted (TODO.md
# "Admit alias re-exports"). The `as`, dotted and star-generic spellings
# are their own error_alias_reexport_* cases.
from relay import Circle, Shape  # tpyc: error(/'Shape' not found in module 'relay'/)


def grow(s: Shape) -> None:
    if isinstance(s, Circle):
        s.r += 1


def main() -> None:
    c = Circle(1)
    grow(c)
    print(c.r)


main()
