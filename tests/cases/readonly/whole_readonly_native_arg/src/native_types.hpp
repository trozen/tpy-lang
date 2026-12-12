#pragma once
#include <cstdint>
namespace nat {
struct Box { int32_t v; };
inline int32_t poke(const Box& b) { return b.v + 1; }
}
