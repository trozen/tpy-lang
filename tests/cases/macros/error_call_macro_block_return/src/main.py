# A block does not return from the calling function, as no called function can.
from bm import stop_at


def main(n: int) -> None:
    stop_at(n)  # tpyc: error(/call macro 'stop_at' expands to a 'return', which would act on the calling code/)
    print(n)


main(5)
