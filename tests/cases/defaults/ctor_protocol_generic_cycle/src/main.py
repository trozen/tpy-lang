# A generic class of an import cycle whose zero-argument constructor passes
# an optional protocol parameter's null (no default computed at each call):
# the delegating constructor is defined as for any class.
import ga


def main() -> None:
    print(ga.make())


main()
