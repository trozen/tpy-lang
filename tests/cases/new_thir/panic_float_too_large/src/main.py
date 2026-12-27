# A float converted to a type that does not have its whole part.
from tpy import *


def main():
    x = 3e9
    print(int64(x))
    print(int32(x))


main()
