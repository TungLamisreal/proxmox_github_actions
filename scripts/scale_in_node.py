#!/usr/bin/env python3
import os
import sys
import json
import argparse

from meowcloud import inventory
from meowcloud.config import address, load_cluster, vmid
from meowcloud.state import StateError, read_json, write_json_atomic

PORTS = {"backend": 5000, "frontend": 80}
STATE_FILE = "/opt/meowcloud-iac/state/autoscale.tfvars.json"
INVENTORY_FILE = "/opt/meowcloud-iac/ansible/inventory.ini"

def parse_args():
    parser = argparse.ArgumentParser(description="MeowCloud Scale-In LIFO Selector & Inventory Renderer")
    parser.add_argument("--target", choices=["backend", "frontend"], required=True, help="Phân hệ cần thu hồi (backend | frontend)")
    parser.add_argument("--dry-run", action="store_true", help="Chỉ in kế hoạch thu hồi, không sửa file")
    return parser.parse_args()

def main():
    args = parse_args()

    if not os.path.exists(STATE_FILE):
        print(f"[!] Không tìm thấy {STATE_FILE}. Hệ thống đang ở mức cơ sở (3 LXC).", file=sys.stderr)
        sys.exit(3)

    try:
        state = read_json(STATE_FILE)
    except StateError as error:
        sys.exit(f"[!] {error}")

    cluster = load_cluster()
    for pool in PORTS:
        state.setdefault(f"{pool}_count", cluster["groups"][pool]["baseline"])

    count = state[f"{args.target}_count"]
    baseline = cluster["groups"][args.target]["baseline"]
    if count <= baseline:
        print(f"[*] TỪ CHỐI SCALE-IN: {args.target.capitalize()} đang ở mức sàn tối thiểu ({count}/{baseline}).", file=sys.stderr)
        sys.exit(3)

    retiring_index = count - 1
    retiring_vmid = str(vmid(cluster, args.target, retiring_index))
    retiring_ip = address(cluster, args.target, retiring_index)
    retiring_host = f"{args.target}-0{count}"
    retiring_port = PORTS[args.target]
    retiring_node = state.get(f"{args.target}_node_map", {}).pop(retiring_vmid, "unknown")
    state[f"{args.target}_count"] = count - 1

    print("=== KẾ HOẠCH THU HỒI TÀI NGUYÊN (SCALE-IN LIFO) ===", file=sys.stderr)
    print(f"[-] Phân hệ       : {args.target.upper()}", file=sys.stderr)
    print(f"[-] Máy thu hồi   : {retiring_host} (VMID: {retiring_vmid} | IP: {retiring_ip}:{retiring_port} | Node: {retiring_node})", file=sys.stderr)
    print(f"[-] Số lượng mới  : Backend={state['backend_count']} | Frontend={state['frontend_count']}", file=sys.stderr)

    result_meta = {
        "target": args.target,
        "retiring_vmid": retiring_vmid,
        "retiring_ip": retiring_ip,
        "retiring_host": retiring_host,
        "retiring_port": retiring_port,
        "retiring_node": retiring_node
    }

    if args.dry_run:
        print("[*] CHẾ ĐỘ DRY-RUN:", file=sys.stderr)
        print(json.dumps(result_meta))
        sys.exit(0)

    write_json_atomic(STATE_FILE, state)
    print(f"[*] Đã cập nhật {STATE_FILE}", file=sys.stderr)

    inv_content = inventory.render(cluster, state["backend_count"], state["frontend_count"])
    with open(INVENTORY_FILE, "w") as f:
        f.write(inv_content)
    print(f"[*] Đã đồng bộ {INVENTORY_FILE} (Backend={state['backend_count']}, Frontend={state['frontend_count']}).", file=sys.stderr)

    print(json.dumps(result_meta))
    sys.exit(0)

if __name__ == "__main__":
    main()
