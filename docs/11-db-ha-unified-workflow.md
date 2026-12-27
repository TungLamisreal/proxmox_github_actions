# MeowCloud Unified Database HA — Workflow 06

> **HISTORICAL:** this document describes the former takeover workflow. Workflow 06 now builds the cluster on empty disks with the modes `deploy`, `health` and `diagnose`. Only the firewall prerequisites below still apply.

**Current source of truth:** `.github/workflows/06-db-streaming-replication.yml`.
The former `07-db-patroni-lab.yml` has been **removed**. All PostgreSQL
replication, etcd quorum, Patroni takeover, writer HAProxy, health and manual
diagnosis are now jobs in one manually dispatched Workflow 06.

## Fresh deployment / live demo sequence

1. **00** — build golden images when needed.
2. **01** — provision exactly two KVM databases, three separate etcd voters,
   existing backend/frontend/LB/Observer and initial isolated `meowcrud`
   database. Day-0 SQL bootstrap uses DB01 `192.168.150.71` *only to create*
   the role and database before Patroni exists. The application's
   `/opt/meowcloud-iac/state/meowcrud.json` now contains `db_host:
   192.168.150.100` and port `5432`; a Day-0 baseline app may report
   DB unavailable until the following workflow is complete.
3. **06** — select `bootstrap-ha`, enter exact confirmation
   `BOOTSTRAP_MEOWCLOUD_DB_HA`. This is a **one-time operation**:
   DB-only snapshot → streaming replication if missing → verify identical
   physical lineage → etcd three voters and mTLS → HTTP /v3 gateway check
   → stage Patroni PG15 image/config/TLS → exclusive PGDATA takeover
   DB01 then DB02 → single-Primary/streaming-Replica verification
   → validate localhost replication HBA → install writer HAProxy
   on LB01 (.61) and LB02 (.62), port 5432 → check from Backend01 to
   `192.168.150.100:5432` → atomically publish VIP in credential state
   → rolling reconcile Backend Docker environments → verify all backends.
4. **05** — build/deploy CRUD frontend/backend and apply Alembic migrations
   through `192.168.150.100:5432`. The migration and rollout preflights
   refuse a direct `.71` source state.
5. **03 / 04** — autoscale out/in only after the configured writer VIP and
   live Patroni single-writer streaming checks pass. New backends inherit
   `DB_HOST=192.168.150.100`.

**Do not run workflow 06 `bootstrap-ha` again after the first Patroni
takeover**. The preflight explicitly refuses a `takeover.lock` or any
existing `meow-patroni` container on either DB guest *before* legacy
Postgres or DCS are changed.

## Already-running cluster: migration without reinstall

Run Workflow 06 `health` (blank confirmation). This checks
3/3 etcd gRPC plus Patroni-compatible HTTPS JSON gateway, actual SQL and REST
roles on DB01/02 (either can be Primary), replication stream and data
lineage, effective HBA and Backend01 TCP access to writer VIP.

If `meowcrud.json` still has `db_host=192.168.150.71`, run Workflow 06
`adopt-vip` with confirmation `ACTIVATE_DB_WRITER_VIP`. That operation
checks Patroni and writer proxy first, updates only CT120's protected
credential state, rolls out existing Backend Docker env one at a time,
and verifies that every Backend points to `.100`. It **does not stop,
reinstall, rebuild, reinitialize or promote either database**.

Run Workflow 06 `diagnose` (empty confirmation) whenever a failure occurs.
It is independently callable even if the etcd readiness check fails.
It logs bounded, redacted Docker/SQL/Patroni REST status with **no write**.

Maintenance modes `gateway-repair` and `resume` require distinct explicit
confirmations. They are *not* regular health checks and should not run on
the recovered live demo without a specific incident and reviewed runbook.
`gateway-repair` may restart etcd voters one at a time. `resume` is only
for an interrupted first-time takeover and assumes the historical DB01
first-Primary handover stage, not a DB01 that rejoined as Replica.

## Pre-existing firewall security-group prerequisites

Terraform Workflow 01 attaches `sg_db`, `sg_lb` and
`sg_observer` but currently **does not own their rule bodies**.
Therefore Workflow 06 does not silently overwrite PVE firewall policies.
Before the first `bootstrap-ha`, check the existing rules permit:
- DB01/DB02/Observer etcd mTLS client/peer traffic on TCP 2379 and 2380,
  restricted to the three voters; Patroni 2379 HTTPS gateway must be reachable.
- Both LB IPs `.61`/`.62` reaching both DBs' Patroni REST `8008`
  and PostgreSQL `5432`; keep `8008` private.
- Backend IPs reaching both LB services through VIP `.100:5432`.

Existing firewall-denied traffic fails **closed** in the DCS,
HAProxy and Backend01 TCP readiness jobs. See
`docs/08-etcd-dcs-runbook.md` and the existing PVE security-group
configuration for source-scoped rule details. A completely fresh PVE
installation requires this firewall groundwork; the repo does not yet
automate the security-group rule definitions.

