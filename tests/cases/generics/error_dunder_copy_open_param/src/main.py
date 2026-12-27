# Calling a bounded `__copy__` in generic code needs the bound there too.
from tpy import int32
from tplib.array_list import ArrayList


def twice[T](a: ArrayList[T, 2]) -> int32:
    b = a.__copy__()  # tpyc: error(/requires type parameter 'T' to satisfy 'Copyable'/)
    return len(b)


def main() -> None:
    a: ArrayList[int32, 2] = ArrayList()
    print(twice(a))


main()
