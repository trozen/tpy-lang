# isinstance() on a `type` alias is refused, as CPython raises TypeError
# there (a TypeAliasType is no class); the imported spelling is the common
# one.
from q import Text


def main() -> None:
    try:
        print(isinstance("a", Text))  # tpyc: error(/does not accept the type alias 'Text'/)
    except TypeError:
        print("alias")


main()
