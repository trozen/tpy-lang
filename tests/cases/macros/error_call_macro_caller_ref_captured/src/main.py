# A caller reference the expansion puts where a binder of the pasted syntax
# rebinds the name is refused (it would read the binder).
from bm import captured_ref

sink = 17


def main() -> None:
    print(captured_ref([x for sink in [99] for x in [0]]))  # tpyc: error(/puts a reference to the caller's 'sink' where the expansion's own binder 'sink' captures it/)


main()
