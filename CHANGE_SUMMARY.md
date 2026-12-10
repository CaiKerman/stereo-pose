# Task008 · 复查与双人坐标

- 桌面坐标区支持两位测量对象。宽窗并排，竖长窗口上下排列。三人及以上用第二块表的下拉菜单切换。识别叠加显示同屏编号。
- 按校正后的极线和共同有效点进行一对一双目配对。配对后使用共同三维点跟踪编号，并按对象分别执行既有质量检查和平滑。短时遮挡时保留表格位置，缺失点显示空值。
- 录制开始时锁定主测量对象。该对象缺失时写入空坐标。逐行 CSV（逗号分隔值）和 v1.2 坐标字段保持原结构，录制元数据增加启动时对象编号。
- 启动以解码后的双目图像尺寸恢复坐标系与原点。设备设置改变与重新扫描同时发生时保留扫描请求。
- 现有标定路径直接读取。运行标定另存使用原子复制，坐标系的标定指纹变化只提示。缺失文件仍可从现有备份恢复。
- 原生界面验证覆盖 520 × 420 到 1920 × 1080 的窗口尺寸。实物跟踪和 Windows 启动仍需现场验证。

# Task008 · 统一桌面操作

- 新增 `RUN_ME.pyw` 和同窗相机选择页。支持扫描、两台独立设备、单台并排双目、交换左右、确认、取流失败后返回选择。既有 `RUN_ME.bat` 改为启动窗口程序后立即返回。
- 相机选择、标定、坐标与原点、测量设置共用主窗口。取消全局字母、空格和 Esc 操作绑定。双目标定使用「返回测量」，测量页使用「退出软件」。
- 坐标表可保存点位勾选。默认显示眼点、双眼中点、肩、肘、腕。全部 17 个模型点及双眼中点均可选。
- 新配置 `smoothing.window_s` 默认 0.5 秒。每个点使用时间窗内有效坐标的逐轴中位数。窗口为 0 时使用原自适应 One Euro，开关关闭时读取原始有效坐标。模式或窗口改变时重置滤波并结束当前连续录制，以便各文件的平滑元数据一致。
- 棋盘采样与运行标定保留 NPZ 结构。不同入口使用对应的标题、推荐文件名和误选提示。可读取缺少尺寸字段的旧运行标定并显示兼容性提醒。
- 坐标保存仍与双目标定合为一个运行标定档案，保存后立即启用。主界面显示恢复的坐标系，打包更新同时保留「用户数据」。
- 现有三角测量、棋盘求解、世界坐标拟合、质量阈值和记录频率沿用当前实现。已知回归及 Windows 实机范围见 TEST_REPORT.md。

# Task007 · 相机选择确认修复

- 单设备模式下，按 B 后会预选唯一可用的输入并显示拆分预览。多路输入时可按模组编号选定，双设备模式按左、右编号选定。
- 选择器支持主键盘和小键盘回车、空格以及 Start 按钮。选择尚未完成时会提示所需操作。
- 确认沿用原子保存配置的流程。Windows 实物模组需现场复测。

# Task007 · 实时测量、对焦和保存流程

- 中文桌面分开采集、测量与预览。相机连续提供双目帧，预览取最新画面。识别叠加可按 Y 查看，并和其来源帧对应。
- 底栏固定一行。诊断面板保留完整通知、告警和路径。N 可以在左右图像上开关橙色峰值对焦。
- U 提供向后 1 秒的静态坐标中位数。常规测量仍用 One Euro。静态输出在现有过滤字段附带模式，CSV 保留同帧原始值。
- 默认生成物进入 `runtime/cache`。正式输出进入 `用户数据` 下的标定、棋盘观测、录制、诊断和参考坐标。保存包按本地时间与名称组织，携带相关输出。
- 录制停止后可单独保存。缓存默认保留 7 天。清理仅处理已定义的缓存位置，运行中的文件受保护。旧版正式数据按导入记录复制。
- 启动及另存操作读取实际选中的标定文件。测量坐标轴、长度单位和几何算法沿用原定义。Windows 下的物理采集、手动调焦和绝对精度需实机测量。

# Task007 · 单设备双目

- 适配 OpenCV 5 的迭代去畸变接口。标定与后续测量使用同一迭代次数与收敛条件。
- 新增单设备左右并排模式。选择器支持分视图预览、交换左右、保存与恢复设备选择。
- 每次读取一张设备原始帧，按原始像素分出左右画面。控制台报告实际拼接尺寸和单眼尺寸。
- 配置新增 `camera.mode` 和 `camera.side_by_side`。旧配置在载入时获得双设备默认值。
- 标定档案记录拼接尺寸和图像顺序。使用另一输入方式或交换左右时，画面与重新标定可用，三维输出在兼容标定生效后恢复。
- 标定、测量和对外数据沿用现有坐标约定与单位。没有文件删除。Windows 实机验收见测试报告。

# 2026-12-09 集成审核

- 保留双入口及构建脚本；取消 PyArmor 失败即无法交付的单一路径，明示普通封装不等于加密。
- 恢复 PR #10 的 NPZ 内容识别、原子复制校验、W 几何指纹、候选一致性和诊断功能；不按同名文件自动替换不同几何。启动层继续允许标定失败后进入重新标定。显式选择为空时不回退任意最新标定。
- 更新启动回归用例，构建脚本加入独立 EXE 的无相机模型 CPU 推理烟雾检查、原包备份和失败恢复。构建要求本地模型，不自动下载。
- 无新的测量算法、坐标或协议改动。未生成 EXE，未完成现场精度/Windows 验收。

# Task006 — 投影模型对照与边缘误差诊断

