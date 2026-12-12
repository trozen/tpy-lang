# A resolver's method answer names an operand as its receiver.
from em import q_recv


def main() -> None:
    print(q_recv(1))  # tpyc: error(/resolver macro 'q_recv': receiver index 3 out of range/)


main()
