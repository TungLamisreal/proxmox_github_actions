# Kế hoạch thực hiện: làm lại MeowCloud

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Mục tiêu:** làm lại MeowCloud trên branch `rebuild`, lõi trước: mỗi luồng chạy được trên lab rồi mới thêm phần phụ hoặc sang luồng tiếp.

**Kiến trúc:** YAML chỉ điều phối. Logic nằm trong các lệnh Python ở `scripts/`, dùng chung package nhỏ `scripts/meowcloud/`. `config/cluster.json` là nguồn duy nhất của IP, VMID và số máy. Terraform có hai state: `platform` và `app`.

**Công nghệ:** GitHub Actions, Terraform 1.16.6 với `bpg/proxmox` 0.119.0, Ansible core 2.21.5, Python 3, pytest.

**Thiết kế:** [DESIGN.md](DESIGN.md)

## Ràng buộc chung

- Không viết comment giải thích trong code, để người hoặc agent sau không bám theo comment sai. Lý do ghi ở PLAN.md, DESIGN.md và commit message; ý nghĩa thể hiện qua tên hàm, tên biến và test. Chỉ giữ dòng tool cần đọc, như shebang và `# shellcheck disable=...`. Comment cũ được bỏ khi viết lại file đó.
- Ngôn ngữ: code, log, message của workflow, test, commit message và `README.md` dùng tiếng Anh. `DESIGN.md`, `PLAN.md` và tài liệu nội bộ dùng tiếng Việt. Log tiếng Việt cũ được đổi khi viết lại file đó.
- Không trigger workflow, không chạy `terraform apply/destroy`, không SSH hay gọi API vào cụm khi chưa được duyệt đúng lệnh đó.
- Không push hay merge vào `main`. Mỗi PR một mục đích, nhắm vào `rebuild`.
- Workflow được viết lại phải khai báo `permissions` tối thiểu, đọc cả token ID lẫn token secret của Proxmox từ GitHub secret, và truyền secret qua `env` thay vì chèn thẳng vào shell.
- Lệnh SSH tới Proxmox dùng `id_ed25519_pve`; tới máy ảo dùng `id_ed25519`.
- Không in secret. Không upload tfplan, state, inventory hay secret thành artifact.
- Giữ concurrency group `meowcloud-iac-state`.
- Phần an toàn làm cùng lúc với lõi, không để sau.
- Khi playbook thành role, file playbook cũ chỉ còn gọi role đó, để workflow chưa viết lại vẫn dùng được. Xóa file cũ khi không còn nơi gọi.
- Không tự rollback Terraform, PGDATA, etcd hay Patroni takeover.
- Không xóa hay nới lỏng test chỉ để pass. Mỗi assertion so chuỗi được thay phải có dòng "assertion cũ → test mới" trong PR.
- PR vừa refactor vừa sửa bug: commit refactor trước, sau đó mỗi bug một commit.
- Dừng chờ duyệt sau mỗi PR, rồi hỏi 2 câu phỏng vấn.

## Quy tắc đặt tên

Áp dụng cho code mới và file được viết lại. Không mở PR chỉ để đổi tên hàng loạt.

| Loại | Kiểu | Ví dụ |
|---|---|---|
| File workflow | Số luồng + kebab-case; giữ tên file `00`–`06` hiện có | `01-provision-infra.yml` |
| Tên hiển thị của workflow | `NN - Động từ + đối tượng` | `03 - Scale out application pool` |
| Job, step `id` của GitHub Actions | kebab-case; job là hành động hoặc tên khâu | `verify-clean`, `compensate` |
| Input, output | snake_case | `created_vmids` |
| Biến môi trường, secret, variable | UPPER_SNAKE_CASE | `PROXMOX_API_URL` |
| Playbook | kebab-case, bắt đầu bằng động từ, không đánh số; thứ tự nằm ở nơi gọi | `migrate-schema.yml` |
| Role Ansible | snake_case, danh từ | `loadbalancer`, `lxc_exporter` |
| Biến của role | snake_case, có tên role ở đầu | `backend_image` |
| Terraform resource, variable, output | snake_case, không lặp lại loại resource | `firewall_rules.backend`, không phải `backend_fw_rules` |
| Module Terraform | kebab-case | `app-pool` |
| Python: file, hàm, biến | snake_case; hàm bắt đầu bằng động từ, trừ hàm chỉ trả về một giá trị | `load_cluster()`, `vmid()` |
| Python: class, hằng số | PascalCase, UPPER_SNAKE_CASE | `StateError`, `DEFAULT_PATH` |
| Test | `test_` + kết quả mong đợi | `test_baseline_is_never_reduced` |

**Một thành phần, một tên:** `backend`, `frontend`, `loadbalancer`, `database`, `observer`, `tunnel`. Không dùng `be`, `fe`, `lb`, `db` cho tên mới. Dùng số ít, trừ group trong inventory Ansible (`backends`) vì playbook hiện có đang gọi như vậy.

- Không đưa số hiệu giai đoạn vào tên, như `db06_`, `db07_`. Tên phải nói được việc nó làm.
- Boolean đặt như câu hỏi có/không: `is_leader`, `has_backup`.
- Giá trị có đơn vị thì ghi đơn vị: `ram_reserve_mb`, `timeout_seconds`.
- **Không đổi tên thứ đang tồn tại ngoài repo** nếu chưa có kế hoạch riêng: hostname (`be-1`), tên máy trong inventory (`backend-01`, `lb-01`, `db-01`), secret trên GitHub, file trong `/opt/meowcloud-iac/state`.
- Đổi tên resource Terraform khi state đang có máy sẽ khiến máy bị xóa rồi tạo lại. Chỉ đổi trước mốc L1, khi cụm được dựng lại từ đầu; sau đó phải dùng block `moved`.

## Trường hợp dễ bị bỏ sót

| Đầu vào hoặc tình huống | Hành vi mong đợi | PR |
|---|---|---|
| File trạng thái bị cắt cụt hoặc không phải JSON | Từ chối, nêu tên file; không coi là pool rỗng | 2 |
| DB đang tồn tại nhưng không SSH được khi kiểm tra Patroni | Dừng trước apply; không coi là cụm mới | 6 |
| Deploy lỗi khi chưa có manifest bản trước | Báo không thể rollback; không báo thành công | 10 |
| Không gọi được Prometheus khi kiểm tra alert | Không đổi gì và báo lỗi; không hiểu nhầm là "không có alert" | 11, 12 |
| Scale cả FE và BE, một bên lỗi, hoặc run bị cancel sau apply | `compensate` xóa mọi máy do lần chạy này tạo, không đụng máy khác | 11 |

## Tiến độ

| Chặng | PR | Mục đích | Trạng thái |
|---|---|---|---|
| Nền | 0 | Thiết kế và kế hoạch | Xong |
| | 1 | CI chạy mọi kiểm tra | Xong (PR 52) |
| | 2 | `cluster.json` và package Python dùng chung | Xong (PR 53) |
| Dựng và xóa | 3 | Terraform: hai state, module `app-pool` | Xong (PR 54) |
| | 4 | Ansible: môi trường chung và role lõi | Xong (PR 55) |
| | 5 | Action `terraform-apply` và gate | Xong (PR 56) |
| | 6 | **Workflow 01, lõi** | Xong (PR 57) |
| | 7 | **Workflow 02** → lab L1 | Xong (PR 58) |
| | 8 | Workflow 01, phần phụ | Xong (PR 61) |
| Database | 9 | **Workflow 06** → lab L2 | Xong (PR 62, 63) |
| Ứng dụng | 10 | **Workflow 05** → lab L3 | Xong (PR 65) |
| Autoscale | 11 | **Workflow 03** | Xong, đã chạy thật |
| | 12 | **Workflow 04** → lab L4 | Xong (PR 73, 74), lab L4 đạt |
| | 13 | **Vòng lặp tự scale** thay webhook → lab L5 | Xong (PR 76), lab L5 đạt |
| Hoàn thiện | Lab | Đổi card mạng cả ba node sang `vmxnet3`, bỏ USB (không có code) | Xong, đã thử tải |
| | 14 | Keepalived theo dõi HAProxy | Xong (PR 78); thử trên cụm thật ở L6 |
| | 14b | Giữ sẵn kết nối: Nginx → backend → database, rồi đo lại CPU của LB | Đã đo trên cụm (PR 79, 80). Thêm máy dưới tải thật đã đạt (PR 81); bớt máy lộ lỗi `04` đợi nhầm kết nối database, đã sửa (PR 82) và chạy tay `04` xanh trên cụm. Còn vòng lặp tự gọi `04` với bản sửa |
| | 14c | SSH thẳng vào IP riêng của node, tách từ PR 16 | Xong, đã merge PR 83 |
| | 15 | **Workflow 00**: tạo bộ template mới cạnh bộ cũ | Xong (PR 84), `00`, `01`, `03`, `04` xanh trên lab |
| | 16 | Siết quyền truy cập Proxmox | Xong, đã merge PR 86; token mới thử ở L6 |
| | 16c | Bỏ SSH root vào Proxmox, chỉ dùng API | Xong, đã merge PR 87; gỡ key ở cuối L6 |
| | 16b | Kiểm tra SSH host key của máy khách → lab L6 | Đang làm trên branch `rebuild-guest-host-keys` |
| | 17 | Dọn dẹp và tài liệu | Chưa làm |

PR 1 và 2 đã chi tiết tới từng bước. PR 3–17 chốt phạm vi, interface và test; các bước được viết thêm vào đây và duyệt khi bắt đầu PR đó, vì chúng phụ thuộc kết quả các PR trước.

**Hoàn tác:** `git revert` trên `rebuild`. Nếu đã chạy trên lab, revert code không đưa hạ tầng về cũ; xử lý theo bảng lỗi trong DESIGN.md.

Từ PR 3 tới khi được viết lại, workflow 03–06 trên `rebuild` chưa chạy được với state mới. Muốn demo bản cũ thì dùng `main`, trước mốc L1.

---

### PR 1: CI chạy mọi kiểm tra

**Lý do:** test đang được liệt kê tay ở nhiều workflow, nên 5 file test không bao giờ chạy và file mới dễ bị quên.

**File**
- Tạo: `.github/workflows/ci.yml`, `requirements-dev.txt`, `ansible/requirements.yml`, `scripts/check_playbooks.sh`
- Xóa: `.github/workflows/00-validate-iac-pr.yml`, `.github/workflows/06-db-replication-ci.yml`
- Sửa: chỗ nào còn nhắc tới hai workflow đã xóa

**Tạo ra:** các job `unit`, `terraform`, `ansible`, `lint`, `patroni-image`, `summary`.

- [x] **Bước 1:** Tạo `requirements-dev.txt`, ghim phiên bản chính xác của `pytest`, `pyyaml`, `jinja2`, `actionlint-py`, `shellcheck-py` và `ansible-core==2.21.5`.
- [x] **Bước 2:** Tạo `ci.yml` chạy khi `pull_request`, không lọc path, `permissions: contents: read`, mọi job dùng `ubuntu-24.04`.
  - `unit`: `python -m pytest tests monitoring/grafana/journal -v`
  - `terraform`: `fmt -check`, `init -backend=false`, `validate` với Terraform 1.16.6
  - `ansible`: `--syntax-check` cho mọi playbook. Playbook cần mật khẩu Vault thì chỉ parse YAML và in tên ra log
  - `lint`: `actionlint` và `shellcheck`, chặn từ mức warning trở lên. `shellcheck` đã bao gồm việc kiểm tra cú pháp của `bash -n`
  - `patroni-image`: chuyển nguyên phần build image và kiểm tra Docker inspect từ `06-db-replication-ci.yml`
  - `summary`: `if: always()`, đỏ nếu có job nào ở trên không thành công
- [x] **Bước 3:** Chạy `git grep -n -e 00-validate-iac-pr -e 06-db-replication-ci`, sửa từng chỗ rồi xóa hai file cũ.
- [x] **Bước 4:** So `pytest --collect-only -q` với các hàm test trong source. Phải thấy đủ 5 file bị sót. Kết quả: 167/167 hàm, 24/24 file.
- [x] **Bước 5:** Khi được duyệt thì push và mở PR. Liệt kê lỗi lint có sẵn trong PR; chỉ bỏ qua một lỗi khi có lý do ghi ngay tại chỗ.
- [x] **Bước 6:** Chứng minh gate có tác dụng. Không cần tạo lỗi giả: ở run 51961763425, `lint` lỗi thật và `summary` đỏ theo, trong khi 4 job còn lại xanh.

**Ghi chú khi làm**
- Trên Windows: 200 pass, 32 fail. 27 lỗi do Python gọi `bash` của WSL đang hỏng, 5 lỗi do quyền file kiểu Linux. Trên Linux, job `unit` xanh ngay lần chạy đầu.
- Phiên bản collection trong `ansible/requirements.yml` là bản mới nhất ngày 2026-12-26, chỉ dùng cho CI. So với bản trên CT120 ở L1.
- Collection tải từ GitHub, vì ngày 2026-12-26 Galaxy lỗi 503 làm CI của PR 53 đỏ. `--no-deps` bỏ qua `community.library_inventory_filtering_v1`: gói này chỉ phục vụ inventory plugin, repo không dùng.
- `shell: bash` trên GitHub bật sẵn `pipefail`, nên `lệnh | grep -q` có thể báo lỗi dù kết quả đúng. Dùng `grep ... >/dev/null`.

**Xong khi:** CI xanh trên Linux, đủ file test được thu thập, và một job lỗi đã làm `summary` đỏ.

---

### PR 2: Một nguồn thông tin về cụm

**Lý do:** IP, VMID, số máy lặp ở Terraform, script, playbook và workflow. Inventory được sinh ở hai nơi.

**File**
- Tạo: `config/cluster.json`, `scripts/meowcloud/__init__.py`, `config.py`, `state.py`, `inventory.py`
- Sửa: `scripts/scale_in_node.py`, `select_best_node.py`, `set_app_release.py`, `demo_release.py`, `db_ha_vip.py`, `bootstrap_meowcrud.py`
- Test: `tests/test_cluster_config.py`, `tests/test_state_files.py`, `tests/test_inventory.py`, `tests/test_scale_in_node.py`, `tests/test_select_best_node.py`; `pytest.ini` để test import được `scripts/`

**Tạo ra**
- `config.vmid(cluster, group, index) -> int`, `config.address(cluster, group, index) -> str`
- `config.load_cluster(path: Path = DEFAULT_PATH) -> dict`; lỗi thì raise `ConfigError`
- `state.read_json(path: Path) -> dict`; lỗi thì raise `StateError` kèm tên file
- `state.write_json_atomic(path: Path, data: dict, mode: int = 0o600) -> None`
- `inventory.render(cluster: dict, backend_count: int, frontend_count: int) -> str`

**Giá trị trong `cluster.json`**

| Key | VMID đầu | IP đầu | Số lượng |
|---|---|---|---|
| `observer` | 121 | .21 | 1 |
| `tunnels` | 131 | .51 | 3 |
| `loadbalancers` | 141 | .61 | 2 |
| `backend` | 151 | .101 | baseline 3, max 5 |
| `frontend` | 171 | .171 | baseline 3, max 5 |
| `databases` | 271 | .71 | 2 |

Prefix mạng `192.168.150`, gateway `.1`, VIP `.100`, PVE API `.49`, node `node1`, `node2`, `node3`.

- [x] **Bước 1: Viết test trước**

```python
def test_overlapping_vmid_ranges_are_rejected(tmp_path):
    data = load_cluster()
    data["groups"]["backend"]["max"] = 21
    path = tmp_path / "cluster.json"
    path.write_text(json.dumps(data))
    with pytest.raises(ConfigError, match="171"):
        load_cluster(path)

def test_truncated_state_is_refused(tmp_path):
    path = tmp_path / "autoscale.tfvars.json"
    path.write_text('{"backend_count": 3')
    with pytest.raises(StateError, match="autoscale.tfvars.json"):
        read_json(path)

def test_failed_write_keeps_the_old_file(tmp_path, monkeypatch):
    path = tmp_path / "state.json"
    path.write_text('{"v": 1}')
    monkeypatch.setattr(os, "replace", Mock(side_effect=OSError("disk")))
    with pytest.raises(OSError):
        write_json_atomic(path, {"v": 2})
    assert json.loads(path.read_text()) == {"v": 1}
    assert list(tmp_path.iterdir()) == [path]

@pytest.mark.parametrize("backend,frontend", [(3, 3), (5, 4)])
def test_inventory_matches_the_previous_renderer(backend, frontend):
    new = render(load_cluster(), backend, frontend)
    assert parse(new) == parse(render_inventory(backend, frontend))
```

`parse` là helper trong test, trả về `{group: {host: vars}}` để bỏ qua khác biệt về khoảng trắng và comment.

- [x] **Bước 2:** Chạy `python -m pytest tests/test_cluster_config.py tests/test_state_files.py tests/test_inventory.py -v`. Mong đợi: lỗi import.
- [x] **Bước 3:** Viết 4 hàm. File tạm phải nằm cùng thư mục với file đích để `os.replace` là atomic.
- [x] **Bước 4:** Chạy lại test. Mong đợi: pass hết. Commit.
- [x] **Bước 5:** Lưu output của renderer cũ làm fixture, cho test so sánh dùng fixture đó. Chuyển `scale_in_node.py` sang `inventory.render`, xóa `render_inventory`, sửa `test_network_gateway.py` để kiểm tra nội dung sinh ra. Commit.
- [x] **Bước 6:** Thay đoạn ghi atomic ở 5 script còn lại, mỗi script một commit, chạy test của script đó mỗi lần.

**Ghi chú khi làm**
- Hành vi giữ nguyên, trừ hai điểm: file capacity được ghi atomic, và file hỏng thì báo lỗi ngắn thay cho traceback. Exit code vẫn là 1, không phải 3 (3 nghĩa là bỏ qua).
- Inventory mới khớp bản do `scale_in_node.py` cũ sinh (fixture) và bản trong `07-ansible-generator.tf` (so một lần khi làm PR).
- `db06_etcd_pki.py` vẫn tự ghi vì đó là certificate, không phải JSON.
- `cluster.json` chưa phải nguồn duy nhất: Terraform chuyển sang đọc nó ở PR 3, playbook ở PR 4, IP trong script và workflow còn lại khi viết lại từng luồng.
- Trần `max` mới được dùng để kiểm tra trùng VMID, IP; chưa chặn scale-out.

**Xong khi:** inventory mới bằng bản cũ với cùng đầu vào, và không script nào còn tự ghi file JSON atomic riêng.

---

### PR 3: Terraform hai state

**Lý do:** autoscale đang plan trên cả DB. Backend và frontend là hai file gần như giống hệt. Provider chưa được khóa và pool không có trần.
**File:** tạo `terraform/platform/`, `terraform/app/`, `terraform/modules/app-pool/`, `scripts/render_inventory.py`, lock file `linux_amd64` cho mỗi root; xóa các file `.tf` cũ ở `terraform/`.
**Interface**
- Module `app-pool`: `name`, `hostname_prefix`, `machine_count`, `node_map`, `nodes`, và các object `network`, `pool` (lấy từ `cluster.json`), `template`. Trả về `machines` (VMID → IP).
- Root `app`: `backend_count`, `frontend_count`, `backend_node_map`, `frontend_node_map`, `template_vmid`, `template_node`. Trả về `machines`.
- State: `/opt/meowcloud-iac/state/platform.tfstate` và `app.tfstate`.
- `render_inventory.py --capacity FILE --output PATH`.

**Đổi hành vi:** số máy vượt `max` bị từ chối; Terraform không còn gọi `select_lxc_template.py`.
**Test:** `fmt`, `validate`; `terraform test` với provider giả lập cho 3 và 5 máy (đúng VMID, IP, gateway), 6 máy bị từ chối; root `app` không chứa resource nào của DB, LB, observer hay tunnel.

**Đặt tên:** đổi key trong `cluster.json` sang số ít (`tunnel`, `loadbalancer`, `database`) trước khi Terraform bắt đầu đọc file này.

**Ghi chú khi làm**
- So plan của code cũ và mới với cùng đầu vào (5 BE, 4 FE), endpoint giả: 68 tài nguyên, không khác thuộc tính nào. Tài nguyên còn lại của bản cũ là file inventory, giờ do `render_inventory.py` sinh.
- `terraform test` chạy trong CI với provider giả lập: 6 test cho `app`, 4 test cho `platform`.
- Cần Terraform 1.9 trở lên, vì giới hạn số máy được kiểm tra bằng validation tham chiếu biến khác. Kiểm tra phiên bản trên CT120 ở L1.
- CPU và RAM của hai pool nằm trong `cluster.json`; `select_best_node.py` không còn đọc RAM bằng regex từ file `.tf`.
- `pve_cluster_policy.py` và `destroy_db_rbd_recovery.py` đọc `platform.tfstate`, resource `database`.
- **Không chạy workflow `01`–`04` từ `rebuild` cho tới khi từng cái được viết lại** (PR 6, 7, 11, 12): chúng vẫn trỏ vào thư mục `terraform/` cũ. `main` không bị ảnh hưởng.

| Assertion cũ | Test mới |
|---|---|
| Mọi máy dùng `var.network_gateway`, gateway là `.1` | `every_guest_routes_through_the_gateway`, `fifth_machine_keeps_the_previous_configuration` |
| Biến `network_gateway` không cho đổi giá trị | Bỏ biến; gateway chỉ có trong `cluster.json`, inventory được kiểm tra ở `test_network_gateway.py` |
| DB nhận public key đã `trimspace` | `databases_keep_their_disks_and_ssh_key` |
| Provider ghim `= 0.119.0` | `test_provider_is_locked_for_the_linux_runner` |
| BE và FE có 1024 MiB RAM trong `.tf` | `test_backend_frontend_lxc_ram_remains_1024_mib` đọc `cluster.json`; module test kiểm tra giá trị vào plan |

### PR 4: Ansible: môi trường chung và role lõi

**Lý do:** đường dẫn venv lặp trên 41 dòng; cùng một cách cài được 01, 03, 04, 05 gọi.
**File:** tạo `.github/actions/ansible-env/action.yml`, role `database`, `backend`, `frontend`, `loadbalancer`, playbook `deploy/platform.yml` và `deploy/app.yml`; playbook `02`–`05` cũ chỉ còn gọi role.
**Tạo ra:** action đặt `HOME`, `ANSIBLE_CONFIG`, `LANG`, `LC_ALL` qua `GITHUB_ENV` và venv qua `GITHUB_PATH`. `deploy/platform.yml` chạy `database`; `deploy/app.yml` chạy `backend`, `frontend`, rồi `loadbalancer`.
**Giữ nguyên:** nội dung task. Đây là chuyển chỗ, chưa sửa hành vi.
**Test:** `--syntax-check` mọi playbook; danh sách task trước và sau khi chuyển phải giống nhau (`--list-tasks`); template Nginx render đúng với 3 và 5 máy.

**Ghi chú khi làm**
- So từng task của bốn playbook cũ với role mới (sau khi đổi tên biến và bỏ comment): 45 task và handler giống hệt. Cấu hình Keepalived và Nginx của frontend chuyển từ nội dung nhúng sang file template.
- File Nginx sinh ra mất các dòng comment, nên lần chạy đầu trên máy cũ sẽ reload Nginx một lần. Cấu hình không đổi.
- Biến của role bắt đầu bằng tên role. Biến truyền bằng `-e` đổi tên: `backend_image`, `frontend_image`, `backend_version`, `frontend_version`, `rolling_batch_size`. Các workflow `01`, `05`, `06` đã sửa theo, vì Ansible bỏ qua im lặng tên biến sai.
- **Đổi hành vi nhỏ:** `05` dùng `ansible.cfg` trong checkout thay cho bản sao ở `/opt/meowcloud-iac`. Bản sao đó sẽ không thấy role mới.
- Hiện chỉ `05` dùng action `ansible-env`. `01`–`04` dùng khi được viết lại; `06` ở PR 9.
- Đoạn đăng nhập GHCR và pull image còn lặp ở role `backend` và `frontend`. Xem lại ở PR 10.

| Assertion cũ | Test mới |
|---|---|
| Playbook 05 có `takeover.lock` trước bước chạy PostgreSQL | `test_database_role_checks_patroni_ownership_before_any_change` |
| Playbook 05 chờ `SELECT 1`, 45 lần | `test_database_role_finishes_with_a_real_query` |
| Playbook 03 lấy `DB_HOST` từ cấu hình | `test_backend_container_receives_database_settings_only_after_bootstrap` |

### PR 5: Action `terraform-apply` và gate

**Lý do:** 01, 03, 04 đều plan, kiểm tra rồi apply, mỗi nơi viết một kiểu.
**File:** tạo `.github/actions/terraform-apply/action.yml`, `scripts/plan_gate.py`, `scripts/workflow_summary.py`; `plan_gate.py` thay `verify_tfplan.py` và đoạn Python trong `01:208-243`.
**Interface**
- Input của action: `root` (`platform` hoặc `app`), `policy`, `expected-vmids`, `var-file`. Output: `attempted`, `applied`, `created_vmids` (danh sách JSON).
- `plan_gate.py --plan-json FILE --policy no-delete|scale-out|scale-in [--expected-vmids 154,174] --created-file FILE`; exit 1 khi vi phạm, exit 2 khi gọi sai.
- `workflow_summary.py --required JOB... --results JSON`; exit 1 nếu có job bắt buộc khác `success`.