- 新增单次棋盘数据封存、同数据集三模型求解、候选启用、历史 NPZ 审计、独立 XYZ 对照和固定棋盘漂移核查。
- 运行时对原始点按显式模型逆投影，核对前向回投、径向中央域及局部雅可比。无模型字段的历史 NPZ 走普通针孔。旧快照继续使用原回放路径。
- C / W / 跟踪预览可明确切换原始与矫正。角点、图码和人体测量均从原始像素进入。扩展与鱼眼的测量虚拟焦距带原始焦距下限。
- 新增 NPZ 模型、数据集及设置元数据。v1.2 消息形状及坐标单位沿用现有协议。没有新的强制依赖。已封存样本取代求解后删除图片的旧行为。Windows / Action 4 的实机精度待验证。
- 处理了旧基线的 NPZ 另存回归。先核对活动源文件 SHA-256，再对同名目标进行覆盖检查。
- 操作和诊断定义见 `docs/instructions/006_PROJECTION_MODEL_EXPERIMENT.md`。本任务未删除旧文件。

## 2026-11-03 W dialog raw full-frame preview fix (owner screenshot)

- Root cause in `src/stereo_pose/app/world_setup.py`: frozen W operator preview called `initUndistortRectifyMap` and `remap` with active NPZ, where rectified P1/P2 can zoom/crop almost the whole ArUco target out of the frame. This is a presentation defect separate from ArUco detection and 3D quality thresholds.
- W now freezes the unchanged original LEFT/RIGHT camera FOV and draws detected ArUco corners/IDs in **original raw pixel coordinates**. No cropping or zooming remap on the preview. The existing marker detection and triangulation still use raw 2D corners with on-demand internal stereo rectification; all measurements, quality thresholds and saved NPZ semantics remain unchanged.
- A fitted world frame's XYZ axis overlay is projected from the rectified-left 3D frame back into the raw LEFT image via R1 transpose, K1 and D1, keeping overlays physically aligned after this preview change.
- Native Tk W title and guidance explicitly label preview as an uncropped original frozen frame.
- Added deterministic raw pixels/frame shape/marker position, raw XYZ projection, and W startup no-remap regressions. Full repository suite and Windows hardware acceptance remain pending.

Checkerboard correspondence follow-up: when the initial sample set exceeds `min_pairs_to_solve`, individual geometrically ambiguous pairs are excluded from the solve rather than forcing the entire attempt to fail; the NPZ/result records original 0-based `corner_order_rejected_indices` and the console reports human 1-based sample numbers. With 12 samples, all 12 must be trustworthy; with 16 samples and one bad pair, 15 may continue. No fixed 24 requirement. Existing robust pruning capacity is calculated from the remaining accepted samples. OpenCV fundamental solver exceptions are converted to actionable calibration diagnostics. An additional regression checks 16→15 valid frames, report and NPZ metadata.

## 2026-11-03 Task005 owner-approved checkerboard correspondence repair (PR #8)

- Added `calibration/correspondence.py`: reconcile LEFT/RIGHT 9x6 checkerboard corner indices using pooled epipolar RANSAC geometry over both physically legal candidate orders (`direct`, `reversed_180`) for EACH stereo capture. The fundamental-matrix fit is independent of the cameras' intrinsic matrices, physical baseline, optical-axis parallelism and nominal board square size. A reversed-majority dataset is supported; geometry-ambiguous/shuffled samples are rejected with the capture number instead of guessed.
- Modified `RuntimeCalibration.solve` to align independent OpenCV `findChessboardCornersSB` results before `stereoCalibrate`, preserve the selected orientation through sample pruning and include `corner_order_modes`, `corner_order_reversed_count`, `corner_order_sampson_median_px` in its NPZ/result/console diagnostics.
- Catastrophic safeguard: final mean rectified epipolar error above 25px (or nonfinite) causes solve failure BEFORE NPZ publication, rather than enabling geometries with errors of thousands of pixels. This is a high-failure gate, NOT an adjustment to the existing 3px per-joint quality threshold or a guarantee of precision.
- No camera hardware, FOV, same-intrinsics requirement, 24-sample minimum, UI regression, downstream XYZ convention, NPZ reader or existing file overwrite changes.
- Added deterministic synthetic tests: different camera intrinsics, converged physical cameras, 12 samples, direct/mixed/all reversed, shuffled/ambiguous rejection, full NPZ solve and previous-file preservation.
- Full source checkout/Windows hardware verification remains outstanding. Existing invalid NPZ is NOT retroactively repaired; 2D saved calibration images would be needed to recompute it.

## 2026-11-03 Task005 manual NPZ load and Save As controls

- Added the `L / 加载标定 NPZ` control beside existing calibration controls, letting users pick an existing NPZ in Tk and activate it without restarting. Validation checks required stereo matrices, active capture size, persisted hash, and camera-pair caveats; failures and cancellations leave active state unchanged. Current selected NPZ name appears in the tracking summary, full path in Details.
- Added `K / 另存标定 NPZ`: select destination folder/name, explicitly confirm overwrites, atomically copy current active NPZ, verify full byte-identical SHA-256, and **do not activate the exported backup**. Existing `P` remains internal auto-backup.
- Tests cover archive preservation (including W registration), unsafe destination refusal, hash mismatch, atomic failure rollback, loading new NPZ then exporting, overwrite/cancel, and active-state/recording continuity. No numerical geometry or quality threshold changes.
- Real Windows webcam and full-repository regression remain pending in the GitHub connector editing environment; these cases are committed, not claimed executed.

## 2026-11-03 W world-coordinate setup: diagnostic and frozen-preview repair

- Fixed: the W modal Tk camera pane was independently suffering from the same early splitter initialization as the main UI; assign a proper frozen-video viewport after first actual native layout, without altering later user drags.
- Fixed: ArUco "recognized" label now explicitly means two-dimensional identification, not successful stereo reconstruction.
- Replaced the generic ID/corner stereo failure with actual depth (mm), epipolar error and threshold (px), reprojection error and threshold (px), and distinct nonfinite/negative-depth/unavailable-triangulation causes; advise cancel/re-enter because frames are frozen.
- Tests added: synthetic geometry failure reasons/thresholds and native UI one-pixel W-splitter recovery. Full stereo triangulation mathematical gates and quality limits have **not** changed; no forced registration or unsafe acceptance. Full project suite and physical Windows acceptance pending.

