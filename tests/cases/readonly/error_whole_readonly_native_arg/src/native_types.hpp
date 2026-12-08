#pragma once
#include <cstdint>
namespace nat {
struct Box { int32_t v; };
inline int32_t poke(Box& b) { b.v = 99; return b.v; }
}
