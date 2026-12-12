# A builtin a macro reads as a type operand where the caller binds that name
# by a `type` alias is refused: the bare operand would read the alias
# (TODO.md "Macro references carry their binding").
from tm import is_text

type str = bytes


def main() -> None:
    print(is_text("a"))  # tpyc: error(/builds builtin 'str' where the caller binds 'str'/)


main()
