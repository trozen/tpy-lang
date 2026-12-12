# Two definitions a macro emits under one name are refused once the
# program uses both.
from em import const_of


def main() -> None:
    print(const_of(1), const_of(2))  # tpyc: error(/call macros emit 'const' with two different definitions that the program both uses/)


main()
