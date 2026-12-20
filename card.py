"""BBK H3 V2.00 FAT volumes. Sector addresses are in units of 512 bytes."""
import hashlib
import io
import os
import re
import struct
import time
from dataclasses import dataclass
from pathlib import Path

LAYOUT = {
    "A": (0x20000, 0x41000, "SYS", "系统资源"),
    "B": (0xA2000, 0x35C000, "APP", "应用程序"),
    "C": (0x3FE000, 0x19000, "CONFIG", "系统配置"),
    "D": (0x449014, None, "H3", "学习资料"),
}
BLOCK = 512
MASK = 0x0FFFFFFF
def check(ok, msg):
    if not ok:
        raise ValueError(msg)

def h(b, i):
    return struct.unpack_from("<H", b, i)[0]

def u(b, i):
    return struct.unpack_from("<I", b, i)[0]

def size(n):
    for unit in ["B", "KiB", "MiB", "GiB", "TiB"]:
        if n < 1024:
            return f"{n:g} {unit}" if n == int(n) else f"{n:.2f} {unit}"
        n /= 1024
    return f"{n:.2f} PiB"

def valid_name(s):
    check(s and s[-1] not in " ." and not re.search(r'[<>:"/\\|?*\x00-\x1f]',s)
          and not re.match(r"(?i)^(con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³]) *(\.|$)",s)
          and len(s.encode("utf-16le")) <= 510, "文件名无效或过长：" + s)
    return s

class Image:
    physical = False
    def __init__(self, path, writable=False):
        self.path = Path(path).resolve()
        check(self.path.is_file() and self.path.suffix.lower() in (".img",".bin",".raw"),
              "请打开整卡镜像（.img、.bin、.raw）。")
        self.file = self.path.open("r+b" if writable else "rb", buffering=0)
        self.sectors, rem = divmod(os.fstat(self.file.fileno()).st_size, BLOCK)
        self.writable = writable
        self.title = self.path.name
        if rem:
            self.close()
            raise ValueError("镜像大小不是 512 字节的整数倍。")

    def read(self, pos, count=1):
        check(0 <= pos and 0 < count <= self.sectors-pos, "镜像读取越界")
        self.file.seek(pos*BLOCK)
        b = self.file.read(count*BLOCK)
        check(len(b)==count*BLOCK, "镜像文件被截断")
        return b

    def write(self, pos, data):
        check(self.writable and 0 <= pos and 0 < len(data) <= (self.sectors-pos)*BLOCK
              and len(data)%BLOCK==0, "镜像只读或写入越界")
        self.file.seek(pos*BLOCK)
        check(self.file.write(data)==len(data), "镜像写入不完整")

    def flush(self):
        os.fsync(self.file.fileno())

    def close(self):
        self.file.close()

def backup(dev, path, progress=lambda *a:None):
    path = Path(path)
    partial = path.with_name(path.name+".partial")
    check(not path.exists(), "备份不会覆盖已有文件，请换一个名称。")
    sha = hashlib.sha256()
    with partial.open("xb") as out:
        for p in range(0,dev.sectors,8192):
            data=dev.read(p,min(8192,dev.sectors-p))
            sha.update(data)
            out.write(data)
            progress(p/(dev.sectors*2), "正在备份整卡")
        out.flush()
        os.fsync(out.fileno())
    copy=hashlib.sha256()
    with partial.open("rb") as inp:
        while True:
            part=inp.read(4194304)
            if not part:
                break
            copy.update(part)
            progress(.5+inp.tell()/(dev.sectors*1024), "正在回读校验")
    check(sha.digest()==copy.digest(), "备份校验失败，未启用写入。")
    check(not path.exists(),"备份名已被占用")
    partial.rename(path)
    return sha.hexdigest()

def geometry(dev, letter):
    pos, expected, label, _ = LAYOUT[letter]
    b=dev.read(pos)
    n, stride, reserved = u(b,32), u(b,36), h(b,14)
    first = reserved+2*stride
    clusters=(n-first)//16
    check(b[:1] in (b"\xeb",b"\xe9") and b[510:]==b"\x55\xaa" and h(b,11)==512
          and b[13]==16 and b[16]==2 and h(b,17)==h(b,19)==h(b,22)==0
          and u(b,28)==pos and u(b,44)==2 and h(b,42)==0 and not h(b,40)&128
          and (not expected or expected==n) and pos+n<=dev.sectors
          and 8<=reserved<=4096 and 4085<=clusters<=min(stride*128-2,0x0ffffff0)
          and stride<=131072, letter+" 盘卷参数不匹配")
    if letter!="D":
        check(dev.read(pos+first)[:12]==label.encode().ljust(11)+b"\x08", letter+" 盘卷标不匹配")
    return pos,n,stride,reserved,first,clusters

