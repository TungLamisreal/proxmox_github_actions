terraform {
  required_version = ">= 1.9.0"

  required_providers {
    proxmox = {
      source  = "bpg/proxmox"
      version = "= 0.119.0"
    }
  }

  backend "local" {
    path = "/opt/meowcloud-iac/state/platform.tfstate"
  }
}

provider "proxmox" {
  endpoint  = var.proxmox_api_url
  api_token = "${var.proxmox_api_token_id}=${var.proxmox_api_token_secret}"
  insecure  = true

  ssh {
    agent       = false
    username    = "root"
    private_key = file(coalesce(var.ssh_private_key_path, local.cluster.ssh.pve_key))
  }
}

locals {
  cluster = jsondecode(file("${path.module}/../../config/cluster.json"))

  ssh_public_key = trimspace(file(coalesce(var.ssh_public_key_path, "${local.cluster.ssh.guest_key}.pub")))

  archives = {
    for group, name in local.cluster.templates.archives :
    group => "${local.cluster.templates.storage}:vztmpl/${name}"
  }
}
