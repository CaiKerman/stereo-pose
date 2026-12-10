Stereo Pose - Windows x64 packaging (build script, not a released EXE)

Source launch: RUN_ME.pyw uses the existing Python environment and local model.
StereoPose.exe runs as a Windows GUI application. The startup log is
runtime/cache/logs/desktop.log.
Build: put your existing yolo11n-pose.pt in the repository root, then run
BUILD_LOCAL_EXE.bat on Windows with Python 3.12 x64 and build dependency access.
Distribute the entire dist/StereoPose folder, not just StereoPose.exe.
The pack includes Python, OpenCV, PyTorch and Ultralytics; Windows hardware,
driver and GPU compatibility must still be verified. CUDA 12.8 build; CPU possible.
No runtime install/download, activation key, machine binding or expiry.
The configuration, NPZ calibration and model weights remain editable.
PyArmor is attempted at build time. Its trial can fail; fallback is ordinary
PyInstaller bytecode, explicitly NOT encryption/obfuscation. Check PACKAGING_MODE.txt.
The build executes a camera-free import/model/CPU inference smoke test before
reporting success. Prior complete dist is moved to build/portable_previous_*,
restored on failure and retained after success. User data is copied into the new package. Do not delete it without backup.
No Windows build or new hardware validation was performed in the integration review.
