# Hasee v1.6 - fast builds

A push to main runs tests and uploads `Hasee-GPU-Tools` in its own short job.
The kernel job starts only when necessary. Only a narrow explicit userspace and
 documentation allowlist skips the kernel; changes to unknown files, kernel
sources/config, validation, CI workflows, driver patches and the kernel installer
still trigger a kernel build. Missing history also triggers a kernel build.

## Manual build modes

Actions -> Build Hasee Performance Kernel -> Run workflow:

- **kernel** (default): restore compiler cache and exact-commit downloads,
  verify upstream and package sources normally, rebuild and validate all packages.
- **tools**: run tests and publish current GPU tools; no Docker, compiler cache
  or kernel package is needed. The previously successful kernel remains usable.
- **full**: skip both cache restores, build from scratch, and save a new compiler
  cache if the build succeeds. Use this to rule out cache-related problems.

The `manjaro_ref` input pins a full upstream Manjaro commit. Example (Termux):

```bash
gh workflow run build.yml --repo rocky57/Hasee-Kernel -f mode=kernel
# A cold build (including cache population):
gh workflow run build.yml --repo rocky57/Hasee-Kernel -f mode=full
# GPU tools only:
gh workflow run build.yml --repo rocky57/Hasee-Kernel -f mode=tools
```

## Caching

- ccache in the Manjaro container, max 4 GB, GCC/Clang wrappers, compiler content
  hashing, no unsafe sloppiness settings. It reuses eligible object compilations;
  it does not reuse completed kernel binaries or bypass linking, BTF, packaging,
  initramfs or QEMU tests. Kernel C build remains targeted at Sandy Bridge.
- Every successful main kernel run with cacheable calls saves a fresh cache key,
  with prefix restoration for the next run. GitHub cache eviction/limits and
  compiler/source/config changes may decrease hits. A cold or evicted cache
  means a normal full-duration build. Rust and some generated code are uncached.
- Download cache (up to 1.5 GiB) is scoped to the exact resolved upstream commit.
  Only regular completed downloads are cached; no extracted source or mutable
  VCS directories. Upstream checksum/signature checks remain enabled. Invalid
  restored downloads are discarded and fetched again. If upstream resolution
  fails, original main-clone behavior is retained without source cache.
- Cache action failures are nonfatal; if ccache itself cannot initialize, the
  build falls back to ordinary compilation. Kernel jobs still serialize; GitHub
  may replace an older pending kernel job with a newer pending job. The active
  kernel job is not canceled by a tools-only push.
- Compiler cache metrics and restored keys are recorded in the job summary and
  `Hasee-Kernel-Build-Report`. No fixed build-time guarantee. The first run must
  populate the cache; a tools-only run benefits immediately.

## Install updated GPU tools without rebuilding the kernel

Download the new `Hasee-GPU-Tools` artifact from the latest successful tools job,
then extract it on Hasee and run:

```bash
bash Install-Hasee-GPU.sh
```

Do not reinstall or rebuild the kernel for this userspace change. The earlier
kernel artifact still includes its older GPU tools; install the newest standalone
GPU artifact afterwards if reinstalling an old kernel. Use the existing GPU guide
and hardware tests. No automatic changes to BIOS, EC or driver packages.

An isolated module-only ABI-compatible package pipeline and automatic ACPI/OTA
updates are not implemented yet; they need hardware and ABI validation.
