resource "proxmox_virtual_environment_container" "tunnel" {
  count = local.cluster.groups.tunnel.count

  node_name     = local.cluster.nodes[count.index % length(local.cluster.nodes)]
  vm_id         = local.cluster.groups.tunnel.first_vmid + count.index
  unprivileged  = true
  started       = true
  start_on_boot = false

  lifecycle {
    ignore_changes = [operating_system[0].template_file_id]
  }

  initialization {
    hostname = "tunnel-${count.index + 1}"

    ip_config {
      ipv4 {
        address = "${local.cluster.network.prefix}.${local.cluster.groups.tunnel.first_host + count.index}/24"
        gateway = local.cluster.network.gateway
      }
    }

    user_account {
      keys = [local.ssh_public_key]
    }
  }

  operating_system {
    template_file_id = local.archives.tunnel
    type             = "debian"
  }

  cpu { cores = 1 }
  memory { dedicated = 512 }
  disk {
    datastore_id = "general_pool"
    size         = 4
  }

  network_interface {
    name     = "eth0"
    bridge   = local.cluster.network.bridge
    firewall = true
  }

  features {
    nesting = true
  }
}

resource "proxmox_virtual_environment_firewall_options" "tunnel" {
  count         = local.cluster.groups.tunnel.count
  node_name     = proxmox_virtual_environment_container.tunnel[count.index].node_name
  container_id  = proxmox_virtual_environment_container.tunnel[count.index].vm_id
  enabled       = true
  input_policy  = "DROP"
  output_policy = "ACCEPT"
  ipfilter      = true
}

resource "proxmox_virtual_environment_firewall_rules" "tunnel" {
  count        = local.cluster.groups.tunnel.count
  node_name    = proxmox_virtual_environment_container.tunnel[count.index].node_name
  container_id = proxmox_virtual_environment_container.tunnel[count.index].vm_id

  rule {
    security_group = "sg_tunnel"
    iface          = "net0"
    enabled        = true
  }
}

resource "proxmox_virtual_environment_firewall_ipset" "tunnel" {
  count        = local.cluster.groups.tunnel.count
  node_name    = proxmox_virtual_environment_container.tunnel[count.index].node_name
  container_id = proxmox_virtual_environment_container.tunnel[count.index].vm_id
  name         = "ipfilter-net0"
  comment      = "Allowed IP for Tunnel net0"

  cidr {
    name    = "${local.cluster.network.prefix}.${local.cluster.groups.tunnel.first_host + count.index}"
    comment = "tunnel-0${count.index + 1} net0 IPv4"
  }
}
