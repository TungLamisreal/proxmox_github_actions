resource "proxmox_virtual_environment_container" "observer" {
  node_name     = local.cluster.nodes[0]
  vm_id         = local.cluster.groups.observer.first_vmid
  unprivileged  = true
  started       = true
  start_on_boot = true

  initialization {
    hostname = "observer"
    ip_config {
      ipv4 {
        address = "${local.cluster.network.prefix}.${local.cluster.groups.observer.first_host}/24"
        gateway = local.cluster.network.gateway
      }
    }
    user_account {
      keys = [trimspace(file(var.ssh_public_key_path))]
    }
  }

  operating_system {
    template_file_id = "shared-fs:vztmpl/meowcloud-lxc-observer-debian12-v2.tar.zst"
    type             = "debian"
  }

  cpu { cores = 2 }
  memory { dedicated = 2048 }
  disk {
    datastore_id = "general_pool"
    size         = 15
  }

  network_interface {
    name     = "eth0"
    bridge   = local.cluster.network.bridge
    firewall = true
  }

  features {
    nesting = true
  }

  lifecycle {
    ignore_changes = [node_name]
  }
}

resource "proxmox_virtual_environment_firewall_options" "observer" {
  node_name     = proxmox_virtual_environment_container.observer.node_name
  container_id  = proxmox_virtual_environment_container.observer.vm_id
  enabled       = true
  input_policy  = "DROP"
  output_policy = "ACCEPT"
  ipfilter      = true
}

resource "proxmox_virtual_environment_firewall_rules" "observer" {
  node_name    = proxmox_virtual_environment_container.observer.node_name
  container_id = proxmox_virtual_environment_container.observer.vm_id

  rule {
    security_group = "sg_observer"
    iface          = "net0"
    enabled        = true
  }
}

resource "proxmox_virtual_environment_firewall_ipset" "observer" {
  node_name    = proxmox_virtual_environment_container.observer.node_name
  container_id = proxmox_virtual_environment_container.observer.vm_id
  name         = "ipfilter-net0"
  comment      = "Allowed IP for Observer net0"

  cidr {
    name    = "${local.cluster.network.prefix}.${local.cluster.groups.observer.first_host}"
    comment = "Observer IPv4"
  }
}
