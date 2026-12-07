"""Minimal pure-Python ABI helpers (standard library only).

Selectors are hardcoded because keccak256 is not in the standard library.
"""

# TapeOut factory
SEL_CPU_COUNT = "a94da8a7"      # cpuCount()
SEL_CPU_AT = "4bc7cbbd"         # cpuAt(uint256)
# TapeOut processor (ERC-721)
SEL_NEXT_ID = "61b8ce8c"        # nextId()
SEL_CIRCUIT_INFO = "084d60f1"   # circuitInfo(uint256)
SEL_NETLIST = "3fc4be56"        # netlist(uint256)
SEL_EVAL = "934d06ea"           # eval(uint256,bytes)
SEL_STEP = "e8281a1a"           # step(uint256,bytes,bytes)
SEL_OWNER_OF = "6352211e"       # ownerOf(uint256)
# Multicall3
SEL_AGGREGATE3 = "82ad56cb"     # aggregate3((address,bool,bytes)[])


def word(n: int) -> bytes:
    return int(n).to_bytes(32, "big")


def pad32(b: bytes) -> bytes:
    return b + b"\x00" * ((-len(b)) % 32)


def enc_uint_call(selector: str, n: int) -> bytes:
    return bytes.fromhex(selector) + word(n)


def dec_uint(data: bytes, i: int = 0) -> int:
    return int.from_bytes(data[32 * i:32 * i + 32], "big")


def dec_address(data: bytes, i: int = 0) -> str:
    return "0x" + data[32 * i + 12:32 * i + 32].hex()


def dec_bytes(data: bytes, head_index: int = 0) -> bytes:
    """Decode a dynamic `bytes` whose offset sits in head word `head_index`."""
    off = dec_uint(data, head_index)
    ln = int.from_bytes(data[off:off + 32], "big")
    return data[off + 32:off + 32 + ln]


def enc_aggregate3(calls) -> bytes:
    """calls: list of (target_address_hex, allow_failure, calldata_bytes)."""
    n = len(calls)
    tuples = []
    for target, allow, cd in calls:
        t = (word(int(target, 16)) + word(1 if allow else 0) + word(0x60)
             + word(len(cd)) + pad32(cd))
        tuples.append(t)
    heads, off = [], 32 * n
    for t in tuples:
        heads.append(word(off))
        off += len(t)
    body = word(0x20) + word(n) + b"".join(heads) + b"".join(tuples)
    return bytes.fromhex(SEL_AGGREGATE3) + body


def dec_aggregate3(data: bytes):
    """Returns list of (success: bool, returnData: bytes)."""
    arr = dec_uint(data, 0)
    n = int.from_bytes(data[arr:arr + 32], "big")
    base = arr + 32
    out = []
    for k in range(n):
        toff = base + int.from_bytes(data[base + 32 * k:base + 32 * k + 32], "big")
        ok = int.from_bytes(data[toff:toff + 32], "big") != 0
        boff = toff + int.from_bytes(data[toff + 32:toff + 64], "big")
        ln = int.from_bytes(data[boff:boff + 32], "big")
        out.append((ok, data[boff + 32:boff + 32 + ln]))
    return out


def revert_reason(data: bytes) -> str:
    if data[:4] == bytes.fromhex("08c379a0") and len(data) >= 68:
        try:
            return dec_bytes(data[4:], 0).decode("utf-8", "replace")
        except Exception:
            pass
    return "0x" + data.hex()
