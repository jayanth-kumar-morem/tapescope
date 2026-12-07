"""Fingerprints, clone families, earliest on-chain instances and the REF dependency graph.

Reads data/snapshot.json.gz, writes data/analysis.json and data/summary.json.
Wording rule: we report the "earliest on-chain instance (block N)", never an "original author".
"""
import hashlib
import json
import os
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

from . import netlist as nl
from .history import creation_blocks
from .rpc import Rpc
from .snapshot import DATA, load, circuits

TT_MAX_INPUTS = 12
PRIMITIVE_GATES = 8
TOP_FAMILIES = 40
DEEP_REF = 4


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def fingerprint(c, els):
    """Truth-table hash for small combinational circuits, else hash of (nIn, nOut, netlist bytes)."""
    n_in, n_out = c["nIn"], c["nOut"]
    if els is not None and n_in <= TT_MAX_INPUTS and all(e[0] == "N" for e in els):
        try:
            outs = nl.truth_table(els, n_in, n_out)
        except nl.IllFormed:
            outs = None
        if outs is not None:
            nbytes = ((1 << n_in) + 7) // 8
            h = hashlib.sha256(f"tt|{n_in}|{n_out}|".encode() + b"".join(m.to_bytes(nbytes, "little") for m in outs))
            full = (1 << (1 << n_in)) - 1
            const = all(m in (0, full) for m in outs)
            return "tt:" + h.hexdigest()[:24], const
    h = hashlib.sha256(f"nl|{n_in}|{n_out}|".encode() + bytes.fromhex(c.get("netlist") or ""))
    return "nl:" + h.hexdigest()[:24], None


def unused_inputs(els, n_in):
    used = set()
    for e in els:
        if e[0] == "N":
            used.add(e[1]); used.add(e[2])
        elif e[0] == "L":
            used.add(e[1])
        else:
            used.update(e[3])
    return sum(1 for i in range(n_in) if 2 + i not in used)


