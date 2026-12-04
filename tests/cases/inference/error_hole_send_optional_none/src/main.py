# `None` says nothing about the `_` of `Send[_] | None`.
# (LANGUAGE_FEATURES "`_` wildcard type arguments")
from tpy import Send


def main() -> None:
    a: Send[_] | None = None  # tpyc: error(/cannot deduce '_' in 'Send\[_\] \| None' from 'None'/)
    print(a)


main()
