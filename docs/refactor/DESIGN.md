# Thiết kế: làm lại MeowCloud trên branch `rebuild`

Khảo sát tại commit `baa34dd`. Kế hoạch thực hiện: [PLAN.md](PLAN.md).

## 1. Mục tiêu và cách tiếp cận

Mục tiêu: repo gọn, mỗi thông tin một nguồn, mỗi job có ranh giới rõ, mỗi nhánh lỗi có phương án và có test.

| Phương án | Ưu | Nhược |
|---|---|---|
| Refactor thẳng trên `main` | Ít việc nhất | `main` có thể hỏng giữa chừng, không còn bản để demo |
| **Branch `rebuild` tách từ `main`, viết lại từng phần (đã chọn)** | `main` luôn chạy được; code cũ là đặc tả để đối chiếu | Hai branch dùng chung cụm và state, phải theo thứ tự lab trong PLAN |
| Branch trống, viết mới | Lịch sử sạch | Dễ mất các bản vá sau sự cố, lâu mới có bản chạy được |

Giữ tên file workflow `00`–`06`: GitHub chỉ cho chạy `workflow_dispatch` khi file cùng tên đã có trên branch mặc định.

**Cách xây: lõi trước.** Mỗi luồng có một bản mỏng chạy được từ đầu đến cuối trên lab, rồi mới thêm phần phụ và sang luồng tiếp. Phần an toàn (chặn plan có lệnh xóa, concurrency, dừng khi lỗi) làm cùng lúc với lõi.

**Quyết định đã chốt**
- Thứ tự xây: nền → 01 → 02 → 06 → 05 → 03/04 → vòng lặp autoscale → 00. Trong lúc đó dùng lại template có sẵn.
- Tách Terraform thành hai state: `platform` và `app`.
- Được xóa và dựng lại lab; dữ liệu DB là dữ liệu demo.
- Scale-out lỗi sau apply thành công: tự xóa đúng máy vừa tạo, workflow vẫn đỏ.
- Trần pool 5 backend + 5 frontend.
- Bỏ `validate-historical-v1` và bản lưu demo v1/v2; PR test app cũ với schema mới. Workflow 06 dựng cụm Patroni từ ổ trống thay vì chuyển đổi PostgreSQL có sẵn.
- Codebase và `README.md` dùng tiếng Anh; tài liệu nội bộ dùng tiếng Việt.

**Không làm:** thêm tool mới, đổi kiến trúc Patroni/etcd, tự rollback PGDATA hay Terraform.

## 2. Kết quả Giai đoạn 0

### Test baseline (Windows, Python 3.14.3)
| Nhóm | Kết quả |
|---|---|
| `unittest` | 135 test chạy: 131 pass, 3 fail, 1 error. Cả 4 do quyền file POSIX trên Windows |
| `test_db07_gateway_repair`, `test_db08_patroni_takeover`, `test_db_ha_unified` | Chưa chạy, thiếu `yaml` |
| `test_clean_images` | Chưa chạy, thiếu `pytest` |
| `test_autoscale_ram_reserve`, `test_scaleout_frontend_healthcheck` | `unittest` thấy 0 test. Gọi trực tiếp: 3/3 hàm pass |
| `bash -n` cho 14 shell script | 14/14 pass |
| terraform, ansible, actionlint, shellcheck, integration | **Chưa chạy**. Máy không có tool, WSL lỗi, Docker daemon tắt |

Hệ quả: GitHub Actions Ubuntu là nơi kiểm chứng chính, không phải máy Windows.

### Dependency
```
Prometheus → Alertmanager (CT121) → webhook :5000 (CT120) → dispatch 03 / 04

00 Packer → một template app, một template database, bốn file nén
01 Terraform + Ansible ─┬─ ghi terraform.tfstate, autoscale.tfvars.json, inventory.ini
                        └─ ghi app-release.json, meowcrud.json
06 bootstrap-ha ── đọc inventory.ini ── ghi meowcrud.json (db_host = VIP), etcd PKI
05 app deploy ──── đọc inventory, tfvars, meowcrud ── ghi app-release*.json
03 scale-out ───── đọc tất cả ── ghi tfstate, tfvars, inventory
04 scale-in ────── đọc tất cả ── ghi tfstate, tfvars, inventory
02 destroy ─────── xóa tài nguyên, KHÔNG reset tfvars/inventory
```
File trạng thái nằm trong `/opt/meowcloud-iac` trên CT120, trừ etcd PKI nằm trong home của user runner. Các workflow hạ tầng dùng chung concurrency group `meowcloud-iac-state`.

