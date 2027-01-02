import json
from pathlib import Path
import shutil
import subprocess
import threading
import urllib.request

import pytest

import fake_proxmox
from meowcloud import proxmox

QUORATE = json.dumps([{"type": "cluster", "quorate": 1}])


@pytest.fixture(scope="module")
def certificates(tmp_path_factory):
    directory = tmp_path_factory.mktemp("certificates")
    script = Path(__file__).with_name("certificates.sh").as_posix()
    subprocess.run([shutil.which("bash"), script, directory.as_posix()], check=True)
    return directory


@pytest.fixture
def node(certificates, tmp_path, monkeypatch):
    requests = tmp_path / "requests"
    servers = []

    def serve(certificate):
        server = fake_proxmox.start(certificates / certificate, requests)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        monkeypatch.setattr(proxmox, "API_PORT", server.server_port)

    monkeypatch.setattr(urllib.request, "_opener", None)
    monkeypatch.setenv("SSL_CERT_FILE", str(certificates / "trusted-ca.pem"))
    monkeypatch.setenv("PROXMOX_HOST", "127.0.0.1")
    monkeypatch.setenv("TF_VAR_proxmox_api_token_id", "ci@pve!ci")
    monkeypatch.setenv("TF_VAR_proxmox_api_token_secret", "secret")
    monkeypatch.setattr(proxmox, "run_on_host", lambda *_, **__: QUORATE)
    serve.received = lambda: requests.read_text(encoding="utf-8").splitlines() if requests.exists() else []
    yield serve
    for server in servers:
        server.shutdown()
        server.server_close()


def test_node_with_a_certificate_of_the_cluster_is_used(node):
    node("right")
    proxmox.check_node("127.0.0.1")
    assert proxmox.api_get("/nodes") == []
    assert node.received() == ["GET / -", "GET /api2/json/nodes PVEAPIToken=ci@pve!ci=secret"]


@pytest.mark.parametrize("certificate", ["wrong-name", "wrong-authority"])
def test_token_is_never_sent_to_an_unproven_node(node, certificate):
    node(certificate)
    with pytest.raises(proxmox.ProxmoxError, match="(?i)certificate verify failed"):
        proxmox.check_node("127.0.0.1")
    with pytest.raises(OSError, match="(?i)certificate verify failed"):
        proxmox.api_get("/nodes")
    assert node.received() == []


def test_node_without_a_web_service_is_not_usable(node, monkeypatch):
    monkeypatch.setattr(proxmox, "API_PORT", 1)
    with pytest.raises(proxmox.ProxmoxError, match="port 1"):
        proxmox.check_node("127.0.0.1")
