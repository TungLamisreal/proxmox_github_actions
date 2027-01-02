import copy

import pytest

import build_templates
from meowcloud.config import load_cluster
from meowcloud.runner import CREDENTIALS

TEMPLATES = load_cluster()["templates"]
APP, DATABASE, SEED, BUILD = (TEMPLATES[name] for name in ("app", "database", "database_seed", "build_container"))
STORAGE = "/nodes/node1/storage/shared-fs/content?content=vztmpl"


def guest(vmid, kind="lxc", node="node1"):
    return {"vmid": vmid, "type": kind, "node": node, "name": f"guest-{vmid}"}


@pytest.fixture
def lab(tmp_path, monkeypatch):
    cluster = copy.deepcopy(load_cluster())
    for name in cluster["ssh"]:
        key = tmp_path / name
        key.write_text("key")
        key.with_name(f"{name}.pub").write_text("public")
        cluster["ssh"][name] = str(key)
    responses = {
        "/nodes": [{"node": name, "status": "online"} for name in cluster["nodes"]],
        "/cluster/ceph/status": {"health": {"status": "HEALTH_OK"}},
        "/cluster/resources?type=vm": [guest(SEED, "qemu"), guest(151, node="node2")],
        STORAGE: [{"volid": f"shared-fs:vztmpl/{TEMPLATES['debian']}", "size": 1}],
    }
    for name in CREDENTIALS:
        monkeypatch.setenv(name, "test")
    monkeypatch.setattr(build_templates, "load_cluster", lambda: cluster)
    monkeypatch.setattr(build_templates, "api_get", responses.__getitem__)
    monkeypatch.setattr(build_templates.shutil, "which", lambda name: f"/usr/bin/{name}")

    class Lab:
        api = responses
        guests = responses["/cluster/resources?type=vm"]

        def finish_build(self):
            self.guests += [guest(APP), guest(DATABASE, "qemu")]
            self.api[f"/nodes/node1/lxc/{APP}/config"] = {
                "template": 1, "description": TEMPLATES["app_marker"], "rootfs": f"general_pool:base-{APP}-disk-0"}
            self.api[f"/nodes/node1/qemu/{DATABASE}/config"] = {"template": 1}
            self.api[STORAGE] += [{"volid": f"shared-fs:vztmpl/{name}", "size": 1} for name in TEMPLATES["archives"].values()]

        def run(self, stage):
            monkeypatch.setattr("sys.argv", ["build_templates.py", stage])
            build_templates.main()

        def problems(self, stage, capsys):
            with pytest.raises(SystemExit) as error:
                self.run(stage)
            assert error.value.code == 1
            return capsys.readouterr().out

    lab = Lab()
    lab.cluster = cluster
    return lab


def test_build_can_start_beside_running_machines(lab):
    lab.run("check")


@pytest.mark.parametrize("vmid", [APP, DATABASE, BUILD])
def test_a_number_already_in_use_is_named_with_its_node(lab, capsys, vmid):
    lab.guests.append(guest(vmid, node="node3"))
    output = lab.problems("check", capsys)
    assert f"{vmid} (guest-{vmid}) already exists on node3" in output


def test_every_machine_in_the_way_is_listed_at_once(lab, capsys):
    lab.guests += [guest(APP), guest(DATABASE, "qemu", "node2"), guest(BUILD)]
    output = lab.problems("check", capsys)
    assert all(f"{vmid} (guest-{vmid})" in output for vmid in (APP, DATABASE, BUILD))


@pytest.mark.parametrize("stage", ["check", "verify"])
def test_missing_database_seed_is_refused(lab, capsys, stage):
    if stage == "verify":
        lab.finish_build()
    lab.guests[:] = [item for item in lab.guests if item["vmid"] != SEED]
    assert f"Database seed {SEED} is missing" in lab.problems(stage, capsys)


@pytest.mark.parametrize("size", [0, None])
def test_missing_or_empty_debian_archive_is_refused(lab, capsys, size):
    lab.api[STORAGE][:] = [] if size is None else [{"volid": f"shared-fs:vztmpl/{TEMPLATES['debian']}", "size": size}]
    assert TEMPLATES["debian"] in lab.problems("check", capsys)


@pytest.mark.parametrize("position", [0, 1, 2])
def test_every_node_must_be_online(lab, capsys, position):
    lab.api["/nodes"][position]["status"] = "offline"
    lab.api["/nodes/node2/storage/shared-fs/content?content=vztmpl"] = lab.api[STORAGE]
    assert f"node{position + 1} is offline" in lab.problems("check", capsys)


def test_unhealthy_ceph_is_refused(lab, capsys):
    lab.api["/cluster/ceph/status"]["health"]["status"] = "HEALTH_WARN"
    assert "HEALTH_WARN" in lab.problems("check", capsys)


def test_missing_packer_is_refused(lab, monkeypatch, capsys):
    monkeypatch.setattr(build_templates.shutil, "which", lambda name: None)
    assert "Packer is not installed" in lab.problems("check", capsys)


@pytest.mark.parametrize("name", ["guest_key", "pve_key"])
def test_missing_ssh_key_is_named(lab, capsys, name):
    lab.cluster["ssh"][name] += "-missing"
    assert lab.cluster["ssh"][name] in lab.problems("check", capsys)


@pytest.mark.parametrize("stage", ["check", "verify"])
def test_missing_credentials_stop_before_any_request(lab, monkeypatch, capsys, stage):
    monkeypatch.setenv("TF_VAR_proxmox_api_token_secret", "")
    monkeypatch.setattr(build_templates, "api_get", lambda path: pytest.fail(path))
    assert "TF_VAR_proxmox_api_token_secret" in lab.problems(stage, capsys)


def test_finished_build_is_accepted(lab):
    lab.finish_build()
    lab.run("verify")


@pytest.mark.parametrize("vmid", [APP, DATABASE])
def test_build_without_one_of_the_templates_is_refused(lab, capsys, vmid):
    lab.finish_build()
    lab.guests[:] = [item for item in lab.guests if item["vmid"] != vmid]
    assert f"template {vmid} is missing" in lab.problems("verify", capsys)


def test_template_with_another_marker_is_refused(lab, capsys):
    lab.finish_build()
    lab.api[f"/nodes/node1/lxc/{APP}/config"]["description"] = "someone else's container"
    assert f"App template {APP}" in lab.problems("verify", capsys)


@pytest.mark.parametrize("role", sorted(TEMPLATES["archives"]))
def test_build_without_one_of_the_archives_is_refused(lab, capsys, role):
    lab.finish_build()
    lab.api[STORAGE][:] = [item for item in lab.api[STORAGE] if not item["volid"].endswith(TEMPLATES["archives"][role])]
    assert TEMPLATES["archives"][role] in lab.problems("verify", capsys)


def test_leftover_build_container_is_reported_after_the_build(lab, capsys):
    lab.finish_build()
    lab.guests.append(guest(BUILD))
    assert str(BUILD) in lab.problems("verify", capsys)
