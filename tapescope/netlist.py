"""TAP-02 netlist decoder and a one-beat evaluator for LATCH-free, REF-free circuits.

Spec: ref/TAP-02.md. Records: NAND 0x00 a:u24 b:u24 | LATCH 0x01 d:u24 |
REF 0x02 cpu:20 id:u64 nIns:u8 nOuts:u8 ins:u24*nIns. Signals: 0 = const 0, 1 = const 1,
2..2+nIn-1 = inputs, then element outputs in record order. Outputs = last nOut signals.
"""
NAND, LATCH, REF = 0, 1, 2


class IllFormed(ValueError):
    pass


def decode(data: bytes):
    """Returns list of elements: ("N", a, b) | ("L", d) | ("R", cpu_hex, id, ins_tuple, nOuts)."""
    p, n, els = 0, len(data), []
    while p < n:
        op = data[p]
        if op == NAND:
            if p + 7 > n:
                raise IllFormed(f"truncated record at byte {p}")
            els.append(("N", int.from_bytes(data[p + 1:p + 4], "big"), int.from_bytes(data[p + 4:p + 7], "big")))
            p += 7
        elif op == LATCH:
            if p + 4 > n:
                raise IllFormed(f"truncated record at byte {p}")
            els.append(("L", int.from_bytes(data[p + 1:p + 4], "big")))
            p += 4
        elif op == REF:
            if p + 31 > n:
                raise IllFormed(f"truncated record at byte {p}")
            cpu = "0x" + data[p + 1:p + 21].hex()
            cid = int.from_bytes(data[p + 21:p + 29], "big")
            nins, nouts = data[p + 29], data[p + 30]
            end = p + 31 + 3 * nins
            if end > n:
                raise IllFormed(f"truncated record at byte {p}")
            ins = tuple(int.from_bytes(data[q:q + 3], "big") for q in range(p + 31, end, 3))
            els.append(("R", cpu, cid, ins, nouts))
            p = end
        else:
            raise IllFormed(f"unknown opcode 0x{op:02x} at byte {p}")
    return els


def counts(els):
    c = {"nand": 0, "latch": 0, "ref": 0}
    for e in els:
        c[{"N": "nand", "L": "latch", "R": "ref"}[e[0]]] += 1
    return c


def ref_targets(els):
    return [(e[1], e[2]) for e in els if e[0] == "R"]


def check_combinational(els, n_in, n_out):
    """Well-formedness for LATCH-free, REF-free netlists (TAP-02 §3 rules 2-4)."""
    if n_out < 1:
        raise IllFormed("no outputs")
    s = 2 + n_in
    for k, e in enumerate(els):
        if e[0] != "N":
            raise IllFormed("not combinational")
        if e[1] >= s or e[2] >= s:
            raise IllFormed(f"NAND: future signal at element {k}")
        s += 1
    if 2 + n_in + n_out > s:
        raise IllFormed("too few signals for outputs")
    return s


def eval_masks(els, n_in, n_out, input_masks, full):
    """Bit-parallel beat: each signal is an int bitmask over vectors; `full` = all-ones mask."""
    check_combinational(els, n_in, n_out)
    sig = [0, full] + list(input_masks)
    app = sig.append
    for _, a, b in els:
        app(full ^ (sig[a] & sig[b]))
    return sig[-n_out:]


def pack(bits):
    out = bytearray((len(bits) + 7) // 8)
    for i, b in enumerate(bits):
        if b:
            out[i >> 3] |= 1 << (i & 7)
    return bytes(out)


def unpack(data: bytes, n: int):
    """Lenient read (TAP-02 §5): missing bytes read as 0, extra bits ignored."""
    return [(data[i >> 3] >> (i & 7)) & 1 if (i >> 3) < len(data) else 0 for i in range(n)]


def eval_once(els, n_in, n_out, inputs: bytes) -> bytes:
    """One beat on packed inputs; returns packed outputs (ceil(nOut/8) bytes)."""
    return pack(eval_masks(els, n_in, n_out, unpack(inputs, n_in), 1))


def input_patterns(n_in):
    """Masks over 2^n_in vectors: bit v of mask i = bit i of v."""
    nv = 1 << n_in
    pats = []
    for i in range(n_in):
        block = (1 << (1 << i)) - 1          # 2^i ones
        unit = block << (1 << i)             # zeros then ones, period 2^(i+1)
        period = 1 << (i + 1)
        m = 0
        for start in range(0, nv, period):
            m |= unit << start
        pats.append(m)
    return pats, (1 << nv) - 1


def truth_table(els, n_in, n_out):
    pats, full = input_patterns(n_in)
    return eval_masks(els, n_in, n_out, pats, full)
