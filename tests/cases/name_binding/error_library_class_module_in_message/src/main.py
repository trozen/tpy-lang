# A message names the module a library class is written in: `os` re-exports
# the class of its private module.
import os


class stat_result:
    pass


def take(x: stat_result) -> None:
    print("taken")


def main() -> None:
    take(os.stat("."))  # tpyc: error(/expected stat_result, got os\._types\.stat_result/)


main()
