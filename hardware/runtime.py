#!/usr/bin/env python3
"""Transactional Hasee QTH6 hardware fixes. No live GPU unload, EC write or BIOS flash."""
import argparse
import base64
import grp
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import stat
import subprocess
import sys
import tempfile

STATE = Path('/var/lib/hasee-hardware-v18')
SYS = Path('/sys')
DSDT_SHA = '13af7061afd7c88b6f4f540c048e468a5400dc1112abdeda9f05bb9bb5ad15d4'
DMI = {'sys_vendor':'Hasee','product_name':'QTH6','product_version':'03','bios_version':'SU272'}
UNIT = 'hasee-fan-v18.service'
BALOO = b'[Service]\nNice=10\nIOSchedulingClass=idle\nCPUWeight=20\nIOWeight=20\n'
RULES = '''# Hasee QTH6 only; installed on the matching host by runtime.py.
ACTION=="add|change", SUBSYSTEM=="block", ENV{DEVTYPE}=="disk", ATTR{queue/rotational}=="1", ATTRS{model}=="ST9500325AS", ATTR{queue/scheduler}="bfq", ATTR{queue/read_ahead_kb}="512"
ACTION=="add|change", SUBSYSTEM=="usb", ENV{DEVTYPE}=="usb_device", ATTR{idVendor}=="0bda", ATTR{idProduct}=="0138", TEST=="power/control", ATTR{power/control}="on"
'''
LEGACY = '''# Hasee legacy Bumblebee trial: do not auto-load the competing KMS driver.
blacklist nvidia_drm
install nvidia_drm /usr/bin/false
'''


def require(ok, msg):
    if not ok:
        raise RuntimeError(msg)


def read(p):
    try: return p.read_text(errors='replace').strip()
    except OSError: return ''


def sha(data): return hashlib.sha256(data).hexdigest()


def cmd(args, *, check=True, timeout=180):
    p=subprocess.run(args,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=timeout)
    if p.stdout: print(p.stdout.strip())
    if check and p.returncode: raise RuntimeError(f'{args[0]} failed: {p.returncode}')
    return p.returncode,p.stdout.strip()


def set_ini(text, section, key, value):
    sections=list(re.finditer(r'(?m)^\s*\[([^\]\n]+)\][ \t]*$',text))
    found=[i for i,m in enumerate(sections) if m.group(1).lower()==section.lower()]
    require(len(found)==1,'missing or ambiguous Bumblebee section '+section)
    i=found[0]; a=sections[i].end(); b=sections[i+1].start() if i+1<len(sections) else len(text)
    block=text[a:b]
    pat=rf'(?mi)^([ \t]*){re.escape(key)}[ \t]*=.*$'
    block,n=re.subn(pat,lambda m:f'{m.group(1)}{key}={value}',block)
    require(n<=1,'duplicate Bumblebee key '+key)
    if not n: block='\n'+key+'='+value+block
    return text[:a]+block+text[b:]


def get_ini(text, section, key):
    import configparser
    p=configparser.ConfigParser(interpolation=None,strict=True)
    p.read_string(text)
    return p.get(section,key,fallback='')


def secondary_xorg(text):
    blocks=list(re.finditer(r'(?ims)^[ \t]*Section[ \t]+"Device"[^\n]*\n(.*?)^[ \t]*EndSection[ \t]*$',text))
    matches=[m for m in blocks if re.search(r'(?mi)^\s*Driver\s+"nvidia"',m.group(1))]
    require(len(matches)==1,'expected one NVIDIA Device section in Bumblebee Xorg config')
    m=matches[0]; body=m.group(1)
    for key,value in [('UseDisplayDevice','none'),('ProbeAllGpus','false')]:
        pat=rf'(?mi)^[ \t]*Option[ \t]+"{key}"[^\n]*$'
        body,n=re.subn(pat,lambda _:f'    Option "{key}" "{value}"',body)
        require(n<=1,'duplicate Xorg option '+key)
        if not n: body+=f'    Option "{key}" "{value}"\n'
    return text[:m.start(1)]+body+text[m.end(1):]


def remove_softdep(text):
    # Known conflict from the actual report: softdep forces KMS and UVM in.
    pattern=r'(?m)^[ \t]*softdep[ \t]+nvidia[ \t]+post:[ \t]+nvidia[-_]uvm[ \t]+nvidia[-_]drm[ \t]*(?:#.*)?$'
    new,n=re.subn(pattern,'# Hasee: disabled forced loading of UVM/DRM for Bumblebee',text)
    require(n==1,'vendor softdep changed; refusing speculative override')
    return new


