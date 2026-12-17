# A constant generic `N` is read in every body of its class, but a default
# parameter value is not a body: it must stay a module-level Final constant
# (docs/LANGUAGE_FEATURES.md, Generic Classes "CPython compatibility").
from tpy import int32


class Fixed[N: int]:
    def cap(self, k: int32 = N) -> int32:  # tpyc: error(/'N' is a type parameter of 'Fixed' here; a default must be a module-level Final constant/)
        return k


def main() -> None:
    print(Fixed[3]().cap())


main()
