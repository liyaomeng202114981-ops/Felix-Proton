# Wine X11 窗口拖拽缩放的同步修复

更新于 2026-11-30。分类：Proton / Wine 底层修复。

状态：补丁已在 Valve Wine 提交 c53678ab 的源码快照上完整编译（make -j4 exit 0），并做了运行时 A/B。
同一个 Geany 窗口，旧 Wine 每轮拖拽有 28 段黑带，打补丁后降到 0–2 段。
补丁尚未装入 felix-proton-uu-test-0.1.0-test.1 运行器；桌面程序已验，游戏和 D3D 客户端未验。

## 一、现象

在 GNOME 50 / Wayland 会话（XWayland）里拖动 Wine 窗口边缘改尺寸，新暴露的区域会短暂全黑。
Geany 2.0（Windows 版，GTK3）是可重复的对照样本：同一份 12399 行文本，原生 Linux 版拖动完全干净，
Wine 版在窗口右侧和底部出现整条黑带，最长持续约 168 毫秒。

用户最初报告的是网易发烧游戏启动器，但该启动器把 WM_NORMAL_HINTS 锁成固定尺寸，无法拖动，
随后改用 SumatraPDF、Geany 等可缩放窗口做定量对照。

## 二、根因

winex11.drv 没有实现 EWMH 的 _NET_WM_SYNC_REQUEST。证据：

- xprop 对比：Wine 窗口的 WM_PROTOCOLS 只有 WM_DELETE_WINDOW、_NET_WM_PING、WM_TAKE_FOCUS；
  原生 GTK 窗口多一个 _NET_WM_SYNC_REQUEST。
- strings 与 nm：winex11.so 没有该原子，也没有 XSyncCounter 系列符号。
- mutter 在 XConfigureWindow 之后立即合成新尺寸，不会等客户端重绘。
- Wine 顶层窗口默认 background=None，新区域的像素在 Wine 绘制前是未定义的，合成器把它显示为黑色。

所以这不是应用画得慢，而是合成器与客户端之间缺少“画完再显示”的握手。
应用重排越慢，黑带越长；GDI 小工具能在两三毫秒内补画，所以以前看不出问题。

白闪是另一件事：SumatraPDF 每次 WM_SIZE 都先把页面刷白再重排，真人快速拖拽时白底会露出。
对照实验里，原生 X11 基线同样有 16.9% 的整片变白帧，换 Wayland 驱动是 15.2%，所以白闪归应用自身，
本补丁不处理。

## 三、试错过程

### 3.1 background_pixel 兜底

第一版守护 wine_bgfixd.py 扫描 Wine 窗口，读左右边缘颜色并设置 X 窗口的 background_pixel。
X 服务器在 resize 瞬间就用该颜色填新区域，黑带确实消失：Geany 从 334/464 个黑样本降到 0，
SumatraPDF 从 35 个样本、64 毫秒降到 0。

代价：Wine 清窗口时会把整个客户区刷成背景色，真人快速拖拽时出现整窗白闪。
另外取色是猜的，边框与内容色差大时会闪近似色而不是黑；32 位 ARGB 透明窗口会被填成不透明色。
这个方案保留为不编译 Wine 时的运行时兜底，不是根治。

### 3.2 edgefill 自绘新条

第二版 wine_edgefill2.py 不动 background，只在 ConfigureNotify 变大时自己填新露出的竖条/横条，
再发 Expose 让 Wine 重绘。黑带从 16.3% 降到 10.2%，但填充要等 ConfigureNotify 往返，
偶尔被 mutter 抢先一帧；而且每个事件都要 Python 往返，CPU 和延迟都不理想。

### 3.3 换 winewayland 驱动

Wayland 的 buffer 提交语义天然不会显示未提交内容，黑带确实更少。
但实测白闪仍有 15.2%，桌面窗口失去宿主标题栏和 WM 交互缩放，自动化测量也更困难。
这不是可接受的默认路径。

### 3.4 同步协议 v1：update rect 为空就 ack

第一版补丁在收到 _NET_WM_SYNC_REQUEST 后，等 GetUpdateRect 为空就回写计数器。
结果 Geany 仍有 19/27/41 个黑样本。调试日志显示 mutter 的顺序是先改 X 窗口尺寸，再发 sync ClientMessage；
此时 Wine 还没处理 ConfigureNotify，update rect 是空的，立刻 ack 等于允许合成器显示旧内容。

### 3.5 v2/v3：加尺寸闸门与等待重绘

