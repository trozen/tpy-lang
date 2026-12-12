# A dotted call through a module that re-exports the caller's own function
# in an import cycle (`b.g()` in `a`, `b` doing `from a import g`) calls the
# declaring module's function.
import a


a.run()
