# A comprehension variable spelled like a walrus target of the same statement
# is refused: names match by spelling (docs/LANGUAGE_FEATURES.md "Walrus order").
def main() -> None:
    ys = [1, 2]
    # The comprehension's `x` is read beside the walrus storing `x`.
    print((x := 2), [x for x in ys])  # tpyc: error(/'x' is assigned with ':=' and used in the same statement, where TPy does not fix the order of evaluation; put the assignment and the use in separate statements/)


main()
