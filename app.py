"""Windows H3 card manager. All long operations run on one worker at a time."""
import ctypes
import queue
import sys
import threading
import time
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox as msg, filedialog as dlg, simpledialog

import card
import bua
import desktop
import windows as win

NAVY="#102F3E"
TEAL="#087D76"
MUTED="#547080"
INK="#183642"
BG="#EFF4F6"
WHITE="#FFFFFF"
PALE="#DAF1EB"
RED="#AB3E39"
FONT="Microsoft YaHei UI"

def label(p,s,fg=INK,bg=None,sz=14,bold=False,**kw):
    return tk.Label(p,text=s,font=(FONT,-sz,"bold" if bold else "normal"),
                    bg=bg or p["bg"],fg=fg,bd=0,**kw)

def button(p,s,fn,bg=WHITE,fg=INK,**kw):
    return tk.Button(p,text=s,command=fn,relief="flat",borderwidth=0,
                     font=(FONT,-14,"bold"),padx=14,pady=8,cursor="hand2",
                     bg=bg,fg=fg,activebackground="#C8EAE4",activeforeground=INK,
                     disabledforeground="#91A8B0",**kw)

def pretty(err):
    s=str(err)
    if isinstance(err,PermissionError) or getattr(err,"winerror",0) in (5,32):
        s+="\n请关闭占用该磁盘的窗口或程序，确认介质未写保护。"
    return s or type(err).__name__

