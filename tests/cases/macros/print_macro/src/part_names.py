# The names `print` goes by, and a `print` of the program's own.
import builtins
import builtins as b
import part_shout
from builtins import print as say
from part_own import run
from part_shout import plain, print as shout
from tpy import int32


def parameter(print: int32) -> None:
    # The parameter is a number; the builtin is reached through its module.
    builtins.print("param", print + 1)


def local() -> None:
    print = 4
    builtins.print("local", print)


def nested(n: int32) -> None:
    if n > 1:
        while n > 0:
            print("w", n)
            n -= 1
    elif n == 1: say("one", n, sep="")
    else: b.print("zero")


def names() -> None:
    builtins.print("dotted", 1)
    parameter(1)
    local()
    nested(2); nested(1); nested(0)
    # Another module's own `print`, under another name.
    shout("hey")
    plain("plain")
    # An object made through its module's name, for its field alone.
    print("made", part_shout.Loud(1).n, part_shout.Loud(2).n)
    run()
