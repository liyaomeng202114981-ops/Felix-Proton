# 直播伴侣（Wine）交互缩放：A/B 尝试与 CEF 根因记录

- 日期：2026-12-02（Asia/Shanghai）
- 状态：**未实现真正的“边拖边变”**；已完成 A/B 对照并把根因收敛到 CEF/Chromium 层。
- 适用：Ubuntu 26.04、GNOME 50 Wayland + XWayland、NVIDIA 615.71.09、Wine 11 / Felix-Proton、直播伴侣 13.5.x。

## 1. 目标

用户要求：拖动 Wine 窗口边框/角时，窗口边缘和窗内内容都随指针连续变化，不变形、不黑屏、不卡顿，接近 Windows DWM 的手感。

验收时明确否决了两类“视觉近似”：

- 整窗冻结后按新尺寸拉伸旧帧：文字和布局会变形，用户评价“整体变形也太奇怪了，感觉只是一张图”。
- 只抓 8px 边缘填新暴露条：中心实时，但边缘被拉成宽条，出现灰色拖影。

## 2. 结论先行

| 方案 | 普通 Wine 窗口（notepad/Geany） | 直播伴侣（CEF） |
|---|---|---|
| A：winewayland 驱动 | 可运行 | **失败**：松手才变；右侧约 154px 全高黑条，内容不重排 |
| B：Mutter 原生 EWMH 交互 resize | **实时** | **失败**：拖动期间屏幕尺寸不变，松手后才跳到新尺寸 |
| 当前 X11 + sync/present gate | 实时 | 黑块/白闪已修，内容仍是松手后更新 |

根因不在 Wine 的 X11 驱动、不在 Mutter、不在 helper 的 pointer grab，而在 **CEF/Chromium 的交互 resize 绘制策略**。

## 3. 环境与可执行文件

- 宿主：Ubuntu 26.04，GNOME Shell 50.1，Wayland 会话，XWayland。
- 直播伴侣安装：/home/lym/Games/Felix-Live-Compat。
- 测试版本：13.5.1，随后自动升级到 **13.5.2.589646525**；升级后复测仍相同。
- Wine：Felix-Proton 自定义运行器；winex11.so 带 _NET_WM_SYNC_REQUEST、XDamage present gate、minmax hints。
- 普通 Wine 对照：notepad、Geany、SumatraPDF、VLC。
- CEF 对照：cef-resize-bench/app，Electron 36.4 文件，stock Wine /opt/wine-stable/bin/wine，WINEPREFIX=/home/lym/.wine-opt38。
- VM 对照：Ubuntu 26.04 cloud image，QEMU user networking + QMP 绝对输入；Ubuntu Wine 10.0 的 notepad 和 xterm。

## 4. A：winewayland 驱动

做法：shorin-proton-wrapper --wayland，即 PROTON_ENABLE_WAYLAND=1；应用以原生 Wayland 窗口启动。

结果：

- 窗口能启动，内容完整，无 GNOME 标题栏（应用自绘 CSD）。
- 拖右边缘时，屏幕边缘在拖动期间保持旧位置；松手约 1.5–2 秒后才出现 1507→1544→1594→1657 的连续尺寸。
- 最终窗口约 1657 宽，但应用实际绘制内容仍只到约 1503；右侧新增约 **154px 全高黑条**，评论栏/预览区没有重排。

结论：A 比 X11 更差，且额外产生黑条；不作为主线。

## 5. B：Mutter 原生交互 resize 与 VM 对照

### 5.1 宿主原生 resize

用真实绝对指针 + _NET_WM_MOVERESIZE（direction=right/bottom，button held）绕开 helper：

- 直播伴侣 1080x720 → 1180x720；录屏逐帧测得屏幕右边缘在拖动期间**始终 1130**，松手后才到 1180。
- generic CEF benchmark 1040x700 → 1100x700；屏幕边缘在拖动期间保持 1040/1085，松手后才更新。
- 同一套原生 resize 下，xterm 和 Wine notepad 的边框/内容逐帧连续变化。

### 5.2 VM 对照

为了排除宿主 XTest 合成输入不进入 Mutter grab 的干扰，在 QEMU VM 中用 QMP 绝对指针做真实拖拽：

- Wine notepad：client 752x536，右边框从 x=821 拖到 921；titlebar 白边逐帧从 820→830→850→880→900→920。
- xterm：同样实时变大。
- 结论：Mutter + XWayland + Wine 的基础链路可以实时 resize；问题只在 CEF。

## 6. CEF 对照（决定性）

用 stock Wine 跑 cef-resize-bench，不经过直播伴侣的 helper：

