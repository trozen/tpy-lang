# A class of the package and a submodule of its name that both hold a type
# `Inner` have one qualified name for two types: refused at the class, also
# where the submodule's C++ namespace is elsewhere
# (LANGUAGE_FEATURES.md "Submodule namespace binding").
from pkg import sub, inner

print(sub.Inner().n, inner().n)
