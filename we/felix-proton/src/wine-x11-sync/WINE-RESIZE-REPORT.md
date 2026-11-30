# Wine 窗口拖动缩放：完整工作报告

> 项目：优化 Wine 程序在 Linux（GNOME/Wayland + NVIDIA）上的窗口缩放效果
> 机器：Ubuntu 26.04.1 / 内核 7.0.0-44-generic / GNOME Shell 50.1（Wayland 会话，Wine 走 XWayland）
> 显卡：NVIDIA RTX 4060，驱动 615.71.09（open 内核模块）；显示器 1920x1080 @ 239.76Hz，缩放 100%
> Wine：11.0（/opt/wine-stable），主前缀 ~/.wine，测试前缀 ~/.wine-test（X11）与 ~/.wine-test-wl（Wayland 驱动副本）
> 时间：2026-11-26 起草，2026-11-30 完成并验收

---

## 0. 一页速览

**问题**：鼠标拖窗口边缘改大小时，Wine 窗口先露出一块纯黑（16~300ms），随后又可能出现整窗白闪；后期自编译版还出现过拖动闪退。

**根因（三层）**：
1. Wine 的 X11 驱动 winex11.drv **从不声明 EWMH 的 _NET_WM_SYNC_REQUEST** 协议，GNOME 的 mutter 改完窗口尺寸立即合成，不等客户端重绘。
2. Wine 窗口的 X11 background 是 None，窗口变大时 X 服务器不填新区域，未定义像素按惯例显示为**黑色**。
3. 应用（Geany/SumatraPDF/CEF）重排要几十到上百毫秒，于是黑带能挂很久；而"等应用画完再确认"的兜底会把拖动串行化，表现为**黏**。

白闪另有原因：应用每次 WM_SIZE 先把内容刷白再重排，属于应用渲染延迟，**Wine 侧无法根治**（见第 6 节对照实验）。

**最终方案**：给 winex11.drv 实现 _NET_WM_SYNC_REQUEST（4 文件 / 12 hunk），并在回确认前用小代价把新露出的条带填成边缘色。

**最终战绩**（同一程序 Geany、同一套 uinput 自动拖拽、同一探针）：

| 指标 | 旧 Wine（原版） | 新 Wine（v5 补丁） |
|---|---|---|
| 3 次 200x150 拖拽的尺寸变化次数 | 40 | 39 |
| 相邻变化中位间隔 | 16.9 ms | 17.2 ms |
| 右边缘黑带总时长 | 330 ms（最长 167 ms） | 15 ms（最长 9 ms） |
| 10 次 250x200 大幅拖拽 + 最大化/最小化 | — | 0 闪退、0 X Error、约每次拖拽 1 帧黑 |

**用户验收原话**：「不闪退 手感很好 没有黑条彩条」。

---

## 1. 问题现象

用户最初的描述是「优化 wine 软件的窗口缩放效果」。逐轮确认后锁定为：**拖动窗口边框改大小时卡顿/黑屏/闪烁**。

具体表现：

1. **黑块/黑带**：窗口被拉大后，新露出的右侧或底部区域先显示纯黑，几十毫秒后才出现内容。快速拖动时非常明显。
2. **白闪**：黑块修好后，快速拖动时偶尔出现整页"刷白"一帧（Contents 区纯白，工具栏/滚动条还在）。
3. **黏/卡顿**：加了同步协议但"等应用画完再确认"的版本，拖动明显跟不上鼠标。
4. **闪退**：性能修正后连续快速拖拽会崩溃（后来定位为补丁里的 XGetImage 报 BadMatch）。

**触发条件的坑**：只有真人鼠标拖边框能稳定复现。xdotool windowsize、python-xlib 每秒数千次 Configure、键盘 alt+F8 连续缩放，全都压不出黑块——黑块是 mutter 的交互式 resize grab 特有的时序。

---

## 2. 根因分析

### 2.1 黑块 = X11 合成竞速（Wine 侧可修）

