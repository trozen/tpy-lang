# An empty list says nothing about the element a `_` stands for
# (LANGUAGE_FEATURES "`_` wildcard type arguments"). The non-ASCII name
# before the annotation keeps the quoted '[]' on the right characters, as
# does a line separator (U+2028) inside a string literal before it.
def main() -> None:
    label = "A B"
    café: list[_] = []  # tpyc: error(/cannot deduce '_' in 'list\[_\]' from '\[\]'; write the type \(e.g. 'list\[int32\]'\)/)
    café.append(1)
    print(café, label)


main()