| Luật | Cho phép |
|---|---|
| `no-delete` | Tạo mới, cập nhật; cấm xóa và tạo lại máy. Dùng cho 01 |
| `scale-out` | Tạo đúng danh sách VMID; cấm xóa máy |
| `scale-in` | Xóa đúng danh sách VMID; cấm tạo máy. Dùng cho 04 và `compensate` |

**Test:** mỗi luật có ca hợp lệ và ca vi phạm (xóa DB, tạo lại máy, thừa VMID, thiếu VMID, gateway sai); apply lỗi thì `attempted=true`, `applied=false`; tfplan bị xóa ở mọi nhánh.

**Ghi chú khi làm**
- Logic plan, gate, apply nằm trong `scripts/terraform_apply.sh` để test được; action chỉ truyền input.
- `created_vmids` chỉ có giá trị khi apply xong. Apply lỗi giữa chừng thì in phần state đã đổi, giữ nguyên state, không tự xóa máy.
- Vùng VMID được scale lấy từ `cluster.json` (`baseline` đến `max`), thay danh sách viết cứng trong `verify_tfplan.py`.
- **Chặt hơn bản cũ:** luật scale cấm xóa hoặc tạo lại firewall của máy không nằm trong danh sách. Bản cũ chỉ kiểm tra máy.
- CI chạy action thật với một địa chỉ Proxmox không tồn tại, để kiểm tra nhánh bị chặn và nhánh apply lỗi.
- `verify_tfplan.py` còn được `03`, `04` cũ gọi. Xóa ở PR 12 khi cả hai đã viết lại.
- Chưa có workflow vận hành nào dùng action này; `01` dùng đầu tiên ở PR 6.

### PR 6: Workflow 01, lõi

**Lý do:** đây là khung cho mọi luồng khác. Bản cũ dồn mọi thứ vào một job và chỉ phát hiện Patroni sau khi đã apply.
**File:** viết lại `01-provision-infra.yml` theo bảng "Lõi của 01" trong DESIGN.md; tạo `scripts/provision_preflight.py`.
**Interface:** `provision_preflight.py` trả JSON `template_vmid`, `template_node`; exit 1 kèm việc cần làm. Dùng lại logic của `select_lxc_template.py`.
**Kiểm tra Patroni:** hỏi API Proxmox xem VMID 271, 272 có tồn tại không. Không có thì là cụm mới. Có thì phải SSH đọc được marker; không SSH được thì dừng.
**Số máy cố định:** bỏ các input `backend_count`, `frontend_count`, `db_count`, `tf_parallelism`. Số máy lấy từ `cluster.json`, parallelism bằng 1. Nếu capacity hoặc số máy thật của backend hay frontend lớn hơn baseline thì `preflight` dừng và yêu cầu chạy `04` trước, vì apply sẽ xóa máy đang chạy.
**Sau `verify`:** ghi capacity và release baseline.
**Tách SSH key:** thêm `pve_ssh_key_path` và `guest_ssh_key_path` vào `cluster.json`; `provision_preflight.py` dùng key Proxmox và dừng nếu key chưa có. Key cũ vẫn còn trên Proxmox cho các workflow chưa viết lại.
**Chưa có trong bản này:** observer, tunnel, thứ tự khởi động, HA rule, security monitoring. Máy observer và tunnel vẫn được tạo, chỉ chưa cài.
**Sửa bug:** `01:361` kiểm tra định danh nhưng `$(hostname)` chạy trên runner, nên mọi máy đều in tên CT120.
**Test:** thiếu từng loại template, pool backend hoặc frontend đang lớn hơn baseline, webhook đang bật, có marker Patroni, DB có nhưng không SSH được, job bắt buộc bị skip.
**Xong khi:** chạy trên lab, `/`, `/lb-status`, `/api/health` qua VIP trả lời đúng; chạy lại lần hai thì plan không có thay đổi.

**Ghi chú khi làm**
- `provision_preflight.py --github-output FILE` ghi `template_vmid`, `template_node`, và liệt kê mọi vấn đề trong một lần chạy. Kiểm tra template qua API Proxmox, không SSH vào host. Logic chọn template chuyển vào `scripts/meowcloud/proxmox.py`; `select_lxc_template.py` đã xóa, chỉ `01` cũ gọi nó.
- Kiểm tra máy tạo dở: máy có trên Proxmox nhưng không có trong state, hoặc bị đánh dấu `tainted`. Workflow nêu VMID và cách xử lý, không tự xóa.
- Kiểm tra vượt baseline dựa vào máy thật trên Proxmox, không dựa vào file capacity: `02` cũ để lại file này sau khi xóa cụm.
- **Bỏ lựa chọn `pinned`:** ứng dụng chỉ deploy được sau `06`, và sau `06` thì `01` bị chặn vì DB do Patroni quản lý. `01` luôn dùng bản baseline.
- **Không còn ghi SSH key và mật khẩu Vault từ GitHub secret ra đĩa.** Hai file phải có sẵn trên CT120; thiếu thì `preflight` dừng.
- **Không còn chép inventory sang `/opt/meowcloud-iac/ansible`.** Workflow `03`–`06` bản cũ cần file đó, nên chưa chạy được sau `01` mới. PR 9–12 tự sinh inventory.
- Kiểm tra định danh giờ chạy trên từng máy và làm đỏ workflow khi trùng `machine-id` hoặc sai IP. Bản cũ chỉ in ra.
- Đường dẫn SSH key và tên template chuyển vào `cluster.json`. So plan trước và sau: 32 và 28 tài nguyên, không khác biệt.

**Chuẩn bị trên CT120 trước L1**
1. Tạo key `/home/github-runner/.ssh/id_ed25519_pve` và cho phép nó trên ba Proxmox host, chỉ từ `192.168.150.20`.
2. Có sẵn `id_ed25519`, `id_ed25519.pub`, `.vault_pass` của user `github-runner`.
3. Terraform 1.9 trở lên; thư mục `/opt/meowcloud-iac/state` ghi được bởi `github-runner`.
4. Cụm cũ đã xóa bằng `02` từ `main`.

| Assertion cũ | Test mới |
|---|---|
| `01` ghim gateway và kiểm tra trong plan | `test_every_guest_must_use_the_cluster_gateway` |
| `01` sinh public key từ private key | `test_missing_ssh_key_is_named` (file phải có sẵn) |
| `01` chép inventory cho workflow khác | Bỏ, vì inventory được sinh lại ở từng workflow; `test_inventory_follows_the_recorded_capacity` |
| Marker template có trong `select_lxc_template.py` | `test_unusable_app_template_is_refused` |

### PR 7: Workflow 02

**Lý do:** cần xóa dựng lại nhiều lần để thử 01. Bản cũ không hỏi về backup và để lại state cũ.
**File:** viết lại `02-destroy-infra.yml`; sửa `destroy_db_rbd_recovery.py` để đọc `platform.tfstate` và dùng key Proxmox.
**Đổi hành vi:** xóa `app` trước, `platform` sau; thêm input `data_loss` với `backup-verified` và `discard-demo-data`. `backup-verified` kiểm tra có bản dump mới, không rỗng, nằm ngoài các máy sắp bị xóa. Chỉ xóa file capacity khi cả hai state đã trống.
**Test:** sai chuỗi xác nhận, thiếu dump, dump rỗng; xóa `app` lỗi thì không đụng `platform`, giữ file capacity.

**Ghi chú khi làm**
- `scripts/destroy_guard.py` kiểm tra chuỗi xác nhận, webhook, key Proxmox, backup và máy đang bị khóa. `scripts/clear_capacity.py` chỉ xóa file capacity khi cả hai state trống.
- Xóa cũng đi qua action `terraform-apply`, với policy mới `destroy`: chỉ cho xóa máy có trong `cluster.json`. CT120 và template không thể nằm trong plan được duyệt, nên bỏ bước kiểm tra template sau khi xóa; `preflight` của `01` vẫn kiểm tra template.
- **Backup** là file `*.sql` mới nhất trong `/opt/meowcloud-iac/backups` trên CT120, không quá 24 giờ, có dòng kết thúc của `pg_dumpall`. Workflow không tự tạo backup, và không thử restore: file đầy đủ chưa chứng minh restore được.
- Xóa `platform` lỗi: gỡ tham chiếu tới ổ đĩa DB không còn tồn tại rồi thử lại đúng một lần. Script gỡ báo lỗi nếu không chứng minh được nguyên nhân, nên lỗi khác vẫn làm đỏ workflow.
- Gỡ HA nằm trong job `platform`, vì HA chỉ gồm DB, LB và observer. `app` lỗi thì HA còn nguyên.
- Bỏ input `tf_parallelism`: luôn xóa từng tài nguyên một, chậm hơn mức 2 trước đây.
- Kết nối SSH tới Proxmox host dùng chung `run_on_host` với key `id_ed25519_pve`; bỏ hai bản `remote()` trùng nhau.
- Thử với Terraform thật và state giả có 4 backend: plan xóa đủ 28 và 32 tài nguyên, kể cả máy ngoài baseline.

| Assertion cũ | Test mới |
|---|---|
| Có đúng hai lệnh `terraform destroy`, có `repair-missing-references` | `test_ignored_platform_failure_always_leads_to_a_checked_repair_and_one_retry` |
| Có `verify-clean` | `test_capacity_is_cleared_only_after_the_cluster_is_clean` |
| `tf_parallelism` mặc định 2 | Bỏ cùng input |

### Chuẩn bị cho L1

**Lý do:** khảo sát CT120 và Proxmox ngày 2026-12-27 thấy ba điểm cần sửa trước khi dựng lại.

| Phát hiện | Thay đổi |
|---|---|
| Các máy ảo của ba node dùng chung một SSD vật lý; nhiều máy cùng bật sẽ làm nghẽn ổ | `start_on_boot`, `on_boot` = false. Mở lab thì tự bật máy |
| Ansible cài tối đa 10 máy cùng lúc | Job `configure` của `01` đặt `ANSIBLE_FORKS=2`, thời hạn 60 phút. Không sửa `ansible.cfg`, vì playbook etcd có thể cần nhiều máy chạy cùng lúc |
| CT120 dùng Terraform 1.16.6, CI dùng 1.9.8 | CI dùng 1.16.6 |

**Đã kiểm tra trên cụm, chỉ đọc:** đủ template, Ceph khỏe, không máy nào bị khóa. Code chọn template của `preflight` chạy đúng với dữ liệu thật.
**HA cụm cũ:** dịch vụ đang ở trạng thái `ignored` do cố ý đặt. `remove-ha` từ chối trạng thái này, nên phải gỡ tay trước khi chạy `02` từ `main`.

### Sửa lỗi workflow 02 tìm thấy ở L1

**Lỗi:** run 52012440217 dừng ở job `app`, chưa xóa máy nào. `02` truyền `template_vmid = 0` làm giá trị giữ chỗ, provider chỉ nhận từ 100.
**Vì sao test trước không thấy:** khi state còn tài nguyên, `plan -destroy` chạy một plan thường trước để đọc lại hạ tầng, và lúc đó mới kiểm tra giá trị này. Lần thử offline ở PR 7 không đi qua bước đó.
**Sửa:** giá trị giữ chỗ đổi thành 100. Không máy nào được tạo từ số này, vì gate `destroy` từ chối mọi lệnh tạo.
**Test:** CI lấy đúng biến của `02` và chạy `plan -destroy` với state không rỗng. Giá trị cũ làm bước này lỗi.

### Kết quả lab L1 (2026-12-27)

| Lượt chạy | Kết quả | Bằng chứng |
|---|---|---|
| `01` lần 1, run 52010067292 | Đạt, khoảng 10 phút | 14 máy đúng node; 9 lần gọi API chia đều cho 3 backend; VIP ở `lb-master` |
| `01` lần 2, run 52011712945 | Đạt, 3 phút 20 giây | Proxmox không có tác vụ máy nào sau lần 1; giờ khởi động máy và container không đổi |
| `02`, run 52012440217 | Lỗi, chưa xóa gì | Xem mục trên |
| `02`, run 52014445025 | Đạt, khoảng 4 phút | Không sót máy hay ổ đĩa, hai state trống, file capacity đã xóa |

**Chưa thử thật:** nhánh sửa tham chiếu RBD của `02`.

### PR 8: Workflow 01, phần phụ

**Lý do:** thêm sau khi lõi đã chạy ở L1. Observer phải xong trước autoscale.

```
configure: DB → app, LB → exporter, observer → tunnel
verify:    VIP → định danh, dịch vụ từng máy → ghi capacity
             ├→ high-availability        bắt buộc
             └→ security-monitoring      tùy chọn, lỗi thì chỉ cảnh báo
```

| Phần | Thay đổi | Đổi hành vi |
|---|---|---|
| Role `tunnel` | Thay `01-setup-tunnels.yml` | Token nằm trong file chỉ root đọc được; đổi token thì có hiệu lực ở lần chạy sau; chỉ xong khi Cloudflare nhận kết nối; route sai thì dừng, không tự sửa |
| Role `observer`, `lxc_exporter` | Thay `06`, `08` | Số vCPU và ngưỡng 3 máy lấy từ `cluster.json`. Cấu hình sinh ra giống hệt bản cũ với 3 và 5 máy |
| `ha_policy.py` | Thay `pve_cluster_policy.py` | Dịch vụ mới ở trạng thái `ignored`; không ghi đè trạng thái bạn đã chọn; `02` gỡ được mọi trạng thái |
| `preflight` | Thêm kiểm tra | Thiếu một node hoặc thiếu token tunnel thì dừng trước khi tạo máy |

**HA và SSD:** ở trạng thái `ignored`, HA không tự chuyển máy khi node chết. Đây là chủ ý, để máy không cùng bật lên trên một SSD. Muốn demo failover thì đổi từng dịch vụ sang `started` trên giao diện Proxmox.

**Bỏ, kèm lý do**
- Thứ tự khởi động và độ trễ theo node: mọi máy đã tắt tự khởi động. Độ trễ 30/30/90 vẫn còn trên ba node.
- Dọn rule node-affinity đời cũ: cụm không còn rule nào.
- Chuyển log firewall từ node trong `01`: cả ba node đang có cấu hình giống hệt file trong repo, và `02` không xóa. Node cài lại thì chạy `deploy/security.yml -e security_install_pve_forwarders=true`.
- `site.yml`: không workflow hay script nào gọi.

| Assertion cũ | Test mới |
|---|---|
| Chuỗi cấu hình alert trong `test_alert_batching` | `test_observer_role`: đọc cấu hình đã sinh ra |
| Chuỗi sửa route trong `test_network_gateway` | Thử route đúng, sai và gần giống |
| `grep` playbook observer trong `grafana-ci` | Kiểm tra etcd trước và sau Grafana; địa chỉ Grafana được gọi thật từ CT120 |
| 21 test của `pve_cluster_policy` | `test_ha_policy`: Proxmox giả, gồm chạy lại, dở dang, rule lạ, node chết, thay đổi không được lưu |
| Template kế tiếp được dùng khi node đầu offline | Thiếu node thì dừng; template kế tiếp được dùng khi template đầu hỏng |

**Kết quả trên máy thật:** 01 chạy lần đầu khoảng 17 phút (run 52018788170), lần hai 5 phút 31 giây (run 52021291253) và không khởi động lại dịch vụ hay container nào. Domain công khai và VIP trả 200, 3 tunnel đều nối, mọi target Prometheus đều up, HA có 5 dịch vụ `ignored`.

**Đã kiểm chứng sau:** 02 gỡ đăng ký HA mới trên máy thật (run 52139016225).

**Chưa kiểm chứng:** log của node Proxmox vào Loki (chưa có gói tin nào bị ghi log).
**Test chập chờn cần xử lý:** bước kiểm tra dashboard bằng browser trong `grafana-ci` lúc đỏ lúc xanh. Run 43712605063 (tháng 11) và 51962090446 đỏ; run 51961763357 xanh dù code dashboard không đổi. Log của lần đỏ báo `frontend-05 outside 820px viewport`. Nghi vấn, chưa đo: Grafana xếp chồng các bảng khi vùng nội dung hẹp hơn 768px, và cửa sổ 820px trừ thanh bên thì sát ngưỡng đó. Bước tiếp: in chiều rộng thật và vị trí hai bảng, chụp màn hình khi lỗi, rồi mới sửa.

**Sửa sau, PR riêng:** `node_exporter` được đọc mỗi 15 giây thay vì 5 giây. Đo ngày 2026-12-27: mỗi lần đọc trả khoảng 170 KB và tốn khoảng 1,4% một nhân trên máy app, trong khi không rule hay dashboard nào dùng nó. `lxc_exporter` giữ 5 giây vì rule scale và Grafana dùng nó.

### PR 9: Workflow 06, dựng cụm database

**Lý do:** 05, 03 và 04 đều cần cụm DB. Bản cũ có 21 job vì phải biến hai PostgreSQL độc lập đang có dữ liệu thành cụm Patroni. Bản mới để Patroni tự tạo dữ liệu từ đầu, nên không còn các bước chuyển đổi đó.

```
01:  tạo máy, web, giám sát            máy DB có sẵn nhưng ổ dữ liệu trống
06:  preflight → etcd → patroni → proxy → application-database → verify → summary
                    db-01 trước: tạo DB        └─ job nào lỗi ─→ diagnose (chỉ đọc)
                    db-02 sau: chép từ db-01
```

| Chế độ | Làm gì |
|---|---|
| `deploy` | Dựng cụm; chạy lại được |
| `health` (mặc định) | Chỉ kiểm tra |
| `diagnose` | Chỉ đọc trạng thái và log, có che mật khẩu |

| Thay đổi | Đổi hành vi |
|---|---|
| Role `etcd`, `patroni`, `database_proxy`, một playbook `deploy/database.yml` | Địa chỉ lấy từ inventory; không còn takeover, seeding, resume, gateway-repair, adopt-vip |
| `patroni/tasks/storage.yml` | Ổ có PostgreSQL mà không do Patroni bản mới tạo thì dừng, không ghi đè |
| `app_database.py` thay `bootstrap_meowcrud.py` và `db_ha_vip.py` | Tìm primary hiện tại thay vì luôn dùng db-01 |
| `checks/database.yml` thay playbook `16`, `20`, `26`; 03 và 04 dùng chung | Hỏi PostgreSQL thật qua VIP. HAProxy vẫn nhận kết nối TCP khi không có DB nào sống, nên chỉ thử cổng là chưa đủ |
| 01 | Bỏ cài PostgreSQL và tạo DB cho app; chạy lại được sau 06 |

**Mất đi:** không chuyển được một PostgreSQL độc lập có sẵn thành cụm. Cụm do `06` cũ hoặc `01` cũ tạo cũng bị từ chối: chạy 02 → 01 → 06.

**Xóa, kèm bằng chứng:** `git grep` ngoài `docs/` cho thấy playbook `05`, `09-backup`, `10`–`26`, `ansible/tasks`, `ansible/templates`, `scripts/db06_*`, `scripts/db07_*` chỉ còn được test cũ hoặc chính nhóm đó gọi. Nhãn `db_role` trong inventory không nơi nào đọc.

| Assertion cũ | Test mới |
|---|---|
| Chuỗi takeover, guard reentry, "không đụng PGDATA" | `test_database_roles`: tính thật điều kiện dừng với bốn trường hợp ổ đĩa; chỉ format ổ trống |
| Template Patroni, HBA, etcd | `test_database_roles`: đọc cấu hình đã sinh ra |
| Health không giả định db-01 là primary | `test_database_roles`: 1 primary, 2 primary, 0 primary, replica chưa streaming |
| Che secret trong log chẩn đoán, chỉ đọc | `test_database_roles`; mẫu mới che thêm câu `ALTER ROLE ... PASSWORD` |
| PKI không xoay vòng, CA dở dang thì dừng | `test_database_pki` |
| Ba thành viên etcd nằm ở ba node | `test_database_preflight` |
| Bootstrap SQL, giữ mật khẩu, file cấu hình sai | `test_app_database`: PostgreSQL giả, gồm chạy dở rồi chạy lại |
| Cổng tổng kết `db06_workflow_gate` | `test_database_workflow` và `workflow_summary.py` dùng chung |
| Seeding, takeover, resume, gateway-repair, adopt-vip | Bỏ cùng chức năng |
| Image Patroni import được | CI `database-cluster` chạy image đó thật |

**Test cụm thật trong CI (`tests/database_cluster/run.sh`):** 3 etcd, 2 Patroni, HAProxy chạy bằng container, dùng template thật của role. Tắt cứng db-01, đợi db-02 nhận ghi, kiểm tra không mất dòng đã ghi, rồi cho db-01 quay lại làm replica.

**Trước lab L2:** các task cài đặt của role (apt, systemd, mount ổ, chuyển image) chưa chạy trên máy thật. Test cụm bằng container chỉ chạy được trên CI. Máy Windows đang tắt hypervisor để chạy VMware nên không thử trước được.

**Lỗi khi chạy thật lần đầu (run 52141140924):** job `etcd` đứng ở bước cài gói trên db-01 và db-02. pfSense có rule tạo ngày 2026-11-06 chặn hai máy DB ra Internet; log ghi `block 192.168.150.71 → 1.1.1.1:53`, còn observer và LB ra được. CI không thấy vì container nào cũng có mạng.
**Sửa:** giữ nguyên firewall. Observer tải hai gói etcd, runner chuyển sang máy DB, giống cách đang gửi image Patroni. Test CI cài gói trên hai container DB không có mạng, rồi chạy lần hai phải không đổi gì.
**Còn để lại:** DNS của máy DB trỏ tới `1.1.1.1` và `8.8.8.8`, đều bị pfSense chặn. Chưa đổi vì sửa cấu hình cloud-init có thể làm máy DB khởi động lại.

**Tiêu chí xong:** từ `rebuild`, 02 → 01 → 06 `deploy` xanh; `deploy` lần hai không tạo lại container; `health` xanh; 01 chạy lại sau 06 vẫn xanh. Thử failover trên máy thật là bước riêng, bạn duyệt trước.

**Kết quả lab L2, ngày 2026-12-27, branch `rebuild`**

| Bước | Run | Kết quả |
|---|---|---|
| 02 xóa hạ tầng cũ | 52139016225 | Xanh |
| 01 dựng từ đầu | 52139738213 | Xanh, 34 phút; phần lớn là tải Grafana 482 MB |
| 06 `deploy` | 52141140924 | Kẹt ở bước cài etcd, đã hủy; sửa ở PR 63 |
| 06 `deploy` sau khi sửa | 52147555880 | Xanh, khoảng 8 phút. db-01 là leader, db-02 `streaming`, lag 0, etcd đủ 3 máy |
| 06 `deploy` lần hai | 52148926006 | Xanh, khoảng 3 phút 30 giây. ID container Patroni và giờ khởi động của etcd, HAProxy không đổi |
| 06 `health` | 52149599291 | Xanh, chỉ job kiểm tra chạy |
| 01 sau 06 | 52149828661 | Xanh. Không máy nào khởi động lại, container app và Patroni giữ nguyên, db-01 vẫn là leader |

Lần chạy 01 cuối cũng áp dụng PR 64: Prometheus đọc `node_exporter` mỗi 15 giây, `lxc_backends` và `lxc_frontends` mỗi 5 giây, mọi target `up`.

**Failover trên máy thật, ngày 2026-12-27, dừng có trật tự bằng `docker stop` trên db-01**

| Giờ UTC | Sự kiện |
|---|---|
| 18:16:57 | Bắt đầu dừng Patroni trên db-01 |
| 18:16:59 | db-02 trả lời là máy chính; VIP `:5432` ngừng nhận kết nối |
| 18:17:03 | VIP nhận kết nối lại, gián đoạn đo được 3,8 giây |
| 18:17:38 → 18:17:44 | Bật lại db-01; nó tự thành bản sao, lag 0, sau khoảng 6 giây |

- Cách đo: từ backend-01, mở kết nối PostgreSQL qua VIP mỗi 0,2 giây. Trên db-02 đã thử tạo bảng và ghi một dòng rồi `ROLLBACK`.
- HAProxy cần hai lần kiểm tra đạt, cách nhau 2 giây, mới chuyển sang db-02; đây là phần lớn thời gian gián đoạn.
- HAProxy vừa bật coi mọi DB là dùng được cho tới lần kiểm tra đầu tiên, nên có lúc gửi lệnh ghi sang DB chỉ đọc (CI của PR 68 gặp ngày 2026-12-28, lệnh bị từ chối, không mất dữ liệu). Từ đó cấu hình từ chối kết nối khi thấy hơn một máy chính. Khoảng 2 giây đầu khách vẫn có thể bị từ chối kết nối.
- Sau lần thử, db-02 là máy chính, timeline 2.

**Tắt đột ngột trên máy thật, ngày 2026-12-27, `docker kill` trên db-02 khi nó là máy chính**

| Giờ UTC | Sự kiện |
|---|---|
| 19:03:17 | Giết container Patroni trên db-02 |
| 19:03:19 | VIP `:5432` ngừng nhận kết nối |
| 19:03:42 | Khóa leader hết hạn, db-01 lên làm máy chính, timeline 3 |
| 19:03:46 | VIP nhận kết nối lại, gián đoạn đo được 27,3 giây |
| 19:04:25 → 19:04:31 | Bật lại db-02; nó tự thành bản sao, lag 0 |

