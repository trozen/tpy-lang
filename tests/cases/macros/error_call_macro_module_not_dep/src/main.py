# ctx.module of a module the macro module's macro_deps does not declare is
# refused.
from bm import undeclared_module


def main() -> None:
    print(undeclared_module())  # tpyc: error(/ctx.module\('ndep_missing'\): 'ndep_missing' is not a macro_deps module of macro module 'bm'/)


main()