## 2026-11-03 Task005 Windows camera pane collapsed follow-up

- Owner's new screenshot shows a one-pixel-thin preview strip between the guidance and data tabs. Video capture was already shown to work in OpenCV compatibility mode; this specifically exposes a native Tk layout/splitter initialization defect, not primarily an image codec problem.
- Native `ImagePair` frame now declares a nonzero requested starting height. `DesktopDisplay` defers initial camera/data splitter positioning until the first Tk update has laid out the actual window; a one-time initial placement preserves user control of subsequent dragging.
- Native GUI smoke now checks real video pane and image label heights across common resolutions and mode changes, and explicitly forces the sash to one pixel before a first-paint recovery check. No camera math, NPZ, thresholds, video capture, or output protocols changed.
- Hardware validation is outstanding on Windows; this is a code repair with unverified real-device acceptance.

## 2026-11-03 Task005 Windows blank camera preview follow-up (PR #8)

- Fix: native Tk live camera previews now use OpenCV PNG encoding transported to Tk PhotoImage as base64, instead of raw binary PPM.
- Fix: redraw the cached current frame after a video label first obtains a nonzero viewport on resize/layout.
- Tests: add PNG pixel/encoding-failure unit tests and a native Tk two-camera live-pixel/next-frame/resize regression.
- Kept unchanged: camera capture, detection, stereo geometry, world fit, quality thresholds, NPZ, CSV and protocol behavior. Real Windows acceptance remains pending.

Task005 delivery: PR #8 https://github.com/CaiKerman/stereo-pose/pull/8
Tested implementation commit: `5bcc3135f2ebe93bf5785fef90a4ca3b0c98f738`; following completion commit changes documentation only.

# Task005 — responsive operator interface (2026-10-14)

Added: optional Tk desktop presentation, Chinese context actions/help, responsive
aspect-preserving cameras, DPI/work-area initial sizing, scrollable XYZ/diagnostics
and calibration guidance; in-window world reference form and native smoke tool.
Modified: runner display/key adapter and notifications; world setup input/display
adapter only; camera picker window creation is resizable. Operator/task documents
and presentation/lifecycle tests updated. Deleted: none.
Behavior: buttons return existing action keys; keyboard compatibility preserved.
Main/window-close flushes recording/releases resources. Missing Tk falls back to
resizable OpenCV, with STEREO_POSE_UI or direct CLI selection. Guidance first,
diagnostics in a separate tab. Native accepted XYZ rows show candidate/missing as
blank with status rather than presenting rejected values as valid measurements.
World form retains feature IDs/corner semantics; partial coordinates refused,
unused blank templates omitted in full mode, first-row zero preserved. Any XYZ
edit invalidates preview/confirmation, including uncommitted entry edits. Batched
mode+fit events are ordered, input typing never fires action hotkeys. Manual
capture duplicate notices retain the backend's 2-second notice lifetime.
Numerical changes: NONE. Sixteen protected source modules, RUN_ME.py and exact
world fit/zero/metadata/save-activation blocks verified identical to Task004.
Protocol/config: no field/default/schema/dependency changes. Tk is optional; no
runtime install/download. Reference CSV remains same contract; config/model/NPZ
and recordings are retained. Physical and hardware acceptance remains pending.
Known issues: original processing/solver remains synchronous; a long detector or
solve can delay UI response. Windows multi-monitor DPI transitions and webcam/
model performance are unverified. Legacy camera picker keeps original controls.

## Previous task records

# Task004 P0 — checkerboard auto capture repair (2026-10-13)

## Added
- Pure timestamped BoardStability with bounded evidence/cadence, adaptive loss,
  time pause during missing observations, per-view excursion/coherent drift,
  temporal reverse-180 correspondence and malformed grid/order rejection.
- Explicit capture reasons and readable separate diagnostic panel with actual
  calibration detection Hz/cost, motion/order/time/count/progress and blockers.
- Cached SPACE method, duplicate warning (including immediately after AUTO),
  strict both-image write success and unique capture session folders.
- 27 new test methods + 13 subtest cases; real SB synthetic-image detection and
  original real solver/complete NPZ/triangulation reload regression.

## Modified
- Automatic capture state: fixed pose captured once; new distinct pose captured
  after settling, original interval/diversity retained. Manual force still bypasses
  stillness/interval/diversity and requires stereo visibility/min area.
- Circular orientation descriptor/readiness span prevents 180-degree detector
  flips producing fake diversity. Internal transient descriptor now 10 values;
  this is not a saved NPZ or external protocol field.
- Runner appends diagnostic panel and SPACE reuses already processed data;
  no extra read/detector/inference call. Reset/exit clears cached frame evidence.
- Config/default/schema adds stable_loss_grace_s=1.25; old config merges it.
- Task, review and operator documentation now describes this independent fix.

## Deleted
No files. Removed impossible >=3 observations-in-.30s constraint and generic
WAITING FOR STILLNESS catchall; removed duplicate SPACE detector pass.

## Behavior/numerical/protocol/config changes
- Stillness is actual observed duration + evidence count, not a high-FPS window.
  Brief misses pause; sustained loss/stall resets. Motion cap stays 5px, added
  coherent drift guard explicitly shown. Same pose does not repeat at threshold0.
- Defaults .30s/3/5px/.7s/.12 unchanged. Explicit AUTO OFF respected.
- Original detector, point loader, solver and epipolar method bodies identical;
  12 protected math/world/CSV/quality/filtering/launcher modules byte-identical.
  No triangulation/solver math, NPZ fields, external v1.2, world/default XYZ or
  CSV schema changes. No dependencies/P1/P2. PNG failures do not count as samples.

