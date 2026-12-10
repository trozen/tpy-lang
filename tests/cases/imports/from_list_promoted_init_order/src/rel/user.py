# Relative from-lists followed by a from-list of an already imported
# package: each submodule initializes at its own statement.
import pkg
from . import z  # tpyc: ok -- relative: every name a submodule
from pkg import f  # tpyc: ok -- relative: pkg.f after rel.z
from . import w, VAL  # tpyc: ok -- relative: a submodule and a value
from pkg import g  # tpyc: ok -- relative: pkg.g after rel.w


def main() -> None:
    print("relative:", z.N, f.N, w.N, VAL, g.N)
