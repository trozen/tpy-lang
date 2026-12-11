# A failed Send assertion over another module's alias in an alias body names
# that alias, not the member it failed on.
import q
from tpy import Send

type Shared = Send[q.Tree]  # tpyc: error(/`Send\[Tree\]`: 'Tree' is not Send/)


def main() -> None:
    print(1)


main()
