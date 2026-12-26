variable "name" {
  type = string
}

variable "hostname_prefix" {
  type = string
}

variable "machine_count" {
  type = number

  validation {
    condition     = var.machine_count >= var.pool.baseline && var.machine_count <= var.pool.max
    error_message = "The ${var.name} pool must have ${var.pool.baseline} to ${var.pool.max} machines."
  }
}

variable "node_map" {
  type = map(string)
}

variable "nodes" {
  type = list(string)
}

variable "network" {
  type = object({
    prefix  = string
    gateway = string
    bridge  = string
  })
}

variable "pool" {
  type = object({
    first_vmid = number
    first_host = number
    baseline   = number
    max        = number
    cores      = number
    memory_mb  = number
  })
}

variable "template" {
  type = object({
    node_name = string
    vm_id     = number
  })
}
