#pragma once
namespace tpyapp::pkg::area { struct Shape; }
namespace host {
template <class S> void widen_any(S& s) { s.w += 1; }
inline void widen(::tpyapp::pkg::area::Shape& s) { widen_any(s); }
}
