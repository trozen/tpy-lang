# A call macro refuses valid code it does not handle yet: the error is at the
# call and says that it is not supported, not that the call is wrong.
from later import log


def main() -> None:
    log("text", "debug")  # tpyc: error(/compiling log\(\) with a level is not supported yet/)


main()