- Trong 6 giây trước khi giết, một kết nối ghi liên tục vào WAL bằng `pg_logical_emit_message`, không tạo bảng. 57 lần ghi đã được xác nhận, không lần nào bị mất.
- Kết quả này chỉ đúng cho tải nhẹ. Replication bất đồng bộ nên tải nặng vẫn có thể mất giao dịch cuối.
- Sau lần thử, db-01 là máy chính.

**Chưa kiểm chứng:** mất cả máy ảo hoặc cả node Proxmox; gián đoạn nhìn từ app, vì app trên lab còn là image mẫu chưa dùng DB.

### PR 10: Workflow 05, deploy ứng dụng

**Trạng thái:** xong, đã chạy lab L3 ngày 2026-12-27 (giờ UTC).

**Lý do**

| Vấn đề trong code hiện tại | Hậu quả |
|---|---|
| Quay lui là một step trong job `deploy`, chạy xong không kiểm tra | Job hết giờ thì có thể không quay lui; quay lui hỏng cũng không biết |
| Không rút máy khỏi Nginx trước khi thay container | Request `POST` đang xử lý có thể trả lỗi, vì LB không gửi lại request này |
| `migrate`, `deploy` bị skip khi biến GitHub tắt, workflow vẫn xanh | Tưởng đã deploy |
| Playbook và test gọi thẳng `alembic` | App viết bằng ngôn ngữ khác không deploy được |
| Image được đẩy lên GHCR rồi mới test | GHCR có cả image hỏng |
| 01 luôn ghi `app-release.json` về bản mẫu | Chạy lại 01 sau 05 làm mất bản app đang chạy |
| Đoạn đăng nhập và tải image lặp ở role `backend`, `frontend` và playbook migration | Ba chỗ phải sửa giống nhau |

**Sơ đồ job**

```
PR:                    build ─────────────────────────────────────────→ summary
main hoặc chạy tay:    build → migrate → deploy → verify ─────────────→ summary
                                            └─ một trong hai lỗi ─→ rollback ─┘
```

| Job | Việc làm | Xong khi |
|---|---|---|
| `build` | Build hai image, test với PostgreSQL thật, rồi mới đẩy lên GHCR. PR thì không đẩy | Có digest của hai image |
| `migrate` | Kiểm tra database đã sẵn sàng, chạy lệnh `migrate` trong image mới, một lần, trên backend-01 | Lệnh trả về 0 |
| `deploy` | Từng máy một: rút khỏi LB → chờ hết request dở → thay container → healthcheck → đưa lại vào LB | Mọi máy đã thay |
| `verify` | Mọi máy chạy đúng digest và không máy nào còn bị rút; VIP trả đúng version, `/api/db-health` và `/api/stats` đạt. Đạt hết mới ghi `app-release.json` | File đã ghi |
| `rollback` | Chạy lại đúng playbook deploy với bản trong `app-release.json`, rồi chạy lại đúng playbook kiểm tra | Bản cũ khỏe; workflow vẫn đỏ |
| `summary` | Dùng `workflow_summary.py` | Đỏ nếu job bắt buộc không thành công |

`migrate`, `deploy`, `verify`, `rollback` chạy trên CT120. `build` và `summary` chạy trên máy của GitHub, nên code từ PR không chạm tới CT120.

**Khi nào deploy**
- Push vào `main` có đổi `apps/**`: chỉ khi `MEOWCLOUD_APP_CICD_ENABLED=true`. Khi tắt, workflow in cảnh báo "không deploy".
- Chạy tay: luôn deploy branch được chọn. Không cần đoạn cho phép riêng `rebuild` rồi gỡ sau.
- Bỏ biến `MEOWCLOUD_CRUD_DEMO_ENABLED`: `app_database.py check` đã chặn khi chưa có database.

**Giao kèo giữa image và khâu deploy**

| Image | Phải có |
|---|---|
| Backend | Cổng 5000; `/health`, `/version`, `/db-health`; đọc `DB_*` từ biến môi trường; lệnh `migrate` chạy lại nhiều lần được |
| Frontend | Cổng 80; `/version.json` |

App hiện tại thêm file `apps/backend/migrate`, bên trong gọi Alembic. Ansible không còn biết Alembic là gì.

**Rút máy khỏi LB**
- Thêm chữ `down` vào đúng dòng của máy đó trong `loadbalancer.conf`, không ghi lại cả file. Nhờ vậy khi `rollback` bắt đầu từ máy đầu tiên, máy đang hỏng vẫn ở trạng thái `down`.
- Đổi trên cả hai LB, `nginx -t`, reload, rồi chờ tới khi LB không còn kết nối nào tới máy đó, tối đa 30 giây. Quá hạn thì dừng, chưa đụng container.
- Đếm kết nối trên LB, không đếm trên máy ứng dụng. Đo ngày 2026-12-28: LB thấy 1 kết nối tới mỗi frontend, còn `ss` trên frontend ra 0 vì Docker chuyển tiếp cổng.
- Máy mới không khỏe thì ở lại trạng thái `down`. `rollback` thay lại bản cũ rồi mới đưa vào.
- 04 đang đếm trên máy ứng dụng nên bước chờ của nó không có tác dụng; PR 12 chuyển sang dùng phần này.

**Schema**
- Không tự hạ schema. Migration lỗi thì dừng, app cũ vẫn chạy.
- Quay lui chỉ đổi image, nên app cũ phải chạy được với schema mới: thêm trước, xóa ở bản sau.
- PR có thêm test: build backend của branch đích, migrate bằng image mới, rồi chạy test CRUD bằng image **cũ**.
- Test này thay cho `validate-historical-v1`, vốn ghim cứng vào một commit. Bỏ `demo_release.py` và các bản lưu v1/v2: không workflow nào đọc chúng nữa, chỉ có 05 ghi.

**Sửa 01 và 02, commit riêng**
- 01 không ghi đè `app-release.json`. Chưa có file thì role tự dùng bản mẫu.
- 02 xóa `app-release.json` cùng lúc với capacity, sau khi hai state đã trống.

**Ngoài phạm vi:** chỉ deploy phần có thay đổi (backend hoặc frontend). Cần theo dõi version riêng cho từng phần, chưa đáng thêm.

**File**

| Thêm | Sửa | Xóa |
|---|---|---|
| Role `app_image` (tải image dùng chung) | `05-app-deploy.yml`, `01`, `02` | `09-migrate-crud.yml` |
| Playbook `deploy/migrate.yml`, `deploy/release.yml`, `checks/release.yml` | Role `backend`, `frontend`, `loadbalancer` | `demo_release.py` và phần test của nó |
| `apps/backend/migrate` | `apps/backend/app.py`: bỏ `db_primary` | |
| `tests/rolling_release/`, `check_release.py` | `smoke_crud.sh`, `set_app_release.py`; `clear_capacity.py` đổi tên thành `clear_cluster_state.py` | |

`03-setup-backend.yml` và `04-setup-frontend.yml` giữ lại vì 03 và 04 còn gọi; xóa ở PR 12.

**Test**

| Tình huống | Ở đâu |
|---|---|
| App cũ chạy với schema mới; `migrate` chạy hai lần | CI, PostgreSQL trong container |
| Gửi request chậm liên tục, có `POST`, trong lúc thay từng backend: 0 lỗi | CI, Nginx và hai backend trong container |
| Image lỗi: dừng ở máy đầu tiên, máy đó không nhận request, quay lui xong mọi máy về bản cũ | CI |
| Chưa có bản phát hành trước: quay lui về bản mẫu | CI |
| Deploy lần hai cùng commit: container không bị tạo lại | Lab L3 |
| Đếm lỗi nhìn từ VIP trong lúc deploy; deploy bản lỗi để thử quay lui | Lab L3 |
| Chạy lại 01 sau 05: app giữ nguyên bản đang chạy | Lab L3 |

**Chọn bản để deploy:** biến môi trường `APP_RELEASE` chứa JSON của bản mới. Không có biến thì role dùng `app-release.json`, chưa có file thì dùng image trong template. `deploy` và `rollback` vì vậy chạy cùng một lệnh.

**Assertion cũ → test mới**

| Test cũ | Test mới |
|---|---|
| `test_atomic_manifest_written_with_immutable_images`, `test_invalid_reference_…` | `test_pinned_release_is_recorded`, `test_invalid_release_keeps_the_previous_one` |
| `DemoReleaseReplayTests` (4 test) | Bỏ cùng `demo_release.py`; phần dùng image trong template kiểm tra ở `tests/rolling_release` |
| Kiểm tra JavaScript trong YAML | `test_frontend_script_is_valid_javascript` |
| `alembic current` báo `(head)` | `migrate` chạy hai lần và trả về 0, rồi test CRUD |
| `validate-historical-v1` | Step "Test the previous backend on the new schema" |

**Trước lab L3:** chạy lại 01 không bắt buộc; `loadbalancer.conf` hiện có trên hai LB dùng được ngay.

**Thứ tự commit:** tách role `app_image` → rút máy khỏi LB → `migrate` → workflow và quay lui → sửa 01, 02 → bỏ `db_primary` → tài liệu.

**Tiêu chí xong:** CI xanh; trên lab, deploy không có request lỗi, deploy bản lỗi thì tự về bản cũ và workflow đỏ, 01 chạy lại không đổi app.

**Kết quả lab L3, ngày 2026-12-27**

| Bước | Run | Kết quả |
|---|---|---|
| 05 từ `rebuild` | 52170679393 | Xanh, khoảng 6 phút 30 giây. Thay 6 máy trong khoảng 4 phút |
| 01 chạy lại | 52172372507 | Xanh. 6 container app giữ nguyên ID, bản đang chạy không đổi |
| 05 từ `lab-broken-release` | 52174153839 | Đỏ đúng ý. Dừng ở backend-01, `rollback` xanh, `summary` đỏ |

| Đo qua VIP | Request | Lỗi |
|---|---|---|
| Deploy bản tốt | 17.179 request đọc | 0 |
| Deploy bản hỏng và quay lui | 9.570 đọc, 5.437 ghi | 0; cả 5.437 dòng có trong database, đã xóa sau khi đo |

- Bản hỏng chạy được trong CI nhưng tự thoát trên máy tên `backend-*`. Trong lúc thử, VIP không trả lời lần nào từ bản hỏng; backend-02 và backend-03 không bị thay container.
- Job `deploy` mất 5 phút 30 giây mới báo hỏng. Mỗi lần healthcheck chờ tới 30 giây (mặc định của module `uri`), thử 8 lần. Đã đặt `timeout: 5`; chưa đo lại trên máy thật.

**Chưa kiểm chứng:** quay lui khi job hết giờ; request lỗi nếu không rút máy (chưa đo cách cũ để so).

### Thiết kế autoscale (dùng cho PR 11, 12, 13)

**Trạng thái:** đã duyệt ngày 2026-12-28.

```
VÒNG LẶP trên CT120, mỗi 15 giây, không lưu trạng thái
  Prometheus ──tải──┐
  GitHub ──bận?─────┼─→ decide() ─→ đứng yên
  capacity ─số máy──┘             ├→ gọi 03 với số máy đích
                                  └→ gọi 04 với số máy đích

03: check → create → configure → verify → summary
             └────── lỗi sau khi tạo ──→ cleanup (xóa đúng máy vừa tạo) ─┘
```

**1. Cần bao nhiêu máy**

`số máy = làm tròn lên (tổng core đang dùng / (core mỗi máy × 60%))`, giới hạn 3 đến 5.

Ví dụ backend, 2 core mỗi máy: đang dùng 4,5 core → 4,5 / 1,2 = 3,75 → 4 máy.

**2. Chống tạo rồi gỡ liên tục**

| Chốt | Quy tắc | Chặn cái gì |
|---|---|---|
| Thêm | Tính theo mức **thấp nhất** trong 1 phút gần nhất, và CPU pool trên 66% | Tải vọt lên rồi xuống ngay |
| Bớt | Tính theo mức **cao nhất** trong 10 phút gần nhất, mỗi lần 1 máy | Tải lên xuống theo nhịp: máy được giữ lại |

**Khi có máy đang tắt:** công thức cho số máy **đang chạy** cần có, rồi cộng thêm số máy tắt. Ví dụ ghi 3 backend, 1 máy tắt, 2 máy còn lại dùng 3,8 core: cần 4 máy chạy, cộng 1 máy tắt là 5. CPU được tính trên các máy đang chạy.

| Có máy tắt | Quyết định |
|---|---|
| Khi muốn thêm | Vẫn thêm. Tải đo được chỉ có thể thấp hơn thật |
| Khi muốn bớt | Không bớt |
| Không máy nào trả lời | Đứng yên, vì nhiều khả năng hệ thống đo bị hỏng |

Máy tắt vẫn chiếm chỗ trong giới hạn 5 máy, và không được dựng lại khi tải thấp. Hai việc đó thuộc "Giao thức Healing".

`03` không đo lại tải trước khi tạo. Bản đầu có đo lại, đã bỏ ngày 2027-01-01, lý do ở mục PR 14b.

Lịch sử tải nằm trong Prometheus (`min_over_time`, `max_over_time`), nên vòng lặp khởi động lại không mất gì.

Mô phỏng một giờ, backend, giả định `03` mất 180 giây và `04` mất 90 giây. Đây là mô phỏng, chưa đo trên máy thật:

| Tải | Luật hiện tại: thêm / bớt | Đề xuất: thêm / bớt |
|---|---|---|
| Vọt 40 giây, một lần | 0 / 0 | 0 / 0 |
| Vọt 2 phút, một lần | 2 / 2 | 1 / 1 |
| Vọt 2 phút, lặp lại mỗi 6 phút | 10 / 10 | 2 / 0 |
| Cao đều 30 phút | 2 / 2 | 2 / 2 |
| Lên xuống chậm, chu kỳ 20 phút | 6 / 6 | 3 / 3 |

**Giới hạn:** từ lúc tải tăng tới lúc có máy mới mất vài phút. Đợt vọt ngắn do các máy đang có tự chịu; mục tiêu 60% để dành chỗ cho tải tăng thêm khoảng 1,6 lần.

**3. Chọn node**

Lấy số liệu 5 phút gần nhất từ Proxmox (`rrddata`), không lấy một thời điểm.

1. RAM trống của node = RAM còn dùng được trừ phần các máy ảo (VM) trên node **còn có thể xin thêm**. Mỗi VM luôn được tính đủ mức cấp, ví dụ db-01 là 2048 MB dù đang giữ 1697 MB. Máy của cụm đang tắt vẫn được giữ chỗ: 512 MB cho backend và frontend, đủ mức cấp cho các máy khác.
2. Loại node không online, CPU trung bình từ 80%, hoặc RAM trống sau khi đặt máy dưới 768 MB.
3. Chọn node đang có ít máy tăng thêm nhất.
4. Bằng nhau thì chọn node còn nhiều RAM nhất.
5. Không node nào đạt: không tạo máy, `03` đỏ và ghi rõ node nào thiếu gì.

Thay cho công thức điểm `0,55 / 0,45 / 0,18` trong `select_best_node.py`, vì không có căn cứ cho ba con số này.

RAM tính cho mỗi máy mới: 512 MB (`memory_request_mb` trong `cluster.json`), trần của máy vẫn là 1024 MB. Đo ngày 2026-12-28: backend dùng tối đa 200 MB, frontend 133 MB trong 12 giờ, tải nhẹ. RAM còn dùng được: node1 3152 MB, node2 1858 MB, node3 1888 MB.

| RAM tính cho mỗi máy | Thêm 2 backend và 2 frontend |
|---|---|
| 1024 MB (hiện tại) | node1, node1, từ chối, từ chối |
| 512 MB, tính đủ VM, chừa 768 MB (đề xuất) | node1, node3, node2, node1 |

**Vì sao tính đủ VM:** VM lấy RAM rồi hầu như không trả lại node, kể cả khi bên trong chỉ là cache. Hai VM database tăng từ 442 lên khoảng 1500 MB khi 06 cài xong. Nếu chỉ nhìn số hiện tại thì ngay sau khi dựng lại cụm, node2 và node3 trông trống hơn thật khoảng 1 GB. LXC không bị vậy, vì cache của LXC là cache của node và lấy lại được.

**Ballooning cho VM database:** branch `rebuild-db-ballooning`, mỗi VM giữ ít nhất 1536 trong 2048 MB. Proxmox chỉ đòi lại RAM khi node dùng quá 80%. Thiết bị balloon chỉ có sau khi VM tắt hẳn rồi bật lại, nên có hiệu lực khi dựng lại máy bằng 02 → 01 → 06; Terraform không tự khởi động lại database đang chạy. Công thức chọn node vẫn tính đủ 2048 MB, vì VM có thể lấy lại phần đã trả. Chưa kiểm chứng trên lab.

**Vì sao chừa 768 MB:** với 1024 MB, node2 và node3 nằm đúng ranh giới, lúc đạt lúc không theo dao động khoảng 100 MB. Phần này dành cho hệ thống và Ceph OSD.

**Rủi ro có sẵn:** `osd_memory_target` là 4 GB trên node 7,7 GB. OSD đang dùng 1,1 đến 1,3 GB và được phép tăng tiếp. **Quyết định: không đổi RAM của Ceph**, vì trước đây hạ RAM từng làm hỏng monitor. Nếu Ceph dùng thêm RAM, bước 2 thấy node không đủ chỗ và không đặt máy mới ở đó.

Ba node là máy ảo trên cùng một máy tính, dùng chung CPU và SSD. Chọn node giúp tránh hết RAM và chia rủi ro, không tạo thêm sức mạnh phần cứng.

**4. Vòng lặp quyết định, xét từ trên xuống**

| Tình huống | Làm gì |
|---|---|
| Không hỏi được Prometheus, GitHub hoặc file capacity sai | Đứng yên |
| Không máy nào trong pool trả số liệu | Đứng yên |
| Có máy trong pool đang tắt | Vẫn được thêm, không được bớt |
| Có workflow 00 đến 06 đang chạy hoặc chờ | Đứng yên |
| 2 lần chạy gần nhất của 03 (hoặc 04) đều lỗi | Không gọi lại workflow đó tới khi có một lần chạy tay xanh |
| Cần nhiều máy hơn | Gọi 03, tối đa 2 máy mỗi lần; cả hai pool cùng thiếu thì mỗi bên 1 |
| Cần ít máy hơn, và không pool nào đang thiếu | Gọi 04, bớt 1 máy |
| Còn lại | Đứng yên |

`concurrency` giữ nguyên. Yêu cầu luôn là số máy đích, nên gọi trùng không tạo thêm máy.

**Chưa biết, đo ở lab:** RAM của máy khi tải cao; thời gian thật của `03` mới; các ngưỡng 60%, 1 phút, 10 phút có hợp với tải thật không.

### PR 11: Workflow 03

**Lý do:** vấn đề 3 và 5 trong DESIGN.md; `03` còn dùng code Terraform cũ nên không chạy được.
**File**

| Tạo | Sửa | Xóa |
|---|---|---|
| `scripts/meowcloud/scaling.py`: tính số máy; `placement.py`: chọn node; `scripts/plan_scale_out.py`: gộp hai phần, không thay đổi gì | Viết lại `03`; mục `scaling` và `memory_request_mb` trong `cluster.json` | `select_best_node.py` |
| `playbooks/deploy/drain.yml`, `playbooks/checks/pools.yml` | Role `observer` tách `prometheus.yml` và `grafana.yml`; role `frontend` bỏ khối `/api/` | |

**Những nơi phải biết máy mới**

| Nơi | Thêm máy | Bớt máy |
|---|---|---|
| Nginx trên cả hai LB | Sau khi máy qua healthcheck | Trước tiên, rồi chờ hết request |
| Prometheus | Sau khi máy qua healthcheck; thiếu thì tính sai tải | Sau khi rút khỏi LB |
| Database | Không cần: `pg_hba` cho cả dải `192.168.150.0/24` | Không cần |
| Firewall Proxmox | Không cần: `ipset_backend` đã có .101 đến .170, `ipset_frontend` đã có .171 đến .250; Terraform tự gắn nhóm luật cho máy mới | Terraform tự gỡ |
| Nginx trong container frontend | Không cần sau khi bỏ khối `/api/` | Không cần |

Nginx trong container frontend cũng giữ danh sách backend, nhưng LB đã gửi `/api/` thẳng tới backend. Đề xuất bỏ khối này bằng một commit riêng, để thêm backend không phải sửa mọi frontend.

Các nhóm luật và danh sách IP của firewall được tạo tay trên Proxmox, không có trong repo. Đưa vào repo ở PR 16 (Proxmox access).

**Input của `03`:** `backend` và `frontend` là số máy đích.
**Luồng:** `create` ghi capacity đề xuất vào file tạm và chạy luật `scale-out` → `configure` cài máy mới và kiểm tra ngay trên máy đó, đạt thì mới thêm vào LB và Prometheus → `verify` kiểm tra qua LB và VIP, đạt thì mới ghi capacity chính.
**Bù trừ (`cleanup`):** lưu chẩn đoán không chứa secret → sinh inventory từ capacity cũ → cập nhật LB và Prometheus → apply root `app` bằng capacity cũ với luật `scale-in` và đúng danh sách VMID vừa tạo → kiểm tra pool cũ và VIP. Workflow vẫn đỏ.
**Test:** lỗi trước apply (không có gì để dọn), giữa apply (fail-closed), sau apply (bù trừ), ghi capacity lỗi (bù trừ), bù trừ lỗi (đỏ, có hướng dẫn); các mẫu tải và cách chọn node trong hai bảng trên.

**Trạng thái:** code xong ngày 2026-12-28, chờ CI và lab L4. Đã đọc thử số liệu thật của cụm bằng code mới: 4 máy thêm được đặt vào node1, node2, node3, node1.

| Test cũ | Test mới |
|---|---|
| `test_select_best_node` | `test_placement`, `test_plan_scale_out` |
| `test_autoscale_ram_reserve` (so chuỗi 1024) | `test_placement`: mức chừa và số liệu đo trên lab |
| `test_scaleout_frontend_healthcheck` (so chuỗi `curl`) | `checks/pools.yml`, chạy thật trong `tests/rolling_release` |
| `test_frontend_proxies_to_every_backend` | `test_only_the_load_balancers_keep_a_list_of_backends` |

**Máy cũ đang tắt không cản `03`:** chỉ database, LB và máy mới được kiểm tra.

**Chưa kiểm chứng:** `03` khi có máy tắt trên Proxmox thật (Terraform có thể bật lại máy đó, và nhiều khả năng dừng nếu cả node mất kết nối); Terraform thật với luật `scale-in` trong `cleanup`; phần Prometheus của `checks/pools.yml`; thời gian chạy. Webhook cũ gọi `03` bằng input cũ nên không dùng được nữa; vẫn tắt tới PR 13.

**Lab L4:** thêm 1 backend → thêm 1 backend và 1 frontend trong lúc gửi request → chạy lại cùng số máy (không đổi gì) → làm hỏng bước cài để xem `cleanup`. Bớt máy cần `04` mới, nên giữ các máy đã thêm tới PR 12 hoặc dựng lại.

**Kết quả lab ngày 2026-12-28 (giờ UTC)**

| Việc | Run | Kết quả |
|---|---|---|
| Bật lại cả cụm sau khi tắt hết | | Tự lên đủ: Ceph `HEALTH_OK`, db-01 là máy chính, app trả lời qua VIP, không sửa tay |
| 06 `deploy` để cập nhật HAProxy | 52275604799 | Xanh. 147 request API lỗi trong khoảng 5 giây, xem dưới |
| 03 với `backend: 4` | 52276979777 | Xanh, 3 phút 10 giây. backend-04 ở node1, nhận khách sau 2 phút 18 giây. 7.913 request đọc, 0 lỗi |
| 03 với `backend: 4` lần hai, ngày 29/12 | 52526984360 | Xanh, 42 giây, không đổi gì |
| 03 với `backend: 5` và `check_load` lúc rảnh | 52528107470 | Xanh. Đo được 4 trên 4 máy, CPU 0%, không tạo gì |
| 03 với `frontend: 4` | 52529281952 | Xanh, 3 phút 12 giây. frontend-04 ở node3. 8.098 request đọc, 0 lỗi. Hai LB đã có bản sửa 503 |
| 03 với `backend: 5`, cố ý hỏng ở bước cuối của `verify` | 52533195095 | Đỏ đúng ý. `cleanup` xanh, 1 phút 13 giây: rút và xóa đúng backend-05, không sót ổ đĩa hay firewall, máy cũ không đổi. Không đo request trong lần này |
| 03 với `backend: 5` khi frontend-03 đang tắt | 52536069558 | Xanh, 3 phút 27 giây. Terraform tự bật lại frontend-03. backend-05 ở node2. 11.204 request đọc, 0 lỗi |

**Giới hạn còn lại:** Terraform khai báo mọi máy phải đang chạy. Máy cũ hỏng hẳn, bật không lên, thì nhiều khả năng apply lỗi giữa chừng và `03` dừng (chưa thử). Để "Giao thức Healing" xử lý: gỡ máy hỏng trước rồi mới thêm máy.

**Máy tắt trước khi được gỡ:** Nginx đợi 2 giây rồi chuyển sang máy khác, nên khách không lỗi nhưng thỉnh thoảng chậm 2 giây.