## Verification and limits
312 pytest methods + 48 subtests pass; unittest 312 OK. Code:
`b2922dbaa3ffe4cfdaa593a28f15737a9318adb4`, PR #7. Synthetic clock/points/images,
actual OpenCV/files/solver, injected hardware/model/windows. Real hardware and
RMS=3.2548 cause not certified. Original PR #2/#3/#6 unchanged/unmerged.

## Historical Task003B changes

# Task003B — default camera midpoint (2026-10-12)

## 2026-10-13 startup readiness follow-up

- Added: exact complete-file SHA recovery for a moved explicit NPZ inside the
  configured managed calibration directory, before picker/cleanup; no filename
  or latest-artifact substitution. 11 new startup tests + 3 subtest cases.
- Modified: RUN_ME honors configured model path, reports selected interpreter
  and headless OpenCV, restores sys.argv; config/camera-choice/activation accept
  UTF-8 BOM; ExitStack releases acquired camera/publisher/window resources when
  initialization or the main loop fails. Snapshot purity test inspects the same
  live handler in its new _run core, preserving all assertions.
- Deleted: no files; obsolete hardcoded default-weight check and late-only
  resource ownership removed.
- Behavior: existing working folder is the recommended update path; a fresh
  folder still needs local config, runtime and configured model. A missing/hash-
  mismatched explicit selection fails visibly rather than changing geometry.
- Numerical/protocol/config: no coordinate math, quality, dependency, schema or
  new config-key change. Existing settings/source archives remain intact.
- Verification: 285 methods + 35 subtests pass; unittest 285 OK. Same branch/PR
  #6, tested code `3d977f45f65f77f75eac29351724ceb124d717e8`. Physical Windows
  camera/model/GPU paths untested here; earlier user's parent run worked.

## Original midpoint change summary

## Added
- Derived proper no-scale default optical-center midpoint frame: +X forward,
  +Y right->left, +Z assumed up for a level/upright rig.
- Projection-center and toe-in rig tests, live/CSV consistency, W override,
  cancel/restart, zero-axis provenance and new stereo default recomputation.
- 13 new test methods and 6 subtest cases; Task003B instruction and operator docs.

## Modified
- Registration loading prefers valid owner W/zero then derives default; runtime
  startup and stereo solve use it. UI labels DEFAULT and gravity assumption.
- Default/zero metadata freezes coordinate provenance in CSV/session and saved
  zero NPZ; a full W fit supersedes assumed axes.
- Current branch/review documents follow latest owner-authorized new branch.

## Deleted
No files, hotkeys, quality gates or existing output fields.

## Behavior and numerical changes
- Default live/CSV XYZ is translated to optical midpoint and rotated to requested
  rig axes. Legacy v1.2 raw/filtered C and all triangulation/filtering/gates stay
  unchanged. No scale correction, fabricated missing coordinates or second YOLO.
- Old stereo NPZ/configs remain intact; default recomputes on restart/C-R,
  requires no markers, no extra dependency and no new config key.

## Protocol/config changes
CSV columns/schema unchanged. W fields can now contain the explicitly named
`camera_midpoint` frame; session definition carries origin/baseline/axes/R/t,
stereo fingerprint, up_reference and unconfirmed gravity. Existing saved W/zero
is preferred. Ground is not automatically Z=0 in the default frame.

## Verification and known issues
274 pytest methods + 32 subtests passed; unittest 274 OK. Exact commands/platform
in TEST_REPORT.md. Relative geometry cannot measure absolute gravity; level,
upright installation is an explicit default assumption, W establishes world-up.
Owner Windows camera sign verification remains pending. Precision and P1/P2
deferred. New branch bases on `cf408cdd`; original PR #2/#3 untouched/unmerged.

## Historical Task003A summary

# Task003A P0 — implementation complete (2026-10-12)

## Added
- Pure no-scale proper rigid fit/degeneracy/residual reporting and translation-only origin.
- ArUco ID/feature CSV adapter with triangulated physical centers; W frozen-pair preview/axes/up/name/confirm/cancel.
- Immutable stereo+world NPZ and explicit file/hash activation/restart.
- Shared measurement pass with legacy projection and fresh eye/joint/candidate readout.
- Manual T CSV recorder, true monotonic cadence, frozen metadata, streaming/error/exit handling.
- 47 new deterministic methods; operator/protocol documentation and synthetic examples.

## Modified
- runner/config/schema/defaults, doctor ArUco diagnostics, launcher labels, review/status documents.
- Cleanup excludes recording subtrees and protects active auto NPZ; G errors stay local to cleanup.
- Stereo solver archive publication now unique/atomic/no-overwrite; its solve algorithm and numerical arrays remain unchanged.
- Runtime private world/recording paths excluded from tracking.

## Deleted
No files. The inline joint loop was replaced by a shared function preserving the legacy selected-joint projection.

## Behavior/numerical/protocol/config changes
- New W view is an additional no-scale C->W coordinate transform after original quality/filtering; no gate changes or numerical reinterpretation of old v1.2.
- Eyes processed without extra YOLO; legacy selected joints, coordinates, fields and aggregate means/counts preserved.
- Defaults: readout upper + eyes/midpoint; world DICT_4X4_50 with editable runtime CSV; recording enabled feature but auto_start=false, nominal 5Hz.
- W confirmation saves/activates a new saved NPZ; C/R clears W and persists new stereo selection. P remains preserve-copy only.
- T/C/W/F/exit session behavior and NPZ/CSV contracts in docs/protocols/WORLD_NPZ_CSV_V1.md.

