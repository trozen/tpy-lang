# A call macro call with type arguments is refused: the expansion has
# nothing to take them (docs/MACRO_DESIGN.md "How Call-Site Macros Work").
from tpy import int64
from mm import m_id


def main() -> None:
    print(m_id[int64](3))  # tpyc: error(/call macro 'm_id' is called with a subscript; a call macro takes no type arguments or index/)


main()
