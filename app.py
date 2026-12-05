"""FetchFlow desktop UI — compact, macOS-inspired, cross-platform."""
import os, sys, time, threading, queue, webbrowser, subprocess, tkinter as tk
from tkinter import filedialog, messagebox
from pathlib import Path
from engine import Engine, find_engine, data_dir, load_state, save_state, human, eta, filename
from tasks import Controller, new_task, target, safe_resume
from updater import latest_release, needs_update, RELEASES

if __name__=="__main__" and len(sys.argv)>2 and sys.argv[1]=="--self-test":
    from selftest import run
    sys.exit(run(sys.argv[2]))

import customtkinter as ctk
ctk.set_appearance_mode("System")
ctk.set_default_color_theme("blue")
BG=("#F5F5F7","#1B1B1F"); SIDE=("#ECECF0","#222226"); CARD=("#FFFFFF","#29292D")
TEXT=("#1D1D1F","#F5F5F7"); MUTED=("#73737A","#A1A1AA"); BORDER=("#E3E3E8","#39393E")
BLUE=("#007AFF","#0A84FF"); BLUEH=("#0068D9","#0877E6"); SOFT=("#E9F2FF","#243C5A")
GREEN=("#20844B","#5DCE87"); ORANGE=("#B56A10","#FBBF62")
FONT="Helvetica Neue" if sys.platform=="darwin" else "Segoe UI"
def font(size=13,weight="normal"): return ctk.CTkFont(family=FONT,size=size,weight=weight)
def label(parent,text="",size=13,color=TEXT,weight="normal",**kw):
    return ctk.CTkLabel(parent,text=text,font=font(size,weight),text_color=color,**kw)
def btn(parent,text,command,primary=False,**kw):
    return ctk.CTkButton(parent,text=text,command=command,height=34,corner_radius=9,font=font(13,"bold"),
        fg_color=BLUE if primary else ("#F0F0F3","#39393E"),hover_color=BLUEH if primary else ("#E1E1E7","#48484E"),
        text_color="#FFFFFF" if primary else TEXT,**kw)
def state_text(t):
    st=t["status"]
    if st=="active" and not t.get("speed") and time.monotonic()-t.get("stalled_at",time.monotonic())>12: return "等待连接 · 自动重试"
    return {"starting":"正在准备","waiting":"排队中","active":"下载中","paused":"已暂停","retrying":"连接中断 · 正在重试","complete":"已完成","error":"需要处理","stopped":"等待恢复"}.get(st,st)
