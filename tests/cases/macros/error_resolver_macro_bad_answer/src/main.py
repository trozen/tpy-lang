# A resolver answers ctx.function(...) or ctx.method(...).
from em import q_bad


def main() -> None:
    print(q_bad(1))  # tpyc: error(/resolver macro 'q_bad' must answer ctx.function\(...\) or ctx.method\(...\)/)


main()
