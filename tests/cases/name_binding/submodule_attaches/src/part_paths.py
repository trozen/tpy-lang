# Submodules reached by dotted paths: deep ones whose package holds another
# module or a function, a package without `__init__.py`, one a star copies
# back onto its package, one in an import cycle, and one that reads its
# package.
import bare.leaf
import deep.mid
import deep.top.leaf as direct
import ring
import shop.cart
import starred
from deep import mid as via
from ring.box import twice
from starred import tools


def main() -> None:
    print("deep", deep.mid.sub.who(), via.sub.who(), direct())
    print("star of a sibling", tools.who(), starred.tools.who())
    print("no initializer", bare.leaf.who())
    b = ring.Box(4)
    ring.box(b)
    twice(b)
    print("cycle", b.n)
    print("package read", shop.cart.Cart().total())