class TaskCard(ctk.CTkFrame):
    def __init__(self,parent,app,task):
        super().__init__(parent,fg_color=CARD,border_width=1,border_color=BORDER,corner_radius=15)
        self.app=app; self.t=task; self.grid_columnconfigure(0,weight=1)
        top=ctk.CTkFrame(self,fg_color="transparent"); top.grid(row=0,column=0,columnspan=2,sticky="ew",padx=18,pady=(12,4)); top.grid_columnconfigure(1,weight=1)
        icon=ctk.CTkFrame(top,width=40,height=44,fg_color=SOFT,corner_radius=11); icon.grid(row=0,column=0,rowspan=2,padx=(0,12),sticky="ns"); icon.grid_propagate(False)
        label(icon,"↓",22,BLUE,"bold").place(relx=.5,rely=.5,anchor="center")
        self.title=label(top,"",15,TEXT,"bold",anchor="w");self.title.grid(row=0,column=1,sticky="ew")
        self.meta=label(top,"",12,MUTED,anchor="w"); self.meta.grid(row=1,column=1,sticky="ew")
        self.status=label(top,"",12,BLUE,"bold",anchor="e");self.status.grid(row=0,column=2,sticky="e",padx=(8,0))
        self.percent=label(top,"",13,TEXT,"bold",anchor="e");self.percent.grid(row=1,column=2,sticky="e")
        self.progress=ctk.CTkProgressBar(self,height=7,corner_radius=4,fg_color=BORDER,progress_color=BLUE);self.progress.grid(row=1,column=0,columnspan=2,sticky="ew",padx=18,pady=(7,7))
        bottom=ctk.CTkFrame(self,fg_color="transparent");bottom.grid(row=2,column=0,columnspan=2,sticky="ew",padx=18,pady=(0,12));bottom.grid_columnconfigure(0,weight=1)
        self.detail=label(bottom,"",12,MUTED,anchor="w");self.detail.grid(row=0,column=0,sticky="w")
        self.action=btn(bottom,"暂停",lambda:app.toggle(task),width=80);self.action.grid(row=0,column=1,padx=(8,6))
        self.folder=btn(bottom,"目录",lambda:app.open_folder(task),width=60);self.folder.grid(row=0,column=2)
        self.remove=btn(bottom,"移除",lambda:app.remove(task),width=60);self.remove.grid(row=0,column=3,padx=(6,0))
        self.error=label(self,"",11,ORANGE,anchor="w",justify="left",wraplength=530)
        self.update_card()
    def update_card(self):
        t=self.t; st=t["status"]; done=t.get("done",0); total=t.get("total",0); speed=t.get("speed",0)
        percent=100 if st=="complete" else min(100,done*100/total) if total else 0
        n=t["name"]; self.title.configure(text=n if len(n)<=68 else n[:39]+"…"+n[-23:])
        self.meta.configure(text=f"{human(done)} / {human(total) if total else '未知大小'}")
        self.status.configure(text=state_text(t),text_color=GREEN if st=="complete" else ORANGE if st in ("error","retrying","paused") else BLUE)
        self.percent.configure(text=f"{percent:.1f}%")
        self.progress.set(percent/100); self.progress.configure(progress_color=GREEN if st=="complete" else ("#9C9CA4","#666670") if st=="paused" else BLUE)
        if st=="active":
            detail=f"{human(speed,True)}  ·  剩余 {eta((total-done)/speed if total and speed else None)}  ·  {t.get('conn',0)} 个连接"
        elif st=="retrying": detail=f"自动重试 · {max(0,int(t.get('retry_at',0)-time.monotonic()))} 秒后"
        elif st=="paused": detail="已保留下载进度"
        elif st=="complete": detail="下载完成"
        elif st=="error": detail="点击继续重试"
        else: detail="等待内核或下载连接"
        self.detail.configure(text=detail)
        self.action.configure(text="继续" if t.get("intent")!="run" or st=="paused" else "暂停",state="disabled" if st=="complete" else "normal",
                              fg_color=BLUE if st in ("paused","error") else ("#F0F0F3","#39393E"),text_color="#FFFFFF" if st in ("paused","error") else TEXT)
        err=t.get("error","")
        if err and st in ("error","retrying"):
            self.error.configure(text=err[:240]);self.error.grid(row=3,column=0,columnspan=2,sticky="ew",padx=18,pady=(0,10))
        else:self.error.grid_remove()

