#!/usr/bin/env python3
"""Hasee QTH6 GPU manager. Local verification; no permanent driver switching."""
import argparse
import datetime as dt
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import threading
import time

VERSION = '1.8'
SYS = Path('/sys/bus/pci/devices')
DEV = Path('/dev/dri')
STATE = Path(os.environ.get('XDG_STATE_HOME', str(Path.home()/'.local/state')))/'hasee-gpu'
BIN = '/usr/local/bin/hasee-gpu'
SESSION = '/usr/share/wayland-sessions/hasee-nvidia-trial.desktop'
SERVICE = 'hasee-nouveau-trial.service'
UNIT = '/etc/systemd/system/'+SERVICE
BLOCK = frozenset(('nvidia','nvidia_modeset','nvidia_drm','nvidia_uvm','bbswitch','nova_core','nova_drm'))
TRIAL_ARGS = ('hasee.nouveau-trial module_blacklist='+','.join(sorted(BLOCK))+
              ' systemd.mask=bumblebeed.service nouveau.modeset=1')


def read(p):
    try:
        return p.read_text(errors='replace').strip()
    except OSError:
        return None


def command(args, env=None, seconds=15):
    # Keep probes bounded even if optirun spawns another process.
    try:
        p = subprocess.Popen(args, env=env, text=True, errors='replace', stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, start_new_session=True)
        try:
            out,_ = p.communicate(timeout=seconds)
            return p.returncode,out
        except subprocess.TimeoutExpired:
            try:
                os.killpg(p.pid,signal.SIGKILL)
            except ProcessLookupError:
                pass
            out,_ = p.communicate()
            return 124,out+'\nProbe timed out'
    except OSError as e:
        return 125,str(e)


def devices(root=SYS, dev=DEV):
    result={}
    for p in sorted(root.glob('*')):
        vendor,device,cls=(read(p/k) for k in ('vendor','device','class'))
        if not cls or not cls.startswith('0x03'):
            continue
        # Confirmed against the owner's diagnostic archive, not guessed cardN.
        name={('0x8086','0x0126'):'intel',('0x10de','0x0dce'):'nvidia'}.get((vendor,device))
        if not name:
            continue
        if name in result:
            raise RuntimeError('Ambiguous GPU identity; no automatic selection')
        driver=(p/'driver').resolve().name if (p/'driver').is_symlink() else None
        nodes=[dev/n.name for n in (p/'drm').glob('*')]
        cards=sorted(str(n) for n in nodes if re.fullmatch(r'card\d+',n.name) and n.exists())
        renders=sorted(str(n) for n in nodes if re.fullmatch(r'renderD\d+',n.name) and n.exists())
        result[name]=dict(pci=p.name,driver=driver,cards=cards,render=renders,
                          runtime=read(p/'power/runtime_status'),control=read(p/'power/control'),
                          boot_vga=read(p/'boot_vga'),vendor=vendor,device=device)
    return result


def clean_env(env=None):
    e=dict(os.environ if env is None else env)
    for k in ('DRI_PRIME','KWIN_DRM_DEVICES','LIBGL_ALWAYS_SOFTWARE','LIBGL_ALWAYS_INDIRECT',
              'MESA_LOADER_DRIVER_OVERRIDE','GALLIUM_DRIVER','__NV_PRIME_RENDER_OFFLOAD',
              '__GLX_VENDOR_LIBRARY_NAME','__EGL_VENDOR_LIBRARY_FILENAMES','GBM_BACKEND'):
        e.pop(k,None)
    return e


def prime(gpu):
    return 'pci-'+gpu['pci'].replace(':','_').replace('.','_')


def renderer(output):
    # Actual OpenGL string, not a loaded module, PCI model or vendor alone.
    m=re.search(r'^\s*OpenGL renderer string:\s*(.+)$',output,re.M|re.I)
    return m.group(1).strip() if m else None


def kind(value):
    if not value or re.search(r'llvmpipe|softpipe|swrast|software|zink|swiftshader',value,re.I):
        return 'unverified'
    if re.search(r'\b(?:GeForce|NVIDIA|nouveau|NV[0-9A-F]{2,3})\b',value,re.I):
        return 'nvidia'
    if re.search(r'\b(?:Intel|SNB)\b',value,re.I):
        return 'intel'
    return 'unverified'


