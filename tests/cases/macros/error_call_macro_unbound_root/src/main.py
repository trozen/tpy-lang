# A dotted macro call whose root name the module never binds names nothing
# (a NameError under CPython): `from pkg.mx import m_id` binds `m_id`, not
# `pkg`.
from pkg.mx import m_id


def f() -> int:
    return pkg.mx.m_id(1)  # tpyc: error(/Undefined variable: 'pkg'/)


print(f(), m_id(2))
