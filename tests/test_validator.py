"""Tes validator perintah read-only. Jalankan: python -m unittest discover tests"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from mikrotik_mcp_server import validate_read_only_command as v  # noqa: E402

ALLOWED = [
    "/system resource print",
    "/ip firewall filter print",
    "/ip firewall filter print where chain=input",
    "/ip/firewall/nat/print",
    "/ip firewall filter print detail",
    "/export",
    "/ip firewall export",
    "/interface print stats",
    "/log print where topics~\"error\"",
    "/ping 8.8.8.8 count=3",
    "/user print",
]

DENIED = [
    "",
    "/ip firewall filter remove 0",
    "/ip firewall filter rem 0",
    "/ip firewall filter rem 0 print",
    "/ip address add address=1.1.1.1/24 interface=ether1",
    "/ip address print; /ip address remove 0",
    "/ip address print && reboot",
    "/ip address print | something",
    "/system reboot",
    "/system script run x",
    ":put [/ip address remove 0]",
    ":execute {/ip address remove 0}",
    "/ip service print; /system reset-configuration",
    "/export file=leak",
    "/export show-sensitive",
    "/log print follow",
    "/log print interval=1",
    "/ping 8.8.8.8",
    "/ping 8.8.8.8 count=1000",
    "/tool fetch url=http://x",
    "/ip address print\n/system reboot",
    "/ip address print $x",
    "/user add name=x group=full",
    "/system backup save name=x",
    "/ip firewall filter dis 0 print",
]


class TestValidator(unittest.TestCase):
    def test_allowed(self):
        for c in ALLOWED:
            with self.subTest(cmd=c):
                self.assertIsNone(v(c), v(c))

    def test_denied(self):
        for c in DENIED:
            with self.subTest(cmd=c):
                self.assertIsNotNone(v(c))


if __name__ == "__main__":
    unittest.main()
