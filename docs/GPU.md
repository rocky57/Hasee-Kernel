# Hasee GPU Manager v1.5

Target: Quanta QTH6, Intel HD 3000 (`8086:0126`, i915), GeForce GT 555M
(`10de:0dce`, GF106M Fermi), Manjaro Plasma Wayland. The original report had
Intel GLX/EGL acceleration, no NVIDIA DRM render node, and an unavailable
nvidia-smi backend. This does not establish that the legacy GPU is defective.

## Install and verify

The normal Hasee kernel artifact installs this helper after kernel validation.
Alternatively download **Hasee-GPU-Tools** from the build run, even if the kernel
build later fails, extract and execute on the laptop (not Termux):

```sh
bash Install-Hasee-GPU.sh
hasee-gpu doctor
```

The doctor checks both GLX routes, native Wayland EGL when available, current KWin renderer, kernel modules,
AC/temperature and GPU power status before/after probing. It saves a private
`~/Hasee-GPU-Report-*.tar.gz` for manual sharing. No upload or background GPU
wakeups. `hasee-gpu status` does not run GLX on NVIDIA. `hasee-gpu check` exits
nonzero unless NVIDIA GLX is actually verified. Missing `glxinfo` needs
`mesa-utils` installed using normal Manjaro package management, not a partial
system upgrade. Root-only journal information may be unavailable.

## Profiles for applications

```sh
hasee-gpu run auto -- glxinfo -B
hasee-gpu run eco -- firefox
hasee-gpu run hybrid -- glxinfo -B
hasee-gpu run performance -- glxinfo -B
```

Eco verifies Intel hardware GLX. Hybrid and performance strictly verify NVIDIA
GLX before launching an individual application; they are the same per-app
route. Auto tries NVIDIA then Intel on AC with a measured CPU temperature below
85 C, otherwise tries Intel only. Explicit app requests have no temperature
block. Nothing changes power limits, clock rates, thermal protections or fan
control. GPU tests can temporarily wake the GPU. Automatic fallback never counts
Intel as NVIDIA success. The application itself can use a different renderer,
especially browsers or already-running single-instance apps. Eco is not a
hardware power-off switch. Bumblebee is legacy X11/GLX only; native Wayland
apps may not work with it. Fermi has no usable modern Vulkan backend here.

## Whole desktop trial

If `hasee-gpu status` shows nouveau bound and DRM card/render nodes for both
devices, log out and select **Plasma (Hasee NVIDIA trial)** at SDDM. This
requests NVIDIA first using the actual DRM card numbers and keeps Intel in
KWin's device list for the built-in panel. KWin's real renderer is checked
asynchronously and saved to `~/.local/state/hasee-gpu/session.json`.

With the legacy NVIDIA/Bumblebee configuration, first verify the existing
per-app backend. To test nouveau without permanently removing 390xx, run:

```sh
hasee-gpu trial-args
```

At GRUB select the Hasee kernel, press **e**, append the printed arguments to
the `linux` line (not the initrd line). Remove `nomodeset` or
`nouveau.modeset=0` from that one-time line if present. Boot using Ctrl+X or F10.
The conditional boot service attempts to load nouveau only when the explicit
trial arguments are present, legacy modules are absent, and Bumblebee is not
active. It does not unload modules from a live desktop. Once booted, log out
and select the trial session. `hasee-gpu status` shows the current renderer;
`hasee-gpu doctor` records the results. Reboot without the arguments to restore
the former driver environment. If the trial preflight fails the session starts
ordinary Plasma. If the compositor exits, select ordinary Plasma at the
login screen; a hard GPU freeze may require rebooting. SDDM may remember the
last selected session, so explicitly choose normal Plasma after a trial.

```sh
hasee-gpu uninstall
```

Removes only the helper, trial session and conditional service. No persistent
GRUB edits, no global environment or Xorg rewrites, no package removal, no
BIOS or EC changes. The stock kernel remains available. NVIDIA performance,
GPU power saving, DKMS compatibility, Mesa GLX availability, physical display
wiring and temperatures must be verified on the laptop. CI checks the code and
packaged drivers, not actual GPU operation. A successful QEMU boot cannot
validate the physical Fermi GPU.
