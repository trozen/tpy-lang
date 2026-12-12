# A macro another macro's expansion calls takes no caller reference: its
# CPython fallback would read the outer macro module's globals.
from bm import composed_ref

sink = 3


def main() -> None:
    print(composed_ref())  # tpyc: error(/macro 'sink_ref': ctx.caller_ref\('sink'\) in a macro another macro's expansion calls is not supported; the outer macro passes the value as an argument/)


main()
