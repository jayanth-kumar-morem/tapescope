import unittest

from tapescope import abi


class AbiTest(unittest.TestCase):
    def test_aggregate3_roundtrip_shape(self):
        data = abi.enc_aggregate3([("0x" + "11" * 20, True, b"\x01\x02"), ("0x" + "22" * 20, True, b"")])
        self.assertEqual(data[:4].hex(), abi.SEL_AGGREGATE3)
        self.assertEqual((len(data) - 4) % 32, 0)

    def test_dec_aggregate3(self):
        # build a return value: (bool,bytes)[] with [(true, 0xabcd), (false, empty)]
        t1 = abi.word(1) + abi.word(0x40) + abi.word(2) + abi.pad32(b"\xab\xcd")
        t2 = abi.word(0) + abi.word(0x40) + abi.word(0)
        body = abi.word(0x20) + abi.word(2) + abi.word(64) + abi.word(64 + len(t1)) + t1 + t2
        self.assertEqual(abi.dec_aggregate3(body), [(True, b"\xab\xcd"), (False, b"")])


if __name__ == "__main__":
    unittest.main()