def route(target,gpus,env=None,which=shutil.which):
    e=clean_env(env)
    g=gpus.get(target)
    if not g:
        return None
    if ((target=='intel' and g['driver']=='i915') or
        (target=='nvidia' and g['driver']=='nouveau')) and g['render']:
        e['DRI_PRIME']=prime(g)
        e['__GLX_VENDOR_LIBRARY_NAME']='mesa'
        return [],e,('intel-mesa' if target=='intel' else 'nouveau-prime')
    # 390xx/Bumblebee is an X11/GLX app path, not a Wayland compositor path.
    if target=='nvidia' and g['driver'] in (None,'nvidia') and which('optirun') and e.get('DISPLAY'):
        e['QT_QPA_PLATFORM']='xcb'
        e['GDK_BACKEND']='x11'
        return ['optirun'],e,'bumblebee-glx'
    return None


def probe(target,gpus,env=None):
    r=route(target,gpus,env)
    if not r:
        return dict(ok=False,reason='No supported backend or DRM render node'),None
    prefix,e,backend=r
    if not shutil.which('glxinfo') or not e.get('DISPLAY'):
        return dict(ok=False,backend=backend,reason='GLX probe unavailable: mesa-utils or Xwayland/X11 display missing'),None
    rc,out=command(prefix+['glxinfo','-B'],dict(e,LC_ALL='C'),25)
    actual=renderer(out)
    accelerated_no=bool(re.search(r'^\s*Accelerated:\s*no\s*$',out,re.M|re.I))
    direct_no=bool(re.search(r'^\s*direct rendering:\s*no\s*$',out,re.M|re.I))
    ok=(rc==0 and kind(actual)==target and not accelerated_no and
        (backend=='bumblebee-glx' or not direct_no))
    result=dict(ok=ok,backend=backend,renderer=actual,exit=rc,glx=out[-12000:])
    return result,r if ok else None


def wayland_renderer(output):
    # eglinfo lists several platforms and may also list a software device.
    # Only the actual Wayland platform is relevant here.
    m=re.search(r'^Wayland platform:\s*\n(.*?)(?=^\S[^\n]* platform:|\Z)',output,re.M|re.S|re.I)
    if not m:
        return None
    for pattern in (r'^\s*OpenGL core profile renderer:\s*(.+)$',
                    r'^\s*OpenGL compatibility profile renderer:\s*(.+)$',
                    r'^\s*OpenGL ES profile renderer:\s*(.+)$'):
        value=re.search(pattern,m.group(1),re.M|re.I)
        if value:
            return value.group(1).strip()
    return None


def probe_wayland(target,gpus,env=None):
    r=route(target,gpus,env)
    if not r or r[0] or not r[1].get('WAYLAND_DISPLAY') or not shutil.which('eglinfo'):
        return dict(ok=False,reason='Native Wayland EGL test unavailable (Bumblebee/X11 or no eglinfo)')
    _,e,backend=r
    # Restrict the probe to Wayland and Mesa GLVND; the prior all-device probe
    # crashed while enumerating the proprietary Fermi GPU. Never change global EGL.
    mesa = Path('/usr/share/glvnd/egl_vendor.d/50_mesa.json')
    if not mesa.is_file():
        return dict(ok=False,reason='Mesa EGL vendor manifest unavailable')
    e['__EGL_VENDOR_LIBRARY_FILENAMES'] = str(mesa)
    rc,out=command(['eglinfo','-B','-p','wayland'],dict(e,LC_ALL='C'),25)
    actual=wayland_renderer(out)
    return dict(ok=rc==0 and kind(actual)==target,backend=backend,renderer=actual,exit=rc,egl=out[-18000:])


def power_snapshot():
    online=[]
    for p in Path('/sys/class/power_supply').glob('*'):
        if read(p/'type') in ('Mains','USB','USB_C','USB_PD'):
            if (v:=read(p/'online')) in ('0','1'):
                online.append(v=='1')
    temps={}
    for p in Path('/sys/class/hwmon').glob('hwmon*'):
        name=read(p/'name')
        if name not in ('coretemp','acpitz','nouveau'):
            continue
        for f in p.glob('temp*_input'):
            try:
                v=int(read(f))/1000
            except (TypeError,ValueError):
                continue
            if 0<v<150:
                temps[f'{p.name}/{name}/{f.name}']=v
    cpu=[v for k,v in temps.items() if '/coretemp/' in k]
    fans={}
    for p in Path('/sys/class/hwmon').glob('hwmon*'):
        if read(p/'name')=='hasee_fan':
            for f in p.glob('fan*_input'):
                try: fans[f.name]=int(read(f))
                except (TypeError,ValueError): pass
    return dict(ac=any(online) if online else None,cpu_max_c=max(cpu) if cpu else None,temperatures=temps,fan_rpm=fans)


