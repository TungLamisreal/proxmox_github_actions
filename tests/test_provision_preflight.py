import copy
import json

import pytest

import provision_preflight as preflight
from meowcloud.config import load_cluster
from meowcloud.runner import CREDENTIALS

CONTAINER = "proxmox_virtual_environment_container"
MACHINE = "proxmox_virtual_environment_vm"


def guest(vmid, kind="lxc", node="node1", status="running", template=0):
    return {"vmid": vmid, "type": kind, "node": node, "status": status, "template": template}


@pytest.fixture
def lab(tmp_path, monkeypatch):
    cluster = copy.deepcopy(load_cluster())
    for name in cluster["ssh"]:
        key = tmp_path / name
        key.write_text("key")
        key.with_name(f"{name}.pub").write_text("public")
        cluster["ssh"][name] = str(key)
    vault = tmp_path / "vault"
    vault.write_text("password")
    state = tmp_path / "state"
    state.mkdir()
    monkeypatch.setattr(preflight, "load_cluster", lambda: cluster)
    monkeypatch.setattr(preflight, "VAULT_PASSWORD_FILE", vault)
    monkeypatch.setattr(preflight, "STATE_DIRECTORY", state)
    monkeypatch.setattr(preflight, "webhook_is_active", lambda: False)
    monkeypatch.setattr(preflight, "patroni_marker", lambda *_: "absent")
    for name in (*CREDENTIALS, "CLOUDFLARE_TUNNEL_TOKEN"):
        monkeypatch.setenv(name, "test")

    templates = cluster["templates"]
    archives = [{"volid": f"{templates['storage']}:vztmpl/{name}", "size": 1} for name in templates["archives"].values()]
    responses = {
        "/nodes": [{"node": name, "status": "online"} for name in cluster["nodes"]],
        "/cluster/resources?type=vm": [guest(9100, node="node2", template=1)] + [
            guest(vmid, "qemu", node, template=1) for node, vmid in templates["database"].items()],
        "/nodes/node1/storage/shared-fs/content?content=vztmpl": archives,
        "/nodes/node2/lxc/9100/config": {
            "template": 1, "description": "meowcloud-docker-clean-v2\n", "rootfs": "general_pool:base-9100-disk-0"},
    }
    monkeypatch.setattr(preflight, "api_get", responses.__getitem__)

    class Lab:
        guests = responses["/cluster/resources?type=vm"]
        api = responses

        def run(self):
            output = tmp_path / "output"
            monkeypatch.setattr("sys.argv", ["provision_preflight.py", "--github-output", str(output)])
            preflight.main()
            return output.read_text().splitlines()

        def problems(self, capsys):
            with pytest.raises(SystemExit) as error:
                self.run()
            assert error.value.code == 1
            assert not (tmp_path / "output").exists()
            return capsys.readouterr().out

        def record(self, name, *resources):
            document = {"resources": [
                {"mode": "managed", "type": kind, "name": "machine", "instances": [
                    {"attributes": {"vm_id": vmid}, **({"status": "tainted"} if tainted else {})}]}
                for kind, vmid, tainted in resources]}
            (state / name).write_text(json.dumps(document))

    lab = Lab()
    lab.cluster, lab.vault, lab.state = cluster, vault, state
    return lab


def test_empty_cluster_returns_the_selected_template(lab):
    assert lab.run() == ["template_vmid=9100", "template_node=node2"]


def test_rerun_accepts_machines_recorded_in_the_state(lab):
    lab.guests += [guest(151), guest(271, "qemu")]
    lab.record("platform.tfstate", (MACHINE, 271, False))
    lab.record("app.tfstate", (CONTAINER, 151, False))
    assert lab.run() == ["template_vmid=9100", "template_node=node2"]


def test_active_webhook_is_refused(lab, monkeypatch, capsys):
    monkeypatch.setattr(preflight, "webhook_is_active", lambda: True)
    assert "webhook" in lab.problems(capsys)


@pytest.mark.parametrize("name", ["guest_key", "pve_key"])
def test_missing_ssh_key_is_named(lab, capsys, name):
    path = lab.cluster["ssh"][name]
    lab.cluster["ssh"][name] = path + "-missing"
    assert path + "-missing" in lab.problems(capsys)


def test_empty_vault_password_is_refused(lab, capsys):
    lab.vault.write_text("")
    assert str(lab.vault) in lab.problems(capsys)


def test_missing_api_credentials_stop_before_any_request(lab, monkeypatch, capsys):
    monkeypatch.setenv("TF_VAR_proxmox_api_token_secret", "")
    monkeypatch.setattr(preflight, "api_get", lambda path: pytest.fail(path))
    assert "TF_VAR_proxmox_api_token_secret" in lab.problems(capsys)


