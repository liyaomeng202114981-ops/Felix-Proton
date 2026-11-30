# 测量工具

这些脚本是 2026-11-30 在 Valve 快照构建（/tmp/fp/build）上做运行时 A/B 时实际用的版本，原样带过来，便于复测。
依赖：python3-xlib、python3-evdev、可写的 /dev/uinput、X11（XWayland 亦可）。

- `multi_drag.py <wid> <次数> <dx> <dy>`：创建一个绝对坐标 uinput 鼠标（必须等 2 秒让 mutter 打开设备），
  从客户区右下角外侧 3 px 的边框环开始，交替 dx/dy 与 -dx/-dy 拖拽。窗口必须置顶，否则点击会被其它窗口吃掉。
- `edge_watch.py <wid> <秒> <out.jsonl>`：以约 1000~1400 Hz 读窗口内右侧/底部 24 px 条，记录全黑(<20)样本。
  比录屏细，适合看“新暴露条有没有黑”。
- `multi_drag_csd.py <wid> <次数> <dx> <dy>`：同上，但抓取点取客户区右下角内侧 2 px。GTK3/Geany 这类
  客户端自绘装饰（CSD）的窗口没有 mutter 边框，必须用这个版本；用 +3 px 会点到桌面，几何完全不变。
- `agg2.py <jsonl>`：把上面的样本聚合成黑样本数、连续段、总黑毫秒、最长黑毫秒。
- `band_stat.py <jsonl...>`：更稳的口径。只统计同一 (w,h) 连续 ≥8 个采样的稳定尺寸段，避免“读完几何窗口又变了”
  的假样本；把条内 >50% 像素为黑的采样记为黑带帧，输出黑带帧数/连续段/最长连续。README 里的 260/274 vs 15/1
  就是用它算的。

注意：程序化 configure / 键盘 Alt+F8 压不出黑带，只有真实鼠标拖拽（合成器的交互 resize grab）才会；
因此必须用 `multi_drag.py` 这类 uinput 绝对鼠标，且窗口要 `wmctrl -b add,above`。
注意：GTK3 客户端（Geany、SumatraPDF 新版等）走 CSD，窗口没有 mutter 边框；先跑 `probe_grip.py` 之类探一下
抓取点（通常客户区内右下角 −2 px），再决定用哪个 drag 脚本。
