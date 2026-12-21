# Binds a class by a star import under a name its own `type` alias then
# rebinds: the module exports the alias under that name, not the class (the
# header still names the class, BUGS.md#header-reexport-alias-names-star-class).
from defs import *
from tpy import int64

type Renamed = int64
