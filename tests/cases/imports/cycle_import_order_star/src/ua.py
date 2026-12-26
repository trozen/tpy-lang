# `ua` star-imports `ub`, which star-imports `ua` back while `ua` has bound
# nothing: every name `ua` ends up with is one of `ub`'s own.
# `kc`, outside the cycle, defines the class `ub` relays.
import kc  # noqa: F401
from ub import *  # noqa: F403
