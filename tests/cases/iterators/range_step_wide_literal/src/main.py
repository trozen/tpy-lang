# A range() of int64 whose step is an int literal wider than int32.
from tpy import int64


def main():
    end = int64(20000000000)
    total = int64(0)
    for k in range(int64(0), end, 4000000000):
        total += k
    print(total)


main()
