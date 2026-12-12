# A name a macro builds never resolves to a caller local: one the caller
# binds locally is refused (a caller binding is named through caller_ref).
from em import ref_local


def main() -> None:
    total = 3
    print(ref_local(), total)  # tpyc: error(/call macro 'ref_local' builds the name 'total' directly/)


main()
