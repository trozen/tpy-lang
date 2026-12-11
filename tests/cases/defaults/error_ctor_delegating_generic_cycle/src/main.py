# A generic class of an import cycle whose zero-argument constructor computes
# a default is refused (BUGS.md#generic-ctor-default-import-cycle).
import ga


def main() -> None:
    print(ga.make().v)


main()
