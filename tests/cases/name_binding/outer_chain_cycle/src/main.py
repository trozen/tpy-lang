# Names that reach a module of an import cycle through a star of a star, a star
# of an explicit import, and an explicit import of a star's name. The two cycles
# are named in opposite alphabetical orders, which decides nothing.
import aread
import zread


def main() -> None:
    aread.main()
    zread.main()


main()
