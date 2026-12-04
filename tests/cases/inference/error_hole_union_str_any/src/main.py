# `_ | str` over an `Any` value: nothing binds the `_`, so the declaration
# names the hole it cannot deduce.
# (LANGUAGE_FEATURES "`_` wildcard type arguments")
from typing import Any


def main() -> None:
    a: Any = 1
    x: _ | str = a  # tpyc: error(/cannot deduce '_' in '_ \| str' from 'a'/)
    print(x)


main()