## Verification / remaining limits
261 methods + 26 pytest subtest cases passed; unittest 261 OK. Real geometry/ArUco/files, fake hardware/model/windows. Windows/live rig and absolute accuracy not certified. P1/P2 excluded.
Implementation head: `08da0e6ef0e10711bc1c341302bdec3b5daac312`; same PR #3/base, PR #2 unmerged, no topology changes.

## Previous summaries

# Task003A handoff update — 2026-10-12

- **Added:** owner-authorized current-branch startup, architecture pre-review, phased development and acceptance matrix in the handoff.
- **Modified:** AGENTS.md, CURRENT_TASK.md, Task003A instruction/handoff, REVIEW_INBOX.md, REVIEW_FOR_OWNERS.md and this/test report's preparation notices.
- **Deleted:** no files; obsolete active new-branch approval wording replaced. Historical reviewer records preserved and labeled as history.
- **Behavior/numerical/protocol/config changes:** none; documentation only. Task003A is not implemented by this commit.
- **Git:** owner authorized implementation on existing `trae/agent-c3dfMx` / PR #3; base unchanged. PR #2 remains open/unmerged; no new branch/PR, merge, rebase, force-push or deletion.
- **Known issues:** absolute accuracy not established; previous hardware checks remain unclaimed. Baseline 214 passes are the prior developer report, not a new run.

## Previous change summaries

# Change summary — Task 002 (metric validation + joint rejection diagnostics)

## Added

- `src/stereo_pose/validation/` — checkerboard 3D metric validation:
  `metrics.py` (synthetic-ready metric math: spacing, scale error, plane fit,
  epipolar/reprojection, depth range), `report.py` (exclusive JSON persistence
  under `runtime/validation/` that never overwrites and never escapes the
  managed root), and package exports.
- `src/stereo_pose/diagnostics/joint_diagnostics.py` — pure, deterministic
  formatter for the per-joint diagnostic summary and aggregate footer.
- `models.py` — `JointRejection` and `FrameDiagnostics` dataclasses, plus the
  optional, internal `PoseFrame.diagnostics` field.
- `quality/scoring.py` — `RejectionReason` fine-grained terminal states,
  `classify_joint`, and `aggregate_bucket` mapping fine states to coarse v1.2
  buckets.
- `config.py` / `configs/default.json` / `configs/schemas/default.schema.json` —
  new `diagnostics` section (`enabled`, `every_n_frames`).
- `docs/validation/METRIC_VALIDATION.md` — validation procedure documentation.
- Tests: `test_joint_rejection.py`, `test_metric_validation.py`,
  `test_diagnostics_render.py`, `test_validation_report.py` (33 new tests).

## Modified

- `app/runner.py` — per-joint classification in the tracking loop; `D` hotkey
  toggles the diagnostic summary, `V` hotkey captures a single-frame metric
  validation; startup/overlay help text updated.
- `docs/architecture/ARCHITECTURE.md`, `docs/architecture/DATA_FLOW.md` — new
  `validation/` subsystem, fine-grained rejection path, and the
  `runtime/validation/` artifact.
- `README.md`, `README_先看我.txt`, `RUN_ME.py`, `RUN_ME.bat` — operator help
  updated with accurate `D`/`V` hotkeys and AUTO/SPACE calibration semantics.

## Deleted

- None.

## Behavior changes

- Tracking now classifies every selected joint into a single terminal state each
  frame; this is observability only, and does not change acceptance/rejection.
- `D` and `V` hotkeys are available in tracking mode.
- Metric validation reports are written under `runtime/validation/`, which is
  never removed by calibration-history cleanup.

## Numerical behavior changes

- None. Measurement thresholds, quality score, triangulation, filtering, and the
  v1.2 `rejected` aggregate counters are preserved. `accepted`, missing-pose, and
  no-calibration states map to no aggregate bucket, exactly matching the v1.2
  behavior of skipping the joint loop in those cases.

## Protocol/config changes

- `stereo_pose_3d/v1.2` output message unchanged.
- New optional `diagnostics` config section (defaults `enabled=false`,
  `every_n_frames=10`).
- New metric-validation report schema `stereo_pose_3d/metric_validation/v1`
  (internal, single-frame), stored separately from calibration artifacts.

## Known issues

- Metric validation is single-frame only (`sample_mode=single_frame`); a stable
  multi-frame aggregate was deferred to avoid unnecessary complexity. The report
  records `sample_mode` so the distinction is never hidden.
- Live-camera path was not executed in this environment (no cameras/model
  weights); the `D`/`V` hotkeys and report files were exercised via the
  deterministic tests and pure functions only. See `TEST_REPORT.md`.

## Review round 1 (PR #2 feedback)

### Added

- `validation/metrics.py` — `normalize_correspondence` (correspondence
  normalization choosing between `direct` and `reversed_180` orderings using
  aggregate rectified epipolar geometry), `_candidate_fit`, and
  `MetricValidationError`. The `MetricValidationResult` report gains a
  `corner_order_mode` field.
- Tests in `tests/unit/test_metric_validation.py`
  (`TestCorrespondenceNormalization`): direct selects direct, reversed right is
  corrected, implausible fails cleanly, and reversed input still recovers the
  expected 25 mm grid. `test_validation_report.py` now asserts
  `corner_order_mode` round-trips and is a required key.

### Modified

- `validation/metrics.py` — `compute_metric_validation` normalizes corner
  correspondence before triangulation and raises `MetricValidationError` when
  neither ordering is geometrically plausible.
- `validation/__init__.py` — exports `normalize_correspondence`,
  `MetricValidationError`, `MAX_PLAUSIBLE_MEAN_EPIPOLAR_PX`.
- `app/runner.py` — the `V` path catches `MetricValidationError` and reports
  failure instead of writing a misleading report.
- `docs/validation/METRIC_VALIDATION.md` — documents correspondence
  normalization, the `corner_order_mode` field, and the failure behavior.

### Behavior changes

