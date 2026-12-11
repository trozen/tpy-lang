# Imports its cycle peer's alias.
from cycle_a import Node


def name() -> str:
    return "b"


def push(n: Node) -> None:
    if isinstance(n, list):
        n.append(9)
