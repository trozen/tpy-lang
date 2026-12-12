# A resolver types written operands: a `**` argument at its call is refused.
from em import q_raise


def main() -> None:
    d = {"x": 1}
    print(q_raise(**d))  # tpyc: error(/'q_raise\(\)': \*args \/ \*\*kwargs are not supported at a resolver macro call/)


main()
