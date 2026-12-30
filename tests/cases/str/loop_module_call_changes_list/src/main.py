# A call through a module of a function written as a C++ template, in a loop
# over texts: where the call changes the list, the loop variable is a copy.
import change


def cleared() -> None:
    xs = ["a text that is too long for the small buffer", "b"]
    for t in xs:
        # the list is an argument
        change.wipe(xs)
        print("cleared", t, len(xs))
        break


def replaced() -> None:
    for t in change.TEXTS:
        # the template calls back into a function that writes the module's list
        change.fire()
        print("replaced", t)


cleared()
replaced()
print("now", change.TEXTS[0])