def auto_candidates(power):
    # Auto never silently requests extra graphics heat on battery or an already hot CPU.
    # Explicit hybrid/performance app requests remain available; no throttle/clock writes.
    t=power.get('cpu_max_c')
    if power.get('ac') is True and t is not None and t<85:
        return ['nvidia','intel'],'AC and CPU below 85 C'
    return ['intel'],'Battery, unknown power/temperature, or CPU >= 85 C'


def choose(profile,gpus,probe_fn=probe,power=None):
    if profile=='auto':
        targets,why=auto_candidates(power if power is not None else power_snapshot())
    else:
        targets=['intel'] if profile=='eco' else ['nvidia']
        why='Explicit request'
    attempts=[]
    for target in targets:
        info,r=probe_fn(target,gpus)
        attempts.append(dict(target=target,**info))
        if r and info.get('ok'):
            return r,attempts,why
    return None,attempts,why


def desktop_order(gpus):
    i,n=gpus.get('intel',{}),gpus.get('nvidia',{})
    if i.get('driver')!='i915' or n.get('driver')!='nouveau':
        return None
    if not all(len(g.get('cards',[]))==1 and g.get('render') for g in (i,n)):
        return None
    # NVIDIA renders; Intel remains available for the internal LVDS display.
    return ':'.join((n['cards'][0],i['cards'][0]))


def kwin_info():
    for q in ('qdbus6','qdbus-qt6','/usr/lib/qt6/bin/qdbus','qdbus'):
        if shutil.which(q):
            rc,out=command([q,'org.kde.KWin','/KWin','org.kde.KWin.supportInformation'],seconds=5)
            if rc==0 and renderer(out):
                return out
    if shutil.which('gdbus'):
        rc,out=command(['gdbus','call','--session','--dest','org.kde.KWin','--object-path','/KWin',
                        '--method','org.kde.KWin.supportInformation'],seconds=5)
        if rc==0:
            return out.replace('\\n','\n')
    return ''


def save(name,data):
    STATE.mkdir(parents=True,exist_ok=True,mode=0o700)
    with tempfile.NamedTemporaryFile(mode='w',dir=STATE,delete=False) as f:
        json.dump(data,f,indent=2)
        f.write('\n')
        tmp=f.name
    os.replace(tmp,STATE/name)


def load(name):
    try:
        return json.loads((STATE/name).read_text())
    except (OSError,ValueError):
        return None


def audit_session(selected):
    # Startplasma launches KWin asynchronously. Never kill a running desktop.
    for _ in range(12):
        actual=renderer(kwin_info())
        if actual:
            save('session.json',dict(requested='nvidia',selected=selected,renderer=actual,
                 verified_nvidia=kind(actual)=='nvidia',devices=devices(),power=power_snapshot()))
            return
        time.sleep(3)
    save('session.json',dict(requested='nvidia',selected=selected,verified_nvidia=False,
                            reason='KWin renderer could not be verified'))


def session():
    if os.geteuid()==0 or not shutil.which('startplasma-wayland'):
        raise RuntimeError('Start this trial from SDDM as a normal user')
    if renderer(kwin_info()):
        raise RuntimeError('KWin already running; log out and select the trial session')
    gpus=devices()
    e=clean_env()
    order=desktop_order(gpus)
    selected='default'
    if order:
        e['KWIN_DRM_DEVICES']=order
        e['DRI_PRIME']=prime(gpus['nvidia'])
        selected='nvidia'
    save('session.json',dict(requested='nvidia',selected=selected,verified_nvidia=False,
         pending=True,reason=None if order else 'Nouveau or DRM nodes unavailable; ordinary Plasma'))
    if order:
        print('Trying NVIDIA-first Plasma; actual renderer will be audited.',flush=True)
    else:
        print('Nouveau preflight failed; starting ordinary Plasma.',flush=True)
    threading.Thread(target=audit_session,args=(selected,),daemon=True).start()
    # Do not change global /etc/environment, SDDM default, or Xorg configuration.
    return subprocess.call(['startplasma-wayland'],env=e)