证据链：

    # Wine 窗口只声明三个协议，没有同步请求
    xprop -id <wine-window> WM_PROTOCOLS
    -> WM_DELETE_WINDOW, _NET_WM_PING, WM_TAKE_FOCUS

    # 对照：原生 GTK 程序（网易邮箱大师）
    xprop -id <gtk-window> WM_PROTOCOLS
    -> WM_DELETE_WINDOW, WM_TAKE_FOCUS, _NET_WM_PING, _NET_WM_SYNC_REQUEST

    # 驱动里根本没有这个原子和 XSync 符号
    strings /opt/wine-stable/lib/wine/x86_64-unix/winex11.so | grep -c NET_WM_SYNC_REQUEST
    -> 0
    nm -D -u /opt/wine-stable/lib/wine/x86_64-unix/winex11.so | grep -c XSync
    -> 0

    # mutter 侧确实支持该协议
    strings /usr/lib/x86_64-linux-gnu/libmutter-18.so.0 | grep NET_WM_SYNC_REQUEST
    -> _NET_WM_SYNC_REQUEST / _NET_WM_SYNC_REQUEST_COUNTER

机制：

- mutter 收到 resize 后 **立即**改 X 窗口尺寸并合成，不等待客户端。
- 原生 GTK 通过 _NET_WM_SYNC_REQUEST 的计数器告诉合成器"我画完了，可以呈现"，所以不会露未绘制区。
- Wine 不声明该协议 → 合成器照常立刻呈现 → Wine 窗口 background=None，新露出像素是未定义的 → 显示为黑。
- 为什么有的程序看不出：GDI 程序（记事本、7-Zip）2~3ms 就补画完；CEF、PDF、D3D 游戏要几十上百毫秒，就露黑带。

### 2.2 白闪 = 应用自己重绘慢（Wine 侧修不了）

对照实验（第 6 节）：换驱动、换修复方案都不影响白闪比例；但换成键盘小步缩放或 1 页轻量 PDF，白闪直接归零。

证据帧 wine-resize-evidence/01-白闪证据.png：窗口边框、工具栏、滚动条全在原位，只有页面区域纯白无字——应用先把页面刷白，还没把内容画上去。

### 2.3 "黏" = 确认被应用重绘串行化

同步协议的正确用法是"客户端画完再推计数器"。但 Geany 大幅重排一次要 50~168ms，于是每次 resize 都等它画完，拖动被串行化：
同一次 200x150 拖拽里，旧 Wine 尺寸变化 14 次，该版本只有 2~4 次。

另有一个坐标 bug 加剧了问题：曾用 Windows 侧窗口矩形（NtUserGetWindowRect）去比 X11 几何（XGetGeometry），两者相差 8~16px（mutter 可能已提前应用下一次 resize），导致填错位置、时好时坏。

### 2.4 闪退 = 补丁里的 X 错误没被捕获

    X Error of failed request:  BadMatch (invalid parameter attributes)
    Major opcode of failed request:  73 (X_GetImage)

fill_sync_gap 对正在 resize / 已 unmapped 的窗口调 XGetImage 取边缘颜色，Xlib 默认错误处理器直接 abort 进程。

---

## 3. 测试与测量方法（这套数据为什么可信）

### 3.1 自动化"真人级"拖拽：uinput 绝对鼠标

- 相对位移设备（REL_X/REL_Y）在 mutter 下完全无效；**绝对定位设备可用**：
  ABS_X/ABS_Y 范围 0~1919/0~1079，INPUT_PROP_POINTER，创建后必须 sleep 1.6~2.0s 等 libinput 打开设备。
- 抓取点 = 客户区右下角再往外 2~3px 的边框环，即 (x+w+3, y+h+3)。
- **窗口必须先置顶**（wmctrl -i -r <wid> -b add,above），否则点击被聊天窗口吃掉。
- 脚本：tools/multi_drag.py <wid> <次数> <dx> <dy>（交替放大/缩小）；tools/probe_grip.py <wid> 探测可用抓取点。

### 3.2 高频探针（比录屏细 20 倍）

- tools/edge_watch.py <wid> <秒> out.jsonl：每轮 get_geometry + 读窗口内右侧 24px 竖条、底部 24px 横条，记录暗像素占比，实测 1000~1400 Hz。
- tools/flash_watch.py：额外读中心 160x160，用"模态色占比 > 0.97 且亮度 > 200"判整块纯白。
- 聚合：tools/agg2.py（黑样本/连续段/总时长/最长）、tools/agg3.py（再加白闪）。
- 优点：直接读窗口 pixmap，不受录屏 ROI 切偏影响，240Hz 屏上的单帧也能抓到。

### 3.3 屏幕级录屏：只有 portal 一条路

