# Workflow 05: deploy ứng dụng

```
PR:                    build ─────────────────────────────────────────→ summary
main hoặc chạy tay:    build → migrate → deploy → verify ─────────────→ summary
                                            └─ một trong hai lỗi ─→ rollback ─┘
```

## Khi nào chạy

| Sự kiện | Việc xảy ra |
|---|---|
| PR đổi `apps/**` | Build và test, không đẩy image, không chạm cụm |
| Push vào `main` đổi `apps/**` | Deploy khi `MEOWCLOUD_APP_CICD_ENABLED=true`; ngược lại chỉ in cảnh báo |
| Chạy tay | Luôn deploy branch được chọn |

Cần chạy trước: 01 (tạo máy) và 06 `deploy` (tạo database).

## Từng máy được thay như thế nào

```
tải image → rút khỏi LB → chờ hết request dở → thay container → healthcheck → đưa lại vào LB
```

- Máy bị rút có chữ `down` trong `/etc/nginx/conf.d/loadbalancer.conf` trên cả hai LB.
- Kết nối được đếm trên LB. Đếm trên máy ứng dụng luôn ra 0 vì Docker chuyển tiếp cổng.
- Máy không khỏe thì ở lại trạng thái `down`, workflow dừng và `rollback` bắt đầu.

## Giao kèo của image

| Image | Phải có |
|---|---|
| Backend | Cổng 5000; `/health`, `/version`, `/db-health`; đọc `DB_*` từ biến môi trường; lệnh `migrate` chạy lại nhiều lần được |
| Frontend | Cổng 80; `/version.json` |

Khâu deploy không biết ứng dụng viết bằng ngôn ngữ gì.

## Khi có lỗi

| Lỗi ở | Hệ quả | Việc cần làm |
|---|---|---|
| `build` | Không có gì thay đổi | Sửa code |
| `migrate` | App cũ vẫn chạy, schema có thể đã đổi | Viết migration sửa tiếp; không tự hạ schema |
| `deploy`, `verify` | `rollback` đưa mọi máy về bản trong `app-release.json` và kiểm tra lại; workflow vẫn đỏ | Sửa code rồi deploy lại |
| `rollback` | Dừng, giữ nguyên hiện trạng | Xem log, kiểm tra từng máy |

App cũ phải chạy được với schema mới: thêm cột trước, xóa cột ở bản sau. PR có test cho việc này.

## Kiểm tra sau khi deploy, chỉ đọc

```sh
cat /opt/meowcloud-iac/state/app-release.json
python3 scripts/check_release.py
```

Không in `demo_token` hay mật khẩu trong `meowcrud.json`.
