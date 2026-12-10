# Hasee Performance Kernel (v1.2)

Manjaro linux618, Intel Core i5-2450M (Sandy Bridge, x86_64).

The repository contains only the build recipe adapter, performance profile,
validation, installer and GitHub Actions workflow. No laptop diagnostic archive,
credentials or personal system logs are committed. The workflow retrieves the
current official Manjaro `core/linux618` recipe (or a specified commit), refuses
a downgrade below the reported 6.18.63-3, verifies its source digests and applies
an audited config overlay. It keeps distribution patches and BTF, uses compressed
DWARF where supported to reduce build disk demand, and explicitly compiles the
kernel C code for Sandy Bridge, never the CI CPU. Rust remains generic x86_64.

## Build

A push to main starts the workflow. Actions -> Build Hasee Performance Kernel ->
run -> Artifacts. Download `Hasee-Kernel-Manjaro-x86_64` only from a successful
run. `Hasee-Kernel-Build-Report` includes logs and the resolved source/config.
A QEMU Sandy Bridge smoke test must reach a minimal init process before package
upload. This does not emulate actual laptop peripherals. Manual workflow dispatch
can select a full upstream Manjaro commit.

## Install on Hasee

Extract the successful artifact, inspect its contents and run as a normal user:

```bash
bash Install-Hasee-Kernel.sh
```

This verifies SHA-256, package identity and unique kernel/headers paths, installs
with normal pacman policy, runs mkinitcpio and regenerates GRUB. It does not reboot
or remove linux618. Choose the custom entry for a trial boot. Legacy proprietary
NVIDIA 390xx and bbswitch may need separate matching DKMS support; nouveau and
Intel i915 remain enabled. Secure Boot signing is not supplied. Checksums are
integrity checks, not independent signatures. No automatic updates on the laptop.

## Design

8 possible CPUs, full/dynamic preemption, 300 Hz, idle tickless, madvise THP,
LZ4 zswap, BFQ available, preserve security and thermal protections. HDD runtime
scheduler selection is separate from build. No temperature gate or laptop build.
Real hardware performance and boot still require validation. Public GitHub
standard hosted runners are used; full builds may be limited by runner resources.

## v1.3

- Reuse the Manjaro container builder account and discover its home/group.
- Keep RTS5138 (ums_realtek) as a module and disable Realtek driver AutoPM.
- Keep ACPI EC, fan and table override support. No speculative fan or EC firmware changes.

## v1.4 - SRCINFO preflight fix

- Parse empty optional makepkg fields, repeated keys and variable whitespace.
- Preserve upstream source/checksum/signing-key verification and reject replacement packages.
- Save original and patched metadata before validation, and final config before/after build.
- Run regression tests before the expensive build. GPU-manager integration is separate.

## v1.5 - GPU Manager

- Strict GLX renderer verification for Intel, Nouveau PRIME and legacy Bumblebee.
- Auto profile prefers NVIDIA on AC with a cool CPU, otherwise Intel; explicit
  profiles remain selectable. Optional NVIDIA-first Plasma Wayland trial.
- One-boot Nouveau service, no permanent driver removal or GRUB modifications.
- Driver presence validation in finished kernel packages and GPU policy tests.
- Independent Hasee-GPU-Tools artifact available before kernel compilation.
- Local hardware diagnostics and reversible installation. See [GPU guide](docs/GPU.md).
- Physical Hasee graphics, temperatures, and legacy DKMS remain unverified in CI.

## v1.6 - Fast Build

- Independent GPU tools job; known userspace-only pushes skip the kernel.
- ccache and exact-upstream-commit source cache; conservative cache validation.
- Manual cached, cold and tools-only builds, with cache metrics in the report.
- Kernel package/driver validation, upstream checksums and Sandy Bridge QEMU gate retained.
- See [Fast Build guide](docs/FAST-BUILD.md).

## v1.8 - Hasee hardware fixes

Independent module workflow builds `hasee_fan` and `bbswitch` against the
validated existing Hasee kernel headers, with exact vermagic checks.
The optional installer stages the legacy Bumblebee/KMS fix, headless secondary
Xorg, persistent targeted BFQ and Realtek settings and fan RPM monitoring.
No new full kernel build is required for these changes. See [hardware guide](docs/HARDWARE.md).
No raw EC writes or forced fan speed; actual hardware acceptance remains pending.
