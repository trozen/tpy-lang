# A resolver answering a function the calling module does not bind is
# refused.
from em import q_missing


def main() -> None:
    print(q_missing(1))  # tpyc: error(/resolver macro 'q_missing' answered 'no_such_function', which the calling module does not bind to a function/)


main()