v2 在 ack 前比较窗口尺寸与请求时记录的尺寸，并加 100 毫秒兜底。黑样本归零，但拖拽明显发涩。
把兜底从 100 毫秒降到 30、20、8 毫秒，几何变化次数从 10 次升到 19、22 次，仍远低于旧 Wine 的 53 次。
原因：ack 条件要求应用已经重绘完，Geany 一次重排要 50–168 毫秒，整个拖拽被串行化。

### 3.6 v4：用服务器端几何，立刻 ack

把 ack 时机改成：收到 sync 消息就查 XGetGeometry，与上次 ack 时的 X 几何比较。
尺寸相同就继续等 ConfigureNotify；变大就先填新条，再 XSyncSetCounter 并立即 ack。
不能用 Win32 客户区 rect 与服务端几何比，两者差边框，实测 780x560 对 772x582，永远不相等，会退化成超时。

效果：3 次 200x150 拖拽，Geany 尺寸变化 39 次、中位间隔 17.2 毫秒，与旧 Wine 的 40 次、16.9 毫秒基本一致；
右边缘黑样本 13 个、15 毫秒、最长 9 毫秒，旧 Wine 是 182 个、330 毫秒、最长 167 毫秒。

### 3.7 v5：修 XGetImage 闪退

v4 在频繁拖拽时会以 BadMatch (X_GetImage) 直接 abort 进程。
原因是 fill_sync_gap 对正在 resize 或已 unmapped 的窗口取色，Xlib 默认错误处理器会终止进程。
修法：取色和填充都包在临时的 XSetErrorHandler 里，XSync 冲掉异步错误后恢复；
取色失败时退回上一次成功的颜色（last_sync_pixel），不再跳过填充。
注意 XSetErrorHandler 是进程级全局，填充的微秒级窗口会吞掉其他线程的 X 错误；上游化应改成连接级捕获。

修完后连续 10 次 250x200 大幅拖拽、最大化/还原、最小化/还原，进程存活，日志 0 条 X Error；
21873 个采样里右边缘黑 38 个、最长 17 毫秒。

### 3.8 0002：桌面优先默认

WE-Proton 在 Mutter 上对所有窗口请求 0 装饰，动机是规避 Mutter 的 reparent/焦点竞态
（Valve 提交 0bda581，GE issue #767）。代价是桌面程序没有标题栏、WM 无法交互缩放、WM_CLASS 变成 steam_proton。
Felix-Proton 的定位是桌面窗口体验、不包含游戏，所以这个策略不应作为默认。

0002 把 use_desktop_compat() 改为默认 TRUE；WINE_DESKTOP_COMPAT=0 显式关闭；
SteamAppId/SteamGameId 非 0 时仍返回 FALSE，Steam 启动的游戏保持原路径。
不设任何环境变量启动 Geany：WM_CLASS geany.exe、_MOTIF_WM_HINTS 0x7a、有 mutter frame、
WM_PROTOCOLS 含 _NET_WM_SYNC_REQUEST；6 次 220x160 边框拖拽，22066 个采样，右边缘黑 50 个、最长 8 毫秒。

0002 依赖构建树里已有的 use_desktop_compat()；该函数不在当前 patches/wine 的 36 个补丁中，所以 0002 只作为源码补丁保留，没有 0072 构建补丁。


## 四、实现

补丁 0071（对应工作区的 0001-net-wm-sync-request.patch）：

- dlls/winex11.drv/x11drv.h：在 typedef int Status; 之后 include X11/extensions/sync.h；
  原子枚举增加 _NET_WM_SYNC_REQUEST 与 _NET_WM_SYNC_REQUEST_COUNTER；
  struct x11drv_win_data 增加 sync_counter、sync_value、sync_time、sync_pending、sync_xw/sync_xh；
  声明 add_sync_window、ack_sync_windows、sync_request_now。
- dlls/winex11.drv/x11drv_main.c：原子名字表增加两项。
- dlls/winex11.drv/window.c：have_sync_extension() 按 Display 缓存 XSyncQueryExtension；
  set_initial_wm_hints() 增加协议项、XSyncCreateCounter、写 counter 属性，并用 XGetGeometry 初始化 sync_xw/sync_xh；
  销毁窗口时 XSyncDestroyCounter；新增 fill_sync_gap、sync_edge_pixel、sync_try_ack、sync_request_now、
  add_sync_window、ack_sync_windows（30 毫秒兜底）。
- dlls/winex11.drv/event.c：handle_wm_protocols 处理同步请求（value = l[2] | l[3] << 32），立即调 sync_request_now；
  X11DRV_ProcessEvents 末尾调 ack_sync_windows()。

