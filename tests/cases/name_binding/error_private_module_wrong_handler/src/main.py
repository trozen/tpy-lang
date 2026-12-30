# A handler for a same-named return exception of another private module does
# not catch the one the call returns.
from pkg._a import Refused
from pkg._b import checked


def main() -> None:
    try:
        print(checked(-1))  # tpyc: error(/may return 'Refused' which must be handled/)
    except Refused:
        print("wrong handler")


main()