def safe_bbswitch_options(text):
    pat=r'(?m)^[ \t]*options[ \t]+bbswitch[ \t]+load_state=0[ \t]+unload_state=0[ \t]*(?:#.*)?$'
    new,n=re.subn(pat,'options bbswitch load_state=-1 unload_state=1',text)
    require(n==1,'unexpected MHWD bbswitch options; no forced power changes')
    return new


def host_ok():
    require(all(read(SYS/'class/dmi/id'/k)==v for k,v in DMI.items()),'QTH6 SU272 revision 03 required')
    require('ID=manjaro' in read(Path('/etc/os-release')).splitlines() or 'ID="manjaro"' in read(Path('/etc/os-release')).splitlines(),'Manjaro required')


def release_ok(rel): return bool(re.fullmatch(r'6\.18\.\d+[-A-Za-z0-9._]*-hasee',rel))


def root_path(path):
    p=Path(path)
    require(p.is_absolute() and not p.is_symlink(),'unexpected symlink '+str(p))
    return p


def atomic(p,data,mode):
    p.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=p.parent,delete=False) as f:
        f.write(data); f.flush(); os.fsync(f.fileno()); temp=Path(f.name)
    try:
        os.chmod(temp,mode); os.replace(temp,p)
    finally: temp.unlink(missing_ok=True)


def store(state):
    STATE.mkdir(mode=0o700,parents=True,exist_ok=True)
    require(STATE.is_dir() and not STATE.is_symlink() and STATE.stat().st_uid==0,'invalid state directory')
    atomic(STATE/'transaction.json',json.dumps(state,indent=2).encode(),0o600)


def write_change(state,p,data,mode=0o644):
    p=root_path(p)
    old=p.read_bytes() if p.exists() else None
    if old==data: return
    state['files'].append(dict(path=str(p),old=base64.b64encode(old).decode() if old is not None else None,
                               oldmode=stat.S_IMODE(p.stat().st_mode) if old is not None else None,newsha=sha(data)))
    store(state)
    atomic(p,data,mode if old is None else stat.S_IMODE(p.stat().st_mode))


def rollback(state):
    # Do not silently overwrite an administrator's later edits.
    errors=[]
    for item in reversed(state['files']):
        try:
            p=root_path(item['path'])
            previous=base64.b64decode(item['old']) if item['old'] is not None else None
            current=p.read_bytes() if p.exists() else None
            if current==previous: continue
            require(current is not None and sha(current)==item['newsha'],'file changed since installation: '+str(p))
            if previous is None: p.unlink()
            else: atomic(p,previous,item['oldmode'])
        except Exception as e: errors.append(str(e))
    if state.get('group_added'):
        try:
            if state['user'] in grp.getgrnam('bumblebee').gr_mem: cmd(['gpasswd','-d',state['user'],'bumblebee'])
        except Exception as e: errors.append(str(e))
    for args in (['systemctl','daemon-reload'],['udevadm','control','--reload'],['depmod','-a',state['release']],['mkinitcpio','-p','linux618-hasee']):
        try: cmd(args,timeout=600)
        except Exception as e: errors.append(str(e))
    if errors: raise RuntimeError('Rollback incomplete; backups retained: '+'; '.join(errors))
    (STATE/'transaction.json').unlink(missing_ok=True)
    print('Restored original files. Reboot to restore the previous driver/runtime state.')


def gpu_preflight():
    base=SYS/'bus/pci/devices'
    i=base/'0000:00:02.0'; n=base/'0000:01:00.0'
    require((read(i/'vendor'),read(i/'device'),read(i/'boot_vga'))==('0x8086','0x0126','1'),'Intel primary GPU not verified')
    require((read(n/'vendor'),read(n/'device'),read(n/'boot_vga'))==('0x10de','0x0dce','0'),'target NVIDIA not verified')
    require((i/'driver').resolve().name=='i915','i915 not active')
    for c in (SYS/'class/drm').glob('card*-*'):
        if (SYS/'class/drm'/c.name.split('-',1)[0]/'device').resolve()==n.resolve():
            require(read(c/'enabled')!='enabled','NVIDIA output enabled; disconnect it before installing legacy offload profile')
    require(not (SYS/'module/nouveau').exists(),'Nouveau trial active; reboot normally before changing legacy Bumblebee')
    # Do not start/stop display-manager, unload modules, or power off PCI devices.


