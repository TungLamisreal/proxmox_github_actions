"""Regression contracts for the canonical pfSense LAN gateway."""
from pathlib import Path
import unittest

from meowcloud.config import load_cluster
from meowcloud.inventory import render

ROOT = Path(__file__).resolve().parents[1]
TERRAFORM = ROOT / "terraform"
PFSENSE_GATEWAY = "192.168.150.1"


class NetworkGatewayTests(unittest.TestCase):
    def test_ansible_inventory_preserves_the_gateway(self):
        self.assertIn(f"network_gateway={PFSENSE_GATEWAY}\n", render(load_cluster(), 3, 3))

    def test_generated_plan_artifacts_are_not_committed(self):
        self.assertFalse((TERRAFORM / "tfplan_scale_in").exists())
        self.assertFalse((TERRAFORM / "tfplan_scale_in.json").exists())


if __name__ == "__main__":
    unittest.main()
