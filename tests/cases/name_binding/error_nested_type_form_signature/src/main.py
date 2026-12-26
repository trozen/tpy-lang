# A subscripted type form in a method's signature means a class nested in that
# class by the form's name, as CPython reads it where the `def` runs.
from typing import Optional


class Host:
    class Optional:
        pass

    def last(self, seen: Optional[int]) -> None:  # tpyc: error(/Record 'Optional' is not generic/)
        print("seen")


def main() -> None:
    Host().last(3)


main()
