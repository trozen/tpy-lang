# A star import that rebinds a name an earlier `as` import bound is refused
# (BUGS.md#import-rebinds-module-name-refused): the star's own bindings are
# what the import-rebind check reads, not dropped beside the named import
# (CPython: `cos` is math.cos again, 1.0).
from math import sin as cos
from math import *  # tpyc: error(/rebinds 'cos'/)

print(cos(0.0))
