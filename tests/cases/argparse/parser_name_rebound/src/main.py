# A name imported as `ArgumentParser` and then assigned is the assigned object:
# its calls are not expanded as the argparse builder.
from argparse import ArgumentParser
from tpy import Own

class Options:
    code: str = "custom"

class Parser:
    def add_argument(self, name: str) -> None: pass
    def parse_args(self, words: list[str]) -> Own[Options]: return Options()

class Factory:
    def __call__(self) -> Own[Parser]: return Parser()

ArgumentParser = Factory()

def run() -> None:
    # The factory, not the class of argparse.
    p = ArgumentParser()
    p.add_argument("code")
    args = p.parse_args(["standard"])
    print(args.code)

run()
