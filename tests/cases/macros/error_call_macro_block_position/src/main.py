# A call macro that gives statements stands alone on its line or is the whole
# operand of a `return`; on the right of an assignment it is refused.
from bm import clamp


def main(n: int) -> None:
    v = clamp(n)  # tpyc: error(/call macro 'clamp' expands to statements, which is supported only where the call stands alone or is the whole operand of 'return'/)
    print(v)


main(12)