def thumbnail(raw):
    """Downsample the artwork embedded in standard H3 icons."""
    w=104 if len(raw)==104*109*4 else 85
    height=len(raw)//(w*4)
    out=bytearray(b"P6\n26 26\n255\n")
    # H3 artwork often contains the application caption at the bottom.
    for y in range(26):
        for x in range(26):
            i=(int((y+.5)*min(w,height-15)/26)*w+int((x+.5)*w/26))*4
            b,g,r,a=raw[i:i+4]
            out.extend((255-a+c*a//255 for c in (r,g,b)))
    return tk.PhotoImage(data=bytes(out),format="PPM")

def center(dialog,root):
    dialog.update_idletasks()
    x=root.winfo_rootx()+(root.winfo_width()-dialog.winfo_reqwidth())//2
    y=root.winfo_rooty()+(root.winfo_height()-dialog.winfo_reqheight())//2
    dialog.geometry(f"+{max(x,0)}+{max(y,0)}")

class App:
    def __init__(self,root):
        self.root=root
        root.title("H3 系统卡管理器  ·  应用与文件")
        root.geometry(f"1060x{min(718,max(580,root.winfo_screenheight()-98))}")
        root.minsize(944,570)
        root.configure(bg=BG)
        root.protocol("WM_DELETE_WINDOW",self.quit)
        root.report_callback_exception=lambda t,e,tb:msg.showerror("操作未完成",pretty(e),parent=root)
        self.dev=None
        self.v=None
        self.busy=False
        self.letter=None
        self.parts=[]
        self.items={}
        self.vols={}
        self.meta={}
        self.apps=False
        self.icons={}
        self.events=queue.Queue()
        self.filter=tk.StringVar()
        self.filter.trace_add("write",lambda *_:self.render())
        self.images={}
        for k,color in (("目录","#DF9F3A"),("BUA",TEAL),("文件","#7294AD")):
            ico=tk.PhotoImage(width=21,height=19)
            if k=="目录":
                ico.put(color,to=(1,2,9,6))
                ico.put(color,to=(1,5,20,17))
                ico.put("#F7C76C",to=(1,7,20,17))
            else:
                ico.put(color,to=(3,1,17,18))
                for y in (6,10,14):
                    ico.put(WHITE,to=(6,y,14,y+1))
            self.images[k]=ico
        mast=tk.Frame(root,bg=NAVY)
        mast.pack(fill="x")
        label(mast," H3 ",WHITE,TEAL,22,True,pady=3).pack(side="left",padx=(22,12),pady=16)
        label(mast,"系统卡管理器",WHITE,sz=20,bold=True).pack(side="left")
        label(mast,"v1.1.0   ·   适用 H3 V2.00", "#B0CDD4",sz=13).pack(side="left",padx=12)
        self.connection=label(mast,"未连接", "#BFDDD8",sz=14,anchor="e")
        self.connection.pack(side="right",padx=22)
        status=tk.Frame(root,bg=WHITE)
        status.pack(fill="x",side="bottom")
        self.status=label(status,"等待连接系统卡",MUTED,sz=13,anchor="w")
        self.bar=ttk.Progressbar(status,mode="determinate",length=215)
        self.status.pack(side="left",padx=20,pady=11,fill="x",expand=True)
        self.main=tk.Frame(root,bg=BG)
        self.main.pack(fill="both",expand=True,padx=20,pady=17)
        self.landing=tk.Frame(self.main,bg=WHITE)
        self.landing.pack(fill="both",expand=True)
        welcome=tk.Frame(self.landing,bg=WHITE)
        welcome.place(relx=.5,rely=.48,anchor="center")
        hero=tk.Frame(welcome,bg=WHITE)
        hero.pack(fill="x",pady=(0,30))
        art=tk.Canvas(hero,width=198,height=164,bg=WHITE,highlightthickness=0)
        art.pack(side="right",padx=(64,8))
        art.create_oval(15,0,179,164,fill="#E4F6F1",outline="")
        art.create_polygon(58,20,125,20,148,43,148,143,58,143,fill=NAVY)
        for i in range(6):
            art.create_rectangle(67+10*i,23,73+10*i,43-(i%2)*4,fill="#F6C75E",outline="")
        art.create_rectangle(58,56,148,108,fill=TEAL,outline="")
        art.create_text(101,80,text="H3",font=(FONT,-32,"bold"),fill=WHITE)
        art.create_oval(123,101,176,154,fill="#12A087",outline=WHITE,width=4)
        art.create_line(149,115,149,136,fill=WHITE,width=4)
        art.create_line(139,128,149,138,159,128,fill=WHITE,width=4)
        intro=tk.Frame(hero,bg=WHITE)
        intro.pack(side="left")
        label(intro,"给 H3 安装应用",sz=30,bold=True).pack(anchor="w")
        label(intro,"关机取出系统 TF 卡，用读卡器连接电脑。",MUTED,sz=16).pack(anchor="w",pady=(9,18))
        actions=tk.Frame(intro,bg=WHITE)
        actions.pack(anchor="w")
        button(actions,"连接读卡器   →",self.card,TEAL,WHITE,width=15).pack(side="left")
        button(actions,"打开整卡镜像",self.image,BG,INK).pack(side="left",padx=12)
        strip=tk.Frame(welcome,bg=BG,pady=16,padx=8)
        strip.pack(fill="x")
        for n,title,sub in [("1","选择系统卡","核对磁盘编号和容量"),("2","安装 BUA","可多选，自动检查冲突"),("3","备份后写入","完成后安全弹出")]:
            step=tk.Frame(strip,bg=BG)
            step.pack(side="left",padx=22)
            label(step,n+"   "+title,TEAL,sz=15,bold=True).pack(anchor="w")
            label(step,sub,MUTED,sz=13).pack(anchor="w",pady=(6,0))
        label(welcome,"若 Windows 提示格式化或修复系统卡，请取消。",MUTED,sz=13).pack(pady=(23,0))
        self.work=tk.Frame(self.main,bg=BG)
        side=tk.Frame(self.work,bg=WHITE,width=208)
        side.pack(side="left",fill="y",padx=(0,14))
        side.pack_propagate(False)
        self.quick=button(side,"应用管理",self.programs,PALE,TEAL,anchor="w")
        self.quick.pack(fill="x",padx=10,pady=(12,6))
        label(side,"文件管理",MUTED,sz=13,bold=True).pack(anchor="w",padx=18,pady=(8,4))
        self.volbtn={}
        for k,(pos,n,vol,desc) in card.LAYOUT.items():
            a=button(side,k+"     "+desc,lambda k=k:self.show(k,[]),anchor="w")
            a.pack(fill="x",padx=9,pady=3)
            self.volbtn[k]=a
        self.detach=button(side,"断开设备",self.close,BG,INK)
        self.detach.pack(side="bottom",padx=12,pady=(0,14),fill="x")
        self.back=button(side,"整卡备份",self.backup,BG,INK)
        self.back.pack(side="bottom",padx=12,pady=9,fill="x")
        self.edit=button(side,"启用写入",self.unlock,BG,TEAL)
        self.edit.pack(side="bottom",padx=12,fill="x")
        for b in [self.quick,*self.volbtn.values(),self.detach,self.back,self.edit]:
            b.config(pady=5)
        body=tk.Frame(self.work,bg=WHITE)
        body.pack(side="left",fill="both",expand=True)
        info=tk.Frame(body,bg=WHITE)
        info.pack(fill="x",padx=16,pady=(15,10))
        self.installbtn=button(info,"＋  安装 BUA",self.choose_packages,TEAL,WHITE,width=13)
        self.installbtn.pack(side="right",padx=(14,0))
        self.mode=label(info,"只读",TEAL,PALE,13,True,padx=10,pady=5)
        self.mode.pack(side="right")
        self.device=label(info,"",sz=18,bold=True,anchor="w")
        self.device.pack(fill="x")
        self.space=label(info,"",MUTED,sz=13,anchor="w")
        self.space.pack(fill="x",pady=(4,0))
        nav=tk.Frame(body,bg=BG)
        nav.pack(fill="x",padx=16)
        self.up=button(nav,"↑  上级",self.parent,BG,TEAL)
        self.up.pack(side="left")
        self.path=label(nav,"",sz=14,bold=True,anchor="w")
        button(nav,"刷新",self.refresh,BG,TEAL).pack(side="right")
        self.desktopbtn=button(nav,"同步桌面图标",self.sync_icons,BG,TEAL)
        self.desktopbtn.pack(side="right")
        self.path.pack(side="left",fill="x",expand=True,padx=9)
        act=tk.Frame(body,bg=WHITE)
        act.pack(padx=16,pady=(12,10),fill="x")
        self.buttons=[]
        for title,fn,fg in [("导出",self.export,TEAL),("导入",self.put,INK),
                            ("新建文件夹",self.mkdir,INK),("删除",self.remove,RED)]:
            b=button(act,title,fn,BG,fg)
            b.pack(side="left",padx=(0,6))
            self.buttons.append(b)
        e=self.search=tk.Entry(act,textvariable=self.filter,font=(FONT,-14),relief="flat",bg=BG,fg=INK,width=18)
        button(act,"清空",lambda:self.filter.set(""),BG,TEAL).pack(side="right")
        e.pack(side="right",ipady=8)
        self.searchlabel=label(act,"搜索",MUTED,sz=13)
        self.searchlabel.pack(side="right",padx=7)
        root.bind("<Control-f>",lambda _:e.focus_set() if self.dev else None)
        root.bind("<Control-i>",lambda _:self.choose_packages() if self.dev and not root.grab_current() else None)
        e.bind("<Escape>",lambda _:self.filter.set(""))
        style=ttk.Style()
        style.theme_use("clam")
        style.configure("Horizontal.TProgressbar",background=TEAL,troughcolor=BG,borderwidth=0)
        style.configure("Treeview",font=(FONT,-14),rowheight=39,background=WHITE,
                        fieldbackground=WHITE,foreground=INK,borderwidth=0)
        style.configure("Treeview.Heading",font=(FONT,-13,"bold"),foreground=MUTED,
                        background=BG,relief="flat",padding=7)
        style.map("Treeview",background=[("selected","#C6ECE5")],foreground=[("selected",INK)])
        frame=tk.Frame(body,bg=WHITE)
        frame.pack(padx=16,fill="both",expand=True)
        self.tree=t=ttk.Treeview(frame,columns=("type","size","time","file"),selectmode="extended",height=3)
        for col,title,width in (("#0","文件名",210),("type","类型",80),("size","大小",98),("time","修改日期",152),("file","文件名",198)):
            t.heading(col,text=title,anchor="w",command=lambda col=col:self.sort(col))
            t.column(col,width=width,minwidth=60,stretch=col=="#0")
        self.order,self.rev="#0",False
        sb=ttk.Scrollbar(frame,command=t.yview)
        t.config(yscrollcommand=sb.set)
        sb.pack(side="right",fill="y")
        t.pack(side="left",fill="both",expand=True)
        t.tag_configure("stripe",background="#F6F9FA")
        t.tag_configure("warning",foreground="#994D0B",background="#FFF4DE")
        t.bind("<Double-1>",lambda event:self.enter())
        t.bind("<Return>",lambda event:self.enter())
        t.bind("<BackSpace>",lambda event:self.parent())
        t.bind("<<TreeviewSelect>>",lambda event:self.state())
        self.note=label(body,"",MUTED,sz=13,anchor="w")
        self.note.pack(fill="x",padx=18,pady=9,before=frame,side="bottom")

    def task(self,text,fn,done,failure=None):
        if self.busy:
            return
        self.busy=True
        self.root.config(cursor="watch")
        self.state()
        self.status.config(text=text)
        self.started=time.monotonic()
        self.bar.pack(side="right",padx=20,before=self.status)
        self.bar.config(value=0)
        def run():
            try:
                self.events.put(("done",fn()))
            except Exception as err:
                self.events.put(("error",err))
        def poll():
            while not self.events.empty():
                event,data=self.events.get()
                if event=="progress":
                    pct,s=data
                    extra=""
                    if s=="正在备份整卡":
                        pct*=2
                        elapsed=time.monotonic()-self.started
                        if elapsed>8 and 0<pct<1:
                            left=int(elapsed*(1-pct)/pct)
                            extra=f"   ·   预计还需 {left//60} 分 {left%60:02} 秒"
                        s="1/2   备份整卡，请勿拔卡"
                    elif s=="正在回读校验":
                        s="2/2   校验备份，请勿拔卡"
                        pct=pct*2-1
                    self.status.config(text=s+f"    {pct:.0%}"+extra)
                    self.bar.config(value=pct*100)
                    continue
                self.busy=False
                self.root.config(cursor="")
                self.bar.config(value=0)
                self.bar.pack_forget()
                self.status.config(text="就绪")
                self.state()
                if event=="done":
                    done(data)
                else:
                    reason=failure(data) if failure else None
                    msg.showerror("操作未完成",reason or pretty(data),parent=self.root)
                return
            self.root.after(70,poll)
        threading.Thread(target=run,daemon=True).start()
        self.root.after(70,poll)

    def progress(self,p,s):
        self.events.put(("progress",(p,s)))

    def state(self):
        ready=not self.busy and self.dev and self.v
        sel=self.tree.selection()
        rw=bool(ready and self.dev.writable and self.v.mirrored)
        for btn in (self.installbtn,self.desktopbtn):
            btn.config(state="normal" if ready and "B" in self.vols and "C" in self.vols else "disabled")
        for b,ok in zip(self.buttons,[ready and sel,rw,rw,rw and len(sel)==1]):
            b.config(state="normal" if ok else "disabled")
        for b in [self.edit,self.detach,self.back]:
            b.config(state="disabled" if self.busy else "normal")
        if self.dev:
            self.mode.config(text="已启用写入" if self.dev.writable else "只读模式",
                             bg="#FFEACB" if self.dev.writable else PALE,
                             fg="#8D4615" if self.dev.writable else TEAL)
            self.edit.config(text="返回只读" if self.dev.writable else "手动启用写入")

    def quit(self):
        if self.busy:
            msg.showinfo("任务进行中","请等待当前操作结束，以免损坏文件。")
            return
        self.close()
        self.root.destroy()

    def close(self):
        if self.busy:
            return
        if self.dev:
            self.dev.close()
        self.dev=self.v=None
        self.connection.config(text="未连接")
        self.icons.clear()
        self.meta.clear()
        self.work.pack_forget()
        self.landing.pack(fill="both",expand=True)
        self.status.config(text="已断开。移除读卡器前请先在 Windows 中安全弹出。")

    def card(self):
        if self.busy:
            return
        if not win.admin():
            win.elevate()
            self.quit()
            return
        self.close()
        self.task("正在查找读卡器…",win.disks,self.pick)

    def pick(self,disks):
        if not disks:
            msg.showinfo("未找到读卡器","请插入 H3 系统 TF 卡，再点“连接读卡器”。\n仅列出使用 512 字节扇区的大于 2 GiB 的非系统 USB、SD 和 MMC 磁盘。")
            return
        dia=tk.Toplevel(self.root,bg=WHITE)
        dia.title("选择系统卡")
        dia.transient(self.root)
        dia.grab_set()
        label(dia,"选择装有系统卡的读卡器",sz=18,bold=True).pack(pady=18)
        def launch(d):
            dia.destroy()
            self.open(lambda:win.Reader(d))
        for d in disks:
            letters="  ".join(x+":" for x in d["letters"]) or "无盘符"
            button(dia,win.describe(d)+"    "+letters+("    只读" if d["readonly"] else ""),
                   lambda d=d:launch(d),BG,TEAL).pack(padx=20,pady=4,fill="x")
        label(dia,"仅识别 H3 卷，不会自动写入。",MUTED).pack(padx=60,pady=18)
        center(dia,self.root)
        dia.bind("<Escape>",lambda _:dia.destroy())

    def image(self):
        if self.busy:
            return
        f=dlg.askopenfilename(title="打开 H3 整卡镜像",filetypes=[("整卡镜像","*.img *.bin *.raw")])
        if f:
            self.close()
            self.open(lambda:card.Image(f))

    def open(self,opener):
        def read():
            d=opener()
            try:
                vols=card.identify(d)
                k="B" if "B" in vols else next(iter(vols))
                v=card.Volume(d,k)
                parts=[]
                if k=="B":
                    try:
                        v.locate(bua.PARTS)
                        parts=bua.PARTS
                    except ValueError:
                        pass
                return d,vols,k,card.fingerprint(d),v,parts
            except Exception:
                d.close()
                raise
        def display(result):
            self.dev,self.vols,k,self.identity,v,parts=result
            source=self.dev.title if self.dev.physical else "镜像  ·  "+self.dev.title
            self.connection.config(text=source)
            self.landing.pack_forget()
            self.work.pack(fill="both",expand=True)
            for letter,b in self.volbtn.items():
                b.config(state="normal" if letter in self.vols else "disabled")
            self.quick.config(state="normal" if "B" in self.vols else "disabled")
            self.show(k,parts,v,apps=bool(parts))
        self.task("正在核对系统卡布局…",read,display)

    def same(self):
        card.check(card.fingerprint(self.dev)==self.identity,"介质已变化，请断开并重新打开。")

    def show(self,k,parts,v=None,highlight=(),apps=False):
        if self.busy or not self.dev:
            return
        def load():
            self.same()
            disk=v or card.Volume(self.dev,k)
            rows=disk.folder(disk.locate(parts))[1]
            return disk,rows,bua.catalog(disk,rows,True) if apps else {}
        def display(result):
            self.v,self.rows,self.meta=result
            self.icons={name:thumbnail(m.icon) for name,m in self.meta.items() if m and m.icon}
            self.apps=apps
            self.parts,self.letter=parts,k
            self.device.config(text=f"应用管理   ·   {len(self.meta)} 个程序" if apps else card.LAYOUT[k][3])
            self.searchlabel.config(text="名称 / 编号" if apps else "搜索")
            self.tree.config(displaycolumns=("type","file","size") if apps else ("type","size","time"))
            self.tree.heading("#0",text="应用名称" if apps else "文件名")
            self.tree.heading("type",text="编号" if apps else "类型")
            self.tree.column("file",width=223)
            self.quick.config(bg=PALE if apps else WHITE,fg=TEAL if apps else INK)
            self.buttons[1].pack_forget()
            self.buttons[2].pack_forget()
            if not apps:
                for b in self.buttons[1:3]:
                    b.pack(side="left",padx=(0,6),before=self.buttons[3])
            self.path.config(text=k+":\\"+"\\".join(parts))
            self.up.config(state="normal" if parts else "disabled")
            self.space.config(text=f"{k} 盘可用 {card.size(self.v.free*8192)}   /   {card.size(self.v.total*512)}")
            for letter,b in self.volbtn.items():
                b.config(bg=PALE if k==letter and not apps else WHITE,fg=TEAL if k==letter and not apps else INK)
            self.filter.set("")
            if highlight:
                ids=[i for i,e in self.items.items() if e.name in highlight]
                if ids:
                    self.tree.selection_set(ids)
                    self.tree.see(ids[0])
                self.status.config(text=f"已写入并逐字节核对 {len(highlight)} 个程序。")
            self.state()
        self.task("正在读取目录…",load,display)

    def programs(self):
        self.show("B",bua.PARTS,apps=True)

    def refresh(self):
        if self.letter:
            self.show(self.letter,self.parts,apps=self.apps)

    def parent(self):
        if self.parts:
            self.show(self.letter,self.parts[:-1])

    def sort(self,col):
        self.rev=self.order==col and not self.rev
        self.order=col
        self.render()

    def render(self):
        if not self.v:
            return
        def kind(e):
            return "目录" if e.directory else (Path(e.name).suffix[1:9].upper() or "文件")
        def title(e):
            m=self.meta.get(e.name)
            return m.title if m else e.name
        def number(e):
            m=self.meta.get(e.name)
            return m.number if m else -1
        key={"#0":lambda e:title(e).casefold(),"type":number if self.apps else kind,
             "size":lambda e:e.length,"time":lambda e:e.date,"file":lambda e:e.name.casefold()}[self.order]
        self.tree.delete(*self.tree.get_children())
        self.items={}
        query=self.filter.get().strip().casefold()
        rows=[e for e in self.rows if query in e.name.casefold() or
              (self.apps and query in (title(e)+" "+str(number(e))).casefold())]
        rows.sort(key=key,reverse=self.rev)
        rows.sort(key=lambda e:not e.directory)
        warnings=[]
        for i,e in enumerate(rows):
            t=kind(e)
            icon="目录" if e.directory else ("BUA" if t=="BUA" else "文件")
            name=title(e)
            tag=("stripe",) if i%2 else ()
            if self.apps:
                t=number(e) if e.name in self.meta and self.meta[e.name] else "—"
                if t in bua.RESERVED:
                    warnings.append(f"编号 {t} 与内置「{bua.RESERVED[t]}」相同，同步时会保留两个图标。")
                    name+="   ·   共用编号"
                    tag=("warning",)
                elif e.name in self.meta and self.meta[e.name] is None:
                    warnings.append("有文件的应用信息无法识别，请检查来源。")
                    name+="   ·   格式异常"
                    tag=("warning",)
            item=self.tree.insert("","end",text="  "+name, image=self.icons.get(e.name,self.images[icon]),
                    values=(t,"—" if e.directory else card.size(e.length),e.date,e.name),tags=tag)
            self.items[item]=e
        hint="点击「安装 BUA」可多选，首次写卡会引导备份。" if self.apps else "双击打开目录或导出文件"
        if not self.v.mirrored:
            hint="两份 FAT 不一致，禁止修改此卷"
        elif self.letter=="A":
            hint="仅访问主卷，保持 A 盘备份区不变"
        elif not rows:
            hint="没有匹配的项目" if self.filter.get() else "空目录"
        elif warnings:
            hint=warnings[0]
        self.note.config(text=f"{len(rows)} 项     ·     {hint}",fg="#994D0B" if warnings else MUTED)

    def selected(self):
        return [self.items[k] for k in self.tree.selection() if k in self.items]

    def enter(self):
        if self.busy:
            return
        sel=self.selected()
        if len(sel)==1 and sel[0].directory:
            self.show(self.letter,self.parts+[sel[0].name])
        elif sel:
            self.export()

    def external(self,p):
        if self.dev.physical:
            self.dev.external(p)

    def export(self):
        rows=self.selected()
        if not rows or self.busy:
            return
        folder=dlg.askdirectory(title="导出到文件夹（不会覆盖已有文件）")
        if not folder:
            return
        self.external(folder)
        def run():
            self.same()
            for i,e in enumerate(rows):
                self.progress(i/len(rows),"正在导出 "+e.name)
                self.v.export(e,Path(folder)/card.valid_name(e.name))
        self.task("正在导出…",run,lambda _:self.status.config(text=f"已导出 {len(rows)} 项到 {folder}"))

    def sync_icons(self):
        d=self.dev
        if self.busy or not d:
            return
        def inspect():
            self.same()
            return desktop.plan(d)
        def preview(pair):
            old,new=pair
            if old is None or old==new:
                text="未生成桌面缓存，H3 下次启动时将扫描应用。" if old is None else "桌面图标已是最新。"
                msg.showinfo("同步桌面图标",text,parent=self.root)
                return
            backup=d.physical and not d.writable
            tip="将先备份并校验整卡。" if backup else ("写入期间请勿拔卡。" if d.physical else "将直接修改镜像，请保留原始副本。")
            if not msg.askyesno("同步桌面图标",f"{d.title}\n\n桌面记录从 {card.u(old,desktop.TOTAL)} 项更新到 "
                    f"{card.u(new,desktop.TOTAL)} 项。\n按 B 盘应用目录补齐图标、清理已删除的应用记录，"
                    f"保留内置项和壁纸。\n只更新 H3 的 C:\\desktop.cfg。{tip}\n\n继续吗？",default="no",parent=self.root):
                return
            def start():
                if not self.dev.writable:
                    self.writable_image()
                def write():
                    self.same()
                    return desktop.sync(self.dev,pair)
                def done(text):
                    self.refresh()
                    msg.showinfo("同步完成",text,parent=self.root)
                self.task("正在同步桌面图标…",write,done,lambda e:self.close() if isinstance(e,OSError) else None)
            if backup:
                self.backup(True,start)
            else:
                start()
        self.task("正在比对应用目录和桌面缓存…",inspect,preview)

    def choose_packages(self,paths=None):
        if self.busy or not self.dev or "B" not in self.vols or "C" not in self.vols:
            return
        if self.dev.physical:
            card.check(not self.dev.info["readonly"] and set(self.vols)==set(card.LAYOUT),
                       "读卡器只读或未识别全部系统卷，请检查写保护和系统卡。")
        paths=paths or dlg.askopenfilenames(parent=self.root,title="选择要安装的程序（可按 Ctrl 多选）",
                                   filetypes=[("H3 应用程序","*.bua")])
        if not paths:
            return
        def read():
            self.same()
            return bua.prepare(self.dev,paths)
        self.task("正在检查程序内容、编号和 B 盘目录…",read,self.review)

    def review(self,preview):
        v,_,items=preview
        d=self.dev
        backup=d.physical and not d.writable
        dia=tk.Toplevel(self.root,bg=WHITE)
        dia.title("核对安装清单")
        dia.transient(self.root)
        dia.resizable(False,False)
        dia.grab_set()
        dia.bind("<Escape>",lambda _:dia.destroy())
        label(dia,"确认要安装的应用",sz=21,bold=True).pack(anchor="w",padx=22,pady=(18,5))
        source=d.title if d.physical else "镜像  "+str(d.path)
        label(dia,source+"    →    "+bua.DEST,MUTED,wraplength=725,justify="left").pack(anchor="w",padx=22,pady=(0,12))
        frame=tk.Frame(dia,bg=WHITE)
        frame.pack(padx=22,fill="x")
        grid=ttk.Treeview(frame,columns=("name","id","size","result"),show="headings",
                          height=min(5,len(items)),selectmode="browse")
        for key,title,width in (("name","应用 / 文件名",213),("id","编号",65),("size","大小",95),("result","安装处理",335)):
            grid.column(key,width=width,stretch=False,anchor="w")
            grid.heading(key,text=title,anchor="w")
        sb=ttk.Scrollbar(frame,command=grid.yview)
        grid.configure(yscrollcommand=sb.set)
        sb.pack(side="right",fill="y")
        grid.pack(side="left")
        grid.tag_configure("new",foreground=TEAL)
        grid.tag_configure("replace",foreground="#914D08",background="#FFF5E2")
        grid.tag_configure("skip",foreground="#8C4942")
        detail=label(dia,"",MUTED,sz=13,wraplength=715,justify="left",anchor="w")
        detail.pack(fill="x",padx=22,pady=(7,5))
        replace=tk.BooleanVar(dia,value=False)
        def selected():
            return [x for x in items if x.action=="new" or (x.action=="replace" and replace.get())]
        def explain(*_):
            if grid.selection():
                x=items[int(grid.selection()[0])]
                stamp="    ·    包日期 "+x.meta.stamp if x.meta and x.meta.stamp else ""
                old="    ·    已安装包日期 "+x.previous if x.previous else ""
                detail.config(text=x.name+("    ·    "+x.reason if x.reason else stamp+old))
        def update():
            for i,x in enumerate(items):
                result={"new":"新增","replace":"替换现有版本" if replace.get() else "跳过，未允许替换",
                        "skip":"跳过 · "+x.reason}[x.action]
                values=(x.meta.title if x.meta else x.name,x.meta.number if x.meta else "—",
                        card.size(x.size) if x.size else "—",result)
                if grid.exists(str(i)):
                    grid.item(str(i),values=values)
                else:
                    grid.insert("","end",iid=str(i),values=values,tags=(x.action,))
            ready=selected()
            fits=bua.required(ready)<=v.free
            summary.config(text=(f"安装 {len(ready)} 项    ·    跳过 {len(items)-len(ready)} 项" if fits else
                                 "B 盘可用空间不足，请分批安装。"),fg=INK if fits else RED)
            confirm.config(state="normal" if ready and fits else "disabled")
        if any(x.action=="replace" for x in items):
            tk.Checkbutton(dia,text="允许替换清单中同文件名、同标题、同编号的已有版本",
                variable=replace,command=update,bg=WHITE,activebackground=WHITE,fg="#914D08",
                font=(FONT,-14,"bold")).pack(anchor="w",padx=18,pady=(1,6))
        if backup:
            tip=f"下一步选择电脑上的备份位置，需 {card.size(d.sectors*512)} 可用空间。请关闭占用卡的窗口。\n将暂时锁定系统卡，整卡备份校验通过后自动安装。本次连接将保持可写。"
            verb="备份并安装"
        elif d.physical:
            tip="将写入当前系统卡，写入期间请勿拔卡。请仅安装可信来源的应用。"
            verb="确认安装"
        else:
            tip="将直接修改上方镜像文件，镜像会保持可写。请保留原始副本。\n本次操作不会安装到实体系统卡。"
            verb="写入镜像"
        tip+="\n安装后自动同步 H3 桌面图标。已安装但缺图标时，可单独点「同步桌面图标」。"
        label(dia,tip,fg=INK,bg=BG,sz=13,justify="left",anchor="w",padx=12,pady=10).pack(fill="x",padx=22,pady=6)
        bar=tk.Frame(dia,bg=WHITE)
        bar.pack(fill="x",padx=22,pady=(7,18))
        summary=label(bar,"",bold=True)
        summary.pack(side="left")
        def submit():
            batch=selected()
            if not batch or bua.required(batch)>v.free:
                return
            dia.destroy()
            def start():
                self.write_packages(preview,batch)
            if backup:
                self.backup(True,start)
            else:
                if not d.writable:
                    self.writable_image()
                start()
        confirm=button(bar,verb,submit,TEAL,WHITE,width=13)
        confirm.pack(side="right")
        button(bar,"返回",dia.destroy,BG,INK).pack(side="right",padx=10)
        update()
        grid.bind("<<TreeviewSelect>>",explain)
        grid.selection_set("0")
        explain()
        center(dia,self.root)
        grid.focus_set()

    def write_packages(self,preview,batch):
        completed=[]
        def run():
            self.same()
            v=bua.install(self.dev,preview,batch,self.progress,completed)
            cfg=desktop.read(self.dev)
            return v,(f"桌面已同步，共 {card.u(cfg,desktop.TOTAL)} 项。" if cfg else "尚无缓存，H3 下次启动时将扫描应用。")
        def done(result):
            v,icons=result
            self.show("B",bua.PARTS,v,completed,apps=True)
            tip=("请断开设备，在 Windows 中安全弹出，再装回已关机的 H3。" if self.dev.physical
                 else "已更新镜像文件，实体卡未改动。")
            names="\n".join(completed[:7])+("\n…" if len(completed)>7 else "")
            msg.showinfo("写入完成",f"已写入并核对 {len(completed)} 个程序，跳过 {len(preview[2])-len(completed)} 个。\n"
                         f"{bua.DEST}\n\n{names}\n\n{icons}\n{tip}",parent=self.root)
        def failed(err):
            current=batch[min(len(completed),len(batch)-1)].name
            note=f"已核对 {len(completed)} 项，停止于 {current}。请重新查看应用目录。"
            if len(completed)==len(batch):
                note=f"已核对 {len(completed)} 个应用文件，未能确认桌面同步。"
            if completed:
                note+="\n检查介质后可单独点「同步桌面图标」，无需重复安装已写入的程序。"
            detail=pretty(err)
            if isinstance(err,OSError):
                self.close()
            else:
                self.programs()
            return note+"\n\n"+detail
        self.task("正在准备安装…",run,done,failed)

    def backup(self,unlock=False,after=None):
        d=self.dev
        if not d or self.busy:
            return
        f=dlg.asksaveasfilename(title="保存并校验整卡备份，选择电脑上的磁盘",defaultextension=".img",
            initialfile="H3-"+time.strftime("%Y%m%d-%H%M%S")+".img",filetypes=[("整卡镜像","*.img")])
        if not f:
            return
        self.external(f)
        import shutil
        card.check(not Path(f).exists() and not Path(f+".partial").exists(),"备份不会覆盖已有文件，请另选名称。")
        card.check(shutil.disk_usage(Path(f).parent).free>d.sectors*512,"所选位置空间不足。")
        def run():
            self.same()
            target=d
            if unlock:
                target=win.Reader(d.info,lock=True)
            try:
                card.check(card.fingerprint(target)==self.identity,"系统卡已更换。")
                sha=card.backup(target,f,self.progress)
                return target,sha
            except Exception:
                if unlock:
                    target.close()
                raise
        def done(result):
            target,sha=result
            if unlock:
                d.close()
                self.dev=target
                target.writable=True
                if after:
                    after()
                    return
                self.refresh()
            msg.showinfo("备份已校验",f"{f}\n\nSHA-256\n{sha}\n\n"+
                         ("本次连接已启用写入。操作结束后请断开设备。" if unlock else "可通过“打开镜像”浏览备份并导出文件。"))
        self.task("正在准备备份…",run,done)

    def unlock(self):
        d=self.dev
        if self.busy or not d:
            return
        if d.writable:
            self.close()
            if d.physical:
                self.card()
            else:
                self.open(lambda:card.Image(d.path))
            return
        if d.physical:
            if msg.askyesno("启用实体卡写入",d.title+"\n\n将锁定并暂时卸载卡上的 Windows 卷，然后备份整卡并校验。\n请关闭占用卡的程序。备份需要 "+card.size(d.sectors*512)+" 的空间。\n\n仅在校验通过后启用写入，是否继续？",default="no"):
                self.backup(True)
        elif msg.askyesno("修改镜像",str(d.path)+"\n\n操作将直接修改此镜像，请保留原始备份。启用写入？",default="no"):
            self.writable_image()
            self.refresh()

    def writable_image(self):
        card.check(not self.dev.physical,"当前设备不是镜像。")
        disk=card.Image(self.dev.path,True)
        try:
            card.check(card.fingerprint(disk)==self.identity,"镜像已变化")
        except Exception:
            disk.close()
            raise
        self.dev.close()
        self.dev=disk

    def modify(self,name,action,source=None):
        if self.busy or not self.dev or not self.dev.writable:
            return
        old=next((e for e in self.rows if e.name.casefold()==name.casefold()),None)
        appfile=(self.letter=="B" and self.parts==bua.PARTS and name.lower().endswith(".bua")
                 and action!="mkdir" and not (old and old.directory))
        if appfile and action=="put":
            card.check("C" in self.vols,"找不到配置卷，无法同步桌面。")
            return self.choose_packages([source])
        if action=="put":
            self.external(source)
        verb="删除" if action=="delete" else ("替换" if old else ("导入" if action=="put" else "新建"))
        detail=self.letter+":\\"+"\\".join(self.parts+[name])
        if appfile:
            detail+="\n将同步更新 H3 桌面图标。"
        if not msg.askyesno("确认"+verb, f"{self.dev.title}\n\n{verb}  {detail}\n\n将立即写入，操作期间请勿拔卡。",default="no"):
            return
        def run():
            self.same()
            current=card.Volume(self.dev,self.letter)
            rows=current.folder(current.locate(self.parts))[1]
            card.check(rows==self.rows and current.fat==self.v.fat,"目录已变化，请重新打开。")
            plan=desktop.plan(self.dev,remove=name.casefold()) if appfile else None
            v=card.change(self.dev,self.letter,self.parts,name,action,source,old is not None)
            if appfile:
                try:
                    desktop.sync(self.dev,plan)
                except (OSError,ValueError) as err:
                    raise OSError("文件已删除，桌面同步未完成。检查介质后请点「同步桌面图标」。\n"+str(err)) from err
            return v
        def done(v):
            self.show(self.letter,self.parts,v,apps=self.apps)
            self.status.config(text=verb+"成功，已回读校验  ·  "+name)
        self.task("正在"+verb+"并回读校验…",run,done,
                  lambda e:self.close() if isinstance(e,OSError) else self.refresh())

    def put(self):
        f=dlg.askopenfilename(title="导入文件到当前目录")
        if f:
            self.modify(Path(f).name,"put",f)

    def mkdir(self):
        name=simpledialog.askstring("新建文件夹","名称",parent=self.root)
        if name:
            self.modify(name,"mkdir")

    def remove(self):
        sel=self.selected()
        if len(sel)==1:
            self.modify(sel[0].name,"delete")

if __name__=="__main__":
    ctypes.windll.user32.SetProcessDPIAware()
    root=tk.Tk()
    app=App(root)
    if len(sys.argv)==2 and sys.argv[1]=="--self-test":
        root.withdraw()
        root.update_idletasks()
        root.destroy()
    else:
        if len(sys.argv)==2 and Path(sys.argv[1]).suffix.lower() in (".img",".raw",".bin"):
            app.open(lambda:card.Image(sys.argv[1]))
        elif sys.argv[1:]==["--connect"] and win.admin():
            root.after(100,app.card)
        root.mainloop()
