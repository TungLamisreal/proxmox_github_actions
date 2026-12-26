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

    def test_tunnel_playbook_repairs_and_verifies_the_running_route(self):
        playbook = (ROOT / "ansible/playbooks/01-setup-tunnels.yml").read_text()
        self.assertIn("ip -4 route show default", playbook)
        self.assertIn("- replace", playbook)
        self.assertIn("ip -4 route get 1.1.1.1", playbook)
        self.assertIn(PFSENSE_GATEWAY, playbook)

    def test_provision_workflow_pins_and_checks_the_gateway(self):
        workflow = (ROOT / ".github/workflows/01-provision-infra.yml").read_text()
        self.assertIn(f'TF_VAR_network_gateway: "{PFSENSE_GATEWAY}"', workflow)
        self.assertIn('expected_gateway = "192.168.150.1"', workflow)
        self.assertIn("invalid_gateways", workflow)

    def test_generated_plan_artifacts_are_not_committed(self):
        self.assertFalse((TERRAFORM / "tfplan_scale_in").exists())
        self.assertFalse((TERRAFORM / "tfplan_scale_in.json").exists())


if __name__ == "__main__":
    unittest.main()
