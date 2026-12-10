#pragma once
#include <cstdint>

// The C++ side of a frozen @dataclass over a @native class: the methods
// the class macro adds are bindings, so the struct provides them.
namespace my {
struct P {
    int32_t n = 0;
    int64_t __hash__() const { return n; }
    bool __eq__(const P& other) const { return n == other.n; }
    bool operator==(const P& other) const { return n == other.n; }
};
}