### 10 vấn đề theo rủi ro
| # | Vấn đề | Vị trí | PR |
|---|---|---|---|
| 1 | Repo public, runner có SSH root vào cụm. PR từ fork có thể đổi `runs-on: self-hosted`. Code không cho biết GitHub settings có chặn không | `.github/workflows/*` | Cấu hình GitHub |
| 2 | Webhook không xác thực, bind `0.0.0.0`, không giới hạn body | `scripts/webhook_listener.py:31-49,210` | 13 |
| 3 | 03 lỗi sau apply thành công: không bước nào xử lý, LXC bị bỏ lại | `03-autoscale-backend.yml:635-655` | 11 |
| 4 | 04 chạy Terraform trong `/opt` nhưng không sync `scripts/`, `monitoring/` | `04-autoscale-in.yml:59-79` | 12 |
| 5 | Freshness check không xét tier: alert FE cho phép xóa máy BE | `04:96`, `03:159` | 11, 12 |
| 6 | 02 xóa DB không kiểm tra backup, không reset state | `02-destroy-infra.yml` | 7 |
| 7 | Keepalived chỉ theo dõi Nginx. HAProxy chết thì mất đường ghi DB | `ansible/playbooks/02-setup-lb.yml:48-70` | 14 |
| 8 | Rollback của 05 không kiểm chứng, bị bỏ qua khi job timeout | `05-app-deploy.yml:385-400` | 10 |
| 9 | `iac_busy()` bỏ sót 00, 02, 06 | `scripts/webhook_listener.py:28` | 13 |
| 10 | Không có trần pool (BE thứ 21 trùng VMID 171 của FE). Lock file Terraform chưa commit | `terraform/04-backend.tf`, `terraform/` | 3 |

### Phân loại
| Nhóm | Thành phần |
|---|---|
| **Giữ** | Đồ thị job của 06, `db06_workflow_gate.py`, `pve_cluster_policy.py`, `destroy_db_rbd_recovery.py`, playbook Patroni/etcd, migration, dashboard Grafana |
| **Viết lại** | Workflow 00–05, `webhook_listener.py`, `scale_in_node.py`, `select_best_node.py`, `verify_tfplan.py` |
| **Gộp** | Backend/frontend Terraform (105 dòng, gần như giống hệt); 2 chỗ sinh inventory; các đoạn ghi file atomic; export HOME/PATH (41 dòng có đường dẫn venv); CI `00-validate` + `06-replication-ci` |
| **Ứng viên xóa** | `ansible/templates/haproxy-db.cfg.j2`, playbook `14`, biến `lxc_base_template` và `lxc_docker_template`: chỉ thấy trong CI hoặc chỗ khai báo. Playbook `17`: còn trong một test và `docs/08`. `site.yml`: còn trong `docs/15`. Tìm lại trước khi xóa |

## 3. Nguyên tắc ghép nối

Hiện các workflow phụ thuộc nhau qua file dùng chung mà nhiều bên cùng ghi. Bản mới theo năm quy tắc:

| Quy tắc | Áp dụng |
|---|---|
| Mỗi state có phạm vi riêng | Autoscale chỉ mở state `app`, nên plan của nó không thể xóa DB hay LB |
| Tính lại được thì không lưu | Bỏ `inventory.ini` dùng chung; mỗi job tự sinh từ `cluster.json` và capacity |
| Giao tiếp qua input/output khai báo rõ | `create` trả danh sách VMID; `cleanup` chỉ dùng danh sách đó |
| Truyền cấu hình vào | Template được chọn ở `preflight` rồi truyền vào Terraform bằng biến, Terraform không tự gọi script |
| Cùng quy trình, khác luật | 01, 03, 04 dùng chung action "plan → gate → apply", mỗi nơi chọn một luật gate |

Những phụ thuộc vẫn giữ: 06 cần DB do 01 tạo; 05, 03 và 04 cần DB HA do 06 tạo.

### Hai Terraform state

| State | Tài nguyên | Workflow được mở |
|---|---|---|
| `platform.tfstate` | DB, LB, observer, tunnel | 01, 02 |
| `app.tfstate` | Backend, frontend | 01, 02, 03, 04 |

- Tạo theo thứ tự `platform` → `app`, xóa theo thứ tự ngược lại.
- Hai root không đọc state của nhau. IP lấy từ `cluster.json`.
- Tách state giới hạn những gì Terraform có thể xóa. Token Proxmox là giới hạn thứ hai: nó không sửa được CT120, máy gốc 9000, người dùng hay firewall chung của cụm, nhưng vẫn xóa được mọi máy khác.

### Số lượng máy