- A checkerboard whose two detected corner orderings disagree by 180 degrees is
  now corrected to a consistent matching before triangulation; previously the
  positional pairing could create wrong correspondences and inflate the metric
  error.
- A capture whose correspondence is implausible under both orderings is rejected
  (validation failure) rather than emitting misleading 25 mm statistics.

### Numerical behavior changes

- None for the measured metrics on an already-consistent board. The new
  normalization is evidence-based (epipolar geometry) and records `corner_order_mode`;
  it never changes the spacing/plane/scale math. No v1.2 output or measurement
  threshold is affected.

## Task 002A — pre-test camera discovery & LEFT/RIGHT selection (owner request)

### Added

- `src/stereo_pose/capture/selection.py` — camera discovery, preview, and
  interactive LEFT/RIGHT selection: `discover_cameras` (bounded index probing,
  frame-delivering-only usability, sparse-index support), pure
  `CameraSelectionSession` state machine (number keys assign LEFT then RIGHT,
  distinct cameras only; `U` undo, `R` rescan, `ENTER` confirm, `Q`/`ESC`
  cancel), `render_canvas` (labeled live tiles: `CAM n` + LEFT green / RIGHT
  blue role tags + status/instruction bar), `save_camera_choice` (atomic
  temp-file + `os.replace` persistence preserving unrelated fields),
  `run_camera_selection` (full picker; releases every probe handle on every
  path), and `selection_requested` (launcher gating). All device/GUI access is
  injectable for hardware-free deterministic tests.
- `calibration/metadata.py` — `camera_identity_warnings`: compares the active
  calibration NPZ's recorded left/right indexes with the currently selected
  pair; warn-only, never deletes/rewrites the NPZ.
- Config `camera.selection` section (`startup_pick` default true,
  `probe_max_index` default 7, `first_frame_attempts` default 5) in
  `config.py` defaults + validation, `configs/default.json`, and
  `configs/schemas/default.schema.json`.
- CLI `--camera-pick` flag on `stereo_pose run` (opt-in; suppressed by explicit
  `--left-cam`/`--right-cam`).
- Tests: `tests/unit/test_camera_selection.py` (48 tests: discovery/assignment/
  rescan/error paths, handle release on every path, atomic + field-preserving
  config write, cancel-never-writes, malformed-config safety, CLI precedence,
  noninteractive gating, calibration identity warnings, fail-closed B1 +
  range B3).

### Modified

- `RUN_ME.py` — offers the picker before doctor/tracking when
  `selection_requested` (default on); this gate fails closed (cancel / failure
  aborts startup, no cameras opened); config reloaded after confirmation.
  `RUN_ME.bat` banner explains the selection step.
- `app/runner.py` — `--camera-pick` flag; `should_pick_cameras` precedence
  (explicit CLI indexes > `--camera-pick` > nothing); `--camera-pick` also
  fails closed on cancel/failure; startup and post-solve
  calibration compatibility reports now also surface camera-index identity
  warnings as a prominent banner.
- `tests/unit/test_cleanup.py::test_rejects_symlink_escape` — made
  deterministic: the symlink target's mtime is aged explicitly, because
  the candidate sort key `stat().st_mtime` follows the link and tied
  timestamps let directory order decide which file was "newest".
- `README_先看我.txt` (visual LEFT/RIGHT picking instructions + 3-camera
  manual acceptance checklist + calibration-identity reminder),
  `README.md`, `docs/architecture/DATA_FLOW.md` (camera-selection path,
  identity-warning behavior).

### Behavior changes

- `RUN_ME.bat` now opens the visual camera picker by default before tracking
  (`camera.selection.startup_pick: true`; disable via config or the
  `STEREO_POSE_NO_CAMERA_PICK` environment variable). Confirmed choices are
  persisted to the local config.json; cancellation leaves it unchanged.
  Cancelling or failing the picker fails closed: startup aborts instead of
  reusing possibly-stale indexes.
- Startup prints a prominent warning banner when the active calibration's
  recorded camera indexes differ from the selected pair (or cannot be
  verified). The warning is advisory: no calibration file is deleted,
  overwritten, or auto-invalidated.

### Numerical behavior changes

- None. No measurement thresholds, quality gates, filters, or v1.2 outputs
  changed.

## Review round 2 (PR #3 feedback)

### Behavior changes (B1 — fail closed)

- `RUN_ME.py` and `app/runner.py --camera-pick` no longer catch-and-continue
  on picker exception, and now treat a `None` (cancel / failed save) result as
  an abort: they exit `SystemExit(1)` without opening cameras or starting
  stereo tracking. Only a confirmed, persisted choice proceeds.

### Config changes (B3 — probe range)

