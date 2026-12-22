# A module variable bound to a C global, imported by main.py.
from tpy import int32
from tpy.extern import native_global

x: int32 = native_global("optind", binding="C")
