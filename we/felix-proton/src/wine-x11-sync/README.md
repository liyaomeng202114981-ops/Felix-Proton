# winex11 _NET_WM_SYNC_REQUEST 移植

当前状态：补丁已在 **Valve Wine 提交 c53678ab 的源码快照**上编译通过（完整 `make -j4` exit 0），
并已用该构建做了运行时 A/B：同一个 Geany 窗口，旧 Wine 有黑带、打补丁后基本清零（见“Valve 快照上的运行时 A/B”）。
另一个补丁 0002 把桌面兼容（宿主装饰、真实 WM_CLASS）改为默认，适配“桌面优先、不包含游戏”的产品定位；但它依赖构建树里已有的 `use_desktop_compat()`（该函数不在当前 `patches/wine` 中），所以只作为源码补丁保留，没有自动加入构建。
**但仍未装入 felix-proton-uu-test-0.1.0-test.1 运行器**；桌面程序已验，游戏/D3D 未验；不要读成“运行器已修复”。

| 文件 | 目的 | 实际证据与限制 |
| --- | --- | --- |
| 0001-net-wm-sync-request.patch | 在 winex11.drv 实现 EWMH `_NET_WM_SYNC_REQUEST`：创建并发布 `_NET_WM_SYNC_REQUEST_COUNTER`，收到 WM 的同步请求后等服务器端尺寸变更可见再回写计数器；确认前把新暴露的边缘条填成邻边颜色 | Valve c53678ab 快照上完整编译 exit 0，导出符号含 XSyncCreateCounter/XSyncSetCounter。在该构建上 Geany 黑带帧 260/274（旧 Wine）→ 15/1（补丁），协议已出现在 WM_PROTOCOLS。未装运行器。 |
| 0002-desktop-compat-default.patch | 把 `use_desktop_compat()` 改为默认开启：非 Steam 启动的桌面程序默认有宿主装饰、真实 WM_CLASS 与 WM 交互缩放；`SteamAppId`/`SteamGameId` 非 0 仍走游戏的无装饰路径。**源码补丁，未自动加入 patches/wine**，因为当前补丁集里没有 `use_desktop_compat()` 的定义 | 不设任何环境变量启动 Geany：WM_CLASS geany.exe、`_MOTIF_WM_HINTS` 0x7a、有 mutter frame、WM_PROTOCOLS 含 `_NET_WM_SYNC_REQUEST`；6 次 220x160 拖拽黑样本 50/22066、最长 8 ms。 |

## 解决的是什么

winex11.drv 之前不声明 `_NET_WM_SYNC_REQUEST`。mutter 收到改尺寸请求就立刻改 X 窗口并合成，
而 Wine 窗口默认 `background=None`，新暴露区域在 Wine 重绘前是未定义像素（黑）。程序重排越慢，
黑带越明显；白闪是应用自身“先刷白再重排”，与本协议无关，本补丁不处理。

补丁让合成器按 EWMH 协议等待 Wine 的计数器：Wine 在服务器端尺寸已变、且新边缘条已填色之后再 ack，
从而既不显示未定义像素，也不把交互拖拽串行化到应用重绘之后。

## 补丁内容（4 个文件，11 个 hunk）

- `dlls/winex11.drv/x11drv.h`：`typedef int Status;` 之后 include `<X11/extensions/sync.h>`；
  原子枚举加 `_NET_WM_SYNC_REQUEST` / `_NET_WM_SYNC_REQUEST_COUNTER`；
  `struct x11drv_win_data` 加 `sync_counter`、`sync_value`、`sync_time`、`sync_pending`、`sync_xw/sync_xh`；
  声明 `add_sync_window` / `ack_sync_windows` / `sync_request_now`。
