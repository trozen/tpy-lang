# `CancelledError` is no builtin: an `except` clause needs its import.
def main() -> None:
    try:
        raise ValueError("a")
    except CancelledError:  # tpyc: error(/'CancelledError' requires: from tpy import CancelledError/)
        print("cancelled")
    except ValueError:
        print("value")


main()
