"""Tiny1-B measurement workbench. Start offline; never open a device by default."""
import copy
import json
import os
import shutil
import sys
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path
import numpy as np

from .analysis import (
    EmissivityModel,
    LINE_COLORS,
    ROI_COLORS,
    SPOT_COLORS,
    apply_isotherm_rgb,
    auto_bounds,
    delta_to_unit,
    export_frame_csv,
    fmt_delta,
    fmt_temp,
    from_unit,
    heating_rate,
    isotherm_mask,
    roi_stats,
    sample_line,
    temp_histogram,
    to_unit,
    transform_rgb,
)
from . import default_capture_dir
from .canvas import Canvas
from .control_panel import DeviceControls
from .qt_binding import C, G, Q, QColor, QFont, QImage, QLinearGradient, QPainter, QPen, QProcess, QRect, QThread, QTimer, Qt, Signal
from .recorder_mp4 import CurveRecorder, Mp4Recorder, render_record_frame
from .report import fonts, frame_image
from .silver import CSS, INK, RED, TEAL, SilverMenu, button, card, glyph, icon, label, row
from .thermal import ENHANCE_MODES, Enhance, PALETTES, palette
from .ui import build
import tiny1b
from tiny1b import Camera as SDKCamera, CompressedRecorder, Recorder, Sequence
from tiny1b.diagnostics import error_reason, events
from tiny1b.experimental import ControlSession
from tiny1b.frames import H, W, deg, matrix, state
import pyqtgraph as pg

# In frozen PyInstaller builds keep writable logs/captures beside the .exe.
ROOT = (
    Path(sys.executable).resolve().parent
    if getattr(sys, 'frozen', False)
    else Path(__file__).resolve().parent.parent
)


def readback_summary(output):
    """Show a snapshot only if the script also verified unsharing."""
    lines = [s.strip() for s in output.splitlines() if s.strip()]
    if len(lines) != 2 or lines[-1] != 'USB/IP cleanup verified: not shared.':
        raise ValueError('Unconfirmed USB/IP cleanup')
    report = json.loads(lines[0])
    samples = report['samples']
    if (report.get('consistent_and_plausible') is not True or len(samples) != 2
            or samples[0] != samples[1]):
        raise ValueError('Invalid samples')
    sample = samples[0]
    auto, lo, hi, gain = (sample[k] for k in ('auto_raw', 'minimum_raw', 'maximum_raw', 'gain_raw'))
    if (not all(type(x) is int for x in (auto, lo, hi, gain)) or auto not in (0, 1)
            or gain not in (0, 1) or not 0 < lo <= hi < 255):
        raise ValueError('Unrecognised fields')
    stamp = datetime.fromisoformat(report['time']).strftime('%H:%M:%S')
    return (f'读取时间  {stamp}    ·    两次读数一致\n\n'
            f'自动校正      {"开启" if auto else "关闭"}\n'
            f'最短间隔      {lo} 秒\n最长间隔      {hi} 秒\n'
            f'增益标志      {gain}（原始值）\n\n'
            '间隔按同系列应用的秒数显示。临时共享已撤销。')


def _clear_layout(lay):
    while lay.count():
        item = lay.takeAt(0)
        w = item.widget()
        if w is not None:
            w.setParent(None)
            w.deleteLater()
        elif item.layout() is not None:
            _clear_layout(item.layout())


class Camera(QThread):
    error = Signal(str)
    controlState = Signal(str, dict)

    def __init__(self, native=False, backend='usbipd'):
        super().__init__()
        self.native = native
        self.backend = backend if native else 'uvc'
        self.session = (ControlSession(temporary_share=(backend != 'libusbk'), backend=backend)
                        if native else None)
        self.latest = deque(maxlen=8)
        self.lock = threading.Lock()
        self.rec = None
        self.logpath = None
        self.received = 0
        self.skipped = 0
        self.duplicates = 0

    def run(self):
        try:
            folder = ROOT / 'logs'
            folder.mkdir(exist_ok=True)
            self.logpath = folder / datetime.now().strftime('camera_%Y%m%d_%H%M%S_%f.log')
            with self.logpath.open('xb', buffering=0) as log:
                self.collect(log)
        except Exception as exc:
            if self.native or not self.isInterruptionRequested():
                if self.logpath:
                    try:
                        with self.logpath.open('a', encoding='utf-8') as f:
                            f.write(f'\n{datetime.now().isoformat()} {exc}\n')
                    except OSError:
                        pass
                self.error.emit(str(exc))

    def collect(self, log):
        def note(msg):
            log.write(f'{datetime.now().isoformat(timespec="milliseconds")} {msg}\n'.encode())

        def notify(event, values):
            note(f'{event} {values}')
            self.controlState.emit(event, values)

        start = group = None
        repeats = last_report = group_start = 0

        def publish(frame):
            nonlocal start, group, repeats, last_report, group_start
            if self.isInterruptionRequested():
                self.session.stop()
                return
            if start is None:
                start = frame.timestamp_ns
                note('first_frame')
            t = (frame.timestamp_ns - start) * 1e-9
            flag = frame.status.value
            if frame.delta_s > .1:
                note(f'arrival_gap={frame.delta_s:.3f}s')
            if flag != group:
                if group and repeats:
                    note(f'{group} count={repeats} span={t - group_start:.3f}s')
                group, group_start, repeats = flag, t, 0
            repeats += int(not frame.fresh)
            self.duplicates += int(flag in ('重复帧', '测温重复'))
            with self.lock:
                if self.rec:
                    self.rec.write(frame)
                self.received += 1
                self.skipped += int(len(self.latest) == self.latest.maxlen)
                self.latest.append((t, frame.data))
            if t - last_report >= 5:
                note(f'received={self.received} display_skips={self.skipped} state={flag}')
                last_report = t

        note('Tiny1-B 0BDA:3901 256x384 YUY2')
        if self.native:
            self.session.run(publish, notify)
            note(f'closed frames={self.received} skips={self.skipped} backend={self.backend}')
            return
        self.session = SDKCamera(stderr=log)
        try:
            with self.session as session:
                if self.isInterruptionRequested():
                    return
                for frame in session:
                    publish(frame)
        except (OSError, TimeoutError) as exc:
            if self.isInterruptionRequested():
                return
            end = datetime.now().astimezone()
            recent = events(15)
            for when, kind, _ in recent:
                note(f'PnP event={kind} time={when.isoformat()}')
            detached = any(kind == 1010 and abs((end - when).total_seconds()) < 12 for when, kind, _ in recent)
            reason = error_reason(self.logpath.read_text(encoding='utf-8', errors='replace'), self.received, detached)
            raise RuntimeError(
                f'{reason}\n{exc}\n已接收 {self.received} 帧，采集进程退出码 {self.session.returncode}。\n日志  {self.logpath}'
            ) from exc
        finally:
            note(f'end frames={self.received} exit={self.session.returncode} requested={self.isInterruptionRequested()}')

    def stop(self):
        self.requestInterruption()
        if self.session is not None:
            self.session.stop()
        self.wait()
        self.record(False)

    def record(self, start, *, fmt='t1b', folder=None, stem=None):
        with self.lock:
            if self.rec:
                rec, self.rec = self.rec, None
                rec.close()
            if start and fmt in ('t1b', 'dual', 'raw'):
                dest = Path(folder) if folder is not None else default_capture_dir(ROOT)
                if fmt == 'raw':
                    self.rec = Recorder(folder=dest, stem=stem)
                else:
                    self.rec = CompressedRecorder(folder=dest, stem=stem, temp_only=True)
                return self.rec.path
            return None