def install(bundle,user):
    host_ok(); gpu_preflight()
    rel=os.uname().release
    require(release_ok(rel) and rel==read(bundle/'kernel-release.txt'),'artifact must match running Hasee kernel exactly')
    require(sha((SYS/'firmware/acpi/tables/DSDT').read_bytes())==DSDT_SHA,'ACPI table differs from analyzed firmware; refusing fan module installation')
    require(not (STATE/'transaction.json').exists(),'already installed or pending rollback; run status or restore first')
    require(pwd.getpwnam(user).pw_uid!=0,'normal account required')
    require(Path('/etc/mkinitcpio.d/linux618-hasee.preset').is_file(),'Hasee preset missing')
    for mod in ('hasee_fan','bbswitch'):
        f=bundle/(mod+'.ko')
        require(f.is_file() and not f.is_symlink(),'missing module '+mod)
        require(cmd(['modinfo','-F','name',str(f)])[1]==mod,'wrong module name')
        require(cmd(['modinfo','-F','vermagic',str(f)])[1].split()[0]==rel,'wrong module ABI')
    require(cmd(['modinfo','-k',rel,'nvidia'],check=False)[0]==0,'NVIDIA DKMS unavailable')
    require(cmd(['pacman','-Q','bumblebee','nvidia-390xx-utils'],check=False)[0]==0,'legacy Bumblebee/390xx packages missing')
    vendor=Path('/usr/lib/modprobe.d/nvidia-390xx-utils.conf')
    override=Path('/etc/modprobe.d/nvidia-390xx-utils.conf')
    require(not override.exists(),'existing custom NVIDIA vendor override; refusing to overwrite')
    mhwd=Path('/etc/modprobe.d/mhwd-bbswitch.conf')
    conf=Path('/etc/bumblebee/bumblebee.conf')
    xorg=Path('/etc/bumblebee/xorg.conf.nvidia')
    newvendor=remove_softdep(vendor.read_text())
    newmhwd=safe_bbswitch_options(mhwd.read_text())
    ini=conf.read_text()
    require(get_ini(ini,'driver-nvidia','XorgConfFile') in ('','/etc/bumblebee/xorg.conf.nvidia'),'nonstandard secondary Xorg path')
    ini=set_ini(ini,'bumblebeed','Driver','nvidia')
    ini=set_ini(ini,'bumblebeed','KeepUnusedXServer','false')
    ini=set_ini(ini,'driver-nvidia','PMMethod','bbswitch')
    x=secondary_xorg(xorg.read_text())
    module_root=Path('/usr/lib/modules')/rel/'updates/hasee-v18'
    unit=Path('/etc/systemd/system')/UNIT
    unit_data=f'''[Unit]\nDescription=Hasee QTH6 fan RPM monitoring\nConditionKernelVersion={rel}\nConditionPathExists=/sys/firmware/acpi/tables/DSDT\n[Service]\nType=oneshot\nRemainAfterExit=yes\nExecStart=/usr/bin/modprobe hasee_fan\n[Install]\nWantedBy=multi-user.target\n'''
    # Use a regular wants symlink through systemctl only; create after all files.
    state=dict(files=[],release=rel,user=user,group_added=False,fan_enabled=False)
    store(state)
    try:
        for p,data in [(override,newvendor.encode()),(mhwd,newmhwd.encode()),(conf,ini.encode()),(xorg,x.encode()),
                       (Path('/etc/modprobe.d/90-hasee-legacy.conf'),LEGACY.encode()),
                       (Path('/etc/udev/rules.d/99-hasee-hardware.rules'),RULES.encode()),(unit,unit_data.encode()),
                       (module_root/'hasee_fan.ko',(bundle/'hasee_fan.ko').read_bytes()),(module_root/'bbswitch.ko',(bundle/'bbswitch.ko').read_bytes()),
                       (Path('/usr/local/bin/hasee-gpu'),(bundle/'Hasee-GPU.py').read_bytes())]:
            # Refuse collisions for new project paths, except the owned existing GPU helper.
            if p not in (mhwd,conf,xorg,Path('/usr/local/bin/hasee-gpu')):
                require(not p.exists(),'unexpected existing file '+str(p))
            write_change(state,p,data,0o755 if p==Path('/usr/local/bin/hasee-gpu') else 0o644)
        group=grp.getgrnam('bumblebee'); account=pwd.getpwnam(user)
        if user not in group.gr_mem and account.pw_gid!=group.gr_gid:
            state['group_added']=True;store(state);cmd(['gpasswd','-a',user,'bumblebee'])
        cmd(['depmod','-a',rel])
        require(cmd(['modinfo','-k',rel,'bbswitch'],check=False)[0]==0,'bbswitch not discoverable after depmod')
        cmd(['udevadm','control','--reload'])
        cmd(['mkinitcpio','-p','linux618-hasee'],timeout=600)
        cmd(['systemctl','daemon-reload'])
        cmd(['systemctl','enable',UNIT]);state['fan_enabled']=True;store(state)
        # Read-only module may load now; failure is reported, not hidden.
        if cmd(['modprobe','hasee_fan'],check=False)[0]: print('WARN: fan telemetry module did not load; check kernel log')
    except Exception:
        if state.get('fan_enabled') or any(x['path']=='/etc/systemd/system/'+UNIT for x in state['files']): cmd(['systemctl','disable',UNIT],check=False)
        rollback(state)
        raise
    print('Installed hardware trial. Reboot normally; do not unload NVIDIA in the active desktop.')
    print('Legacy config affects any kernel using these root modprobe files; restore from a TTY if needed.')
    print('Bumblebee controls idle power; no direct OFF command is sent by this installer.')
    print('Fan telemetry is read-only. Firmware still controls fan speed and thermal protection.')
    status()