- 不可用：GNOME Screenshot D-Bus（AccessDenied）、ffmpeg x11grab（XWayland 下全黑）。
- 可用：xdg-desktop-portal ScreenCast（首次弹"允许共享屏幕"，persist token 后免点击）。
  portal_screencast.py 成功后把 node 写到 /tmp/dsh_screencast_node.txt。

      NODE=$(cat /tmp/dsh_screencast_node.txt)
      timeout -s INT 60 gst-launch-1.0 -e -q pipewiresrc path=$NODE do-timestamp=true \
        ! videorate ! video/x-raw,framerate=60/1 ! videoconvert \
        ! openh264enc bitrate=16000000 ! h264parse ! mp4mux ! filesink location=out.mp4

  必须用 timeout -s INT：SIGTERM 不写 moov atom，文件会报 moov atom not found。
  系统没有 x264enc，可用编码器只有 openh264enc / av1enc / jpegenc。

### 3.4 指标口径

- 黑块：窗口内灰度 < 20~30 的像素占比；超过"静止段基线"的部分才算超额，>2% / >4% 分别计数。
- 白闪：页面区非白像素占比掉到静止段中位数的 1/4 以下 = 整片变白。
- 采样分辨率：60fps 录屏只能看到 >=16ms 的现象；探针 1000Hz+ 才能看到单帧。
- 探测器要自检：black_win.py 造一个纯黑 override_redirect 窗口做阴性对照，真黑必报（597/597 样本），"0 黑帧"才有意义。

### 3.5 反面教材：哪些方法压不出问题

| 方法 | 结果 |
|---|---|
| xdotool windowsize 30ms 步进 40 轮 | 0 黑帧 |
| python-xlib configure 5700 次/秒 | 0 黑帧（X server 会合并 Configure） |
| 键盘 alt+F8 交互缩放，3ms 间隔 | 窗口内最大 1.58% |
| 20 页 8.1MB PDF + 快速键盘缩放 | 最大 0.62% |
| 合成拖拽打在 SumatraPDF 上 | ink 指标 0 空白帧 |

结论：程序化改尺寸要么被 X 合并、要么太慢，只有真人（或 uinput 绝对鼠标）的交互式 resize grab 才复现。

---

## 4. 解决方案演进

### 4.1 第 1 代：background_pixel 守护（当前日常版本的兜底方案）

思路：给每个 Wine 窗口设一个接近背景色的 background_pixel，X 服务器在窗口变大的同一批请求里就把新区域填成该色，不等客户端。

- 合成验证：override_redirect 测试窗 400x300 → 700x300，bg=None 新区 mean [0,0,0]；bg=0xFFFFFF → [255,255,255]；bg=0x0000FF → [255,0,0]（BGR）。
- 实测：Geany 黑样本 334/464 → 0；SumatraPDF 35 / 64ms → 0。
- 注意：Wine 会周期性地把 background 重置回 None，守护必须每 0.5s 重设一次。
- 代价：设了 background 后，Wine 每次清窗口会把整个客户区刷成该色，偶发**整窗白闪**（这就是用户后来反馈的"会闪一下"）。但在没有编译版 Wine 时，它是唯一稳定的外部修法。

### 4.2 第 2/3 代：只填新露出的条（edgefill）

- 监听 ConfigureNotify，变大时自己 fill_rectangle 新条，然后 clear_area(exposures=True) 强制 Wine 重绘这块。
- 不加 clear_area：洋红测试色残留 52 帧、最宽 20px、持续 100ms+。
- 低延迟版（select() 阻塞、颜色缓存、每次只读 1px 竖条取色）把黑样本 16.3% → 10.2%，但清不到 0：填充要等 ConfigureNotify 往返，偶尔被合成器抢先一帧。
- 结论：可用但不如服务器端填色稳，最终让位给 background_pixel 与后来的补丁。

### 4.3 对照：winewayland 驱动

- 切换：wine_driver.sh wayland <前缀>；改注册表后**必须 wineserver -k**，否则新进程仍加载 winex11.so。
- 黑块 7.0% vs X11 16.3%（口径不同，只能当量级参考）；白闪照旧 15.2% vs 16.9%。
- 代价：窗口没有 GNOME 标题栏（Wine 自绘）、不进 wmctrl/任务栏、WM 管不了。
- 结论：日常不全局切换；D3D 程序可单前缀试。

### 4.4 根治：给 winex11.drv 实现 _NET_WM_SYNC_REQUEST（v1 → v5）

