from cfgmac import Config  # tpyc: error(/Protocol type 'Iterator' cannot be used as a return type in '__tpy_builder_config_1\.items'/)
# A quoted nested def a builder emits as a record's method is refused as a written method's
# non-yielding Iterator return is (docs/LANGUAGE_FEATURES.md "A function that does not yield
# may not declare a static-protocol return").
from typing import Iterator
from tpy import int32


def main() -> None:
    c = Config()
    # The subject: the emitted record's `items` (the error lands on the
    # fragment's line 1: BUGS.md#macro-fragment-diag-local-line).
    cfg = c.build()
    for x in cfg.items():
        print(x)


main()
