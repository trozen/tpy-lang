# A block does not end the caller's loop: `break` acts on a loop of its own.
from bm import stop_at


def main() -> None:
    for i in range(10):
        stop_at(i)  # tpyc: error(/call macro 'stop_at' expands to a 'break', which would act on the calling code/)
        print(i)


main()
