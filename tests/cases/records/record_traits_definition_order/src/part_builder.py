# A record a builder macro makes (argparse's parsed namespace) gets the
# derived Send / Sync answer like any record.
from argparse import ArgumentParser


def main() -> None:
    parser = ArgumentParser(description="traits")
    parser.add_argument("--count", type=int, default=1)
    args = parser.parse_args(["--count", "5"])  # tpyc: is_send(yes) is_sync(yes)
    print("builder:", args.count)
