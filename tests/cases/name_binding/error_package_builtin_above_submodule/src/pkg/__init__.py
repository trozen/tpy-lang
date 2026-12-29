print("loading")  # tpyc: error(/CPython may find the builtin 'print' here; TPy reads 'print' as module 'pkg.print'/)
from .print import who
