# A module global bound in both arms of an if moves into storage declared
# ahead of the if: refused for a @nomove value ("Movability").
from tpy import int32, nomove


@nomove
class P:
    def __init__(self, n: int32) -> None:
        self.n = n


flag: bool = True
if flag:
    G = P(1)
else:
    # Both arms move their value; the else arm's write is the one reported.
    G = P(2)  # tpyc: error(/cannot move a P into 'G' here: P is not movable .marked @nomove./)

print(G.n)