def trial_allowed(cmdline):
    words=cmdline.split()
    blocked=set()
    for w in words:
        if w.startswith('module_blacklist='):
            blocked.update(w.split('=',1)[1].split(','))
    return ('hasee.nouveau-trial' in words and BLOCK<=blocked and 'nouveau' not in blocked and
            'systemd.mask=bumblebeed.service' in words and 'nomodeset' not in words and
            'nouveau.modeset=1' in words and 'nouveau.modeset=0' not in words)


def prepare_trial():
    if os.geteuid()!=0 or not trial_allowed(read(Path('/proc/cmdline')) or ''):
        raise RuntimeError('Required one-boot trial flags missing/conflicting; no driver changes')
    if any((Path('/sys/module')/m).exists() for m in BLOCK):
        raise RuntimeError('Conflicting module already loaded; no live unloading')
    if command(['systemctl','is-active','--quiet','bumblebeed.service'])[0]==0:
        raise RuntimeError('Bumblebee active; no driver changes')
    n=devices().get('nvidia')
    if not n or n['driver'] not in (None,'nouveau'):
        raise RuntimeError('Unexpected GPU/driver; leaving system unchanged')
    if n['driver']!='nouveau':
        rc,out=command(['modprobe','--ignore-install','nouveau'],seconds=30)
        print(out)
        if rc:
            return rc
    for _ in range(10):
        n=devices().get('nvidia',{})
        if n.get('driver')=='nouveau' and n.get('render'):
            print('Nouveau bound; actual rendering still needs session verification')
            return 0
        time.sleep(1)
    print('Nouveau DRM render node unavailable; use normal Plasma/boot')
    return 1


def install():
    if os.geteuid()==0:
        raise RuntimeError('Run installation as normal user (sudo is requested only for installation)')
    # Verify the expected Manjaro hardware rather than installing on unrelated PCs.
    if set(devices())!={'intel','nvidia'}:
        raise RuntimeError('Expected Hasee Intel 8086:0126 and NVIDIA 10de:0dce not both found')
    if not shutil.which('startplasma-wayland') or not Path('/usr/share/wayland-sessions').is_dir():
        raise RuntimeError('Plasma Wayland session/start command unavailable')
    subprocess.check_call(['sudo','install','-m','0755',str(Path(__file__).resolve()),BIN])
    with tempfile.TemporaryDirectory() as d:
        p=Path(d)/'session.desktop'
        p.write_text('[Desktop Entry]\nType=Application\nName=Plasma (Hasee NVIDIA trial)\nExec='+BIN+
                     ' session\nTryExec='+BIN+'\nDesktopNames=KDE\n')
        subprocess.check_call(['sudo','install','-m','0644',str(p),SESSION])
        p=Path(d)/SERVICE
        p.write_text('[Unit]\nDescription=Hasee one-boot Nouveau trial\nConditionKernelCommandLine=hasee.nouveau-trial\n'
                     'After=systemd-modules-load.service\nBefore=display-manager.service\n'
                     '[Service]\nType=oneshot\nTimeoutStartSec=50\nExecStart='+BIN+' prepare-trial\n'
                     '[Install]\nWantedBy=graphical.target\n')
        subprocess.check_call(['sudo','install','-m','0644',str(p),UNIT])
    subprocess.check_call(['sudo','systemctl','daemon-reload'])
    subprocess.check_call(['sudo','systemctl','enable',SERVICE])
    print('Installed Hasee GPU Manager '+VERSION+'; default Plasma and legacy driver packages untouched.')
    if not shutil.which('glxinfo'):
        print('GLX tool missing. Install mesa-utils using your normal Manjaro package update procedure.')
    print('Run hasee-gpu doctor in KDE. For a reversible Nouveau boot: hasee-gpu trial-args')


def uninstall():
    if os.geteuid()==0:
        raise RuntimeError('Run uninstall as normal user')
    subprocess.run(['sudo','systemctl','disable',SERVICE],check=False)
    subprocess.check_call(['sudo','rm','-f',BIN,SESSION,UNIT])
    subprocess.check_call(['sudo','systemctl','daemon-reload'])
    print('Removed helper, trial session and conditional boot service. Normal Plasma remains.')


