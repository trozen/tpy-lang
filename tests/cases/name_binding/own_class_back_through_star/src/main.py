# A module's own class, enum and `type` alias come back to it through the star
# import of a module that stars it: a quoted annotation above the definition
# means that definition, not another object of the name.
import pkg
import shapes


def main() -> None:
    shapes.demo()
    pkg.demo()


main()
