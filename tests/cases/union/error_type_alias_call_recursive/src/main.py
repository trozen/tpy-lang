# Calling a recursive union alias is the not-callable error; the hint is
# the annotation form, as there is no class to import.
from tpy import int32

type Tree = int32 | list[Tree]


def main() -> None:
    # The call of the recursive alias.
    t = Tree(5)  # tpyc: error(/Type alias 'Tree' is not callable.*`x: Tree = \.\.\.`/)
    print(t)


main()