补丁 4 个文件、12 个 hunk，最终 402 行：winex11-sync-request.patch。

改动要点：

1. x11drv.h
   - #include <X11/extensions/sync.h> 必须放在 typedef int Status; 之后（Xlib 的 #define Status int 已被 undef，否则编译报未知类型）。
   - 原子枚举加 _NET_WM_SYNC_REQUEST 与 _NET_WM_SYNC_REQUEST_COUNTER。
   - struct x11drv_win_data 加：XSyncCounter sync_counter; unsigned long sync_value; DWORD sync_time; UINT sync_pending; int sync_xw, sync_xh;
2. x11drv_main.c：原子名数组同位置加两个字符串（顺序必须与枚举一致）。
3. window.c
   - have_sync_extension() 缓存 XSyncQueryExtension 结果。
   - set_initial_wm_hints()：WM_PROTOCOLS 追加同步协议；XSyncCreateCounter(display, initial)（参数必须是 XSyncValue，先 XSyncIntToValue）；counter XID 写进 _NET_WM_SYNC_REQUEST_COUNTER（XA_CARDINAL/32）；用 XGetGeometry 初始化 sync_xw/sync_xh。
   - destroy_whole_window() 销毁 counter。
   - add_sync_window()（最多 32 个）、sync_try_ack()、ack_sync_windows()、fill_sync_gap()。
4. event.c
   - handle_wm_protocols() 处理 _NET_WM_SYNC_REQUEST：value = l[2] | (l[3] << 32)，记录时间与尺寸，加入待确认表，并**立刻**调 sync_request_now()。
   - X11DRV_ProcessEvents() 末尾 XFlush 之后调 ack_sync_windows()。

ack 判定的四次迭代（这是整个过程最关键的部分）：

| 版本 | ack 条件 | 结果 |
|---|---|---|
| v1 | 只要没有待绘区域就 ack | 快，但仍有 19~41 个黑样本：mutter 先改 X 尺寸再发 sync，此时 GetUpdateRect 还是空的，提前 ack 就露旧内容 |
| v2 | !dirty 且（收到请求时就有待绘 或 尺寸已变），30ms 兜底 | 黑样本显著下降，但大幅拖拽仍剩 35 个（兜底先触发） |
| v3 | 同上，兜底 30ms → 80ms | 大幅拖拽 3 个样本/4ms，但拖动明显"黏" |
| v4 | 收到 sync 立刻 ack：用 XGetGeometry 比 sync_xw/sync_xh，变大则先填新条再 XSyncSetCounter | 黑 182→13 样本、330→15ms，跟手度恢复到旧 Wine 水平（39 vs 40 次变化） |
| v5 | v4 + X 错误捕获（sync_ignore_error），取色失败用上次颜色 | 连续 10 次大幅拖拽不崩溃、0 X Error |

关键代码（window.c，v5）：

    static BOOL sync_try_ack( HWND hwnd )
    {
        ... 取 data 的 display/whole_window/sync_counter/sync_value/sync_xw/sync_xh 后 release ...
        XGetGeometry( display, win, &root, &x, &y, &w, &h, &border, &depth );
        if (last_w > 0 && (int)w == last_w && (int)h == last_h) return FALSE;  /* resize 还没到 */
        if (last_w > 0 && ((int)w > last_w || (int)h > last_h))
            fill_sync_gap( display, win, last_w, last_h, (int)w, (int)h );      /* 先填色 */
        XSyncSetCounter( display, counter, value );                            /* 再确认 */
        XFlush( display );
        data->sync_pending = 0; data->sync_xw = w; data->sync_xh = h;
        return TRUE;
    }

填充取色（v5 加了错误保护）：

    static int sync_ignore_error( Display *display, XErrorEvent *event ) { return 0; }
    /* 取色窗口可能正在 resize 或已 unmapped，XGetImage 会 BadMatch 并 abort，必须挂错误处理器 */
    old = XSetErrorHandler( sync_ignore_error );
    image = XGetImage( display, win, old_w - 3, old_h / 2, 1, 1, AllPlanes, ZPixmap );
    if (image) { pixel = XGetPixel(image,0,0) | 0xff000000; last_sync_pixel = pixel; }
    XSync( display, False );
    XSetErrorHandler( old );

教训：默认 Xlib 错误处理器是 abort 进程，任何对"可能已消失窗口"的 X 请求都必须自带错误捕获。

