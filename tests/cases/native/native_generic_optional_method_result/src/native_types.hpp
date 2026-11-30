#pragma once
#include <tpy/tpy.hpp>
#include <optional>

// A holder whose `get` hands back the generic `T | None` trait form:
// `std::optional<T>` at a value T, a pointer into the holder at a class.
template<typename T>
struct CppHolder {
    std::optional<::tpy::storage_t<T>> val;
    explicit CppHolder(::tpy::param_val_or_cref_t<T> v) : val(v) {}
    ::tpy::opt_val_or_ptr_t<T> get() {
        return ::tpy::to_opt_form<::tpy::opt_val_or_ptr_t<T>>(val);
    }
    void clear() { val.reset(); }
};
