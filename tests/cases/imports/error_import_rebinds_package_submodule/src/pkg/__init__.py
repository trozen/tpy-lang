import pkg.C as ignored
from s import C  # tpyc: error(/'from s import C' \(line 2\) rebinds 'C', which line 1 binds to its submodule 'pkg\.C'/)
