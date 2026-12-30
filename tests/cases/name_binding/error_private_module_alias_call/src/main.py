# The import a called alias suggests for a class of a private module is from
# the public package that offers it, not from the private one in between.
from pkg import X

type Short = X


def main() -> None:
    Short()  # tpyc: error(/from pkg import X as Short$/)


main()
