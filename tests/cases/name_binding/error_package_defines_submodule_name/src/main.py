# A package that defines a name of its own beside a loaded submodule of that
# name, which one C++ namespace cannot hold: refused at the definition.
import pkg.sub

print(pkg.sub.who())
