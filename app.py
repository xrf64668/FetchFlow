import os, sys, time, uuid, threading, queue, webbrowser, tkinter as tk
from tkinter import ttk, filedialog, messagebox
from pathlib import Path
import subprocess
from engine import *
from updater import latest_release, needs_update, RELEASES

BG="#f3f6fa"; WHITE="#ffffff"; TEXT="#17263a"; MUTED="#64748b"; BLUE="#176bd4"
LABELS={"active":"下载中","waiting":"等待中","paused":"已暂停","complete":"已完成","error":"下载失败","removed":"已停止","stopped":"未启动","starting":"准备中"}

class App:
    def __init__(self,root):
        self.root=root; root.title("FetchFlow 1.1 · 多线程下载器"); root.geometry("1050x650"); root.minsize(760,550); root.configure(bg=BG)
        self.store=data_dir(); self.statefile=self.store/"tasks.json"; state=load_state(self.statefile)
        self.tasks=state.get("tasks",[]); self.engine=None; self.engine_ready=False; self.poll_errors=0
        for t in self.tasks:
            t.update(gid=None,speed=0,conn=0)
            if t.get("status") in ("active","waiting","starting"): t["status"]="stopped"
        self.url=tk.StringVar(); self.dest=tk.StringVar(value=state.get("directory",str(Path.home()/"Downloads")))
        self.name=tk.StringVar(); self.threads=tk.StringVar(value=str(state.get("threads",16)))
        self.custom="" if getattr(sys,"frozen",False) else state.get("engine",""); self.engine_version=""; self.update_queue=queue.Queue(); self.checking_update=False; self.engine_label=tk.StringVar(value="内核检测中"); self.status_text=tk.StringVar(value="准备就绪")
        self.selected_info=tk.StringVar(value="选择一条任务查看详细信息")
        self.style(); self.build(); self.refresh(); root.protocol("WM_DELETE_WINDOW",self.close)
        root.after(80,self.start_engine); root.after(1000,self.poll)

    def style(self):
        s=ttk.Style(); s.theme_use("clam")
        s.configure(".",font=("TkDefaultFont",10),background=BG,foreground=TEXT)
        s.configure("TFrame",background=BG); s.configure("Card.TFrame",background=WHITE)
        s.configure("TLabel",background=BG,foreground=TEXT); s.configure("Card.TLabel",background=WHITE)
        s.configure("Muted.TLabel",background=BG,foreground=MUTED)
        s.configure("TButton",padding=(12,8),borderwidth=0)
        s.configure("Primary.TButton",background=BLUE,foreground="white",padding=(18,10))
        s.map("Primary.TButton",background=[("active","#125bb6"),("disabled","#94a3b8")],foreground=[("disabled","white")])
        s.configure("TEntry",padding=8,fieldbackground=WHITE); s.configure("Treeview",rowheight=38,background=WHITE,fieldbackground=WHITE,borderwidth=0)
        s.configure("Treeview.Heading",padding=8,background="#e9eff6",foreground=MUTED)
        s.map("Treeview",background=[("selected","#dcecff")],foreground=[("selected",TEXT)])
        s.configure("Horizontal.TProgressbar",background=BLUE,troughcolor="#e1e8f0",borderwidth=0,thickness=8)
    def build(self):
        outer=ttk.Frame(self.root,padding=22); outer.pack(fill="both",expand=True)
        top=ttk.Frame(outer); top.pack(fill="x",pady=(0,16))
        ttk.Label(top,text="FetchFlow",font=("TkDefaultFont",22,"bold")).pack(side="left")
        ttk.Button(top,text="检查内核更新",command=self.check_update).pack(side="right")
        if not getattr(sys,"frozen",False): ttk.Button(top,text="内核设置",command=self.select_engine).pack(side="right",padx=3)
        ttk.Label(top,textvariable=self.engine_label,style="Muted.TLabel").pack(side="right",padx=10)
        form=ttk.Frame(outer,style="Card.TFrame",padding=16); form.pack(fill="x")
        form.columnconfigure(1,weight=1)
        ttk.Label(form,text="下载链接",style="Card.TLabel").grid(row=0,column=0,sticky="w",padx=(0,12),pady=4)
        entry=ttk.Entry(form,textvariable=self.url); entry.grid(row=0,column=1,sticky="ew",pady=4)
        entry.bind("<Return>",lambda _:self.add())
        ttk.Button(form,text="粘贴链接",command=self.paste).grid(row=0,column=2,padx=(10,0),pady=4,sticky="ew")
        ttk.Label(form,text="保存目录",style="Card.TLabel").grid(row=1,column=0,sticky="w")
        ttk.Entry(form,textvariable=self.dest).grid(row=1,column=1,sticky="ew",pady=4)
        ttk.Button(form,text="选择目录",command=self.choose_dir).grid(row=1,column=2,padx=(10,0),sticky="ew")
        ttk.Label(form,text="文件名",style="Card.TLabel").grid(row=2,column=0,sticky="w")
        ttk.Entry(form,textvariable=self.name).grid(row=2,column=1,sticky="ew",pady=4)
        ttk.Label(form,text="留空则自动识别",style="Card.TLabel",foreground=MUTED).grid(row=2,column=2,padx=10)
        row=ttk.Frame(form,style="Card.TFrame"); row.grid(row=3,column=0,columnspan=3,sticky="ew",pady=(8,0))
        ttk.Label(row,text="单任务连接数",style="Card.TLabel").pack(side="left")
        ttk.Combobox(row,textvariable=self.threads,values=["1","2","4","8","16"],state="readonly",width=5).pack(side="left",padx=9)
        ttk.Label(row,text="自动重试 · 断点续传",style="Card.TLabel",foreground=MUTED).pack(side="left",padx=6)
        ttk.Button(row,text="＋ 开始下载",style="Primary.TButton",command=self.add).pack(side="right")
        actions=ttk.Frame(outer); actions.pack(fill="x",pady=(16,8))
        ttk.Label(actions,text="下载任务",font=("TkDefaultFont",15,"bold")).pack(side="left")
        for label,cmd in [("打开目录",self.open_dir),("移除记录",self.remove),("继续",self.resume),("暂停",self.pause)]:
            ttk.Button(actions,text=label,command=cmd).pack(side="right",padx=2)
        table=ttk.Frame(outer); table.pack(fill="both",expand=True)
        cols=("name","status","progress","size","speed","eta","conn")
        self.tree=ttk.Treeview(table,columns=cols,show="headings",selectmode="browse")
        for c,label,w in zip(cols,["文件","状态","进度","已下载 / 总大小","速度","剩余时间","连接"],[240,85,85,170,100,90,55]):
            self.tree.heading(c,text=label); self.tree.column(c,width=w,minwidth=45,stretch=c in ("name","size"),anchor="w")
        bar=ttk.Scrollbar(table,orient="vertical",command=self.tree.yview); self.tree.configure(yscrollcommand=bar.set)
        self.tree.pack(side="left",fill="both",expand=True); bar.pack(side="right",fill="y")
        self.tree.bind("<<TreeviewSelect>>",lambda e:self.details())
        self.tree.bind("<Double-1>",lambda e:self.open_dir())
        detail=ttk.Frame(outer,style="Card.TFrame",padding=12); detail.pack(fill="x",pady=(10,0))
        ttk.Label(detail,textvariable=self.selected_info,style="Card.TLabel",wraplength=920).pack(anchor="w")
        self.pb=ttk.Progressbar(detail,mode="determinate",maximum=100); self.pb.pack(fill="x",pady=(7,0))
        ttk.Label(outer,textvariable=self.status_text,style="Muted.TLabel").pack(anchor="w",pady=(9,0))
    def paste(self):
        try: self.url.set(self.root.clipboard_get().strip())
        except tk.TclError: pass
    def choose_dir(self):
        p=filedialog.askdirectory(initialdir=self.dest.get() if Path(self.dest.get()).is_dir() else str(Path.home()))
        if p: self.dest.set(p); self.persist()
    def persist(self):
        try: save_state(self.statefile,{"tasks":self.tasks,"directory":self.dest.get(),"threads":int(self.threads.get()),"engine":self.custom})
        except Exception as e: self.status_text.set("保存记录失败："+str(e))
    def start_engine(self):
        executable=find_engine(self.custom)
        if not executable:
            self.engine_label.set("未找到 aria2 内核")
            self.status_text.set("安装包内核缺失，请重新安装软件" if getattr(sys,"frozen",False) else "开发模式：请选择 aria2c / aria2c.exe")
            return
        try: self.engine=Engine(executable,self.store); self.engine_label.set("内核启动中"); self.start_deadline=time.monotonic()+8; self.check_ready()
        except Exception as e: self.engine_label.set("内核启动失败"); self.status_text.set(str(e))
    def check_ready(self):
        try:
            if self.engine and self.engine.ready():
                self.engine_version=self.engine.call("getVersion").get("version","未知"); self.engine_ready=True; self.engine_label.set("● aria2 "+self.engine_version); self.status_text.set("准备就绪 · 最多同时下载 3 个任务"); return
            if time.monotonic()<self.start_deadline: self.root.after(200,self.check_ready); return
            raise RuntimeError("内核连接超时")
        except Exception as e:
            self.engine_label.set("内核不可用"); self.status_text.set(str(e))
    def check_update(self):
        if self.checking_update: return
        if not self.engine_version:
            messagebox.showinfo("检查内核更新","请先等待内核启动。"); return
        self.checking_update=True
        self.status_text.set("正在查询 aria2 官方稳定版本…")
        def worker():
            try: self.update_queue.put((True,latest_release()))
            except Exception as e: self.update_queue.put((False,str(e)))
        threading.Thread(target=worker,daemon=True).start()
        self.root.after(200,self.update_result)
    def update_result(self):
        try: success,result=self.update_queue.get_nowait()
        except queue.Empty:
            self.root.after(200,self.update_result); return
        self.checking_update=False
        if not success:
            self.status_text.set("内核更新检查失败")
            messagebox.showwarning("检查更新失败","无法查询官方版本，请检查网络后重试。\n"+result); return
        old=self.engine_version
        if needs_update(old,result):
            self.status_text.set(f"发现 aria2 {result} 可更新")
            if messagebox.askyesno("发现新版本",f"当前内核：{old}\n官方最新：{result}\n\n请使用包含新版内核的 FetchFlow 安装包更新。是否打开官方发布页面查看详情？"):
                webbrowser.open(RELEASES)
        else:
            self.status_text.set(f"aria2 {old} · 无可用稳定版更新")
            messagebox.showinfo("内核版本",f"当前内核：{old}\n官方最新：{result}\n无需更新。")
    def select_engine(self):
        if any(t.get("status") in ("active","waiting","paused","starting") and t.get("gid") for t in self.tasks):
            messagebox.showinfo("内核设置","请先完成任务，或退出应用后重新设置内核。"); return
        path=filedialog.askopenfilename(title="选择 aria2c 或 aria2c.exe")
        if not path: return
        if not find_engine(path): messagebox.showerror("无效内核","所选文件不可执行"); return
        self.custom=path; self.persist()
        if self.engine: self.engine.close()
        self.engine_ready=False; self.start_engine()
    def add(self):
        try:
            url=validate_url(self.url.get().strip())
            folder=Path(self.dest.get()).expanduser().resolve()
            if not folder.is_dir(): raise ValueError("请选择存在的保存目录")
            name=self.name.get().strip() or filename(url); validate_name(name)
            threads=int(self.threads.get())
            if threads not in (1,2,4,8,16): raise ValueError("连接数无效")
            target=folder/name
            if any(os.path.normcase(str(Path(t["directory"])/t["name"]))==os.path.normcase(str(target)) for t in self.tasks):
                raise ValueError("同名任务已存在，请选择原任务继续，或修改文件名")
            if target.exists() and not Path(str(target)+".aria2").exists():
                raise ValueError("目标文件已存在。为防止覆盖，请修改文件名")
            if target.exists() or Path(str(target)+".aria2").exists():
                if not messagebox.askyesno("断点续传","检测到已有部分文件。请确认它来自同一个下载链接，是否继续？"): return
            if not self.engine_ready: raise ValueError("aria2 内核未连接，请先配置内核")
            t=dict(id=uuid.uuid4().hex,url=url,directory=str(folder),name=name,threads=threads,status="starting",gid=None,total=0,done=0,speed=0,conn=0,error="")
            self.tasks.append(t); self.launch(t); self.url.set(""); self.name.set(""); self.persist(); self.refresh(); self.tree.selection_set(t["id"])
        except Exception as e: messagebox.showerror("无法添加",str(e))
    def launch(self,t):
        target=Path(t["directory"])/t["name"]
        if not Path(t["directory"]).is_dir(): t.update(status="error",error="保存目录不存在"); return
        if target.exists() and not Path(str(target)+".aria2").exists():
            t.update(status="error",error="目标文件存在但无 aria2 控制文件，为避免覆盖已停止"); return
        try:
            t["gid"]=self.engine.add(t); t.update(status="waiting",speed=0,conn=0,error="")
        except Exception as e: t.update(status="error",error=str(e),gid=None)
    def selected(self):
        sel=self.tree.selection()
        return next((t for t in self.tasks if sel and t["id"]==sel[0]),None)
    def pause(self):
        t=self.selected()
        if not t or t["status"] not in ("active","waiting"): return
        try: self.engine.call("pause",t["gid"]); t.update(status="paused",speed=0,conn=0); self.persist(); self.refresh()
        except Exception as e: messagebox.showerror("暂停失败",str(e))
    def resume(self):
        t=self.selected()
        if not t or t["status"]=="complete": return
        if not self.engine_ready: messagebox.showerror("内核不可用","请先启动 aria2 内核"); return
        try:
            if t["status"]=="paused" and t.get("gid"):
                self.engine.call("unpause",t["gid"]); t["status"]="waiting"
            elif t["status"] in ("error","stopped","removed","paused"):
                if t.get("gid"):
                    try: self.engine.call("removeDownloadResult",t["gid"])
                    except Exception: pass
                t["gid"]=None; self.launch(t)
            self.persist(); self.refresh()
        except Exception as e: messagebox.showerror("继续失败",str(e))
    def remove(self):
        t=self.selected()
        if not t: return
        if t.get("gid") and t["status"] in ("active","waiting","paused","starting"):
            messagebox.showinfo("移除任务","当前任务仍由 aria2 管理。请先完成任务，或关闭程序后重新打开，再移除记录。"); return
        if not messagebox.askyesno("移除任务","仅移除任务记录，不删除下载文件。确认？"): return
        try:
            if t.get("gid") and self.engine_ready:
                try: self.engine.call("removeDownloadResult",t["gid"])
                except Exception: pass
            self.tasks.remove(t); self.tree.delete(t["id"]); self.persist(); self.refresh()
        except Exception as e: messagebox.showerror("移除失败",str(e))
    def open_dir(self):
        t=self.selected(); p=Path(t["directory"] if t else self.dest.get())
        try:
            if sys.platform=="win32": os.startfile(str(p))
            else: subprocess.Popen(["open" if sys.platform=="darwin" else "xdg-open",str(p)])
        except Exception as e: messagebox.showerror("打开失败",str(e))
    def poll(self):
        if self.engine_ready:
            changed=False; failures=0
            for t in self.tasks:
                if not t.get("gid") or t["status"] in ("complete","error","removed"): continue
                try:
                    s=self.engine.status(t["gid"])
                    t.update(status=s["status"],total=int(s.get("totalLength",0)),done=int(s.get("completedLength",0)),speed=int(s.get("downloadSpeed",0)),conn=int(s.get("connections",0)),error=s.get("errorMessage",""))
                    changed=True
                except Exception: failures+=1
            self.poll_errors=self.poll_errors+1 if failures else 0
            if self.engine.proc.poll() is not None or self.poll_errors>=5:
                self.engine_ready=False; self.engine_label.set("内核已断开")
                for t in self.tasks:
                    if t["status"] in ("active","waiting","paused","starting"): t.update(status="stopped",gid=None,speed=0,conn=0)
                self.status_text.set("内核已断开，请重启程序后继续任务"); changed=True
            if changed: self.persist()
        self.refresh(); self.root.after(1000,self.poll)
    def refresh(self):
        for t in self.tasks:
            total=t.get("total",0); done=t.get("done",0); speed=t.get("speed",0); status=t["status"]
            pct=100 if status=="complete" else min(100,done*100/total) if total else 0
            vals=(t["name"],LABELS.get(status,status),f"{pct:.1f}%",human(done)+" / "+(human(total) if total else "—"),human(speed,True) if status=="active" else "—",eta((total-done)/speed if speed and total and status=="active" else None),str(t.get("conn",0)) if status=="active" else "—")
            if self.tree.exists(t["id"]): self.tree.item(t["id"],values=vals)
            else: self.tree.insert("","end",iid=t["id"],values=vals)
        self.details()
    def details(self):
        t=self.selected()
        if not t: self.selected_info.set("选择一条任务查看详细信息"); self.pb["value"]=0; return
        total=t.get("total",0); done=t.get("done",0)
        self.pb["value"]=100 if t["status"]=="complete" else min(100,done*100/total) if total else 0
        self.selected_info.set(str(Path(t["directory"])/t["name"])+(f"  ·  {t['error']}" if t.get("error") else ""))
    def close(self):
        self.persist()
        if self.engine: self.engine.close()
        for t in self.tasks:
            if t["status"] in ("active","waiting","starting"): t.update(status="stopped",speed=0,conn=0)
            t["gid"]=None
        self.persist(); self.root.destroy()

if __name__=="__main__":
    if len(sys.argv)>2 and sys.argv[1]=="--self-test":
        from selftest import run
        sys.exit(run(sys.argv[2]))
    root=tk.Tk(); App(root); root.mainloop()