def status():
    print('Kernel:',os.uname().release)
    for h in (SYS/'class/hwmon').glob('hwmon*'):
        if read(h/'name') in ('hasee_fan','coretemp','acpitz','nouveau'):
            print(read(h/'name'),{p.name:read(p) for p in list(h.glob('fan*_input'))+list(h.glob('temp*_input'))})
    print('bbswitch:',read(Path('/proc/acpi/bbswitch')) or 'unavailable')
    for d in (SYS/'block').glob('*'):
        if read(d/'device/model')=='ST9500325AS': print(d.name,read(d/'queue/scheduler'),read(d/'queue/read_ahead_kb'))
    for p in (SYS/'bus/usb/devices').glob('*'):
        if (read(p/'idVendor'),read(p/'idProduct'))==('0bda','0138'): print('RTS5138:',p.name,read(p/'power/control'))
    print('NVIDIA DRM loaded:',(SYS/'module/nvidia_drm').exists())
    print('NVIDIA PCI power:',read(SYS/'bus/pci/devices/0000:01:00.0/power_state'))
    print('GPU success requires hasee-gpu check in KDE, not module presence alone.')


def user_baloo(restore=False):
    require(os.geteuid()!=0,'run KDE settings as the graphical user')
    # Keep search functionality, but put the indexer behind interactive tasks.
    p=Path.home()/'.config/systemd/user/kde-baloo.service.d/90-hasee-v18.conf'
    require(not p.is_symlink(),'unexpected Baloo drop-in symlink')
    if restore:
        if p.exists():
            require(p.read_bytes()==BALOO,'Baloo drop-in was edited; leaving it intact')
            p.unlink()
    else:
        if p.exists(): require(p.read_bytes()==BALOO,'existing custom Baloo drop-in; leaving it intact')
        else: atomic(p,BALOO,0o644)
    cmd(['systemctl','--user','daemon-reload'],check=False)
    print('Baloo indexing is retained; lower priority applies on next service start.' if not restore else 'Hasee Baloo drop-in removed.')


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('action',choices=['install','restore','status','user-install','user-restore']);p.add_argument('--bundle',type=Path);p.add_argument('--user')
    a=p.parse_args()
    if a.action=='status': status();return
    if a.action in ('user-install','user-restore'): user_baloo(a.action=='user-restore');return
    require(os.geteuid()==0,'sudo required')
    if a.action=='install': install(a.bundle,a.user)
    else:
        state=json.loads((STATE/'transaction.json').read_text())
        if state.get('fan_enabled') or any(x['path']=='/etc/systemd/system/'+UNIT for x in state['files']): cmd(['systemctl','disable',UNIT],check=False)
        rollback(state)

if __name__=='__main__':
    try: main()
    except (RuntimeError,OSError,ValueError,KeyError,subprocess.SubprocessError) as e:
        print('ERROR:',e,file=sys.stderr);sys.exit(1)