---

## 5. 最终 A/B 数据

同一程序（Geany，同一份 12399 行 big.txt）、同一 uinput 绝对鼠标、同一 edge_watch 探针（~1000Hz）：

| 指标 | 旧 Wine 0x07200006 | 新 Wine v5 0x06e00009 |
|---|---|---|
| 拖拽 | 3 次，每次 200x150 | 3 次，每次 200x150 |
| 尺寸变化次数 | 40 | 39 |
| 相邻变化中位间隔 | 16.9 ms | 17.2 ms |
| 右边缘黑样本 | 182 | 13 |
| 右边缘黑总时长 | 330 ms | 15 ms |
| 右边缘最长连续黑 | 167 ms | 9 ms |
| 底部黑样本 | 175 | 10 |

压力版（10 次 250x200 + 最大化/还原 + 最小化/还原）：进程存活、日志 0 条 X Error、右边缘 38 样本/38ms（约每次拖拽 1 帧）、最长 17ms。

黑块修复前后（background_pixel 守护，供参考）：

| 程序 | 基线黑样本 | bg 守护后 |
|---|---|---|
| Geany | 334 / 464 | 0 / 0 / 0（三次） |
| SumatraPDF 3.5.2 | 35（64ms，最长 27ms） | 0（0ms） |

---

## 6. 白闪归因（对照实验）

指标：页面区灰度 >200 的像素占比掉到静止段中位数的 1/4 以下，记为"整片变白帧"。

| 触发方式 | 配置 | 整片变白帧占比 |
|---|---|---|
| 真人鼠标快拖 | X11，完全没改过（基线） | 16.9%（430/2542） |
| 真人鼠标快拖 | X11 + edgefill | 14.9%（274/1845） |
| 真人鼠标快拖 | X11 + background_pixel | 16.5%（315/1914） |
| 真人鼠标快拖 | winewayland 驱动 | 15.2%（379/2487） |
| 键盘 alt+F8 连续缩放 | X11，没改过 | 0.0%（0 帧） |
| 键盘 alt+F8，1 页轻量 PDF | X11，没改过 | 0.0%（0 帧） |

结论：

1. 白闪不是修复引入的（基线同样 16.9%）。
2. 换 Wayland 驱动治不好。
3. 换键盘小步缩放或轻量文档就完全消失 → 应用重排速度跟不上拖动频率。

即 SumatraPDF 每次 WM_SIZE 先把页面刷白再排版，属于应用渲染延迟，Wine 侧无法修复。缓解只能靠应用侧（轻量文档/降渲染质量）或操作方式。

---

## 7. 代码与文件存放地址

### 7.1 核心交付物（工作区）

工作区根目录：/home/lym/Documents/deepseek-harness/default-workspace

| 路径 | 内容 |
|---|---|
| winex11-sync-request.patch | 最终补丁（402 行 / 12 hunk，v5，含错误保护） |
| WINE-RESIZE-NOTES.md | 过程日志（525 行，按时间追加的原始笔记） |
| WINE-RESIZE-REPORT.md | 本报告（整理版，单文件全量） |

### 7.2 编译产物与构建树

| 路径 | 内容 |
|---|---|
| /home/lym/wine-sync/ | 自编译 Wine 安装前缀（bin/wine 为 wine-11.0） |
| /home/lym/wine-sync/lib/wine/x86_64-unix/winex11.so | 打过补丁的 X11 驱动（改完只需替换这个文件） |
| /tmp/winesrc/src/ | Wine 11.0 源码 + 已应用补丁（可重新编译） |
| /tmp/pristine/wine-11.0/ | 未修改的源码，用于生成 diff |
| /tmp/winebuild/ | out-of-tree 构建目录（make -C dlls/winex11.drv -j4 增量） |
| /tmp/sysroot/ | 无 root 依赖：apt-get download + dpkg-deb -x 解出的 bison/flex/X11/freetype/mingw 等 |
| /tmp/mingwbin/x86_64-w64-mingw32-gcc | MinGW wrapper（--sysroot 指向 sysroot） |
| /tmp/env-wine.sh | 编译环境变量（PATH/BISON_PKGDATADIR/CPPFLAGS/LDFLAGS/PKG_CONFIG_PATH） |

注意：/tmp 在系统重启或长期闲置后会被清空（本项目中已被清过一次），重建方法见第 9 节；补丁与笔记在工作区，不受影响。