- 窗口 0x0b800008，初始 1040x700。
- 用原生 _NET_WM_MOVERESIZE 拖右边缘到 1100。
- 录屏中拖动期间窗口右边缘保持 1040/1085；松手后才变成 1100。
- 中途可能有整窗黑帧（software GPU），但不是“永远停在旧尺寸”。

结论：**generic CEF/Electron 也只在松手后提交新尺寸**，所以这不是直播伴侣特有的集成问题。

## 7. 根因：CEF/Chromium 的 native resize 绘制延迟

CEF 上游 issue #4008：

- 标题：win: native: Web content does not resize/redraw as the window is resized
- 复现：cefclient.exe --use-native，拖边框；M133+ 只在松手后重绘；M132 不复现；Views 路径不复现。
- 上游修复：win: native: Add CefSetNestableTasksAllowed (fixes #4008)。在 WM_SYSCOMMAND 的 native move/resize 嵌套消息循环里允许 Chromium 任务运行，并触发 WM_SIZING/WM_ENTERSIZEMOVE/WM_EXITSIZEMOVE 通知。
- 链接：https://github.com/chromiumembedded/cef/issues/4008

对当前环境的意义：

- 直播伴侣是 Windows CEF 应用，在 Wine 下走的仍是 CEF 的 native window 路径；它表现出的“按住时只显示旧内容、松手才重绘”与 #4008 一致。
- 13.5.2 仍复现，说明该构建的 CEF 尚未包含这个修复，或 Linux/Wine 路径还有同类的 resize deferral。
- 这是 CEF/应用侧问题；给 Wine 或 Mutter 打补丁无法让 CEF 在按住时提交新帧。

## 8. 已做过的其他尝试（均未根治）

- wine_bgfix.py：设置 X background_pixel，消掉黑块但导致整窗白闪。
- wine_edgefill2.py：只填新暴露条并强制重绘，黑块面积 16.3%→10.2%，但边缘拖影，用户否决。
- background_pixel 方案：数据反而更差（16.5%），放弃。
- Wine _NET_WM_SYNC_REQUEST 补丁 + XDamage present gate：解决黑块、白闪、边缘彩色条、最小尺寸整窗白闪；不改变 CEF 的“松手后重排”。
- immediate-ACK 变体：删掉 100ms/16ms 延迟，几何连续变化，但屏幕可见尺寸仍不变，放弃。
- helper 直接 ConfigureWindow：X 几何和 app backing store 已变，屏幕内容不更新；不是解决路径。
- Shell overlay（整窗冻结/8px 边条）：用户明确否决，已全部停用。
- winewayland：见第 4 节，失败。
- Mutter 原生 resize：普通窗口可用，CEF 仍失败；不再继续改 Mutter。

## 9. 当前状态

- FELIX_NO_GRAB=0 已恢复；直播伴侣正常启动，helper 正常抓 grip。
- 当前窗口约 1183x720；应用版本 13.5.2.589646525。
- X11 补丁仍保留：sync request + XDamage gate + minmax hints。
- benchmark、Xvfb、测试窗口已关闭。
- 本地摘要：WINE-CEF-LIVE-RESIZE-RESULT.md（workspace 根目录）。

## 10. 建议的下一步

按用户选择，走第一条路：**找/等包含 CEF #4008 修复的直播伴侣构建**。

1. 确认应用内 LICENSES.chromium.html/libcef 对应 Chromium 版本；若低于包含 #4008 修复的版本，升级应用。
2. 用同一 CEF benchmark 在修复版 CEF 上复测：拖动期间屏幕边缘应连续变化，且无黑条。
3. 若新版仍复现，检查 Linux/Wine 路径是否另有 resize deferral；不要把 Wine/Mutter 再作为主修复点。
4. 备选：回退到 M132 级别 CEF 的旧应用版本，但会被自动更新覆盖，只适合验证。

## 11. 复现与证据

- 原生 resize 脚本：/tmp/ewmh_drag.py
- 绝对指针：/home/lym/Documents/deepseek-harness/default-workspace/tools/grip_drag.py（绝对 uinput）
- 屏幕录制：/home/lym/Documents/deepseek-harness/default-workspace/work/uibench/recorder.py（portal token）
- 应用日志：/run/user/1000/felix-live-compat-<id>/ui-resize.log
- 宿主补丁源码：src/wine-x11-sync/
- CEF benchmark：src/ui-benchmark/（若仓库内已有）

## 12. 结论

- 黑块/白闪/边缘彩色条：**已由 Wine X11 补丁解决**。
- 普通 Wine 窗口实时缩放：**可用**。
- CEF 应用“边拖边变”：**当前不可用**；需要 CEF/应用升级，而不是继续改 Wine/Mutter。
