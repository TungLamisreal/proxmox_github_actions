mock_provider "proxmox" {}

variables {
  proxmox_host             = "192.0.2.1"
  proxmox_api_token_id     = "ci@pve!ci"
  proxmox_api_token_secret = "test"
  ssh_public_key_path      = "tests/fixtures/public_key.txt"
  database_template_node   = "node1"
}

run "guests_keep_their_identity" {
  command = plan

  assert {
    condition = (
      proxmox_virtual_environment_container.observer.vm_id == 121 &&
      proxmox_virtual_environment_container.tunnel[*].vm_id == [131, 132, 133] &&
      proxmox_virtual_environment_container.loadbalancer[*].vm_id == [141, 142] &&
      proxmox_virtual_environment_vm.database[*].vm_id == [271, 272]
    )
    error_message = "Unexpected VMID"
  }

  assert {
    condition = (
      proxmox_virtual_environment_container.observer.node_name == "node1" &&
      proxmox_virtual_environment_container.tunnel[*].node_name == ["node1", "node2", "node3"] &&
      proxmox_virtual_environment_container.loadbalancer[*].node_name == ["node1", "node2"] &&
      proxmox_virtual_environment_vm.database[*].node_name == ["node2", "node3"]
    )
    error_message = "Unexpected node placement"
  }

  assert {
    condition = (
      proxmox_virtual_environment_container.loadbalancer[*].initialization[0].hostname == ["lb-master", "lb-backup"] &&
      proxmox_virtual_environment_vm.database[*].name == ["db-01", "db-02"]
    )
    error_message = "HA policy and RBD recovery match guests by these names"
  }
}

run "every_guest_routes_through_the_gateway" {
  command = plan

  assert {
    condition = {
      for guest in concat(
        [proxmox_virtual_environment_container.observer],
        proxmox_virtual_environment_container.tunnel,
        proxmox_virtual_environment_container.loadbalancer,
      ) : guest.vm_id => guest.initialization[0].ip_config[0].ipv4[0].address
      if guest.initialization[0].ip_config[0].ipv4[0].gateway == "192.168.150.1"
      } == {
      "121" = "192.168.150.21/24"
      "131" = "192.168.150.51/24"
      "132" = "192.168.150.52/24"
      "133" = "192.168.150.53/24"
      "141" = "192.168.150.61/24"
      "142" = "192.168.150.62/24"
    }
    error_message = "Unexpected container address or gateway"
  }

  assert {
    condition = {
      for guest in proxmox_virtual_environment_vm.database :
      guest.vm_id => guest.initialization[0].ip_config[0].ipv4[0].address
      if guest.initialization[0].ip_config[0].ipv4[0].gateway == "192.168.150.1"
    } == { "271" = "192.168.150.71/24", "272" = "192.168.150.72/24" }
    error_message = "Unexpected database address or gateway"
  }
}

run "databases_return_memory_without_an_automatic_restart" {
  command = plan

  assert {
    condition = alltrue([
      for guest in proxmox_virtual_environment_vm.database :
      guest.memory[0].dedicated == 2048 && guest.memory[0].floating == 1536
    ])
    error_message = "Each database must keep at least 1536 of its 2048 MB"
  }

  assert {
    condition     = proxmox_virtual_environment_vm.database[*].reboot_after_update == [false, false]
    error_message = "Terraform must never restart a running database"
  }
}

run "databases_keep_their_disks_and_ssh_key" {
  command = plan

  assert {
    condition = alltrue([
      for guest in proxmox_virtual_environment_vm.database :
      { for disk in guest.disk : disk.interface => [disk.datastore_id, tostring(disk.size)] } == {
        scsi0 = ["general_pool", "10"]
        scsi1 = ["db_pool", "32"]
      }
    ])
    error_message = "Unexpected database disks"
  }

  assert {
    condition = alltrue([
      for guest in proxmox_virtual_environment_vm.database :
      guest.clone[0].vm_id == local.cluster.templates.database && guest.clone[0].node_name == "node1" && guest.node_name != "node1"
    ])
    error_message = "Every database must be a clone of the template on the node that holds it"
  }

  assert {
    condition     = proxmox_virtual_environment_vm.database[0].initialization[0].user_account[0].keys == tolist(["ssh-ed25519 test-key"])
    error_message = "Cloud-init must install the public key without a trailing newline"
  }
}

run "firewall_allows_only_known_addresses" {
  command = plan

  assert {
    condition     = proxmox_virtual_environment_firewall_ipset.loadbalancer[1].cidr[*].name == tolist(["192.168.150.100", "192.168.150.62"])
    error_message = "Load balancers must be allowed to hold the VIP"
  }

  assert {
    condition = alltrue([
      for options in concat(
        [proxmox_virtual_environment_firewall_options.observer],
        proxmox_virtual_environment_firewall_options.tunnel,
        proxmox_virtual_environment_firewall_options.loadbalancer,
        proxmox_virtual_environment_firewall_options.database,
      ) : options.enabled && options.input_policy == "DROP" && options.ipfilter
    ])
    error_message = "Every guest must drop unsolicited input and filter spoofed addresses"
  }
}

run "no_machine_starts_with_its_node" {
  command = plan

  assert {
    condition = !anytrue(concat(
      [proxmox_virtual_environment_container.observer.start_on_boot],
      proxmox_virtual_environment_container.tunnel[*].start_on_boot,
      proxmox_virtual_environment_container.loadbalancer[*].start_on_boot,
      proxmox_virtual_environment_vm.database[*].on_boot,
    ))
    error_message = "Machines starting together would overload the shared disk"
  }
}