### 7.3 运行时修复（日常 wine 的兜底）

| 路径 | 内容 |
|---|---|
| wine_bgfixd.py | 当前守护：每 0.5s 扫描 X 树给 Wine 窗口设 background_pixel（取左右 2px 竖条中位色） |
| ~/.config/systemd/user/wine-bgfix.service | 开机自启单元（已 enable，Environment=DISPLAY=:0） |
| wine_bgfix.py | 第一代守护（同一思路，未做性能优化） |
| wine_edgefill.py / wine_edgefill2.py | 第 2/3 代方案（填新条 + 强制重绘），保留作对照 |
| ~/.config/systemd/user/wine-edgefill.service | edgefill 的自启单元（已 disable） |
| wine_driver.sh | 切换前缀图形驱动：./wine_driver.sh x11\|wayland [前缀]，内部改注册表并 wineserver -k |
| dxvk_install.sh | 前缀级装/卸 DXVK（游戏方向，本次未采用） |

### 7.4 测量与复现工具

| 路径 | 作用 |
|---|---|
| tools/multi_drag.py | uinput 绝对鼠标自动拖边框（等价真人），参数 <wid> <次数> <dx> <dy> |
| tools/probe_grip.py | 探测某窗口可用的缩放抓取点（需先置顶） |
| tools/edge_watch.py | 高频探针：右/底 24px 条的黑占比 + 几何，参数 <wid> <秒> out.jsonl |
| tools/flash_watch.py | 同上 + 中心 160x160 整块纯白检测 |
| tools/agg2.py / tools/agg3.py | 聚合 jsonl：黑样本/连续段/总时长/最长（agg3 含白闪） |
| tools/clear_bg.py | 把窗口 background 清回 None（回滚/做基线用；python-xlib 里 None 要写 0） |
| tools/measure2.py / tools/measure3.py | 录像的 ROI 黑/白/墨水指标 |
| portal_screencast.py | 走 xdg-desktop-portal 拿屏幕流，成功写 /tmp/dsh_screencast_node.txt |
| analyze_black.py | 单段录像的黑帧统计：<mp4> x y w h |
| resize_bench2.py | X 层缩放基准（ack 延迟 + 客户区亮度采样） |
| kbd_resize.sh / kbd_resize_wl.sh | 键盘交互缩放 + 录屏 + 分析一条龙 |
| uinput_mouse.py | 内核级输入（/dev/uinput）：key 组合键、绝对坐标移动、click |
| wine-resize-evidence/flash2.py | 页面白帧 / 黑块指标（修正过 reshape 的版本） |

证据图：wine-resize-evidence/01-白闪证据.png（页面纯白、工具栏还在）、03-黑块证据.png（历史黑块帧）、02-wayland窗口.png（Wayland 驱动窗口无 GNOME 标题栏）。

### 7.5 测试环境与素材（/tmp，易失）

| 路径 | 内容 |
|---|---|
| ~/.wine-test | X11 测试前缀：7-Zip / PuTTY / SumatraPDF 3.5.2 / VLC 3.0.24 / Geany 2.0 |
| ~/.wine-test-wl | Wayland 驱动测试前缀（1.6G 副本，含 Geany） |
| /tmp/winapp/SumatraPDF-3.5.2-64.exe | SumatraPDF 便携版 |
| /tmp/wtest/big.txt | 12399 行文本，Geany 对照用 |
| /tmp/wtest/heavy.pdf | 20 页 4.1MB PDF，SumatraPDF 用 |
| /tmp/wtest/OLD-no-sync.txt / NEW-sync.txt | 对比演示的两个标签文件 |
| /tmp/geany_new3.log | 新版 Geany 运行日志（闪退证据在这里） |

---

