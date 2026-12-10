# Hasee QTH6 hardware fixes v1.8

## Build and installation

The independent workflow **Hasee hardware fixes (fan and bbswitch)** uses the
successful v1.6 kernel run 48589295179 by default. It checks the original artifact
checksums, extracts its exact headers, builds the two external modules, checks
module names and vermagic, and publishes **Hasee-Hardware-Fixes-v1.8**. For a
future kernel, dispatch the hardware workflow with the successful kernel run ID
before the kernel artifact expires. No recompilation of the full kernel is
needed. No binary module from the stock kernel is reused or relabeled.

Download only a successful run's artifact from your own trusted repository,
extract it on the Hasee laptop, and run in the directory:

```sh
bash Install-Hasee-Hardware.sh
```

The installer checks QTH6 rev 03, SU272, Intel primary / GT 555M secondary, exact
kernel release, module names and firmware SHA-256. It backs up all changed files
in `/var/lib/hasee-hardware-v18`, installs both modules, stages a reversible
legacy Bumblebee configuration and regenerates **only** the Hasee initramfs.
No live graphics driver unload, no direct GPU power-off, no reboot. Normal
Intel KDE remains the intended session. The modprobe and Bumblebee changes
are system-wide (including a future stock kernel boot using those files).
Disconnect an external display driven by NVIDIA before applying. Proprietary
NVIDIA display output is intentionally disabled in this offload profile.

After a normal reboot, in the extracted artifact directory:

```sh
bash Install-Hasee-Hardware.sh status
hasee-gpu doctor
```

The report must show actual NVIDIA GLX rendering and bbswitch OFF when idle to
claim success. The HDMI audio function may still prevent complete power saving;
we do not unbind it or blindly power off a bound PCI device. If a probe fails,
Intel remains available and the diagnostic report records the result. Test GPU
rendering only after resolving severe overheating. To revert (also from a TTY):

```sh
bash Install-Hasee-Hardware.sh restore
sudo reboot
```

Restore only rolls back files that still match the installed state; later manual
edits are not overwritten. If the installer is interrupted, use restore first.
No automatic activation of the Nouveau desktop trial; v1.6 trial remains intact.

## Fan driver

The supplied DSDT for SU272 has `\\_TZ.TZ01.FRSP`, which reads EC tachometer
bytes RPM1/RPM2 and calculates 480000/raw when raw is nonzero. `\\ECOK` indicates
EC availability. `FMAX=5000` is firmware data, not a measured physical limit.
The GPL module `hasee_fan` registers hwmon `fan1_input` (RPM), matches DMI and
DSDT header, and evaluates FRSP through ACPI. Installer checks the exact DSDT
SHA-256 without committing the original AML or personal report. No direct EC
access or arbitrary ACPI evaluation interface is installed.

`FSSP(arg)` maps nonzero to SFAN=0 and zero to SFAN=2. The report does not prove
which value means automatic, full-speed, or disabled; do NOT write either value.
Linux's ACPI thermal driver already requests the standard active cooling policy
via `_SCP(0)`. This driver is read-only, not a PWM controller, and cannot promise
lower temperatures. Firmware thermal protection stays enabled. 90-98 C at low
power warrants physical cooling inspection. No stress benchmark is forced.

## Runtime changes

- Legacy NVIDIA vendor modprobe file shadowed only when the exact observed
  forced UVM/DRM softdep is present; prevent competing nvidia_drm loading.
- Override MHWD bbswitch load_state=0/unload_state=0 to leave state on load and
  return GPU to ON on module unload. Configure Bumblebee bbswitch PM, no idle X.
- Secondary Xorg only: UseDisplayDevice=none, ProbeAllGpus=false. NVIDIA's own
  documentation describes `none` as disabling modesetting for that X screen.
  This is a targeted workaround, not a guaranteed EDID/modesetting fix.
- Persistent udev rules: exact rotational Seagate ST9500325AS => BFQ + 512 KiB
  read-ahead; exact Realtek 0bda:0138 => USB power/control=on. No global USB change.
- GPU Manager v1.8 restricts EGL test to Wayland and Mesa's GLVND vendor JSON,
  reports fan RPM if available, and retains existing strict GLX checks.
- Reversible per-user systemd Baloo drop-in lowers CPU/I/O scheduling priority
  without disabling KDE file search. Applies on next service start.

CI cannot test fan readings, cooling behavior, actual GPU power transitions,
real GLX rendering, or SD media on the physical QTH6. This is a testable hardware
fix release, not evidence that these physical tests passed.

## Upstream references

- Linux ACPI thermal driver: https://github.com/torvalds/linux/blob/master/drivers/acpi/thermal.c
- ACPI cooling policy: https://uefi.org/specs/ACPI/6.6/11_Thermal_Management.html
- bbswitch upstream: https://github.com/Bumblebee-Project/bbswitch
- Arch recipe pinned to Linux 6.18.5: https://gitlab.archlinux.org/archlinux/packaging/packages/bbswitch/-/commit/eb7d3c37def1f755a076adb81096e514761693e0
- NVIDIA 390.157 X options: https://download.nvidia.com/XFree86/Linux-x86_64/390.157/README/xconfigoptions.html
