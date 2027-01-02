from pathlib import Path
import shutil
import subprocess
import threading
import urllib.request

import pytest

import fake_proxmox
from meowcloud import proxmox

TOKEN = "PVEAPIToken=ci@pve!ci=secret"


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

    def serve(certificate="right"):
        serve.answers = {"/cluster/status": (200, "OK", {"data": fake_proxmox.QUORATE})}
        server = fake_proxmox.start(certificates / certificate, requests, serve.answers)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        monkeypatch.setattr(proxmox, "API_PORT", server.server_port)

    monkeypatch.setattr(urllib.request, "_opener", None)
    monkeypatch.setenv("SSL_CERT_FILE", str(certificates / "trusted-ca.pem"))
    monkeypatch.setenv("PROXMOX_HOST", "127.0.0.1")
    monkeypatch.setenv("TF_VAR_proxmox_api_token_id", "ci@pve!ci")
    monkeypatch.setenv("TF_VAR_proxmox_api_token_secret", "secret")
    serve.received = lambda: requests.read_text(encoding="utf-8").splitlines() if requests.exists() else []
    yield serve
    for server in servers:
        server.shutdown()
        server.server_close()


def test_node_with_a_certificate_of_the_cluster_is_used(node):
    node()
    proxmox.check_node("127.0.0.1")
    assert node.received() == [f"GET /api2/json/cluster/status {TOKEN}"]


@pytest.mark.parametrize("certificate", ["wrong-name", "wrong-authority"])
def test_token_is_never_sent_to_an_unproven_node(node, certificate):
    node(certificate)
    for request in (lambda: proxmox.check_node("127.0.0.1"), lambda: proxmox.api_get("/nodes")):
        with pytest.raises(proxmox.ProxmoxError, match="(?i)certificate verify failed"):
            request()
    assert node.received() == []


def test_node_without_a_web_service_is_not_usable(node, monkeypatch):
    monkeypatch.setattr(proxmox, "API_PORT", 1)
    with pytest.raises(proxmox.ProxmoxError, match="GET /cluster/status failed"):
        proxmox.check_node("127.0.0.1")


@pytest.mark.parametrize("data", [
    [], None, [{"type": "cluster", "quorate": 0}], [{"type": "node", "quorate": 1}]])
def test_node_without_confirmed_quorum_is_not_usable(node, data):
    node()
    node.answers["/cluster/status"] = (200, "OK", {"data": data})
    with pytest.raises(proxmox.ProxmoxError, match="quorum"):
        proxmox.check_node("127.0.0.1")


def test_requests_need_a_selected_node(node, monkeypatch):
    node()
    monkeypatch.delenv("PROXMOX_HOST")
    with pytest.raises(proxmox.ProxmoxError, match="select_proxmox_node.py"):
        proxmox.api_get("/nodes")
    assert node.received() == []


def test_changes_carry_their_values_where_proxmox_expects_them(node):
    node()
    for path in ("/rules", "/rules/one?purge=1"):
        node.answers[path] = (200, "OK", {"data": "UPID"})
    assert proxmox.api_request("POST", "/rules", {"rule": "one", "resources": "ct:1,ct:2"}) == "UPID"
    assert proxmox.api_request("DELETE", "/rules/one", {"purge": 1}) == "UPID"
    assert node.received() == [
        f"POST /api2/json/rules {TOKEN} rule=one&resources=ct%3A1%2Cct%3A2",
        f"DELETE /api2/json/rules/one?purge=1 {TOKEN}"]


@pytest.mark.parametrize("answer, reasons", [
    ((403, "Permission check failed (/, Sys.Console)", {"data": None}), ["403", "Permission check failed (/, Sys.Console)"]),
    ((400, "Parameter verification failed.", {"errors": {"sid": "invalid format"}}), ["400", "sid", "invalid format"]),
    ((200, "OK", "not an answer"), ["unexpected answer"]),
])
def test_refused_change_names_the_reason_and_never_the_token(node, answer, reasons):
    node()
    node.answers["/rules"] = answer
    with pytest.raises(proxmox.ProxmoxError) as error:
        proxmox.api_request("POST", "/rules", {"rule": "one"})
    message = str(error.value)
    assert message.startswith("POST /rules failed")
    assert all(reason in message for reason in reasons)
    assert "secret" not in message
