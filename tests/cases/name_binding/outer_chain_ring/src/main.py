# A star of one module of an import cycle leads back to it through an explicit
# import, in two cycles whose modules are named in opposite alphabetical orders;
# and names a peer relays from outside the cycle are variables there.
import astar
import yname
import zstar
import bname
import acount
from defs import TimeoutError


def main() -> None:
    t = TimeoutError(1)
    astar.bump(t)
    yname.bump(t)
    print("cycle of astar:", t.v)
    zstar.bump(t)
    bname.bump(t)
    print("cycle of zstar:", t.v)
    acount.show()


main()
