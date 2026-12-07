"""Differential check: local TAP-02 evaluator vs on-chain eval(id, inputs) at the snapshot block."""
import json
import os
import random

from . import abi, netlist as nl
from .rpc import Rpc
from .snapshot import DATA, load, circuits


def main(n=40, seed=196):
    snap = load()
    rpc = Rpc()
    rpc.pin(snap["block"])
    cands = []
    for cpu, c in circuits(snap):
        if c.get("nState") != 0 or not c.get("netlist"):
            continue
        try:
            els = nl.decode(bytes.fromhex(c["netlist"]))
        except nl.IllFormed:
            continue
        if any(e[0] != "N" for e in els) or c["gateCount"] > 20000:
            continue
        cands.append((cpu, c, els))
    rng = random.Random(seed)
    # stratify by size so small and large circuits are both covered
    cands.sort(key=lambda x: x[1]["gateCount"])
    step = len(cands) / n
    sample = [cands[int(k * step + rng.random() * step)] for k in range(n)]
    calls, rows = [], []
    for cpu, c, els in sample:
        for _ in range(2):
            inp = bytes(rng.getrandbits(8) for _ in range((c["nIn"] + 7) // 8))
            calls.append((cpu, bytes.fromhex(abi.SEL_EVAL) + abi.word(c["id"]) + abi.word(64)
                          + abi.word(len(inp)) + abi.pad32(inp)))
            rows.append((cpu, c, els, inp))
    res = []
    for k in range(0, len(calls), 20):
        res += rpc.multicall(calls[k:k + 20])
    per = {}
    for (cpu, c, els, inp), (ok, data) in zip(rows, res):
        local = nl.eval_once(els, c["nIn"], c["nOut"], inp).hex()
        chain = abi.dec_bytes(data, 0).hex() if ok else None
        key = f"{cpu}:{c['id']}"
        r = per.setdefault(key, {"processor": cpu, "id": c["id"], "nIn": c["nIn"], "nOut": c["nOut"],
                                 "gateCount": c["gateCount"], "vectors": [], "pass": True})
        match = ok and chain == local
        r["vectors"].append({"inputs": inp.hex(), "local": local, "onchain": chain if ok else None,
                             "onchainError": None if ok else abi.revert_reason(data), "match": match})
        r["pass"] = r["pass"] and match
    out = {"block": snap["block"], "method": "local TAP-02 evaluator vs eth_call eval(id,inputs) via Multicall3 at the snapshot block; 2 random input vectors per circuit; REF-free, LATCH-free circuits stratified by gateCount",
           "circuits": len(per), "vectors": len(rows),
           "passed": sum(1 for r in per.values() if r["pass"]),
           "failed": sum(1 for r in per.values() if not r["pass"]),
           "results": list(per.values())}
    with open(os.path.join(DATA, "conformance.json"), "w") as f:
        json.dump(out, f, indent=1)
    print(f"conformance: {out['passed']}/{out['circuits']} circuits pass ({out['vectors']} vectors), {out['failed']} failed")
    return out


if __name__ == "__main__":
    main()
