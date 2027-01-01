#!/usr/bin/env python3
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONTAINER = "proxmox_virtual_environment_container"


def terraform(root, *arguments):
    return subprocess.run(["terraform", *arguments], cwd=root, check=True, stdout=subprocess.PIPE, text=True).stdout


def plan(root):
    terraform(root, "plan", "-refresh=false", "-input=false", "-out=plan")
    return json.loads(terraform(root, "show", "-json", "plan"))


def running_containers(created):
    for container in created["planned_values"]["root_module"]["resources"]:
        if container["type"] == CONTAINER:
            instance = {"schema_version": container["schema_version"],
                        "attributes": {**container["values"], "id": str(container["values"]["vm_id"])}}
            if "index" in container:
                instance["index_key"] = container["index"]
            yield container["name"], instance


def write_state(root, created):
    instances = {}
    for name, instance in running_containers(created):
        instances.setdefault(name, []).append(instance)
    state = {"version": 4, "terraform_version": created["terraform_version"], "serial": 1, "outputs": {},
             "lineage": "00000000-0000-0000-0000-000000000001",
             "resources": [{"mode": "managed", "type": CONTAINER, "name": name, "instances": items,
                            "provider": 'provider["registry.terraform.io/bpg/proxmox"]'} for name, items in instances.items()]}
    (root / "terraform.tfstate").write_text(json.dumps(state))


def rename_archives(path):
    cluster = json.loads(path.read_text())
    archives = cluster["templates"]["archives"]
    cluster["templates"]["archives"] = {role: f"renamed-{name}" for role, name in archives.items()}
    path.write_text(json.dumps(cluster))


def replaced(root):
    return sorted(change["address"] for change in plan(root)["resource_changes"]
                  if change["type"] == CONTAINER and "delete" in change["change"]["actions"])


def main():
    with tempfile.TemporaryDirectory() as directory:
        copy = Path(directory)
        for name in ("config", "terraform"):
            shutil.copytree(ROOT / name, copy / name, ignore=shutil.ignore_patterns(".terraform"))
        root = copy / "terraform/platform"
        (root / "backend_override.tf").write_text('terraform {\n  backend "local" {}\n}\n')
        terraform(root, "init", "-input=false", "-lockfile=readonly")
        created = plan(root)
        write_state(root, created)
        containers = [name for name, _ in running_containers(created)]
        rename_archives(copy / "config/cluster.json")
        unexpected = replaced(root)
        print(f"{len(containers)} containers, replaced after the archives were renamed: {unexpected}")

        for path in root.glob("*.tf"):
            path.write_text(re.sub(r"ignore_changes = .*", "ignore_changes = [node_name]", path.read_text()))
        control = replaced(root)
        print(f"Replaced when Terraform does not ignore the archive: {control}")
        if unexpected or len(control) != len(containers):
            raise SystemExit(1)


if __name__ == "__main__":
    main()
