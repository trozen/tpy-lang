# Two defaults across an import cycle that construct each other's class
# need themselves: refused with the chain, at the default whose
# construction meets it.
import cyc_f


def main() -> None:
    print(cyc_f.F().n)


main()
