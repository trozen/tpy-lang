# A package that binds a name of its submodule to something else: CPython's
# from-import takes the package's attribute, TPy the submodule. Refused, with
# the use below a second error only the wrong module causes.
from pkg import sub  # tpyc: error(/CPython binds 'sub' here to the 'sub' that 'pkg.sub' binds on line 1; TPy reads 'sub' as module 'pkg.sub'/)

print(sub())
