# A constructor keyword the constructor does not take, as a field default, is
# refused as in a local.
from tpy import int64


class R:
    k: int64 = int64(a=3)  # tpyc: error(/'int64' got unexpected keyword argument 'a'/)

    def __init__(self) -> None:
        pass


def main() -> None:
    print(R().k)


main()
