terraform {
  required_version = ">= 1.9.0"

  required_providers {
    proxmox = {
      source  = "bpg/proxmox"
      version = "= 0.119.0"
    }
  }

  backend "local" {
    path = "/opt/meowcloud-iac/state/app.tfstate"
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
}

module "backend" {
  source = "../modules/app-pool"

  name            = "backend"
  hostname_prefix = "be"
  machine_count   = var.backend_count
  node_map        = var.backend_node_map
  nodes           = local.cluster.nodes
  network         = local.cluster.network
  pool            = local.cluster.groups.backend
  template        = { node_name = var.template_node, vm_id = var.template_vmid }
}

module "frontend" {
  source = "../modules/app-pool"

  name            = "frontend"
  hostname_prefix = "fe"
  machine_count   = var.frontend_count
  node_map        = var.frontend_node_map
  nodes           = local.cluster.nodes
  network         = local.cluster.network
  pool            = local.cluster.groups.frontend
  template        = { node_name = var.template_node, vm_id = var.template_vmid }
}

output "machines" {
  value = {
    backend  = module.backend.machines
    frontend = module.frontend.machines
  }
}
