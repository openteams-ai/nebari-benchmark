# nebari-benchmark

A reproducible measurement of operator effort: going from a bare Kubernetes
cluster to an SSO-protected, group-restricted JupyterHub over TLS, with
Nebari (NIC) and by hand with upstream components. Three arms:

- `nebari`: NIC plus the data-science-pack
- `diy`: minimum by hand, only what the end state needs
- `diy-full`: like-for-like by hand, the platform NIC installs (GitOps and all)
  built from the same charts at NIC's versions

- What "done" means: [`spec/end-state.md`](spec/end-state.md)
- How steps, time and config are counted: [`METHOD.md`](METHOD.md)
- Every version used: [`infra/versions.env`](infra/versions.env) and `infra/image.lock`

## Reproduce

Needs a Linux host with KVM and libvirt (`virt-install`, `qemu-img`,
`cloud-localds`, `envsubst`), Python 3 with PyYAML, about 16 GiB free RAM and
80 GiB free disk per concurrent run, and outbound internet (image pulls and
sslip.io DNS).

```bash
infra/vm.sh image                 # fetch and verify the locked base image (once)
harness/run.sh nebari             # one run of the Nebari arm
harness/run.sh diy                # one run of the minimum by-hand arm
harness/run.sh diy-full           # one run of the like-for-like by-hand arm
python3 results/aggregate.py      # summary table from every run in runs/
```

Each run creates a fresh VM, installs the shared k3s baseline (not counted),
executes the arm's runbook (`arms/<arm>/steps.yaml`) step by step, runs the
same acceptance checks, snapshots the cluster, and destroys the VM. Evidence
for every run, passing or failing, lands in `runs/<run-id>/`.

`--keep` leaves the VM up for inspection.

## Layout

```
spec/        end state both arms must reach
METHOD.md    counting rules, controls, fairness
infra/       VM lifecycle (libvirt + cloud-init), pinned versions
harness/     run orchestration, step runner, collectors
arms/        one runbook per arm (the operator's work, as data)
acceptance/  checks E1-E6, identical for both arms
runs/        raw evidence per run
results/     aggregate tables
```
