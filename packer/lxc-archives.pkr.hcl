locals {
  cluster   = jsondecode(file("${path.root}/../config/cluster.json"))
  templates = local.cluster.templates
  workspace = "/tmp/meowcloud-archives"
}

source "null" "proxmox" {
  communicator         = "ssh"
  ssh_host             = local.cluster.network.node_addresses[local.cluster.nodes[0]]
  ssh_username         = "root"
  ssh_private_key_file = local.cluster.ssh.pve_key
}

build {
  sources = ["source.null.proxmox"]

  provisioner "shell" {
    inline = ["rm -rf ${local.workspace}", "mkdir ${local.workspace}"]
  }

  provisioner "file" {
    source      = "${path.root}/scripts/"
    destination = local.workspace
  }

  provisioner "file" {
    source      = "${path.root}/../monitoring/grafana/download.sh"
    destination = "${local.workspace}/download-grafana.sh"
  }

  provisioner "shell" {
    environment_vars = [
      "ARCHIVE_STORAGE=${local.templates.storage}",
      "ARCHIVE_DIRECTORY=/mnt/pve/${local.templates.storage}/template/cache",
      "DISK_STORAGE=general_pool",
      "BRIDGE=${local.cluster.network.bridge}",
      "BUILD_CONTAINER=${local.templates.build_container}",
      "DEBIAN_ARCHIVE=${local.templates.debian}",
      "BASE_ARCHIVE=${local.templates.archives.base}",
      "LOADBALANCER_ARCHIVE=${local.templates.archives.loadbalancer}",
      "OBSERVER_ARCHIVE=${local.templates.archives.observer}",
      "TUNNEL_ARCHIVE=${local.templates.archives.tunnel}",
    ]
    inline = ["bash ${local.workspace}/build-archives.sh", "rm -rf ${local.workspace}"]
  }
}
