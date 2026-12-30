from tplib.json.model import field, model
from tpy import int32


@model
class Item:
    x: int32 = field(alias="plugin_key")
