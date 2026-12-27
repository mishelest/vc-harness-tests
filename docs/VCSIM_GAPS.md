# vcsim gaps: where the simulator differs from a real vCenter

vcsim is a **simulator**, not vCenter. Everything below was observed while building this
suite with **vcsim v0.52.0**, **pyVmomi 8.0.3.0.1**, Python 3.8 and 3.12 (macOS arm64).
Anything marked *unverified* has not been run against anything yet.

Rule of thumb: when a test fails on vcsim and you are not sure whether the library or the
simulator is wrong, run the same test with `--target lab`. The lab is the referee.

## Findings

| # | What | Effect | How the suite handles it |
|---|---|---|---|
| 1 | **vcsim >= v0.53.0 breaks pyVmomi 8.0.3**: it returns an empty `faultToleranceState` in `VirtualMachine.runtime`, which pyVmomi cannot parse. | every `vm.runtime...` read raises `AttributeError` | vcsim is **pinned to v0.52.0** (`scripts/install_vcsim.sh`, `.gitlab-ci.yml`). Re-test when you move to the VCF SDK's pyVmomi; newer vcsim may then work. |
| 2 | **Reading an *unset* property crashes pyVmomi** (`vm.snapshot` on a VM without snapshots, `rootFolder.parent`). vcsim's reply lacks a type attribute pyVmomi expects. A real vCenter does not do this. | `AttributeError: objects` / `KeyError: 'type'` | Read `vm.rootSnapshot` (empty list) before `vm.snapshot`; compare folders by id instead of reading `root.parent`. **If the real library reads `vm.snapshot` directly, expect snapshot tests to crash on vcsim** — the fix belongs in the *test environment*, not in production code: see "If you hit this" below. |
| 3 | `pyVim.task.WaitForTask` crashes on vcsim task info (`UnknownManagedMethod has no attribute info`). | helper unusable | The stand-in client and the Inspector poll `task.info.state` themselves. |
| 4 | **Guest operations do not work on ordinary vcsim VMs** (my reading of govmomi: they are meant for container-backed VMs; *not tested with Docker*). On ordinary vcsim VMs, file transfers answer `GuestOperationsUnavailable`, and `StartProgramInGuest` hits a nil-pointer panic in vcsim (the request handler dies and the client sees "Remote end closed connection"). Guest credentials are not validated either. | upload, download, run_script cannot be tested on plain vcsim | Those tests are marked `vcsim_gap` and run only with `--target lab`. They *are* written and complete, but **have never been executed** (*unverified*). What vcsim can check is still checked: powered-off VM, missing VM, missing local file, "Tools not running". |
| 5 | `CloneSpec.powerOn=True` is ignored (clone stays powered off). | `power_on=True` cannot be verified | `vcsim_gap`, runs on the lab. |
| 6 | Network adapters are labelled `ethernet-0`, not `Network adapter 1`. | hard-coded labels fail | `Layout.nic_label` per environment. |
| 7 | The template VM's adapter sits on a **distributed** port group (`DC0_DVPG0`); `VM Network` is a **standard** network. | none, useful | Tests switch both ways, covering both backing types. |
| 8 | Linked clones are accepted, but disks are not really shared. | `linked=True` only proves "no error" | Test checks only that the VM exists; real behaviour needs `--target lab` (*unverified*). |
| 9 | vcsim reports itself as "VMware vCenter Server 6.5.0 (govmomi simulator)" even with `-api-version 8.0.3`. | never assert the vCenter version on vcsim | Version check lives in `tests/lab`. |
| 10 | **Orphaned VMs cannot be created**, tasks cannot be made to fail, sessions cannot be expired. | edge cases impossible with vcsim alone | `tests/support/fault_proxy.py` sits in front of vcsim and rewrites/answers SOAP calls. |
| 11 | Default model VMs start **powered on**. | surprises | Test VMs are always created as clones through the Inspector, then explicitly powered on/off. |

## Verified to work on vcsim

Login/logout and session listing (`SessionManager.sessionList`, used by the session-leak tests),
inventory folders, `CloneVM_Task` (including snapshots, other folder, named datastore), snapshots
(also nested and duplicate names), `PowerOn/Off`, `Destroy_Task`, `ReconfigVM_Task` for
standard **and** distributed network backings, `UnregisterVM`, duplicate-name faults, concurrent
calls, TLS with a private CA, `-username/-password` authentication.

## Still has to be verified on the lab (the first `--target lab` run)

* All 13 guest-operation tests (`tests/contract/test_guest_files.py`, `test_run_script.py`).
* `power_on=True` on clone, real linked clones.
* Hot NIC change on a running VM with real hardware.
* The ADAPT expectations: whether the real library refuses to delete powered-on VMs, whether
  power-on of a running VM is a no-op, how orphaned VMs behave (see "ADAPT" in the tests).

## If you hit this (vcsim vs. pyVmomi problems in the real library's code)

Do **not** weaken production code just for the simulator. In this order:

1. Reproduce the same test with `--target lab`. If it passes there, it is a simulator quirk.
2. Mark that one test `@pytest.mark.vcsim_gap("<one-line reason>")` so it runs on the lab only,
   and add a row to the table above.
3. Only if many tests are affected and the production code can read the same information in an
   equally correct way (like `rootSnapshot`), change the code, and say why in the commit.

## Future option: Docker-backed vcsim

As far as I know, vcsim can back VMs with Docker containers and then implements guest operations
on top of them (check the govmomi vcsim documentation; I have **not** tried it). It needs a Docker
daemon next to the tests, which this pipeline does not assume (GitLab runners often have none).
If you ever get Docker-capable runners, it is the way to move the 13 guest tests from "lab only"
to "every merge request".
