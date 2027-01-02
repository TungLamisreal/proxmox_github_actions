packer {
  required_plugins {
    proxmox = {
      version = "= 1.2.4"
      source  = "github.com/hashicorp/proxmox"
    }
  }
}

variable "proxmox_host" {
  type = string
}

variable "proxmox_api_token_id" {
  type = string
}

variable "proxmox_api_token_secret" {
  type      = string
  sensitive = true
}

locals {
  cluster   = jsondecode(file("../config/cluster.json"))
  templates = local.cluster.templates
  workspace = "/tmp/meowcloud-database-template"
}

source "proxmox-clone" "database" {
  proxmox_url              = "https://${var.proxmox_host}:8006/api2/json"
  username                 = var.proxmox_api_token_id
  token                    = var.proxmox_api_token_secret
  insecure_skip_tls_verify = true

  node                 = local.cluster.nodes[0]
  clone_vm_id          = local.templates.database_seed
  vm_id                = local.templates.database
  template_name        = "meowcloud-database-template"
  template_description = "MeowCloud database template"
  full_clone           = true

  os              = "l26"
  scsi_controller = "virtio-scsi-single"
  qemu_agent      = true

  cloud_init_disable_upgrade_packages = true

  network_adapters {
    model  = "virtio"
    bridge = local.cluster.network.bridge
  }

  ipconfig {
    ip = "dhcp"
  }

  ssh_username         = "root"
  ssh_private_key_file = local.cluster.ssh.guest_key
  ssh_timeout          = "10m"
}

build {
  sources = ["source.proxmox-clone.database"]

  provisioner "shell" {
    inline = ["mkdir ${local.workspace}"]
  }

  provisioner "file" {
    source      = "${path.root}/scripts/"
    destination = local.workspace
  }

  provisioner "shell" {
    environment_vars = ["LC_ALL=C.UTF-8", "LANG=C.UTF-8"]
    inline = [
      "systemctl stop apt-daily.timer apt-daily-upgrade.timer 2>/dev/null || true",
      "bash ${local.workspace}/01-base-packages.sh",
      "bash ${local.workspace}/02-docker-install.sh",
      "bash ${local.workspace}/11-preload-db-image.sh",
      "bash ${local.workspace}/03-kvm-specific.sh",
      "bash ${local.workspace}/40-image-role-gate.sh db",
      "bash ${local.workspace}/99-cleanup-sanitize.sh",
    ]
  }
}
