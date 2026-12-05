# FetchFlow 1.3.1 — 原生安装包构建项目

目标：打开 DMG 或 EXE 即可使用。最终产物集成 Python 解释器、Tk/Tcl GUI、aria2 下载内核、TLS 证书和内核对应源码。终端用户无需安装 Python、Homebrew 或 aria2。

## 产物（构建成功后）
- FetchFlow-1.3.1-macOS-arm64.dmg：Apple Silicon Mac（M 系列）
- FetchFlow-1.3.1-macOS-x86_64.dmg：Intel Mac
- FetchFlow-1.3.1-Windows-x64.exe：Windows 64 位便携式独立应用（无需安装程序或管理员权限）

从 GitHub Releases 下载对应操作系统的已构建发行文件。

## 推荐：GitHub Actions 自动构建三种版本
1. 向 main 分支推送变更。
2. 在仓库 Actions 中查看 Build standalone DMG and EXE（也支持手动运行）。
3. 等三种系统任务通过，在运行详情底部 Artifacts 下载。每个 ZIP 内含原生文件及真实内核自测 JSON。成功构建的原生文件亦会发布到 Releases。
4. 使用私有仓库时请确认账户有足够 Actions 配额；macOS runner 可能计费。

## 本地构建（仅构建者安装工具；使用者不需要）
### Mac
在目标架构 Mac 上准备 Python 3（python.org 安装包）及 Homebrew，然后运行：
```bash
chmod +x build_mac.command
./build_mac.command
```
脚本获取固定版本的官方 aria2 对应源码、安装 Homebrew aria2 构建材料、检查版本、打包运行时及依赖、执行实际本地 HTTP 下载 SHA256 校验、检查签名和 aria2 动态库依赖、生成并校验 DMG。

### Windows x64
准备 x64 Python 3，双击 build_windows.bat。脚本自动下载 SHA256 验证的官方 aria2 Windows ZIP，集成其 EXE/DLL 和 Python/Tk，运行实际本地 HTTP 下载 SHA256 校验，生成独立 EXE。

产物均位于 release/。

## 内核版本检查
- 默认内核基准：aria2 1.37.0。
- 界面右上角通过本机 RPC 获取真正运行的 aria2 版本。
- 点击「检查内核更新」，通过 HTTPS 请求 aria2 官方 GitHub releases/latest API。
- 只检查稳定版，按数字版本号比较，显示当前/最新版本、是否有更新。网络失败不会影响现有下载。
- 检查为只读操作，不自动下载或替换可执行文件。发现更新时，使用重新构建并验证的新 DMG/EXE；这样不会破坏 macOS 应用签名或混用不同架构内核。
- 新版本打包需要更新 build/prepare.py 中的版本、对应官方发布资产名称及经过核验的 SHA256，适配 Mac 构建来源后重新执行工作流。

## 下载功能

V1.2.0 改用 macOS 风格的圆角卡片、系统浅色/深色模式、自带侧边栏与任务筛选；每个任务直接提供暂停/继续按钮。

断点恢复：软件保存用户暂停/运行意图，启动后自动恢复之前运行的任务，手动暂停的任务保持暂停；网络超时、DNS 失败等暂时性错误自动退避重试。保留部分文件及 .aria2 控制记录，若源站不支持 Range 或文件已变化则不能保证断点续传。
粘贴 URL → 选择目录 → 开始下载。默认 16 连接，支持 1/2/4/8/16、3 任务并发、暂停、断点续传、自动重试、下载速度和历史记录。分片效率由服务端与真实网络决定。

内核使用本地随机端口与认证密钥。保留任务文件与 .aria2 控制文件，重启软件可恢复任务。任务与日志仅存本机。

## 签名与测试
- Mac 构建使用 PyInstaller 默认 ad-hoc 签名；未配置 Apple Developer ID 与 notarization。
- Windows EXE 未配置 Authenticode 签名。系统可能显示未认可发行者；正式发布应使用自己的签名证书。
- 不关闭系统安全保护，也不自动修改安全策略。
- 构建前运行单元测试，构建后通过真实 HTTP 暂停、继续、重启、短暂中断及 SHA256 校验和图形界面控件检查。
- 内核对应源码（官方 tar.xz）与原发布包许可材料将随构建产物分发。第三方材料版权属于各权利人。

## V1.3.0 防卡顿与运行日志

- 下载引擎 RPC、任务状态控制、断点写入、内核启动/重启/退出全部由独立后台线程顺序执行，UI 仅接收独立快照。
- 批量任务轮询有上限、界面差量更新、后台磁盘写入节流；点击暂停/继续后显示操作等待，防止重复操作。
- 侧边栏「运行日志」可切换应用日志、aria2 内核、内核启动输出、上次内核日志与卡顿诊断；自动刷新、复制、导出最近日志及打开目录。
- macOS: `~/Library/Application Support/FetchFlow/logs/`
- Windows: `%LOCALAPPDATA%\FetchFlow\logs\`
- `app.log`：应用及任务状态、RPC 失败和异常；2 MB 轮换，保留 3 份备份。
- `aria2.log`：内核运行日志；启动时超过阈值保存上一份。
- `aria2-console.log`：aria2 进程标准输出和错误。
- `hang.log`：UI 心跳长时间延迟时记录线程调用栈（不代表每次延迟都是真正死锁）。
- 软件内预览和导出会隐藏 URL 查询参数；原始日志可能包含隐私信息，分享前检查。
- 构建额外运行后台线程隔离、日志与界面日志窗口自检。

## V1.3.1 移除任务与缓存

- 下载中或已暂停的任务可直接移除，无需退出或重启软件。
- 「仅移除记录」：停止该 GID，保留部分下载文件及 .aria2 断点记录。
- 「删除缓存并移除」：确认内核已停止后，只删除该任务对应的未完成文件与 .aria2 控制文件。其他下载文件和目录不受影响。
- 已完成文件一律保留；缺少可信断点且无法确认所有权的文件不删除。
- 删除失败保留任务记录和错误日志，可重试。构建原生自检覆盖真实暂停任务移除、保留部分文件与断点以及清理缓存。
