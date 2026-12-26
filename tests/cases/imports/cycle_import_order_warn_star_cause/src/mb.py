# `mb` holds other's E above the star import, but no F: E is other's, as under
# CPython, and the warning names F alone, whose use raises NameError there.
from other import E
from ma import *  # tpyc: warning(/'ma' is still being imported -- .* before it defines 'F'; CPython's star import does not bind it here, so a use of it raises NameError\. Define 'F' above that import in ma\.py, or import 'mb' before 'ma' in main\.py\./)


def main() -> None:
    print("mixed:", E().v, F().w)