class App:
    def __init__(self,root):
        self.root=root; root.title("FetchFlow"); root.geometry("1120x720");root.minsize(880,580); root.configure(fg_color=BG)
        self.store=data_dir(); self.statefile=self.store/"tasks.json"; self.state=load_state(self.statefile)
        self.controller=Controller(self.state.get("tasks",[])); self.engine=None; self.ready=False; self.version=""; self.failed=0;self.start_at=0
        self.filter="all";self.cards={};self.update_queue=queue.Queue();self.checking=False;self.dialog=None
        self.directory=self.state.get("directory",str(Path.home()/"Downloads"));self.threads=self.state.get("threads",16)
        self.build();root.protocol("WM_DELETE_WINDOW",self.close);root.after(100,self.start_engine);root.after(1000,self.poll)
    def build(self):
        r=self.root;r.grid_columnconfigure(1,weight=1);r.grid_rowconfigure(0,weight=1)
        side=ctk.CTkFrame(r,fg_color=SIDE,corner_radius=0,width=204);side.grid(row=0,column=0,sticky="ns");side.grid_propagate(False)
        side.grid_columnconfigure(0,weight=1);side.grid_rowconfigure(7,weight=1)
        brand=ctk.CTkFrame(side,fg_color="transparent");brand.grid(row=0,column=0,sticky="ew",padx=18,pady=(26,30))
        label(brand,"FetchFlow",22,TEXT,"bold").pack(anchor="w")
        label(brand,"下载管理器",12,MUTED).pack(anchor="w")
        label(side,"资料库",11,MUTED,"bold").grid(row=1,column=0,sticky="w",padx=20,pady=(0,8))
        self.nav={}
        for i,(key,name) in enumerate([("all","全部任务"),("running","下载中"),("paused","已暂停"),("complete","已完成"),("error","需要处理")]):
            b=ctk.CTkButton(side,text=name,command=lambda k=key:self.switch(k),anchor="w",height=39,corner_radius=8,font=font(13,"bold"),fg_color="transparent",hover_color=("#DDDEE4","#34343A"),text_color=TEXT)
            b.grid(row=i+2,column=0,sticky="ew",padx=12,pady=2);self.nav[key]=b
        self.engine_label=label(side,"内核启动中",12,MUTED,anchor="w");self.engine_label.grid(row=8,column=0,sticky="ew",padx=18,pady=(8,4))
        btn(side,"检查内核更新",self.check_update,width=160).grid(row=9,column=0,padx=14,pady=(0,9),sticky="ew")
        label(side,"v1.2.0",11,MUTED).grid(row=10,column=0,pady=(0,18))
        main=ctk.CTkFrame(r,fg_color=BG,corner_radius=0);main.grid(row=0,column=1,sticky="nsew");main.grid_columnconfigure(0,weight=1);main.grid_rowconfigure(2,weight=1)
        head=ctk.CTkFrame(main,fg_color="transparent");head.grid(row=0,column=0,sticky="ew",padx=26,pady=(25,12));head.grid_columnconfigure(0,weight=1)
        self.heading=label(head,"全部任务",26,TEXT,"bold",anchor="w");self.heading.grid(row=0,column=0,sticky="w")
        btn(head,"＋ 新建下载",self.new_download,True,width=130).grid(row=0,column=1,sticky="e")
        self.summary=label(main,"",13,MUTED,anchor="w");self.summary.grid(row=1,column=0,sticky="ew",padx=28,pady=(0,12))
        self.list=ctk.CTkScrollableFrame(main,fg_color="transparent",corner_radius=0,scrollbar_button_color=BORDER);self.list.grid(row=2,column=0,sticky="nsew",padx=(20,20),pady=(0,10));self.list.grid_columnconfigure(0,weight=1)
        self.empty=ctk.CTkFrame(self.list,fg_color=CARD,corner_radius=16,border_width=1,border_color=BORDER)
        label(self.empty,"↓",42,BLUE,"bold").pack(pady=(35,8));label(self.empty,"暂无下载任务",18,TEXT,"bold").pack()
        label(self.empty,"点击新建下载，添加文件链接。",13,MUTED).pack(pady=(4,15));btn(self.empty,"新建下载",self.new_download,True,width=140).pack(pady=(0,35))
        self.footer=label(main,"准备就绪",12,MUTED,anchor="w");self.footer.grid(row=3,column=0,sticky="ew",padx=28,pady=(0,13))
        self.root.bind("<Command-n>" if sys.platform=="darwin" else "<Control-n>",lambda e:self.new_download())
        self.switch("all")
    def persist(self):
        try:save_state(self.statefile,dict(tasks=self.controller.tasks,directory=self.directory,threads=self.threads))
        except Exception as e:self.footer.configure(text="保存记录失败："+str(e))
    def start_engine(self):
        try:
            exe=find_engine()
            if not exe:raise RuntimeError("未找到内置 aria2，请重新安装 FetchFlow")
            self.engine=Engine(exe,self.store);self.start_at=time.monotonic();self.ready=False;self.engine_label.configure(text="内核启动中");self.root.after(200,self.check_ready)
        except Exception as e:self.engine_label.configure(text="内核不可用",text_color=ORANGE);self.footer.configure(text=str(e))
    def check_ready(self):
        if not self.engine:return
        try:
            if self.engine.ready():
                self.version=self.engine.call("getVersion")["version"];self.ready=True;self.failed=0;self.controller.attach(self.engine)
                self.engine_label.configure(text="● aria2 "+self.version,text_color=GREEN);self.footer.configure(text="已连接 · 自动恢复未完成任务");return
            if time.monotonic()-self.start_at<10:self.root.after(250,self.check_ready);return
            raise RuntimeError("aria2 启动超时")
        except Exception as e:self.footer.configure(text=str(e));self.engine_label.configure(text="内核不可用",text_color=ORANGE)
    def poll(self):
        if self.ready:
            before=[(t.get("status"),t.get("done"),t.get("gid")) for t in self.controller.tasks]
            try:self.controller.poll();self.failed=0
            except Exception:self.failed+=1
            if self.engine.proc.poll() is not None or self.failed>=5:
                self.ready=False;self.controller.detach();self.engine.close();self.engine=None;self.footer.configure(text="内核重新连接中…");self.persist();self.root.after(1000,self.start_engine)
            elif before!=[(t.get("status"),t.get("done"),t.get("gid")) for t in self.controller.tasks]:self.persist()
        self.refresh();self.root.after(1000,self.poll)
    def switch(self,key):
        self.filter=key;self.refresh()
    def refresh(self):
        counts={"all":len(self.controller.tasks),"running":0,"paused":0,"complete":0,"error":0}
        speed=0
        for t in self.controller.tasks:
            k="running" if t.get("intent")=="run" else t["status"]
            if k in counts:counts[k]+=1
            speed+=t.get("speed",0)
        names={"all":"全部任务","running":"下载中","paused":"已暂停","complete":"已完成","error":"需要处理"}
        for k,b in self.nav.items():b.configure(text=f"{names[k]}  {counts[k]}",fg_color=SOFT if k==self.filter else "transparent",text_color=BLUE if k==self.filter else TEXT)
        self.heading.configure(text=names[self.filter]);self.summary.configure(text=f"{counts['all']} 个任务  ·  {counts['running']} 个正在传输  ·  总速度 {human(speed,True)}")
        visible=[]
        for t in self.controller.tasks:
            k="running" if t.get("intent")=="run" else t["status"]
            if self.filter=="all" or self.filter==k:visible.append(t)
        ids={t["id"] for t in visible}
        for key in list(self.cards):
            if key not in ids:self.cards.pop(key).destroy()
        self.empty.grid_remove()
        for i,t in enumerate(visible):
            if t["id"] not in self.cards:self.cards[t["id"]]=TaskCard(self.list,self,t)
            self.cards[t["id"]].grid(row=i,column=0,sticky="ew",padx=3,pady=(0,10));self.cards[t["id"]].update_card()
        if not visible:self.empty.grid(row=0,column=0,sticky="ew",padx=3,pady=(5,0))
    def new_download(self):
        if self.dialog and self.dialog.winfo_exists():self.dialog.focus_force();return
        d=ctk.CTkToplevel(self.root);self.dialog=d;d.title("新建下载");d.geometry("560x385");d.resizable(False,False);d.configure(fg_color=CARD);d.transient(self.root);d.grab_set()
        pad=ctk.CTkFrame(d,fg_color="transparent");pad.pack(fill="both",expand=True,padx=28,pady=22);pad.grid_columnconfigure(0,weight=1)
        label(pad,"新建下载",23,TEXT,"bold",anchor="w").grid(row=0,column=0,columnspan=2,sticky="w",pady=(0,12))
        label(pad,"文件链接",12,MUTED,anchor="w").grid(row=1,column=0,sticky="w")
        u=ctk.CTkEntry(pad,placeholder_text="https://…",height=38,corner_radius=9,border_width=1,border_color=BORDER);u.grid(row=2,column=0,sticky="ew",pady=(3,10))
        def paste():
            try:u.delete(0,"end");u.insert(0,self.root.clipboard_get().strip())
            except tk.TclError:pass
        btn(pad,"粘贴",paste,width=70).grid(row=2,column=1,padx=(8,0),pady=(3,10))
        label(pad,"保存目录",12,MUTED,anchor="w").grid(row=3,column=0,sticky="w")
        f=ctk.CTkEntry(pad,height=38,corner_radius=9,border_width=1,border_color=BORDER);f.insert(0,self.directory);f.grid(row=4,column=0,sticky="ew",pady=(3,10))
        def choose():
            p=filedialog.askdirectory(parent=d,initialdir=f.get())
            if p:f.delete(0,"end");f.insert(0,p)
        btn(pad,"选择",choose,width=70).grid(row=4,column=1,padx=(8,0),pady=(3,10))
        label(pad,"文件名（留空自动识别）",12,MUTED,anchor="w").grid(row=5,column=0,sticky="w")
        n=ctk.CTkEntry(pad,height=36,corner_radius=9,border_width=1,border_color=BORDER,placeholder_text="自动识别");n.grid(row=6,column=0,columnspan=2,sticky="ew",pady=(3,12))
        row=ctk.CTkFrame(pad,fg_color="transparent");row.grid(row=7,column=0,columnspan=2,sticky="ew")
        label(row,"连接数",13).pack(side="left")
        threads=ctk.CTkOptionMenu(row,values=["1","2","4","8","16"],width=70,fg_color=SOFT,button_color=BLUE,text_color=TEXT);threads.set(str(self.threads));threads.pack(side="left",padx=8)
        def submit():
            try:
                t=new_task(u.get(),f.get(),n.get(),threads.get())
                if Path(str(target(t))+".aria2").exists() and not messagebox.askyesno("继续已有下载","发现断点记录，确认来自同一个链接？",parent=d):return
                self.controller.add(t);self.directory=t["directory"];self.threads=t["threads"];self.persist();d.destroy();self.switch("all")
            except Exception as e:messagebox.showerror("无法添加",str(e),parent=d)
        btn(row,"开始下载",submit,True,width=110).pack(side="right");d.bind("<Return>",lambda e:submit());u.focus_set()
    def toggle(self,t):
        try:
            if t.get("intent")=="run" and t["status"]!="paused":self.controller.pause(t)
            else:self.controller.resume(t)
            self.persist();self.refresh()
        except Exception as e:messagebox.showerror("操作失败",str(e))
    def open_folder(self,t):
        p=t["directory"]
        try:
            if sys.platform=="win32":os.startfile(p)
            else:subprocess.Popen(["open" if sys.platform=="darwin" else "xdg-open",p])
        except Exception as e:messagebox.showerror("打开失败",str(e))
    def remove(self,t):
        if t.get("gid") and t["status"]!="complete":
            messagebox.showinfo("移除任务","为了保留断点，请先暂停任务并退出软件，再重新启动后移除。");return
        if messagebox.askyesno("移除任务","仅移除任务记录，不删除下载文件。"):
            self.controller.forget_gid(t);self.controller.tasks.remove(t);self.persist();self.refresh()
    def check_update(self):
        if self.checking:return
        if not self.version:messagebox.showinfo("内核","请等待内核启动。");return
        self.checking=True;self.footer.configure(text="检查官方 aria2 版本中…")
        def work():
            try:self.update_queue.put((True,latest_release()))
            except Exception as e:self.update_queue.put((False,str(e)))
        threading.Thread(target=work,daemon=True).start();self.root.after(200,self.update_result)
    def update_result(self):
        try:ok,result=self.update_queue.get_nowait()
        except queue.Empty:self.root.after(200,self.update_result);return
        self.checking=False;self.footer.configure(text="内核已连接" if self.ready else "内核未连接")
        if not ok:messagebox.showwarning("检查失败",result);return
        if needs_update(self.version,result):
            if messagebox.askyesno("发现新版",f"当前 {self.version} · 最新 {result}\n请使用新版 FetchFlow 更新内核。打开官方发布页面？"):webbrowser.open(RELEASES)
        else:messagebox.showinfo("已是最新版本",f"当前版本：{self.version}\n官方稳定版：{result}")
    def close(self):
        self.persist()
        if self.engine:self.engine.close()
        self.controller.detach();self.persist();self.root.destroy()
if __name__=="__main__":
    if len(sys.argv)>2 and sys.argv[1]=="--ui-self-test":
        import json,tempfile
        root=ctk.CTk();root.withdraw()
        try:
            app=App(root)
            with tempfile.TemporaryDirectory() as folder:
                t=new_task("https://example.invalid/sample.iso",folder,"sample.iso",16)
                app.controller.tasks=[t];app.refresh();root.update_idletasks()
                card=app.cards[t["id"]]
                assert card.action.cget("text")=="暂停"
                t.update(intent="pause",status="paused",done=16,total=100)
                app.refresh();root.update_idletasks()
                assert card.action.cget("text")=="继续"
                assert card.percent.cget("text")=="16.0%"
            Path(sys.argv[2]).write_text(json.dumps({"ok":True,"pause_resume_controls":True}),encoding="utf-8")
        finally:root.destroy()
        sys.exit(0)
    root=ctk.CTk();App(root);root.mainloop()