- `camera.selection.probe_max_index` validation upper bound lowered from 63 to
  9 (matching the picker's single-digit number keys), in `config.py` and
  `configs/schemas/default.schema.json`. `configs/default.json` (7) unchanged.

### Artifacts (B2)

- Verified all round-1 claimed artifacts are committed; `TEST_REPORT.md`,
  `CHANGE_SUMMARY.md`, and `REVIEW_INBOX.md` updated to match the code and the
  181-test count.

### Tests

- `tests/unit/test_camera_selection.py`: `test_probe_max_index_boundary_accepted`
  (0 and 9 valid; B3) and `TestFailClosed` (4 tests asserting tracking never
  starts on CLI/RUN_ME cancel or failure; B1). Full suite: 181 passed.

## Task 002B — on-demand stereo snapshot + collapsible developer overlay (owner request)

### Added

- `src/stereo_pose/diagnostics/snapshot.py` — on-demand single paired-frame
  diagnostic snapshot (`S` hotkey): writes left/right raw PNGs, annotated
  PNGs (name + confidence labels), a `stereo_pose_3d/snapshot/v2`
  `manifest.json` (capture metadata, host timing with an explicit
  capture-only note for `pair_cycle_ms`, calibration provenance incl.
  SHA-256, per-keypoint pose observations, per-joint rectified geometry and
  rejection states), a self-contained `calibration_snapshot.npz`
  (K/D/R/P matrices, only when a calibration is active), and a `README.txt`.
  Schema v2 semantics: the RAW finite `uv`/`confidence` are always
  preserved — including Ultralytics zero placeholders — while usability is
  expressed by independent `missing`/`missing_reason`/`low_confidence`
  fields (round-1 B1). All writes are staged in a fresh `<name>.partial`
  directory and atomically renamed on completion; any failure deletes only
  that staging directory, so a failed save can never leave a half-written
  folder that looks like valid evidence (round-1 follow-up).
- `tools/inspect_snapshot.py` — offline epipolar replay from the saved raw
  keypoints + `calibration_snapshot.npz`: recomputes rectified uv / signed
  delta / epipolar error, cross-checks the stored signed deltas AND the
  stored rectified uv coordinates (`uv_ok` column), and reports structured
  exit codes: 0 = replayed and matched, 1 = replay impossible
  (missing/corrupt manifest, unsupported schema, missing/corrupt geometry,
  bad arguments), 2 = replayed but mismatches. Null/non-numeric stored
  values render as `n/a` mismatches instead of raising `TypeError`
  (round-1 B2). Requires only NumPy + OpenCV.
- Tests: `tests/unit/test_snapshot.py` — 29 deterministic tests (synthetic
  exact rectified geometry; no camera/torch/CUDA/weights).

### Modified

- `src/stereo_pose/app/runner.py` —
  - `S` hotkey saves a snapshot from the **already captured** `fl`/`fr`
    frames and the **already chosen** `pts_l`/`pts_r` keypoints — no second
    camera read, no second YOLO inference — and passes the runner's
    `keypoint_confidence` as the manifest's `confidence_threshold`.
  - `M` hotkey toggles the developer overlay (`build_menu_lines`):
    collapsed default shows cameras, calibration state, accepted joints,
    full-loop FPS, live alarms, and the `M: Developer tools` hint; expanded
    adds device, rejection counts, stereo RMS/epipolar/reprojection, host
    grab skew, One Euro internals, and the full hotkey row. Alarms are
    prepended in BOTH views (round-1 B4).
  - Overlay FPS now reports the measured **full-loop** rate (capture +
    inference + triangulation + publish + render + waitKey, EMA-smoothed);
    the capture-only `pair_cycle_ms` is displayed separately as
    `grab=NNms` in the expanded menu and documented as capture-only in the
    manifest (round-1 B4: 1000/pair_cycle_ms previously overstated the
    real frame rate).
- `README.md`, `README_先看我.txt` — S/M hotkey documentation, snapshot
  folder layout, offline replay usage (Chinese + English).
- `REVIEW_INBOX.md`, `TEST_REPORT.md`, PR #3 body — review-handoff
  artifacts updated for round 1 (round-1 B3).

### Behavior changes

- New hotkeys `S` (snapshot) and `M` (developer overlay toggle) in tracking
  mode; all existing hotkeys unchanged. Snapshot folders are written under
  `runtime/diagnostics/snapshots/` only, never overwrite prior snapshots
  or calibrations, and are never removed by calibration-history cleanup.
- The tracking overlay FPS is now a measured end-to-end value instead of
  the capture-only pair cycle; live alarms remain visible with the
  developer overlay expanded.

### Numerical behavior changes

- None. No camera geometry, pose association, quality threshold, 3 px
  epipolar gate, v1.2 protocol field, or Task 003 world-coordinate work was
  touched. The snapshot only records what the live loop already computed.

### Known issues

- The live `S`/`M` paths were NOT exercised on real hardware in this
  environment (no cameras/model weights); they are covered by the 33
  deterministic tests (injected synthetic frames/poses/geometry). Real-rig
  owner acceptance is still pending — see TEST_REPORT.md and
  REVIEW_INBOX.md.

### Review round 2 (B5 — real distortion arrays)

- `tools/inspect_snapshot.py::_load_calibration` no longer requires a 1-D
  distribution vector: it now accepts the `(1, N)` row vector (and `(N, 1)`
  column vector) that real `cv2.calibrateCamera` / `cv2.stereoCalibrate`
  produce in `calibration/collection.py`, normalizing accepted row/column
  vectors to a flat 1-D vector before `cv2.undistortPoints`. A genuine 2-D
  matrix (`(2, 5)`) is still rejected with exit 1. No calibration file,
  geometry, or quality threshold was changed — the fix is confined to the
  offline replay tool.
- Tests: `TestRealOpenCVDistortionShape` in `tests/unit/test_snapshot.py`
  (`(1,5)` and `(5,1)` each round-trip the full snapshot-write → offline-replay
  path with exit 0, asserting the saved NPZ preserved the real distortion
  shape; flat `(5,)` still replays; `(2,5)` still rejected). Full suite
  grew from 210 to 214 tests.

---

# Change summary — Task 001

## Added

- `pyproject.toml` — packaging (src layout), minimal deps, optional `live`/`dev` extras.
- `src/stereo_pose/` formal package with subsystem boundaries:
  `capture`, `calibration`, `pose`, `geometry`, `filtering`, `quality`,
  `coordinates`, `outputs`, `diagnostics`, `persistence`, `app`.
- `src/stereo_pose/models.py` — typed dataclasses (StereoFramePair, FrameTiming,
  Joint2DObservation, RawJoint3D, JointQuality, FilteredJoint3D,
  StereoCalibrationMetadata, CoordinateTransformMetadata, PoseFrame).
- `src/stereo_pose/config.py` — defaults, deep merge, in-process validation.
- `configs/default.json` and `configs/schemas/default.schema.json`.
- `runtime/` managed roots (`calibrations`, `sessions`, `logs`, `captures`).
- `tests/` — 63 deterministic unit/regression/integration tests.
- `python -m stereo_pose doctor` offline health check.
- Docs: `README.md`, `docs/architecture/ARCHITECTURE.md`,
  `docs/architecture/DATA_FLOW.md`, `docs/protocols/POSE_MESSAGE_V1.md`,
  `docs/calibration/STEREO_CALIBRATION.md`, `MIGRATION_NOTES.md`.

## Modified

- Root `README.md` — formal package layout, install/run/test instructions.
- (Reference untouched — preserved under `reference/v1_2/`.)

## Deleted

- None.

## Behavior changes

- `pose/estimator.py` imports `ultralytics` lazily; package import no longer
  requires torch/ultralytics. Constructing `PoseEstimator` without the package
  raises a clear `ImportError`.
- `geometry.StereoTriangulator` now also accepts a mapping of matrices in
  addition to an NPZ path (enables synthetic geometry tests).

## Numerical behavior changes

- None. Triangulation, epipolar/reprojection metrics, One Euro filter, speed
  gate, quality score, readiness, and robust-prune logic are preserved. Synthetic
  stereo geometry is verified by regression test to recover known 3D points.

## Protocol/config changes

- v1.2 output message unchanged (`stereo_pose_3d/v1.2`; fields/units preserved).
- Config defaults for `calibration_dir` → `runtime/calibrations` and
  `session_dir` → `runtime/sessions`; added `runtime.log_dir`.
- Calibration NPZ gains `_schema_version` metadata field.

## Known issues

- The interactive calibration/tracking app still uses `print()` for console UX;
  structured logging is currently limited to the diagnostics subsystem. No
  functional impact.
- Live-camera path was not executed in this environment (no cameras/model
  weights); see `TEST_REPORT.md` untested hardware paths.
- `cv2.undistortPoints` returns `float32` rectified UV coordinates (unchanged
  from reference), introducing negligible rounding on rectified pixel positions.

## Review round 1 (PR #1 feedback)

### Added

- `persistence/paths.py` — `auto/` / `saved/` managed subdirectory helpers.
- `persistence/promote.py` — `promote_calibration` (copies a generated artifact
  into `saved/` and writes a `*.meta.json` sidecar with name / provenance /
  notes / original path / SHA-256) and `library_meta_path`.
- `calibration.metadata.validate_calibration_compatibility` — returns
  resolution / board / FPS mismatch warnings for the live load path.
- `RuntimeCalibration.set_camera_context` and `StereoCalibrationMetadata` camera
  fields (left/right index, backend, requested/actual resolution and FPS).
- Config keys `camera.fourcc`, `camera.buffer_size`, `runtime.root` (schema +
  validation), wired into `open_camera` and cleanup.
- Tests: `test_promote.py`, `test_calibration_metadata.py`, `test_camera.py`;
  rewrote `test_cleanup.py` and `test_calibration_selection.py`; extended
  `test_config.py`. Suite grew from 63 to 88 tests.

### Modified

- `persistence/cleanup.py` — trusted-runtime-root guard; deletes only `auto/`
  and the session area, never `saved/`; raises `CleanupSafetyError` on
  out-of-bound paths; bails if >10000 items would be removed.
- `calibration/collection.py` — new solves land in `auto/` and embed camera
  context metadata.
- `calibration/selection.py` — prefers `auto/`, ignores `saved/` unless explicit.
- `app/runner.py` — `P` hotkey pins the active calibration; startup
  compatibility report; passes `runtime.root` to cleanup; fourcc/buffer_size from
  config; restored `readiness < recommended_readiness` pre-solve warning.
- `diagnostics/doctor.py` — reports `auto` / `saved` / `legacy` calibration counts.

### Behavior changes

- Calibration artifacts are now split into `auto/` (rolling, cleanup-managed)
  and `saved/` (pinned, never auto-deleted).
- Cleanup requires resolved paths to be inside a trusted runtime root.
- Camera `fourcc` and `buffer_size` are configurable (defaults `MJPG` / `1`
  preserved for backward compatibility).

### Numerical behavior changes

- None. Measurement math is unchanged; the new compatibility checks are
  warn-only and never reject a calibration.

## Review round 2 (PR #1 feedback)

### Modified

- `persistence/cleanup.py` — `runtime_root` is now a required parameter
  (omission is a `TypeError`, falsy value raises `CleanupSafetyError`), so the
  containment guard can no longer be bypassed. Deletion candidates are computed
  and checked against `_MAX_REMOVED_GUARD` *before* anything is removed.
- `calibration/selection.py` — `newest_calibration` now enforces strict order:
  explicit file → newest `auto/*.npz` → (only if `auto/` empty) newest legacy
  root `stereo_*.npz` → legacy `./stereo_calib.npz`. A newer legacy flat file
  can no longer override managed auto history.
- `persistence/promote.py` — destination created via exclusive creation
  (`open(..., "xb")`) with an incrementing counter; sidecar uses
  `open(..., "x")`. Same-name promotions can no longer overwrite a saved NPZ or
  its sidecar.
- `app/runner.py` — three `cleanup_project` call sites pass the now-mandatory
  `runtime_root`.

### Behavior changes

- Automatic cleanup is impossible without a trusted runtime root.
- Mass-deletion safety guard fires before any deletion, not after.
- Auto calibration history always wins over a newer legacy flat file.
- Promotion never overwrites an existing pinned artifact.

### Numerical behavior changes

- None. These are containment/selection/persistence safety fixes; measurement
  math is untouched.

### Tests

- Added `test_omitting_runtime_root_refuses_cleanup`,
  `test_none_runtime_root_refuses_before_deletion`,
  `test_over_limit_cleanup_aborts_before_deleting_anything`,
  `test_auto_beats_newer_legacy_flat_file`,
  `test_rapid_same_name_promotions_stay_distinct`. Suite grew from 88 to 93
  tests.
