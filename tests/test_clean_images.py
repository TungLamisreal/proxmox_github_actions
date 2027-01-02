"""Offline invariants; these are NOT Proxmox or Ansible runtime tests."""
import os
import pathlib
import subprocess
import tempfile

import pytest
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]
ROLE_SCRIPT = ROOT / 'packer/scripts/40-image-role-gate.sh'

@pytest.mark.parametrize('role,required,forbidden',[
    ('base', {'openssh-server','prometheus-node-exporter'}, {'nginx','prometheus','keepalived','docker-ce'}),
    ('docker', {'openssh-server','prometheus-node-exporter','docker-ce','python3-docker'}, {'nginx','prometheus','keepalived'}),
    ('lb', {'openssh-server','prometheus-node-exporter','nginx','keepalived'}, {'prometheus','docker-ce'}),
    ('observer', {'openssh-server','prometheus-node-exporter','prometheus','prometheus-alertmanager','loki','alloy'}, {'nginx','keepalived','docker-ce'}),
    ('tunnel', {'openssh-server','prometheus-node-exporter','cloudflared'}, {'nginx','prometheus','docker-ce'}),
    ('db', {'openssh-server','prometheus-node-exporter','docker-ce','qemu-guest-agent'}, {'nginx','prometheus','keepalived'}),
])
def test_role_gate(role, required, forbidden):
    # Replace system binaries to exercise package/service policy deterministically.
    with tempfile.TemporaryDirectory() as d:
        d = pathlib.Path(d)
        for name,source in {
            'dpkg-query': '''#!/bin/sh
pkg=""; for x do pkg="$x"; done
case ",$MOCK_PACKAGES," in *",$pkg,"*) printf 'ii '; exit 0;; esac
exit 1
''',
            'systemctl': '''#!/bin/sh
case "$1" in is-active|is-enabled) exit 1;; esac
exit 0
''',
            'docker': '#!/bin/sh\nexit 0\n',
        }.items():
            path=d/name;path.write_text(source);path.chmod(0o755)
        env={**os.environ,'PATH':f'{d}:{os.environ["PATH"]}', 'MOCK_PACKAGES':','.join(sorted(required))}
        assert subprocess.run(['bash',str(ROLE_SCRIPT),role],env=env,capture_output=True).returncode==0
        env['MOCK_PACKAGES']+=','+sorted(forbidden)[0]
        assert subprocess.run(['bash',str(ROLE_SCRIPT),role],env=env,capture_output=True).returncode!=0

@pytest.mark.parametrize('file',list(ROOT.glob('.github/workflows/*.yml'))+list(ROOT.glob('ansible/playbooks/**/*.yml'))+list(ROOT.glob('ansible/roles/**/*.yml')))
def test_yaml_syntax(file):
    assert yaml.safe_load(file.read_text()) is not None

@pytest.mark.parametrize('file',list(ROOT.glob('packer/scripts/*.sh')))
def test_bash_syntax(file):
    assert subprocess.run(['bash','-n',str(file)]).returncode==0

@pytest.mark.parametrize('file',list(ROOT.glob('.github/workflows/*.yml')))
def test_workflow_shell_syntax(file):
    data=yaml.safe_load(file.read_text())
    for job in data['jobs'].values():
        for step in job.get('steps',[]):
            if 'run' in step:
                assert subprocess.run(['bash','-n'],input=step['run'],text=True,capture_output=True).returncode==0

def test_main_legacy_service_contamination_removed():
    base=(ROOT/'packer/scripts/01-base-packages.sh').read_text()
    for package in ['nginx','keepalived','prometheus-alertmanager','docker-ce']:
        assert package not in base

def test_observer_image_trusts_the_same_package_source_as_the_playbook():
    script=(ROOT/'packer/scripts/21-observer-packages.sh').read_text()
    tasks=yaml.safe_load((ROOT/'ansible/playbooks/deploy/security.yml').read_text())
    tasks=[task for play in tasks for task in play['tasks']]
    source=next(task['ansible.builtin.copy'] for task in tasks if str(task.get('ansible.builtin.copy',{}).get('dest','')).startswith('/etc/apt/sources.list.d/'))
    key=next(task['ansible.builtin.get_url'] for task in tasks if 'ansible.builtin.get_url' in task)
    fingerprint=next(task['ansible.builtin.assert']['that'][0].split("'")[1] for task in tasks if 'Unknown Grafana' in str(task))
    for value in (source['dest'],source['content'].strip(),key['url'],key['dest'],fingerprint):
        assert value in script
