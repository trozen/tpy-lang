# The same with a library module whose star re-binds a renamed function
# (BUGS.md#import-rebinds-module-name-refused; CPython: `loads` parses, 42).
from json import dumps as loads
from json import *  # tpyc: error(/rebinds 'loads'/)

print(loads('42'))
