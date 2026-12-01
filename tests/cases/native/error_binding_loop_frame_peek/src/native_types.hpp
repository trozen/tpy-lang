#pragma once
#include <cstdint>

template <class P> int32_t peek_twice(P&& p) { return p.peek() * 2; }