## Proxmox HA (Observer, both DB VMs and LB pair)

Workflow 01 manages HA services `ct:121`, `vm:271`, `vm:272`,
`ct:141` (LB01) and `ct:142` (LB02). Initial placement comes from
Terraform, not weighted PVE HA node-affinity rules:

- Observer `ct:121` starts on node1.
- DB01 `vm:271` starts on node2; DB02 `vm:272` starts on node3.
- LB01 `ct:141` starts on node1; LB02 `ct:142` starts on node2.

A real PVE 9.2 01 run failed on
`resources are in node affinity rules with multiple priorities`.
The API rejected combining weighted node-affinity (`nodeX:2,nodeY:1`)
with negative resource-affinity for the same guests. Workflow 01 now
validates and removes exactly its *five owned legacy node rules* before
creating non-strict **negative resource-affinity** rules
`meow-etcd-voter-spread` for `ct:121,vm:271,vm:272` and
`meow-lb-spread` for `ct:141,ct:142`. These are soft spread policies,
**not enforced anti-affinity guarantees**: a node outage must not prevent
HA recovery onto a surviving node. Workflow 06's live three-distinct-node
placement gate remains required before its initial etcd bootstrap.

All five managed HA services use `failback=0` and
`auto-rebalance=0`; a host recovery does not automatically relocate
them back. Terraform ignores subsequent HA-managed node relocation for
the DB, Observer, and LB guests.

Workflow 02 removes these HA registrations and rules **before** Terraform
destroy. For legacy guests with missing owned node-affinity rules,
`--allow-owned-missing-rule` is limited to destroy and requires exact
matching Terraform state ownership plus live PVE guest type/name checks.
Any unknown HA rule, conflicting policy or identity mismatch still blocks
destroy. The updated 01 can resume a previous failed HA-registration step:
all five HA services are retained, owned weighted node rules are migrated
away, and only two soft spread rules are created. A partially migrated,
ruleless service requires canonical Terraform state + live PVE ownership
proof before any write. This does not stop or restart any guest.
`ct:120` is never managed by the script. The Proxmox HA manager restarts/migrates
VMs; **Patroni** elects database Primary/Replica and protects the
writer lease. Do not manually promote a VM due solely to its HA name.

For an existing lab where VM272 is not yet in PVE HA, updating this PR
alone makes **no live HA change**. After merging, apply
`python3 scripts/pve_cluster_policy.py --mode apply-ha` from CT120's
repository checkout (requires existing PVE access) and verify
`ha-manager status` lists `vm:272` as started. The policy refuses
ambiguous or externally-owned HA entries rather than replacing them.

## Critical regression guardrails

- Patroni 4.0.6 initially failed `waiting on etcd` with HTTP 404
  `/v3`. Native `etcdctl endpoint health` alone was insufficient; the
  workflow verifies the TLS JSON gateway with 3-member responses.
- PostgreSQL `host all all 127.0.0.1/32` does **not** grant the special
  replication database. Canonical Patroni config includes physical
  replication HBA for `127.0.0.1/32` and `::1/128`. The health job
  audits live `pg_hba_file_rules` and fails on drift; it does **not**
  overwrite an already-running Patroni config.
- Existing `meow-postgres` containers must stay stopped with restart=no;
  `meow-patroni` owns PGDATA and Docker restart=always.
- Proxmox HA and Ceph MON quorum are different: a stopped/fenced VM
  may trigger failover, while a concurrent Ceph outage can cause RBD
  errors/aborted ext4 journals. Confirm `ceph -s`, PGs
  `active+clean`, and no recent storage I/O errors before demonstrating
  node failure.
- HAProxy chooses a writer with Patroni `/primary` HTTP checks, not a
  fixed DB01 hostname. The application never targets the current leader
  directly.
- **No assumed zero-RPO:** asynchronous physical streaming may lose recent
  unreplicated transactions. Measure RTO/RPO in live tests.

## Note on CI vs live validation

Pull request CI checks YAML, Ansible syntax, image compatibility, safe DAG
and state transitions using disposable test inputs. These checks **do not**
reach live Proxmox, stop VM271, test genuine Patroni election under outage,
or prove the current DB guest HBA is fixed. After merging, run Workflow 06
`health` and `diagnose` against the working lab first. Existing live
Patroni must remain installed throughout.

## Workflow 02: partial RBD destroy recovery (2026-11-04)

The destroy workflow defaults to Terraform `tf_parallelism=2` and **rejects
values above 2** (parallelism 1 remains available). It first checks RBD
storage listings from both DB hosts, verifies the cluster, unregisters only
owned HA services, then executes Terraform destroy.

If the first destroy fails, it does not blindly retry. The read-only scan
of `general_pool` and `db_pool` must prove an exact VM271/VM272 RBD
reference is missing. Before detaching that missing reference, the script
also verifies the canonical local Terraform state, matching live guest
type/name/tags, non-HA registration, stopped status, no lock, and no
unexpected disks. Existing disks are **never detached** or deleted by
the recovery helper. Only when these conditions pass is Terraform
destroy retried once. Ceph or permission errors, mismatched identity,
busy guest and unrelated Terraform failures remain red.