`01` luôn dựng đúng số máy trong `cluster.json`, không nhận số lượng từ người chạy.

| Thành phần | Số máy | Lý do |
|---|---|---|
| Backend, frontend | 3 | Mỗi node một máy; `03`, `04` thay đổi trong khoảng 3 đến 5 |
| Tunnel | 3 | Mỗi node một máy |
| Database | 2 | Một chính, một dự phòng; etcd có phiếu thứ ba ở observer |
| Load balancer | 2 | Một máy giữ VIP, một máy chờ |
| Observer | 1 | Chấp nhận không có dự phòng |

### File trạng thái còn lại trong `/opt/meowcloud-iac/state`

| File | Nơi ghi |
|---|---|
| `platform.tfstate`, `app.tfstate` | Terraform |
| `autoscale.tfvars.json` (capacity) | 01 khởi tạo; 03, 04 cập nhật; 02 xóa |
| `app-release.json` | 05 ghi, 02 xóa; chưa có file thì role dùng image có sẵn trong template |
| `meowcrud.json` | 06 |

**Capacity là số máy đã được xác nhận chạy tốt**, nên 03 chỉ ghi sau khi healthcheck đạt. Nếu lỗi trước đó, file vẫn giữ số cũ và `cleanup` chỉ cần đưa hạ tầng về đúng số đó.

### SSH key

Hiện một key trên CT120 vào được root của cả máy ảo lẫn Proxmox host. Bản mới tách theo đích:

| Key trên CT120 | Mở được | Ghi chú |
|---|---|---|
| `id_ed25519` (key hiện có) | Máy ảo | Giữ nguyên, vì public key đã nằm trong template app |
| `id_ed25519_pve` (key mới) | Proxmox host | Chỉ nhận từ `192.168.150.20`; không đưa lên GitHub secret |

- Key cũ được gỡ khỏi Proxmox ở PR 16, khi mọi workflow đã dùng key mới.
- Tách key không bảo vệ được nếu CT120 bị chiếm, vì cả hai key đều ở đó. Lớp chặn chính vẫn là yêu cầu duyệt workflow của người ngoài.

## 4. Cấu trúc đích

```
.github/
  workflows/                 00 … 06, ci.yml, grafana-ci.yml
  actions/ansible-env/       môi trường Ansible
  actions/terraform-apply/   plan → gate → apply
config/cluster.json          nguồn duy nhất: IP, VMID, node, baseline/max pool, VIP
terraform/
  platform/                  root có state riêng
  app/                       root có state riêng
  modules/app-pool/          dùng cho backend và frontend
ansible/
  roles/                     cách cài: database, backend, frontend, loadbalancer,
                             observer, tunnel, lxc_exporter
  playbooks/
    deploy/                  app.yml, monitoring.yml, tunnel.yml, security.yml, database.yml, autoscaler.yml
    checks/                  chỉ đọc: identity, service_isolation, database, database_diagnose
    monitoring/              security monitoring
scripts/
  meowcloud/                 config.py, state.py, inventory.py
  *.py, *.sh                 lệnh nhỏ được workflow gọi
apps/  packer/  monitoring/  tests/  docs/
README.md
```

- Chia theo tool ở ngoài, theo trách nhiệm ở trong.
- Chỉ playbook cài đặt thành role, vì 01, 03, 04 và 05 cùng dùng. etcd, Patroni và HAProxy cũng là role: mỗi thành phần cài ở một nhóm máy riêng và chạy lại được.
- `app-pool` có hai nơi dùng gần như giống hệt nên đáng tách. Tunnel, LB, observer, DB không tách module.
- `cluster.json`: Terraform đọc bằng `jsondecode(file())`, Python bằng `json`, Ansible bằng `-e @file`.
- Trần pool 5 BE + 5 FE, khớp mức `grafana-ci` đang test.

## 5. Sơ đồ job

```
01: preflight → platform → app → configure → verify → high-availability → summary
                                               └→ security-monitoring (tùy chọn)
02: guard → app → platform → verify → summary
06: preflight → etcd → patroni → proxy → application-database → verify → summary
               └────────── job nào lỗi ──→ diagnose (chỉ đọc)
05: build → migrate → deploy → verify → summary
                         └─ lỗi ─→ rollback ─┘
03: create → configure → verify → summary
              └── lỗi sau apply ──→ cleanup ─┘
04: check → drain → delete → clean → summary
            └──────┴─ lỗi khi chưa xóa gì → restore ─┘
00: check → archives → app-template → database-template → verify → summary

CT120, mỗi 15 giây: autoscaler.py → đứng yên, hoặc gọi 03 / 04
```

