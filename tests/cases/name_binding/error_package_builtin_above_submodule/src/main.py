# A builtin a package uses above the import of its submodule of that name: the
# name is the package's, so the use reads it before it is bound
# (LANGUAGE_FEATURES.md "Submodule namespace binding").
from pkg import who

print(who())
