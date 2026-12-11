import pkgre.C as ignored
# The submodule the line above attached, imported again: no rebinding.
import pkgre.C as C  # tpyc: ok
# The submodule this item attaches is part of what it binds.
from pkgre.helpers import helpers  # tpyc: ok
