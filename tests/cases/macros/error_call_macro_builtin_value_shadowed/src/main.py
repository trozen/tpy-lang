# A builtin a macro reads as a value (`isinstance(x, list)`) where the caller
# binds that name is refused: only a builtin call takes the builtin's binding
# (TODO.md "Macro references carry their binding").
from hm import is_list


def main() -> None:
    xs = [1, 2, 3]
    list = 5
    print(is_list(xs), list)  # tpyc: error(/builds builtin 'list' where the caller binds 'list'; a shadowed builtin value of this kind is not supported yet/)


main()
