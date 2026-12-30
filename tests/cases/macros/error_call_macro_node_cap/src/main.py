# The expansion of one written call is bounded in size.
from em import huge


def main() -> None:
    print(len(huge()))  # tpyc: error(/call macro 'huge': expansions exceed 200000 nodes/)


main()