## 8. 复现与验证（30 秒版本）

    # 1) 准备环境
    export DISPLAY=:0
    export XAUTHORITY=$(ls -t /run/user/1000/.mutter-Xwaylandauth.* | head -1)

    # 2) 用新版 Wine 起一个 Geany（旧版用 /opt/wine-stable/bin/wine 作对照）
    WINEPREFIX=/home/lym/.wine-test-wl wineserver -k
    WINEPREFIX=/home/lym/.wine-test-wl ~/wine-sync/bin/wine \
      "C:\\Program Files\\Geany\\bin\\geany.exe" "Z:\\tmp\\wtest\\NEW-sync.txt" &

    # 3) 摆位并置顶（必须置顶，否则拖拽被别的窗口吃掉）
    wmctrl -l
    wmctrl -i -r <wid> -e 0,970,140,900,660
    wmctrl -i -r <wid> -b add,above

    # 4) 探针 + 自动拖拽
    python3 tools/edge_watch.py <wid> 20 /tmp/w.jsonl &
    python3 tools/multi_drag.py <wid> 3 200 150
    python3 tools/agg2.py /tmp/w.jsonl
    # 期望：right_black_samples 接近 0、尺寸变化次数与旧 Wine 相当（约 13 次/拖）

验证是否加载了新驱动：

    grep -o 'wine-sync/lib/wine/x86_64-unix/winex11.so' /proc/<pid>/maps | head -1
    strings ~/wine-sync/lib/wine/x86_64-unix/winex11.so | grep -c NET_WM_SYNC_REQUEST   # -> 4

---

## 9. 编译方法（无 root，全部在用户目录）

1. 取源码：https://dl.winehq.org/wine/source/11.0/wine-11.0.tar.xz（约 33MB，8 段 Range 并行下载更快）。
2. 依赖：apt-get download <包> 后 dpkg-deb -x 到 /tmp/sysroot（bison、flex、X11 各 dev、freetype、fontconfig、mingw-w64 交叉工具链）。sysroot 里悬空的 .so 链接要改指系统实际版本。
3. MinGW wrapper：/tmp/mingwbin/x86_64-w64-mingw32-gcc -> 实际的 gcc-13-posix，带 --sysroot 与 -B。
4. 环境：/tmp/env-wine.sh 设置 PATH/BISON_PKGDATADIR/CPPFLAGS/LDFLAGS/PKG_CONFIG_PATH。
5. configure（out-of-tree，/tmp/winebuild）：

       ../winesrc/src/configure --prefix=/home/lym/wine-sync --enable-archs=x86_64 \
         --with-mingw=x86_64-w64-mingw32-gcc --disable-tests \
         --without-alsa --without-cups --without-dbus --without-pulse --without-udev \
         --without-vulkan --without-gstreamer --without-sane --without-kerberos \
         --without-opencl --without-oss --without-usb --without-pcap

6. 编译：. /tmp/env-wine.sh && make -j4（4 核约 10 分钟）。
7. 增量（只改驱动）：

       . /tmp/env-wine.sh && make -C dlls/winex11.drv -j4
       cp dlls/winex11.drv/winex11.so ~/wine-sync/lib/wine/x86_64-unix/winex11.so

8. **已运行的 Wine 进程要 wineserver -k 才会加载新 .so**（按前缀）。

---

## 10. 部署、切换与回滚

    # 单程序使用新版
    WINEPREFIX=/home/lym/.wine-test ~/wine-sync/bin/wine 程序.exe

    # 回滚到系统 Wine（前缀数据不受影响）
    WINEPREFIX=/home/lym/.wine-test /opt/wine-stable/bin/wine 程序.exe

    # 让新版默认生效（当前 shell）
    export PATH=$HOME/wine-sync/bin:$PATH

    # 完全卸载编译产物
    rm -rf ~/wine-sync /tmp/winebuild /tmp/winesrc /tmp/sysroot

    # 守护开关（日常兜底）
    systemctl --user status wine-bgfix
    systemctl --user stop wine-bgfix
    systemctl --user disable --now wine-bgfix

当前状态：/opt/wine-stable 未改动，wine-bgfix.service 已恢复运行；新编译版仅在 ~/wine-sync，供对比与后续使用。

---

## 11. 局限与后续

1. 只编了 x86_64；32 位前缀（WoW64 旧模式）需要另编 i386。
2. 本构建是**精简版**：--without-pulse/dbus/vulkan/gstreamer/udev，所以没声音、DXVK 起不来，不适合日常游戏。要日常使用需要一份功能完整的构建（保留上述依赖），再替换 ~/wine-sync 并停掉 bgfix。
3. 补丁只对 X11 驱动生效；Wayland 驱动不需要它。
4. 是实验补丁，未上游化：没有测试、未处理 desktop 窗口/多显示器 DPI、XSetErrorHandler 是进程级全局状态（填充期间微秒级会吞掉其它线程 X 错误）。
5. 白闪仍是应用自身重排，Wine 侧无解。
6. 填充色是"猜"的（边缘像素颜色），窗口边框与内容色差极大时会闪近似色；取色失败时用上一次颜色兜底。
7. 32 位 ARGB 透明窗口会被填成不透明色（遮挡类窗口可能出现色块）。

