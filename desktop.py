"""H3 V2.00 middle-school desktop.cfg. Preserve settings and built-in entries."""
import struct

import card
from card import check, u
import bua

NAME = "desktop.cfg"
SIZE = 0x19720
MAIN = 0xcb88
TOTAL = MAIN + 0xc9e4
STARTS = MAIN + 0xca14
COUNTS = MAIN + 0xca3c
ENTRY = struct.Struct("<I16s8I256s")
CAPACITY = 160
EMPTY = b"\xff"*4 + bytes(ENTRY.size-4)


def group(number):
    # The other half of each 40-ID interval belongs to the other desktop.
    check(20 <= number < 280 and number % 40 >= 20,
          f"编号 {number} 不属于已支持的中学桌面七个分类。")
    return number // 40


def record(name, data, size):
    meta,pos,_ = bua.header(data,size)
    group(meta.number)
    filename = name.encode("gbk")
    check(len(filename)<256, "桌面文件名过长")
    h = bua.decoded_header(data)
    return ENTRY.pack(0, h[64:80], u(h,24), pos, meta.number,
                      *struct.unpack_from("<4I",h,28), 0xffffffff, filename)


def key(entry):
    return entry[52:].split(b"\0",1)[0].decode("gbk").casefold()


def indexed(entry, index):
    return struct.pack("<I",index)+entry[4:]


def update(cfg, programs):
    check(len(cfg)==SIZE and u(cfg,4)==SIZE and cfg[8:20]==b".cfgBBK LTD."
          and cfg[28:33]==b"0.01\0" and u(cfg,0)==sum(cfg[4:]), "桌面缓存格式或校验异常，已保留原配置。")
    count, shortcuts = struct.unpack_from("<II",cfg,TOTAL)
    check(count<=CAPACITY and shortcuts<=5 and not u(cfg,0x2c+0xc9e4),
          "暂不支持此桌面布局，已保留原配置。")
    def at(i):
        p=MAIN+i*ENTRY.size
        return cfg[p:p+ENTRY.size]
    old=[at(i) for i in range(count)]
    starts=struct.unpack_from("<7I",cfg,STARTS)
    counts=struct.unpack_from("<7I",cfg,COUNTS)
    expected=[g for g,n in enumerate(counts) for _ in range(min(n,CAPACITY))]
    check(sum(counts)==count and all(s==sum(counts[:g]) for g,s in enumerate(starts))
          and all(u(e,0)==i and group(u(e,28))==expected[i] for i,e in enumerate(old)),
          "桌面分类索引异常，已保留原配置。")
    # Preserve the relative order of existing items, including built-ins that
    # have no BUA file. Match by filename, since ID 270 can occur twice.
    pending=dict(programs)
    entries=[]
    for e in old:
        if u(e,48)!=0xffffffff:
            entries.append(e)
        elif key(e) in pending:
            entries.append(pending.pop(key(e)))
    for e in pending.values():
        pos=next((i for i,x in enumerate(entries) if u(x,28)>u(e,28)),len(entries))
        entries.insert(pos,e)
    check(len(entries)<=CAPACITY, "桌面图标数量超出上限。")
    entries=[indexed(e,i) for i,e in enumerate(entries)]
    by_name={key(e):e for e in entries}
    check(len(by_name)==len(entries)==len({e[4:20].split(b"\0",1)[0] for e in entries}),
          "桌面文件名或标题重复。")
    out=bytearray(cfg)
    def replace(start, prev, new):
        p=MAIN+start*ENTRY.size
        out[p:p+max(prev,len(new))*ENTRY.size]=b"".join(new)+EMPTY*max(0,prev-len(new))
    replace(0,count,entries)
    # The five quick shortcuts are copies, with indices into the main list.
    links=[]
    for i in range(CAPACITY,CAPACITY+shortcuts):
        name=key(at(i))
        check(any(key(e)==name for e in old),"快捷方式索引异常，已保留原配置。")
        if name in by_name:
            links.append(by_name[name])
    replace(CAPACITY,shortcuts,links)
    struct.pack_into("<II",out,TOTAL,len(entries),len(links))
    groups=[group(u(e,28)) for e in entries]
    check(groups==sorted(groups), "桌面分类顺序异常。")
    counts=[groups.count(g) for g in range(7)]
    struct.pack_into("<7I",out,STARTS,*(sum(counts[:g]) for g in range(7)))
    struct.pack_into("<7I",out,COUNTS,*counts)
    struct.pack_into("<I",out,0,sum(out[4:]))
    return bytes(out)


def read(dev):
    v=card.Volume(dev,"C")
    row=next((r for r in v.folder(2)[1] if r.name.casefold()==NAME),None)
    if row is None:
        return None
    check(not row.directory and row.length==SIZE,"桌面缓存大小异常，已保留原配置。")
    return bua.content(v,row)


def plan(dev, batch=(), remove=None):
    cfg=read(dev)
    if cfg is None:
        return None,None
    v=card.Volume(dev,"B")
    v.audit()
    rows=v.folder(v.locate(bua.PARTS))[1]
    programs={}
    for r in rows:
        k=r.name.casefold()
        if not r.directory and k.endswith(".bua") and k!=remove:
            programs[k]=record(r.name,bua.content(v,r,160),r.length)
    for item in batch:
        k=item.name.casefold()
        name=next((r.name for r in rows if r.name.casefold()==k),item.name)
        programs[k]=record(name,item.data,len(item.data))
    new=update(cfg,programs)
    if new!=cfg:
        c=card.Volume(dev,"C")
        c.audit()
        check(c.free>=(SIZE+8191)//8192,"C 盘空间不足，无法更新桌面。")
    return cfg,new


def sync(dev, expected=None):
    old,new=plan(dev)
    check(expected is None or (old,new)==expected,"应用或桌面已变化，请重新同步。")
    if old is None:
        return "未生成桌面缓存，H3 下次启动时将扫描应用。"
    if new==old:
        return "桌面图标已是最新。"
    card.change(dev,"C",[],NAME,"put",new,True)
    if read(dev)!=new:
        raise OSError("桌面缓存回读不一致，请检查备份。")
    return f"桌面已同步并回读核对，共 {u(new,TOTAL)} 项。"
