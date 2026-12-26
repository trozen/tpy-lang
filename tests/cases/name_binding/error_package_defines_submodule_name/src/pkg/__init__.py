base = 3


def sub() -> int:  # tpyc: error(/'pkg' defines 'sub' and has a submodule 'pkg.sub'; a program using both is not supported yet/)
    return base
