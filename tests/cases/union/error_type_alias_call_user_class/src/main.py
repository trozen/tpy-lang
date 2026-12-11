# Calling an alias of a user class named as a builtin (`Range`) is refused, and
# the hint imports the user's class, not the builtin.
from geom import Range

type MyRange = Range


def main() -> None:
    r = MyRange(3)  # tpyc: error(/Type alias 'MyRange' is not callable\. Use Range directly, or import it under that name: from geom import Range as MyRange/)
    print(r.x)


main()
