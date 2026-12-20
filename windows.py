"""Windows 10/11 removable media. Never open a system or boot disk."""
import ctypes as c
from ctypes import wintypes as w
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from card import check, identify, LAYOUT

K=c.WinDLL("kernel32",use_last_error=True)
P=c.c_void_p
D=w.DWORD
H=w.HANDLE

def api(name,result,*args):
    fn=getattr(K,name)
    fn.argtypes=args
    fn.restype=result
    return fn

create=api("CreateFileW",H,w.LPCWSTR,D,D,P,D,D,H)
close=api("CloseHandle",w.BOOL,H)
ctl=api("DeviceIoControl",w.BOOL,H,D,P,D,P,D,P,P)
seek=api("SetFilePointerEx",w.BOOL,H,c.c_int64,P,D)
read=api("ReadFile",w.BOOL,H,P,D,P,P)
write=api("WriteFile",w.BOOL,H,P,D,P,P)
flush=api("FlushFileBuffers",w.BOOL,H)
alloc=api("VirtualAlloc",P,P,c.c_size_t,D,D)
free=api("VirtualFree",w.BOOL,P,c.c_size_t,D)
getwin=api("GetSystemDirectoryW",w.UINT,w.LPWSTR,w.UINT)

def ok(value):
    if not value:
        raise c.WinError(c.get_last_error())

def admin():
    return bool(c.windll.shell32.IsUserAnAdmin())

def elevate():
    args=[] if getattr(sys,"frozen",False) else [os.path.abspath(sys.argv[0])]
    args.append("--connect")
    run=c.windll.shell32.ShellExecuteW
    run.argtypes=[H,w.LPCWSTR,w.LPCWSTR,w.LPCWSTR,w.LPCWSTR,c.c_int]
    run.restype=c.c_size_t
    # A second standalone process must not depend on the first one's
    # temporary PyInstaller directory, which is removed on exit.
    previous=os.environ.get("PYINSTALLER_RESET_ENVIRONMENT")
    os.environ["PYINSTALLER_RESET_ENVIRONMENT"]="1"
    try:
        check(run(None,"runas",sys.executable,subprocess.list2cmdline(args),None,1)>32,
              "未取得管理员权限。仍可使用镜像。")
    finally:
        if previous is None:
            os.environ.pop("PYINSTALLER_RESET_ENVIRONMENT",None)
        else:
            os.environ["PYINSTALLER_RESET_ENVIRONMENT"]=previous

QUERY=r"""
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new()
$all=@(Get-Disk | Where-Object {
 [string]$_.BusType -in @('USB','SD','MMC') -and !$_.IsBoot -and !$_.IsSystem -and
 !$_.IsOffline -and $_.LogicalSectorSize -eq 512 -and $_.Size -gt 2GB
} | ForEach-Object {
 $d=$_
 $vols=@()
 $letters=@()
 $safe=$true
 if ($d.NumberOfPartitions -gt 0) {
   $parts=@(Get-Partition -DiskNumber $d.Number)
   if ($parts.Count -ne $d.NumberOfPartitions) { $safe=$false }
   foreach ($p in $parts) {
     if ($p.IsBoot -or $p.IsSystem) { $safe=$false }
     $paths=@($p.AccessPaths | Where-Object { $_ -and $_.StartsWith('\\?\Volume{') })
     if ($paths.Count) { $vols += [string]$paths[0] }
     elseif ($p.DriveLetter -match '[A-Za-z]') { $vols += '\\.\'+$p.DriveLetter+':' }
     elseif (@($p.AccessPaths | Where-Object { $_ }).Count) { $safe=$false }
     if ($p.DriveLetter -match '[A-Za-z]') { $letters += [string]$p.DriveLetter }
   }
 }
 [pscustomobject]@{number=[int]$d.Number;size=[long]$d.Size;name=[string]$d.FriendlyName;
  uid=[string]$d.UniqueId;bus=[string]$d.BusType;readonly=($d.IsReadOnly -or !$safe);
  paths=$vols;letters=$letters}
})
ConvertTo-Json -InputObject $all -Compress -Depth 4
"""

