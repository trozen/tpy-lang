#pragma once
#include <cstdint>

template <class T> inline void clear_native(T& v) { v.clear(); }
template <class T> inline int32_t size_of(const T& v) { return static_cast<int32_t>(v.size()); }
