#pragma once
#include <cstdint>
#include <type_traits>

// 1 when the caller hands a const object, 2 when a mutable one.
template <class T> inline int32_t mut_of(T&& x) {
    (void)x;
    return std::is_const_v<std::remove_reference_t<T>> ? 1 : 2;
}
template <class T> inline int32_t mut_of_ba(T&& x) { return mut_of(static_cast<T&&>(x)); }
struct Probe {
    template <class T> int32_t m(T&& x) {
        (void)x;
        return std::is_const_v<std::remove_reference_t<T>> ? 1 : 2;
    }
    template <class T> int32_t m_ba(T&& x) { return m(static_cast<T&&>(x)); }
};
