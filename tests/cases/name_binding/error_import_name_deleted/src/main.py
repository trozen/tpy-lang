# A name its module deletes again cannot be imported.
from dep import x  # tpyc: error(/'x' not found in module 'dep'/)

print(x)
