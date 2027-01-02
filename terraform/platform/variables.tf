variable "proxmox_host" {
  type = string
}

variable "proxmox_api_token_id" {
  type    = string
  default = "root@pam!iac-token"
}

variable "proxmox_api_token_secret" {
  type      = string
  sensitive = true
}

variable "ssh_public_key_path" {
  type    = string
  default = null
}

variable "database_template_node" {
  type = string
}