@pytest.mark.parametrize("group", ["loadbalancer", "observer", "tunnel"])
def test_missing_or_empty_archive_is_named(lab, capsys, group):
    archives = lab.api["/nodes/node1/storage/shared-fs/content?content=vztmpl"]
    name = lab.cluster["templates"]["archives"][group]
    next(item for item in archives if item["volid"].endswith(name))["size"] = 0
    assert name in lab.problems(capsys)


def test_database_template_must_be_on_its_own_node(lab, capsys):
    next(item for item in lab.guests if item["vmid"] == 9002)["node"] = "node3"
    assert "9002" in lab.problems(capsys)


@pytest.mark.parametrize("field, value", [
    ("template", 0), ("description", "meowcloud-ssh-bootstrap-v1"), ("rootfs", "local:9100")])
def test_unusable_app_template_is_refused(lab, capsys, field, value):
    lab.api["/nodes/node2/lxc/9100/config"][field] = value
    assert "9100" in lab.problems(capsys)


def test_next_app_template_is_used_when_the_first_one_is_unusable(lab):
    lab.guests.append(guest(9101, node="node3", template=1))
    lab.api["/nodes/node3/lxc/9101/config"] = dict(lab.api["/nodes/node2/lxc/9100/config"])
    lab.api["/nodes/node2/lxc/9100/config"]["description"] = "unfinished"
    assert lab.run() == ["template_vmid=9101", "template_node=node3"]


@pytest.mark.parametrize("vmid", [154, 175])
def test_scaled_out_pool_must_be_scaled_in_first(lab, capsys, vmid):
    lab.guests.append(guest(vmid))
    lab.record("app.tfstate", (CONTAINER, vmid, False))
    output = lab.problems(capsys)
    assert str(vmid) in output and "04" in output


def test_machine_unknown_to_terraform_is_reported(lab, capsys):
    lab.guests.append(guest(142))
    output = lab.problems(capsys)
    assert "142" in output and "not in the Terraform state" in output


def test_half_created_machine_is_reported(lab, capsys):
    lab.guests.append(guest(142))
    lab.record("platform.tfstate", (CONTAINER, 142, True))
    output = lab.problems(capsys)
    assert "142" in output and "half-created" in output


def test_removed_half_created_machine_no_longer_blocks(lab):
    lab.record("platform.tfstate", (CONTAINER, 142, True))
    assert lab.run()


def test_damaged_state_is_refused(lab, capsys):
    (lab.state / "app.tfstate").write_text("{")
    assert "app.tfstate" in lab.problems(capsys)


@pytest.mark.parametrize("marker, reason", [("present", "Patroni"), ("unknown", "SSH")])
def test_existing_database_must_be_proved_unmanaged(lab, monkeypatch, capsys, marker, reason):
    lab.guests.append(guest(272, "qemu"))
    lab.record("platform.tfstate", (MACHINE, 272, False))
    monkeypatch.setattr(preflight, "patroni_marker", lambda *_: marker)
    output = lab.problems(capsys)
    assert "272" in output and reason in output


@pytest.mark.parametrize("code, output, expected", [
    (0, "present\n", "present"), (0, "absent\n", "absent"), (0, "", "unknown"), (255, "", "unknown"), (1, "absent\n", "unknown")])
def test_marker_is_unknown_unless_ssh_answers_clearly(monkeypatch, code, output, expected):
    result = preflight.subprocess.CompletedProcess([], code, output, "")
    monkeypatch.setattr(preflight.subprocess, "run", lambda *_, **__: result)
    assert preflight.patroni_marker("192.168.150.71", "key") == expected


@pytest.mark.parametrize("position", [0, 1, 2])
def test_every_node_must_be_online(lab, capsys, position):
    lab.api["/nodes"][position]["status"] = "offline"
    lab.api["/nodes/node2/storage/shared-fs/content?content=vztmpl"] = lab.api["/nodes/node1/storage/shared-fs/content?content=vztmpl"]
    assert f"node{position + 1} is offline" in lab.problems(capsys)


def test_missing_tunnel_token_stops_before_machines_are_created(lab, monkeypatch, capsys):
    monkeypatch.delenv("CLOUDFLARE_TUNNEL_TOKEN")
    assert "CLOUDFLARE_TUNNEL_TOKEN is not set" in lab.problems(capsys)


def test_every_problem_is_listed_at_once(lab, monkeypatch, capsys):
    monkeypatch.setattr(preflight, "webhook_is_active", lambda: True)
    lab.vault.write_text("")
    output = lab.problems(capsys)
    assert "webhook" in output and str(lab.vault) in output