0002（对应 0002-desktop-compat-default.patch，源码补丁，未自动加入 patches/wine）：只改 window.c 的 use_desktop_compat()，默认开启桌面兼容；它依赖构建树里已有的 use_desktop_compat()，而当前 patches/wine 不包含该函数。

仓库放置：

- 工作区、证据与工具：we/felix-proton/src/wine-x11-sync/
- 构建用补丁：patches/wine/0071-...（git format-patch 格式；diff 与工作区 0001 相同）。0002 作为源码补丁保留在工作区，未加入 patches/wine。
- 详细报告：we/felix-proton/src/wine-x11-sync/WINE-RESIZE-REPORT.md
- 本文：we/felix-proton/docs/WINE_X11_SYNC_RESIZE.md

## 五、数据

同一台机器，GNOME 50 / Wayland / XWayland，NVIDIA RTX 4060。

| 场景 | 旧 Wine | 0001+0002 |
| --- | --- | --- |
| Geany 8 次拖拽，黑样本 | 334 / 464 | 0 / 0 |
| Geany 6 次 220x160，Valve 构建，黑带帧 | 260 / 274 | 15 / 1 |
| Geany 右边缘最长黑带 | 184 毫秒 | 1–9 毫秒 |
| SumatraPDF 8 次拖拽，黑样本 | 35（64 毫秒） | 0 |
| 拖拽时几何变化次数 | 53 | 22（v3）→ 39（v4） |

口径：edge_watch.py 以约 1000–1400 Hz 读取窗口右侧/底部 24 像素条，条内超过 50% 像素为黑（灰度 <20）记一个黑样本；
band_stat.py 只统计同一 (w,h) 连续至少 8 个采样的稳定段，排除“读几何后窗口又变了”的假样本。

## 六、构建与验证

无 root 时可以把依赖解到用户目录再编译，完整步骤见工作区 README 和 WINE-RESIZE-REPORT.md。
关键点：

- 源码：Valve Wine c53678ab22a85f0fad3588dd34f0452a463bd015（本仓库 wine 子模块固定的提交）。
- 补丁顺序：0071 自动应用；0002 需要基线源码已有 use_desktop_compat()，当前不自动加入构建。
- 构建：out-of-tree，configure 时用 --enable-archs=x86_64，指向自备的 mingw 与 sysroot。
- 增量：make -C dlls/winex11.drv -j4，把 winex11.so 复制到构建目录的 lib/wine/x86_64-unix/。
- 让改动生效：WINEPREFIX=... wineserver -k，再启动程序。

验证协议是否生效：

    xprop -id <窗口 id> WM_PROTOCOLS

应看到 _NET_WM_SYNC_REQUEST。再用 tools/multi_drag.py 和 tools/edge_watch.py 做拖拽采样。

## 七、部署与回退

部署：把 0071 放进 patches/wine/，按仓库正常流程构建运行器。0002 只在源码树已有 use_desktop_compat() 时手动叠加，不随构建自动应用。
只换 Wine 时，用新构建的 wine 启动同一前缀即可，前缀本身不需要重建。

回退：

- 临时关掉桌面兼容默认：WINE_DESKTOP_COMPAT=0，Steam 游戏路径也会回到无装饰。
- 回退补丁：从 patches/wine/ 删除 0071，重新构建；0002 若手动应用过也要一并恢复。或改用未打补丁的 /opt/wine-stable。
- 不编译 Wine 的运行时兜底：wine-bgfix.service（background_pixel），能消黑带但会引入整窗白闪。

## 八、限制

- 只实现 X11 驱动；winewayland 走 buffer 提交语义，不需要这个补丁。
- 只验证 x86_64；32 位前缀和 WoW64 未测。
- 残留竞态：每轮拖拽仍有 0–2 段、1–8 帧的黑带，属于服务端合成与客户端 ack 的边界。
- 白闪是应用自身重排，与本补丁无关；要彻底消除需要应用侧双缓冲或延迟呈现。
- 非 Steam 启动的游戏也会得到宿主装饰；这是桌面优先的取舍，必要时用 WINE_DESKTOP_COMPAT=0。
- 尚未装入 felix-proton-uu-test-0.1.0-test.1 运行器，也未做真实游戏/D3D 客户端验证。

## 九、参考

- EWMH _NET_WM_SYNC_REQUEST：https://specifications.freedesktop.org/wm-spec/latest/ar01s04.html
- Valve Wine 0bda581：winex11.drv: Workaround mutter issue #649 with windows losing focus
- GE-Proton issue #767：Mutter 无装饰策略的背景
