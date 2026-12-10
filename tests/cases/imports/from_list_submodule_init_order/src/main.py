# Submodules named in a from-list initialize where the statement loads
# them, in from-list order, as CPython runs their top-level code.
from pkg import b, a  # tpyc: ok -- pkg.b, then pkg.a
import mid
from pkg import c  # tpyc: ok -- pkg.c after mid
from pkg import d  # tpyc: ok -- pkg.d here, before late
import late
import pkg.d  # already initialized above
import rel


def main() -> None:
    print("main", b.N, a.N, c.N, d.N, rel.x.N, rel.y.N)


main()
