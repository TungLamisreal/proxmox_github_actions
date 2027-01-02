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