### Lõi của 01

| Job | Input | Việc làm | Output / điều kiện xong |
|---|---|---|---|
| `preflight` | `cluster.json`, state nếu đã có | Vòng lặp autoscale đang tắt, đủ key, đủ 3 loại template, pool chưa vượt baseline, không có máy tạo dở | VMID và node của template |
| `platform` | `cluster.json` | Plan → gate → apply root `platform` | DB, LB, observer, tunnel đã tạo |
| `app` | Template, baseline trong `cluster.json` | Plan → gate → apply root `app` | Backend, frontend đã tạo |
| `configure` | Inventory tự sinh | Chờ SSH, chọn bản baseline, rồi role backend, frontend, loadbalancer | Ansible không lỗi |
| `verify` | VIP | Kiểm tra `/`, `/lb-status`, `/api/health` và định danh từng máy, rồi ghi capacity | Cả ba trả lời đúng |

Sau 01, `/` là trang mặc định của Nginx. Giao diện MeowCloud chỉ có sau khi 05 deploy.

- Terraform plan, gate và apply nằm chung một job. Tách ra thì phải lưu tfplan giữa các job, và plan có thể cũ khi apply.
- `cleanup`, `restore`, `rollback` là job riêng có `always()` và xét kết quả job trước, nên vẫn chạy khi job kia timeout.
- `summary` báo đỏ khi job bắt buộc bị fail, cancel hoặc skip ngoài dự kiến, kể cả khi quay lui thành công. Dùng chung `workflow_summary.py`.

## 6. Xử lý lỗi

