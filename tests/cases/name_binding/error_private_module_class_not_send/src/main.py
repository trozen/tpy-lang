# A class that is not Send stays so beside a same-named sendable class of
# another private module.
from pkg._a import Buf
from pkg._b import Buf as Sendable
from tpy import Send


def need[T: Send](x: T) -> None:
    print("sent")


def main() -> None:
    need(Sendable())
    need(Buf())  # tpyc: error(/need/)


main()
