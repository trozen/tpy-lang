# A call macro is handed written arguments: a `*` argument at its call is
# refused (docs/MACRO_DESIGN.md "How Call-Site Macros Work").
from em import m_id


def main() -> None:
    xs = [1]
    print(m_id(*xs))  # tpyc: error(/a '\*' or '\*\*' argument in a call of 'm_id' is not supported yet/)


main()
