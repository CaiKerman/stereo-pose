# Stereo Pose — 当前统一入口

- 源码运行：`RUN_ME.bat`（或 `python RUN_ME.py`），沿用已安装依赖的 Python 环境、本地模型、config.json、runtime。
- Windows 封装：`BUILD_LOCAL_EXE.bat`，构建机需要 Python 3.12 x64、构建依赖与本地 `yolo11n-pose.pt`。成功后分发完整 `dist/StereoPose/`，终端用户不需安装 Python。
- PyArmor 许可可用才尝试混淆；失败回退普通 PyInstaller 字节码包，`PACKAGING_MODE.txt` 明示实际模式，不保证加密。构建时执行无相机 CPU 推理检查。当前仅合并源码与构建脚本，尚未实际发布/验收 EXE。
- 旧标定不可用时仍可启动并 C/R 重新标定；不自动用不同几何的同名文件替换，测量一致性检查保留。L 可主动选择文件，W 可重新配准。
- 下方各阶段文档中的“保持 PR 开放/不合并”属于历史交付记录，本轮由所有者明确授权集成，不再作为禁止合并的现行要求。

## Task005 responsive Chinese desktop interface (2026-10-14)

`feat/005-responsive-desktop-ui` adds an optional native desktop presentation:
resizable/DPI-aware initial sizing, aspect-preserving paired images, wrapping
context buttons, scrollable XYZ/guidance/diagnostics and an in-window world
reference form. Buttons dispatch the existing actions; fit/zero/save/activation,
capture stability, math, recording and wire semantics remain unchanged.
Tk is an optional standard Python component; missing Tk falls back to resizable
OpenCV. No runtime install/download or config rewrite. `STEREO_POSE_UI=opencv`
selects compatibility mode; direct module CLI also accepts `--ui opencv`.
Keep local config/runtime/model and run RUN_ME in the same working environment.
See [Chinese operator guide](README_先看我.txt), [scope](docs/instructions/005_RESPONSIVE_DESKTOP_UI.md)
and [verification/limits](TEST_REPORT.md). Existing PR topology stays unchanged.
Actual owner Windows/multi-monitor/camera acceptance remains pending.

## Task004 static-board auto capture repair (2026-10-13)

`fix/004-calibration-auto-capture` repairs the impossible 3-observations-in-.30s
gate at 5/2Hz, using real-time stable evidence and adaptive loss handling.
5px motion, .7s sampling interval and .12 diversity remain; coherent drift and
order jumps are rejected. Fixed poses capture once; new stopped poses capture
again. SPACE reuses current detections and retains force/duplicate warning.
New panel distinguishes detection shortage, movement, interval and repeated pose
and reports actual calibration detection Hz instead of tracking FPS.

Old configs merge `stable_loss_grace_s=1.25` automatically. Retain local
config/runtime/model; use RUN_ME -> C -> hold full board 2–3s -> move/hold again.
C returns without changing active NPZ; no R solve needed for this short test.
Details: [capture contract](docs/instructions/004_CALIBRATION_AUTO_CAPTURE.md).
Existing world/default XYZ/NPZ/CSV, solver/triangulation and hotkeys are preserved.
Owner hardware acceptance and reported RMS=3.2548 cause remain unconfirmed.

## Parent Task003B default camera midpoint (2026-10-12)

Startup readiness rechecked 2026-10-13: configured model path is honored;
UTF-8 BOM configs load/save; moved explicit calibration selection is recovered
only from an identical stored SHA-256 in the managed calibration directory;
startup exceptions release opened cameras/publishers, and headless OpenCV is
diagnosed before the picker. See the latest TEST_REPORT.md and Chinese guide.
For the quickest update, replace code in the working project folder, retaining
local config.json, runtime/ and the configured model. GitHub ZIP excludes those
private/local assets. Use the same working Python environment and RUN_ME.bat.

On `feat/003b-default-camera-midpoint`, live eye/joint XYZ and CSV default to
`camera_midpoint` whenever a valid stereo artifact exists without a valid saved
W/zero registration. Optical-center midpoint = (0,0,0); +X forward/away from
cameras, +Y right camera -> left camera, +Z up **assuming level, upright cameras**.
The UI states `DEFAULT: CAMERA MIDPOINT` and the mounting assumption. Stereo
geometry cannot measure absolute gravity; use W for a physically aligned frame.
Valid saved W takes priority. Restart recomputes the default, cancelled W retains
it, zero-only preserves its axes/assumption and new C/R stereo solve derives a
new default. Original NPZ and legacy v1.2 camera fields are preserved.
See [Task003B contract](docs/instructions/003B_DEFAULT_CAMERA_MIDPOINT.md) and
[TEST_REPORT.md](TEST_REPORT.md). New PR targets `trae/agent-c3dfMx`;
original PR #2/#3 remain unchanged and unmerged.

