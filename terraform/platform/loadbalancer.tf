resource "proxmox_virtual_environment_container" "loadbalancer" {
  count = local.cluster.groups.loadbalancer.count

  node_name     = local.cluster.nodes[count.index % length(local.cluster.nodes)]
  vm_id         = local.cluster.groups.loadbalancer.first_vmid + count.index
  unprivileged  = true
  started       = true
  start_on_boot = true

  lifecycle {
    ignore_changes = [node_name]
  }

  initialization {
    hostname = count.index == 0 ? "lb-master" : "lb-backup"

    ip_config {
      ipv4 {
        address = "${local.cluster.network.prefix}.${local.cluster.groups.loadbalancer.first_host + count.index}/24"
        gateway = local.cluster.network.gateway
      }
    }

    user_account {
      keys = [trimspace(file(var.ssh_public_key_path))]
    }
  }

  operating_system {
    template_file_id = "shared-fs:vztmpl/meowcloud-lxc-lb-debian12-v2.tar.zst"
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

resource "proxmox_virtual_environment_firewall_options" "loadbalancer" {
  count         = local.cluster.groups.loadbalancer.count
  node_name     = proxmox_virtual_environment_container.loadbalancer[count.index].node_name
  container_id  = proxmox_virtual_environment_container.loadbalancer[count.index].vm_id
  enabled       = true
  input_policy  = "DROP"
  output_policy = "ACCEPT"
  ipfilter      = true
}

resource "proxmox_virtual_environment_firewall_rules" "loadbalancer" {
  count        = local.cluster.groups.loadbalancer.count
  node_name    = proxmox_virtual_environment_container.loadbalancer[count.index].node_name
  container_id = proxmox_virtual_environment_container.loadbalancer[count.index].vm_id

  rule {
    security_group = "sg_lb"
    iface          = "net0"
    enabled        = true
  }
}

resource "proxmox_virtual_environment_firewall_ipset" "loadbalancer" {
  count        = local.cluster.groups.loadbalancer.count
  node_name    = proxmox_virtual_environment_container.loadbalancer[count.index].node_name
  container_id = proxmox_virtual_environment_container.loadbalancer[count.index].vm_id
  name         = "ipfilter-net0"
  comment      = "Allowed IP and VIP for LB net0"

  cidr {
    name    = local.cluster.network.vip
    comment = "Keepalived VIP"
  }

  cidr {
    name    = "${local.cluster.network.prefix}.${local.cluster.groups.loadbalancer.first_host + count.index}"
    comment = "lb-0${count.index + 1} net0 IPv4"
  }
}