- `dlls/winex11.drv/x11drv_main.c`：原子名字表加两项。
- `dlls/winex11.drv/window.c`：`have_sync_extension()` 按 Display 缓存 `XSyncQueryExtension`；
  `set_initial_wm_hints()` 增加协议项、`XSyncCreateCounter`、写 counter 属性并用 `XGetGeometry` 初始化
  `sync_xw/sync_xh`；销毁窗口时 `XSyncDestroyCounter`；新增 `fill_sync_gap` / `sync_edge_pixel` /
  `sync_try_ack` / `sync_request_now` / `add_sync_window` / `ack_sync_windows`（30 ms 兜底）。
- `dlls/winex11.drv/event.c`：`handle_wm_protocols` 处理同步请求（`l[2] | l[3] << 32`）并立即尝试 ack；
  `X11DRV_ProcessEvents` 末尾调用 `ack_sync_windows()`。

ack 判定是本补丁的关键：不能用 Win32 客户区 rect 与服务端几何直接比（两者差边框，实测 780x560 vs 772x582，
永远不相等，会退化成 30 ms 超时）；必须用 `XGetGeometry` 与上次 ack 时的 X 几何比。相同则继续等
`ConfigureNotify`，变大则先填条再 ack。填充和取色都包在会吞错误的 `XSetErrorHandler` 里，否则对
resize 中的窗口 `XGetImage` 会以 `BadMatch (X_GetImage)` 直接 abort 进程——这是移植前的真实崩溃原因。

## Valve 快照上的运行时 A/B（2026-11-30）

构建：`/tmp/fp/build`（源码 = 本机 we-proton-ge11-11-31 树，Wine c53678ab），`--enable-archs=x86_64`；
`wine --version` = `wine-11.0 (Staging)`；`winex11.so` 3483608 字节，md5 `b7f7d1636b2c27dd507eb6bb8d31ec05`。

对照：同一个 Geany 2.0（Windows 版，GTK3）、同一份 12399 行 big.txt、两个独立前缀：

- 旧：`WINEPREFIX=~/.wine-test-wl /opt/wine-stable/bin/wine`（winex11.so 无同步协议）
- 新：`WINEPREFIX=~/.wine-test /tmp/fp/build/wine`（本补丁）

协议证据（xprop）：旧 `WM_DELETE_WINDOW, _NET_WM_PING, WM_TAKE_FOCUS`；新多一个 `_NET_WM_SYNC_REQUEST`。

方法：uinput 绝对坐标虚拟鼠标做 6 次边框拖拽（每次 ±220x160，交替放大/缩小），同时用
`tools/edge_watch.py` 以 ~1000–1200 Hz 读窗口最右/最下 24 px 条，统计“条内超过 50% 像素为黑（<20）”的采样。
旧窗口在客户区外 +3 px 处能抓到缩放边框（服务端装饰）。这批数据采集时新窗口尚未启用 0002，落到 Proton 的
无装饰路径，必须在客户区内 −2 px 抓（GTK CSD）；0002 之后新窗口默认也有服务端边框，抓取点与旧窗口一致。

| 臂 | 稳定尺寸段采样 | 黑带帧 | 连续段 | 最长连续 |
| --- | --- | --- | --- | --- |
| 旧 Wine | 25414 | 260 | 28 | 18 |
| 旧 Wine（复测） | 24131 | 274 | 28 | 22 |
| Felix 构建 + 补丁 | 25912 | 15 | 2 | 8 |
| Felix 构建 + 补丁（复测） | 24921 | 1 | 1 | 1 |

口径：只统计同一 (w,h) 连续 ≥8 个采样的稳定段，排除“读几何后窗口又变了”的假样本；~1100 Hz 下 1 帧≈0.9 ms。
用 `tools/agg2.py` 的绝对阈值（>50% 条）另算一次：旧 280 样本 / 414 ms / 最长 184 ms，新 24 样本 / 20 ms / 最长 9 ms，量级一致。

结论与限制：协议在 Valve 快照构建上确实生效，黑带从每轮 28 段降到 0–2 段；两次跑有差异，说明残留是竞态边界
（1–8 帧，约 1–7 ms），不是稳定复现。白闪仍归应用重排，与本补丁无关。未做：装入 0.1.0-test.1 运行器、
真实游戏 / D3D 客户端、32 位前缀。

