# Imports binding the object a name already has are no rebinding: a variable
# its module updates, a module a star copies back, a package's own submodule,
# attachments that rebind nothing, and a library star.
import q as C
from bridge import *  # tpyc: ok
from m import x
from m import x  # tpyc: ok
# A module variable its module reassigns in an `if`, imported twice: the
# same attribute.
from config import debug
from config import debug  # tpyc: ok
import pkgre
import lpkg.C as child
import spkg.D as D
from spkg import *  # tpyc: ok
# A star of a library module binds only what it exports under its own names,
# not what a later named import of the module binds.
from math import *  # noqa: F403
from math import sqrt as _other  # tpyc: ok
import part_held
import part_os_star


def main() -> None:
    print("variable", x, debug)
    print("module", C.pick())
    print("package", pkgre.C.v(), pkgre.helpers())
    print("after finish", child.v())
    print("same submodule", D.v())
    print("math", _other(4.0))
    part_held.main()
    part_os_star.main()


main()