**Kiểm tra hết rồi mới nhận khách:** trước đây danh tính, dịch vụ lạ, đường từ LB và Prometheus chỉ được kiểm tra sau khi máy mới đã nhận khách, và không bước nào hỏi database qua riêng máy mới. Nay tất cả nằm trong `configure`, trước bước nối Nginx; `checks/pools.yml` gọi `/db-health` của từng backend. Sau khi nối chỉ còn kiểm tra LB và VIP.

**Database ngắt 1 giây làm cả API lỗi 5 giây:** HAProxy nạp lại cấu hình nên từ chối kết nối 1 giây. Backend trả 503 "Database chưa sẵn sàng". Nginx coi 503 là máy hỏng, thử lần lượt cả 3 backend rồi loại hết trong 5 giây, nên cả `/api/version` cũng lỗi 502. Sửa: với `/api/`, Nginx không còn coi 503 là máy hỏng. Lỗi kết nối, quá giờ, 500, 502 và 504 vẫn như cũ. Đánh đổi: nếu chỉ một backend mất kết nối database thì request vào máy đó nhận 503 thay vì được chuyển sang máy khác; các bước kiểm tra khi deploy bắt trường hợp này.

**Tốc độ:** bản cũ mất 137 đến 446 giây (31/10 đến 9/11), trong đó Terraform chỉ 25 đến 41 giây; phần còn lại là chạy playbook lên cả máy cũ. Mục tiêu khoảng 2 phút.

### PR 12: Workflow 04

**Lý do:** vấn đề 4 và 5 trong DESIGN.md.
**Trạng thái:** đã merge (PR 73). Lab L4 chạy ngày 2026-12-30 từ `rebuild`, cả năm bước đạt.

```
check ──→ drain ──→ delete ──→ clean ──→ summary
            │          │
            │          ├─ lỗi khi CHƯA xóa gì ─→ restore ─→ summary (đỏ)
            │          └─ lỗi khi ĐÃ bắt đầu xóa ─→ thử lại một lần ─→ vẫn lỗi: dừng, chờ người (đỏ)
            └─ lỗi ─→ restore ─→ summary (đỏ)
```

| Job | Việc làm | Output / điều kiện xong |
|---|---|---|
| `check` | So sánh file với Proxmox, chọn các máy số lớn nhất, kiểm tra các máy ở lại. Không đổi gì | Tên và VMID các máy phải bớt, tổng số máy mới |
| `drain` | Từng máy: Nginx trên các LB ngừng gửi request mới, đợi request đang dở xong, tắt êm app, đòi không còn kết nối nào với LB; sau đó hỏi app qua VIP. Lý do ở mục PR 14b | VIP trả lời đúng |
| `delete` | Terraform xóa đúng danh sách VMID, rồi ghi số máy ngay | File ghi số mới |
| `clean` | Cập nhật Nginx và Prometheus theo file, kiểm tra cả cụm | Mọi máy còn lại đạt |
| `restore` | Bật lại app trên máy vừa rút, đưa nó trở lại Nginx theo file, hỏi lại VIP | Workflow vẫn đỏ |

**Input:** `backend` và `frontend` là tổng số máy muốn có, để trống là giữ nguyên; `check_load` (vòng lặp đặt `true`, chạy tay mặc định `false`) chỉ bớt số máy mà tải cho phép. Không xuống dưới `baseline`, bấm tay được bớt nhiều máy một lần.

**Bấm tay và tự động khác nhau ở đâu**

| | Bấm tay | `check_load` |
|---|---|---|
| Các máy ở lại phải khỏe | Có | Có |
| Database phải khỏe | Không | Có, vì request lỗi làm CPU trông như đang rảnh |
| Tải cao nhất trong 10 phút qua phải đủ thấp | Không | Có; chưa đủ 10 phút số liệu hoặc có máy đang tắt thì không bớt |

Vì vậy `check_release.py` có thêm `--without-database`, bỏ `/api/db-health` và `/api/stats`. Không đo lại CPU sau khi rút máy: chỉ kéo dài lần chạy.

**So sánh file với Proxmox**, hàm dùng chung `require_recorded_machines()`:

| Kết quả | Nghĩa | `04` | `03` |
|---|---|---|---|
| Khớp | Bình thường (máy đang tắt vẫn có tên trên Proxmox) | Chạy | Chạy |
| Proxmox thiếu máy | `04` xóa dở, hoặc có người xóa tay | Máy thiếu nằm trong số phải bớt thì làm tiếp, không thì từ chối | Từ chối |
| Proxmox thừa máy | `03` tạo dở | Từ chối | Từ chối |

Phép so sánh chỉ phát hiện, không tự sửa file: máy có trên Proxmox chưa chắc đã cài xong. Nó không thay healthcheck và cổng kiểm tra plan.

**Xóa dở dang:** Terraform không hứa thứ tự xóa, nên file chỉ được ghi một lần khi đã xóa hết. Nếu lỗi, `delete` hỏi lại Proxmox, lập plan mới cho các máy còn sót, qua cổng `scale-in` lần nữa và thử đúng một lần. Vẫn lỗi thì dừng; **bấm lại `04` với cùng số trước khi chạy workflow khác**, log in sẵn các con số. `clean` chạy cả khi không còn máy nào để xóa, nên bấm lại cũng dọn nốt Nginx và Prometheus.

`restore` so sánh file với Proxmox trước tiên. Có máy đã mất thì dừng, vì nối lại sẽ đưa máy không tồn tại vào Nginx.

**File**

| Tạo | Sửa | Xóa |
|---|---|---|
| `scripts/plan_scale_in.py`, `scripts/check_machines.py`, `scripts/record_capacity.py` | Viết lại `04`; `capacity.py`, `scaling.py`, `check_release.py`; `scale_in_seconds` trong `cluster.json`; `03` dùng chung phép so sánh và lệnh ghi số máy | `scale_in_node.py`, `verify_tfplan.py`, `02-setup-lb.yml`, `03-setup-backend.yml`, `04-setup-frontend.yml` |

**Test:** từ chối khi xin dưới `baseline` hoặc nhiều hơn số đang có; máy ở lại hỏng thì chưa rút gì; rút lỗi thì nối lại; xóa lỗi thì thử lại một lần rồi dừng; bấm trùng không xóa thêm; hai hướng lệch giữa file và Proxmox; tải cao, thiếu số liệu hoặc có máy tắt thì vòng lặp không bớt.

| Test cũ | Test mới |
|---|---|
| `test_scale_in_node`: chọn máy cuối, không xuống dưới mức sàn, file hỏng là lỗi | `test_plan_scale_in` |
| `test_missing_state_is_skipped` (thiếu file thì bỏ qua, coi như đang ở mức sàn) | `test_an_unusable_record_is_an_error_not_an_empty_pool`: thiếu số máy là lỗi |
| `test_scale_in_provider_lock` (so chuỗi trong YAML) | `test_terraform_apply`: action chung dùng `-lockfile=readonly`. Bước `init -upgrade` bị bỏ |
| `test_scale_in_requires_a_healthy_database` (so chuỗi) | `test_the_database_is_required_only_for_the_automatic_removal` |

`test_scale_in_workflow` chạy các điều kiện `if` của workflow với từng tình huống lỗi giả lập. `tests/rolling_release/scaling.sh` rút máy, nối lại, rút lại khi một máy đã mất, trong lúc có request; và hỏi VIP khi database đóng. `terraform test` kiểm tra xóa máy không làm đổi máy ở lại dù template khác.

**Chưa kiểm chứng trên cụm thật:** xóa dở rồi thử lại; `restore`; `cleanup` của `03` khi cài lỗi; request ghi trong lúc bớt máy; request trong bước 3 đến 5 của lab; `check_load` khi tải đang cao; phép so sánh mới của `05`. Các nhánh lỗi mới chỉ được thử bằng lỗi giả lập.

**Kết quả lab L4:**

| Bước | Workflow | Kết quả | Thời gian |
|---|---|---|---|
| 1 | `04` `backend: 4`, có gửi request | Chỉ xóa backend-05. 0 lỗi trên 16.030 request GET đọc được lúc đo | 3 phút 4 giây |
| 2 | `04` `backend: 3`, `frontend: 3`, có gửi request | Chỉ xóa backend-04 và frontend-04. 0 lỗi trên 24.193 request GET, chậm nhất 0,12 giây | 2 phút 56 giây |
| 3 | `04` cùng số | Không xóa gì; `drain`, `delete`, `restore` bị bỏ qua | 2 phút 37 giây, có 69 giây chờ runner |
| 4 | `03` `backend: 4` | Chỉ thêm backend-04, máy cũ không khởi động lại; 40 request sau đó chia đều cho 4 máy | Khoảng 3 phút |
| 5 | `04` `backend: 3`, `check_load` | Chỉ xóa backend-04, không còn ổ đĩa hay file firewall sót lại | 2 phút 53 giây |

Lần đầu của bước 4 treo ở "Set up job" vì Ceph mất quorum, bị hủy khi chưa tạo máy nào, rồi chạy lại. Chỗ tắc nằm ở node3, không ở workflow: một CPU bị ngắt dồn dập từ đường ngắt mà card Ceph `e1000` dùng chung với USB ảo; chưa chứng minh được cái nào trong hai gây ra. Node3 đã đổi hai card Ceph sang `vmxnet3` và gỡ USB ảo; node1 và node2 giữ nguyên để so sánh. Chưa đủ lâu để kết luận là hết lỗi.

**Ngay sau PR 12, một PR nhỏ (đã merge, PR 74):** `05` so sánh file với Proxmox ở đầu job `migrate`, để từ chối trước khi sửa schema thay vì deploy nửa chừng rồi đỏ. Tách riêng vì đổi hành vi của `05`: nay `05` cũng dừng khi không hỏi được Proxmox. Máy đang tắt không bị tính là lệch. Token Proxmox chỉ có ở đúng bước này. `06` chưa cần, vì không thay đổi backend và frontend.

### PR 13: Vòng lặp autoscale thay webhook

**Lý do:** vấn đề 2 và 9 trong DESIGN.md. Không còn cổng 5000 nên không cần token cho webhook.
**Trạng thái:** đã merge (PR 76). Lab L5 chạy ngày 2026-12-30 từ `rebuild`, đạt với tải CPU tạo ngay trong backend. Tải qua mạng không đủ để kích hoạt, xem kết quả bên dưới.

```
CT120: meowcloud-autoscaler.service, mỗi 15 giây
  GitHub ─── có workflow 00–06 chưa xong ─→ đứng yên
       ▼
  file số máy, Prometheus
       ▼                nguồn nào lỗi hoặc thiếu số liệu ─→ đứng yên
    decide()   xét từ trên xuống
       ├ có pool thiếu máy ─ 03 không bị khóa ─→ gọi 03, tối đa 2 máy
       ├ có pool dư, không máy nào tắt ─ 04 không bị khóa ─→ gọi 04, bớt 1 máy
       └ còn lại ─────────────────────────→ đứng yên
```

**Quyết định bổ sung cho bảng ở mục 4**

| Điểm | Quyết định | Lý do |
|---|---|---|
| Có máy tắt ở một pool | Thêm máy vẫn tính riêng từng pool. Bớt máy thì tạm dừng ở cả hai pool | `04` kiểm tra mọi máy ở lại của cả hai pool nên sẽ đỏ; đỏ hai lần thì vòng lặp tự khóa `04` |
| Tách `app.tfstate` làm hai | Không tách | Một lần chạy có thể đổi cả hai pool; hai state thêm trạng thái "xong một nửa" mà không bỏ được bước kiểm tra của `04` |
| Khóa workflow | 2 lần xong gần nhất đều không xanh, kể cả bị hủy. Mở khóa bằng một lần chạy tay xanh, để trống số máy cũng được | Dừng khi hỏng lặp lại; hủy hai lần cũng là một cách dừng |
| Run của pull request | Không tính là đang bận | `05` trên pull request chỉ build, không đụng cụm. Nếu tính thì PR của người ngoài có thể làm vòng lặp đứng yên |
| Sau khi gọi | Nghỉ 60 giây | GitHub cần vài giây để hiện run mới |
| Log | Chỉ ghi khi quyết định đổi | Khung log trên dashboard chỉ giữ 200 dòng |
| Tài khoản chạy | `github-runner`, systemd che thư mục home | File số máy chỉ `github-runner` đọc được; vòng lặp không cần thấy SSH key hay mật khẩu Vault |
| GitHub token | Fine-grained, chỉ repo này, Actions: Read and write. File `/etc/meowcloud-autoscaler/github-token`, quyền `0600`, chủ repo tự đặt | Quyền nhỏ nhất đủ để đọc run và gọi workflow. Token cũ nằm trong unit file ai cũng đọc được, phải thu hồi |
| Bật service | Playbook chỉ cài, không bật | Cài code không làm hệ thống tự scale |
| `check_load` để trống cả hai số máy | Báo lỗi | Trước đây báo "đủ máy" dù chưa đo tải |

**File**

| Tạo | Sửa | Xóa |
|---|---|---|
| `scripts/autoscaler.py`; `playbooks/deploy/autoscaler.yml` cài vòng lặp và phần đọc log; `tests/test_autoscaler.py`, `tests/test_autoscaler_playbook.py`, `tests/test_grafana_dashboard.py` | `scaling.py`, `capacity.py`, `plan_scale_out.py`, `plan_scale_in.py`, `runner.py`, `provision_preflight.py`, `destroy_guard.py`; role `observer`; dashboard và `monitoring/grafana/journal`; `network.runner` trong `cluster.json` | `scripts/webhook_listener.py`, playbook `28`, `alert.rules.yml.j2`, `tests/test_alert_batching.py` |

**Các bước**, mỗi bước một commit, test trước:

- [x] `check_load` không có số máy là lỗi
- [x] `decide()` và phần đọc GitHub, Prometheus, file số máy
- [x] Playbook cài vòng lặp, journal đọc log của vòng lặp
- [x] `01` và `02` kiểm tra service mới
- [x] Bỏ rule scale, receiver và webhook cũ
- [x] Dashboard hiện số máy đang chạy và log của vòng lặp
- [x] Bảng xử lý lỗi, hướng dẫn L5

**Test cũ và test thay thế**

| Test cũ | Test mới |
|---|---|
| `test_alert_batching` (so chuỗi trong webhook) | `test_missing_machines_are_requested_as_totals_and_shared_between_the_pools`: cả hai pool thiếu thì mỗi bên 1 máy |
| `test_each_tier_scales_on_its_own_cpu_and_never_below_the_baseline` (rule cảnh báo) | `test_scaling`, `test_autoscaler`: ngưỡng 66%, tính riêng từng pool, không xuống dưới mức sàn |
| `test_alerts_of_both_tiers_are_sent_together` | `test_prometheus_only_measures_and_never_starts_scaling` |
| Đoạn Python kiểm tra dashboard trong `grafana-ci.yml` | `test_grafana_dashboard`; ngưỡng trên dashboard phải khớp `cluster.json` |

**Đã biết, chấp nhận:**
- Giữa lúc hỏi GitHub và lúc gọi có khoảng 1 giây. Ai đó bấm workflow đúng lúc này thì hai run xếp hàng; `concurrency` vẫn không cho chạy cùng lúc.
- Database hỏng, hoặc không node nào đủ chỗ: `03` đỏ hai lần rồi bị khóa tới khi có một lần chạy tay xanh.
- Vòng lặp dùng bản chép của `cluster.json`. Sửa file này thì chạy lại playbook cài.
- Trước khi merge cuối, `main` còn `03` và `04` bản cũ, nên L5 cài với `autoscaler_ref=rebuild`.

**Chưa kiểm chứng trên cụm thật:** toàn bộ PR này. Mọi nhánh lỗi mới chỉ thử bằng nguồn giả lập; playbook và dashboard chờ CI.

**Lab L5:** chủ repo chạy hoặc duyệt từng lệnh. Cần cụm khỏe, 3 backend và 3 frontend, không workflow nào đang chạy, PR 13 đã merge vào `rebuild`.

*1. Gỡ webhook cũ trên CT120.* Unit file này chứa token cũ và ai trên máy cũng đọc được. Thu hồi token cũ trên GitHub trước.

```
sudo systemctl disable --now meowcloud-webhook.service
sudo rm -r /etc/systemd/system/meowcloud-webhook.service /etc/systemd/system/meowcloud-webhook.service.d
sudo systemctl daemon-reload
```

*2. Cài, trên CT120 với user `github-runner`.* Chưa có gì tự scale sau bước này.

```
cd "$(mktemp -d)"
git clone --depth 1 --branch rebuild https://github.com/TungLamisreal/proxmox_github_actions.git .
export PATH="$HOME/.venvs/ansible-2.21/bin:$PATH"
python3 scripts/render_inventory.py --capacity /opt/meowcloud-iac/state/autoscale.tfvars.json --output ansible/inventory.ini
cd ansible
ansible-playbook playbooks/deploy/monitoring.yml --limit monitoring
ansible-playbook playbooks/deploy/autoscaler.yml -e autoscaler_ref=rebuild
```

*3. Thử nhánh lỗi trước khi có token.* Mong đợi một dòng `No decision: Cannot read ...github-token`, không có run nào trên GitHub.

```
sudo systemctl start meowcloud-autoscaler
journalctl -fu meowcloud-autoscaler
```

*4. Đặt token.* Tạo trên GitHub: fine-grained, chỉ repo này, Actions: Read and write. Chạy lệnh dưới, dán token, Enter, rồi Ctrl+D. Token không nằm trong lịch sử lệnh, không gửi qua chat. Vòng lặp tự đọc lại, không cần khởi động lại; mong đợi `Waiting: a pool gets more machines after 60 s above 66% CPU. Running machines: backend 3 of 3, frontend 3 of 3`.

```
sudo install -m 600 -o github-runner /dev/stdin /etc/meowcloud-autoscaler/github-token
```

*5. Tạo tải, ở một terminal khác trên CT120.* **Đừng dùng lại lệnh này khi các node còn card `e1000`:** ở L5 nó không đủ kích hoạt, và một biến thể của nó trùng lúc node2 rớt mạng. `/api/version` chỉ tốn CPU của backend, không hỏi database. Lệnh tự dừng sau 20 phút; Ctrl+C để dừng sớm. Xem CPU backend trên dashboard. Sau 2 phút chưa quá 66% thì dừng và chạy lại với số 6 tăng thêm 2.

```
seq 6 | timeout 1200 xargs -P 6 -I{} curl -s -o /dev/null "http://192.168.150.100/api/version?n=[1-100000000]"
```

*6. Kết quả mong đợi*

| Lúc | Thấy gì |
|---|---|
| CPU cả pool backend trên 66% đủ 1 phút | `Calling 03-autoscale-backend.yml`, đúng một run mới trên GitHub |
| `03` đang chạy | `Waiting: 03-autoscale-backend.yml is not finished`, không có run thứ hai |
| `03` xong | Dashboard hiện thêm backend, CPU mỗi máy giảm |
| Tắt tải, khoảng 10 phút sau | `Calling 04-autoscale-in.yml`, mỗi lần bớt 1 máy, tới khi còn 3 |

`03` đỏ vì không node nào đủ RAM hoặc CPU cũng là kết quả an toàn: không máy nào được tạo. Ghi lại rồi giảm tải.

*7. Dừng.* Dừng tải, rồi dừng vòng lặp. Run đang chạy trên GitHub thì để chạy xong, không hủy giữa chừng.

```
sudo systemctl disable --now meowcloud-autoscaler
```

Không vào được CT120: tắt workflow `03` và `04` ở trang Actions trên GitHub, vòng lặp sẽ không gọi được nữa.

**Dừng ngay nếu:** có hai run `03` hoặc `04` do vòng lặp gọi nối nhau mà số máy không cần đổi, sai pool, Ceph không còn `HEALTH_OK`, hoặc một node không trả lời.

Sau L5 vòng lặp để tắt. Chỉ bật lâu dài sau khi merge cuối, cài lại với ref mặc định `main`.

**Kết quả lab L5** (giờ UTC, ngày 2026-12-30)

*Vòng lặp tự thêm rồi tự bớt máy.* Tải là một phép tính lặp trong 3 backend, ưu tiên thấp nhất, giữ mỗi CPU khoảng 75%. Không ai bấm workflow.

