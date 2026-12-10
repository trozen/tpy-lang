from delmac import add_del  # tpyc: error(/'__del__' must not have parameters/)
# A class-macro `__del__` takes no parameters, as a written one does (the
# error is located at the fragment's own line number:
# BUGS.md#macro-fragment-diag-local-line).


@add_del
class R:
    pass


print("ok")
