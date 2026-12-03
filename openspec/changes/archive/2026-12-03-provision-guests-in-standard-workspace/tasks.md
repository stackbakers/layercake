## 1. Implementation

- [x] 1.1 Expose the standard socket, KVM and supplementary groups in the dev service.
- [x] 1.2 Implement the generic dialogue, QEMU boot sources, guest verification and separate lifetimes for test and operator VMs.
- [x] 1.3 Provide the X11 toolchain runner and a separate live VM acceptance test.
- [x] 1.4 Remove OpenSpec from generated images and Make/Compose defaults and document the update paths.

## 2. Verification

- [x] 2.1 Check previews for QEMU identifiers, ISO and bootable disk images. Check cleanup on test success, failure, interruption and partial startup failure.
- [x] 2.2 Complete local verification. The suite passed 115 tests and skipped four live Docker tests. All 18 historical VM tests passed against the revised starter. Skill validation, strict OpenSpec validation and Compose configuration checks succeeded.
- [x] 2.3 Run the full live workspace test without host Xvfb. The user reported a successful `make acceptance` run.
- [x] 2.4 Start a QEMU test fixture on a physical KVM host, check the console and verify full teardown. The user reported a successful `make acceptance-vm` run.
