# A function body cannot delete a module-level name: `global x` then `del x`
# is refused at the `del`, whatever binds x (here a plain module variable);
# the local deleted beside it is not refused. Rewrite: rebind x, no `del`.
# Rule: docs/LANGUAGE_FEATURES.md, `del x`.
level = 1


def reset(local: int) -> None:
    global level
    del local, level  # tpyc: error(/'level' is a module-level name; a function cannot delete it in TPy/)
    level = 2


reset(1)
print(level)
