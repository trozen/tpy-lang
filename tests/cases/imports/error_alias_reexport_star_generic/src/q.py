# Declares the generic recursive alias the relay imports.
type Tree[T] = T | list[Tree[T]]
