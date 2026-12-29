mock_provider "proxmox" {}

variables {
  name            = "backend"
  hostname_prefix = "be"
  machine_count   = 5
  node_map        = { "154" = "node3" }
  nodes           = ["node1", "node2", "node3"]
  template        = { node_name = "node2", vm_id = 9101 }

  network = {
    prefix  = "192.168.150"
    gateway = "192.168.150.1"
    bridge  = "vmbr0"
  }

  pool = {
    first_vmid = 151
    first_host = 101
    baseline   = 3
    max        = 5
    cores      = 2
    memory_mb  = 1024
  }
}

run "fifth_machine_keeps_the_previous_configuration" {
  command = plan

  module {
    source = "../modules/app-pool"
  }

  assert {
    condition = (
      proxmox_virtual_environment_container.machine[4].vm_id == 155 &&
      proxmox_virtual_environment_container.machine[4].initialization[0].hostname == "be-5" &&
      proxmox_virtual_environment_container.machine[4].cpu[0].cores == 2 &&
      proxmox_virtual_environment_container.machine[4].memory[0].dedicated == 1024
    )
    error_message = "Unexpected identity or size"
  }

  assert {
    condition = (
      proxmox_virtual_environment_container.machine[4].initialization[0].ip_config[0].ipv4[0].address == "192.168.150.105/24" &&
      proxmox_virtual_environment_container.machine[4].initialization[0].ip_config[0].ipv4[0].gateway == "192.168.150.1"
    )
    error_message = "Unexpected network settings"
  }

  assert {
    condition = (
      proxmox_virtual_environment_container.machine[4].clone[0].vm_id == 9101 &&
      proxmox_virtual_environment_container.machine[4].clone[0].node_name == "node2" &&
      proxmox_virtual_environment_container.machine[4].clone[0].full == false
    )
    error_message = "Machine must be a linked clone of the injected template"
  }

  assert {
    condition     = proxmox_virtual_environment_container.machine[*].node_name == ["node1", "node2", "node3", "node3", "node2"]
    error_message = "node_map must win over the default spread"
  }
}

run "every_machine_is_firewalled" {
  command = plan

  module {
    source = "../modules/app-pool"
  }

  assert {
    condition = alltrue([
      for options in proxmox_virtual_environment_firewall_options.machine :
      options.enabled && options.input_policy == "DROP" && options.ipfilter
    ])
    error_message = "Firewall must drop unsolicited input and filter spoofed addresses"
  }

  assert {
    condition = (
      proxmox_virtual_environment_firewall_rules.machine[4].container_id == 155 &&
      proxmox_virtual_environment_firewall_rules.machine[4].rule[0].security_group == "sg_backend" &&
      proxmox_virtual_environment_firewall_ipset.machine[4].cidr[0].name == "192.168.150.105"
    )
    error_message = "Firewall must belong to the same machine"
  }
}

run "machine_above_max_is_rejected" {
  command = plan

  module {
    source = "../modules/app-pool"
  }

  variables {
    machine_count = 6
  }

  expect_failures = [var.machine_count]
}

run "machine_below_baseline_is_rejected" {
  command = plan

  module {
    source = "../modules/app-pool"
  }

  variables {
    machine_count = 0
  }

  expect_failures = [var.machine_count]
}

run "no_machine_starts_with_its_node" {
  command = plan

  module {
    source = "../modules/app-pool"
  }

  assert {
    condition     = !anytrue(proxmox_virtual_environment_container.machine[*].start_on_boot)
    error_message = "Machines starting together would overload the shared disk"
  }
}

run "five_machines_exist" {
  command = apply

  module {
    source = "../modules/app-pool"
  }
}

run "removing_machines_changes_nothing_on_the_ones_that_stay" {
  command = plan

  module {
    source = "../modules/app-pool"
  }

  variables {
    machine_count = 3
    node_map      = {}
    template      = { node_name = "unused", vm_id = 100 }
  }

  assert {
    condition     = proxmox_virtual_environment_container.machine[*].vm_id == [151, 152, 153]
    error_message = "The machines with the highest numbers must be removed"
  }

  assert {
    condition     = alltrue([for machine in proxmox_virtual_environment_container.machine : machine.clone[0].vm_id == 9101])
    error_message = "The template must not matter for existing machines"
  }
}