def identify(dev):
    result={}
    for letter in LAYOUT:
        try:
            result[letter]=geometry(dev,letter)
        except ValueError:
            continue
    check(result, "没有找到 H3 V2.00 系统卷。请确认使用系统卡或整卡镜像，而非资料卡或恢复包。")
    return result

def fingerprint(dev):
    dig=hashlib.sha256(str(dev.sectors).encode())
    for pos in [0, *[v[0] for v in LAYOUT.values()]]:
        if pos<dev.sectors:
            dig.update(dev.read(pos))
    return dig.digest()

def checksum(short):
    val=0
    for ch in short:
        val=(((val&1)<<7)+(val>>1)+ch)&255
    return val

def shortname(e):
    raw = b"\xe5"+e[1:] if e[0]==5 else e
    parts=[]
    for data,flag in [(raw[:8],8),(raw[8:11],16)]:
        name=data.rstrip(b" ").decode("gbk","replace")
        if name:
            parts.append(name.lower() if raw[12]&flag else name)
    return ".".join(parts)

def longname(entries, e):
    if not entries:
        return ""
    check(len(entries)<=20 and entries[0][0]==(64|len(entries)), "长文件名序号异常")
    units = bytearray()
    for i,r in enumerate(reversed(entries),1):
        check(r[0]==(i|64 if i==len(entries) else i) and r[13]==checksum(e[:11])
              and not r[12] and h(r,26)==0, "长文件名校验异常")
        units.extend(r[1:11]+r[14:26]+r[28:])
    return units.decode("utf-16le").partition("\0")[0].rstrip("\uffff")

@dataclass
class Entry:
    name: str
    alias: str
    raw: bytes
    slot: int
    records: int
    @property
    def head(self):
        return ((h(self.raw,20)<<16)|h(self.raw,26))&MASK
    @property
    def directory(self):
        return bool(self.raw[11]&16)
    @property
    def length(self):
        return u(self.raw,28)
    @property
    def date(self):
        d,t=h(self.raw,24),h(self.raw,22)
        return f"{1980+(d>>9)}-{d>>5&15:02}-{d&31:02}  {t>>11:02}:{t>>5&63:02}" if d else "—"