class Window(DeviceControls, Q.QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle('Tiny1-B   /   热成像分析仪')
        self.resize(1350, 910)
        self.camera = self.seq = None
        self.playing = False
        self.playSpeed = 1.0
        self.playStartTs = 0.0
        self.enh = Enhance()
        self.tool = 'pick'

        self.points = {'P1': (128, 96), 'P2': (96, 72)}
        self.spotMeta = {
            'P1': {'color': SPOT_COLORS[0], 'label': 'P1', 'emissivity': None},
            'P2': {'color': SPOT_COLORS[1], 'label': 'P2', 'emissivity': None},
        }
        self.rois = []
        self.lines = []
        self._roiLabels = {}
        self._lineLabels = {}
        self._hottestIdx = None
        self._overlayJsonPath = None

        self.marks = []
        self.rawTemp = None
        self.a = None
        self.refFrame = None
        self.histogram = None
        self.warning = ''
        self.hint = '打开 RAW 记录或连接 Tiny1-B'
        self.bounds = (20.0, 42.0)
        self.history = deque(maxlen=32)
        self.samples = deque(maxlen=18000)

        self.alarmActive = False
        self.alarmMessage = ''
        self._lastBeep = 0.0
        self._lastAlarmSnap = 0.0

        self.initControls(ROOT)
        self._initPrefs = self._loadPreferences()
        self.unit = self._initPrefs['unit']
        self.rot = self._initPrefs['rot']
        self.flipH = self._initPrefs['flip_h']
        self.flipV = self._initPrefs['flip_v']
        self.emissivity = self._initPrefs['emissivity']
        self.reflTempC = self._initPrefs['refl_temp_c']
        self.lastDir = self._initPrefs['last_dir']
        self.recFormat = self._initPrefs['rec_format']
        self.recCurve = self._initPrefs['rec_curve']
        self.recMp4Res = self._initPrefs['rec_mp4_res']
        self.recMp4Overlay = self._initPrefs['rec_mp4_overlay']
        self.recordDir = Path(self._initPrefs['rec_dir'])
        self._mp4Rec = None
        self._curveRec = None
        self._recBytesLastTick = -1
        self._lastRecStatusSec = -1
        self._lowDiskWarned = False

        self.recordStart = None
        self.framesSince = None
        self.uiScale = None
        build(self, Canvas)
        self.reset()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(15)
        records = sorted((ROOT / 'captures').glob('*_laptop.raw'))
        sample = ROOT / 'tests' / 'fixtures' / 'tiny1b_256x384_yuyv422_5frames.raw'
        bundled_sample = Path(getattr(sys, '_MEIPASS', ROOT)) / 'tests' / 'fixtures' / 'tiny1b_256x384_yuyv422_5frames.raw'
        if records:
            self.load(records[-1])
        elif sample.exists():
            self.load(sample)
        elif bundled_sample.exists():
            self.load(bundled_sample)
        else:
            self.exportBtn.setEnabled(False)

    # --- Backward-compatible roi property ---
    @property
    def roi(self):
        return self.rois[0]['rect'] if self.rois else None

    @roi.setter
    def roi(self, rect):
        if rect is None:
            self.rois = []
        elif self.rois:
            self.rois[0]['rect'] = tuple(map(int, rect))
        else:
            self.rois = [{'id': 'A1', 'rect': tuple(map(int, rect)), 'color': ROI_COLORS[0], 'label': 'A1', 'emissivity': None}]

    # --- Preferences ---
    def _loadPreferences(self):
        p = self.prefs
        def _str(k, d):
            v = p.value(k, d)
            return str(v) if v is not None else d
        def _float(k, d, lo, hi):
            try:
                v = float(p.value(k, d))
                return v if lo <= v <= hi else d
            except (TypeError, ValueError):
                return d
        def _int(k, d):
            try:
                return int(p.value(k, d))
            except (TypeError, ValueError):
                return d
        unit = _str('unit', '°C')
        if unit not in ('°C', '°F', 'K'):
            unit = '°C'
        pal = _str('palette', '铁红')
        if pal not in PALETTES:
            pal = '铁红'
        rot = _int('rot', 0) % 360 // 90 * 90
        rec_fmt = _str('rec_format', 't1b')
        if rec_fmt not in ('t1b', 'mp4', 'dual', 'raw'):
            rec_fmt = 't1b'
        rec_res = _str('rec_mp4_res', 'sr')
        if rec_res not in ('sr', 'raw'):
            rec_res = 'sr'
        enhance_mode = _str('enhance_mode', '自适应')
        if enhance_mode not in ENHANCE_MODES:
            enhance_mode = '自适应'
        def_cap = str(default_capture_dir(ROOT))
        return {
            'palette': pal,
            'enhance_mode': enhance_mode,
            'unit': unit,
            'span_mode': _str('span_mode', 'minmax'),
            'show_tag_values': p.value('show_tag_values', False, type=bool),
            'rot': rot,
            'flip_h': p.value('flip_h', False, type=bool),
            'flip_v': p.value('flip_v', False, type=bool),
            'emissivity': _float('emissivity', 1.0, 0.05, 1.0),
            'refl_temp_c': _float('refl_temp_c', 25.0, -40.0, 500.0),
            'last_dir': _str('last_dir', str(ROOT / 'captures')),
            'trend_window_s': _int('trend_window_s', 30),
            'rec_format': rec_fmt,
            'rec_curve': p.value('rec_curve', False, type=bool),
            'rec_mp4_res': rec_res,
            'rec_mp4_overlay': p.value('rec_mp4_overlay', True, type=bool),
            'rec_dir': _str('rec_dir', def_cap),
        }

    def baseEmissivity(self):
        if self.envData and self.envData.get('ems_raw'):
            return max(0.05, min(1.0, self.envData['ems_raw'] / 128.0))
        return 1.0

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if hasattr(self, 'inspector'):
            self.inspector.setFixedWidth(max(304, min(795, round(self.width() * .278))))
            scaleKey = round(max(1, min(self.width() / 1620, self.height() / 990, 1.55)), 1)
            if self.uiScale != scaleKey:
                from .silver import scaled_style
                self.uiScale = scaleKey
                self.setStyleSheet(scaled_style(self.width(), self.height()))
                for btn in (self.minBtn, self.maxBtn, self.closeBtn):
                    btn.setScale(scaleKey)
            small = self.height() < 805
            self.panel.layout().setContentsMargins(14, 10 if small else 16, 10, 10 if small else 16)
            self.panel.layout().setSpacing(3 if small else 6)

    # --- Tool & Target Management ---
    def chooseTool(self, key):
        self.tool = key
        for k, b in self.toolKeys.items():
            if k in ('pick', 'spot', 'roi', 'line'):
                b.setChecked(k == key or (k == 'roi' and key == 'A1'))
        for k, b in self.pointButtons.items():
            b.setChecked(k == key)
        self.view.update()

    def _nextId(self, prefix, existing, max_count):
        used = set(existing)
        for i in range(1, max_count + 1):
            cand = f'{prefix}{i}'
            if cand not in used:
                return cand
        return None

    def addSpotAt(self, xy, remember=True):
        if len(self.points) >= 5:
            return next(iter(self.points))
        key = self._nextId('P', self.points.keys(), 5)
        if not key:
            return next(iter(self.points))
        if remember:
            self.remember()
        idx = int(key[1:]) - 1
        self.points[key] = (int(xy[0]), int(xy[1]))
        self.spotMeta[key] = {'color': SPOT_COLORS[idx % len(SPOT_COLORS)], 'label': key, 'emissivity': None}
        self.rebuildInspectorTargets()
        self.chooseTool(key)
        self.rebuildPoints()
        return key

    def removeSpot(self, key):
        if key not in self.points or len(self.points) <= 1:
            return
        self.remember()
        self.points.pop(key, None)
        self.spotMeta.pop(key, None)
        if self.tool == key:
            self.tool = 'pick'
        self.rebuildInspectorTargets()
        self.rebuildPoints()

    def renameSpot(self, key):
        if key not in self.points:
            return
        cur = self.spotMeta.get(key, {}).get('label', key)
        text, ok = Q.QInputDialog.getText(self, '重命名测点', '名称：', text=cur)
        if ok and text.strip():
            self.spotMeta.setdefault(key, {})['label'] = text.strip()[:12]
            self.rebuildInspectorTargets()
            self.measure()

    def setSpotEmissivity(self, key):
        if key not in self.points:
            return
        cur = self.spotMeta.get(key, {}).get('emissivity')
        val, ok = Q.QInputDialog.getDouble(
            self, f'{key} 独立发射率', 'ε（0.05–1.00，设为全局值请点取消后恢复）：',
            float(cur if cur is not None else self.emissivity), 0.05, 1.00, 2,
        )
        if ok:
            self.spotMeta.setdefault(key, {})['emissivity'] = float(val)
            self.measure()

    def beginNewRoi(self, rect):
        rid = self._nextId('A', [r['id'] for r in self.rois], 5)
        if rid is None:
            idx = len(self.rois) - 1
            self.rois[idx]['rect'] = rect
            self.rebuildInspectorTargets()
            return idx
        ci = int(rid[1:]) - 1
        self.rois.append({'id': rid, 'rect': rect, 'color': ROI_COLORS[ci % len(ROI_COLORS)], 'label': rid, 'emissivity': None})
        self.rebuildInspectorTargets()
        return len(self.rois) - 1

    def removeRoi(self, idx):
        if 0 <= idx < len(self.rois):
            self.remember()
            self.rois.pop(idx)
            self.rebuildInspectorTargets()
            self.measure()

    def clearAreas(self):
        if not self.rois:
            return
        self.remember()
        self.rois.clear()
        self.rebuildInspectorTargets()
        self.measure()

    clearArea = clearAreas

    def beginNewLine(self, coords):
        lid = self._nextId('L', [l['id'] for l in self.lines], 3)
        if lid is None:
            idx = len(self.lines) - 1
            self.lines[idx]['coords'] = coords
            self.rebuildInspectorTargets()
            return idx
        ci = int(lid[1:]) - 1
        self.lines.append({'id': lid, 'coords': coords, 'color': LINE_COLORS[ci % len(LINE_COLORS)], 'label': lid})
        self.rebuildInspectorTargets()
        return len(self.lines) - 1

    def removeLine(self, idx):
        if 0 <= idx < len(self.lines):
            self.remember()
            self.lines.pop(idx)
            self.rebuildInspectorTargets()
            self.measure()
            self.updateProfilePlot()

    def clearLines(self):
        if not self.lines:
            return
        self.remember()
        self.lines.clear()
        self.rebuildInspectorTargets()
        self.measure()
        self.updateProfilePlot()

    def clearRoisAndLines(self):
        if not self.rois and not self.lines:
            return
        self.remember()
        self.rois.clear()
        self.lines.clear()
        self.rebuildInspectorTargets()
        self.measure()
        self.updateProfilePlot()

    def rebuildInspectorTargets(self):
        # Spots
        _clear_layout(self.spotsContainer)
        self.pointButtons = {}
        for k in ('P1', 'P2'):
            self.toolKeys.pop(k, None)
        for key in self.points:
            meta = self.spotMeta.get(key, {})
            col = meta.get('color', SPOT_COLORS[0])
            name_txt = meta.get('label', key)
            holder = Q.QHBoxLayout()
            holder.setSpacing(2)
            b = button('', lambda _, v=key: self.chooseTool(v), True, style='flat', tip='选中后在热图单击重新定位')
            b.setMinimumHeight(36)
            b.setChecked(self.tool == key)
            b.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            b.customContextMenuRequested.connect(lambda pos, _b=b, _k=key: self._spotContextMenu(_b.mapToGlobal(pos), _k))
            line = Q.QHBoxLayout(b)
            line.setContentsMargins(9, 2, 10, 2)
            val = label('—', 'number')
            self.values[key] = val
            ul = label(self.unit, 'meta')
            for widget in (glyph('record', 14, col), label(name_txt, 'bold'), None, val, ul):
                if widget is None:
                    line.addStretch()
                else:
                    widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
                    line.addWidget(widget)
            holder.addWidget(b, 1)
            if len(self.points) > 1 and key not in ('P1', 'P2'):
                rm = button('', lambda _, v=key: self.removeSpot(v), image='close', style='flat', tip=f'删除 {key}')
                rm.setFixedSize(24, 24)
                holder.addWidget(rm)
            self.spotsContainer.addLayout(holder)
            self.pointButtons[key] = b
            if key in ('P1', 'P2'):
                self.toolKeys[key] = b
        self.addSpotBtn.setEnabled(len(self.points) < 5)

        # ROIs
        _clear_layout(self.roisContainer)
        self._roiLabels = {}
        for idx, item in enumerate(self.rois):
            box, bl = card(False, 5)
            lbl_val = label('', 'meta')
            rm = button('', lambda _, i=idx: self.removeRoi(i), image='close', style='flat', tip=f"删除 {item['id']}")
            rm.setFixedSize(22, 22)
            row(bl, glyph('record', 12, item['color']), label(item['id'], 'bold'), None, rm, spacing=4)
            bl.addWidget(lbl_val)
            self.roisContainer.addWidget(box)
            self._roiLabels[item['id']] = lbl_val
        self.roisSection.setVisible(bool(self.rois))

        # Lines
        _clear_layout(self.linesContainer)
        self._lineLabels = {}
        for idx, item in enumerate(self.lines):
            lbl_val = label('', 'meta')
            focus_btn = button(item['id'], lambda: self.openProfileDock(), image='line', style='flat', tip='查看剖面曲线')
            rm = button('', lambda _, i=idx: self.removeLine(i), image='close', style='flat', tip=f"删除 {item['id']}")
            rm.setFixedSize(22, 22)
            row(self.linesContainer, glyph('record', 11, item['color']), focus_btn, lbl_val, None, rm, spacing=4)
            self._lineLabels[item['id']] = lbl_val
        self.linesSection.setVisible(bool(self.lines))

    def _spotContextMenu(self, global_pos, key):
        menu = SilverMenu(self)
        menu.addAction('重命名…').triggered.connect(lambda: self.renameSpot(key))
        menu.addAction('独立发射率…').triggered.connect(lambda: self.setSpotEmissivity(key))
        if len(self.points) > 1:
            menu.addSeparator()
            menu.addAction(f'删除 {key}').triggered.connect(lambda: self.removeSpot(key))
        menu.exec(global_pos)

    def remember(self):
        self.history.append((
            self.points.copy(),
            copy.deepcopy(self.spotMeta),
            copy.deepcopy(self.rois),
            copy.deepcopy(self.lines),
        ))
        self.undoBtn.setEnabled(True)

    def undo(self):
        if not self.history:
            return
        self.points, self.spotMeta, self.rois, self.lines = self.history.pop()
        self.undoBtn.setEnabled(bool(self.history))
        self.rebuildInspectorTargets()
        self.rebuildPoints()
        self.updateProfilePlot()

    def rebuildPoints(self):
        if self.seq and self.idx >= 0:
            self.seek(self.idx)
        else:
            self.resetGraph()
        self.measure()

    # --- Settings & Mode Callbacks ---
    def onPaletteChanged(self, *args):
        self.prefs.setValue('palette', self.pal.currentText())
        self.draw()

    def onEnhanceChanged(self, *args):
        self.prefs.setValue('enhance_mode', self.mode.currentData())
        self.draw()

    def onSpanModeChanged(self, *args):
        self.prefs.setValue('span_mode', self.autoMode.currentData())
        self.draw()

    def onTagValsToggled(self, checked):
        self.prefs.setValue('show_tag_values', bool(checked))
        self.view.update()

    def onTrendWindowChanged(self, *args):
        self.prefs.setValue('trend_window_s', int(self.trendWindow.currentData()))
        self.updatePlot()

    def onUnitChanged(self, *args):
        old_unit = self.unit
        new_unit = self.unitBox.currentData()
        if new_unit == old_unit or not new_unit:
            return
        self.unit = new_unit
        self.prefs.setValue('unit', new_unit)
        for ul in self.unitLabels:
            ul.setText(new_unit)
        # Convert temperature spinboxes cleanly
        for sp in (self.lo, self.hi, self.isoLo, self.isoHi, self.alarmThresh, self.reflSpin):
            sp.blockSignals(True)
            val_c = from_unit(sp.value(), old_unit)
            sp.setValue(float(to_unit(val_c, new_unit)))
            sp.blockSignals(False)
        for plt in (self.plot, self.profilePlot):
            plt.getAxis('left').setLabel(units=new_unit)
        self.rebuildInspectorTargets()
        self.measure()
        self.draw()
        self.updatePlot()
        self.updateProfilePlot()

    def lockCurrentSpan(self):
        lo_c, hi_c = self.bounds
        self.setManualBounds(lo_c, hi_c)

    def setManualBounds(self, lo_c, hi_c):
        if hi_c <= lo_c:
            hi_c = lo_c + 0.5
        self.auto.blockSignals(True)
        self.auto.setChecked(False)
        self.auto.blockSignals(False)
        for sp, val_c in ((self.lo, lo_c), (self.hi, hi_c)):
            sp.blockSignals(True)
            sp.setEnabled(True)
            sp.setValue(float(to_unit(val_c, self.unit)))
            sp.blockSignals(False)
        self.draw()

    def rotateCW(self):
        self.rot = (self.rot + 90) % 360
        self.prefs.setValue('rot', self.rot)
        self.view.fit()
        self.draw()

    def setFlipH(self, checked):
        self.flipH = bool(checked)
        self.prefs.setValue('flip_h', self.flipH)
        self.view.fit()
        self.draw()

    def setFlipV(self, checked):
        self.flipV = bool(checked)
        self.prefs.setValue('flip_v', self.flipV)
        self.view.fit()
        self.draw()

    def resetGeometry(self):
        self.rot = 0
        self.flipH = False
        self.flipV = False
        self.flipHAction.blockSignals(True)
        self.flipVAction.blockSignals(True)
        self.flipHAction.setChecked(False)
        self.flipVAction.setChecked(False)
        self.flipHAction.blockSignals(False)
        self.flipVAction.blockSignals(False)
        self.prefs.setValue('rot', 0)
        self.prefs.setValue('flip_h', False)
        self.prefs.setValue('flip_v', False)
        self.view.fit()
        self.draw()

    def onEmisPresetChanged(self, *args):
        val = self.emisPreset.currentData()
        if val is not None:
            self.emisSpin.setValue(float(val))

    def onEmissivityChanged(self, val):
        self.emissivity = float(val)
        self.emisLabel.setText(f'ε {self.emissivity:.2f}')
        self.prefs.setValue('emissivity', self.emissivity)
        self.recomputeEffectiveTemp()

    def onReflTempChanged(self, val):
        self.reflTempC = float(from_unit(val, self.unit))
        self.prefs.setValue('refl_temp_c', self.reflTempC)
        self.recomputeEffectiveTemp()

    def setRefDelta(self, enable):
        if enable and self.rawTemp is not None:
            base = EmissivityModel.convert_array(self.rawTemp, self.baseEmissivity(), self.emissivity, self.reflTempC)
            self.refFrame = base.copy()
            self.refDeltaBtn.setChecked(True)
            self.deltaBadge.show()
            self.statusBar().showMessage('已采集 ΔT 参考帧', 3000)
        else:
            self.refFrame = None
            self.refDeltaBtn.setChecked(False)
            self.deltaBadge.hide()
        self.recomputeEffectiveTemp()

    def onIsoChanged(self, *args):
        mode = self.isoMode.currentData()
        names = {'off': '关闭', 'above': '高温', 'below': '低温', 'band': '区间'}
        self.isoLabel.setText(names.get(mode, '关闭'))
        self.isoLo.setEnabled(mode != 'off')
        self.isoHi.setEnabled(mode == 'band')
        self.draw()

    def onAlarmConfigChanged(self, *args):
        on = self.alarmEnable.isChecked()
        self.alarmLabel.setText('启用' if on else '关闭')
        if not on:
            self.alarmActive = False
            self.alarmMessage = ''
        elif self.a is not None:
            self.checkAlarm()
        self.view.update()

    def recomputeEffectiveTemp(self):
        if self.rawTemp is None:
            return
        self.enh.history.clear()
        eff = EmissivityModel.convert_array(self.rawTemp, self.baseEmissivity(), self.emissivity, self.reflTempC)
        if self.refFrame is not None and self.refFrame.shape == eff.shape:
            eff = eff - self.refFrame
        self.a = eff
        self.present()

    # --- Analysis Dock ---
    def toggleTrend(self, show):
        self.trend.setVisible(show)
        self.trendBtn.setText('收起趋势 / 剖面' if show else '查看趋势 / 剖面')
        if show:
            self.split.setSizes([max(280, self.split.height() - 204), 196])
            self.updatePlot()
            self.updateProfilePlot()

    def setAnalysisTab(self, index):
        self.analysisStack.setCurrentIndex(index)
        self.trendModeBtn.setChecked(index == 0)
        self.profileModeBtn.setChecked(index == 1)
        is_trend = (index == 0)
        self.trendWindow.setVisible(is_trend)
        for cb in self.seriesChecks.values():
            cb.setVisible(is_trend)
        self.rateLabel.setVisible(is_trend)
        if is_trend:
            self.updatePlot()
        else:
            self.updateProfilePlot()

    def openProfileDock(self):
        if not self.trend.isVisible():
            self.trendBtn.setChecked(True)
            self.toggleTrend(True)
        self.setAnalysisTab(1)

    def toggleScale(self, show):
        self.rangeBox.setVisible(show)

    def resetGraph(self):
        self.samples = deque(maxlen=18000)
        for curve in self.curves:
            curve.clear()
        for curve in self.extraCurves.values():
            curve.clear()
        self.rateLabel.clear()

    def reset(self):
        self.displayRaw = None
        self.rawTemp = None
        self.prev = self.a = None
        self.idx = -1
        self.last = self.good = None
        self.histogram = None
        self.warning = ''
        self.alarmActive = False
        self.alarmMessage = ''
        self.view.im = None
        self.view.update()
        self.enh.history.clear()
        self.resetGraph()
        for k, v in self.values.items():
            v.setText('—')
        self.cursorRead.clear()
        self.info.clear()

    # --- Measurement & Rendering ---
    def _spot_temp_c(self, key):
        x, y = self.points[key]
        val = float(self.a[y, x])
        override = self.spotMeta.get(key, {}).get('emissivity')
        if override is not None and self.rawTemp is not None and self.refFrame is None:
            return EmissivityModel.convert_scalar(float(self.rawTemp[y, x]), self.baseEmissivity(), override, self.reflTempC)
        return val

    def measure(self):
        if self.a is None:
            return
        a = self.a
        self.marks = []
        for name, enabled, fn, color in [('H', self.high, np.argmax, '#ff6271'), ('L', self.low, np.argmin, '#44ffff')]:
            y, x = divmod(int(fn(a)), W)
            self.values[name].setText(fmt_temp(float(a[y, x]), self.unit))
            if enabled.isChecked():
                self.marks.append((name, (x, y), float(a[y, x]), color))
        self.values['span'].setText(f'{float(delta_to_unit(np.ptp(a), self.unit)):.1f}')

        keys = list(self.points.keys())
        for key in keys:
            x, y = self.points[key]
            val = self._spot_temp_c(key)
            if key in self.values:
                self.values[key].setText(fmt_temp(val, self.unit))
            color = self.spotMeta.get(key, {}).get('color', SPOT_COLORS[0])
            self.marks.append((key, (x, y), val, color))

        if 'P1' in self.points and 'P2' in self.points:
            self.deltaPairLabel.setText('P2 − P1')
            self.values['Δ'].setText(fmt_delta(self._spot_temp_c('P2') - self._spot_temp_c('P1'), self.unit))
        elif len(keys) >= 2:
            k0, k1 = keys[0], keys[1]
            self.deltaPairLabel.setText(f'{k1} − {k0}')
            self.values['Δ'].setText(fmt_delta(self._spot_temp_c(k1) - self._spot_temp_c(k0), self.unit))
        else:
            self.values['Δ'].setText('—')

        for item in self.rois:
            st = roi_stats(a, item['rect'])
            txt = (f"高 {fmt_temp(st['max'], self.unit)}  均 {fmt_temp(st['mean'], self.unit)}  "
                   f"低 {fmt_temp(st['min'], self.unit)}  Δ {float(delta_to_unit(st['span'], self.unit)):.1f}")
            lbl = self._roiLabels.get(item['id'])
            if lbl is not None:
                lbl.setText(txt)
            if item['id'] == 'A1':
                self.area.setText(txt)

        for item in self.lines:
            _, _, st = sample_line(a, item['coords'])
            lbl = self._lineLabels.get(item['id'])
            if lbl is not None:
                lbl.setText(f"高 {fmt_temp(st['max'], self.unit)}  低 {fmt_temp(st['min'], self.unit)}")

        if self.alarmEnable.isChecked():
            self.checkAlarm()
        self.view.update()

    def checkAlarm(self):
        if self.a is None or not self.alarmEnable.isChecked():
            self.alarmActive = False
            self.alarmMessage = ''
            return
        tgt = self.alarmTarget.currentData()
        cond = self.alarmCond.currentData()
        thresh_c = float(from_unit(self.alarmThresh.value(), self.unit))
        val_c = None
        if tgt == 'H':
            val_c = float(self.a.max())
        elif tgt == 'L':
            val_c = float(self.a.min())
        elif tgt == 'P1' and 'P1' in self.points:
            val_c = self._spot_temp_c('P1')
        elif tgt == 'A1' and self.rois:
            val_c = roi_stats(self.a, self.rois[0]['rect'])['max']
        if val_c is None:
            self.alarmActive = False
            self.alarmMessage = ''
            return
        triggered = (val_c > thresh_c) if cond == '>' else (val_c < thresh_c)
        self.alarmActive = triggered
        if triggered:
            self.alarmMessage = f"报警  ·  {tgt} {fmt_temp(val_c, self.unit)} {cond} {fmt_temp(thresh_c, self.unit)} {self.unit}"
            now = time.monotonic()
            if self.alarmBeep.isChecked() and now - self._lastBeep >= 2.0:
                self._lastBeep = now
                Q.QApplication.beep()
            if self.alarmAutoSnap.isChecked() and now - self._lastAlarmSnap >= 5.0 and self.view.im is not None:
                self._lastAlarmSnap = now
                self.snapshot()
        else:
            self.alarmMessage = ''

    def draw(self):
        auto = self.auto.isChecked()
        for box in (self.lo, self.hi):
            box.setEnabled(not auto)
        if self.a is None:
            return
        if auto:
            lo_c, hi_c = auto_bounds(self.a, self.autoMode.currentData())
            for c, v in [(self.lo, to_unit(lo_c, self.unit)), (self.hi, to_unit(hi_c, self.unit))]:
                c.blockSignals(True)
                c.setValue(float(v))
                c.blockSignals(False)
        else:
            lo_c = float(from_unit(self.lo.value(), self.unit))
            hi_c = float(from_unit(self.hi.value(), self.unit))
        if lo_c >= hi_c:
            self.info.setText('温区上限应高于下限')
            return
        self.bounds = (lo_c, hi_c)
        self.histogram = temp_histogram(self.a, lo_c, hi_c, 64)
        self.rangeLabel.setText(
            ('自动  ' if auto else '') + f'{to_unit(lo_c, self.unit):.1f}–{to_unit(hi_c, self.unit):.1f} {self.unit}'
        )
        try:
            y, msg = self.enh.render(self.a, lo_c, hi_c, self.mode.currentData())
        except Exception as exc:
            y, _ = self.enh.render(self.a, lo_c, hi_c, '原始')
            msg = '增强不可用，显示原始像素  ' + str(exc)[:65]

        rgb = palette(self.pal.currentText())[y]
        iso_mode = self.isoMode.currentData()
        if iso_mode != 'off':
            ilo = float(from_unit(self.isoLo.value(), self.unit))
            ihi = float(from_unit(self.isoHi.value(), self.unit))
            rgb = apply_isotherm_rgb(rgb, isotherm_mask(self.a, iso_mode, ilo, ihi))
        rgb = transform_rgb(rgb, self.rot, self.flipH, self.flipV)
        self.view.im = QImage(rgb.data, rgb.shape[1], rgb.shape[0], rgb.strides[0], QImage.Format.Format_RGB888).copy()
        self.info.setText(f'{msg}     /     {rgb.shape[1]} × {rgb.shape[0]}     /     {self.warning or "有效帧"}')
        if self._mp4Rec is not None and self.recordStart is not None:
            elapsed_s = max(0.0, time.monotonic() - self.recordStart)
            mp4_bytes = render_record_frame(
                self.view.im,
                self._mp4Rec.size,
                overlay=self.recMp4Overlay,
                palette_lut=palette(self.pal.currentText()),
                bounds=self.bounds,
                unit=self.unit,
                marks=self.marks,
                rois=self.rois,
                lines=self.lines,
                show_tag_values=self.showTagVals.isChecked(),
                rot=self.rot,
                flip_h=self.flipH,
                flip_v=self.flipV,
                elapsed_s=elapsed_s,
            )
            self._mp4Rec.push(elapsed_s, mp4_bytes)
        self.view.update()

    def accept(self, t, data, paint=True):
        dt = t - self.last if self.last is not None else 0
        flag = state(data, self.prev, dt)
        self.prev, self.last = data, t
        if flag != '正常':
            self.enh.history.clear()
        if dt > .1 and self.samples:
            self.samples.append((t - dt / 2, np.nan, np.nan, np.nan, np.nan))
        if flag in ('正常', '间断后'):
            if flag == '正常' and self.a is not None and not self.warning:
                self.enh.history.append(self.a)
            self.displayRaw = data
            self.rawTemp = deg(matrix(data))
            eff = EmissivityModel.convert_array(self.rawTemp, self.baseEmissivity(), self.emissivity, self.reflTempC)
            if self.refFrame is not None and self.refFrame.shape == eff.shape:
                eff = eff - self.refFrame
            self.a = eff
            self.good = t
            self.warning = ''
            p1 = self._spot_temp_c('P1') if 'P1' in self.points else np.nan
            p2 = self._spot_temp_c('P2') if 'P2' in self.points else np.nan
            self.samples.append((t, p1, p2, float(self.a.max()), float(self.a.min())))
            if self._curveRec is not None:
                spots_c = {k: self._spot_temp_c(k) for k in self.points}
                rois_c = {r['id']: roi_stats(self.a, r['rect']) for r in self.rois}
                self._curveRec.write_row(t, float(self.a.max()), float(self.a.min()), spots_c, rois_c)
        else:
            self.samples.append((t, np.nan, np.nan, np.nan, np.nan))
            desc = {'重复帧': 'USB 有帧，图像与温度均重复', '测温重复': '图像在更新，温度矩阵未变',
                    '平坦帧': '全图同值，测温暂不可用'}[flag]
            self.warning = f'{desc}   ·   保持上次读数   {t - self.good:.2f} s' if self.good is not None else '等待有效帧'
        if paint:
            self.present()

    def present(self):
        if self.a is None:
            self.hint = '正在等待有效测温数据'
            self.info.setText(self.warning)
            self.view.update()
            return
        self.measure()
        self.draw()
        if self.trend.isVisible():
            if self.analysisStack.currentIndex() == 0:
                self.updatePlot()
            else:
                self.updateProfilePlot()

    # --- Plotting ---
    def updatePlot(self):
        if not self.samples:
            self.rateLabel.clear()
            return
        data = np.array(self.samples, dtype=np.float64)
        win = int(self.trendWindow.currentData() or 0)
        if win > 0 and self.last is not None:
            mask = data[:, 0] >= (self.last - win)
            vis = data[mask]
            self.plot.setXRange(max(0.0, self.last - win), max(2.0, self.last), padding=0)
        else:
            vis = data
            self.plot.setXRange(float(data[0, 0]), max(2.0, float(data[-1, 0])), padding=0)

        for i, key in enumerate(('P1', 'P2')):
            if self.seriesChecks[key].isChecked():
                self.curves[i].setData(vis[:, 0], to_unit(vis[:, i + 1], self.unit), connect='finite')
            else:
                self.curves[i].clear()
        for idx, key in ((3, 'H'), (4, 'L')):
            if self.seriesChecks[key].isChecked():
                self.extraCurves[key].setData(vis[:, 0], to_unit(vis[:, idx], self.unit), connect='finite')
            else:
                self.extraCurves[key].clear()

        rate_c = heating_rate(data[:, 0], data[:, 3] if self.seriesChecks['H'].isChecked() else data[:, 1], window_s=15.0)
        if rate_c is not None:
            self.rateLabel.setText(f'{delta_to_unit(rate_c, self.unit):+.1f} {self.unit}/min')
        else:
            self.rateLabel.clear()

    def updateProfilePlot(self):
        for c in self.profileCurves:
            self.profilePlot.removeItem(c)
        self.profileCurves = []
        if self.a is None or not self.lines:
            self.profileMaxLine.hide()
            self.profileMinLine.hide()
            return
        all_max, all_min = -1e9, 1e9
        for item in self.lines:
            dists, temps_c, st = sample_line(self.a, item['coords'])
            temps_u = to_unit(temps_c, self.unit)
            curve = self.profilePlot.plot(dists, temps_u, pen=pg.mkPen(item['color'], width=2))
            self.profileCurves.append(curve)
            all_max = max(all_max, float(to_unit(st['max'], self.unit)))
            all_min = min(all_min, float(to_unit(st['min'], self.unit)))
        self.profileMaxLine.setPos(all_max)
        self.profileMinLine.setPos(all_min)
        self.profileMaxLine.show()
        self.profileMinLine.show()

    def onTrendHover(self, scene_pos):
        if not self.samples or not self.plot.sceneBoundingRect().contains(scene_pos):
            self.trendVLine.hide()
            return
        mp = self.plot.getPlotItem().vb.mapSceneToView(scene_pos)
        t_cur = mp.x()
        self.trendVLine.setPos(t_cur)
        self.trendVLine.show()
        arr = np.array(self.samples, dtype=np.float64)
        idx = int(np.argmin(np.abs(arr[:, 0] - t_cur)))
        row_d = arr[idx]
        if np.isfinite(row_d[1]):
            self.hoverReadout.setText(f'{row_d[0]:.2f}s  P1 {fmt_temp(row_d[1], self.unit)}  H {fmt_temp(row_d[3], self.unit)}')

    def onProfileHover(self, scene_pos):
        if self.a is None or not self.lines or not self.profilePlot.sceneBoundingRect().contains(scene_pos):
            self.profileVLine.hide()
            return
        mp = self.profilePlot.getPlotItem().vb.mapSceneToView(scene_pos)
        dx = mp.x()
        self.profileVLine.setPos(dx)
        self.profileVLine.show()
        dists, temps_c, _ = sample_line(self.a, self.lines[0]['coords'])
        idx = int(np.argmin(np.abs(dists - dx)))
        self.hoverReadout.setText(f'{dists[idx]:.1f} px  {fmt_temp(float(temps_c[idx]), self.unit)} {self.unit}')

    # --- Playback ---
    def load(self, path):
        try:
            seq = Sequence(path)
        except Exception as exc:
            Q.QMessageBox.warning(self, '无法读取', str(exc))
            return
        self.pause()
        self.reset()
        self.seq = seq
        self._hottestIdx = None
        self.exportBtn.setEnabled(self.job.state() == QProcess.ProcessState.NotRunning)
        self.source.setText('回放' if seq.timed else '回放 · 估时')
        self.source.setToolTip(str(seq.path))
        self.view.fit()
        self.history.clear()
        self.undoBtn.setEnabled(False)
        self.framesSince = None
        self.fps.setText(f'{(seq.n - 1) / seq.ts[-1]:.1f} fps' if seq.ts[-1] > 0 else '— fps')
        self.fields['帧率'].setText(self.fps.text())
        self.slider.blockSignals(True)
        self.slider.setRange(0, seq.n - 1)
        self.slider.blockSignals(False)
        self.seek(int(np.searchsorted(seq.ts, min(5.0, seq.ts[-1]))) if seq.n > 100 else 0)
        self.syncUi()

    def userSeek(self, i):
        self.pause()
        self.seek(i)

    def stepFrame(self, delta):
        if not self.seq:
            return
        self.pause()
        target = max(0, min(self.seq.n - 1, self.idx + delta))
        if target != self.idx:
            self.seek(target)

    def shortStep(self, delta):
        if (self.seq and self.pages.currentIndex() == 0
                and not isinstance(self.focusWidget(), (Q.QAbstractSpinBox, Q.QLineEdit, Q.QComboBox))):
            self.stepFrame(delta)

    def onSpeedChanged(self, *args):
        mult = float(self.speedBox.currentData() or 1.0)
        if self.playing and self.seq:
            now_pos = self.playStartTs + (time.perf_counter() - self.origin) * self.playSpeed
            self.playStartTs = now_pos
            self.origin = time.perf_counter()
        self.playSpeed = mult

    def jumpHottestFrame(self):
        if not self.seq:
            return
        if self._hottestIdx is None:
            best_val = -1e9
            best_i = 0
            for i in range(self.seq.n):
                m = matrix(self.seq.read(i))
                vmax = int(m.max())
                vmin = int(m.min())
                if vmax > vmin and vmax > best_val:
                    best_val = vmax
                    best_i = i
            self._hottestIdx = best_i
        self.pause()
        self.seek(self._hottestIdx)
        self.statusBar().showMessage(f'已跳至最热帧 #{self._hottestIdx + 1}', 3500)

    def seek(self, i):
        if not self.seq:
            return
        self.reset()
        start = int(np.searchsorted(self.seq.ts, self.seq.ts[i] - 30))
        if start:
            self.prev = self.seq.read(start - 1)
            self.last = self.seq.ts[start - 1]
        for j in range(start, i):
            data = self.seq.read(j)
            t = self.seq.ts[j]
            if i - j <= 4:
                self.accept(t, data, False)
                continue
            dt = t - self.last if self.last is not None else 0
            flag = state(data, self.prev, dt)
            if dt > .1:
                self.samples.append((t - dt / 2, np.nan, np.nan, np.nan, np.nan))
            if flag in ('正常', '间断后'):
                raw = matrix(data)
                p1 = float(raw[self.points['P1'][1], self.points['P1'][0]]) / 16 - 273.15 if 'P1' in self.points else np.nan
                p2 = float(raw[self.points['P2'][1], self.points['P2'][0]]) / 16 - 273.15 if 'P2' in self.points else np.nan
                self.samples.append((t, p1, p2, float(raw.max()) / 16 - 273.15, float(raw.min()) / 16 - 273.15))
                self.good = t
                lastgood = data
            else:
                self.samples.append((t, np.nan, np.nan, np.nan, np.nan))
            self.prev, self.last = data, t
            if j == i - 5 and self.good is not None:
                self.displayRaw = lastgood
                self.rawTemp = deg(matrix(lastgood))
                self.a = self.rawTemp
                self.warning = '' if t == self.good else '画面保持'
        self.advance(i, i)

    def advance(self, i, start):
        for j in range(start, i + 1):
            self.accept(self.seq.ts[j], self.seq.read(j), j == i)
        self.idx = i
        self.slider.blockSignals(True)
        self.slider.setValue(i)
        self.slider.blockSignals(False)
        self.stamp.setText(f'{self.seq.ts[i]:.2f} / {self.seq.ts[-1]:.2f} s')

    def pause(self):
        self.playing = False
        self.playBtn.setText('播放')
        self.playBtn.setIcon(icon('play'))

    def play(self):
        if self.playing:
            self.pause()
        elif self.seq:
            if self.idx >= self.seq.n - 1:
                self.seek(0)
            self.playStartTs = float(self.seq.ts[self.idx])
            self.playSpeed = float(self.speedBox.currentData() or 1.0)
            self.origin = time.perf_counter()
            self.playing = True
            self.playBtn.setText('暂停')
            self.playBtn.setIcon(icon('pause'))

    def tick(self):
        if self.camera:
            self.deviceClock()
            with self.camera.lock:
                items = list(self.camera.latest)
                self.camera.latest.clear()
            if items:
                if self.last is None:
                    self.source.setText('已连接')
                    self.source.setToolTip('Tiny1-B   ·   0BDA:3901')
                    self.framesSince = (time.monotonic(), self.camera.received)
                    self.connectedAt = time.monotonic()
                self.arrived = time.perf_counter()
                for j, (t, data) in enumerate(items):
                    self.accept(t, data, j == len(items) - 1)
                if not self.snapBtn.isEnabled() and self.view.im is not None and self.controlEvent not in ('switching', 'restarting'):
                    self.syncUi()
                start, count = self.framesSince
                age = time.monotonic() - start
                if age >= 1.0:
                    self.fps.setText(f'{(self.camera.received - count) / age:.1f} fps')
                    self.fields['帧率'].setText(self.fps.text())
                    self.framesSince = (time.monotonic(), self.camera.received)
                if self.recordStart is not None:
                    sec = int(time.monotonic() - self.recordStart)
                    self.recordBtn.setText(f'停止录制  {sec // 60:02d}:{sec % 60:02d}')
                    if sec != self._lastRecStatusSec:
                        self._lastRecStatusSec = sec
                        self._updateRecStatus(sec)
            elif self.controlEvent in ('switching', 'restarting'):
                self.warning = '切换增益中，保持上一帧'
                self.info.setText(self.warning)
                self.view.update()
            elif time.perf_counter() - self.arrived > .25:
                desc = '正在等待首帧' if self.last is None else '未收到完整帧'
                self.warning = f'{desc}   ·   {time.perf_counter() - self.arrived:.1f} s'
                self.info.setText(self.warning)
                self.view.update()
        elif self.playing:
            pos = self.playStartTs + (time.perf_counter() - self.origin) * self.playSpeed
            i = int(np.searchsorted(self.seq.ts, pos, side='right')) - 1
            if i > self.idx:
                self.advance(i, self.idx + 1)
            if i >= self.seq.n - 1:
                self.pause()

    # --- File & Device Actions ---
    def openFile(self):
        start_dir = self.lastDir if Path(self.lastDir).exists() else str(self.recordDir if self.recordDir.exists() else ROOT / 'captures')
        path, _ = Q.QFileDialog.getOpenFileName(
            self, '选择热成像记录', start_dir, 'Tiny1-B 记录 (*.t1b *.raw);;无损压缩 (*.t1b);;原始 RAW (*.raw)'
        )
        if path:
            self.lastDir = str(Path(path).parent)
            self.prefs.setValue('last_dir', self.lastDir)
            self.load(path)

    # --- Recording Options ---
    def setRecFormat(self, fmt):
        if fmt in ('t1b', 'mp4', 'dual', 'raw'):
            self.recFormat = fmt
            self.prefs.setValue('rec_format', fmt)

    def setRecCurve(self, checked):
        self.recCurve = bool(checked)
        self.prefs.setValue('rec_curve', self.recCurve)

    def setRecMp4Res(self, res):
        if res in ('sr', 'raw'):
            self.recMp4Res = res
            self.prefs.setValue('rec_mp4_res', res)

    def setRecMp4Overlay(self, checked):
        self.recMp4Overlay = bool(checked)
        self.prefs.setValue('rec_mp4_overlay', self.recMp4Overlay)

    def chooseRecordDir(self):
        chosen = Q.QFileDialog.getExistingDirectory(self, '选择录制保存目录', str(self.recordDir))
        if chosen:
            self.recordDir = Path(chosen)
            self.prefs.setValue('rec_dir', str(self.recordDir))
            self.refreshRecordMenu()

    def openRecordDir(self):
        try:
            self.recordDir.mkdir(parents=True, exist_ok=True)
            G.QDesktopServices.openUrl(C.QUrl.fromLocalFile(str(self.recordDir)))
        except OSError as exc:
            Q.QMessageBox.warning(self, '无法打开目录', str(exc))

    def refreshRecordMenu(self):
        txt = str(self.recordDir)
        if len(txt) > 36:
            txt = '…' + txt[-35:]
        self.recDirInfo.setText(f'保存至：{txt}')
        self.recDirInfo.setToolTip(str(self.recordDir))

    def _updateRecStatus(self, sec):
        total = 0
        if self.camera and self.camera.rec is not None:
            total += int(getattr(self.camera.rec, 'bytes_written', 0))
        if self._mp4Rec is not None:
            total += self._mp4Rec.bytes_written
        if self._curveRec is not None:
            total += self._curveRec.bytes_written
        mb = total / (1024 * 1024)
        free_txt = ''
        try:
            free_gb = shutil.disk_usage(self.recordDir if self.recordDir.exists() else self.recordDir.parent).free / (1024 ** 3)
            free_txt = f' · 剩余 {free_gb:.1f} GB'
            if free_gb < 1.0 and not self._lowDiskWarned:
                self._lowDiskWarned = True
                self.statusBar().showMessage('磁盘剩余空间不足 1 GB，建议尽快停止录制。', 8000)
        except OSError:
            pass
        self.recStatus.setText(f'● {sec // 60:02d}:{sec % 60:02d} · {mb:.1f} MB{free_txt}')
        self.recStatus.show()

    def readCamera(self):
        if self.camera and self.camera.native:
            self.queueControl('read')
            return
        if self.camera or self.probe.state() != QProcess.ProcessState.NotRunning:
            return
        if self.liveBtn.text() == '原生直连':
            Q.QMessageBox.information(self, '请先连接设备',
                                      '已检测到 libusbK 专用驱动。点击「连接设备」即可免 UAC 读取全部参数。')
            return
        prompt = Q.QMessageBox(self)
        prompt.setWindowTitle('Tiny1-B  ·  读取机芯参数')
        prompt.setText('临时使用 Windows USB/IP 读取快门和增益？')
        prompt.setInformativeText('需要一次管理员确认。读取结束后自动取消共享。')
        read = prompt.addButton('临时读取', Q.QMessageBox.ButtonRole.AcceptRole)
        cancel = prompt.addButton('取消', Q.QMessageBox.ButtonRole.RejectRole)
        prompt.setDefaultButton(cancel)
        prompt.exec()
        if prompt.clickedButton() != read:
            return
        self.connectBtn.setEnabled(False)
        self.liveBtn.setEnabled(False)
        self.probeBtn.setEnabled(False)
        self.probeBtn.setText('正在读取…')
        self.gainBtn.setEnabled(False)
        ps = Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
        ps1 = Path(tiny1b.__file__).resolve().parent / 'windows_readback.ps1'
        self.probe.start(str(ps), ['-NoProfile', '-NonInteractive', '-WindowStyle', 'Hidden',
                                   '-File', str(ps1), '-TemporaryShare'])

    def restoreButtons(self):
        self.connectBtn.setEnabled(True)
        self.liveBtn.setEnabled(True)
        self.probeBtn.setEnabled(not self.camera)
        self.probeBtn.setText('读取机芯参数')
        self.syncUi()

    def probeError(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.restoreButtons()
            Q.QMessageBox.warning(self, '未启动读取', '未能启动 Windows PowerShell。')

    def probeFinished(self, code, status):
        self.restoreButtons()
        output = bytes(self.probe.readAllStandardOutput()).decode('ascii', errors='replace')
        errors = bytes(self.probe.readAllStandardError()).decode(errors='replace')
        try:
            if code or status != QProcess.ExitStatus.NormalExit:
                raise ValueError('Readback process failed')
            message = readback_summary(output)
            report = json.loads(output.strip().splitlines()[0])
            self.profile = report['samples'][0]
            self.usbRevision = report.get('bcdDevice')
            self.syncUi()
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            alert = Q.QMessageBox(self)
            alert.setWindowTitle('读取未完成')
            alert.setText('未取得可确认的机芯读数。')
            alert.setDetailedText((errors or output)[-1800:])
            alert.exec()
            return
        Q.QMessageBox.information(self, 'Tiny1-B  ·  机芯参数', message)

    def openNative(self):
        if self.camera or self.probe.state() != QProcess.ProcessState.NotRunning:
            return
        answer = Q.QMessageBox.warning(
            self, '实验模式 · 独占 USB',
            '整个预览期间将通过 usbipd 临时共享此相机，需要管理员授权。确认继续？',
            Q.QMessageBox.StandardButton.Yes | Q.QMessageBox.StandardButton.No,
            Q.QMessageBox.StandardButton.No,
        )
        if answer == Q.QMessageBox.StandardButton.Yes:
            self.toggleCamera(native=True)

    def nativeFinished(self):
        if self.camera is self.sender():
            self.stopCamera()
            if self.exitAfterCleanup:
                QTimer.singleShot(0, self.close)

    def _resetAfterCameraChange(self):
        for b in [self.slider, self.playBtn, self.openBtn]:
            b.setEnabled(not self.camera)
        self.probeBtn.setEnabled(not self.camera)
        self.liveBtn.setEnabled(not self.camera)
        self.clearControls()
        self.overheat.setText('未读取')
        self.envDetail.setText('未读取')
        self.calNote.setText('未备份')
        self.recordStart = None
        self.fps.setText('— fps')
        for k in ('帧率', '机芯温度', '环境参数'):
            self.fields[k].setText('—')
        self.view.fit()
        self.source.setToolTip('')
        self.history.clear()
        self.undoBtn.setEnabled(False)
        self.autoBtn.setEnabled(False)
        self.shutterBtn.setEnabled(False)
        self.recordBtn.setEnabled(False)
        self.exportBtn.setEnabled(self.seq is not None and not self.job.state() == QProcess.ProcessState.Running)
        self.syncUi()

    def stopCamera(self):
        """Stop and clean up the active camera session; NEVER start a new camera."""
        if not self.camera:
            return
        if self.camera.native and self.camera.isRunning():
            self.camera.requestInterruption()
            if self.camera.session is not None:
                self.camera.session.stop()
            self.syncUi()
            self.statusBar().showMessage(
                '正在停止预览并恢复参数…' if self.camera.backend == 'libusbk'
                else '正在停止视频并撤销共享，请稍候…'
            )
            return
        self.pause()
        self.reset()
        cam = self.camera
        self.camera = None
        cam.stop()
        if self._mp4Rec is not None:
            self._mp4Rec.close()
            self._mp4Rec = None
        if self._curveRec is not None:
            self._curveRec.close()
            self._curveRec = None
        self.recStatus.hide()
        self.statusBar().clearMessage()
        self.connectBtn.setEnabled(True)
        self.recordBtn.setChecked(False)
        self.recordBtn.setText('开始录制')
        self.recordOptBtn.setEnabled(True)
        self.connectBtn.setText('连接设备')
        self.source.setText('已断开')
        self.hint = '打开 RAW 记录或连接 Tiny1-B'
        self._resetAfterCameraChange()

    def toggleCamera(self, checked=False, *, native=False, backend='usbipd'):
        if self.probe.state() != QProcess.ProcessState.NotRunning:
            return
        if self.camera:
            self.stopCamera()
            return
        self.pause()
        self.reset()
        self.seq = None
        if backend != 'libusbk':
            self.prefs.setValue('native', native)
        self.camera = Camera(native, backend=backend)
        self.camera.error.connect(self.failed)
        if native:
            self.camera.controlState.connect(self.controlStatus)
            self.camera.finished.connect(self.nativeFinished)
            self.statusBar().showMessage(
                '原生直连 · 正在打开 libusbK 预览…' if backend == 'libusbk'
                else '控制预览 · 正在申请临时共享…'
            )
        self.camera.start()
        self.arrived = time.perf_counter()
        self.hint = '正在连接 Tiny1-B'
        self.source.setText('连接中')
        self.connectBtn.setText('断开设备')
        self._resetAfterCameraChange()

    def failed(self, text):
        cam = self.sender()
        if not self.camera or cam is not self.camera:
            return
        was_recording = self.recordBtn.isChecked()
        if cam.isRunning():
            cam.requestInterruption()
            if cam.session is not None:
                cam.session.stop()
            cam.wait(3000)
        self.stopCamera()
        if was_recording:
            text += '\n录制已停止，请检查已保存的文件。'
        Q.QMessageBox.warning(self, '采集停止', text)

    def record(self, yes):
        if not self.camera:
            return
        if yes and self.camera.native and self.followRecord.isChecked() and self.profile.get('auto_raw') == 1:
            self.startPending = True
            if self.queueControl('auto_off'):
                self.recordBtn.setText('准备录制…')
                return
            self.startPending = False
            self.recordBtn.setChecked(False)
            self.statusBar().showMessage('机芯正忙，未开始录像。', 5000)
            return
        self.writeRecording(yes)

    def writeRecording(self, yes):
        error = None
        saved_paths = []
        if yes:
            rec_dir = self.recordDir
            rec_dir.mkdir(parents=True, exist_ok=True)
            stem = datetime.now().strftime('%Y%m%d_%H%M%S_%f_tiny1b')
            self._lowDiskWarned = False
            self._lastRecStatusSec = -1
            try:
                p_main = self.camera.record(True, fmt=self.recFormat, folder=rec_dir, stem=stem)
                if p_main:
                    saved_paths.append(p_main)
                if self.recFormat in ('mp4', 'dual'):
                    size = (1024, 768) if self.recMp4Res == 'sr' else (256, 192)
                    mp4_path = rec_dir / f'{stem}.mp4'
                    mp4 = Mp4Recorder(mp4_path, size=size, fps=25)
                    if mp4.error:
                        error = mp4.error
                    else:
                        self._mp4Rec = mp4
                        saved_paths.append(mp4_path)
                if self.recCurve:
                    csv_path = rec_dir / f'{stem}_curve.csv'
                    self._curveRec = CurveRecorder(
                        csv_path,
                        unit=self.unit,
                        spot_keys=tuple(self.points.keys()),
                        roi_ids=tuple(r['id'] for r in self.rois),
                    )
                    saved_paths.append(csv_path)
                if not saved_paths and not error:
                    error = '未能启动任何录制器。'
                    yes = False
            except OSError as exc:
                yes = False
                error = str(exc)
        else:
            self.camera.record(False)
            if self._mp4Rec is not None:
                mp4, self._mp4Rec = self._mp4Rec, None
                mp4.close()
                saved_paths.append(mp4.path)
                if mp4.error:
                    error = mp4.error
            if self._curveRec is not None:
                cr, self._curveRec = self._curveRec, None
                cr.close()
                saved_paths.append(cr.path)
            self.recStatus.hide()
            if saved_paths:
                names = '、'.join(p.name for p in saved_paths)
                self.statusBar().showMessage(f'已保存：{names}', 8000)

        self.recordBtn.setChecked(yes)
        self.recordBtn.setText('停止录制' if yes else '开始录制')
        self.recordStart = time.monotonic() if yes else None
        if yes:
            self._updateRecStatus(0)
        self.recordOptBtn.setEnabled(not yes)
        self.source.setText('录制中' if yes else '已连接')
        self.source.setToolTip(str(saved_paths[0]) if yes and saved_paths else 'Tiny1-B')
        if not yes and self.restoreAfterRecord:
            self.restoreAfterRecord = False
            if not self.queueControl('auto_on'):
                error = (error or '') + ' 自动校正未确认恢复，请复查。'
        self.syncUi()
        if error:
            Q.QMessageBox.warning(self, '录制提示', error)

    # --- Export & Snapshots ---
    def shortSnapshot(self):
        if (self.snapBtn.isEnabled() and self.pages.currentIndex() == 0
                and not isinstance(self.focusWidget(), (Q.QAbstractSpinBox, Q.QLineEdit, Q.QComboBox))):
            self.snapshot()

    def snapshot(self):
        if self.view.im and self.displayRaw is not None:
            path = self.recordDir / datetime.now().strftime('snapshot_%Y%m%d_%H%M%S_%f.png')
            raw = self.displayRaw
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                image = self.view.grab()
                if not image.save(str(path)):
                    raise OSError('PNG 写入失败')
                with path.with_suffix('.raw').open('xb') as f:
                    f.write(raw)
                self.statusBar().showMessage('已保存 PNG 与 RAW  ' + str(path), 6000)
            except OSError as exc:
                self.statusBar().showMessage('快照未完整保存  ' + str(exc), 8000)

    def exportFrameCsv(self):
        if self.a is None:
            return
        path = ROOT / 'captures' / datetime.now().strftime('frame_%Y%m%d_%H%M%S_%f.csv')
        try:
            export_frame_csv(self.a, path, self.unit)
            self.statusBar().showMessage('已导出温度矩阵 CSV  ' + str(path), 6000)
        except OSError as exc:
            Q.QMessageBox.warning(self, 'CSV 导出失败', str(exc))

    def saveActiveDockCsv(self):
        if self.analysisStack.currentIndex() == 0:
            self.saveCurve()
        else:
            self.saveProfileCsv()

    def saveProfileCsv(self):
        if self.a is None or not self.lines:
            return
        path = ROOT / 'captures' / datetime.now().strftime('profile_%Y%m%d_%H%M%S_%f.csv')
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            dists, temps_c, _ = sample_line(self.a, self.lines[0]['coords'])
            arr = np.column_stack([dists, to_unit(temps_c, self.unit)])
            np.savetxt(path, arr, delimiter=',', fmt='%.4f', header=f'dist_px,temp_{self.unit}', comments='')
            self.statusBar().showMessage('已保存剖面 CSV  ' + str(path), 5000)
        except OSError as exc:
            Q.QMessageBox.warning(self, '剖面保存失败', str(exc))

    def saveCurve(self):
        if not self.samples:
            return
        path = ROOT / 'captures' / datetime.now().strftime('points_%Y%m%d_%H%M%S_%f.csv')
        a = np.array(self.samples, dtype=np.float64)
        win = int(self.trendWindow.currentData() or 0)
        if win > 0 and self.last is not None:
            a = a[a[:, 0] >= self.last - win]
        out = a.copy()
        out[:, 1:] = to_unit(out[:, 1:], self.unit)
        header = f'time_s,P1_{self.unit},P2_{self.unit},H_{self.unit},L_{self.unit}'
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            np.savetxt(path, out, delimiter=',', fmt='%.6f', header=header, comments='')
        except OSError as exc:
            Q.QMessageBox.warning(self, '曲线保存失败', str(exc))
            return
        self.statusBar().showMessage('已保存 ' + str(path), 5000)

    def exportMovie(self, overlays=False):
        if not self.seq or self.job.state() != QProcess.ProcessState.NotRunning:
            return
        self.pause()
        stamp = datetime.now().strftime('_%Y%m%d_%H%M%S_%f.mp4')
        self.output = self.seq.path.with_name(self.seq.path.stem + stamp)
        self.exportBtn.setEnabled(False)
        self.statusBar().showMessage('正在导出整段录像…')
        report_cmd = ['--export-report'] if getattr(sys, 'frozen', False) else ['-m', 'workbench.report']
        args = [*report_cmd, str(self.seq.path), '--output', str(self.output),
                '--bounds', *map(str, self.bounds), '--palette', self.pal.currentText()]
        if overlays:
            cfg = {
                'unit': self.unit,
                'rot': self.rot,
                'flip_h': self.flipH,
                'flip_v': self.flipV,
                'emissivity': self.emissivity,
                'refl_c': self.reflTempC,
                'base_emissivity': self.baseEmissivity(),
                'points': {k: list(v) for k, v in self.points.items()},
                'rois': [{'id': r['id'], 'rect': list(r['rect']), 'color': r['color']} for r in self.rois],
                'lines': [{'id': l['id'], 'coords': list(l['coords']), 'color': l['color']} for l in self.lines],
                'show_tag_values': self.showTagVals.isChecked(),
                'high': self.high.isChecked(),
                'low': self.low.isChecked(),
            }
            ov_path = ROOT / 'logs' / datetime.now().strftime('overlay_%Y%m%d_%H%M%S_%f.json')
            ov_path.parent.mkdir(parents=True, exist_ok=True)
            ov_path.write_text(json.dumps(cfg, ensure_ascii=False), encoding='utf-8')
            self._overlayJsonPath = ov_path
            args.extend(['--overlay-json', str(ov_path)])
        else:
            self._overlayJsonPath = None
        self.job.start(sys.executable, args)

    def exportDone(self, code, status):
        if self._overlayJsonPath:
            try:
                self._overlayJsonPath.unlink(missing_ok=True)
            except OSError:
                pass
            self._overlayJsonPath = None
        self.exportBtn.setEnabled(bool(self.seq))
        self.statusBar().showMessage(
            '已导出 ' + str(self.output) if code == 0
            else '导出失败，请检查 FFmpeg、磁盘空间和输出路径。',
            10000,
        )

    def exportError(self, err):
        self.exportBtn.setEnabled(bool(self.seq))
        self.statusBar().showMessage(self.job.errorString(), 8000)

    def closeEvent(self, event):
        if self.camera and self.camera.native and self.camera.isRunning():
            self.exitAfterCleanup = True
            self.stopCamera()
            event.ignore()
            return
        if self.probe.state() != QProcess.ProcessState.NotRunning:
            self.statusBar().showMessage('正在读取机芯并恢复 USB，请稍后关闭。', 5000)
            event.ignore()
            return
        if self.job.state() != QProcess.ProcessState.NotRunning:
            self.statusBar().showMessage('正在导出视频，请等待导出完成后关闭。')
            event.ignore()
            return
        if self.camera:
            self.camera.stop()
        if self._mp4Rec is not None:
            self._mp4Rec.close()
            self._mp4Rec = None
        if self._curveRec is not None:
            self._curveRec.close()
            self._curveRec = None
        event.accept()


def main(argv=None):
    """Launch the Tiny1-B desktop workbench without opening the camera."""
    raw_args = list(sys.argv[1:] if argv is None else argv)
    if raw_args and raw_args[0] == '--export-report':
        from .report import cli as report_cli
        return report_cli(raw_args[1:])

    import argparse

    parser = argparse.ArgumentParser(description='Tiny1-B Thermal Workbench')
    parser.add_argument(
        '--experimental-usb',
        action='store_true',
        help='Compatibility flag; USB/IP mode is selectable from the connection menu.',
    )
    parser.add_argument(
        '--smoke-test',
        action='store_true',
        help='Initialize the workbench offline, verify bundled fixture loading, and exit.',
    )
    args, qt_args = parser.parse_known_args(raw_args)
    app = Q.QApplication.instance() or Q.QApplication([sys.argv[0], *qt_args])
    fonts()
    app.setStyle('Fusion')
    app.setStyleSheet(CSS)
    window = Window()
    if args.smoke_test:
        window.show()
        app.processEvents()
        ok = (window.seq is not None and window.mode.currentData() == '自适应' and window.camera is None)
        window.close()
        app.processEvents()
        return 0 if ok else 2
    window.showMaximized()
    return app.exec()


if __name__ == '__main__':
    raise SystemExit(main())
