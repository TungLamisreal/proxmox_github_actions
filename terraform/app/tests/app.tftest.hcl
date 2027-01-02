mock_provider "proxmox" {}

variables {
  proxmox_host             = "192.0.2.1"
  proxmox_api_token_id     = "ci@pve!ci"
  proxmox_api_token_secret = "test"
  template_node            = "node2"
  template_vmid            = 9101
}

run "baseline_creates_three_machines_per_pool" {
  command = plan

  variables {
    backend_count  = 3
    frontend_count = 3
  }

  assert {
    condition = output.machines == {
      backend  = { "151" = "192.168.150.101", "152" = "192.168.150.102", "153" = "192.168.150.103" }
      frontend = { "171" = "192.168.150.171", "172" = "192.168.150.172", "173" = "192.168.150.173" }
    }
    error_message = "Unexpected baseline machines: ${jsonencode(output.machines)}"
  }
}

run "pools_scale_independently" {
  command = plan

  variables {
    backend_count  = 5
    frontend_count = 3
  }

  assert {
    condition     = keys(output.machines.backend) == ["151", "152", "153", "154", "155"]
    error_message = "Backend must continue its VMID sequence"
  }

  assert {
    condition     = length(output.machines.frontend) == 3
    error_message = "Scaling backend must not change frontend"
  }
}
