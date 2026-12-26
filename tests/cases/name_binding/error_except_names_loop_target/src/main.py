# An `except` clause names the module's loop target, which is no type: the loop
# takes the name from the builtin class for the whole module.
class Late(Exception):
    pass


for TimeoutError in [1, 2]:
    pass


def main() -> None:
    try:
        raise Late("x")
    except TimeoutError:  # tpyc: error(/'TimeoutError' is a module variable here, not a type/)
        print("caught")


main()