| Job | Thay đổi gì | Lỗi có thể gặp | Phát hiện bằng gì | Phương án | Tự động / thủ công |
|---|---|---|---|---|---|
| 01 platform, app | VM, LXC, firewall | Apply dở dang | `attempted` và không `applied` | Fail-closed, giữ state, in tài nguyên đã đổi | Thủ công |
| 01 configure | Cấu hình guest | SSH hoặc dịch vụ chưa sẵn sàng | Ansible recap | Chờ SSH và healthcheck có giới hạn; hết hạn thì dừng, chạy lại workflow được | Tự động, rồi thủ công |
| 01 high-availability | HA rule của PVE | API lỗi | Đọc lại policy | Fail-closed | Thủ công |
| 01 security-monitoring | Loki, Alloy, dashboard | Playbook lỗi | Ansible recap | Fail-closed; job tùy chọn, hiện cảnh báo | Thủ công |
| 02 app | Backend, frontend | Xóa dở dang | `attempted` và không `applied` | Fail-closed, không đụng `platform`; chạy lại được | Thủ công |
| 02 platform | HA, DB, LB, observer, tunnel | Ổ RBD đã mất nhưng DB còn tham chiếu | Script đối chiếu state, máy thật và danh sách RBD | Gỡ tham chiếu, retry đúng một lần; lỗi khác thì dừng | Tự động |
| 06 etcd | Dịch vụ etcd trên ba máy | Không đủ thành viên khỏe | `etcdctl endpoint health` | Fail-closed, tự chạy `diagnose`; sửa rồi chạy lại | Thủ công |
| 06 patroni | Ổ dữ liệu, container Patroni | Ổ có dữ liệu lạ, DB không lên | Dấu sở hữu trên ổ, `/readiness` | Fail-closed, không xóa dữ liệu, tự chạy `diagnose` | Thủ công |
| 06 proxy | HAProxy trên hai LB | Cấu hình sai | `haproxy -c` trước khi thay file | Fail-closed, giữ cấu hình cũ | Thủ công |
| Keepalived, lúc đang chạy | Máy giữ VIP | HAProxy hoặc Nginx chết | Script hỏi mỗi 2 giây, hỏng 2 lần liên tiếp | Chuyển VIP sang LB kia, quay về khi dịch vụ ổn định lại | Tự động |
| 01, 03, 04: cấu hình LB | Mật khẩu Keepalived | Một LB không nhận được mật khẩu mới, cả hai cùng giữ VIP | Ansible báo đỏ đúng máy đó | Fail-closed: sửa máy đó rồi chạy lại workflow | Thủ công |
| 06 application-database | User, database, `meowcrud.json` | SQL lỗi giữa chừng | Mã lỗi `psql`, `initialized: false` | Fail-closed; chạy lại dùng đúng mật khẩu đã lưu | Thủ công |
| 05 migrate, bước đầu | Không | File lệch với Proxmox, không hỏi được Proxmox | `check_machines.py` | Fail-closed trước khi sửa schema | Thủ công: xử lý 03 hoặc 04 dở dang trước |
| 05 migrate | Schema DB | Migration lỗi | Mã lỗi của lệnh `migrate` | Fail-closed, forward-fix | Thủ công |
| 05 deploy, verify | Container ứng dụng, upstream của LB | Máy không khỏe, VIP trả sai version | Healthcheck từng máy, image đang chạy, VIP | Rollback về `app-release.json` rồi kiểm tra lại; workflow vẫn đỏ | Tự động |
| Backend, lúc đang chạy | Không | Kết nối database giữ sẵn đã chết: HAProxy cắt sau 60 giây rảnh, primary đổi máy | `SELECT 1` trước mỗi lần dùng, chờ tối đa vài giây | Mở kết nối mới trước khi chạy lệnh thật; không mở được thì trả `503` | Tự động |
| Backend, lúc đang chạy | Dữ liệu của khách | Mất kết nối giữa một lệnh ghi | Lỗi từ `psycopg2` | Fail-closed: trả `503`, không tự ghi lại vì database có thể đã ghi | Thủ công: khách kiểm tra rồi gửi lại |
| 05 rollback | Như trên | Bản cũ cũng không khỏe | Cùng playbook kiểm tra | Fail-closed, máy lỗi ở lại trạng thái `down` | Thủ công |
| 03 create | LXC mới | Apply dở dang | `attempted` và không `applied` | Fail-closed; lần sau dừng vì máy đã có trên Proxmox mà chưa ghi vào capacity | Thủ công |
| 03 configure, verify | LXC mới, upstream LB, target Prometheus | Cài đặt lỗi, máy không khỏe | Healthcheck 3 lớp | Bù trừ: lưu chẩn đoán, gỡ khỏi LB và Prometheus, xóa đúng VMID vừa tạo, kiểm tra pool cũ | Tự động |
| 03 cleanup | Như trên | Plan xóa sai máy | Gate so danh sách VMID chính xác | Fail-closed | Thủ công |
| 04 check | Không | Số máy không hợp lệ, file lệch với Proxmox, máy ở lại hỏng, thiếu số liệu tải | `plan_scale_in.py`, healthcheck từng máy | Fail-closed, chưa đổi gì | Thủ công |
| 04 drain | Upstream LB, tắt app trên máy sắp xóa | LB lỗi, request hoặc giao dịch không xong, VIP không trả lời | `nginx -t`, đếm kết nối, hỏi VIP | Bật lại app, rollback Nginx theo capacity đã ghi (`restore`) | Tự động |
| 04 delete, chưa xóa | Không | Plan đổi khác danh sách | Gate so danh sách VMID chính xác, `attempted=false` | Bật lại app, rollback Nginx (`restore`) | Tự động |
| 04 delete, đã bắt đầu | LXC, file capacity | Xóa dở dang | `attempted` và không `applied` | Retry một lần với các máy còn sót; vẫn lỗi thì fail-closed, giữ state và capacity cũ | Tự động, rồi thủ công: bấm lại 04 cùng số |
| 04 clean | Nginx, target Prometheus | Playbook lỗi, máy ở lại hỏng | Kiểm tra cả cụm và VIP | Fail-closed, không tạo lại máy | Thủ công: bấm lại 04 cùng số |
| 04 restore | App vừa tắt, upstream LB | App không lên, LB vẫn lỗi | Healthcheck app, kiểm tra LB và VIP | Fail-closed | Thủ công |
| Vòng lặp autoscale, đo và quyết định | Không | Prometheus, GitHub, token hoặc file số máy lỗi; không máy nào trả số liệu | Lỗi khi đọc từng nguồn | Fail-closed: đứng yên, ghi lý do vào log; 15 giây sau hỏi lại | Tự động |
| Vòng lặp autoscale, gọi workflow | Tạo một run `03` hoặc `04` | GitHub từ chối hoặc không trả lời | Mã HTTP | Nghỉ 60 giây rồi đo lại từ đầu, không gửi lại mù quáng: run có thể đã được tạo | Tự động |
| Vòng lặp autoscale, workflow hỏng lặp lại | Không | 2 lần xong gần nhất của `03` (hoặc `04`) không xanh | Hỏi lịch sử run | Fail-closed: khóa đúng workflow đó | Thủ công: một lần chạy tay xanh |
| 00 build | Máy tạm, file nén, template mới | Cài đặt lỗi, bị hủy | Exit code, kiểm tra vai trò, `verify` | Bù trừ: xóa máy do lần này tạo. Số đã có máy thì fail-closed | Tự động; bị hủy thì thủ công |
