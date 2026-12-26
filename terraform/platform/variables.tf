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

variable "ssh_public_key_path" {
  type    = string
  default = "/home/github-runner/.ssh/id_ed25519.pub"
}
