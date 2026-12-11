# Aliases of an import cycle naming each other, neither itself, are refused
# like the one-module pair (LANGUAGE_FEATURES.md "Limitations (mutual alias
# recursion)"; BUGS.md#mutual-type-aliases-rejected), located at the first
# alias although b's sits on the same line.
import a


def main() -> None:
    print(1)


main()
