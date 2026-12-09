"""Application cache and explicitly saved measurement packages."""
from __future__ import annotations

import json
import re
import shutil
import tempfile
import time
from datetime import datetime
from pathlib import Path


class ArtifactWorkspace:
    """Resolve old defaults at runtime while keeping explicit custom paths usable."""

    def __init__(self, cfg, config_path):
        self.base = Path(config_path).resolve().parent
        self.runtime = self._absolute(cfg["runtime"]["root"])
        self.cache = self.runtime / "cache"
        self.user = self._absolute(cfg["runtime"].get("user_data_dir", "用户数据"))
        self.calibrations = self.user / "标定"
        self.observations = self.user / "棋盘观测"

    def _absolute(self, path):
        return self.base / Path(path).expanduser()

    def configure(self, cfg):
        for section, key, old, new in (
            ("stereo", "calibration_dir", "runtime/calibrations", "calibrations"),
            ("calibration_runtime", "session_dir", "runtime/sessions", "sessions"),
            ("recording", "output_dir", "runtime/recordings", "recordings"),
            ("runtime", "log_dir", "runtime/logs", "logs"),
        ):
            path = Path(cfg[section][key])
            default_paths = (Path(old), Path("runtime/cache") / new)
            cfg[section][key] = str(self.cache / new if path in default_paths else self._absolute(path))
        cfg["runtime"]["root"] = str(self.runtime)
        if Path(cfg["world"]["reference_file"]) in (Path("runtime/world/reference_points.csv"),
                                                   Path("用户数据/参考坐标/控制点.csv")):
            cfg["world"]["reference_file"] = str(self.user / "参考坐标" / "控制点.csv")
        else:
            cfg["world"]["reference_file"] = str(self._absolute(cfg["world"]["reference_file"]))
        if cfg["stereo"].get("explicit_file"):
            cfg["stereo"]["explicit_file"] = str(self._absolute(cfg["stereo"]["explicit_file"]))

    def in_cache(self, path):
        return bool(path) and Path(path).resolve().is_relative_to(self.cache.resolve())

    def saved_calibrations(self):
        return self.calibrations.glob("*/双目标定.npz")

    @staticmethod
    def _name(text):
        return re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", str(text)).strip(" .")[:64] or "未命名"

    def archive(self, category, name, populate, *, created=None):
        """Publish a complete package in one directory rename."""
        parent = self.user / category
        parent.mkdir(parents=True, exist_ok=True)
        stamp = (created or datetime.now()).strftime("%Y-%m-%d %H-%M-%S")
        stem = f"{stamp} - {self._name(name)}"
        staging = Path(tempfile.mkdtemp(prefix=".正在保存-", dir=parent))
        try:
            populate(staging)
            serial = 1
            while True:
                suffix = f" - {serial}" if serial > 1 else ""
                destination = parent / (stem + suffix)
                if not destination.exists() and not destination.is_symlink():
                    try:
                        return staging.rename(destination)
                    except OSError:
                        if not destination.exists() and not destination.is_symlink():
                            raise
                serial += 1
        finally:
            if staging.exists():
                shutil.rmtree(staging)

    def save_calibration(self, source, name, *, created=None, include_sidecar=True):
        source = Path(source)

        def populate(folder):
            shutil.copy2(source, folder / "双目标定.npz")
            if not include_sidecar:
                return
            try:
                old_meta = source.with_suffix(".meta.json")
                if old_meta.is_file():
                    shutil.copy2(old_meta, folder / "标定说明.json")
            except OSError as error:
                print(f"[data] 标定说明未复制：{error}")
            report_file = source.with_suffix(".report.json")
            if report_file.is_file():
                try:
                    self._save_calibration_report(report_file, folder)
                except (OSError, ValueError, TypeError) as error:
                    print(f"[data] 标定报告未复制：{error}")

        return self.archive("标定", name, populate, created=created) / "双目标定.npz"

    def _save_calibration_report(self, report_file, folder):
        report = json.loads(report_file.read_text(encoding="utf-8"))
        for key, filename in (("mapping_plot_path", "畸变分布.png"),
                              ("observations_file", "棋盘观测.npz"),
                              ("fixed_target_report", "固定棋盘报告.json")):
            path = report.pop(key, None)
            if isinstance(path, str) and (self.in_cache(path) or
                    Path(path).resolve().is_relative_to(self.user.resolve())):
                if Path(path).is_file():
                    try:
                        shutil.copy2(path, folder / filename)
                        report[key] = filename
                    except OSError as error:
                        print(f"[data] {filename} 未复制：{error}")
        report["path"] = "双目标定.npz"
        report["report_path"] = "标定报告.json"
        (folder / "标定报告.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    def pending_recording(self, directory):
        candidates = []
        if not self.in_cache(directory):
            return None
        for path in Path(directory).glob("session_*"):
            if not (path / "joints.csv").is_file() or (path / ".exported").exists():
                continue
            try:
                manifest = path / "session.json"
                status = json.loads(manifest.read_text(encoding="utf-8")).get("status")
                if status in ("stopped", "error"):
                    candidates.append((path.stat().st_mtime, path))
            except (OSError, ValueError) as error:
                print(f"[data] 无法读取缓存录制 {path.name}：{error}")
        return max(candidates)[1] if candidates else None

    def mark_recording_saved(self, source):
        if self.in_cache(source):
            try:
                (Path(source) / ".exported").touch()
            except OSError as error:
                print(f"[data] 录制已保存，缓存记录标记失败：{error}")

    def save_observations(self, source, name):
        return self.archive("棋盘观测", name, lambda folder:
                            shutil.copy2(source, folder / "棋盘观测.npz"))

    def save_recording(self, source, name, *, created=None):
        def populate(folder):
            for old, new in (("joints.csv", "测量坐标.csv"), ("session.json", "录制信息.json")):
                path = Path(source) / old
                if path.is_file():
                    shutil.copy2(path, folder / new)
        return self.archive("录制", name, populate, created=created)

    def save_diagnostic(self, source, name, *, created=None):
        source = Path(source)

        def populate(folder):
            if source.is_dir():
                shutil.copytree(source, folder, dirs_exist_ok=True)
            else:
                shutil.copy2(source, folder / "棋盘尺寸报告.json")
        return self.archive("诊断", name, populate, created=created)

    def import_legacy(self):
        """Copy previously saved items once. Old paths stay valid for older versions."""
        from stereo_pose.calibration.package import atomic_json

        receipt = self.runtime / "legacy_imports.json"
        try:
            imported = json.loads(receipt.read_text(encoding="utf-8")) if receipt.exists() else {}
        except (OSError, ValueError) as error:
            print(f"[data] 无法读取旧版文件导入记录：{error}")
            return
        if not isinstance(imported, dict):
            print("[data] 旧版文件导入记录格式无效，原文件可继续打开。")
            return
        old_paths = (
            (self.runtime / "calibrations" / "saved", "*.npz", self.save_calibration, "旧版标定"),
            (self.runtime / "recordings", "session_*", self.save_recording, "旧版录制"),
            (self.runtime / "diagnostics" / "snapshots", "*", self.save_diagnostic, "旧版诊断快照"),
        )
        for root, pattern, save, name in old_paths:
            for path in sorted(root.glob(pattern)):
                key = str(path)
                if key in imported or path.is_symlink() or path.name.startswith("."):
                    continue
                if path.is_dir() and save == self.save_recording and not (path / "joints.csv").is_file():
                    continue
                try:
                    version = datetime.fromtimestamp(path.stat().st_mtime)
                    destination = save(path, name, created=version)
                    imported[key] = str(destination)
                    atomic_json(receipt, imported)
                except (OSError, ValueError) as error:
                    print(f"[data] 导入 {path.name} 失败：{error}")
        old_reference = self.runtime / "world" / "reference_points.csv"
        new_reference = self.user / "参考坐标" / "控制点.csv"
        if old_reference.is_file() and str(old_reference) not in imported:
            try:
                new_reference.parent.mkdir(parents=True, exist_ok=True)
                if not new_reference.exists():
                    shutil.copy2(old_reference, new_reference)
                imported[str(old_reference)] = str(new_reference)
                atomic_json(receipt, imported)
            except OSError as error:
                print(f"[data] 导入旧版控制点失败：{error}")

    def prune(self, days, protected=(), *, now=None):
        """Reclaim old application output. Only this version's cache is eligible."""
        cutoff = (time.time() if now is None else now) - float(days) * 86400
        cache = self.cache.resolve()
        if self.cache.is_symlink():
            return 0
        protected = [Path(path).resolve() for path in protected if path]
        removed = 0
        folders = ("calibrations/auto", "calibrations/saved", "sessions", "recordings",
                   "diagnostics/snapshots", "validation", "logs", "world")
        for relative in folders:
            parent = self.cache / relative
            if not parent.resolve().is_relative_to(cache) or not parent.is_dir():
                continue
            for artifact in parent.iterdir():
                if artifact.is_symlink():
                    continue
                resolved = artifact.resolve()
                if any(p.is_relative_to(resolved) or resolved.is_relative_to(p) for p in protected):
                    continue
                try:
                    children = artifact.rglob("*") if artifact.is_dir() else ()
                    newest = max((p.lstat().st_mtime for p in children), default=0)
                    if max(newest, artifact.lstat().st_mtime) >= cutoff:
                        continue
                    if artifact.is_dir():
                        shutil.rmtree(artifact)
                    else:
                        artifact.unlink()
                    removed += 1
                except OSError as error:
                    print(f"[cache] 无法清理 {artifact.name}：{error}")
        return removed