After Terraform returns successfully, the workflow requires Terraform
state to be empty and checks for remaining MeowCloud VM/CT IDs and RBD
images (including orphan `general_pool:vm-171-disk-0`). Unexpected
survivors keep workflow 02 red and need deliberate inspection; it never
automatically removes orphan RBD images. DB golden templates remain
outside the deletion scope and are verified afterward.

This is a guarded recovery path, **not proof** that a new live destroy
has succeeded. Do not run 01 until 02 finishes green and orphan
investigation is complete.

### PVE 9 resource-affinity API schema (2026-11-04 incident)

A real workflow 01 retry (#65) migrated all five owned weighted
node-affinity rules, then failed with
`strict: property is not defined in schema` while creating a
`resource-affinity` rule. The PVE endpoint accepts `strict` on
`node-affinity`, but **not on `resource-affinity`**. The IaC now omits
`--strict` for negative resource-affinity and has a regression test
that rejects future attempts to pass it.

On #65, **the five HA service registrations survived** and all five
weighted node rules were removed. A new 01 run on the fixed commit
must first prove those ruleless services are MeowCloud-managed via
canonical Terraform state and live guest identities, then create only
the two resource-affinity rules. No 02/VM recreation is required.

Offline CI does not demonstrate PVE runtime rule creation or its actual
failover placement behavior; both must be verified on the live cluster.

### Workflow 06 run #19: stale DB SSH host key during Patroni image transfer

After a clean `02 → 01` rebuild, DB01 (`192.168.150.71`) and DB02
(`192.168.150.72`) can have new SSH server host keys. Run #19 reached
streaming replication, full 3/3 etcd mTLS quorum and the Patroni image
build, but the image transfer in stage 08 failed against an old host key
in CT120's persistent `/home/github-runner/.ssh/known_hosts`.
**Stage 09 (PGDATA takeover) was skipped**; existing standalone DB01/02
must be audited before resuming.

The transfer now uses a temporary `known_hosts` file (mode 0600)
created and removed inside stage 08. `StrictHostKeyChecking=accept-new`
pins the first presented key for each DB *within that job* and does not
rewrite the runner's persistent trust store. This is **trust on first
use, not independent identity authentication**: appropriate only for
the controlled lab network. For production, verify/pin DB SSH public
host-key fingerprints through an authenticated Proxmox guest console or
other trusted provisioning channel before the first SSH connection.

**Recovery:** After merging the fix, dispatch a **fresh** workflow 06 on
`main` with `mode=bootstrap-ha` and its confirmation, not GitHub's
`Re-run jobs` on the old SHA. This remains subject to the existing
read-only preflight: it must prove no Patroni ownership, valid physical
streaming and acceptable etcd membership before any takeover. A healthy
existing replica is *not* reseeded, and existing etcd PKI is reused.
If the ownership guard or replication verification fails, stop and
use `diagnose` rather than manually deleting any PGDATA or etcd state.

### Workflow 06 #20 false-green incident: skipped downstream HA jobs

Run #19 completed physical streaming replication and etcd quorum but
failed at SSH image transfer before Patroni ownership takeover. Run #20
selected `bootstrap-ha` and found the already healthy DB02 streaming
replica (`bootstrap_required=false`). This correctly skipped the three
one-time physical-seeding jobs. However, the GitHub Actions DAG then
propagated the skipped seed jobs through implicit `success()` checks:
job 05 verified streaming, while **etcd, Patroni, writer VIP and final
smoke were skipped**. GitHub nevertheless marked #20 Success. Do not
treat run #20 as proof of a completed Patroni HA cutover.

The repaired workflow explicitly uses `!cancelled()` plus required
`needs.<job>.result == 'success'` on subsequent jobs. This avoids
implicit skip propagation and prevents user-cancelled workflows from
starting additional mutating database stages. For `bootstrap-ha`, a
verified existing streaming replica can bypass stages 02–04 yet must
still complete etcd verification, image stage, takeover, Patroni health,
HBA checks, writer proxy and Backend VIP reconciliation.

A final, read-only, mode-aware completion gate runs irrespective of
dependency skips. It checks every required stage's GitHub job result
and whether the physical-seeding branch was appropriately executed or
skipped. Missing, skipped, failed, or cancelled required HA stages now
cause a red workflow even when preceding jobs succeeded. This gate is
also applied to health/adopt-vip/repair/resume/diagnose modes.

**Safe recovery:** Existing streaming and no Patroni takeover were
confirmed in #20, but verify those conditions again at the live
preflight before a fresh `bootstrap-ha` run. Never reset PGDATA,
reseed DB02, or destroy the cluster merely because #20 was misleadingly
green. This change is validated offline and still requires live
workflow execution before claiming complete DB HA.
