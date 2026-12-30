# A class of one private module is not the same-named class of another; the
# message shows the module each is written in.
from pkg import A, B


def take(x: A) -> None:
    print("taken")


def main() -> None:
    take(A())
    take(B())  # tpyc: error(/expected pkg\._a\.X, got pkg\._b\.X/)


main()
