terraform {
  required_providers {
    proxmox = {
      source = "bpg/proxmox"
    }
  }
}

locals {
  machines = [
    for index in range(var.machine_count) : {
      vmid    = var.pool.first_vmid + index
      address = "${var.network.prefix}.${var.pool.first_host + index}"
    }
  ]
}

resource "proxmox_virtual_environment_container" "machine" {
  count = var.machine_count

  node_name = lookup(
    var.node_map,
    tostring(local.machines[count.index].vmid),
    var.nodes[count.index % length(var.nodes)]
  )

  vm_id         = local.machines[count.index].vmid
  unprivileged  = true
  started       = true
  start_on_boot = false

  clone {
    node_name = var.template.node_name
    vm_id     = var.template.vm_id
    full      = false
  }

  initialization {
    hostname = "${var.hostname_prefix}-${count.index + 1}"

    ip_config {
      ipv4 {
        address = "${local.machines[count.index].address}/24"
        gateway = var.network.gateway
      }
    }
  }

  cpu {
    cores = var.pool.cores
  }

  memory {
    dedicated = var.pool.memory_mb
  }

  network_interface {
    name     = "eth0"
    bridge   = var.network.bridge
    firewall = true
  }

  features {
    nesting = true
  }

  lifecycle {
    ignore_changes = [node_name, clone]
  }
}

resource "proxmox_virtual_environment_firewall_options" "machine" {
  count         = var.machine_count
  node_name     = proxmox_virtual_environment_container.machine[count.index].node_name
  container_id  = proxmox_virtual_environment_container.machine[count.index].vm_id
  enabled       = true
  input_policy  = "DROP"
  output_policy = "ACCEPT"
  ipfilter      = true
}

resource "proxmox_virtual_environment_firewall_rules" "machine" {
  count        = var.machine_count
  node_name    = proxmox_virtual_environment_container.machine[count.index].node_name
  container_id = proxmox_virtual_environment_container.machine[count.index].vm_id

  rule {
    security_group = "sg_${var.name}"
    iface          = "net0"
    enabled        = true
  }
}

resource "proxmox_virtual_environment_firewall_ipset" "machine" {
  count        = var.machine_count
  node_name    = proxmox_virtual_environment_container.machine[count.index].node_name
  container_id = proxmox_virtual_environment_container.machine[count.index].vm_id
  name         = "ipfilter-net0"
  comment      = "Allowed guest IPv4 for ${title(var.name)} net0"

  cidr {
    name    = local.machines[count.index].address
    comment = "${var.name}-0${count.index + 1} net0 IPv4"
  }
}

output "machines" {
  value = { for machine in local.machines : machine.vmid => machine.address }
}
