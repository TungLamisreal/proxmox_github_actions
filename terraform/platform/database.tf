locals {
  database_template_ids = {
    node1 = 9001
    node2 = 9002
    node3 = 9003
  }
}

resource "proxmox_virtual_environment_vm" "database" {
  count       = local.cluster.groups.database.count
  name        = "db-0${count.index + 1}"
  description = "MeowCloud Database KVM (${count.index == 0 ? "Primary" : "Standby"})"
  tags        = ["meowcloud", "database", "stateful"]

  node_name = local.cluster.nodes[(count.index + 1) % length(local.cluster.nodes)]

  vm_id = local.cluster.groups.database.first_vmid + count.index

  on_boot = true
  started = true

  lifecycle {
    ignore_changes = [node_name, clone]
  }

  agent {
    enabled = true
    timeout = "15m"
  }

  clone {
    node_name = local.cluster.nodes[(count.index + 1) % length(local.cluster.nodes)]
    vm_id     = local.database_template_ids[local.cluster.nodes[(count.index + 1) % length(local.cluster.nodes)]]
    full      = true
  }

  cpu {
    cores   = 2
    sockets = 1
    type    = "host"
  }

  memory {
    dedicated = 2048
    floating  = 0
  }

  scsi_hardware = "virtio-scsi-single"

  disk {
    datastore_id = "general_pool"
    interface    = "scsi0"
    size         = 10
    file_format  = "raw"
    iothread     = true
    ssd          = true
    discard      = "on"
  }

  disk {
    datastore_id = "db_pool"
    interface    = "scsi1"
    size         = 32
    file_format  = "raw"
    iothread     = true
    ssd          = true
    discard      = "on"
    backup       = true
  }

  network_device {
    bridge   = local.cluster.network.bridge
    model    = "virtio"
    firewall = true
  }

  initialization {
    datastore_id = "general_pool"
    interface    = "ide2"

    dns {
      servers = ["1.1.1.1", "8.8.8.8"]
    }

    ip_config {
      ipv4 {
        address = "${local.cluster.network.prefix}.${local.cluster.groups.database.first_host + count.index}/24"
        gateway = local.cluster.network.gateway
      }
    }

    user_account {
      username = "root"
      keys     = [trimspace(file(var.ssh_public_key_path))]
    }
  }

  operating_system {
    type = "l26"
  }
}

resource "proxmox_virtual_environment_firewall_options" "database" {
  count     = local.cluster.groups.database.count
  node_name = proxmox_virtual_environment_vm.database[count.index].node_name
  vm_id     = proxmox_virtual_environment_vm.database[count.index].vm_id

  enabled       = true
  ipfilter      = true
  macfilter     = true
  dhcp          = false
  input_policy  = "DROP"
  output_policy = "ACCEPT"
}

resource "proxmox_virtual_environment_firewall_rules" "database" {
  count     = local.cluster.groups.database.count
  node_name = proxmox_virtual_environment_vm.database[count.index].node_name
  vm_id     = proxmox_virtual_environment_vm.database[count.index].vm_id

  rule {
    security_group = "sg_db"
    iface          = "net0"
    enabled        = true
  }
}

resource "proxmox_virtual_environment_firewall_ipset" "database" {
  count     = local.cluster.groups.database.count
  node_name = proxmox_virtual_environment_vm.database[count.index].node_name
  vm_id     = local.cluster.groups.database.first_vmid + count.index
  name      = "ipfilter-net0"
  comment   = "CR-MEOWCLOUD-DB-001: Allowed guest IPv4 for net0"

  cidr {
    name    = "${local.cluster.network.prefix}.${local.cluster.groups.database.first_host + count.index}"
    comment = "db-0${count.index + 1} net0 IPv4"
  }
}
