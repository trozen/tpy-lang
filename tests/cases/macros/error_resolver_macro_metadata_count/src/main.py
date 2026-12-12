# A resolver call needs its metadata operands.
from em import q_meta


def main() -> None:
    print(q_meta())  # tpyc: error(/'q_meta\(\)' takes 1 metadata argument/)


main()