def disks():
    check(admin(),"读取系统卡需要管理员权限。")
    buf=c.create_unicode_buffer(512)
    ok(getwin(buf,512))
    exe=Path(buf.value)/"WindowsPowerShell/v1.0/powershell.exe"
    r=subprocess.run([str(exe),"-NoLogo","-NonInteractive","-NoProfile","-Command",QUERY],
                     capture_output=True,creationflags=subprocess.CREATE_NO_WINDOW,timeout=45)
    check(not r.returncode,"磁盘枚举失败。"+r.stderr.decode("utf8","replace")[:250])
    return json.loads(r.stdout.decode("utf-8-sig"))

def handle(path,rw):
    value=create(path,0xc0000000 if rw else 0x80000000,3,None,3,0,None)
    ok(value!=P(-1).value)
    return value

def control(f,code,res=None):
    n=D()
    ok(ctl(f,code,None,0,c.byref(res) if res is not None else None,
           c.sizeof(res) if res is not None else 0,c.byref(n),None))

def describe(info):
    return '磁盘 {}   ·   {}   ·   {:.2f} GiB'.format(info["number"],info["name"],info["size"]/2**30)

class Reader:
    physical=True
    def __init__(self,info,lock=False):
        self.locks=[]
        self.f=self.ptr=None
        self.writable=False
        self.info=info
        self.title=describe(info)
        number=info["number"]
        check(type(number) is int and 0<=number<65536 and info["bus"] in ("USB","SD","MMC"),
              "不支持该磁盘类型")
        try:
            if lock:
                check(not info["readonly"] and info in disks(),"磁盘只读或设备列表发生变化，请重新扫描。")
                for path in sorted(set(info["paths"])):
                    path=path.rstrip("\\")
                    check(re.fullmatch(r'\\\\\?\\Volume\{[0-9A-Fa-f-]{36}\}|\\\\\.\\[a-zA-Z]:',path),
                          "卷路径异常。")
                    vol=handle(path,True)
                    self.locks.append(vol)
                    control(vol,0x90018) # FSCTL_LOCK_VOLUME
            self.f=handle(r"\\.\PhysicalDrive"+str(number), lock)
            length=c.c_int64()
            control(self.f,0x7405c,length)
            check(length.value==info["size"] and not length.value%512,"介质长度已变化，请重新扫描。")
            self.sectors=length.value//512
            self.ptr=alloc(None,4194304,0x3000,4)
            ok(self.ptr)
            if lock:
                check(set(identify(self))==set(LAYOUT),"未能完整确认四个系统卷，仅能浏览。")
                for vol in self.locks:
                    control(vol,0x90020) # FSCTL_DISMOUNT_VOLUME while holding the lock
        except Exception:
            self.close()
            raise

    def external(self,path):
        p=Path(path).resolve()
        check(p.drive.upper() not in [x.upper()+":" for x in self.info["letters"]],
              "请选择电脑上的其他磁盘，不能在目标系统卡上保存或取用文件。")

    def _io(self,pos,length,data=None):
        check(self.f and pos>=0 and 0<length<=self.sectors*512-pos*512 and length%512==0,
              "读写范围无效或设备已断开。")
        ok(seek(self.f,pos*512,None,0))
        result=[]
        for i in range(0,length,4194304):
            n=min(4194304,length-i)
            done=D()
            if data is None:
                ok(read(self.f,self.ptr,n,c.byref(done),None))
                result.append(c.string_at(self.ptr,n))
            else:
                c.memmove(self.ptr,bytes(data[i:i+n]),n)
                ok(write(self.f,self.ptr,n,c.byref(done),None))
            check(done.value==n,"读卡器传输不完整，请检查连接。")
        return b"".join(result)

    def read(self,pos,count=1):
        return self._io(pos,count*512)

    def write(self,pos,data):
        check(self.writable,"系统卡处于只读模式")
        self._io(pos,len(data),data)

    def flush(self):
        ok(flush(self.f))

    def close(self):
        self.writable=False
        if self.f:
            close(self.f)
            self.f=None
        if self.ptr:
            free(self.ptr,0,0x8000)
            self.ptr=None
        for f in self.locks:
            close(f)
        self.locks=[]