## 桌面优先默认（0002-desktop-compat-default.patch）

Proton/we-proton 在 Mutter 上默认请求 0 装饰，动机是规避 Mutter 的 reparent/焦点竞态
（Valve commit 0bda581，GE issue #767），代价是桌面程序没有标题栏、WM 无法交互缩放、WM_CLASS 变成 steam_proton。
Felix-Proton 定位是桌面窗口体验、不包含游戏，所以这个策略不应作为默认。

0002 只改 `dlls/winex11.drv/window.c` 的 `use_desktop_compat()`：默认返回 TRUE；显式 `WINE_DESKTOP_COMPAT=0` 关闭；
`SteamAppId` / `SteamGameId` 非 0 时仍返回 FALSE，Steam 启动的游戏保持原来的无装饰 / `steam_app_<id>` 路径。
仓库里 `src/native-ux/desktop_profile.py` 的 `WINE_DESKTOP_COMPAT=1` 继续兼容，效果等同显式开启。

验证（2026-11-30，同一 `/tmp/fp/build`，**不设任何环境变量**启动 Geany 2.0）：
frame 0x1406e92，client 0x7e00009，客户区 880x683 +25+62（标题栏 62 px、左右边框 25 px），
WM_CLASS `geany.exe`，`_MOTIF_WM_HINTS` 0x7a，WM_PROTOCOLS 含 `_NET_WM_SYNC_REQUEST`；
6 次 220x160 边框拖拽，22066 个采样，右边缘黑 50 样本 / 37 ms / 最长 8 ms，几何每次都变。
0002 重建后的 `winex11.so` 3483696 字节，md5 `2743a41eb32b60666cf378774660e490`。

非 Steam 启动的游戏也会得到宿主装饰；这是桌面优先的取舍。需要旧的游戏路径时设 `WINE_DESKTOP_COMPAT=0`。

**为什么 0002 没有对应的 0072 构建补丁**：`use_desktop_compat()` 是构建树里已有的桌面兼容层函数，但当前仓库 `patches/wine` 的 36 个补丁都不包含它的定义；把 0002 改写成 0072 会让缺少该函数的干净构建在 protonprep 阶段报 “patch does not apply”。因此只在源码补丁目录保留 0002，等该基础函数进入补丁集后再升级为构建补丁。

## 仓库放置（Felix-Proton）

- 工作区、证据与工具：we/felix-proton/src/wine-x11-sync/
- 构建用补丁：patches/wine/0071-winex11-Implement-EWMH-_NET_WM_SYNC_REQUEST.patch（git format-patch 头，diff 与本目录 0001 相同；应用后的四个源文件 sha256 与已测试构建一致）。
- 0002 只作为源码补丁保留在 `src/wine-x11-sync/`，没有 0072；原因见上一节。
- 顶层说明：we/felix-proton/docs/WINE_X11_SYNC_RESIZE.md

## 与上游 wine-11.0 版的差异（移植适配点）

1. **`set_initial_wm_hints` 签名不同**。Valve 快照里它的两个调用点（`create_whole_window` 与
   `create_desktop_win_data`）需要拿到 `data` 才能存 counter，因此本补丁把它改成
   `set_initial_wm_hints( struct x11drv_win_data *data )`，两个调用点同步改为 `set_initial_wm_hints( data )`。
   上游 11.0 版是直接把 display/window 传进去、counter 存在别处。这是 x11drv.h 冲突的主要来源。
2. **结构体字段布局不同**。Valve 版 `struct x11drv_win_data` 已有 Proton 自己的字段（`state_locks` 等），
   没有上游的 `generation`；新字段只能追加在 `state_locks` 之后，不能照抄上游 hunk 的行号。