后续可做：
- 打功能完整版（pulse/dbus/vulkan/gstreamer/udev），让 ~/.wine 日常使用新版，停掉 bgfix。
- 用 D3D/CEF 程序（启动器、Minecraft）做一轮实测，确认与 DXVK 的配合。
- 把补丁按 Wine MR 规范整理（同步逻辑放进 surface flush 路径、加测试）。

---

## 12. 踩过的坑（按重要性）

1. **pkill/pgrep 自杀**（踩了 4 次）：pkill -f "xxx.py" 会匹配到同一条 bash -c 命令行里的字面量，把自己杀掉、整段无输出。用 pkill -f 'xxx[.]py'，或 kill 与启动分成两次调用。
2. **uinput 设备创建后必须等 1.6~2s**：libinput 异步打开设备，太早发事件全丢——早期所有"拖拽无效"的结论都是这个原因。
3. **相对位移鼠标在 mutter 下无效**，必须用绝对定位设备。
4. **X 错误默认是 abort 进程**：对可能已关闭/unmapped 的窗口做 XGetImage 等请求，必须 XSetErrorHandler 兜住——这就是闪退的根因。
5. **wineserver -k 会杀掉该前缀所有程序**：曾把用户正在用的启动器一起杀了。
6. **改 Graphics 驱动后必须 wineserver -k**，否则新进程仍用旧驱动（缓存按前缀）。
7. **xdotool search 会命中 Wine 的 "Default IME"**（1x1 未映射窗口），挑窗口要过滤 map_state==IsViewable、宽高>100、WM_CLASS 不含 mutter-x11-frames。
8. **固定尺寸窗口拖不动是应用行为**（WM_NORMAL_HINTS min=max，如 PuTTY 配置框、CEF 启动器），不是 bug；强改后应用会立刻把 min=max 重置成当前尺寸。
9. **长时间闲置后 /tmp 会被清空**：portal token、测试程序、素材全丢；脚本要放工作区。
10. **测试完必须清理窗口**：未重绘的 Wine 窗口会在屏幕上留一整块纯黑，用户会以为坏了（已发生过）。
11. **except Exception: pass 会掩盖编程错误**：曾把守护的判定函数换掉导致 NameError 被吞，守护"在跑但没做事"，黑样本立刻回归。只吞 Xlib 异常。
12. **守护别用整窗 get_image**：900x600 一轮 2MB、2Hz 就是 4% 单核；改读 2px 竖条后降到约 1.6% 单核。
13. **程序化压测不能替代真人拖拽**：X server 会合并 Configure，键盘缩放太快/太慢都不复现；只有交互式 resize grab 才真实。

---

## 附录 A：关键日志证据

    # 闪退（v4）
    X Error of failed request:  BadMatch (invalid parameter attributes)
    Major opcode of failed request:  73 (X_GetImage)
    Serial number of failed request:  3391
    Current serial number in output stream:  3391

    # 坐标不一致（调试）
    syncnow hwnd=0x10080 xwin=6e00009 w=780 h=560 sw=772 sh=582
    # X 宽比 Windows 侧大 8~16px，高度小约 22px -> 不能拿两者直接比

    # 新库确认加载
    grep -o 'wine-sync/lib/wine/x86_64-unix/winex11.so' /proc/<pid>/maps
    strings winex11.so | grep -c syncack   # -> 1（调试串）

## 附录 B：时间线

| 时间 | 事件 |
|---|---|
| 11-26 | 环境探测、基线测量；确认只有真人拖拽复现，notepad 等 GDI 程序正常 |
| 11-27 | 打通 portal 录屏；background_pixel 方案让用户确认黑块消失；发现白闪 |
| 11-30 上午 | 双平台对照（Geany 原生 vs Wine）、uinput 绝对鼠标打通、三臂 A/B |
| 11-30 下午 | 上手写 winex11 同步协议补丁（v1/v2/v3），黑样本归零但拖动变黏 |
| 11-30 晚 | v4 改成"立刻 ack + 先填色"（跟手恢复）；v5 修 XGetImage BadMatch 闪退；用户验收通过 |