def names(s, existing):
    valid_name(s)
    stem, dot, ext = s.rpartition(".")
    if not dot or not stem:
        stem,ext=s,""
    clean=lambda x: re.sub("[^A-Z0-9_-]","_",x.upper())
    used={e.raw[:11].upper() for e in existing}
    used_names={n.casefold() for e in existing for n in (e.name,e.alias)}
    for j in range(1,1000000):
        suffix="~"+str(j)
        alias=(clean(stem)[:8-len(suffix)]+suffix).ljust(8)+clean(ext)[:3].ljust(3)
        alias=alias.encode("ascii")
        if alias not in used and shortname(alias+bytes(21)).casefold() not in used_names:
            break
    else:
        raise ValueError("无法生成短文件名")
    raw=s.encode("utf-16le")
    if len(raw)%26:
        raw+=b"\0\0"
    raw+=b"\xff"*(-len(raw)%26)
    out=bytearray()
    for i in range(len(raw)//26,0,-1):
        chunk=raw[(i-1)*26:i*26]
        out.extend(bytes([i|(64 if i*26==len(raw) else 0)])+chunk[:10]+
                   bytes([15,0,checksum(alias)])+chunk[10:22]+b"\0\0"+chunk[22:])
    return out,alias

def record(alias,head,length,attr=32):
    b=bytearray(32)
    b[:11]=alias
    b[11]=attr
    y,m,d,H,M,S=time.localtime()[:6]
    day=((y-1980)<<9)|(m<<5)|d
    tick=H<<11|M<<5|S//2
    struct.pack_into("<HHH",b,14,tick,day,day)
    struct.pack_into("<HHHHI",b,20,head>>16,tick,day,head&65535,length)
    return b

class Volume:
    def __init__(self,dev,letter):
        self.dev,self.letter=dev,letter
        self.start,self.total,self.stride,self.res,self.first,self.count=geometry(dev,letter)
        self.fat=bytearray(self.read(self.res,self.stride))
        self.mirrored=self.fat==self.read(self.res+self.stride,self.stride)
        self.free=sum((v&MASK)==0 for v, in struct.iter_unpack("<I",self.fat[8:4*(self.count+2)]))
        self.bad_names=False

    def read(self,lba,count=1):
        check(lba>=0 and 0<count<=self.total-lba,"卷读取越界")
        return self.dev.read(self.start+lba,count)

    def sector(self,c):
        check(2<=c<self.count+2,"簇号越界")
        return self.first+16*(c-2)

    def chain(self,head):
        seen=set()
        while head:
            check(2<=head<self.count+2 and head not in seen,"文件链损坏或循环")
            seen.add(head)
            yield head
            head=u(self.fat,head*4)&MASK
            if head>=0x0ffffff8:
                return
            check(head,"文件链指向空闲簇")

    def blocks(self,head):
        start=last=None
        for c in self.chain(head):
            if last and (c!=last+1 or c-start>=128):
                yield self.sector(start),(last-start+1)*16
                start=None
            if start is None:
                start=c
            last=c
        if start is not None:
            yield self.sector(start),(last-start+1)*16

    def folder(self,head):
        check(head>=2,"目录簇无效")
        raw=bytearray()
        for pos,n in self.blocks(head):
            check(len(raw)+n*512<=32*1024**2,"目录过大")
            raw.extend(self.read(pos,n))
        entries=[]
        fragments=[]
        for i in range(0,len(raw),32):
            e=bytes(raw[i:i+32])
            if e[0]==0:
                break
            if e[0]==229:
                fragments=[]
                continue
            if e[11]==15:
                fragments.append(e)
                continue
            alias=shortname(e)
            if not e[11]&8 and alias not in (".",".."):
                try:
                    name=longname(fragments,e) or alias
                except ValueError:
                    self.bad_names=True
                    name=alias
                entries.append(Entry(name,alias,e,i,len(fragments)+1))
            fragments=[]
        return raw,entries

    def locate(self,parts):
        head=2
        for name in parts:
            row=next((e for e in self.folder(head)[1] if e.name==name and e.directory),None)
            check(row, "目录已变动，请重新打开。")
            head=row.head
        return head

    def export(self,row,target,seen=None):
        target=Path(target)
        valid_name(row.name)
        if row.directory:
            if seen is None:
                seen=set()
            check(row.head not in seen,"检测到重复目录")
            seen.add(row.head)
            target.mkdir()
            for child in self.folder(row.head)[1]:
                self.export(child,target/valid_name(child.name),seen)
            return
        check(not target.exists(),"目标文件已存在："+target.name)
        left=row.length
        tmp=target.with_name(target.name+".partial")
        with tmp.open("xb") as out:
            for pos,n in self.blocks(row.head):
                b=self.read(pos,n)[:left]
                out.write(b)
                left-=len(b)
            check(left==0,"文件链长度不足")
        tmp.rename(target)

    def audit(self):
        check(self.mirrored,"两份 FAT 不一致，禁止写入。")
        boot=self.read(0)
        check(h(boot,48)==1 and h(boot,50)==6 and self.read(6)==boot,"备份引导扇区不一致，禁止写入。")
        check(u(self.fat,4)&0xc000000==0xc000000,"卷未正常卸载或有磁盘错误，禁止写入。")
        used=bytearray(self.count+2)
        stack=[(2,True,0)]
        while stack:
            head,directory,length=stack.pop()
            count=0
            for c in self.chain(head):
                check(not used[c],"发现交叉簇链，禁止写入。")
                used[c]=1
                count+=1
            if directory:
                rows=self.folder(head)[1]
                check(not self.bad_names,"发现损坏的长文件名，禁止写入。")
                check(len(set(e.name.casefold() for e in rows))==len(rows),"目录有同名冲突。")
                stack.extend((e.head,e.directory,e.length) for e in rows)
            else:
                check(count*8192>=length,"文件长度异常，禁止写入。")


def change(dev, letter, parts, name, action, source=None, replace=False):
    """Single-entry transaction. Stage only in free clusters, then publish."""
    check(dev.writable and action in ("put","mkdir","delete"),"请先启用写入。")
    valid_name(name)
    v=Volume(dev,letter)
    v.audit()
    parent=v.locate(parts)
    buf,rows=v.folder(parent)
    prev=next((e for e in rows if e.name.casefold()==name.casefold()),None)
    if prev:
        check(action=="delete" or (replace and action=="put" and not prev.directory),
              "同名文件或目录已存在："+name)
        if prev.directory:
            check(not v.folder(prev.head)[1],"只能删除空文件夹。")
    else:
        check(action!="delete","找不到要删除的文件。")
        check(all(e.alias.casefold()!=name.casefold() for e in rows),"文件名与已有短名冲突。")
    unused=(i for i in range(2,v.count+2) if not u(v.fat,4*i)&MASK)
    fat_dirty=set()
    def link(c,next_c):
        struct.pack_into("<I",v.fat,c*4,(u(v.fat,c*4)&0xf0000000)|next_c)
        fat_dirty.add(c//128)

    def alloc():
        c=next(unused,None)
        check(c is not None, "空间不足。为确保替换安全，需要额外的空闲空间。")
        link(c,MASK)
        v.free-=1
        return c

    def write(pos,data):
        check(pos>=v.first and len(data)%512==0 and pos+len(data)//512<=v.total,
              "写入超出数据范围")
        dev.write(v.start+pos,data)
        check(v.read(pos,len(data)//512)==data, "数据回读不一致。")

    original=bytes(buf)
    dirs=list(v.chain(parent))
    if action=="delete":
        for i in range(prev.records):
            buf[prev.slot-32*i]=229
    else:
        # A reviewed batch holds immutable bytes, even during a long card backup.
        payload=isinstance(source,bytes)
        length=(len(source) if payload else Path(source).stat().st_size) if action=="put" else 0
        check(length<=0xffffffff and length<=v.free*8192,"文件超过可用空间或 FAT 单文件上限。")
        if prev:
            offset=prev.slot
            prefix=b""
            alias=prev.raw[:11]
        else:
            prefix,alias=names(name,rows)
            needed=len(prefix)//32+1
            run=0
            tail=False
            for i in range(0,len(buf),32):
                tail=tail or buf[i]==0
                if tail:
                    buf[i:i+32]=bytes(32)
                run=run+1 if tail or buf[i]==229 else 0
                if run==needed:
                    if tail and i+32<len(buf):
                        buf[i+32]=0
                    break
            if run<needed:
                i=len(buf)+(needed-run-1)*32
                c=alloc()
                link(dirs[-1],c)
                dirs.append(c)
                buf.extend(bytes(8192))
            offset=i-len(prefix)
        head=0
        if action=="mkdir":
            head=alloc()
            write(v.sector(head),record(b".          ",head,0,16)+
                  record(b"..         ",parent if parent!=2 else 0,0,16)+bytes(8192-64))
        elif length:
            head=last=alloc()
            for _ in range((length-1)//8192):
                c=alloc()
                link(last,c)
                last=c
            remaining=length
            with (io.BytesIO(source) if payload else Path(source).open("rb")) as src:
                for pos,n in v.blocks(head):
                    take=min(remaining,n*512)
                    chunk=src.read(take)
                    check(len(chunk)==take,"源文件已变化。")
                    write(pos,chunk.ljust(n*512,b"\0"))
                    remaining-=take
                check(not src.read(1) and not remaining,"源文件已变化。")
        e=record(alias,head,length,16 if action=="mkdir" else 32)
        if prev:
            e[11:20]=prev.raw[11:20]
        buf[offset:offset+len(prefix)+32]=prefix+e
    # New directory clusters must be initialized before linking them.
    if len(buf)>len(original):
        write(v.sector(dirs[-1]),buf[-8192:])
    dev.flush()
    before={}
    def apply(pos,data):
        check(len(data)==512 and (pos in (1,7) or v.res<=pos<v.total),"元数据写入越界")
        old=v.read(pos)
        if data!=old:
            before.setdefault(pos,old)
            dev.write(v.start+pos,data)
            check(v.read(pos)==data,"元数据回读失败。")

    def fats():
        for s in sorted(fat_dirty):
            for base in (v.res+v.stride,v.res):
                apply(base+s,v.fat[s*512:(s+1)*512])
        fat_dirty.clear()
        dev.flush()

    try:
        fats()
        for i in range(0,len(original),512):
            if original[i:i+512]!=buf[i:i+512]:
                apply(v.sector(dirs[i//8192])+(i%8192)//512,buf[i:i+512])
        dev.flush()
        if prev:
            for c in list(v.chain(prev.head)):
                link(c,0)
                v.free+=1
            fats()
        hint=next((i for i in range(2,v.count+2) if not u(v.fat,4*i)&MASK),0xffffffff)
        for i in (7,1):
            info=bytearray(v.read(i))
            if info[:4]==b"RRaA" and info[484:488]==b"rrAa" and info[510:]==b"\x55\xaa":
                struct.pack_into("<II",info,488,v.free,hint)
                apply(i,info)
        dev.flush()
        result=Volume(dev,letter)
        result.audit()
        row=next((x for x in result.folder(parent)[1] if x.name.casefold()==name.casefold()),None)
        if action=="delete":
            check(row is None,"目录删除复验失败")
        else:
            check(row and row.head==head and row.length==length,"目录写入复验失败")
    except Exception as err:
        try:
            for pos,old in reversed(list(before.items())):
                dev.write(v.start+pos,old)
            dev.flush()
            check(all(v.read(pos)==old for pos,old in before.items()),"回滚复验失败")
        except Exception as failure:
            raise OSError("写入中断且回滚失败，请停止使用并检查整卡备份。"+str(failure)) from err
        raise OSError("操作失败，已回滚目录和分配表。"+str(err)) from err
    return result