def module_info():
    result={}
    for m in ('i915','nouveau','nvidia','bbswitch','nova_core'):
        rc,out=command(['modinfo','-F','filename',m],seconds=4)
        result[m]=dict(loaded=(Path('/sys/module')/m).exists(),available=rc==0,filename=out.strip()[-1000:])
    return result


def status():
    value=renderer(kwin_info())
    return dict(version=VERSION,kernel=os.uname().release,devices=devices(),modules=module_info(),
                kwin_renderer=value,desktop_verified=kind(value),session_type=os.environ.get('XDG_SESSION_TYPE'),
                power=power_snapshot(),last_trial=load('session.json'),bbswitch=read(Path('/proc/acpi/bbswitch')))


def report(data):
    save('doctor.json',data)
    name='Hasee-GPU-Report-'+dt.datetime.now().strftime('%Y%m%d-%H%M%S-%f')+'.tar.gz'
    path=Path.home()/name
    with path.open('xb') as f:
        os.chmod(path,0o600)
        with tarfile.open(fileobj=f,mode='w:gz') as t:
            t.add(STATE/'doctor.json',arcname='doctor.json')
            if (STATE/'session.json').is_file():
                t.add(STATE/'session.json',arcname='session.json')
    return path


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--version',action='version',version=VERSION)
    s=p.add_subparsers(dest='action',required=True)
    for name in ('status','doctor','check','install','uninstall','session','prepare-trial','trial-args'):
        s.add_parser(name)
    r=s.add_parser('run')
    r.add_argument('profile',choices=['auto','eco','hybrid','performance'])
    r.add_argument('command',nargs=argparse.REMAINDER)
    a=p.parse_args()
    if a.action=='install':
        install();return 0
    if a.action=='uninstall':
        uninstall();return 0
    if a.action=='trial-args':
        print(TRIAL_ARGS);return 0
    if a.action=='prepare-trial':
        return prepare_trial()
    if a.action=='session':
        return session()
    if os.geteuid()==0:
        raise RuntimeError('Use graphics probes in your normal graphical session, not sudo')
    if a.action=='run':
        argv=a.command[1:] if a.command[:1]==['--'] else a.command
        if not argv or argv[0].startswith('-'):
            p.error('Provide an application after --')
        g=devices();power=power_snapshot()
        selected,attempts,why=choose(a.profile,g,power=power)
        save('last-launch.json',dict(profile=a.profile,decision=why,attempts=attempts,power=power))
        print(json.dumps(dict(decision=why,attempts=[{k:v for k,v in i.items() if k!='glx'} for i in attempts])),file=sys.stderr)
        if not selected:
            print('Requested hardware renderer not verified; application not launched.',file=sys.stderr)
            return 2
        prefix,e,backend=selected
        print('Verified GLX backend: '+backend+'; the application itself may use a different renderer.',file=sys.stderr)
        os.execvpe((prefix+argv)[0],prefix+argv,e)
    result=status()
    if a.action in ('doctor','check'):
        # Probe both only on explicit request. No background GPU wakeups.
        g=result['devices']
        result['intel'],_=probe('intel',g)
        result['nvidia'],_=probe('nvidia',devices())
        if a.action=='doctor':
            result['intel_wayland_egl']=probe_wayland('intel',devices())
            result['nvidia_wayland_egl']=probe_wayland('nvidia',devices())
            time.sleep(8)
            result['after_probe']=dict(devices=devices(),power=power_snapshot(),bbswitch=read(Path('/proc/acpi/bbswitch')))
            rc,log=command(['journalctl','-k','-b','--no-pager','-g','nouveau|NVRM|nvidia|bbswitch|i915|GPU|DRM','-n','180'],seconds=10)
            result['kernel_graphics_log']=dict(exit=rc,text=log[-25000:])
            result['report_path']=str(report(result))
    print(json.dumps(result,indent=2))
    return int(a.action=='check' and not result['nvidia']['ok'])


if __name__=='__main__':
    try:
        sys.exit(main())
    except (RuntimeError,OSError,subprocess.CalledProcessError) as e:
        print('Hasee GPU: '+str(e),file=sys.stderr)
        sys.exit(2)