## Parent Task003A P0 delivery (2026-10-12)

World/relative-origin alignment, immutable stereo+world NPZ with exact activation/restart, live eye/selected-joint XYZ and manual T CSV at nominal 5Hz are implemented on the existing `trae/agent-c3dfMx` / PR #3.
No merges or PR-base changes. Preserve local config/runtime/model when updating code; old config merges new defaults.
Press W -> edit real reference XYZ CSV -> R fit -> verify physical axes -> U up confirmation -> Enter save/activate. Z selects first-point origin-only mode; T starts/stops CSV, default OFF.
See [operator/NPZ/CSV contract](docs/protocols/WORLD_NPZ_CSV_V1.md), Chinese `README_先看我.txt`, and [actual test report](TEST_REPORT.md).
Full deterministic suite: 261 methods + 26 subtests; Windows/physical camera/YOLO acceptance and absolute accuracy are not certified. P1/P2 excluded. Legacy v1.2 remains camera coordinates and original joint/statistic semantics.

# stereo-pose

Stereo-camera 3D human pose measurement and calibration system.

The proof-of-concept stereo pipeline (v1.2) is validated and preserved under
[`reference/v1_2/`](reference/v1_2/). The repository is now entering formal
engineering; the formal implementation lives under [`src/stereo_pose/`](src/stereo_pose/).

## Project status

Current work is always declared in [CURRENT_TASK.md](CURRENT_TASK.md).

- Task 001 (baseline freeze + engineering foundation) — see
  [docs/instructions/001_BASELINE_ENGINEERING.md](docs/instructions/001_BASELINE_ENGINEERING.md).
- Task 002 (metric validation + joint rejection diagnostics) — see
  [docs/instructions/002_METRIC_VALIDATION_DIAGNOSTICS.md](docs/instructions/002_METRIC_VALIDATION_DIAGNOSTICS.md).

## For coding agents

Before changing any file:

1. Read [AGENTS.md](AGENTS.md).
2. Read [CURRENT_TASK.md](CURRENT_TASK.md).
3. Read the instruction linked by the current task.
4. Work only on the task branch named there.
5. Do **not** commit directly to `main`.
6. Finish by updating the review artifacts required by `AGENTS.md` and opening/updating a pull request.

## Repository layout

```text
stereo-pose/
├─ AGENTS.md                 # repo-wide agent contract
├─ CURRENT_TASK.md           # active task declaration
├─ pyproject.toml            # packaging (src layout)
├─ configs/
│  ├─ default.json           # validated default configuration
│  └─ schemas/default.schema.json
├─ src/stereo_pose/          # formal implementation
│  ├─ capture/               # camera acquisition
│  ├─ calibration/           # collection, solver, selection, metadata
│  ├─ pose/                  # pose inference + device resolution
│  ├─ geometry/              # rectified triangulation
│  ├─ filtering/             # One Euro smoothing
│  ├─ quality/               # measurement quality gates
│  ├─ coordinates/           # rigid transform scaffold
│  ├─ outputs/               # publishers + v1 message adapter
│  ├─ diagnostics/           # logging + offline doctor
│  ├─ persistence/           # runtime artifact cleanup + save/promote library
│  └─ app/                   # live pipeline orchestration
├─ tests/                    # unit + regression + integration
├─ runtime/                  # managed runtime artifacts (gitignored)
└─ reference/v1_2/           # immutable validated PoC baseline
```

## Installing and running

The core package needs only NumPy and OpenCV. Install:

```bash
pip install -e .
```

For live-camera pose inference, also install the optional dependency set
(ultralytics + torch):

```bash
pip install -e .[live]
```

### Offline doctor

Check environment health without network, cameras, CUDA, or model weights:

```bash
python -m stereo_pose doctor
```

### Runtime

Put a local pose model (e.g. `yolo11n-pose.pt`) at the path configured in
`config.pose.model`, then run the live pipeline:

```bash
python -m stereo_pose run --config config.json
```

The bundled `RUN_ME.bat`/`RUN_ME.py` launcher first opens an interactive
camera-selection window (discover → live preview → assign LEFT/RIGHT by
number keys; `camera.selection.startup_pick`, default true) so the operator
can visually pick the two physical cameras without editing config.json. The
confirmed choice is atomically persisted to the local config; cancelling
leaves it untouched. From the CLI the picker is opt-in via
`python -m stereo_pose run --camera-pick` (explicit `--left-cam`/`--right-cam`
select dual-device capture and take precedence over the picker). The environment
variable `STEREO_POSE_NO_CAMERA_PICK` force-disables the startup picker.

