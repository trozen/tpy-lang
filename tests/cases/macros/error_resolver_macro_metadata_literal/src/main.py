# A resolver's metadata operand must be a literal (docs/MACRO_DESIGN.md
# "Resolver macros").
from em import q_meta


def echo(x: int) -> int:
    return x


def main() -> None:
    d = "a"
    print(q_meta(d, 1))  # tpyc: error(/'q_meta\(\)': metadata 'digest' must be a literal/)


main()
