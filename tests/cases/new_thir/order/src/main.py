# Operands and arguments run from left to right, whatever C++ would do. On a machine whose
# C++ compiler does so itself, `test_an_operand_runs_first_when_the_order_shows` pins it.
from tpy import *

G = 1


def say(n: int32) -> int32:
    print(n)
    return n


def told(b: bool, n: int32) -> bool:
    print(n)
    return b


def add(n: int32) -> int32:
    global G
    G += n
    return n


def raised() -> int32:
    global G
    G += 100
    return G


def only(a: int32, /, b: int32, *, c: int32) -> int32:
    return a * 100 + b * 10 + c


def three(a: int32, b: int32 = 5, c: int32 = 6) -> int32:
    return a * 100 + b * 10 + c


def operands():
    x = say(1) + say(2) * say(3)
    print(x)
    print(say(1) - (say(2) - say(3)))
    x -= say(4) - say(5)
    print(x)
    say(3) == say(4)
    print(told(True, 1) == told(False, 2))


def variables():
    print(G + add(1) + G)
    print(add(1) + G)
    x = 1
    x += add(2) * G
    print(x)


def reads():
    """What a variable of the module holds when its turn comes."""
    global G
    G += add(1)
    print(G)
    print(1 < G < raised())
    print(G < raised() < G)
    print(three(c=G, a=raised()))
    print(three(b=raised(), a=G))
    print((G + 1) + raised())
    G = 1


def stores():
    a = b = say(3)
    print(a + b)
    print(2 * 3 + 4)
    print(-(-5) - 1)


def arguments():
    print(three(say(1), say(2), say(3)))
    # By name, in an order of their own; then with a default between them.
    print(three(c=say(1), a=say(2), b=say(3)))
    print(three(c=say(1), a=say(2)))
    print(three(c=1, a=say(2), b=G))
    print(only(say(1), c=say(2), b=say(3)))


def by_name():
    """Python runs arguments as they are written, whichever parameter they are for."""
    global G
    n = 2
    print(three(b=n + 1, a=n + 2))
    print(three(b=say(4), a=2))
    print(three(b=say(4), a=G))
    print(three(b=add(4), a=G))
    print(three(b=G, a=add(4)))
    print(three(a=say(3), c=say(4), b=say(5)))
    # Only one of the three has to run early.
    print(three(c=n, b=add(1), a=G))
    print(three(b=three(b=say(1), a=n + 1), a=three(c=G, a=add(2))))
    print(three(b=say(1), a=n) < 9 and three(b=add(1), a=G) < three(c=say(2), a=n))
    print(three(b=say(1), a=n) < 9 or three(b=add(1), a=G) < three(c=say(2), a=n))
    print(n < say(2) < G)
    print(n < say(3) < G)
    three(b=say(6), a=say(7))
    three(b=say(6), a=n)
    G = 1


def chains():
    # The middle runs once, the last only when the first comparison holds.
    print(1 < say(2) < say(3))
    print(1 < say(0) < say(3))
    print(say(1) < say(2) < 3 < say(4))


def conditions():
    if say(1) < say(2) and told(False, 7) or told(True, 8):
        print(9)
    while say(1) + G < say(2) + 20:
        add(4)
    # The right side has operands to put in order, too, but only when it runs.
    print(not told(True, 5) or say(1) == say(2))
    print(told(True, 5) or say(1) == say(2))
    # What an `and` and a chained comparison give is an operand, too.
    print((told(True, 1) and told(False, 2)) == (say(3) < say(4) < say(5)))
    print((told(False, 1) or told(True, 2)) == told(True, 3))


operands()
variables()
reads()
stores()
arguments()
by_name()
chains()
conditions()
print(say(1) + G)
print(three(b=say(2), a=1))
print(three(b=add(1), a=G))
print(three(b=G + 1, a=G + 2))