For a stereo module that delivers both views as one side-by-side video stream,
press **B** in the camera picker. The only available camera is preselected.
If several are shown, choose the module's number. Use **X** to swap the
views if needed. Press **Enter** or **Space**, or click **Start**, to confirm.
The config stores
`camera.mode = "side_by_side"` and `camera.side_by_side.index` / `swap`.
These settings can also be used directly without the picker. `camera.width`
and `height` request the size of the combined stream in this mode.
The tracking console prints the actual combined and per-eye sizes.
Run a new stereo calibration for the module and repeat world alignment as
needed. Each decoded frame supplies both views. Sensor exposure synchronization
depends on the module.

Run-time generated artifacts (calibrations, sessions, logs, captures) stay
under `runtime/` and are not committed.

### Tracking hotkeys and on-demand snapshots

During tracking, `S` saves a single paired-frame diagnostic snapshot into
`runtime/diagnostics/snapshots/<timestamp>/`: left/right raw PNGs, annotated
PNGs (keypoint name + confidence), a versioned `manifest.json`
(`stereo_pose_3d/snapshot/v2`) that always preserves the RAW observed
keypoint uv/confidence (including zero-confidence placeholders) and marks
usability separately (`missing`/`missing_reason`/`low_confidence`), plus a
self-contained `calibration_snapshot.npz` when a calibration is active. The
snapshot reuses the already-captured frames and the already-completed pose
inference — no second camera read, no second YOLO pass. Writes are staged in
a `.partial` directory and atomically renamed, so a failed save can never
leave a half-written folder. Replay the epipolar evidence offline with
`python tools/inspect_snapshot.py <snapshot_dir>` (NumPy + OpenCV only; exit
0 = matched, 1 = replay impossible, 2 = stored values mismatch). `M`
toggles the developer overlay: the collapsed default keeps the display
uncluttered (cameras, calibration state, accepted joints, full-loop FPS,
live warnings); the expanded view adds rejection counts, stereo
RMS/epipolar/reprojection, host grab skew, One Euro internals, the
capture-only grab period, and the full hotkey row. Live warnings are always
shown in both views, and the reported FPS is the measured end-to-end loop
rate, not the camera capture cycle.

Snapshot folders contain human imagery — never commit or upload them.

## Running tests

```bash
python -m unittest discover -s tests -t .
```

The `src/` package must be importable for the tests; install it first
(`pip install -e .`) or run with `PYTHONPATH=src`. `python -m pytest` runs the
same suite out of the box (pytest auto-detects the `src` layout).

All deterministic tests run without webcams, CUDA, or model weights.

## Core product scope

- dual-camera acquisition and diagnostics;
- stereo calibration and runtime recalibration;
- human 2D pose detection;
- metric 3D triangulation;
- geometry quality control;
- temporal smoothing/noise reduction;
- world-coordinate alignment;
- configurable output interfaces;
- visualization and diagnostics;
- user-friendly desktop UI;
- Unreal Engine integration.

## Important coordinate convention

Legacy JSONL/UDP v1.2 outputs **rectified-left-camera** coordinates.
Live readout/CSV uses valid saved W/relative registration, otherwise the default
camera-midpoint frame described above. A midpoint origin lies at optical-center
height, so the floor is generally at negative Z. W can instead define a true
ground frame (`Z=0` on ground, physically confirmed +Z up, owner-defined X/Y).

## Documentation

- [docs/architecture/ARCHITECTURE.md](docs/architecture/ARCHITECTURE.md) — modules and boundaries
- [docs/architecture/DATA_FLOW.md](docs/architecture/DATA_FLOW.md) — pipeline data flow
- [docs/protocols/POSE_MESSAGE_V1.md](docs/protocols/POSE_MESSAGE_V1.md) — output message contract
- [docs/calibration/STEREO_CALIBRATION.md](docs/calibration/STEREO_CALIBRATION.md) — calibration artifact + policy
- [docs/validation/METRIC_VALIDATION.md](docs/validation/METRIC_VALIDATION.md) — checkerboard 3D metric validation procedure
- [MIGRATION_NOTES.md](MIGRATION_NOTES.md) — v1.2 → formal migration notes

## Collaboration

The repository is the source of truth shared by the owner, architecture/review
agent, and implementation agents. See [docs/agent/WORKFLOW.md](docs/agent/WORKFLOW.md).
