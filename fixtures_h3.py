"""Synthetic files for Windows tests. No boot code, device data or runnable apps."""
import msvcrt
import struct

import card
import windows

TITLES = ["随身笔记", "阅读计时", "下载助手", "练习记录", "每日清单", "单词本", "单位换算", "课程提醒"]
TITLES += [f"示例工具{i:02}" for i in range(9,41)]
PACKAGES = [("测试日历",272),("示例相册",271),("编号冲突",270)]


def pair_sum(block):
    return sum(a*b for a,b in struct.iter_unpack("<II",block)) & 0xffffffff


def fake_bua(name, number):
    """Only the data fields checked by the installer. Never put these on an H3."""
    w,h = ((104,109) if number%2 else (85,105))
    icon=bytearray(struct.pack("<6H",w,h,32,1,w,h))
    color=(0x087D76,0x2877CB,0xEA8337,0x7256B5)[number%4]
    for y in range(h):
        for x in range(w):
            a,b=x/w,y/(h-15)
            inside=max(abs(a-.5),abs(b-.5))<.415
            stripe=abs(a-.5)<.23 and any(abs(b-i)<.04 for i in (.32,.50,.68))
            icon.extend(struct.pack("<I",0xff000000 | (color if inside and not stripe else 0xffffff)))
    body=bytearray(b"DEMO"*32)
    struct.pack_into("<3I",body,24,0x10000000,0x10000080,0x10000080)
    struct.pack_into("<II",body,56,pair_sum(body[:56]),pair_sum(body[64:]))
    header=bytearray(160)
    header[:12]=bytes.fromhex("42424b008155245d00020002")
    pos=160+len(icon)
    struct.pack_into("<5I",header,12,number,pos+len(body),pos,160,len(icon))
    struct.pack_into("<I",header,52,0x10000080)
    struct.pack_into("<16s20s",header,64,name.encode("gbk"),b"2026-01-01 12:00:00")
    struct.pack_into("<I",header,156,sum(header[:156]) ^ 0x312d464b)
    header[:64]=bytes(x^y for x,y in zip(header,b"DWRD"*16))
    return bytes(header+icon+body+bytes(4))


def programs():
    # Reuse four illustrations while keeping per-program metadata distinct.
    return {title+".bua":fake_bua(title,100+i+20*(i//20)) for i,title in enumerate(TITLES)}


def stale_desktop():
    """One built-in tool, also on the quick bar, no file-backed icons."""
    b=bytearray(0x19720)
    struct.pack_into("<I12s8x4s",b,4,len(b),b".cfgBBK LTD.",b"0.01")
    tool=struct.pack("<I16s8I256s",0,b"Builtin",0,0,270,12,27,0,0,12,b"Builtin.bua")
    b[0xcb88:0xcb88+308]=tool
    b[0x18c08:0x18c08+308]=tool
    struct.pack_into("<II",b,0x1956c,1,1)
    struct.pack_into("<I",b,0x195dc,1)
    b[-8:]=b"settings"
    struct.pack_into("<I",b,0,sum(b[4:]))
    return bytes(b)


def blank(path):
    """Create an exclusive sparse NTFS file and only populate filesystem metadata."""
    with path.open("xb",buffering=0) as f:
        windows.control(msvcrt.get_osfhandle(f.fileno()),0x900c4)
        f.truncate((card.LAYOUT["D"][0]+0x19000)*512)
        def sector(relative,data):
            f.seek((start+relative)*512)
            f.write(data)
        for start,total,label,_ in card.LAYOUT.values():
            total=total or 0x19000
            stride=(total//16+129)//128
            first=32+2*stride
            boot=bytearray(512)
            boot[0]=0xeb
            struct.pack_into("<HBHB",boot,11,512,16,32,2)
            struct.pack_into("<3I",boot,28,start,total,stride)
            struct.pack_into("<IHH",boot,44,2,1,6)
            boot[510:]=b"\x55\xaa"
            info=bytearray(512)
            info[:4]=b"RRaA"
            info[484:488]=b"rrAa"
            struct.pack_into("<II",info,488,(total-first)//16-1,3)
            info[510:]=b"\x55\xaa"
            for base in (0,6):
                sector(base,boot)
                sector(base+1,info)
            for base in (32,32+stride):
                sector(base,struct.pack("<3I",0xffffff8,0xfffffff,0xfffffff))
            sector(first,label.encode().ljust(11)+b"\x08")


def sample(path):
    blank(path)
    dev=card.Image(path,True)
    try:
        card.change(dev,"B",[],"应用","mkdir")
        card.change(dev,"B",["应用"],"程序","mkdir")
        for name,data in programs().items():
            card.change(dev,"B",["应用","程序"],name,"put",data)
    finally:
        dev.close()
