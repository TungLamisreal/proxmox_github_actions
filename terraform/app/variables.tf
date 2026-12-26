variable "proxmox_api_url" {
  type    = string
  default = "https://192.168.150.49:8006/api2/json"
}

variable "proxmox_api_token_id" {
  type    = string
  default = "root@pam!iac-token"
}

variable "proxmox_api_token_secret" {
  type      = string
  sensitive = true
}

variable "ssh_private_key_path" {
  type    = string
  default = "/home/github-runner/.ssh/id_ed25519"
}

variable "backend_count" {
  type = number
}

variable "frontend_count" {
  type = number
}

variable "backend_node_map" {
  type    = map(string)
  default = {}
}

variable "frontend_node_map" {
  type    = map(string)
  default = {}
}

variable "template_node" {
  type = string
}

variable "template_vmid" {
  type = number
}
