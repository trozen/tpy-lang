#pragma once
#include <cstdint>
#include <vector>

using IntVec = std::vector<int32_t>;
struct Opaque;
// A C++ class whose own truth is False, which its stub does not bind.
struct Lit {
    explicit operator bool() const { return false; }
    int32_t __len__() const { return 0; }
};
// A binding of a C array: no truth operation takes one.
using Row = int32_t[2];
// A list subclass's host whose own `__bool__` its stub does not bind.
struct Bags : std::vector<int32_t> { bool __bool__() const { return true; } };
// Its generic sibling: the list's truth at the instance's element type.
template <typename T>
struct MyVec : std::vector<T> { bool __bool__() const { return true; } };
