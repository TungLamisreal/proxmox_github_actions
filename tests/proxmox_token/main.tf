terraform {
  required_providers {
    proxmox = {
      source  = "bpg/proxmox"
      version = "= 0.119.0"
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

provider "proxmox" {
  endpoint  = "https://${var.proxmox_host}:8006/"
  api_token = "${var.proxmox_api_token_id}=${var.proxmox_api_token_secret}"
}

locals {
  cluster       = jsondecode(file("${path.module}/../../config/cluster.json"))
  templates     = local.cluster.templates
  backend       = local.cluster.groups.backend
  template_node = local.cluster.nodes[0]
  other_node    = local.cluster.nodes[1]
}

module "container" {
  source = "../../terraform/modules/app-pool"

  name            = "backend"
  hostname_prefix = "token-test"
  machine_count   = 1
  node_map        = {}
  nodes           = [local.other_node]
  network         = local.cluster.network
  template        = { node_name = local.template_node, vm_id = local.templates.app }

  pool = {
    first_vmid = local.templates.build_container + 1
    first_host = local.backend.first_host + local.backend.max - 1
    baseline   = 1
    max        = 1
    cores      = 1
    memory_mb  = 512
  }
}

resource "proxmox_virtual_environment_vm" "database" {
  name      = "token-test-database"
  node_name = local.other_node
  vm_id     = local.templates.build_container + 2
  on_boot   = false
  started   = false

  clone {
    node_name = local.template_node
    vm_id     = local.templates.database
    full      = true
  }

  disk {
    datastore_id = "db_pool"
    interface    = "scsi1"
    size         = 1
    file_format  = "raw"
  }

  cpu {
    cores = 2
    type  = "host"
  }

  network_device {
    bridge   = local.cluster.network.bridge
    firewall = true
  }

  initialization {
    datastore_id = "general_pool"
    interface    = "ide2"

    ip_config {
      ipv4 {
        address = "dhcp"
      }
    }
  }
}

output "created" {
  value = {
    container = module.container.machines
    database  = proxmox_virtual_environment_vm.database.vm_id
  }
}
