from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1] / "terraform"
PROXMOX = r'provider "registry\.terraform\.io/bpg/proxmox" \{\s+version\s+= "0\.119\.0"'


def test_autoscale_root_owns_only_the_two_pools():
    sources = [path.read_text(encoding="utf-8") for path in (ROOT / "app").glob("*.tf")]
    assert re.findall(r'^resource "', "\n".join(sources), re.M) == []
    assert re.findall(r'^module "(\w+)"', "\n".join(sources), re.M) == ["backend", "frontend"]


def test_each_root_has_its_own_state():
    paths = [re.search(r'path = "(.+tfstate)"', (ROOT / name / "main.tf").read_text())[1] for name in ("platform", "app")]
    assert paths == ["/opt/meowcloud-iac/state/platform.tfstate", "/opt/meowcloud-iac/state/app.tfstate"]


def test_provider_is_locked_for_the_linux_runner():
    for name in ("platform", "app"):
        lock = (ROOT / name / ".terraform.lock.hcl").read_text()
        assert re.search(PROXMOX, lock)
        assert lock.count('"h1:') >= 1
