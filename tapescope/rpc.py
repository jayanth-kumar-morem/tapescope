"""JSON-RPC client for X Layer: retries, two-RPC fallback, every eth_call pinned to one block."""
import json
import time
import urllib.request

from . import abi

RPCS = ["https://rpc.xlayer.tech", "https://xlayerrpc.okx.com"]
MULTICALL3 = "0xcA11bde05977b3631167028862bE2a173976CA11"
CHAIN_ID = 196


class RpcError(Exception):
    pass


class Rpc:
    def __init__(self, urls=None, block=None, retries=6, timeout=60):
        self.urls = list(urls or RPCS)
        self.retries = retries
        self.timeout = timeout
        self.block = block  # int, set by pin()

    def request(self, method, params):
        last = None
        for attempt in range(self.retries):
            url = self.urls[attempt % len(self.urls)]
            body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
            req = urllib.request.Request(url, data=body, headers={
                "Content-Type": "application/json", "User-Agent": "tapescope/0.1"})
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    resp = json.load(r)
                if "error" in resp:
                    err = resp["error"]
                    # execution reverts are deterministic: do not retry
                    if "revert" in str(err.get("message", "")).lower():
                        raise RpcError(err)
                    last = RpcError(err)
                else:
                    return resp["result"]
            except RpcError:
                raise
            except Exception as e:  # network / HTTP / JSON errors
                last = e
            time.sleep(min(0.5 * 2 ** attempt, 8))
        raise RpcError(f"{method} failed after {self.retries} attempts: {last}")

    def pin(self, block=None, lag=5):
        """Pin all later eth_calls to one block (default: latest - lag)."""
        if block is None:
            block = int(self.request("eth_blockNumber", []), 16) - lag
        self.block = block
        b = self.request("eth_getBlockByNumber", [hex(block), False])
        return block, int(b["timestamp"], 16)

    def eth_call(self, to, data: bytes, block=None) -> bytes:
        """eth_call pinned to self.block (or an explicit historical block)."""
        blk = self.block if block is None else block
        assert blk is not None, "call pin() first"
        res = self.request("eth_call", [{"to": to, "data": "0x" + data.hex()}, hex(blk)])
        return bytes.fromhex(res[2:])

    def block_timestamp(self, block):
        return int(self.request("eth_getBlockByNumber", [hex(block), False])["timestamp"], 16)

    def multicall(self, calls):
        """calls: list of (target, calldata_bytes). allowFailure=true for all.
        Returns list of (ok, returnData). Splits the batch in half on RPC failure."""
        if not calls:
            return []
        try:
            data = abi.enc_aggregate3([(t, True, cd) for t, cd in calls])
            return abi.dec_aggregate3(self.eth_call(MULTICALL3, data))
        except RpcError:
            if len(calls) == 1:
                raise
            mid = len(calls) // 2
            return self.multicall(calls[:mid]) + self.multicall(calls[mid:])
