# The import a called alias suggests is from the class's own private module
# when no public package offers the class under its name: `pkg.shop` offers it
# as `Thing`, and `pkg.X` is another class.
from pkg.shop import Thing

type Short = Thing


def main() -> None:
    Short()  # tpyc: error(/from pkg\.shop\._items import X as Short$/)


main()
