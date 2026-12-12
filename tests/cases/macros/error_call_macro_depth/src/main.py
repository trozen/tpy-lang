# A macro whose expansion keeps holding a call of itself stops at the
# nesting budget, through the expressions around it.
from em import rec


def main() -> None:
    print(rec())  # tpyc: error(/call macro 'rec': expansion nested deeper than 16/)


main()
