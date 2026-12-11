from s import C
# Importing the submodule binds it on the package as `C`.
import pkg.C as ignored
from s import C  # tpyc: error(/'from s import C' \(line 4\) rebinds 'C', which line 3 binds to its submodule 'pkg\.C'/)