def main():
    t0 = time.time()
    snap = load()
    block = snap["block"]
    recs = {}
    for cpu, c in circuits(snap):
        key = f"{cpu}:{c['id']}"
        r = {"processor": cpu, "id": c["id"], "owner": c["owner"], "nIn": c.get("nIn"), "nOut": c.get("nOut"),
             "nState": c.get("nState"), "gateCount": c.get("gateCount"), "netlistBytes": len(c.get("netlist") or "") // 2,
             "flags": []}
        els = None
        try:
            els = nl.decode(bytes.fromhex(c.get("netlist") or ""))
        except nl.IllFormed as e:
            r["flags"].append("decodeError")
            r["decodeError"] = str(e)
        if els is not None:
            r["counts"] = nl.counts(els)
            r["refs"] = [f"{a}:{i}" for a, i in nl.ref_targets(els)]
            r["unusedInputs"] = unused_inputs(els, c["nIn"])
            if r["unusedInputs"]:
                r["flags"].append("unusedInputs")
            if r["counts"]["ref"] == 0 and c["gateCount"] != r["counts"]["nand"] + r["counts"]["latch"]:
                r["flags"].append("gateCountMismatch")
        else:
            r["counts"], r["refs"] = None, []
        fp, const = fingerprint(c, els)
        r["fingerprint"] = fp
        if const and c["nIn"] > 0:
            r["flags"].append("constantOutput")
        if (c.get("gateCount") or 0) < PRIMITIVE_GATES:
            r["flags"].append("commonPrimitive")
        recs[key] = r
    log(f"decoded + fingerprinted {len(recs)} circuits ({time.time() - t0:.0f}s)")

    # REF graph
    used_by = defaultdict(set)
    missing_targets = set()
    for k, r in recs.items():
        for t in set(r["refs"]):
            used_by[t].add(k)
            if t not in recs:
                missing_targets.add(t)
    depth = {}
    for start in recs:
        if start in depth:
            continue
        stack = [(start, False)]
        while stack:
            k, expanded = stack.pop()
            if k in depth:
                continue
            kids = [t for t in recs[k]["refs"] if t in recs] if k in recs else []
            if expanded or not kids:
                depth[k] = 1 + max((depth[t] for t in kids), default=-1) if kids else 0
                continue
            stack.append((k, True))
            stack.extend((t, False) for t in kids if t not in depth)
    for k, r in recs.items():
        r["usedBy"] = len(used_by.get(k, ()))
        r["depth"] = depth[k]
        if r["depth"] >= DEEP_REF:
            r["flags"].append("deepRefChain")
    edges = sum(len(set(r["refs"])) for r in recs.values())
    log(f"REF graph: {edges} edges, max depth {max(depth.values())}")

    # families
    groups = defaultdict(list)
    for k, r in recs.items():
        groups[r["fingerprint"]].append(k)
    fams = [(fp, ks) for fp, ks in groups.items() if len(ks) >= 2]
    fams.sort(key=lambda x: (-len(x[1]), x[0]))
    families = []
    for n, (fp, ks) in enumerate(fams, 1):
        fid = f"F{n:04d}"
        gates = [recs[k]["gateCount"] or 0 for k in ks]
        nets = {recs[k]["processor"] + str(recs[k]["netlistBytes"]) for k in ks}
        fam = {"familyId": fid, "fingerprint": fp, "kind": "truthTable" if fp.startswith("tt:") else "exactNetlist",
               "size": len(ks), "nIn": recs[ks[0]]["nIn"], "nOut": recs[ks[0]]["nOut"],
               "gateCountMin": min(gates), "gateCountMax": max(gates),
               "processors": len({recs[k]["processor"] for k in ks}),
               "owners": len({recs[k]["owner"] for k in ks}),
               "primitive": min(gates) < PRIMITIVE_GATES,
               "members": sorted(ks, key=lambda k: (recs[k]["processor"], recs[k]["id"]))}
        families.append(fam)
        for k in ks:
            recs[k]["familyId"], recs[k]["familySize"] = fid, len(ks)
    for r in recs.values():
        r.setdefault("familyId", None)
        r.setdefault("familySize", 1)
    log(f"families (size>=2): {len(families)}, non-primitive: {sum(1 for f in families if not f['primitive'])}")

    # earliest on-chain instance for the top non-primitive families
    top = [f for f in families if not f["primitive"]][:TOP_FAMILIES]
    targets = defaultdict(set)
    for f in top:
        first = {}
        for k in f["members"]:  # within one processor, the lowest id is the earliest
            cpu, i = recs[k]["processor"], recs[k]["id"]
            first[cpu] = min(first.get(cpu, i), i)
        f["_probe"] = [f"{cpu}:{i}" for cpu, i in first.items()]
        for cpu, i in first.items():
            targets[cpu].add(i)
    t1 = time.time()
    cache, hist_errors = creation_blocks(targets, block, log=log)
    log(f"historical lookups done ({time.time() - t1:.0f}s)")
    ts_needed = set()
    for f in top:
        probed = [(cache[k], recs[k]["processor"], recs[k]["id"], k) for k in f.pop("_probe") if k in cache]
        for b, _, _, k in probed:
            recs[k]["creationBlock"] = b
        if not probed:
            f["earliest"] = None
            continue
        probed.sort()
        b0 = probed[0][0]
        tied = [p[3] for p in probed if p[0] == b0]
        f["earliest"] = {"circuit": probed[0][3], "block": b0, "tiedInSameBlock": tied if len(tied) > 1 else [],
                         "label": f"earliest on-chain instance (block {b0})",
                         "lookedUp": len(probed)}
        for k in tied:
            recs[k]["earliestInFamily"] = True
            if "earliestInstance" not in recs[k]["flags"]:
                recs[k]["flags"].append("earliestInstance")
        ts_needed.add(b0)
    rpc = Rpc()
    with ThreadPoolExecutor(8) as ex:
        ts = dict(zip(sorted(ts_needed), ex.map(rpc.block_timestamp, sorted(ts_needed))))
    for f in top:
        if f.get("earliest"):
            f["earliest"]["timestamp"] = ts[f["earliest"]["block"]]
            f["earliest"]["time"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts[f["earliest"]["block"]]))
    for r in recs.values():
        r.setdefault("earliestInFamily", False)
        r.setdefault("creationBlock", None)

    # outputs
    analysis = {"chainId": snap["chainId"], "block": block, "blockTimestamp": snap["blockTimestamp"],
                "factory": snap["factory"],
                "method": {"fingerprint": f"truth table (sha256) for REF-free, LATCH-free circuits with nIn <= {TT_MAX_INPUTS}, evaluated locally per TAP-02; otherwise sha256(nIn, nOut, netlist bytes)",
                           "family": "circuits sharing a fingerprint, size >= 2",
                           "commonPrimitive": f"gateCount < {PRIMITIVE_GATES}; a family is primitive if any member is",
                           "earliest": "creation block by bisecting nextId() over historical blocks for the lowest-id member per processor; labelled 'earliest on-chain instance', never 'original author'",
                           "depth": "longest REF chain below a circuit (0 = no REF)"},
                "families": families, "circuits": recs}
    with open(os.path.join(DATA, "analysis.json"), "w") as f:
        json.dump(analysis, f, separators=(",", ":"))
    conf = {}
    cp = os.path.join(DATA, "conformance.json")
    if os.path.exists(cp):
        with open(cp) as f:
            c = json.load(f)
        conf = {"circuits": c["circuits"], "vectors": c["vectors"], "passed": c["passed"], "failed": c["failed"]}
    flags = defaultdict(int)
    for r in recs.values():
        for fl in r["flags"]:
            flags[fl] += 1
    in_fam = sum(f["size"] for f in families)
    summary = {
        "block": block, "blockTimestamp": snap["blockTimestamp"],
        "processors": len(snap["processors"]),
        "processorsWithCircuits": sum(1 for p in snap["processors"] if p["circuits"]),
        "circuits": len(recs), "owners": len({r["owner"] for r in recs.values()}),
        "decoded": sum(1 for r in recs.values() if r["counts"] is not None),
        "truthTableFingerprints": sum(1 for r in recs.values() if r["fingerprint"].startswith("tt:")),
        "distinctFingerprints": len(groups),
        "families": len(families), "nonPrimitiveFamilies": sum(1 for f in families if not f["primitive"]),
        "circuitsInFamilies": in_fam, "shareInFamilies": round(in_fam / len(recs), 4),
        "uniqueCircuits": sum(1 for r in recs.values() if r["familySize"] == 1),
        "largestFamily": {k: families[0][k] for k in ("familyId", "size", "gateCountMin", "processors", "owners")} if families else None,
        "refEdges": edges, "circuitsUsingRef": sum(1 for r in recs.values() if r["refs"]),
        "circuitsReferenced": len(used_by), "maxRefDepth": max(depth.values()),
        "missingRefTargets": sorted(missing_targets),
        "mostUsed": sorted(({"circuit": k, "usedBy": len(v)} for k, v in used_by.items()), key=lambda x: -x["usedBy"])[:10],
        "flags": dict(flags),
        "earliestLookups": {"families": len(top), "withEarliest": sum(1 for f in top if f.get("earliest")),
                            "processorErrors": hist_errors},
        "conformance": conf,
        "runtimeSeconds": round(time.time() - t0, 1),
    }
    with open(os.path.join(DATA, "summary.json"), "w") as f:
        json.dump(summary, f, indent=1)
    log("SUMMARY " + json.dumps({k: v for k, v in summary.items() if k not in ("mostUsed", "missingRefTargets")}))
    log("top 10 families:")
    for f in families[:10]:
        e = (f.get("earliest") or {})
        print(f"  {f['familyId']} size={f['size']} kind={f['kind']} gates={f['gateCountMin']}-{f['gateCountMax']} "
              f"procs={f['processors']} owners={f['owners']} primitive={f['primitive']} "
              f"earliest={e.get('block', '-')} {e.get('time', '')}")
    log("top 10 NON-primitive families:")
    for f in top[:10]:
        e = (f.get("earliest") or {})
        print(f"  {f['familyId']} size={f['size']} kind={f['kind']} gates={f['gateCountMin']}-{f['gateCountMax']} "
              f"procs={f['processors']} owners={f['owners']} earliest={e.get('block', '-')} {e.get('time', '')} "
              f"circuit={e.get('circuit', '-')} ties={len(e.get('tiedInSameBlock', []))}")


if __name__ == "__main__":
    main()
