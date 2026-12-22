# The native_global part_import_cycle imports.
from tpy import int32
from tpy.extern import native_global

optind: int32 = native_global("optind", binding="C")
