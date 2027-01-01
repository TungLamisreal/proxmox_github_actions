locals {
  cluster   = jsondecode(file("${path.root}/../config/cluster.json"))
  templates = local.cluster.templates
  workspace = "/tmp/meowcloud-app-template"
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
    source      = "${local.cluster.ssh.guest_key}.pub"
    destination = "${local.workspace}/guest.pub"
  }

  provisioner "shell" {
    environment_vars = [
      "ARCHIVE_STORAGE=${local.templates.storage}",
      "DISK_STORAGE=general_pool",
      "BRIDGE=${local.cluster.network.bridge}",
      "BASE_ARCHIVE=${local.templates.archives.base}",
      "APP_TEMPLATE=${local.templates.app}",
      "APP_MARKER=${local.templates.app_marker}",
      "GUEST_PUBLIC_KEY=${local.workspace}/guest.pub",
    ]
    inline = ["bash ${local.workspace}/build-app-template.sh", "rm -rf ${local.workspace}"]
  }
}
