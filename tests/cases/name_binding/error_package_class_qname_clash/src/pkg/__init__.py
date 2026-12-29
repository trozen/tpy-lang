from .sub import inner


class sub:  # tpyc: error(/'pkg' defines 'sub' and has a submodule 'pkg.sub'; a program using both is not supported yet/)
    class Inner:
        n: int = 1
