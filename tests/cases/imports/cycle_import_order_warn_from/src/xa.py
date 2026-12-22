# B is bound by the star import from the finished `rt`, before `xa` starts
# `xb`; Late and optind only by the imports after it, y never: it is only declared.
from rt import *  # noqa: F403
import xb
from xd import *  # noqa: F403
y: int
from nrt import optind  # noqa: E402


def main() -> None:
    print("bindings:", xb.read())
