"""Listing sources that config.json can name in "source"."""
from .apish import ApiSh
from .rentcast import RentCast

SOURCES = {"apish": ApiSh, "rentcast": RentCast}
