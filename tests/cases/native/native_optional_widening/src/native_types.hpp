#pragma once
#include <cstdint>
#include <optional>

namespace nw {

inline int64_t half(std::optional<int64_t> v) { return v ? *v / 2 : -1; }

// One overload per width, so the call shows the type it passes.
inline int32_t width(std::optional<int32_t>) { return 32; }
inline int32_t width(std::optional<int64_t>) { return 64; }
inline int32_t width_own(std::optional<int32_t>) { return 32; }
inline int32_t width_own(std::optional<int64_t>) { return 64; }
inline int32_t width_own_payload(std::optional<int32_t>) { return 32; }
inline int32_t width_own_payload(std::optional<int64_t>) { return 64; }

struct Base {
    int32_t n = 1;
};
struct Derived : Base {};

inline void bump(Base* v) {
    if (v) v->n += 1;
}

}  // namespace nw
