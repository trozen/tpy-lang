# Binds a class by a star import under a name its own `type` alias then
# rebinds: the module exports the alias under that name, not the class, to a
# body and to a C++ reader of the importing module's header.
from defs import *
from tpy import int64

type Renamed = int64