| Lúc | Thấy gì |
|---|---|
| 12:19:18 | Bật tải |
| 12:21:13 | CPU thấp nhất trong 60 giây là 72% → gọi `03` cho tổng 4 backend, 3 frontend |
| 12:21:15 → 12:24:50 | `03` xanh ([run](https://github.com/TungLamisreal/proxmox_github_actions/actions/runs/52748856924)); lúc chạy, vòng lặp báo `03-autoscale-backend.yml is not finished` |
| 12:24:57 | `the machines fit the load`, 4 máy, CPU trung bình 55%, không gọi thêm |
| 12:26:26 | Tắt tải |
| 12:32:03 | 40 request qua VIP chia đều 10 cho mỗi máy, gồm cả máy mới |
| 12:36:45 | 600 giây qua dùng nhiều nhất 1,9 core → gọi `04` cho tổng 3 backend |
| 12:36:47 → 12:39:44 | `04` xanh ([run](https://github.com/TungLamisreal/proxmox_github_actions/actions/runs/52751361510)) |
| 12:39:54 | Về 3 backend, 3 frontend, đứng yên |

Đúng một lần gọi `03` và một lần gọi `04`. 456 request thử qua VIP không lỗi, etcd không đổi leader, Ceph luôn `HEALTH_OK`. Sau đó vòng lặp đã tắt và bỏ tự bật khi khởi động.

*Trước đó, bốn lần tạo tải qua mạng đều chưa tới 66%*

| Tải | CPU backend cao nhất | Nghẽn ở |
|---|---|---|
| `/api/version` qua VIP, 6 → 12 luồng | 47% | LB chính (1 CPU), 92% |
| Trộn `/api/db-health` và `/api/version` | 15% | db-01, 89%; mỗi request mở một kết nối mới |
| `/version` thẳng vào backend | 53% | Bên gửi: CT120, khoảng 150% của 2 CPU |
| Như trên, kèm 90 header | 59% | Dừng sớm vì sự cố bên dưới |

*Sự cố 12:12:45–12:12:52:* node2 rớt khỏi đường chính của cụm Proxmox khoảng 6 giây, etcd đổi leader vài lần, một `/api/db-health` trả `503`. db-01 vẫn là primary. Xảy ra khoảng 10 giây sau khi bật lần tải thứ tư. Chưa chứng minh được nguyên nhân; xem việc lab đổi card mạng.

*Thay đổi trên cụm ngoài repo:* CT120 tăng từ 1 lên 2 CPU (`pct set 120 --cores 2`), vì lúc chạy workflow tiến trình phải chờ CPU tới khoảng 39% thời gian. CT120 không nằm trong Terraform.

*Lưu ý khi cài lại:* `git archive` trên Windows thêm ký tự CR làm `install.sh` hỏng. Dùng `git -c core.autocrlf=false archive`.

**Chưa kiểm chứng:** khách thật qua VIP đủ làm hệ thống tự scale; frontend tự scale; thêm 2 máy trong một lần gọi; vòng lặp bù máy chết; khóa sau hai run đỏ trên GitHub thật. Với app hiện tại, database và LB nghẽn trước backend, nên tự thêm backend chưa làm app phục vụ được nhiều khách hơn.

### PR 14: Keepalived theo dõi HAProxy

**Lý do:** vấn đề 7 trong DESIGN.md. Ví dụ: lb-01 giữ VIP và HAProxy ở đó chết. Keepalived chỉ hỏi Nginx, thấy còn sống nên giữ VIP. App mất đường tới database dù HAProxy trên lb-02 vẫn khỏe.

**Đổi hành vi**

| | Trước | Sau |
|---|---|---|
| HAProxy trên LB giữ VIP chết | VIP đứng yên | LB đó còn 80 điểm, thấp hơn 90, VIP sang LB kia |
| Mật khẩu Keepalived | Nằm trong code, đã lộ trong lịch sử Git | Giá trị mới trong Vault, `vault_keepalived_password` |
| Địa chỉ VIP trong role | Viết cứng | Lấy từ `cluster.json` |

**Khi nào thì kiểm tra HAProxy:** `keepalived.conf` do role `loadbalancer` ghi, qua `app.yml` ở 01, 03 và 04. HAProxy do 06 cài. Vì vậy file cấu hình luôn giống nhau, còn script `check_haproxy.sh` tự hỏi lúc chạy:

```
haproxy.cfg có mục postgres_primary chưa?
   ├ chưa → đạt, vì 06 chưa chạy
   └ rồi  → tiến trình haproxy còn sống? còn: đạt / mất: trừ 20 điểm
```

Chạy lại 01, 03, 04 không làm mất phần kiểm tra, và 06 không cần biết Keepalived. PR 15 cài sẵn HAProxy vào template cũng không gây báo nhầm. Unit test render đúng template của 06 rồi đưa cho script, nên đổi tên mục đó ở một bên sẽ làm CI đỏ.

**Các quyết định**
- **VIP quay về sau 5 lần kiểm tra đạt, cách nhau 2 giây.** Mỗi lần VIP đổi máy thì kết nối đang mở bị đứt, nên không quay về ngay.
- **Máy vừa bật không cần cấu hình thêm.** HAProxy chưa chạy ở lần kiểm tra đầu thì bị trừ điểm ngay và phải đạt 5 lần. HAProxy đã chạy thì lb-01 lấy lại VIP sau khoảng 3,6 giây; HAProxy hỏi database mỗi 2 giây nên thường đã biết primary trước đó.
- **Đã bỏ `init_fail`:** CI cho thấy nó không có tác dụng. Keepalived đọc `track_script` sau cùng và đặt lại trạng thái ban đầu của script (`alloc_track_script` trong `vrrp_track.c`, từ 2.2.7 tới bản mới nhất).
- **Không dùng `nopreempt`:** nó cũng ngăn lb-02 lấy VIP khi lb-01 chỉ bị trừ điểm.
- **Không có primary thì VIP đứng yên:** LB kia cũng thấy đúng các database đó, chuyển không giúp gì.
- **Mật khẩu đúng 8 ký tự**, vì Keepalived bỏ phần sau ký tự thứ 8. Nó đi dạng chữ thường trong mạng: tránh cấu hình nhầm, không chặn được kẻ tấn công.

**Chấp nhận:** Nginx của lb-01 và HAProxy của lb-02 cùng chết thì VIP ở lại lb-01 và web hỏng. Đây là hai lỗi cùng lúc.

**File:** role `loadbalancer`, `ansible/group_vars/loadbalancers/vault.yml`, `tests/test_ansible_roles.py`, `tests/rolling_release/failover.sh`, `ci.yml`. Không chạm `apps/**`.

**Test**

| Tầng | Kiểm tra |
|---|---|
| Unit | Nguồn của VIP và mật khẩu, máy giữ VIP theo từng tổ hợp hỏng, kết quả của script ở bốn trạng thái |
| CI, `failover.sh` với Keepalived và HAProxy thật | 01 → 06 → 01; dừng, bật lại; dừng cả hai; giết đột ngột; khởi động lại lb-01 khi có và không có HAProxy; hai LB khác mật khẩu |
| Lab L6 | Chuyển VIP trên cụm thật |

- [x] Unit test và code
- [x] Chủ repo tạo file Vault. Thiếu file này thì test đỏ, và 01, 03, 04 dừng ở bước cấu hình LB
- [x] CI lần 1 đỏ (run 52846271599): image test thiếu `procps` nên không có `/bin/kill`, HAProxy không reload được. Chỉ sửa image test; image thật dựng từ `debian-12-standard`
- [x] CI lần 2 xanh (run 52850296402), số đo trong container:

| Tình huống | Đo được |
|---|---|
| Dừng HAProxy trên LB giữ VIP | Cổng 5432 đóng 5,7 giây; lần thử thứ hai VIP chuyển sau 6,8 giây |
| Bật lại HAProxy | VIP quay về sau khoảng 11 giây |
| Dừng cả hai HAProxy | VIP về lb-01, web vẫn phục vụ |
| HAProxy bị giết đột ngột | systemd bật lại, VIP không đổi máy |
| lb-01 khởi động lại, không có HAProxy | VIP ở lại lb-02 |
| lb-01 khởi động lại, có HAProxy | VIP về sau 3,8 giây, cổng 5432 trả lời ngay |
| Hai LB khác mật khẩu | Cả hai cùng giữ VIP; chạy lại playbook cho cả hai thì còn một |

Kịch bản này không có database thật phía sau, nên chưa đo thời gian app ghi lại được.

**Kiểm tra trước khi tin L6:** luật `sg_lb` nằm trong Proxmox, không có trong repo, nên chưa biết hai LB có nghe được nhau không. Khi cụm bật, xem `ip -4 address show eth0` trên cả hai LB: VIP chỉ được nằm trên một máy. Nếu cả hai cùng có thì phải sửa firewall trước. Ngày 2027-01-01, lúc hai LB đều khỏe, VIP chỉ nằm trên lb-master; L6 vẫn phải xem lại sau khi dựng lại cụm.

**Hoàn tác:** revert PR rồi chạy lại `app.yml` cho LB.

### Việc lab: đổi card mạng cả ba node

**Lý do:** card ảo `e1000` chỉ có một đường ngắt, dồn hết vào một CPU và dùng chung với thiết bị khác. `vmxnet3` có đường ngắt riêng, chia cho nhiều CPU.

| Card | Mạng | Đang dùng chung ngắt với | node1, node2 | node3 |
|---|---|---|---|---|
| `nic0` | App, quản trị, đường chính của cụm Proxmox | Card âm thanh ảo | `e1000` | `e1000` |
| `nic1` | Đường phụ của cụm Proxmox | USB (đã bỏ ở node3), card màn hình | `e1000` | `e1000` |
| `nic2`, `nic3` | Ceph | `nic3` với USB | `e1000` | `vmxnet3` |

**Hai sự cố ngày 2026-12-30:** `nic3` của node3 làm Ceph treo; ở lab L5, node2 rớt khỏi đường chính của cụm (đi qua `nic0`) khoảng 6 giây khi có tải mạng. Bộ đếm lỗi của card đều bằng 0, nên `e1000` mới là nghi phạm, chưa phải kết luận.

Bảng trên là trạng thái trước khi đổi.

**Khi nào:** ban đầu xếp sau PR 14. Đã làm sớm hơn, ngày 2026-12-31, vì cả ba node đang tắt sẵn nên không cần các bước chuẩn bị bên dưới. Các bước này dành cho lúc cụm đang chạy.

**Thứ tự khi cụm đang chạy:** node2 → node3 → node1. node1 làm cuối vì đang giữ CT120, LB chính và observer. Mỗi lần một node; node trước ổn mới sang node sau.

Với mỗi node:
1. Ceph `HEALTH_OK`, đủ 3 node, đủ 3 etcd, bản sao database không trễ.
2. Database primary nằm trên node đó thì chuyển vai trò sang máy kia trước.
3. Đặt cờ `noout` cho Ceph, tắt các máy bên trong, rồi tắt hẳn node.
4. Chép file `.vmx` ra bản dự phòng. Đổi mọi `ethernetN.virtualDev` sang `vmxnet3`; đặt `usb.present` và `ehci.present` thành `FALSE`. Giữ nguyên địa chỉ MAC, vì tên card `nic0`–`nic3` gắn theo MAC.
5. Bật node, kiểm tra tên card và IP, gỡ `noout`, chờ Ceph `HEALTH_OK`, rồi bật lại từng máy một.

**Xong khi:** mọi card là `vmxnet3`, hai đường của cụm đều `connected`, và cùng một mức tải mạng không làm node nào rớt.
**Hoàn tác:** tắt node, chép lại file `.vmx` dự phòng, bật lên.
**Dừng nếu:** node không vào lại cụm, Ceph không về `HEALTH_OK`, hoặc database không còn primary.

**Kết quả ngày 2026-12-31**

| Kiểm tra | Kết quả |
|---|---|
| Card | 12/12 là `vmxnet3`, đúng tên và IP, 0 lỗi, không dùng chung đường ngắt; USB ảo đã hết |
| Cụm | Hai đường đều `connected`, Ceph `HEALTH_OK` |
| Database và app | db-01 là leader, db-02 trễ 0 MB, app trả `200` qua VIP từ cả 3 backend |

*Thử tải 3 phút:* kiểu tải của lần thứ tư ở L5, 8 luồng như lúc node2 rớt, nửa sau tăng lên 12. node2 và node3 nhận khoảng 9.500 gói mỗi giây ở `nic0`.

| | L5, `e1000` | Lần này, `vmxnet3` |
|---|---|---|
| node2 | Rớt khoảng 6 giây, 9 giây sau khi bật tải | Không rớt |
| etcd đổi leader | Vài lần | 0 |
| Request thử qua VIP | Một lần `503` | 342 lần, 0 lỗi, chậm nhất 0,21 giây |

**Giới hạn:** một lần chạy êm là dấu hiệu tốt, chưa chứng minh `e1000` là nguyên nhân. Ở L5, ba lần tải trước cũng không làm node2 rớt.

**Bản dự phòng:** `Node1.vmx.before-vmxnet3`, `Node2.vmx.before-vmxnet3`, `Node3.vmx.before-vmxnet3-all`, nằm cạnh file `.vmx` của từng node. File `.vmx` dùng kiểu xuống dòng CRLF; `sed` của Git Bash làm mất nó, nên phải sửa theo byte.

*Ping trên `10.40.40.0/26` luôn mất gói* vì firewall của Proxmox không có luật ICMP cho mạng backup. Không liên quan tới card.

### PR 14b: Giữ sẵn kết nối từ Nginx tới database

**Lý do:** mỗi request đang mở kết nối mới ở cả hai chặng, và cả hai đều đi qua máy LB có 1 CPU.

```
khách → Nginx ──(1)──→ backend ──(2)──→ HAProxy → database
        └────── cùng trên máy LB ───────┘
```

| Chặng | Vì sao mở kết nối mới | Số đo ở L5 |
|---|---|---|
| (1) Nginx → backend | Nginx có `keepalive 32`, nhưng Gunicorn đang chạy worker `sync` mặc định, loại này đóng kết nối sau mỗi câu trả lời | LB 92% CPU, backend 47% |
| (2) Backend → database | `db_connection()` trong `app.py` gọi `psycopg2.connect` mỗi lần | db-01 89% CPU, backend 15% |

Chưa đo chặng (1) góp bao nhiêu vào 92% của LB. Vì LB và database nghẽn trước backend, tự thêm backend chưa giúp phục vụ được nhiều khách hơn.

**File:** `apps/backend/`. Terraform của LB chỉ khi bước 4 cho thấy cần.
**Đổi hành vi:** Gunicorn dùng worker `gthread` để giữ kết nối với Nginx; backend giữ lại kết nối database và dùng cho request sau. Hai việc thiết kế chung: số kết nối cần giữ = số backend × số worker × số luồng, tính ở 5 backend và phải nhỏ hơn `max_connections` của PostgreSQL. Số luồng chốt khi bắt đầu PR.

**Thứ tự, đo sau mỗi bước bằng cùng một kiểu tải:**
1. Đo hiện trạng: request mỗi giây, độ trễ, CPU của LB, backend và database.
2. Đổi worker của Gunicorn và giữ kết nối database.
3. Đo lại như bước 1.
4. LB vẫn nghẽn trước backend thì tăng LB từ 1 lên 2 CPU, rồi đo lại. Không tăng trước, vì sẽ che mất nguyên nhân.

**Trường hợp phải xử lý:**
- Kết nối database đã chết vì failover, hoặc vì HAProxy cắt kết nối rảnh sau 60 giây: app mở lại, không trả lỗi cho khách. Lệnh ghi không được tự chạy lại nếu không chắc lần trước đã hỏng.
- Backend đóng kết nối rảnh đúng lúc Nginx gửi request: thời gian giữ của backend phải dài hơn của Nginx.
- Hai luồng không được dùng chung một kết nối database cùng lúc.

**Test:** kết nối được dùng lại ở cả hai chặng, kết nối chết khi rảnh, primary đổi máy, nhiều luồng cùng lúc, giao dịch lỗi không để lại trạng thái cho request sau.
**Chưa làm:** `least_conn` cho Nginx, vì ở L5 request đã chia đều cho các backend.
**Tùy chọn, không bắt buộc:** cho cả hai LB cùng làm việc bằng hai VIP, một cho web và một cho database, mỗi LB giữ một VIP và dự phòng cho VIP kia. Cách này tăng sức chứa chứ không tăng độ sẵn sàng: một LB chết thì máy còn lại vẫn gánh hết. Chỉ xem xét nếu bước 4 cho thấy LB vẫn nghẽn.
**Xong khi:** có bảng số đo trước và sau. Nếu backend trở thành chỗ nghẽn đầu tiên thì thử lại vòng lặp tự scale bằng tải thật qua VIP, việc L5 chưa làm được.

**Đã chốt khi làm (2026-12-31)**

| Chọn | Vì sao |
|---|---|
| Gunicorn `gthread`, 2 worker × 4 luồng | 2 worker để dùng hết 2 CPU, luồng để một request chờ database không chặn request khác |
| `--keep-alive=75` | Nginx bỏ kết nối rảnh sau 60 giây; backend phải giữ lâu hơn |
| Pool của SQLAlchemy, không tự viết | Đã có sẵn trong image cho migration; tự kiểm tra kết nối trước khi dùng và dọn giao dịch dở. Câu SQL trong `app.py` giữ nguyên |
| `pool_size=0`, tức là không đặt giới hạn riêng | Mỗi luồng chỉ mượn một kết nối một lúc, nên số luồng của Gunicorn đã là giới hạn. Con số chỉ nằm ở một chỗ |
| `tcp_user_timeout=3000` | Database mất mạng mà không đóng kết nối thì kết nối giữ sẵn có thể treo rất lâu. Trả lời trong vài giây, trước mức 10 giây của Nginx |

Tối đa 5 backend × 2 × 4 = 40 kết nối. Repo không đặt `max_connections`, mặc định của PostgreSQL là 100. Test so số kết nối đo được với `max_connections` chia cho số backend tối đa trong `cluster.json`.

**Khác trước ở một chỗ:** lệnh ghi bị mất kết nối giữa chừng trả `503`, trước đây trả `500`. Cả hai đều không tự ghi lại.

**File test**
- `tests/smoke_connections.sh`, chạy trong workflow 05 khi mở PR: PostgreSQL thật, gồm kết nối bị cắt lúc rảnh, database sập, lệnh ghi mất kết nối, database mất mạng, và hai request cách nhau 65 giây trên cùng một kết nối.
- `tests/smoke_database.sh`: phần dựng database chung cho hai file `smoke`.
- `upgrade.sh`: Nginx thật còn giữ kết nối tới backend sau khi hết tải.
- `scaling.sh`: đoạn giả lập mất database phải ngắt cả kết nối đang giữ, vì chỉ cấm kết nối mới thì app vẫn chạy bằng kết nối cũ.

**Đã kiểm chứng trong container** (PR 79, commit `8b642b3`, [CI](https://github.com/TungLamisreal/proxmox_github_actions/actions/runs/52859690202) và [workflow 05](https://github.com/TungLamisreal/proxmox_github_actions/actions/runs/52859690158) đều xanh)

| Kiểm tra | Kết quả |
|---|---|
| 300 request, 32 client cùng lúc, một backend | 7 kết nối database còn mở, mức cho phép là dưới 20 |
| Kết nối bị cắt lúc rảnh, database sập rồi lên lại | Không request nào lỗi |
| Lệnh ghi mất kết nối giữa chừng | `503`, không có dòng nào được ghi |
| Database mất mạng | `503` sau 3,4 giây |
| Hai request cách nhau 65 giây | Đi chung một kết nối tới backend |
| Nâng cấp dưới tải | 15.948 request, 0 lỗi; sau đó Nginx giữ 16 kết nối rảnh tới backend |
| Thêm và bớt máy dưới tải | 29.448 request, 0 lỗi |

Số request trong CI không dùng để so tốc độ: các lần chạy dài khác nhau và bộ tải tự nghỉ giữa các request.

**Đã đo trên cụm thật, đêm 30/12/2026 (giờ UTC)**

[Workflow 05](https://github.com/TungLamisreal/proxmox_github_actions/actions/runs/52864918316) đưa bản `99e596e` lên thay bản `9984cba`. Trong lúc thay, 2.061 request qua VIP đều trả `200`.

Hai lần đo dùng cùng một script: 8 luồng `curl` từ CT120 qua VIP, khoảng 75 giây mỗi đường, 3 backend. CPU lấy từ Proxmox. Cả bốn lượt không có request lỗi.

| | `/api/version` trước | sau | `/api/db-health` trước | sau |
|---|---|---|---|---|
| Request/giây | 1.120 | **1.597** | 101 | **471** |
| Trung vị | 6,3 ms | 4,0 ms | 57,4 ms | 14,5 ms |
| p95 | 10,7 ms | 9,2 ms | 110,8 ms | 24,9 ms |
| CPU LB | 90% | 71% | 61% | 76% |
| CPU từng backend | 29, 34, 44% | 47, 55, 62% | 14, 16, 18% | 25, 30, 36% |
| CPU db-01 | 7% | 7% | 96% | 57% |
| CPU của LB cho một request | 0,80 ms | **0,45 ms** | 6,06 ms | **1,62 ms** |
| CPU của db-01 cho một request | | | 18,98 ms | **2,43 ms** |

LB ở bài `/api/db-health` tăng từ 61% lên 76% vì phục vụ gấp 4,7 lần số request. Tính trên từng request thì LB giảm 73%, db-01 giảm 87%.

Hai worker trên backend-01 dùng 55 và 55 giây CPU trong cả bài đo, tức là chia việc đều. Hai backend còn lại chưa xem.

**LB vẫn là chỗ nghẽn đầu tiên, theo ước tính.** 8 luồng chưa làm máy nào đầy, nên bảng dưới là phép nhân tỉ lệ từ số đo, chưa phải kết quả thử:

| Khi LB chạm 100% | Request/giây | Backend trung bình | db-01 |
|---|---|---|---|
| `/api/version` | khoảng 2.240 | 77% | |
| `/api/db-health` | khoảng 620 | 40% | 75% |

Ngưỡng thêm backend là 66%. Với request không hỏi database, backend chạm ngưỡng khi LB khoảng 86%, nên vòng lặp tự scale đã có thể kích hoạt. Với request có hỏi database, LB đầy trước.

**Bước 4: LB từ 1 lên 2 CPU, ngày 31/12/2026**

Terraform đổi `cores` mà không khởi động lại LXC (đã đọc code của provider 0.119.0). Nhưng Nginx và HAProxy chỉ đếm CPU lúc khởi động, nên phải restart một lần. Đã làm trên cụm từng máy một: `lb-backup` trước, rồi `lb-master` nhường VIP, restart và nhận lại. Lệnh dùng là `pct set <vmid> --cores 2`, kết quả khớp với Terraform.

Trong lúc đổi, 687 request qua VIP đều trả `200`. Có 5 request hỏi database chờ khoảng 3,4 giây: kết nối cũ trong pool chết khi VIP đổi máy, và app chờ hết `tcp_user_timeout` 3 giây mới mở lại. Vì sao kết nối cũ không bị từ chối ngay thì chưa tìm hiểu.

**Tìm chỗ nghẽn:** ba đường, mỗi đường 8 rồi 24 luồng, khoảng 50 giây một lượt, 603.321 request, 0 lỗi. Bảng là mức 24 luồng.

| Đường | Request/giây | LB (2 CPU) | Máy đầy trước | Autoscale giúp được không |
|---|---|---|---|---|
| `/` | 3.298 | 61% | **frontend**, 87, 87, 90% của 1 CPU | Có |
| `/api/version` | 2.595 | 44% | **backend**, 75, 77, 90% của 2 CPU | Có |
| `/api/db-health` | 865 | 58% | **db-01**, 89% của 2 CPU | Không: chỉ có một primary nhận truy vấn |

LB không còn là chỗ nghẽn đầu tiên ở đường nào. Ở `/` và `/api/db-health` nó dùng hơn 1 CPU (1,21 và 1,15), nên để 1 CPU thì không chịu nổi mức tải này.

Cùng 8 luồng, LB 2 CPU so với 1 CPU: `/api/version` từ 1.597 lên 1.776 request/giây, `/api/db-health` từ 471 lên 622.

**Giới hạn của số đo:** cả ba node và bộ tạo tải chung một CPU vật lý 8 nhân 16 luồng, lúc cao nhất dùng khoảng 78%. Các route cần token chưa được đo, nên truy vấn thật nặng hơn `SELECT 1` có thể làm db-01 đầy sớm hơn. `be-3` luôn tốn CPU hơn hai backend kia, chưa rõ vì sao.

**Thử vòng lặp tự scale bằng tải thật qua VIP, lần 1: chưa đạt** (31/12/2026, giờ UTC)

Tải là khoảng 2.000 request mỗi giây vào `/api/version`, giữ tốc độ gần như cố định. Vòng lặp gọi `03` đúng luật, nhưng `03` xanh mà không tạo máy nào:

| Gọi lúc | Vòng lặp thấy | `03` đo lại | Kết quả |
|---|---|---|---|
| [18:26:03](https://github.com/TungLamisreal/proxmox_github_actions/actions/runs/53016756758) | 71% | 64% | Không tạo |
| [18:28:23](https://github.com/TungLamisreal/proxmox_github_actions/actions/runs/53017082571) | 67% | 66%, đã làm tròn | Không tạo |
| [18:30:47](https://github.com/TungLamisreal/proxmox_github_actions/actions/runs/53017423063) | 70% | 65% | Không tạo, lúc này bài thử đang được dừng |

897.628 request tải đều trả `200`, không request nào quá 1 giây.

*Nguyên nhân:* vòng lặp và `03` cùng dùng mốc 66%. Tải chỉ cần giảm vài phần trăm giữa hai lần đo là `03` bỏ qua, rồi vòng lặp đợi đủ 1 phút và gọi lại từ đầu. Hai lần đầu CPU giảm đúng lúc `03` chạy; nhiều khả năng vì `03` chạy trên CT120, cũng là máy tạo tải, nhưng chưa thử riêng. L5 không lộ lỗi này vì tải tạo ngay trong backend, giữ khoảng 75%.

*Đã chốt ngày 2027-01-01:* bỏ hẳn bước đo lại ở `03`.

| | Đo lại ở `03` | Không đo lại |
|---|---|---|
| Tải vọt lên rồi xuống ngay | Chặn | Vòng lặp đã chặn: lấy mức thấp nhất trong 1 phút |
| `03` xếp hàng lâu, tải giảm mất | Chặn | Hiếm: vòng lặp chỉ gọi khi không có workflow nào chưa xong |
| Tải dao động quanh 66% | Không bao giờ thêm máy | Thêm máy |
| Nếu quyết định sai | Khách chịu chậm | Dư một máy, `04` gỡ sau khoảng 10 phút |

Phương án không chọn: `03` đo lại bằng mốc 60%. Sửa được lỗi nhưng giữ thêm một mốc và một lần hỏi Prometheus mà gần như không có tác dụng.

`04` vẫn đo tải trước khi rút máy, vì bớt nhầm là làm chậm khách thật. Số máy tối đa, chỗ trống trên node, database và LB vẫn được `03` kiểm tra như cũ. Dòng log lúc đứng yên cũng đổi: câu cũ nói máy đủ tải kể cả khi CPU đã quá 66% mà chưa đủ 1 phút.

*Thứ tự triển khai:* vòng lặp đang cài trên CT120 còn gửi `check_load` cho `03`, GitHub sẽ từ chối input lạ. Merge xong phải chạy lại `deploy/autoscaler.yml` trước khi bật vòng lặp.

**Lần 2: thêm máy đạt, bớt máy chưa đạt** (31/12/2026, giờ UTC, sau PR 81)

| Lúc | Việc | Kết quả |
|---|---|---|
| 18:56 | Vòng lặp thấy 69%, gọi [`03`](https://github.com/TungLamisreal/proxmox_github_actions/actions/runs/53020953692) | Xanh, be-4 nhận request lúc 19:01:43, khoảng 5,5 phút |
| 19:04 | Dừng tải | 950.264 request tải đều `200`, 63 request quá 1 giây, chậm nhất 7,11 giây |
| 19:14 và 19:17 | Vòng lặp gọi `04` ([lần 1](https://github.com/TungLamisreal/proxmox_github_actions/actions/runs/53023496097), [lần 2](https://github.com/TungLamisreal/proxmox_github_actions/actions/runs/53023881779)) | Đỏ ở `drain`. `restore` chạy đúng, chưa xóa gì. Đỏ hai lần nên vòng lặp tự khóa `04` |

| Trung bình | 3 backend | Đang tạo máy | 4 backend |
|---|---|---|---|
| Request/giây | 1.955 | 1.360 | 1.764 |
| p95 | 30 ms | 65 ms, cao nhất 174 ms | 45 ms |
| CPU mỗi backend | 66–80% | 47–58% | 42–55% |
| CPU node1 | 77% | 83%, cao nhất 91% | 80% |
| CPU node2 / node3 | 39 / 42% | 40 / 41% | 31 / 32% |
| RAM cao nhất mỗi node, trên 7,5 GB | 4,6 GB | 4,8 GB | 4,6 GB |

Máy mới vào đúng node1, node bận nhất, vì `choose_nodes` xếp theo số máy đã thêm rồi tới RAM trống. CT120 vừa tạo tải vừa chạy `03` trên node1 nên số của node1 bị đội lên. Đổi cách chọn node là việc riêng, chưa duyệt.

*Nguyên nhân `04` đỏ:* trước khi xóa, `04` đợi tới khi LB không còn kết nối nào với máy đó. Từ khi có pool, backend giữ sẵn kết nối tới database, mà đường này đi qua HAProxy trên LB. Cả hai lần đều còn đúng một kết nối như vậy, `VIP:5432 ↔ be-4`. Nó đang rảnh nhưng bị đếm như một request dở. `05` và phần dọn của `03` dùng chung bước đợi này. CI không bắt được vì database trong test được gọi thẳng, không qua LB.

*Đã chốt ngày 2027-01-01:*

```
LB ngừng gửi request mới
   ▼
đợi request xong, tối đa 30 giây      bỏ qua kết nối tới cổng 5432
   ▼                  quá hạn ─→ không xóa, restore, đỏ
tắt êm app (docker stop, tối đa 40 giây)   gunicorn làm nốt việc dở trong 30 giây, pool đóng theo
   ▼
đòi không còn kết nối nào, kể cả database
   ▼                  quá hạn ─→ không xóa, restore, đỏ
hỏi app qua VIP ─→ delete
```

| Phương án | Vì sao không chọn |
|---|---|
| Đợi hơn 60 giây cho HAProxy tự cắt kết nối rảnh | Lần bớt máy nào cũng chậm thêm, và vẫn không phân biệt được kết nối rảnh với kết nối đang ghi |
| Chỉ bỏ qua cổng 5432, không tắt app | Khách bỏ đi giữa chừng thì request biến mất nhưng câu ghi vẫn có thể đang chạy |

- Docker mặc định chỉ đợi 10 giây rồi giết app, ngắn hơn 30 giây của gunicorn. Vì vậy role backend đặt `stop_timeout: 40`, `05` thay container cũng được hưởng. `drain.yml` ghi thẳng 40 giây trong lệnh, vì container tạo từ trước chưa có mức này.
- Máy đã bị xóa từ lần chạy dở trước thì bỏ qua bước tắt app, để bấm lại `04` vẫn làm tiếp được. Task này cần cả `ignore_errors`: playbook có `any_errors_fatal`, và Ansible 2.21.5 vẫn dừng nếu chỉ có `ignore_unreachable`. CI đã bắt được chỗ này.
- `restore` phải bật app trước khi LB gửi request, vì app có thể đã bị tắt.
- Giới hạn: giao dịch chạy quá 30 giây sau lệnh tắt sẽ bị cắt, PostgreSQL hủy phần chưa commit.

*Test:* `scaling.sh` cho database đi qua một LB như cụm thật. Một phiên khác khóa một dòng 30 giây, khách sửa dòng đó rồi bỏ đi sau 2 giây; rút máy xong thì dữ liệu phải có trong database. Sau đó bật lại app và cho nhận request. Commit đầu của nhánh chỉ có test, để CI cho thấy lỗi trước khi sửa.

*Chạy trên cụm thật ngày 2027-01-01:* chạy tay [`04`](https://github.com/TungLamisreal/proxmox_github_actions/actions/runs/53130519386) với `backend: 3`, `frontend: 3`, trong lúc laptop gửi 10 request mỗi giây qua VIP. Phải có tải thì be-4 mới giữ kết nối database: cụm vừa bật là 0, lúc bắt đầu `04` là 2.

| Việc | Kết quả |
|---|---|
| Cả lần chạy | Xanh, 2 phút 44 giây |
| Đợi request xong | Khoảng 1 giây, trần 30 giây |
| App tắt êm | Khoảng 2 giây, trần 40 giây |
| Terraform | Xóa 4 tài nguyên: container be-4 và ba mục firewall của nó |
| Request từ laptop, 7 phút | 4.201, 0 lỗi, trung vị 4 ms, p95 26 ms, chậm nhất 0,10 giây |
| Sau đó | 3 backend, 3 frontend, be-4 không còn trong Nginx của hai LB, Ceph `HEALTH_OK`, db-02 trễ 0 MB |

Tải nhẹ được gửi từ laptop thay vì CT120, để không đội CPU của node1. Ba node vẫn chung CPU vật lý với laptop, nên cách này không dùng để đo mức tải tối đa.

**Chưa kiểm chứng trên cụm thật:** `05` với bản sửa này; vòng lặp tự gọi `04` có `check_load`; câu ghi còn kẹt trong database lúc rút máy (mới thử trong CI).

### PR 14c: SSH thẳng vào IP riêng của node

**Trạng thái (2027-01-02):** [PR 83](https://github.com/TungLamisreal/proxmox_github_actions/pull/83) đã merge vào `rebuild`.

**Ví dụ lỗi:** `00` hỏi "máy gốc 9000 có đó không" bằng `qm config 9000`, gửi tới 192.168.150.49. Lệnh này chỉ thấy máy nằm trên chính node trả lời. 9000 ở node1, mà cả ba node cùng giữ .49:

```
CT120 ── qm config 9000 ──→ .49 ─┬─ node1 trả lời → thấy 9000, chạy tiếp
                                 ├─ node2 trả lời → "không có", workflow đỏ
                                 └─ node3 trả lời → "không có", workflow đỏ
```

Đo ngày 2027-01-01: node1 thấy, node2 và node3 báo lỗi. Hiện .49 đang do node1 trả lời, nhưng không có gì giữ cho nó đứng yên.

**Sửa:** lấy riêng phần này của PR 16 (siết quyền truy cập Proxmox) làm trước, vì `00`, `01`, `02`, `06` đều cần.
- `config/cluster.json` thêm `network.node_addresses`: node1 → .10, node2 → .11, node3 → .12.
- `run_on_host` trong `scripts/meowcloud/proxmox.py` SSH tới địa chỉ của node đầu danh sách. CT120 cũng nằm trên node1, nên không thêm điểm hỏng mới.
- `security.yml` đang tự tính ba IP này bằng `item + 9`; đổi sang đọc `cluster.json`.
- Web API vẫn dùng .49: node nào trả lời cũng chuyển được yêu cầu tới đúng node.

**Không làm ở đây:** token, TLS, gỡ key cũ. Ba việc đó ở lại PR 16.
**Test:** đích SSH là IP riêng của node đầu danh sách; `cluster.json` bị từ chối khi thiếu, thừa hoặc trùng địa chỉ node; `security.yml` thêm đúng mọi node trong `cluster.json`, kể cả khi có node thứ tư.

| Đã kiểm tra | Kết quả |
|---|---|
| `test_proxmox_host`, `test_cluster_config` trên laptop | 31 test đạt. Laptop không có `pytest` nên dùng bộ chạy tạm, kết quả chính thức là CI |
| CI của PR 83, gồm cả `test_security_playbook` | Xanh |
| SSH từ CT120 tới .10, .11, .12 bằng `id_ed25519_pve` | Đúng node1, node2, node3; chỉ node1 thấy 9000 |

Workflow `00` cũ vẫn gọi .49 cho tới khi được viết lại ở PR 15.
**Hoàn tác:** revert PR. Không đổi gì trên cụm.

### PR 15: Workflow 00

**Trạng thái (2027-01-02):** [PR 84](https://github.com/TungLamisreal/proxmox_github_actions/pull/84), đã merge vào `rebuild`. `00`, `01`, `03`, `04` đều xanh trên lab với bộ mới, xem [Kết quả lab](#kết-quả-lab-của-pr-15). Còn việc clone template mới sang node khác, chờ L6.

| Việc | Kiểm bằng gì | Đã chứng minh |
|---|---|---|
| Không đụng máy có sẵn, dọn đúng máy tạm | Chạy script build thật với `pct` giả, cho hỏng ở từng bước | Có, bằng lỗi giả lập |
| File nén cũ còn nguyên khi build hỏng | Như trên | Có, bằng lỗi giả lập |
| `check` và `verify` nêu đúng thứ thiếu | Unit test với API giả | Có |
| Grafana sai checksum không để lại file | Chạy `download.sh` với `curl` giả | Có |
| File Packer hợp lệ | `packer validate`, `packer fmt` trong CI | Có, CI xanh |
| Đổi tên file nén không thay máy | Terraform plan thật từ state mẫu, kèm một lần bỏ `ignore_changes` để chắc rằng phép thử bắt được lỗi | Có, trong CI và trên cụm thật: `01` không thay máy nào |
| Packer tạo được bộ template trên cụm thật | Lab, run 53265785613 | Có |
| Clone database sang node khác | Chỉ lab L6 mới trả lời được | **Chưa** |

**Lý do:** `00` tạo template cho mọi máy, nhưng đang là một job 90 phút với khoảng 200 dòng Bash trong YAML. Hỏng ở bước cuối thì phải làm lại từ đầu. Nó cũng không chịu chạy khi template cũ còn đó, mà không có bước nào xóa template cũ.

| | Bản ngắn (đề xuất) | Bản đầy đủ |
|---|---|---|
| Làm gì | Chia job, đưa Bash ra script có test, tạo bộ mới cạnh bộ cũ, còn một template app và một template database, cài sẵn Grafana, Loki, Alloy cho observer | Thêm: cài sẵn HAProxy, etcd, Patroni |
| Được gì | `00` dễ đọc, hỏng đâu chạy lại đó; `01` dựng từ đầu không phải tải Grafana 482 MB | Thêm: bớt vài gói nhỏ |
| Mất gì | `00` lâu hơn vì tải Grafana thay cho `01`, khoảng 18 phút ở tốc độ 0,44 MB/s | Sửa thêm nhiều role Ansible |

Chọn bản ngắn vì hệ thống đang chạy đúng mà không cần phần thêm. Phần thêm nằm ở mục [Mở rộng: template cài sẵn phần mềm](#mở-rộng-template-cài-sẵn-phần-mềm).

#### Ý chính: xây cạnh, không xóa trước

Sáu máy ứng dụng hiện là linked clone của 9100, nên không xóa 9100 được. Xóa hết rồi mới tạo lại cũng nguy hiểm: `00` mà đỏ thì `01` không còn gì để dựng lab. Trong 12 lần chạy gần nhất có 3 lần đỏ và 2 lần bị hủy. Vì vậy bộ mới dùng số mới:

| | Đang dùng | Bộ mới | Dung lượng bộ mới |
|---|---|---|---|
| App | 9100, 9101, 9102 | **9110** | khoảng 1,7 GiB |
| Database | 9001, 9002, 9003 | **9011** | khoảng 1,9 GiB |
| File nén trên `shared-fs` | `...-v2.tar.zst` | `...-v3.tar.zst` | khoảng 0,7 GiB |
| Máy gốc của database | 9000 | 9000, giữ nguyên | 0 |

Đã kiểm tra: hai số mới còn trống, Ceph còn 61 GiB dùng được.

```
branch PR 15      cluster.json ghi số MỚI ──→ chạy 00 từ branch này ──→ bộ mới nằm cạnh bộ cũ
branch rebuild    cluster.json ghi số CŨ  ──→ 01, 03 vẫn dùng bộ cũ, không bị gián đoạn
                                                   │ 00 xanh
                                                   ▼
                       merge PR 15 = chuyển sang bộ mới
                                                   │ L6 đạt
                                                   ▼
                       chủ repo tự xóa bộ cũ, giữ 9000
```

Chạy `00` **trước khi merge**, chọn đúng branch của PR. Nếu merge trước, `01` và `03` sẽ dừng với câu "Run workflow 00" cho tới khi `00` xanh. Hai workflow này dừng an toàn, nhưng không đáng để lab mất khả năng thêm máy trong lúc chờ.

**Hoàn tác:** chưa merge thì không có gì để hoàn tác, chỉ xóa bộ mới. Đã merge thì revert PR, số cũ quay lại và bộ cũ vẫn còn.

#### Đổi tên file nén làm `01` muốn thay máy

Terraform nhớ LB được tạo từ file `v2`. Khi `cluster.json` ghi `v3`, nó hiểu là phải xóa LB rồi tạo lại.

| Kiểm tra | Kết quả |
|---|---|
| Source provider 0.119.0 | `template_file_id` là `ForceNew`: đổi giá trị là thay máy. Sáu máy bị ảnh hưởng: 2 LB, observer, 3 tunnel |
| `plan_gate.py` với luật `no-delete` | Chặn plan đó, `01` đỏ trước khi đổi gì |

Vậy không mất máy, nhưng `01` sẽ không chạy được từ lúc merge tới `02` của L6. **Sửa:** thêm `operating_system[0].template_file_id` vào `ignore_changes` của ba loại máy này. Database và app đã làm như vậy với `clone`: template chỉ có ý nghĩa lúc máy được tạo. Đổi lại, máy đang chạy chỉ nhận file nén mới sau `02` rồi `01`.

Đây là đổi hành vi nên đi một commit riêng. CI chạy `tests/terraform_archive_change.py`: plan từ một state mẫu sau khi đổi tên file, và yêu cầu không có lệnh thay máy.

#### Một template cho mỗi loại

Chủ repo đề xuất ngày 2027-01-01. Hiện có ba bản mỗi loại, nhưng cụm chỉ dùng một phần:

| Template | Ai đang dùng | Vì sao một bản là đủ |
|---|---|---|
| App | Cả sáu máy clone từ 9100. 9101 và 9102 không có máy nào | Ổ gốc nằm trên Ceph nên node nào cũng đọc được. be-2, be-3 đang chạy như vậy |
| Database | 9002, 9003. 9001 không có máy nào | `01` đã đòi đủ ba node mới chạy, và máy database là bản chép đầy đủ nên tạo xong không cần template nữa |

Cả hai template được tạo ở node đầu danh sách, nhưng **không gắn với node đó**: `01` và `03` hỏi cụm xem template đang ở đâu rồi clone từ đấy. App đã làm vậy; PR này làm giống thế cho database, thay cho bảng node → VMID trong `cluster.json`. Nhờ vậy dời template sang node khác, hoặc cụm có 5–7 node, đều không phải sửa code.

 Clone sang node khác: app đang chạy thật; database đã thấy trong source provider 0.119.0 (ổ dùng chung thì clone thẳng sang node đích), **chưa chạy thật**, L6 sẽ thử.

**Khi một node chết**, web vẫn chạy bằng máy ở hai node còn lại, nhưng `03` chưa thêm máy được. Số bản template không đổi được điều này:

| Node chết | `03` dừng ở đâu |
|---|---|
| node2 hoặc node3 | Bước kiểm tra database: nó đòi đủ hai database trả lời, mà một cái nằm trên node vừa chết |
| node1, CT120 chưa chuyển đi | Không có nơi chạy |
| node1, CT120 và observer đã sang node khác | Bước kiểm tra LB (LB-1 ở node1), rồi tới Terraform: nó phải đọc be-1 và fe-1 trên node đã chết nên `plan` lỗi |

Suy ra từ code và source provider, chưa tắt node để thử.

**Khi chủ repo bật HA (`started`) cho máy quan trọng:**

| Máy | Trạng thái HA | Lý do |
|---|---|---|
| CT120, observer | `started` | Chỉ có một bản, không có máy thay. Mỗi lần chỉ hai máy khởi động lại nên SSD chịu được |
| Template 9110 | `stopped` | Template không khởi động được nên không dùng `started`. `stopped` vẫn cho HA chuyển file cấu hình sang node khác, không tốn SSD |
| db-01, db-02 | giữ `ignored` | Patroni đã tự chuyển máy chính. Nếu cũng `started` thì observer **không còn chỗ để sang**: luật `meow-etcd-voter-spread` cấm ba máy này chung node, mà mất một node chỉ còn hai node, mỗi node đã có một database |
| LB-1, LB-2 | giữ `ignored` | Keepalived đã chuyển VIP |

- HA bỏ qua máy `ignored` khi tính luật "không chung node", nên observer chuyển được khi hai database ở `ignored`. Đã đọc trong source HA trên node1, chưa thử thật.
- Đánh đổi: observer sang chung node với một database. Node đó chết tiếp thì mất hai trong ba phiếu etcd.
- Node đang giữ máy `started` mà mất liên lạc với cụm khoảng một phút thì tự khởi động lại, kéo theo mọi máy trên node đó.
- **Cụm từ 5 node trở lên:** observer còn node trống để sang, nên database có thể để `started`. Vẫn một template mỗi loại, vì node nào cũng đọc được ổ gốc trên Ceph.
- PR 15 không đổi trạng thái HA nào. Chủ repo tự đổi trên giao diện Proxmox sau khi `00` tạo xong 9110.

#### Sơ đồ job

```
check ──→ archives ──→ app-template ──→ database-template ──→ verify ──→ summary
chỉ đọc   base, LB,     9110             9011                  hỏi đúng
          observer,                                            những gì 01
          tunnel                                               sẽ hỏi
          ~7 phút       ~2 phút          ~3 phút
```

Thời gian lấy từ lần chạy xanh ngày 2026-11-01. Lần đó tạo sáu template, mất 21 phút.

| Job | Làm gì | Dừng khi |
|---|---|---|
| `check` | Hỏi cả cụm qua API `/cluster/resources`, không hỏi riêng node nào | Có node offline, Ceph không khỏe, thiếu 9000 hoặc file Debian gốc, số mới đã có máy, còn sót máy build 997, thiếu Packer hoặc key |
| `archives` | Tạo bốn file nén | Cài đặt lỗi, hoặc máy chứa phần mềm không thuộc vai trò của nó |
| `app-template` | Tạo 9110 | 9110 đã tồn tại, hoặc cài đặt lỗi |
| `database-template` | Chép 9000 thành 9011 rồi cài Docker | 9011 đã tồn tại, hoặc cài đặt lỗi |
| `verify` | Template app, template database, đủ file nén, 9000 còn nguyên | Thiếu bất kỳ thứ gì |

`verify` gọi chung hàm với bước kiểm tra đầu của `01`. Như vậy `00` xanh nghĩa là `01` chấp nhận bộ template đó, không có hai định nghĩa "template tốt" lệch nhau.

#### File

| File | Thay đổi |
|---|---|
| `.github/workflows/00-build-golden-images.yml` | Viết lại, chỉ điều phối. Secret qua `env`, `permissions: contents: read`, giữ concurrency group |
| `scripts/build_templates.py` | Mới. Hai lệnh `check` và `verify` |
| `scripts/meowcloud/proxmox.py` | `check_templates` chuyển từ `provision_preflight.py` ra chỗ dùng chung |
| `packer/lxc-archives.pkr.hcl` | Gộp `lxc-base` và `lxc-roles`, vì cả hai cùng làm "tạo máy tạm, cài, nén, xóa máy tạm" |
| `packer/scripts/build-archives.sh` | Đổi tên từ `build-role-archives.sh`, tạo cả bốn file |
| `packer/scripts/build-container.sh` | Mới. Phần chung của hai script build: tạo máy, chạy script trong máy, dọn khi hỏng |
| `packer/scripts/21-observer-packages.sh` | Cài thêm Grafana, Loki, Alloy, để ở trạng thái tắt |
| `monitoring/grafana/download.sh` | Tách phần tải từ `install.sh`, dùng chung cho Packer và `01`, để link, phiên bản và checksum chỉ ghi một nơi |
| `packer/lxc-app-template.pkr.hcl`, `packer/scripts/build-app-template.sh` | Thay `lxc-docker.pkr.hcl`; phần lệnh dài chuyển sang script để test được |
| `packer/db-kvm.pkr.hcl` | Ba khối giống nhau còn một |
| `packer/scripts/10-preload-web-images.sh` | Bỏ `db_primary` ghi cứng trong `/health` |
| `config/cluster.json`, `scripts/meowcloud/config.py` | Số mới, tên file mới, số máy gốc, số máy build, tên file Debian gốc. Trùng VMID thì từ chối |
| `terraform/platform/` | `ignore_changes` như trên; hai máy database clone từ cùng một template, node của nó do `01` truyền vào |
| `ci.yml` | Thêm job `packer` |

- **Packer tự đọc `cluster.json`** bằng `jsondecode(file(...))`, giống Terraform. Khác một điểm: trong Packer, `file()` tính đường dẫn từ thư mục chứa file `.pkr.hcl`, nên không ghép `path.root`. Nhờ vậy .49 không còn nằm trong bốn file, và YAML không phải truyền VMID.
- **Key:** SSH vào Proxmox dùng `id_ed25519_pve`. `id_ed25519` chỉ còn để vào máy build database và làm public key trong template app.
- **File nén:** ghi vào `.staging` rồi `mv`, cho cả base. Trước đây base ghi thẳng vào tên cuối, đứt giữa chừng là còn lại file hỏng.
- **Phiên bản:** ghim plugin Proxmox `= 1.2.4`, CI dùng Packer 1.16.2, đúng bản trên CT120. Bỏ `apt-get install` ở mỗi lần chạy.
- **Grafana, Loki, Alloy:** `01` đã có sẵn phép kiểm tra "cài rồi thì bỏ qua", nên không phải sửa role. Cấu hình, mật khẩu và dữ liệu vẫn do `01` đưa vào. Observer đang chạy không bị đụng tới.
- **`cloudflared` vẫn tải bản `latest`.** Ghi nhận, chưa sửa trong PR này.

#### Xử lý lỗi

| Job | Thay đổi gì | Lỗi có thể gặp | Phát hiện bằng gì | Phương án | Tự động hay thủ công |
|---|---|---|---|---|---|
| `check` | Không | Node offline, thiếu máy gốc, số đã dùng, còn máy build | API của cụm | Fail-closed, in tên và node của từng máy vướng | Thủ công |
| `archives` | Máy tạm 997, file `v3` | Tải gói lỗi, sai vai trò | Mã lỗi, `40-image-role-gate.sh` | Bù trừ: xóa đúng máy tạm do lần này tạo. File cuối chưa bị đụng | Tự động, rồi bấm "Re-run failed jobs" |
| `app-template` | Máy 9110 | Cài đặt lỗi | Mã lỗi | Bù trừ: xóa 9110 nếu lần này tạo ra và nó chưa thành template | Tự động, rồi bấm "Re-run failed jobs" |
| `database-template` | Máy 9011 | Cài đặt lỗi | Mã lỗi của Packer | Bù trừ: Packer tự xóa máy build của nó | Tự động, rồi bấm "Re-run failed jobs" |
| Mọi job build | Như trên | Bị hủy hoặc mất kết nối nên không kịp dọn. Script trên node1 có thể vẫn chạy tiếp một lúc | Job chạy lại thấy số đã tồn tại | Fail-closed, nêu đúng số và node | Thủ công: xóa máy đó |
| `verify` | Không | Thiếu hoặc sai template | Cùng hàm với `01` | Fail-closed, chưa merge nên `01`, `03` vẫn dùng bộ cũ | Thủ công |

- Không bao giờ tự xóa hay lặng lẽ dùng lại một template đã có.
- "Re-run failed jobs" chạy lại đúng commit cũ. Nếu phải sửa code thì là một lần chạy mới từ đầu: `check` sẽ dừng và liệt kê template mới đã tạo để chủ repo xóa.
- File `v3` không cần xóa tay, lần sau ghi đè bằng `mv`.

#### Test

| Test cũ, so chuỗi trong YAML | Test mới |
|---|---|
| `test_00_builds_db_one_by_one_with_fail_fast_and_acceptance` | `verify` đỏ khi thiếu một template; `summary` đỏ khi có job lỗi |
| `test_00_refuses_existing_templates_instead_of_auto_deleting` | `check` dừng với từng số đã tồn tại và không gửi lệnh ghi nào |
| `test_workflow00_never_destroys_templates_directly` | Chạy script build với `pct` giả: chỉ xóa máy do lần này tạo, không xóa máy có sẵn hay template |
| `test_markers_consistent` | Template mang marker sai bị từ chối; `packer validate` với marker lấy từ một nơi |
| `test_packer_hcl_inline_strings_have_balanced_quotes` | `packer validate` trong CI |
| `test_db_builder_quiesces_apt_timers_inside_disposable_clone`, phần kiểm tra base trong `test_main_legacy_service_contamination_removed` | Giữ ý, trỏ sang file mới |

Các nhánh lỗi phải có test: thiếu máy gốc, số đã có máy, còn 997, trùng VMID, sai marker, không tìm thấy template database, template đã chuyển sang node khác thì vẫn nhận, node offline, cài đặt lỗi giữa chừng, checksum Grafana sai, có sẵn Grafana thì không tải lại.

#### Chạy thử trên lab

`00` chạy được khi lab đang bật, vì chỉ có một máy build tại một thời điểm và nó nhỏ: 1 GB cho container, 512 MB cho máy database (mặc định của Packer, máy gốc 2 GB nhưng bản build không kế thừa). Mỗi node đang còn khoảng 3,4 GB.

| Bước | Việc | Mong đợi |
|---|---|---|
| 1 | Chủ repo xem dải DHCP trên máy Firewall | Dải này không chứa IP tĩnh của lab. Máy build xin IP qua DHCP, trùng với LB hoặc backend thì dịch vụ hỏng |
| 2 | Vòng lặp autoscale tắt, Ceph `HEALTH_OK`, không workflow nào đang chạy | Đúng cả ba |
| 3 | Chạy `00`, chọn branch của PR 15 | Xanh, khoảng 30–40 phút, trong đó khoảng 18 phút tải Grafana |
| 4 | Xem danh sách máy, hỏi web qua VIP | Có 9110 và 9011, sáu template cũ còn nguyên, web trả lời bình thường |
| 5 | Merge, chạy `01` | Không máy nào bị thay |
| 6 | Chạy `03` thêm một backend, rồi `04` bớt lại | Máy mới là clone của 9110 |

**Dừng và hủy lần chạy nếu:** Ceph rời `HEALTH_OK`, một node còn dưới 1 GB RAM, hoặc VIP không trả lời. Không hạ bộ nhớ của Ceph để lấy chỗ. Mỗi lần chạy cần duyệt riêng.

**Bước 2, chỉ đọc.** Chạy trên CT120:

```bash
systemctl is-active meowcloud-autoscaler.service
ssh -i ~/.ssh/id_ed25519_pve root@192.168.150.10 'ceph health; pvesh get /cluster/resources --type vm --output-format json' | grep -oE 'HEALTH_[A-Z]+|"vmid":(997|9110|9011)\b'
```

Mong đợi: `inactive` và `HEALTH_OK`, không có dòng `"vmid"` nào. Có dòng đó nghĩa là số đã bị dùng, `00` cũng sẽ dừng và nêu tên máy.

**Bước 3, tạo template.** Chạy trên laptop:

```powershell
E:/tools/gh/bin/gh.exe workflow run 00-build-golden-images.yml --ref rebuild-template-workflow
```

Mong đợi: sáu job xanh. Job nào đỏ thì đọc dòng `[STOP]` trước, rồi bấm "Re-run failed jobs".

**Cách dừng:** bấm "Cancel workflow" trên GitHub. Sau đó xem 997, 9110, 9011 còn sót trên Proxmox không. Máy `9110` hoặc `9011` chưa có biểu tượng template là máy dở, xóa được. Nếu 997 vẫn đang chạy lệnh thì chờ nó dừng hẳn rồi mới xóa.

**Bước 4, kiểm tra.** Trên CT120:

```bash
ssh -i ~/.ssh/id_ed25519_pve root@192.168.150.10 'pvesh get /cluster/resources --type vm --output-format json' | grep -oE '"vmid":(9110|9011|910[0-2]|900[0-3])\b' | sort -u
curl -s -o /dev/null -w '%{http_code}\n' http://192.168.150.100/
```

Mong đợi: chín số (hai mới, sáu template cũ, máy gốc 9000) và `200`.

#### Kết quả lab của PR 15

[Run 53265785613](https://github.com/TungLamisreal/proxmox_github_actions/actions/runs/53265785613), ngày 2027-01-02, branch của PR 15, commit `e7e608d`. Sáu job xanh ngay lần đầu, mất 19 phút.

| Job | Thời gian |
|---|---|
| `check` | 20 giây |
| `archives` | 10 phút 54 giây |
| `app-template` | 2 phút 37 giây |
| `database-template` | 4 phút 19 giây |
| `verify` | 18 giây |

Ước tính trước đó là 30–40 phút vì tính Grafana tải ở 0,44 MB/s. Lần này cả image observer, gồm tải Grafana, Loki và Alloy, xong trong khoảng 4 phút. Tốc độ mạng mỗi lần mỗi khác.

| Bước | Kết quả |
|---|---|
| 1. DHCP | pfSense cấp .30 đến .45, không chứa IP tĩnh nào trong `cluster.json` |
| 2. Điều kiện trước khi chạy | Đạt: vòng lặp tắt, `HEALTH_OK`, không workflow nào chạy, ba số 997, 9110, 9011 còn trống |
| 3. Trong lúc chạy | Mọi lần hỏi đều thấy web trả 200 và Ceph `HEALTH_OK`; RAM còn ít nhất của một node là 2882 MB |
| 4. Sau khi chạy | Có 9110 và 9011 ở node1, sáu template cũ và 9000 còn nguyên, 15 máy vẫn chạy, không còn 997 và file tạm |
| 5. Merge rồi chạy `01`, [run 53269249483](https://github.com/TungLamisreal/proxmox_github_actions/actions/runs/53269249483) | Xanh, 6 phút. Terraform: tạo 0, xóa 0, sửa tại chỗ 2. 15 máy không máy nào bị thay hay khởi động lại. Web: 416 lần hỏi, không lỗi |
| 6a. `03` tăng lên 4 backend, [run 53270321142](https://github.com/TungLamisreal/proxmox_github_actions/actions/runs/53270321142) | Xanh, gần 3 phút. Ổ của be-4 là linked clone của 9110, xem bằng `rbd info`. 40 request chia 11, 10, 9, 10 cho bốn backend. API: 211 lần hỏi, không lỗi |
| 6b. `04` giảm về 3 backend, [run 53271740713](https://github.com/TungLamisreal/proxmox_github_actions/actions/runs/53271740713) | Xanh, 2 phút 30 giây. be-4 và ổ của nó đã xóa, file số máy ghi lại 3 và 3. API: 183 lần hỏi, không lỗi |

Hai chỗ `01` sửa là ballooning của db-01 và db-02 (`balloon: 1536`), từ branch `rebuild-db-ballooning` đã merge trước đó, không liên quan template. Proxmox đang để ở trạng thái chờ, có hiệu lực khi VM tắt hẳn rồi bật lại.

**Chưa chứng minh:** clone từ 9110 và 9011 sang node khác. be-4 được đặt ở node1, cùng node với 9110. L6 dựng lại từ đầu sẽ thử. Bộ template cũ giữ tới khi L6 đạt.

File nén `v3`: base 166 MB, LB 172 MB, tunnel 186 MB, observer 862 MB (bản `v2` là 214 MB, tăng vì có Grafana, Loki, Alloy). Cả bốn khoảng 1,4 GB, gấp đôi ước tính 0,7 GiB ở bảng trên; `shared-fs` còn 61 GB trước khi chạy.

**Xong khi:** CI xanh có `packer validate`, mọi nhánh lỗi trên có test, `00` xanh trên lab và `01` không thay máy nào.

**Thứ tự commit:** số máy gốc và kiểm tra trùng vào `cluster.json` → script Python và test → gộp file Packer → cài sẵn Grafana, Loki, Alloy → workflow mới → `ignore_changes` → bỏ `db_primary` → số mới → tài liệu.

### PR 16: Siết quyền truy cập Proxmox

**Lý do:** mọi workflow đang dùng token `root@pam`, tắt kiểm tra TLS và tin host key lạ ở lần đầu; key cũ vẫn vào được root của cả ba node.

**Bốn phần, mỗi phần một commit**

| Phần | Thay đổi | Cách thử |
|---|---|---|
| 1 | Gỡ key cũ `id_ed25519` khỏi Proxmox, chỉ còn `id_ed25519_pve`. Không đổi code | Key cũ bị từ chối, key mới vào được cả ba node |
| 2 | Đầu mỗi job chọn một node còn dùng được. SSH chỉ tin host key trong `config/known_hosts`. Bỏ khối `ssh` của Terraform | Unit test, và CI dựng sshd thật: host key sai thì dừng |
| 3 | Bật kiểm tra TLS ở `proxmox.py`, Packer và hai root Terraform. CT120 tin CA của PVE | CI dựng server HTTPS giả: CA lạ hoặc sai tên thì dừng, token chưa bị gửi đi |
| 4 | User `meowcloud@pve` và token riêng, bỏ mặc định `root@pam!iac-token` | Lab: LXC tạm 998 và một bản clone của 9011 |

**Chọn node**

```
Đầu mỗi job: node1 dùng được? ─có─→ cả job dùng node1
                  │ không
             node2 ... node cuối ─không─→ dừng, chưa đổi gì
```

- Dùng được nghĩa là: web service trả lời với chứng chỉ đúng, SSH vào được với host key đúng, và node còn trong nhóm đa số (quorum).
- Danh sách lấy từ `cluster.json`. Thêm node thì thêm địa chỉ ở đó và host key trong `config/known_hosts`.
- Không dùng `pve_api` (`.49`): chứng chỉ của node không có địa chỉ này, và cả ba node đang cùng giữ nó. Địa chỉ này vẫn phục vụ web Proxmox qua Cloudflare.
- Không dùng chứng chỉ tự cấp: chứng chỉ mặc định của từng node được Proxmox tự gia hạn, và vẫn do CA cũ ký.

**Kết quả khảo sát, 2027-01-02**

- `authorized_keys` là một file chung trong `/etc/pve`. Workflow dùng key cũ lần cuối ngày 2026-12-27 lúc 04:11; sau đó `00`, `01`, `02`, `06` đều đã xanh với key mới.
- Theo mã nguồn Proxmox 9.2.21, token `root@pam!...` không được coi là `root@pam`, nên workflow vốn không dùng quyền riêng của root. `nesting` trên LXC unprivileged chỉ cần `VM.Allocate`. Chưa thử trên LXC thật.
- Provider `bpg/proxmox` 0.119.0 chỉ dùng SSH cho idmap, upload file và nhập đĩa; repo không dùng cái nào.

**Xử lý lỗi**

| Job | Thay đổi gì | Lỗi có thể gặp | Phát hiện bằng gì | Phương án | Tự động hay thủ công |
|---|---|---|---|---|---|
| Gỡ key cũ | `authorized_keys` chung | Xóa nhầm dòng | Key mới không vào được | Rollback từ bản sao | Thủ công |
| Bước chọn node | Không | Một node chết, sai host key hoặc sai chứng chỉ | Cảnh báo trong log | Dùng node kế tiếp | Tự động |
| Bước chọn node | Không | Không node nào dùng được | Job đỏ trước khi đổi gì | Fail-closed | Thủ công |
| Mọi job | Như cũ | Node đã chọn chết giữa chừng | Job đỏ | Như bảng lỗi của từng workflow, rồi chạy lại | Thủ công |
| Mọi job | Không | CT120 chưa tin CA của PVE | Bước chọn node báo `certificate verify failed` cho cả ba node | Fail-closed, cài CA rồi chạy lại | Thủ công |
| `01`, `03` apply | VM, LXC, firewall | Token thiếu quyền, lỗi 403 | Terraform báo lỗi | Fail-closed, giữ state, bổ sung đúng quyền thiếu. `03` vẫn tự dọn máy vừa tạo | Thủ công; `03` dọn tự động |
| `00` database | Template 9011 | Lỗi 403 khi clone hoặc chuyển thành template | Packer đỏ | Xóa máy dở sau khi kiểm tra | Thủ công |

**Giới hạn**

- CT120 vẫn giữ key SSH root vào Proxmox vì `00`, HA và phần dọn đĩa cần nó. Token mới giảm thiệt hại khi lộ token, không giảm khi mất CT120. PR 16c xử lý phần này.
- Packer không có tùy chọn kiểm tra host key cho hai bản build LXC. Bước chọn node đã kiểm tra node đó ngay trước khi build, nhưng kết nối của Packer thì không được kiểm tra. Hai bản build không gửi secret.
- Token mới vẫn xóa được mọi máy trừ CT120 và 9000, kể cả các template. Muốn hẹp hơn phải cấp quyền theo từng số máy, mà Proxmox lại xóa quyền đó mỗi lần máy bị xóa.
- Mất một node thì `00`, `01`, `03` vẫn dừng vì cần đủ node (xem mục thêm máy khi đang thiếu một node).

**Chủ repo tự làm:** gỡ key cũ, so fingerprint trên console, cài CA của PVE vào CT120, tạo user, token và GitHub secret. Lệnh ở mục [Chuẩn bị L6](#chuẩn-bị-l6-làm-một-lần).

**Tách ra**

- PR 16b: host key của máy khách (Ansible, `app_database.py`), làm trước L6.
- Nhóm luật firewall của Proxmox: ghi thành tài liệu ở PR 17, vì để Terraform quản lý thì token cần `Sys.Modify` trên cả cụm.
- Ba node cùng giữ `.49`: firewall của node không có luật cho VRRP. Thêm một luật, chủ repo duyệt riêng.

**Xong khi:** CI xanh, mọi nhánh lỗi trên có test bằng lỗi giả lập, và lệnh cho L6 đã soạn.

### PR 16c: Bỏ SSH root vào Proxmox

**Lý do:** sau PR 16, token chỉ có quyền tối thiểu nhưng CT120 vẫn giữ một key vào root của cả ba node. Ai chiếm được CT120 thì bỏ qua token và dùng key đó. PR này làm cho workflow không cần key nữa, để chủ repo gỡ nó sau L6.

```
Trước:  workflow ─ API, token tối thiểu ─→ Proxmox
                 └ SSH root ────────────→ cả ba node

Sau:    workflow ─ API, token tối thiểu ─→ Proxmox
                 └ SSH guest key ───────→ chỉ container đang dựng
```

**Việc nào đang dùng SSH root, và thay bằng gì**

| Việc | Trước | Sau |
|---|---|---|
| Kiểm tra quorum khi chọn node | `pvesh get` | `GET /cluster/status` |
| `06` xem ba thành viên etcd ở ba node | `pvesh get` | `GET /cluster/resources` |
| `01`, `02` thêm và gỡ luật HA | `pvesh create`, `delete` | `POST`, `DELETE /cluster/ha/...` |
| `02` liệt kê và gỡ tham chiếu đĩa hỏng | `rbd ls`, `pvesh set` | Danh sách của storage, `PUT .../config` |
| `00` dựng 4 archive và template 9110 | `pct` trên node, qua Packer | API tạo container, SSH thẳng vào container, upload archive qua API |

Hai file Packer của LXC dùng nguồn `null`, tức là chỉ mượn Packer để chép file và chạy lệnh qua SSH. Chúng và ba script `build-*.sh` được thay bằng `scripts/build_containers.py`. Packer vẫn dựng template database.

**`00` dựng một archive**

```
API tạo 997, kèm guest key ─→ đọc fingerprint SSH trong log tạo máy ─→ bật, chờ IP
   ─→ SSH host key đúng fingerprint? ─không─→ xóa 997, dừng
              │ có
   chạy script ─→ role gate ─→ dọn sạch rồi tar về CT120 trong một phiên SSH ─→ upload kèm SHA-256 ─→ xóa 997
```

- Proxmox tạo host key cho container và in fingerprint vào log. Runner đọc log đó qua TLS, nên biết chắc đang SSH vào đúng container vừa tạo.
- Dọn dẹp và đóng gói nằm trong một phiên SSH, vì bước dọn xóa host key nên không mở phiên mới được.
- Archive không chứa `/root/.ssh`. Template 9110 chỉ chứa guest key như trước.

**Hai quyền thêm cho token**

| Quyền | Ở đâu | Để làm gì | Không cho phép |
|---|---|---|---|
| `Sys.Console` | `/`, không lan xuống dưới | Proxmox đòi quyền này khi ghi cấu hình HA | Mở shell của node: shell cần quyền này ở `/nodes/<node>` |
| `Datastore.AllocateTemplate` | `shared-fs` | Upload archive | Xóa ổ đĩa, backup |

**Xử lý lỗi**

| Job | Thay đổi gì | Lỗi có thể gặp | Phát hiện bằng gì | Phương án | Tự động hay thủ công |
|---|---|---|---|---|---|
| `00` archives | 997, file archive | Số 997 đã có máy | API từ chối tạo | Fail-closed, không đụng máy đó | Thủ công |
| `00` archives, app-template | 997 hoặc 9110 | Script lỗi, không có IP, sai host key | Job đỏ | Bù trừ: xóa đúng container vừa tạo | Tự động |
| `00` archives | File archive | File hỏng khi truyền | Proxmox so SHA-256 trước khi ghi | Fail-closed, file cũ còn nguyên | Tự động |
| `00` archives | File archive | Node lỗi đúng lúc ghi vào `shared-fs` | Task upload báo lỗi | File cũ đã mất. Chạy lại `00` | Thủ công |
| `00` app-template | 9110 | Không thành template trong 2 phút | Job đỏ | Bù trừ: xóa 9110 | Tự động |
| `00` cả hai | Container dở | Không xóa được | Log nêu số máy | Xóa tay | Thủ công |
| `01` HA | Cấu hình HA | 403 hoặc ghi không dính | Đọc lại sau khi ghi | Fail-closed, chạy lại được | Thủ công |
| `02` gỡ tham chiếu đĩa | Cấu hình 271, 272 | 403, hoặc đĩa chưa bị gỡ | Đọc lại cấu hình | Fail-closed, không thử destroy lần hai | Thủ công |

**Giới hạn**

- Trước đây archive được ghi ra file tạm rồi đổi tên. API chỉ ghi đè, không đổi tên được, nên lỗi đúng lúc ghi làm mất file cũ. File này dựng lại được bằng `00`.
- CT120 vẫn giữ token, guest key và mật khẩu Vault. Chiếm được CT120 vẫn xóa được máy của lab, nhưng không còn vào được root của Proxmox, CT120 và 9000 không bị token sửa.
- API ẩn ổ đĩa của máy mà token không có quyền. Với token này chỉ có 120 và 9000, cả hai không thuộc lab.
- Playbook cài bộ chuyển log firewall của node (`security_install_pve_forwarders`, mặc định tắt) vẫn cần SSH root. Chủ repo tự chạy với key của mình qua `-e security_pve_key=...`; không workflow nào gọi nó. `config/known_hosts` chỉ còn phục vụ playbook này.

**Cách thử:** unit test với API và SSH giả cho mọi nhánh lỗi ở bảng trên. CI chạy `00` thật trên container Debian có systemd, với API Proxmox giả: dựng đủ 4 archive, khởi động máy từ archive vừa dựng, rồi dựng template app. Quyền của token và LXC thật chỉ thử được ở L6.

**Xong khi:** `git grep` không còn SSH root trong workflow và script, CI xanh, lệnh L6 đã cập nhật. Gỡ key `github-runner@pve` là bước cuối của L6.

### PR 16b: Kiểm tra SSH host key của máy khách

**Lý do:** Ansible và `app_database.py` đang tắt kiểm tra host key, nên máy nào trả lời ở IP của be-4 cũng được coi là be-4 và nhận cấu hình, mật khẩu.

Hai loại key khác nhau: **guest key** là một key chung của CT120 để vào mọi máy, giữ nguyên. **Host key** là key riêng của từng máy để chứng minh nó là ai, PR này bắt đầu kiểm tra.

```
Terraform sắp tạo be-4 ─→ xóa host key cũ của IP đó
        ↓
SSH lần đầu (cùng lượt 01 hoặc 03) ─→ ghi key vào /opt/meowcloud-iac/state/known_hosts
        ↓
Các lần sau ─→ key khớp? ─có─→ chạy tiếp
                    └─không─→ dừng, chưa gửi gì
```

**Vì sao không lấy key từ Proxmox:** Proxmox ghi fingerprint vào log khi tạo LXC từ archive nhưng không ghi khi clone, nên backend và frontend không có nguồn. Với VM, token cần `VM.GuestAgent.FileRead`, đọc được mọi file trong VM database.

**Thay đổi**

| File | Việc |
|---|---|
| `scripts/meowcloud/runner.py` | Nơi duy nhất khai báo file key và tùy chọn SSH |
| `scripts/meowcloud/inventory.py`, `scripts/app_database.py` | Dùng tùy chọn đó thay cho phần tắt kiểm tra |
| `ansible/ansible.cfg` | Bật kiểm tra. Inventory khác không có tùy chọn trên thì SSH từ chối máy lạ |
| `scripts/forget_host_keys.py` | Xóa key cũ của đúng những máy sắp tạo |
| `scripts/terraform_apply.sh` | Gọi script trên, sau khi plan được duyệt và trước khi apply |

- `StrictHostKeyChecking=accept-new`: máy chưa biết thì ghi lại, key đổi thì từ chối. Máy đã biết mà chỉ đưa key loại khác (ecdsa) cũng bị từ chối, đã thử với SSH client thật.
- `02` và `04` không cần sửa: key của máy đã xóa nằm lại vô hại, và bị xóa trước lần tạo kế tiếp.

**Xử lý lỗi**

| Job | Thay đổi gì | Lỗi có thể gặp | Phát hiện bằng gì | Phương án | Tự động hay thủ công |
|---|---|---|---|---|---|
| Mọi job dùng Ansible hoặc SQL | Không | Key của máy cũ bị đổi | `Host key verification failed`, `app_database.py` nêu tên máy | Fail-closed. Chủ repo kiểm tra máy rồi mới xóa key cũ | Thủ công |
| `01`, `03` apply | `known_hosts` | File hỏng (ví dụ mất điện khi đang ghi) hoặc không ghi được | Job đỏ trước khi apply | Fail-closed, chưa đổi hạ tầng | Thủ công |
| `01`, `03` apply | `known_hosts`, máy mới | Apply hỏng sau khi đã xóa key cũ | Terraform báo lỗi | Như bảng lỗi của `terraform-apply`. Lần SSH sau ghi key lại | Tự động |
| Mọi job | Không | Mất `known_hosts` | Không báo | Mọi máy được ghi lại như lần đầu | Tự động |

**Khi workflow báo `Host key verification failed`,** chủ repo làm tay. Máy do `01`, `03` tạo lại thì không gặp lỗi này. Ví dụ với be-4 (máy 154, `.104`):

1. Xem key thật, trên node đang giữ máy đó. VM database thì dùng `qm guest exec 271 --` thay cho `pct exec 154 --`:

```bash
pct exec 154 -- ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub
```

2. Xem key mà máy ở IP đó đang đưa ra, trên CT120:

```bash
ssh-keyscan -t ed25519 192.168.150.104 2>/dev/null | ssh-keygen -lf -
```

3. Hai fingerprint giống nhau thì xóa key cũ trên CT120 rồi chạy lại workflow. **Khác nhau thì dừng,** không xóa key: máy khác đang dùng IP đó, tìm máy trùng IP trước.

```bash
ssh-keygen -R 192.168.150.104 -f /opt/meowcloud-iac/state/known_hosts
```

**Giới hạn**

- Lần SSH đầu tiên phải tin. Mạng `192.168.150.0/24` là mạng ảo VMnet3 trong laptop, và `ipfilter` chặn máy khách lấy IP của máy khác, nên chỉ còn laptop, pfSense và ba node làm được việc đó.
- Các máy đang chạy được ghi key ở lần SSH đầu sau khi merge. L6 dựng lại tất cả.
- Chưa chứng minh: VM database không đổi host key sau lần SSH đầu. Cloud-init có thể sinh lại key khi cấu hình cloud-init của VM thay đổi. L6 kiểm tra bằng cách khởi động lại.

**Cách thử:** unit test cho việc xóa đúng key và cho thông báo lỗi. CI chạy Ansible và `app_database.py` với SSH server thật: máy mới, key đổi, key loại khác, máy được tạo lại. CI chạy action `terraform-apply` và xem nó chỉ xóa key của máy sắp tạo.

**Xong khi:** `git grep StrictHostKeyChecking=no` không còn kết quả ngoài `docs/`, CI xanh, L6 có bước kiểm tra key.

### PR 17: Dọn dẹp và tài liệu

**File:** các ứng viên xóa trong DESIGN.md, playbook cũ chỉ còn gọi role, `README.md` (tiếng Anh), `docs/`.
**Nội dung README bắt buộc:** kiến trúc, cách demo, bằng chứng, giới hạn. Một giới hạn cần nêu: autoscale chạy theo sự kiện, không tự thay máy chết như AWS Auto Scaling Group.
**Test:** PR có kết quả `git grep` cho từng file bị xóa; link nội bộ hợp lệ; mỗi số liệu trong README trỏ tới run hoặc log.

---

## Mốc chạy lab

Chủ repo bật cụm khi được báo, và tự chạy hoặc duyệt từng lệnh.

| Mốc | Sau | Việc làm | Dừng nếu |
|---|---|---|---|
| L1 | PR 7 | Xem phần chuẩn bị bên dưới. Từ `rebuild`: 01 → 01 lần hai → 02 → 01 | Plan có lệnh xóa ngoài dự kiến, hoặc 02 còn sót tài nguyên |
| L2 | PR 9 | 02 → 01 → 06 `deploy` → 06 `deploy` lần hai → 06 `health` → 01 lần nữa | Không có leader, hoặc replication không chạy |
| L3 | PR 10 | 05 deploy, rồi deploy image lỗi để thử rollback | VIP không khỏe sau rollback |
| L4 | PR 12 | 03 rồi 04. Cố ý gây lỗi healthcheck để thử `compensate` | Pool cũ hoặc VIP không khỏe |
| L5 | PR 13 | Tạo tải thật, xem hệ thống tự thêm rồi tự bớt máy | Vòng lặp gọi sai pool hoặc gọi lặp |
| L6 | PR 16 | Xem VIP chỉ nằm trên một LB, rồi dừng HAProxy xem VIP chuyển. Chạy trọn 02 → **chủ repo xóa bộ template mới** (9110, 9011) → 00 → 01 → 06 → 05 → 03/04. Đạt hết thì chủ repo xóa bộ cũ (9100–9102, 9001–9003, file `v2`), giữ 9000 | Bất kỳ bước nào đỏ. `00` đỏ mà cần lab ngay: đưa số cũ trở lại `cluster.json` rồi chạy 01 |

**Vì sao L6 xóa bộ mới chứ không xóa bộ cũ:** `00` cần số trống mới chạy, và nó phải chạy lại vì PR 16 đổi token và TLS. Bộ cũ đã dựng được lab nhiều lần nên giữ làm đường lui tới phút cuối. Chỉ xóa sau `02`, khi không còn máy nào là linked clone của template.

**Chuẩn bị L1, làm một lần**
1. Dừng `meowcloud-webhook.service`.
2. Kiểm tra template 9100–9102 và 9001–9003 còn trên cụm. Nếu thiếu, chạy 00 từ `main`.
3. Tìm file sửa tay trong `/opt/meowcloud-iac`; ghi lại phiên bản Terraform và Ansible collection trên CT120.
4. Backup DB nếu còn muốn giữ dữ liệu.
5. Tạo `id_ed25519_pve` trên CT120, thêm public key vào Proxmox kèm `from="192.168.150.20"`, thử đăng nhập. Chủ repo tự làm; không gửi private key qua chat. Xem trước file `authorized_keys` có dùng chung giữa các node không.
6. Chạy 02 **từ `main`** để xóa lab cũ bằng code khớp state cũ. Giữ lại `terraform.tfstate` cũ sau khi đã trống.

- `main` và `rebuild` dùng chung cụm. Sau L1, không chạy workflow hạ tầng từ `main`.
- Giữ webhook tắt cho tới khi gỡ ở L5, vì bản cũ luôn dispatch `main`.

### Chuẩn bị L6, làm một lần

Chủ repo tự chạy từng lệnh. Mỗi bước xong và đúng mong đợi mới sang bước sau.

```
so fingerprint ─→ cài CA ─→ tạo user, quyền, token ─→ thử token trên máy tạm ─→ merge, đổi secret ─→ gỡ key cũ
```

`node` bên dưới là lệnh tắt, chạy trên CT120 với user `github-runner`:

```bash
node() { ssh -i ~/.ssh/id_ed25519_pve -o IdentitiesOnly=yes "root@192.168.150.$1" "${@:2}"; }
```

**1. So fingerprint.** Mở console của từng node trong VMware, không đi qua mạng:

```bash
ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub
openssl x509 -noout -fingerprint -sha256 -in /etc/pve/pve-root-ca.pem
```

| Máy | SSH host key |
|---|---|
| node1 | `SHA256:I6a+gH13yk8B7hBNBonecTyoFXNJGg+1MCB0m3u8GnA` |
| node2 | `SHA256:XBZ1fW7a+WNMmabL3dCSsNIYJtDSnG5AHG7cFkr38Ns` |
| node3 | `SHA256:rcMjNo9Zzl6Ff+vF7d12iX+XxF4G9GE4Qil6otCT298` |

CA, giống nhau trên cả ba: `A3:76:1B:40:F3:EA:FA:DD:82:3A:6B:CD:1A:1A:03:4E:DA:D1:A3:38:B8:C4:D4:F6:20:6F:D4:33:C1:FC:60:0B`.

**Dừng nếu** có một giá trị khác: repo đang tin nhầm máy.

**2. Cài CA vào CT120.** Phải xong trước khi merge, nếu không mọi workflow dừng ở bước chọn node.

```bash
node 10 cat /etc/pve/pve-root-ca.pem > /tmp/pve-root-ca.crt
openssl x509 -noout -fingerprint -sha256 -in /tmp/pve-root-ca.crt
sudo install -m 644 /tmp/pve-root-ca.crt /usr/local/share/ca-certificates/pve-root-ca.crt
sudo update-ca-certificates
for host in 10 11 12; do curl -sS -o /dev/null -w '%{http_code}\n' "https://192.168.150.$host:8006/"; done
```

Mong đợi: đúng fingerprint ở bước 1, `1 added`, rồi ba dòng `200`. Hoàn tác: xóa file trong `/usr/local/share/ca-certificates`, chạy `sudo update-ca-certificates --fresh`.

**3. Tạo user, quyền và token.** Trong phiên root trên node1:

```bash
pveum user add meowcloud@pve --comment "GitHub Actions workflows"
pveum role add MeowCloudGuests --privs "VM.Allocate,VM.Audit,VM.Clone,VM.Config.CDROM,VM.Config.CPU,VM.Config.Cloudinit,VM.Config.Disk,VM.Config.HWType,VM.Config.Memory,VM.Config.Network,VM.Config.Options,VM.GuestAgent.Audit,VM.PowerMgmt"
pveum role add MeowCloudHA --privs "Sys.Console"
pveum role add MeowCloudArchives --privs "Datastore.AllocateSpace,Datastore.AllocateTemplate,Datastore.Audit"
grant() { pveum acl modify "$1" --users meowcloud@pve --roles "$2" "${@:3}"; }
grant / PVEAuditor
grant / MeowCloudHA --propagate 0
grant /vms MeowCloudGuests
grant /vms/120 PVEAuditor
grant /vms/9000 PVETemplateUser
grant /storage/general_pool PVEDatastoreUser
grant /storage/db_pool PVEDatastoreUser
grant /storage/shared-fs MeowCloudArchives
grant /sdn/zones/localnetwork/vmbr0 PVESDNUser
for path in / /nodes/node1 /storage/shared-fs /vms/120 /vms/151; do pveum user permissions meowcloud@pve --path "$path"; done
```

| Đường dẫn | Được làm gì | Workflow cần để |
|---|---|---|
| `/` | Chỉ xem | Kiểm tra node, Ceph, danh sách máy |
| `/`, không lan xuống dưới | Ghi cấu hình HA | `01`, `02` |
| `/vms` | Tạo, sửa, bật tắt, xóa máy | `00` đến `04` |
| `/vms/120` | Chỉ xem | Không ai được sửa runner |
| `/vms/9000` | Xem, clone | `00` dựng template database |
| Ba storage | Cấp chỗ cho ổ đĩa | Tạo máy |
| `shared-fs` | Thêm: upload archive | `00` |
| `vmbr0` | Cắm card mạng | Tạo máy |

| Đường dẫn | Phải có | Không được có |
|---|---|---|
| `/` | `Sys.Console` | `Sys.Modify` |
| `/nodes/node1` | `Sys.Audit` | `Sys.Console`, vì quyền này ở đây mở được shell của node |
| `/storage/shared-fs` | `Datastore.AllocateTemplate` | `Datastore.Allocate` |
| `/vms/120` | `VM.Audit` | `VM.Allocate`, `VM.Config.*`, `VM.PowerMgmt` |
| `/vms/151` | `VM.Allocate` | |

**Dừng nếu** có một quyền ở cột cuối.

Sau đó tạo token. Giá trị chỉ hiện một lần: cất vào password manager, không gửi qua chat.

```bash
pveum user token add meowcloud@pve workflows --privsep 0
```

`--privsep 0` nghĩa là token có đúng quyền của user này. User không có mật khẩu nên không đăng nhập web được.

Hoàn tác cả bước: `pveum user delete meowcloud@pve` rồi `pveum role delete` lần lượt `MeowCloudGuests`, `MeowCloudHA`, `MeowCloudArchives`.

**4. Thử token trên máy tạm.** `tests/proxmox_token` tạo một LXC 998 từ 9110 bằng chính module mà `03` dùng, và một VM 999 từ 9011 không bật. Cả hai nằm ở node2 còn template ở node1, nên bước này cũng thử clone sang node khác. LXC dùng IP của be-5 (`.105`): cần đang có tối đa 4 backend và vòng lặp đang tắt.

Trên CT120. Dùng branch `rebuild`, PR 16 đã merge.

```bash
systemctl is-active meowcloud-autoscaler
node 10 'ceph health; pvesh get /cluster/resources --type vm --output-format json' | grep -oE 'HEALTH_[A-Z]+|"vmid":(155|998|999)\b'
```

Mong đợi: `inactive`, `HEALTH_OK`, không có dòng `"vmid"`. **Dừng nếu** khác.

```bash
cd "$(mktemp -d)"
git clone --depth 1 --branch rebuild https://github.com/TungLamisreal/proxmox_github_actions.git .
cd tests/proxmox_token
export TF_VAR_proxmox_host=192.168.150.10 TF_VAR_proxmox_api_token_id='meowcloud@pve!workflows'
read -rsp 'Token: ' TF_VAR_proxmox_api_token_secret; export TF_VAR_proxmox_api_token_secret
terraform init -input=false
terraform apply
```

Xem plan trước khi gõ `yes`: chỉ có 5 tài nguyên được tạo, số máy chỉ là 998 và 999, không sửa và không xóa gì. Mong đợi `Apply complete! Resources: 5 added`.

```bash
node 11 'pct status 998; pct config 998 | grep -E "features|unprivileged"; cat /etc/pve/firewall/998.fw; qm status 999'
terraform destroy
unset TF_VAR_proxmox_api_token_secret
```

Mong đợi: 998 `running`, `nesting=1`, `unprivileged: 1`, firewall bật với `sg_backend`; 999 `stopped`; rồi `Destroy complete! Resources: 5 destroyed`.

| Lỗi | Làm gì |
|---|---|
| `403 Permission check failed (đường dẫn, quyền)` | Dừng. Chạy `terraform destroy`, gửi dòng lỗi (không có secret trong đó) để xem có đúng là cần quyền ấy không |
| Lỗi ở `features` hoặc nói chỉ `root@pam` mới được | Dừng. Giữ token cũ, ghi giới hạn vào PLAN |
| `destroy` cũng lỗi | Xem `pct config 998` và `qm config 999` đúng là `token-test` rồi mới xóa tay trên Proxmox |

Chưa thử được ở đây: Packer clone 9000 rồi chuyển thành template, upload archive, ghi cấu hình HA. `00` và `01` trong L6 sẽ thử.

**5. Merge PR 16, rồi đổi hai secret.** Chạy trên laptop, lệnh thứ hai sẽ hỏi giá trị:

```powershell
E:/tools/gh/bin/gh.exe secret set PROXMOX_API_TOKEN_ID -R TungLamisreal/proxmox_github_actions --body 'meowcloud@pve!workflows'
```

```powershell
E:/tools/gh/bin/gh.exe secret set PROXMOX_API_TOKEN_SECRET -R TungLamisreal/proxmox_github_actions
```

GitHub không cho xem lại secret cũ. Giữ token `iac-token` trên Proxmox tới khi L6 đạt. Cần quay lại mà không còn giá trị cũ thì tạo một token mới cho `root@pam`, rồi đặt lại hai secret.

**6. Gỡ key cũ khỏi Proxmox.** Mở sẵn một phiên root trên node1 và giữ nguyên tới hết bước này. File này chung cho cả ba node, và chứa cả key mà ba node dùng để nói chuyện với nhau, nên chỉ bỏ đúng một dòng. Không dùng `sed -i` trên `/root/.ssh/authorized_keys`, vì đó là symlink.

```bash
cp /etc/pve/priv/authorized_keys /root/authorized_keys.before-pr16
grep -v ' auto-vm@meowcloud.io.vn$' /root/authorized_keys.before-pr16 > /root/authorized_keys.new
diff /root/authorized_keys.before-pr16 /root/authorized_keys.new | cut -c1-20; awk '{print $NF}' /root/authorized_keys.new
```

Mong đợi: `diff` chỉ có một dòng `<`; còn lại `root@node1`, `root@node2`, `root@node3`, `github-runner@pve`. **Dừng nếu** khác. Đúng thì ghi:

```bash
cat /root/authorized_keys.new > /etc/pve/priv/authorized_keys
```

Kiểm tra từ CT120, trong lúc phiên root vẫn mở:

```bash
for host in 10 11 12; do node "$host" hostname; ssh -i ~/.ssh/id_ed25519 -o IdentitiesOnly=yes -o BatchMode=yes "root@192.168.150.$host" hostname; done
```

Mong đợi: key mới in tên cả ba node, key cũ bị `Permission denied` cả ba lần. Key mới không vào được thì khôi phục ngay trong phiên root: `cat /root/authorized_keys.before-pr16 > /etc/pve/priv/authorized_keys`.

Không xóa file `~/.ssh/id_ed25519` trên CT120: nó vẫn là key để vào các máy khách.

**7. Việc riêng, duyệt riêng: để chỉ một node giữ `.49`.** Firewall của node chặn VRRP, nên ba Keepalived không nghe thấy nhau và cả ba cùng nhận `.49`. Suy ra từ bộ đếm gói bị chặn, chưa chứng minh. Trong phiên root trên node1:

```bash
pvesh create /cluster/firewall/rules --type in --action ACCEPT --proto vrrp --source 192.168.150.10-192.168.150.12 --enable 1 --comment "Keepalived between the nodes"
pvesh get /cluster/firewall/rules/0
for host in 10 11 12; do ssh "root@192.168.150.$host" 'hostname; ip -4 -o address show | grep -c "192.168.150.49/"'; done
```

Mong đợi sau khoảng 15 giây: luật số 0 là luật vừa thêm, `.49` chỉ còn trên node1. Web qua Cloudflare có thể ngắt vài giây, nên làm khi đang ở cùng mạng với cụm. Hoàn tác: `pvesh delete /cluster/firewall/rules/0`, sau khi đã xem số 0 đúng là luật này.

### Chạy L6

Làm sau khi PR 16, 16c, 16b đã merge. Mỗi lần chạy workflow duyệt riêng; không bước nào chạy song song. Lệnh chạy workflow trên laptop, lệnh `node` trên CT120.

**Điều kiện:** mục chuẩn bị xong, vòng lặp tắt, `HEALTH_OK`, không workflow nào đang chạy, và đã quyết định bỏ hay backup dữ liệu database. `02` xóa database thật.

**1. Chuyển VIP**

```bash
node 10 'pct exec 141 -- ip -4 -br address show eth0'; node 11 'pct exec 142 -- ip -4 -br address show eth0'
```

Chỉ một máy có `192.168.150.100`. **Dừng nếu** cả hai cùng có hoặc không máy nào có. Nếu VIP đang ở 141:

```bash
node 10 'pct exec 141 -- systemctl stop haproxy'; sleep 10
node 11 'pct exec 142 -- ip -4 -br address show eth0'; curl -s -o /dev/null -w '%{http_code}\n' http://192.168.150.100/api/db-health
node 10 'pct exec 141 -- systemctl start haproxy'; sleep 15
node 10 'pct exec 141 -- ip -4 -br address show eth0'
```

Mong đợi: VIP sang 142 và `200`, rồi VIP về 141. CI đo được khoảng 7 giây và 11 giây. Có lỗi thì bật lại HAProxy trước, rồi mới tìm nguyên nhân.

**2. Dựng lại từ đầu**

| Bước | Lệnh sau `E:/tools/gh/bin/gh.exe workflow run` | Mong đợi | Dừng nếu |
|---|---|---|---|
| a | `02-destroy-infra.yml --ref rebuild -f confirm=DESTROY-MEOWCLOUD -f data_loss=discard-demo-data` | Chỉ còn 120, 9000 và các template | Còn máy khác, hoặc lỗi 403 |
| b | Chủ repo xóa 9110 và 9011, xem lệnh bên dưới | Hai số trống | Proxmox báo còn linked clone |
| c | `00-build-golden-images.yml --ref rebuild` | Xanh, có lại 9110 và 9011, không còn 997 | Lỗi 403, hoặc log nêu container không xóa được |
| d | `01-provision-infra.yml --ref rebuild` | Xanh. Database và app có máy ở cả ba node, nên đã clone sang node khác | Đỏ: giữ state, không tự destroy |
| e | `06-db-streaming-replication.yml --ref rebuild -f mode=deploy` | Một leader, một replica | Không có leader |
| f | `05-app-deploy.yml --ref rebuild` | Xanh, `/api/db-health` qua VIP trả `200` | Rollback chạy mà VIP vẫn hỏng |
| g | `03-autoscale-backend.yml --ref rebuild -f backend=4` | 4 backend | Đỏ: xem máy vừa tạo đã được dọn chưa |
| h | `04-autoscale-in.yml --ref rebuild -f backend=3` | 3 backend | Đỏ ở `drain`: không xóa gì, `restore` phải xanh |

Bước b, không hoàn tác được. Xem đúng tên trước rồi mới xóa:

```bash
node 10 'pct config 9110 | head -4; qm config 9011 | grep -E "^(name|template)"'
```

```bash
node 10 'pct destroy 9110 && qm destroy 9011'
```

Proxmox tự từ chối nếu còn máy là linked clone của template. Không xóa 9000–9003, 9100–9102 và file `v2`.

`00` đỏ mà cần lab ngay: đưa số cũ trở lại `cluster.json` rồi chạy `01`.

Host key của máy khách, trên CT120. Sau bước d phải ra 14, đúng bằng số máy:

```bash
ssh-keygen -l -f /opt/meowcloud-iac/state/known_hosts | wc -l
```

Sau bước e, khởi động lại VM đang là replica trên web Proxmox, rồi chạy `06-db-streaming-replication.yml --ref rebuild -f mode=health`: phải xanh. **Dừng nếu** báo `Host key verification failed`: cloud-init đã sinh lại key, gửi log để sửa.

**3. Vòng lặp tự gọi `03` và `04`**

Cài lại theo bước 2 của L5 với `autoscaler_ref=rebuild`, bật bằng `sudo systemctl start meowcloud-autoscaler`. Tạo tải từ laptop, trong Git Bash; lệnh tự dừng sau 15 phút:

```bash
while sleep 1; do curl -s -o /dev/null http://192.168.150.100/api/db-health; done & DB=$!
seq 12 | timeout 900 xargs -P 12 -I{} curl -s -o /dev/null "http://192.168.150.100/api/version?n=[1-100000000]"
```

Vòng `/api/db-health` tiếp tục chạy sau khi tải dừng. Nhờ nó backend mới giữ kết nối database lúc bị rút, đúng tình huống `04` từng lỗi. Sau 2 phút chưa quá 66% thì dừng, chạy lại với 16, tối đa 24.

| Lúc | Mong đợi |
|---|---|
| Trên 66% đủ 1 phút | Đúng một run `03`, thêm backend |
| Tải dừng khoảng 10 phút | Run `04` do vòng lặp gọi, xanh, về 3 backend |

Xong thì `kill $DB` trên laptop và `sudo systemctl stop meowcloud-autoscaler` trên CT120.

**Dừng ngay nếu:** Ceph rời `HEALTH_OK`, một node không trả lời, hoặc hai run cùng loại nối nhau mà số máy không cần đổi.

**4. Gỡ key SSH root của CT120.** Chỉ làm khi bước 2 và 3 đều đạt. Từ đây lệnh tắt `node` không dùng được nữa, kiểm tra Proxmox bằng web hoặc console. Mở sẵn một phiên root trên node1 và giữ tới hết bước:

```bash
cp /etc/pve/priv/authorized_keys /root/authorized_keys.before-l6
grep -v ' github-runner@pve$' /root/authorized_keys.before-l6 > /root/authorized_keys.new
diff /root/authorized_keys.before-l6 /root/authorized_keys.new | cut -c1-20; awk '{print $NF}' /root/authorized_keys.new
```

Mong đợi: `diff` chỉ có một dòng `<`; còn lại `root@node1`, `root@node2`, `root@node3`. **Dừng nếu** khác. Đúng thì ghi:

```bash
cat /root/authorized_keys.new > /etc/pve/priv/authorized_keys
```

Trên CT120, `node 10 hostname` phải báo `Permission denied`. Rồi chạy lại `01`: phải xanh và không đổi máy nào, chứng tỏ workflow không cần key này. `01` đỏ vì thiếu key thì khôi phục trong phiên root: `cat /root/authorized_keys.before-l6 > /etc/pve/priv/authorized_keys`. Xanh rồi thì xóa `~/.ssh/id_ed25519_pve` và `.pub` trên CT120.

**5. L6 đạt thì chủ repo dọn,** mỗi việc duyệt riêng: bộ template cũ và file `v2` như ở bảng mốc; `pveum user token delete root@pam iac-token`; hai file `authorized_keys.before-pr16`, `authorized_keys.before-l6`. Hai secret `PROXMOX_API_URL` và `SSH_PRIVATE_KEY` chỉ còn `main` dùng, xóa sau lần merge cuối.

## Mở rộng: Giao thức Healing

Làm sau PR 17, khi mọi luồng chính đã chạy thật. Không chặn các PR ở trên.

| Bước | Nội dung |
|---|---|
| 1. Phát hiện | Hai cảnh báo từ `node_exporter`: máy không trả lời, ổ đĩa sắp đầy |
| 2. Báo cho người | Alertmanager gửi thông báo; kênh gửi chưa chọn |
| 3. Tự sửa | Chỉ backend và frontend, vì chúng không giữ dữ liệu: gỡ máy hỏng, tạo lại đúng máy đó, kiểm tra rồi đưa vào LB |

- Database không tự sửa bằng luồng này: Patroni đã tự chuyển máy chính, phần còn lại dừng và báo người.
- Ổ đĩa sắp đầy chỉ báo, không tự xóa dữ liệu.
- Có giới hạn số lần và không sửa nhiều máy cùng lúc: node mất mạng làm nhiều máy cùng báo chết, và ba node dùng chung một SSD.
- **Thứ tự với scale (dự kiến):** có workflow đang chạy hoặc chờ thì đứng yên → có máy chết thì dựng lại → thiếu máy thì thêm → dư máy thì bớt. Mỗi vòng chỉ làm một việc, để Healing và `03` không cùng bù cho một máy.
- Công thức số máy giữ nguyên: phần cộng bù tự về 0 khi không còn máy tắt, và vẫn cần khi dựng lại nhiều lần không được.
- Chưa chốt: máy không trả lời bao lâu thì tính là chết.

## Mở rộng: máy dự phòng (warm pool)

Ý tưởng để dành, chỉ xem lại sau khi vòng lặp của PR 13 chạy ổn. Mỗi pool giữ một máy đã cài app nhưng đang tắt; khi cần thì bật thay vì tạo mới (`03` mất khoảng 3 phút).

- Máy dự phòng phải là loại riêng trong file số máy. Nếu không, công thức coi nó là máy chết và cộng bù.
- CPU chỉ tính trên máy đang chạy, nên mức 60% và 66% giữ nguyên.
- Tải cao dưới 1 phút do phần dư đỡ; cao liên tục đủ 1 phút mới bật máy dự phòng.
- `05` phải dựng lại máy dự phòng, nếu không nó bật lên với bản app cũ.
- Node vẫn phải chừa RAM cho nó.

**Lý do chưa làm:** thêm trạng thái phải quản lý, trong khi 3 phút chấp nhận được với đồ án.

## Mở rộng: template cài sẵn phần mềm

Grafana, Loki, Alloy đã đưa vào PR 15 (viết lại workflow 00). Phần còn lại là các gói nhỏ, không có thì `01` vẫn chạy đúng.

| Template | Cài sẵn |
|---|---|
| Observer | etcd |
| LB | HAProxy |
| DB | etcd, image Patroni thay cho `postgres:15-alpine` |

- Template chỉ chứa phần mềm, mọi dịch vụ ở trạng thái tắt. Cấu hình, chứng chỉ, mật khẩu và dữ liệu vẫn do Ansible đưa vào.
- Role giữ bước cài: có sẵn thì bỏ qua, thiếu thì tải.
- Ghim phiên bản `cloudflared` thay vì `latest`.

## Mở rộng: thêm máy khi đang thiếu một node

Hiện `03` cần đủ ba node (xem PR 15, viết lại workflow 00). Muốn nó chạy khi mất một node thì phải sửa ba chỗ, và cả `04`, `05` cũng gặp:

| Chỗ dừng | Hướng sửa |
|---|---|
| Kiểm tra database và LB đòi đủ mọi máy | Chỉ đòi máy trên node còn sống, và vẫn phải có một máy chính và một LB giữ VIP |
| Terraform đọc máy trên node chết | Không đọc lại máy cũ khi lập kế hoạch; gate vẫn chỉ cho tạo đúng máy mới |
| CT120, observer, template ở node1 | HA như bảng trong PR 15 |

Cụm càng nhiều node thì phần này càng đáng làm: 7 node mà mất một, không nên vì thế mà ngừng thêm máy.

Làm cùng Giao thức Healing, vì cả hai đều phải định nghĩa "máy chết" giống nhau. Phải thử bằng cách tắt một node thật.

## Merge cuối

Một PR từ `rebuild` vào `main`, chủ repo tự merge. PR này chạm `apps/**` nên sẽ kích hoạt workflow 05. Trước khi merge: bật sẵn cụm, hoặc đặt `MEOWCLOUD_APP_CICD_ENABLED=false`. Vòng lặp autoscale phải đang tắt; merge xong thì cài lại với ref mặc định `main` rồi mới bật.

## Mở rộng: tách CT120

CT120 đang giữ nhiều vai trò cùng lúc. Chưa tách trong lần làm lại này; danh sách dưới đây là những thứ phải xử lý nếu tách.

| CT120 đang giữ | Nằm ở đâu | Khi tách phải làm gì |
|---|---|---|
| Runner chạy mọi workflow hạ tầng | Label `self-hosted` | Đăng ký runner mới, cài lại Terraform, Ansible, Docker |
| Terraform state | `/opt/meowcloud-iac/state/*.tfstate` | Chuyển sang nơi lưu dùng chung có khóa, hoặc chép nguyên file khi không có workflow chạy |
| Trạng thái khác: số máy, bản app, tài khoản DB | `/opt/meowcloud-iac/state/*.json` | Chuyển cùng Terraform state |
| Inventory | `/opt/meowcloud-iac/ansible/inventory.ini` | Sinh lại được từ `cluster.json` và số máy |
| CA và khóa của etcd | `~/.local/state/meowcloud/db-ha-etcd-pki` | Phải chuyển; mất thì phải cấp lại chứng chỉ cho cả cụm |
| SSH key và mật khẩu Vault | `~/.ssh`, `~/.vault_pass` | Tạo key mới; key vào Proxmox đang giới hạn `from="192.168.150.20"` |
| Trung chuyển gói etcd từ observer sang DB | `/var/tmp/meowcloud-etcd` | Runner mới phải SSH được tới cả observer và DB |
| Build image Patroni rồi gửi sang DB | Docker trên CT120 | Runner mới cần Docker, hoặc dùng registry nội bộ |
| Vòng lặp autoscale và phần đọc log | `/opt/meowcloud-autoscaler`, `/opt/meowcloud-journal` | Đổi `network.runner` trong `cluster.json`, chạy lại `deploy/autoscaler.yml`, đặt lại token; vòng lặp phải đọc được file số máy |

- Cài sẵn etcd và Patroni vào template DB (xem phần mở rộng về template) thì bỏ được hai dòng trung chuyển và build image.

## Việc của chủ repo

Trước khi push bất cứ gì: vào GitHub Settings → Actions → General, yêu cầu duyệt workflow của **mọi** người đóng góp bên ngoài.
