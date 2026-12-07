"""Snapshot all TapeOut processors and circuits on X Layer mainnet at one pinned block.

Usage: python3 -m tapescope.crawl [--block N] [--workers 6] [--limit-netlists]
Resumable: phase results are cached in data/raw/<block>/ and reused on rerun.
"""
import argparse
import gzip
import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from . import abi
from .rpc import Rpc, CHAIN_ID

FACTORY = "0x1f09DAeFA827f02CBb40967cc91b259763760761"
DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")

CHUNK_SMALL = 250            # calls per multicall for small fixed-size returns
NETLIST_BYTES_BUDGET = 250_000  # estimated netlist bytes per multicall
BYTES_PER_GATE = 7           # NAND record = 7 bytes (TAP-02 §2); used only for batching estimates
LIMIT_GATES = 5000           # fallback limits (only with --limit-netlists)
LIMIT_PER_CPU = 600


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def chunks(xs, n):
    for i in range(0, len(xs), n):
        yield xs[i:i + n]


def run_multicalls(rpc, batches, workers):
    """batches: list of call lists. Returns flat results in order."""
    with ThreadPoolExecutor(workers) as ex:
        res = list(ex.map(rpc.multicall, batches))
    return [r for b in res for r in b]


def cached(path, fn):
    if os.path.exists(path):
        with open(path) as f:
            return json.load(f)
    val = fn()
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(val, f)
    os.replace(tmp, path)
    return val


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--block", type=int)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--limit-netlists", action="store_true",
                    help=f"fetch netlists only for gateCount<={LIMIT_GATES} and first {LIMIT_PER_CPU} ids per processor")
    args = ap.parse_args()
    t0 = time.time()
    rpc = Rpc()

    # resume: reuse the last pinned block unless one is given
    os.makedirs(os.path.join(DATA, "raw"), exist_ok=True)
    pin_file = os.path.join(DATA, "raw", "pinned.json")
    if args.block is None and os.path.exists(pin_file):
        with open(pin_file) as f:
            args.block = json.load(f)["block"]
    block, ts = rpc.pin(args.block)
    with open(pin_file, "w") as f:
        json.dump({"block": block, "timestamp": ts}, f)
    raw = os.path.join(DATA, "raw", str(block))
    os.makedirs(raw, exist_ok=True)
    log(f"pinned block {block} (timestamp {ts})")

    # 1. processors
    cpu_count = abi.dec_uint(rpc.eth_call(FACTORY, bytes.fromhex(abi.SEL_CPU_COUNT)))
    log(f"cpuCount = {cpu_count}")

    def get_cpus():
        calls = [(FACTORY, abi.enc_uint_call(abi.SEL_CPU_AT, i)) for i in range(cpu_count)]
        res = run_multicalls(rpc, list(chunks(calls, CHUNK_SMALL)), args.workers)
        return [abi.dec_address(d) if ok else None for ok, d in res]
    cpus = cached(os.path.join(raw, "cpus.json"), get_cpus)

    def get_next_ids():
        calls = [(c, bytes.fromhex(abi.SEL_NEXT_ID)) for c in cpus]
        res = run_multicalls(rpc, list(chunks(calls, CHUNK_SMALL)), args.workers)
        return [abi.dec_uint(d) if ok and len(d) >= 32 else None for ok, d in res]
    next_ids = cached(os.path.join(raw, "next_ids.json"), get_next_ids)
    failures = []
    for i, (c, n) in enumerate(zip(cpus, next_ids)):
        if c is None:
            failures.append({"phase": "cpuAt", "index": i})
        elif n is None:
            failures.append({"phase": "nextId", "processor": c})
    total = sum(n - 1 for n in next_ids if n)
    log(f"processors: {len(cpus)}, with circuits: {sum(1 for n in next_ids if n and n > 1)}, circuits: {total}")

    # 2. circuitInfo + ownerOf for every circuit
    pairs = [(c, i) for c, n in zip(cpus, next_ids) if c and n for i in range(1, n)]

    def get_info():
        calls = []
        for c, i in pairs:
            calls.append((c, abi.enc_uint_call(abi.SEL_CIRCUIT_INFO, i)))
            calls.append((c, abi.enc_uint_call(abi.SEL_OWNER_OF, i)))
        res = run_multicalls(rpc, list(chunks(calls, CHUNK_SMALL)), args.workers)
        out = []
        for k in range(len(pairs)):
            (iok, idata), (ook, odata) = res[2 * k], res[2 * k + 1]
            info = [abi.dec_uint(idata, j) for j in range(4)] if iok and len(idata) >= 128 else None
            owner = abi.dec_address(odata) if ook and len(odata) >= 32 else None
            out.append({"info": info, "infoErr": None if info else abi.revert_reason(idata),
                        "owner": owner, "ownerErr": None if owner else abi.revert_reason(odata)})
        return out
    t1 = time.time()
    infos = cached(os.path.join(raw, "infos.json"), get_info)
    log(f"circuitInfo+ownerOf done for {len(infos)} circuits ({time.time() - t1:.0f}s)")

    # 3. netlists (resumable jsonl)
    nl_path = os.path.join(raw, "netlists.jsonl")
    netlists = {}
    if os.path.exists(nl_path):
        with open(nl_path) as f:
            for line in f:
                try:
                    r = json.loads(line)
                except json.JSONDecodeError:
                    continue  # partial last line from an interrupted run
                netlists[(r["c"], r["i"])] = r
    skipped = []
    todo = []
    for (c, i), inf in zip(pairs, infos):
        if inf["info"] is None:
            continue
        gates = inf["info"][3]
        if args.limit_netlists and (gates > LIMIT_GATES or i > LIMIT_PER_CPU):
            skipped.append({"processor": c, "id": i, "gateCount": gates,
                            "reason": "gateCount" if gates > LIMIT_GATES else "perProcessorCap"})
            continue
        if (c, i) not in netlists:
            todo.append((c, i, gates))
    # batch by estimated size (gateCount is an upper-ish bound for top-level size, REF aside)
    batches, cur, size = [], [], 0
    for c, i, g in todo:
        est = max(64, g * BYTES_PER_GATE)
        if cur and (size + est > NETLIST_BYTES_BUDGET or len(cur) >= CHUNK_SMALL):
            batches.append(cur)
            cur, size = [], 0
        cur.append((c, i))
        size += est
    if cur:
        batches.append(cur)
    log(f"netlists: {len(netlists)} cached, {len(todo)} to fetch in {len(batches)} batches, {len(skipped)} skipped by limits")

    lock = threading.Lock()
    done = [0]
    t2 = time.time()
    with open(nl_path, "a") as out:
        def work(batch):
            res = rpc.multicall([(c, abi.enc_uint_call(abi.SEL_NETLIST, i)) for c, i in batch])
            lines = []
            for (c, i), (ok, d) in zip(batch, res):
                if ok:
                    r = {"c": c, "i": i, "netlist": abi.dec_bytes(d, 0).hex()}
                else:
                    r = {"c": c, "i": i, "netlist": None, "err": abi.revert_reason(d)}
                lines.append(r)
            with lock:
                for r in lines:
                    out.write(json.dumps(r) + "\n")
                    netlists[(r["c"], r["i"])] = r
                out.flush()
                done[0] += 1
                if done[0] % 20 == 0 or done[0] == len(batches):
                    log(f"  netlist batches {done[0]}/{len(batches)} ({time.time() - t2:.0f}s)")
        with ThreadPoolExecutor(args.workers) as ex:
            for f in [ex.submit(work, b) for b in batches]:
                f.result()

    # 4. assemble snapshot
    by_cpu = {}
    for (c, i), inf in zip(pairs, infos):
        nl = netlists.get((c, i))
        circ = {"id": i, "owner": inf["owner"]}
        if inf["info"]:
            circ.update(dict(zip(["nIn", "nOut", "nState", "gateCount"], inf["info"])))
        else:
            failures.append({"phase": "circuitInfo", "processor": c, "id": i, "error": inf["infoErr"]})
        if inf["owner"] is None:
            failures.append({"phase": "ownerOf", "processor": c, "id": i, "error": inf["ownerErr"]})
        if nl is not None:
            circ["netlist"] = nl["netlist"]
            if nl["netlist"] is None:
                failures.append({"phase": "netlist", "processor": c, "id": i, "error": nl.get("err")})
        by_cpu.setdefault(c, []).append(circ)
    processors = [{"index": k, "address": c, "nextId": n, "circuits": by_cpu.get(c, [])}
                  for k, (c, n) in enumerate(zip(cpus, next_ids))]
    snap = {"chainId": CHAIN_ID, "block": block, "blockTimestamp": ts, "factory": FACTORY,
            "processors": processors}
    snap_path = os.path.join(DATA, "snapshot.json.gz")
    with gzip.open(snap_path, "wt") as f:
        json.dump(snap, f, separators=(",", ":"))

    n_circ = sum(len(p["circuits"]) for p in processors)
    n_nl = sum(1 for p in processors for c in p["circuits"] if c.get("netlist"))
    summary = {
        "chainId": CHAIN_ID, "block": block, "blockTimestamp": ts, "factory": FACTORY,
        "cpuCountAtBlock": cpu_count,
        "processors": len(processors),
        "processorsWithCircuits": sum(1 for p in processors if p["circuits"]),
        "circuitsExpected_sumNextIdMinus1": total,
        "circuitsInSnapshot": n_circ,
        "circuitsWithInfo": sum(1 for p in processors for c in p["circuits"] if "gateCount" in c),
        "circuitsWithOwner": sum(1 for p in processors for c in p["circuits"] if c["owner"]),
        "circuitsWithNetlist": n_nl,
        "netlistBytesTotal": sum(len(c["netlist"]) // 2 for p in processors for c in p["circuits"] if c.get("netlist")),
        "gateCountTotal": sum(c.get("gateCount", 0) for p in processors for c in p["circuits"]),
        "largestProcessorCircuits": max((len(p["circuits"]) for p in processors), default=0),
        "netlistLimitsApplied": bool(args.limit_netlists),
        "netlistsSkipped": len(skipped),
        "skipped": skipped,
        "failuresCount": len(failures),
        "failures": failures,
        "checks": {
            "processorCountEqualsCpuCount": len(processors) == cpu_count,
            "circuitCountEqualsSumNextIdMinus1": n_circ == total,
        },
        "snapshotBytes": os.path.getsize(snap_path),
        "runtimeSeconds": round(time.time() - t0, 1),
    }
    with open(os.path.join(DATA, "snapshot-summary.json"), "w") as f:
        json.dump(summary, f, indent=1)
    log("SUMMARY " + json.dumps({k: v for k, v in summary.items() if k not in ("skipped", "failures")}))


if __name__ == "__main__":
    main()
