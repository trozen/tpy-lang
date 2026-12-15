# A name kept from an earlier pass of a loop whose owned-unpack binding
# refills the same storage sees the new object -- warned at the rebinding
# line.
from fixtures import make_mixed


def unpack_alias() -> None:
    z, k = make_mixed(-1)
    for i in range(2):
        prev = z
        z, k = make_mixed(i)  # tpyc: warning(/'prev' will not keep the object it was given/)
        # deliberately blind to the divergence: the warning is the pin
        print("alias unpack", z.v, prev.v >= -1)


def main() -> None:
    unpack_alias()
