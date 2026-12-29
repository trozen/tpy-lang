from tpy import int32
from .cli import limit


class Factory:
    def ArgumentParser(self) -> int32:
        return limit


# A parameter named like the submodule, which imports a builder macro of the
# method's name.
def read(cli: Factory) -> int32:
    result = cli.ArgumentParser()  # tpyc: ok
    return result
