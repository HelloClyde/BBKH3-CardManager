"""H3 V2.00 application catalog and installer. Never execute BUA code."""
from dataclasses import dataclass
from pathlib import Path
import struct

import card
from card import check, u

PARTS = ["应用", "程序"]
DEST = "B:\\" + "\\".join(PARTS)
LIMIT = 4 * 1024 * 1024
RESERVED = {270: "屏幕校准"}


@dataclass(frozen=True)
class Meta:
    title: str
    number: int
    icon: bytes = b""
    stamp: str = ""


def decoded_header(data):
    return bytes(x ^ y for x, y in zip(data[:64], b"DWRD"*16)) + data[64:160]


def header(data, size):
    check(236 <= size <= LIMIT and len(data) >= 160, "文件不完整或超过 4 MiB")
    h = decoded_header(data)
    check(h[:12] == bytes.fromhex("42424b008155245d00020002"), "不支持的 H3 程序格式")
    check(sum(h[:156]) == u(h,156) ^ 0x312d464b, "应用信息校验失败")
    pos = u(h,20)
    check(u(h,16) == size-4 and u(h,24) == 160 and
          pos == 160 + sum(struct.unpack_from("<4I",h,28)) and
          pos+76 < size-4, "文件长度或资源位置异常")
    try:
        title = h[64:80].split(b"\0")[0].decode("gbk").strip()
    except UnicodeError:
        raise ValueError("标题编码异常") from None
    check(title and title.isprintable(), "应用标题无效")
    icon = b""
    for w,height in ((104,109),(85,105)):
        end=172+w*height*4
        if u(h,28)==end-160 and len(data)>=end and struct.unpack_from("<6H",data,160)==(w,height,32,1,w,height):
            icon = data[172:end]
    stamp=h[80:100].split(b"\0")[0].decode("ascii","replace")
    return Meta(title, u(h,12), icon, stamp if stamp.isprintable() else ""), pos, u(h,52)


def verify(data):
    meta, pos, limit = header(data,len(data))
    body = memoryview(data)[pos:-4]
    check(data[-4:]==bytes(4) and len(body)%8==0 and u(body,24)==0x10000000 and
          u(body,28)==0x10000000+len(body) and u(body,32)==limit>=u(body,28),
          "程序长度或加载位置异常")
    def pairs(raw):
        return sum(x*y for x,y in struct.iter_unpack("<II",raw)) & 0xffffffff
    check(pairs(body[:56])==u(body,56) and pairs(body[64:])==u(body,60),
          "程序校验失败，请重新获取文件")
    return meta


def content(v, e, amount=LIMIT):
    left = min(e.length,amount)
    data = bytearray()
    for pos,n in v.blocks(e.head):
        if not left:
            break
        part = v.read(pos,min(n,(left+511)//512))[:left]
        data.extend(part)
        left -= len(part)
    check(not left, "文件内容不完整")
    return bytes(data)


def catalog(v, rows, icons=False):
    result = {}
    for e in rows:
        if not e.directory and e.name.lower().endswith(".bua"):
            try:
                result[e.name] = header(content(v,e,45516 if icons else 160),e.length)[0]
            except ValueError:
                result[e.name] = None
    return result


@dataclass
class Package:
    name: str
    data: bytes = b""
    meta: Meta = None
    action: str = "skip"
    reason: str = ""
    size: int = 0
    previous: str = ""


def prepare(dev, files):
    v = card.Volume(dev,"B")
    v.audit()
    rows = v.folder(v.locate(PARTS))[1]
    info = catalog(v,rows)
    bad = next((n for n,m in info.items() if m is None),None)
    check(not bad, f"无法核对 {bad} 的应用编号，请先检查该文件。")
    present = {e.name.casefold():e for e in rows}
    aliases = {e.alias.casefold() for e in rows}
    items = []
    used = {}
    memory = 0
    for path in map(Path,files):
        item = Package(path.name)
        items.append(item)
        try:
            if dev.physical:
                dev.external(path)
            card.valid_name(path.name)
            check(path.suffix.lower()==".bua", "需要 .bua 文件")
            check(len(path.name.encode("gbk"))<=63, "请缩短文件名")
            check(path.is_file() and path.stat().st_size<=LIMIT, "文件不存在或超过 4 MiB")
            with path.open("rb") as f:
                data = f.read(LIMIT+1)
            item.size=len(data)
            m = item.meta = verify(data)
            check("系统恢复" not in path.name and "系统恢复" not in m.title, "请勿安装系统恢复程序")
            key = path.name.casefold()
            prev = present.get(key)
            check(prev or key not in aliases, "文件名与已有短名冲突")
            if prev:
                check(not prev.directory, "与目录重名")
                if prev.length==len(data) and content(v,prev)==data:
                    item.reason="内容相同，已安装"
                    continue
                old=info[prev.name]
                check((old.title.casefold(),old.number)==(m.title.casefold(),m.number),
                      "同名文件属于其他应用")
                item.previous=old.stamp
            check(m.number not in RESERVED, f"编号与内置「{RESERVED.get(m.number)}」重复")
            for name,other in info.items():
                if name.casefold()!=key:
                    check(other.number!=m.number, "编号已用于 "+name)
                    check(other.title.casefold()!=m.title.casefold(),"标题已用于 "+name)
            keys = (("file",key),("id",m.number),("name",m.title.casefold()))
            for k in keys:
                check(k not in used,"与所选文件重复 "+used.get(k,""))
            check(memory+len(data)<=128*1024**2, "本批超过 128 MiB，请分批选择")
            memory+=len(data)
            used.update(dict.fromkeys(keys,item.name))
            item.data=data
            item.action="replace" if prev else "new"
        except UnicodeEncodeError:
            item.reason="请改用 H3 支持的中文或英文文件名"
        except (OSError,ValueError) as exc:
            item.reason=str(exc)
    return v,rows,items


def required(items):
    return sum((len(x.data)+8191)//8192 for x in items)


def install(dev, preview, items, progress, completed):
    import desktop
    original,rows,options=preview
    check(dev.writable and items and all(x in options and x.action in ("new","replace") for x in items),
          "安装清单无效")
    v=card.Volume(dev,"B")
    folder=v.locate(PARTS)
    check(v.fat==original.fat and v.folder(folder)[1]==rows,"应用目录已变化，请重新选择程序。")
    check(v.free>=required(items),"B 盘可用空间不足，请分批安装。")
    expected=desktop.plan(dev,items)
    for i,item in enumerate(items):
        progress(i/len(items),f"正在安装 {i+1}/{len(items)}   {item.name}")
        v=card.change(dev,"B",PARTS,item.name,"put",item.data,item.action=="replace")
        row=next(e for e in v.folder(folder)[1] if e.name.casefold()==item.name.casefold())
        if row.length!=len(item.data) or content(v,row)!=item.data:
            raise OSError("安装后内容不一致，请检查备份。")
        completed.append(row.name)
    progress(1,"正在同步桌面图标…")
    desktop.sync(dev,expected)
    return v
