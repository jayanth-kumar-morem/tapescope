import gzip
import json
import os

DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")


def load():
    with gzip.open(os.path.join(DATA, "snapshot.json.gz"), "rt") as f:
        return json.load(f)


def circuits(snap):
    for p in snap["processors"]:
        for c in p["circuits"]:
            yield p["address"], c
