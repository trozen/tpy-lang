# What does not bind a module-level name leaves it the builtin: a bare
# annotation, a comprehension's target, a name of a function.
list: int
lengths = [str + 1 for str in [1, 2]]


def grow(xs: list[int], s: str) -> None:
    dict = 7
    xs.append(dict)
    print("declared only:", xs, s, lengths)


def main() -> None:
    held = [1]
    grow(held, "s")
    print("declared only, after:", held)
