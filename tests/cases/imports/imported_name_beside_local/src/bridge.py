# Imports a class under a name its own `type` alias then rebinds: the module
# exports the alias under that name, not the class.
from defs import Point as Renamed
from tpy import int64

type Renamed = int64
