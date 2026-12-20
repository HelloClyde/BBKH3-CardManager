import hashlib
import os
import tempfile
import unittest
import msvcrt

from windows import control, api, H, w, ok, seek
from card import *

from fixtures_h3 import sample, programs, fake_bua, PACKAGES, stale_desktop


class Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        cls.home=Path(cls.tmp.name)
        cls.path=cls.home/"sample.img"
        sample(cls.path)
        cls.dev=Image(cls.path,True)

    @classmethod
    def tearDownClass(cls):
        cls.dev.close()
        cls.tmp.cleanup()

    def test_generated_layout(self):
        self.assertEqual(list(identify(self.dev)),list("ABCD"))
        for letter in LAYOUT:
            v=Volume(self.dev,letter)
            v.audit()
        v=Volume(self.dev,"B")
        rows=v.folder(v.locate(["应用","程序"]))[1]
        ref={k:hashlib.sha256(v).hexdigest() for k,v in programs().items()}
        self.assertEqual(len(rows),40)
        for e in rows:
            f=self.home/e.name
            v.export(e,f)
            self.assertEqual(hashlib.sha256(f.read_bytes()).hexdigest(),ref[e.name])

    def test_write(self):
        for letter in LAYOUT:
            parts=["应用","程序"] if letter=="B" else []
            src=self.home/"source"
            src.write_bytes(os.urandom(17000))
            name="三盘 USB 中文测试 123456.bua"
            old=Volume(self.dev,letter)
            other=old.read(0)
            v=change(self.dev,letter,parts,name,"put",src)
            self.assertEqual(v.free,old.free-3)
            def lookup():
                v=Volume(self.dev,letter)
                return next(e for e in v.folder(v.locate(parts))[1] if e.name==name)
            dest=self.home/(letter+"-test")
            v.export(lookup(),dest)
            self.assertEqual(src.read_bytes(),dest.read_bytes())
            with self.assertRaises(ValueError):
                change(self.dev,letter,parts,name,"put",src)
            src.write_bytes(b"new")
            v=change(self.dev,letter,parts,name,"put",src,True)
            self.assertEqual(v.free,old.free-1)
            v.export(lookup(),dest.with_suffix(".new"))
            self.assertEqual(dest.with_suffix(".new").read_bytes(),b"new")
            v=change(self.dev,letter,parts,name,"delete")
            self.assertEqual((v.free,v.read(0)),(old.free,other))

    def test_folder(self):
        change(self.dev,"C",[],"目录","mkdir")
        src=self.home/"zero"
        src.write_bytes(b"")
        change(self.dev,"C",["目录"],"空文件.txt","put",src)
        with self.assertRaises(ValueError):
            change(self.dev,"C",[],"目录","delete")
        change(self.dev,"C",["目录"],"空文件.txt","delete")
        change(self.dev,"C",[],"目录","delete")
        with self.assertRaises(ValueError):
            change(self.dev,"B",[],"../abc","mkdir")

    def test_readonly_and_fault(self):
        ro=Image(self.path)
        try:
            with self.assertRaises(ValueError):
                change(ro,"A",[],"test","mkdir")
        finally:
            ro.close()
        old=Volume(self.dev,"B")
        original=self.dev.write
        state=[0]
        def fail(pos,b):
            state[0]+=1
            if state[0]==4:
                raise OSError("test failure")
            original(pos,b)
        self.dev.write=fail
        try:
            with self.assertRaisesRegex(OSError,"已回滚"):
                change(self.dev,"B",[],"回滚测试","mkdir")
        finally:
            self.dev.write=original
        v=Volume(self.dev,"B")
        self.assertEqual(v.fat,old.fat)
        self.assertFalse(any(e.name=="回滚测试" for e in v.folder(2)[1]))
        v.audit()

    def test_win32_io(self):
        # Exercise the production aligned Win32 I/O code on an ordinary
        # temporary file. Do not enumerate, lock, or open any real device.
        import windows as win
        file=self.home/"win32.raw"
        file.write_bytes(bytes(6*1024*1024))
        device=win.Reader.__new__(win.Reader)
        device.locks=[]
        device.f=win.handle(str(file),True)
        device.ptr=win.alloc(None,4194304,0x3000,4)
        try:
            win.ok(device.ptr)
            device.sectors=file.stat().st_size//512
            device.writable=False
            with self.assertRaises(ValueError):
                device.write(0,bytes(512))
            device.writable=True
            data=os.urandom(4194304+512)
            device.write(1,data)
            device.flush()
            self.assertEqual(device.read(1,len(data)//512),data)
            self.assertEqual(device.read(0),bytes(512))
            with self.assertRaises(ValueError):
                device.write(device.sectors,bytes(512))
            with self.assertRaises(ValueError):
                device.write(1,b"short")
        finally:
            device.close()

    def test_growth(self):
        # Keep the extension isolated from the other tests in a new subdirectory.
        v=change(self.dev,"C",[],"扩展","mkdir")
        src=self.home/"empty"
        src.write_bytes(b"")
        files=["文"*198+f"{i:02}.txt" for i in range(16)]
        for name in files:
            v=change(self.dev,"C",["扩展"],name,"put",src)
        head=v.locate(["扩展"])
        self.assertEqual(len(list(v.chain(head))),2)
        self.assertEqual([e.name for e in v.folder(head)[1]],files)
        for name in files:
            change(self.dev,"C",["扩展"],name,"delete")
        change(self.dev,"C",[],"扩展","delete")

    def test_backup(self):
        p=self.home/"part.img"
        with p.open("xb") as f:
            control(msvcrt.get_osfhandle(f.fileno()),0x900c4)
            f.seek(0x20000*512)
            f.write(self.dev.read(0x20000,1024))
            f.truncate(0x61000*512)
        ro=Image(p)
        copy=self.home/"backup.img"
        try:
            digest=backup(ro,copy)
            with self.assertRaises(ValueError):
                backup(ro,copy)
        finally: ro.close()
        with copy.open("rb") as f:
            self.assertEqual(hashlib.file_digest(f,"sha256").hexdigest(),digest)
        restored=Image(copy)
        try:
            self.assertEqual(list(identify(restored)),["A"])
        finally:restored.close()

    def test_ui(self):
        import app
        from unittest.mock import patch
        root=app.tk.Tk()
        root.withdraw()
        gui=app.App(root)
        errors=[]
        root.report_callback_exception=lambda t,e,tb:errors.append(str(e))
        def wait():
            end=time.monotonic()+20
            while gui.busy:
                root.update()
                time.sleep(.01)
                self.assertLess(time.monotonic(),end)
            root.update()
            self.assertFalse(errors,errors)
        try:
            with patch.object(app.msg,"askyesno",return_value=True), \
                 patch.object(app.msg,"showerror",side_effect=lambda t,s,**kw:errors.append(s)):
                gui.open(lambda:Image(self.path))
                wait()
                self.assertEqual(gui.letter,"B")
                self.assertFalse(gui.dev.writable)
                gui.programs()
                wait()
                self.assertEqual(len(gui.items),40)
                gui.filter.set("下载助手")
                self.assertEqual(len(gui.items),1)
                gui.filter.set("")
                gui.unlock()
                wait()
                self.assertTrue(gui.dev.writable)
                source=self.home/"界面测试.txt"
                source.write_bytes(b"test from UI")
                gui.modify(source.name,"put",source)
                wait()
                self.assertEqual(len(gui.items),41)
                gui.tree.selection_set(next(k for k,e in gui.items.items() if e.name==source.name))
                dest=self.home/"export"
                dest.mkdir()
                with patch.object(app.dlg,"askdirectory",return_value=str(dest)):
                    gui.export()
                    wait()
                self.assertEqual((dest/source.name).read_bytes(),source.read_bytes())
                gui.remove()
                wait()
                self.assertEqual(len(gui.items),40)
        finally:
            gui.quit()

class InstallTest(unittest.TestCase):


    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(self.tmp.cleanup)
        self.home=Path(self.tmp.name)
        self.path=self.home/"apps.img"
        sample(self.path)
        self.packages=self.home/"input"
        self.packages.mkdir()
        for name,number in PACKAGES:
            (self.packages/(name+".bua")).write_bytes(fake_bua(name,number))
        self.original=self.home/"original"
        self.original.mkdir()
        for name,data in programs().items():
            (self.original/name).write_bytes(data)

    def test_packages(self):
        import bua
        programs=list(self.original.glob("*.bua"))
        self.assertEqual(len(programs),40)
        for p in programs:
            self.assertTrue(bua.verify(p.read_bytes()).icon)
        d=Image(self.path,True)
        self.addCleanup(d.close)
        src=self.packages/"测试日历.bua"
        altered=self.home/src.name
        data=bytearray(src.read_bytes())
        data[-12]^=1
        altered.write_bytes(data)
        preview=bua.prepare(d,[altered,self.packages/"编号冲突.bua",programs[0],src,src])
        self.assertEqual([p.action for p in preview[2]],["skip","skip","skip","new","skip"])
        self.assertIn("校验失败",preview[2][0].reason)
        self.assertIn("屏幕校准",preview[2][1].reason)
        self.assertIn("已安装",preview[2][2].reason)
        self.assertIn("重复",preview[2][4].reason)
        app=preview[2][3]
        v=bua.install(d,preview,[app],lambda *a:None,[])
        with self.assertRaisesRegex(ValueError,"目录已变化"):
            bua.install(d,preview,[app],lambda *a:None,[])
        data=bytearray(src.read_bytes())
        data[180]^=1 # Different artwork, same application.
        altered.write_bytes(data)
        change_set=bua.prepare(d,[altered])
        self.assertEqual(change_set[2][0].action,"replace")
        altered.write_bytes(b"source changed during backup")
        v=bua.install(d,change_set,change_set[2],lambda *a:None,[])
        row=next(e for e in v.folder(v.locate(bua.PARTS))[1] if e.name==src.name)
        self.assertEqual(bua.content(v,row),data)

    def test_desktop(self):
        import bua,desktop
        from unittest.mock import patch
        d=Image(self.path,True)
        self.addCleanup(d.close)
        self.assertEqual(desktop.plan(d),(None,None))
        change(d,"C",[],desktop.NAME,"put",stale_desktop())
        change(d,"B",bua.PARTS,"共享编号.bua","put",fake_bua("共享编号",270))
        src=self.packages/"测试日历.bua"
        preview=bua.prepare(d,[src])
        bua.install(d,preview,preview[2],lambda *a:None,[])
        cfg=desktop.read(d)
        self.assertEqual(u(cfg,0),sum(cfg[4:]))
        self.assertEqual(cfg[-8:],b"settings")
        self.assertEqual(u(cfg,0x1956c),43)
        self.assertEqual(u(cfg,0x195dc),3)
        self.assertEqual(u(cfg,0x18c08),40)
        self.assertEqual([u(cfg,0xcb88+308*i+28) for i in range(40,43)],[270,270,272])
        with patch.object(d,"write",side_effect=AssertionError):
            self.assertIn("最新",desktop.sync(d))
        # Replace an icon with the other supported geometry.
        new=bytearray(fake_bua("测试日历",273))
        new[:64]=bua.decoded_header(new)[:64]
        struct.pack_into("<I",new,12,272)
        struct.pack_into("<I",new,156,sum(new[:156])^0x312d464b)
        new[:64]=bua.decoded_header(new)[:64]
        src.write_bytes(new)
        preview=bua.prepare(d,[src])
        bua.install(d,preview,preview[2],lambda *a:None,[])
        self.assertNotEqual(u(desktop.read(d),0xcb88+308*42+32),u(cfg,0xcb88+308*42+32))
        broken=bytes(4)+cfg[4:]
        change(d,"C",[],desktop.NAME,"put",broken,True)
        preview=bua.prepare(d,[self.packages/"示例相册.bua"])
        with patch.object(d,"write",side_effect=AssertionError), self.assertRaisesRegex(ValueError,"缓存"):
            bua.install(d,preview,preview[2],lambda *a:None,[])
        self.assertEqual(desktop.read(d),broken)

    def test_install_ui(self):
        import app,bua
        import desktop
        from unittest.mock import patch
        root=app.tk.Tk()
        root.withdraw()
        gui=app.App(root)
        self.addCleanup(gui.quit)
        errors=[]
        root.report_callback_exception=lambda t,e,tb:errors.append(str(e))
        def wait():
            end=time.monotonic()+20
            while gui.busy:
                root.update()
                time.sleep(.01)
                self.assertLess(time.monotonic(),end)
            root.update()
        def children(widget):
            for child in widget.winfo_children():
                yield child
                yield from children(child)
        def button(title):
            return next(w for w in children(root.grab_current()) if
                        isinstance(w,app.tk.Button) and w.cget("text")==title)
        paths=[self.packages/n for n in ("测试日历.bua","示例相册.bua","编号冲突.bua")]
        d=Image(self.path,True)
        try:
            change(d,"C",[],desktop.NAME,"put",stale_desktop())
        finally:
            d.close()
        with patch.object(app.dlg,"askopenfilenames",return_value=paths) as choose, \
             patch.object(app.msg,"showinfo"), \
             patch.object(app.msg,"showerror",side_effect=lambda t,s,**kw:errors.append(s)):
            gui.open(lambda:Image(self.path))
            wait()
            self.assertTrue(gui.apps)
            self.assertEqual(len(gui.meta),40)
            with patch.object(app.msg,"askyesno",return_value=False):
                gui.desktopbtn.invoke()
                wait()
                self.assertFalse(gui.dev.writable)
                self.assertEqual(desktop.read(gui.dev),stale_desktop())
            gui.installbtn.invoke()
            wait()
            button("返回").invoke()
            self.assertFalse(gui.dev.writable)
            self.assertEqual(len(gui.meta),40)
            gui.show("C",[])
            wait()
            gui.installbtn.invoke()
            wait()
            button("写入镜像").invoke()
            wait()
            self.assertFalse(errors,errors)
            self.assertEqual(len(gui.meta),42)
            self.assertEqual(u(desktop.read(gui.dev),desktop.TOTAL),43)
            self.assertEqual(set(e.name for e in gui.selected()),{p.name for p in paths[:2]})
            gui.filter.set("272")
            self.assertEqual(len(gui.items),1)
            new=self.home/paths[0].name
            data=bytearray(paths[0].read_bytes())
            data[180]^=1
            new.write_bytes(data)
            choose.return_value=[new]
            gui.installbtn.invoke()
            wait()
            self.assertEqual(button("写入镜像").cget("state"),"disabled")
            next(w for w in children(root.grab_current()) if isinstance(w,app.tk.Checkbutton)).invoke()
            self.assertEqual(button("写入镜像").cget("state"),"normal")
            button("返回").invoke()
            gui.close()
            # Exercise backup failure on a file-backed double only.
            gui.open(lambda:Image(self.path))
            wait()
            d=gui.dev
            d.physical=True
            d.external=lambda p:None
            d.info={"readonly":False}
            with patch.object(app.win,"Reader",side_effect=lambda info,lock:Image(self.path)), \
                 patch.object(app.dlg,"asksaveasfilename",return_value=str(self.home/"unused.img")), \
                 patch.object(app.card,"backup",side_effect=OSError("模拟备份失败")), \
                 patch.object(bua,"install") as write:
                gui.installbtn.invoke()
                wait()
                next(w for w in children(root.grab_current()) if isinstance(w,app.tk.Checkbutton)).invoke()
                button("备份并安装").invoke()
                wait()
                write.assert_not_called()
                self.assertFalse(gui.dev.writable)
                self.assertEqual(errors,["模拟备份失败"])
            errors.clear()
            # The same preview should install automatically after a successful
            # backup, without prompting for the source a second time.
            target=Image(self.path,True)
            self.addCleanup(target.close)
            target.writable=False
            target.physical=True
            target.external=lambda p:None
            target.info=d.info
            def verified(current,path,report):
                self.assertIs(current,target)
                self.assertFalse(current.writable)
                report(.25,"正在备份整卡")
                report(.8,"正在回读校验")
                return "test"
            with patch.object(app.win,"Reader",return_value=target), \
                 patch.object(app.dlg,"asksaveasfilename",return_value=str(self.home/"unused.img")), \
                 patch.object(app.card,"backup",side_effect=verified) as backup:
                gui.installbtn.invoke()
                wait()
                next(w for w in children(root.grab_current()) if isinstance(w,app.tk.Checkbutton)).invoke()
                button("备份并安装").invoke()
                wait()
                backup.assert_called_once()
                self.assertFalse(errors,errors)
                self.assertTrue(gui.dev.writable)
                self.assertEqual(len(gui.selected()),1)
                self.assertEqual(bua.content(gui.v,gui.selected()[0]),data)
            with patch.object(app.msg,"askyesno",return_value=True):
                gui.remove()
                wait()
                self.assertEqual(u(desktop.read(gui.dev),desktop.TOTAL),42)
                change(gui.dev,"C",[],desktop.NAME,"put",stale_desktop(),True)
                gui.desktopbtn.invoke()
                wait()
                self.assertEqual(u(desktop.read(gui.dev),desktop.TOTAL),42)
                self.assertFalse(errors,errors)

if __name__=="__main__":
    unittest.main(verbosity=2)