3. **原子表位置相同但上下文不同**：两项都插在 `_NET_WM_STATE_SKIP_TASKBAR` 与 `_NET_WM_USER_TIME` 之间，
   两处（枚举与字符串表）必须成对，否则属性名是 NULL。
4. **去掉了上游版里的调试与 Win32 rect 依赖**：没有 `WINE_SYNC_DEBUG` 的 getenv/fprintf，也不再调用
   `NtUserGetWindowRect`/`NtUserGetUpdateRect`，因此不需要额外的 dpi 参数，补丁更小。

## 证据

- 编译：`/tmp/fp/build`（out-of-tree，configure exit 0），`make -C dlls/winex11.drv -j4` exit 0；
  产物 3483608 字节；`nm -D -u` 含 `XSyncCreateCounter`、`XSyncSetCounter`、`XSyncIntsToValue`、
  `XSyncQueryExtension`；`strings` 命中 4 处 `_NET_WM_SYNC_REQUEST`。
- 补丁可干净应用：对 4 个原始文件 `patch -p1 --dry-run` 全通过（APPLY_RC 0）。
- 运行时（上游 wine-11.0 + 同源 v5 补丁，独立前缀，uinput 绝对鼠标真人级拖拽 + ~1000 Hz X 探针读右/下 24 px 条）：
  旧 Wine 右边缘黑样本 308 / 298 ms（最长 168 ms）；新 Wine 3 / 4 ms（最长 4 ms）。
  SumatraPDF：基线 35 样本 / 64 ms → 0；Geany 334 / 464 样本 → 0。
  连续 10 次 250x200 拖拽 + 最大化/还原 + 最小化/还原，无 X Error、无崩溃。
  用户实测反馈：“不闪退 手感很好 没有黑条彩条”（针对上游构建）。
- 白闪对照：X11 基线 16.9% 帧、edgefill 14.9%、background_pixel 16.5%、winewayland 15.2%、
  键盘小步缩放 0% —— 白闪由应用重排产生，换驱动或本补丁都不改变它。

## 开关和范围

- 同步补丁没有运行时开关：驱动内生效，只对声明该协议的合成器有效（mutter 已实现；KWin 同理）。
- 0002 的开关：`WINE_DESKTOP_COMPAT=0` 强制回到“Mutter 无装饰 + steam_proton 类名”；
  `SteamAppId` / `SteamGameId` 非 0 自动走游戏路径。非 Steam 启动的游戏也会得到宿主装饰，这是桌面优先的取舍。
- 仅 **X11 图形驱动**；Wayland 驱动不使用这套协议。仅 **x86_64**（本机构建目标）。
- 未上游化。补丁里的 `XSetErrorHandler` 是进程级全局，填充的微秒级窗口内会吞掉其它线程的 X 错误；
  上游化应改成连接级错误捕获。
- 30 ms 是兜底：大幅重排超过它时仍可能提前呈现一帧；把它调大更稳但更“黏”。

## 验收与回退

1. 在独立副本上先 `patch -p1 < 0001-net-wm-sync-request.patch`，编译 `dlls/winex11.drv`。只有源码树已经有 `use_desktop_compat()` 时，才再叠加 `0002-desktop-compat-default.patch`；否则 0002 会因找不到上下文而失败。
2. 只对独立前缀冷换 `lib/wine/x86_64-unix/winex11.so`（进程退出、模块不再映射后替换），
   再用同一个程序亲手拖边框 5~10 秒，观察黑带与跟手度；程序化 SetWindowPos 不能替代手动验收。
3. 回退：恢复原 `winex11.so`（或直接用未打补丁的运行器），前缀注册表不需要改。
4. 不热改安装中的 Proton 二进制；构建与安装分开。

完整的问题分析、四代方案对比、测量方法与 13 条踩坑见 [WINE-RESIZE-REPORT.md](WINE-RESIZE-REPORT.md)；
测量工具见 [tools/](tools/README.md)。源码基线、许可与哈希见 PROVENANCE.json 与 COPYING.LIB。
