"""Creation block of circuits by bisecting the processor's nextId() over historical blocks.

Circuit (cpu, id) exists at block N iff nextId(N) > id. All ids looked up on the same processor
share one bisection tree, so many ids cost little more than one. Results cached in data/raw/.
"""
import json
import os
import threading
from concurrent.futures import ThreadPoolExecutor

from . import abi
from .rpc import Rpc, RpcError
from .snapshot import DATA

CACHE = os.path.join(DATA, "raw", "creation_blocks.json")
ARCHIVE_RPCS = ["https://rpc.xlayer.tech", "https://xlayerrpc.okx.com"]


def _load():
    if os.path.exists(CACHE):
        with open(CACHE) as f:
            return json.load(f)
    return {}


def creation_blocks(targets, snapshot_block, workers=12, log=print):
    """targets: dict cpu -> set(ids). Returns dict "cpu:id" -> block (cached)."""
    cache = _load()
    lock = threading.Lock()
    rpc = Rpc(urls=ARCHIVE_RPCS)
    calls = [0]

    def next_id(cpu, block):
        with lock:
            calls[0] += 1
        d = rpc.eth_call(cpu, bytes.fromhex(abi.SEL_NEXT_ID), block=block)
        return abi.dec_uint(d) if len(d) >= 32 else 1   # contract not deployed yet => no circuits

    def solve(cpu, lo, hi, ids, out):
        # invariant: every id in ids does not exist at lo and exists at hi
        while ids:
            if hi - lo <= 1:
                for i in ids:
                    out[i] = hi
                return
            mid = (lo + hi) // 2
            nm = next_id(cpu, mid)
            left = [i for i in ids if i < nm]
            right = [i for i in ids if i >= nm]
            if left and right:
                solve(cpu, lo, mid, left, out)
                lo, ids = mid, right
            elif left:
                hi, ids = mid, left
            else:
                lo, ids = mid, right

    errors = {}

    def work(cpu):
        ids = sorted(i for i in targets[cpu] if f"{cpu}:{i}" not in cache)
        if not ids:
            return
        out = {}
        try:
            solve(cpu, 0, snapshot_block, ids, out)
        except RpcError as e:
            errors[cpu] = str(e)[:300]
        with lock:
            for i, b in out.items():
                cache[f"{cpu}:{i}"] = b

    with ThreadPoolExecutor(workers) as ex:
        list(ex.map(work, list(targets)))
    tmp = CACHE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(cache, f)
    os.replace(tmp, CACHE)
    log(f"creation blocks: {sum(len(v) for v in targets.values())} targets, {calls[0]} historical eth_calls, {len(errors)} processor errors")
    return cache, errors
