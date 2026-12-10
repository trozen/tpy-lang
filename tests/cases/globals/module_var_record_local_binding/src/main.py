# A record global of another module bound to a local aliases it (receiver,
# iterable and `del` positions: globals/module_var_record_receiver).
import store


def bind_and_write() -> None:
    e = store.env  # tpyc: ok
    e["b"] = "y"
    # A second write through the alias, read back through the global.
    e["c"] = "z"
    print(store.env["c"])


def main() -> None:
    bind_and_write()
    print(store.env["b"])


main()
