# A `type` alias a star import brings names its type in an annotation.
from lib import *


def main() -> None:
    x: MyInt = 42
    print(x)


main()
