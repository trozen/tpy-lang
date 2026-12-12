# Plain union aliases the modules beside main.py import.
from tpy import int32, uint16

Num = int32 | str
Short = uint16 | str
