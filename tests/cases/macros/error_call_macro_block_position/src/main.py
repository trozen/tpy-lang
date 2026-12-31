# A call macro that gives statements stands alone on its line or is the whole
# operand of a `return`; on the right of an assignment it is refused.
from bm import clamp


def main(n: int) -> None:
    v = clamp(n)  # tpyc: error(/a call of 'clamp' inside an expression is not supported yet/)
    print(v)


main(12)
