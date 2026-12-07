import json
import os
import unittest

from tapescope import netlist as nl

VEC = os.path.join(os.path.dirname(__file__), "..", "ref", "TAPs", "assets", "tap-02", "vectors.json")


@unittest.skipUnless(os.path.exists(VEC), "TAP-02 vectors not present")
class Tap02Vectors(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(VEC) as f:
            cls.v = json.load(f)

    def test_valid_decode_counts(self):
        for c in self.v["valid"]:
            els = nl.decode(bytes.fromhex(c["netlist"][2:]))
            k = nl.counts(els)
            if c["name"] == "popcount8_3151":
                self.assertEqual(k, {"nand": 55, "latch": 0, "ref": 0})
            if c["name"] == "ref_with_state":
                self.assertEqual(k["ref"], 1)
                self.assertEqual(nl.ref_targets(els)[0][0], "0x" + "00" * 19 + "aa")

    def test_truth_tables(self):
        for c in self.v["valid"]:
            if "truthTable" not in c:
                continue
            els = nl.decode(bytes.fromhex(c["netlist"][2:]))
            for row in c["truthTable"]:
                got = nl.eval_once(els, c["nIn"], c["nOut"], bytes.fromhex(row["inputs"]))
                self.assertEqual(got.hex(), row["outputs"], (c["name"], row))

    def test_bitparallel_matches_single(self):
        c = next(x for x in self.v["valid"] if x["name"] == "popcount8_3151")
        els = nl.decode(bytes.fromhex(c["netlist"][2:]))
        outs = nl.truth_table(els, 8, 4)
        for v in range(256):
            bits = [(m >> v) & 1 for m in outs]
            self.assertEqual(bits, [int(b) for b in format(bin(v).count("1"), "04b")[::-1]])

    def test_packing_edge_cases(self):
        els = nl.decode(bytes.fromhex("00000002000003"))
        for case in self.v["packingEdgeCases"]["cases"]:
            self.assertEqual(nl.eval_once(els, 2, 1, bytes.fromhex(case["inputs"])).hex(), case["outputs"], case)

    def test_ill_formed(self):
        rejected = 0
        for c in self.v["illFormed"]:
            try:
                els = nl.decode(bytes.fromhex(c["netlist"][2:]))
                if all(e[0] == "N" for e in els):
                    nl.check_combinational(els, c["nIn"], c["nOut"])
                    continue  # should not reach for combinational ill-formed vectors
                continue      # REF/LATCH rules need the registry; out of scope here
            except nl.IllFormed:
                rejected += 1
        self.assertEqual(rejected, 6)  # the 2 REF vectors need the processor registry


if __name__ == "__main__":
    unittest.main()
