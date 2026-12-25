"""Interactive thermal canvas with geometry mapping, multi-targets, histogram colorbar, and context menu."""
from __future__ import annotations

import math
import numpy as np

from .analysis import (
    display_dims,
    fmt_temp,
    from_unit,
    roi_stats,
    sensor_rect_to_view,
    sensor_to_view_pt,
    to_unit,
    view_rect_to_sensor,
    view_to_sensor_pt,
)
from .qt_binding import C, G, Q, QColor, QFont, QLinearGradient, QPainter, QPen, QRect, Qt
from .silver import INK, SilverMenu
from .thermal import PALETTES
from tiny1b.frames import H, W


def _point_to_seg_dist(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    denom = dx * dx + dy * dy
    if denom <= 1e-6:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / denom))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


class Canvas(Q.QWidget):
    """Viewport bounds are in rotated/flipped display coordinates; measurements stay in 256x192 sensor space."""

    def __init__(self, ui):
        super().__init__()
        self.ui = ui
        self.setMouseTracking(True)
        self.setMinimumSize(360, 230)
        self.target = QRect()
        self.cbarRect = QRect()
        self.cbarBarRect = QRect()
        self.cbarHiRect = QRect()
        self.cbarLoRect = QRect()
        self.drag = self.im = None
        self._rightPanMoved = False
        self._rightPressPos = None
        self.zoom = 1.0
        self.left = self.top = 0.0

    def _dims(self):
        return display_dims(getattr(self.ui, 'rot', 0))

    def fit(self):
        self.zoom = 1.0
        self.left = self.top = 0.0
        if hasattr(self.ui, 'fitBtn'):
            self.ui.fitBtn.setText('适应窗口')
        self.update()

    def constrain(self):
        dw, dh = self._dims()
        self.left = max(0.0, min(dw - dw / self.zoom, self.left))
        self.top = max(0.0, min(dh - dh / self.zoom, self.top))
        self.update()

    def _widget_to_view_pt(self, pos_f):
        dw, dh = self._dims()
        r = self.target
        vx = self.left + (pos_f.x() - r.left()) * dw / r.width() / self.zoom
        vy = self.top + (pos_f.y() - r.top()) * dh / r.height() / self.zoom
        return vx, vy

    def _view_to_widget_pt(self, vx, vy):
        dw, dh = self._dims()
        r = self.target
        kx = r.width() * self.zoom / dw
        ky = r.height() * self.zoom / dh
        return r.left() + (vx - self.left) * kx, r.top() + (vy - self.top) * ky

    def _sensor_to_widget_px(self, sx, sy):
        u = self.ui
        vx, vy = sensor_to_view_pt(sx + 0.5, sy + 0.5, u.rot, u.flipH, u.flipV)
        return self._view_to_widget_pt(vx, vy)

    def _sensor_rect_to_widget(self, rect):
        u = self.ui
        vx0, vy0, vx1, vy1 = sensor_rect_to_view(*rect, u.rot, u.flipH, u.flipV)
        x0, y0 = self._view_to_widget_pt(vx0, vy0)
        x1, y1 = self._view_to_widget_pt(vx1, vy1)
        return C.QRectF(min(x0, x1), min(y0, y1), abs(x1 - x0), abs(y1 - y0))

    def pixel(self, pos_f):
        pt = pos_f.toPoint() if hasattr(pos_f, 'toPoint') else pos_f
        if self.im is None or not self.target.contains(pt):
            return None
        u = self.ui
        vx, vy = self._widget_to_view_pt(pos_f)
        sx, sy = view_to_sensor_pt(vx, vy, u.rot, u.flipH, u.flipV)
        return max(0, min(W - 1, int(sx))), max(0, min(H - 1, int(sy)))

    def _hit_test_spot(self, pos_f, radius=13.0):
        u = self.ui
        px, py = pos_f.x(), pos_f.y()
        for key, (sx, sy) in u.points.items():
            wx, wy = self._sensor_to_widget_px(sx, sy)
            if math.hypot(px - wx, py - wy) <= radius:
                return key
        return None

    def _hit_test_line(self, pos_f, radius=9.0):
        u = self.ui
        px, py = pos_f.x(), pos_f.y()
        for idx in range(len(u.lines) - 1, -1, -1):
            item = u.lines[idx]
            x0, y0, x1, y1 = item['coords']
            ax, ay = self._sensor_to_widget_px(x0, y0)
            bx, by = self._sensor_to_widget_px(x1, y1)
            if math.hypot(px - ax, py - ay) <= radius:
                return idx, 'a'
            if math.hypot(px - bx, py - by) <= radius:
                return idx, 'b'
            if _point_to_seg_dist(px, py, ax, ay, bx, by) <= 7.0:
                return idx, 'move'
        return None

    def _hit_test_roi(self, pos_f, margin=7.0):
        u = self.ui
        px, py = pos_f.x(), pos_f.y()
        for idx in range(len(u.rois) - 1, -1, -1):
            r = self._sensor_rect_to_widget(u.rois[idx]['rect'])
            if not r.adjusted(-margin, -margin, margin, margin).contains(px, py):
                continue
            on_l = abs(px - r.left()) <= margin
            on_r = abs(px - r.right()) <= margin
            on_t = abs(py - r.top()) <= margin
            on_b = abs(py - r.bottom()) <= margin
            if on_t and on_l:
                return idx, 'nw'
            if on_t and on_r:
                return idx, 'ne'
            if on_b and on_l:
                return idx, 'sw'
            if on_b and on_r:
                return idx, 'se'
            if on_t:
                return idx, 'n'
            if on_b:
                return idx, 's'
            if on_l:
                return idx, 'w'
            if on_r:
                return idx, 'e'
            if r.contains(px, py):
                return idx, 'move'
        return None

    def _hit_test_cbar(self, pt):
        if self.cbarHiRect.isValid() and self.cbarHiRect.adjusted(-6, -6, 6, 6).contains(pt):
            return 'cbar_hi'
        if self.cbarLoRect.isValid() and self.cbarLoRect.adjusted(-6, -6, 6, 6).contains(pt):
            return 'cbar_lo'
        return None

    def _cursor_for_roi_mode(self, mode):
        return {
            'nw': Qt.CursorShape.SizeFDiagCursor,
            'se': Qt.CursorShape.SizeFDiagCursor,
            'ne': Qt.CursorShape.SizeBDiagCursor,
            'sw': Qt.CursorShape.SizeBDiagCursor,
            'n': Qt.CursorShape.SizeVerCursor,
            's': Qt.CursorShape.SizeVerCursor,
            'w': Qt.CursorShape.SizeHorCursor,
            'e': Qt.CursorShape.SizeHorCursor,
            'move': Qt.CursorShape.SizeAllCursor,
        }.get(mode, Qt.CursorShape.ArrowCursor)

    def wheelEvent(self, e):
        pos = e.position()
        if not self.im or not self.target.contains(pos.toPoint()):
            return
        dw, dh = self._dims()
        old = self.zoom
        self.zoom = min(8.0, max(1.0, old * 1.2 ** (e.angleDelta().y() / 120.0)))
        self.left += (pos.x() - self.target.x()) / self.target.width() * dw * (1.0 / old - 1.0 / self.zoom)
        self.top += (pos.y() - self.target.y()) / self.target.height() * dh * (1.0 / old - 1.0 / self.zoom)
        self.ui.fitBtn.setText('适应窗口' if self.zoom == 1.0 else f'{self.zoom:.1f}×  复位')
        self.constrain()

    def mouseDoubleClickEvent(self, e):
        if self.cbarRect.isValid() and self.cbarRect.contains(e.position().toPoint()):
            self.ui.auto.setChecked(True)
            return
        self.drag = None
        self.fit()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        u = self.ui
        center = Qt.AlignmentFlag.AlignCenter
        if self.im is None:
            p.setPen(QColor('#44444e'))
            p.drawText(self.rect(), center, u.hint)
            p.end()
            return

        dw, dh = self._dims()
        f = max(1.0, self.fontMetrics().height() / 20.0)
        gutter = round(112 * f)
        avail_w = max(64, self.width() - gutter)
        avail_h = max(64, self.height() - 6)
        if dw >= dh:
            # 4:3 exact integer grid
            h = min(avail_h, avail_w * 3 // 4)
            h -= h % 3
            h = max(3, h)
            w = h * 4 // 3
        else:
            # 3:4 exact integer grid
            w = min(avail_w, avail_h * 3 // 4)
            w -= w % 3
            w = max(3, w)
            h = w * 4 // 3

        l = (self.width() - w - gutter) // 2
        t = (self.height() - h) // 2
        self.target = QRect(l, t, w, h)

        clip = G.QPainterPath()
        clip.addRoundedRect(C.QRectF(self.target), 10, 10)
        p.setClipPath(clip)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, self.im.width() > dw)
        fx = self.im.width() / dw
        fy = self.im.height() / dh
        p.drawImage(
            C.QRectF(self.target),
            self.im,
            C.QRectF(self.left * fx, self.top * fy, self.im.width() / self.zoom, self.im.height() / self.zoom),
        )

        # Draw ROIs
        for item in u.rois:
            r = self._sensor_rect_to_widget(item['rect'])
            col = QColor(item['color'])
            p.setPen(QPen(QColor(18, 16, 24, 210), 2.8))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(r)
            p.setPen(QPen(col, 1.5, Qt.PenStyle.DashLine))
            p.drawRect(r)
            if u.a is not None:
                st = roi_stats(u.a, item['rect'])
                hx, hy = self._sensor_to_widget_px(*st['max_xy'])
                cx, cy = self._sensor_to_widget_px(*st['min_xy'])
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor('#ff6271'))
                p.drawEllipse(C.QPointF(hx, hy), 3.0, 3.0)
                p.setBrush(QColor('#44ffff'))
                p.drawEllipse(C.QPointF(cx, cy), 3.0, 3.0)
                badge = item['id']
                if u.showTagVals.isChecked():
                    badge += f" {fmt_temp(st['max'], u.unit)}"
                p.save()
                bf = QFont('Segoe UI')
                bf.setPixelSize(max(11, round(12 * f)))
                bf.setWeight(QFont.Weight.DemiBold)
                p.setFont(bf)
                tw = p.fontMetrics().horizontalAdvance(badge) + round(10 * f)
                bh = round(18 * f)
                bx = max(float(l + 2), min(r.left(), float(l + w - tw - 2)))
                by = r.top() - bh - 2 if r.top() - bh - 2 >= t else r.top() + 3
                br = C.QRectF(bx, by, tw, bh)
                p.setBrush(QColor(17, 14, 22, 225))
                p.setPen(QPen(col, 1.0))
                p.drawRoundedRect(br, 4, 4)
                p.setPen(Qt.GlobalColor.white)
                p.drawText(br, center, badge)
                p.restore()

        # Draw Profile Lines
        for item in u.lines:
            x0, y0, x1, y1 = item['coords']
            ax, ay = self._sensor_to_widget_px(x0, y0)
            bx, by = self._sensor_to_widget_px(x1, y1)
            col = QColor(item['color'])
            p.setPen(QPen(QColor(18, 16, 24, 210), 3.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(C.QPointF(ax, ay), C.QPointF(bx, by))
            p.setPen(QPen(col, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(C.QPointF(ax, ay), C.QPointF(bx, by))
            for ex, ey in ((ax, ay), (bx, by)):
                p.setBrush(col)
                p.setPen(QPen(QColor('#16121b'), 1.3))
                p.drawEllipse(C.QPointF(ex, ey), 4.2, 4.2)
            mx, my = (ax + bx) * 0.5, (ay + by) * 0.5
            p.save()
            bf = QFont('Segoe UI')
            bf.setPixelSize(max(11, round(12 * f)))
            bf.setWeight(QFont.Weight.DemiBold)
            p.setFont(bf)
            lbl = item['id']
            tw = p.fontMetrics().horizontalAdvance(lbl) + round(10 * f)
            bh = round(18 * f)
            br = C.QRectF(mx - tw * 0.5, my - bh - 5, tw, bh)
            p.setBrush(QColor(17, 14, 22, 225))
            p.setPen(QPen(col, 1.0))
            p.drawRoundedRect(br, 4, 4)
            p.setPen(Qt.GlobalColor.white)
            p.drawText(br, center, lbl)
            p.restore()

        # Draw Spots & Extrema Tags
        p.save()
        p.scale(f, f)
        tagFont = QFont('Segoe UI')
        tagFont.setPixelSize(14)
        tagFont.setWeight(QFont.Weight.DemiBold)
        p.setFont(tagFont)
        fm = p.fontMetrics()
        show_vals = u.showTagVals.isChecked()
        inside = C.QRectF(l / f, t / f, w / f, h / f).toAlignedRect()
        occupied = []
        for name, (px, py), val, color in u.marks:
            wx, wy = self._sensor_to_widget_px(px, py)
            if not self.target.contains(round(wx), round(wy)):
                continue
            x, y = round(wx / f), round(wy / f)
            selected = name == u.tool
            for pen in (QPen(QColor('#16121b'), 3.8), QPen(QColor('white'), 1.8)):
                p.setPen(pen)
                p.drawLine(x - 8, y, x + 8, y)
                p.drawLine(x, y - 8, x, y + 8)
            if selected:
                p.setPen(QPen(QColor('white'), 1.1))
                p.drawEllipse(x - 11, y - 11, 22, 22)
            label_text = name if not show_vals else f"{name} {fmt_temp(val, u.unit)}"
            bw = max(46, fm.horizontalAdvance(label_text) + 22)
            bh = 24
            candidates = [
                (24, -44), (-bw - 24, -44), (24, 20), (-bw - 24, 20),
                (24, 52), (-bw - 24, 52), (24, -76), (-bw - 24, -76),
                (24, 84), (-bw - 24, 84),
            ]
            dx, dy = candidates[0]
            box = QRect(x + dx, y + dy, bw, bh)
            for cdx, cdy in candidates:
                cand = QRect(x + cdx, y + cdy, bw, bh)
                if inside.contains(cand) and not any(cand.intersects(b) for b in occupied):
                    dx, dy, box = cdx, cdy, cand
                    break
            else:
                box.moveLeft(max(inside.left() + 1, min(box.x(), inside.right() - bw - 1)))
                box.moveTop(max(inside.top() + 1, min(box.y(), inside.bottom() - bh - 1)))
            occupied.append(box)
            p.setPen(QPen(QColor('#ffffff'), 1.25))
            p.drawLine(x + 6 * (1 if dx > 0 else -1), y + 6 * (1 if dy > 0 else -1), box.center().x(), box.center().y())
            p.setBrush(QColor(17, 14, 22, 232))
            p.setPen(QPen(QColor(255, 255, 255, 200), 1))
            p.drawRoundedRect(box, 5, 5)
            p.setPen(QColor(color))
            p.drawText(QRect(box.x() + 4, box.y(), 14, bh), center, {'H': '▲', 'L': '▼'}.get(name, '●'))
            p.setPen(Qt.GlobalColor.white)
            p.drawText(QRect(box.x() + 17, box.y(), bw - 20, bh), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, label_text)
            p.setBrush(Qt.BrushStyle.NoBrush)
        p.restore()

        # Alarm banner
        if u.alarmActive and u.alarmMessage:
            bar_h = round(34 * f)
            p.fillRect(l, t, w, bar_h, QColor(169, 35, 43, 225))
            p.setPen(Qt.GlobalColor.white)
            af = QFont('Microsoft YaHei UI')
            af.setPixelSize(max(12, round(13 * f)))
            af.setWeight(QFont.Weight.DemiBold)
            p.setFont(af)
            p.drawText(QRect(l + 12, t, w - 24, bar_h), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, u.alarmMessage)

        # Frame warning bar
        if u.warning:
            wh = round(34 * f)
            p.fillRect(l, t + h - wh, w, wh, QColor(22, 20, 28, 222))
            p.setPen(QColor('#ffd288'))
            p.drawText(l + 12, t + h - round(11 * f), u.warning)

        p.setClipping(False)

        # Alarm border highlight
        if u.alarmActive:
            p.setPen(QPen(QColor('#d73432'), 2.6))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(C.QRectF(self.target), 10, 10)

        # --- Interactive Colorbar with Histogram & Draggable Handles ---
        sx = l + w + round(14 * f)
        top = t + round(32 * f)
        scale = max(60, h - round(46 * f))
        bar_w = round(17 * f)
        hist_w = round(20 * f)
        self.cbarBarRect = QRect(sx, top, bar_w, scale)
        self.cbarRect = QRect(sx - 6, top - 12, bar_w + hist_w + round(46 * f), scale + 24)
        self.cbarHiRect = QRect(sx - 5, top - 8, bar_w + 10, 16)
        self.cbarLoRect = QRect(sx - 5, top + scale - 8, bar_w + 10, 16)

        # Histogram beside bar (optional subtle instrument readout)
        hist = getattr(u, 'histogram', None)
        if hist is not None and len(hist) > 0:
            peak = float(np.max(hist))
            if peak > 0:
                nb = len(hist)
                bh_step = scale / nb
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(80, 80, 96, 72))
                for bi, cnt in enumerate(hist):
                    if cnt <= 0:
                        continue
                    len_px = (float(cnt) / peak) * hist_w
                    yy = top + scale - (bi + 1) * bh_step
                    p.drawRect(C.QRectF(sx + bar_w + 2, yy, len_px, max(1.0, bh_step - 0.5)))

        grad = QLinearGradient(sx, top + scale, sx, top)
        colors = PALETTES[u.pal.currentText()]
        for i, col in enumerate(colors):
            grad.setColorAt(i / (len(colors) - 1), QColor('#' + col))
        p.setPen(QPen(QColor('#777781'), 0.9))
        p.setBrush(grad)
        p.drawRoundedRect(C.QRectF(self.cbarBarRect), 3, 3)

        # Drag handle triangles on left edge of bar
        p.setPen(QPen(QColor('#ffffff'), 1.0))
        p.setBrush(QColor('#2c2c35'))
        for hy, up in ((top, True), (top + scale, False)):
            tri = G.QPainterPath()
            tri.moveTo(sx - 1, hy)
            tri.lineTo(sx - 8, hy - 5)
            tri.lineTo(sx - 8, hy + 5)
            tri.closeSubpath()
            p.drawPath(tri)

        # Unit & tick labels
        font = QFont('Segoe UI')
        font.setPixelSize(max(12, round(13.5 * f)))
        p.setFont(font)
        p.setPen(QColor(INK))
        p.drawText(sx, top - round(10 * f), u.unit)
        lo_c, hi_c = u.bounds
        lo_d, hi_d = float(to_unit(lo_c, u.unit)), float(to_unit(hi_c, u.unit))
        if hi_d > lo_d:
            target_step = (hi_d - lo_d) / max(2, min(11, int(scale / (44 * f))))
            unit_pow = 10 ** np.floor(np.log10(max(target_step, 1e-3)))
            step = max(0.1, next(x * unit_pow for x in (1, 2, 2.5, 5, 10) if x * unit_pow >= target_step - 1e-9))
            gap = (hi_d - lo_d) * (24 * f) / scale
            ticks = np.arange(np.ceil((lo_d + gap) / step) * step, hi_d - gap, step)
            for v in (lo_d, *ticks, hi_d):
                yy = top + round(scale * (hi_d - v) / (hi_d - lo_d))
                p.drawLine(sx + bar_w, yy, sx + bar_w + 5, yy)
                p.drawText(sx + bar_w + 8, yy + round(4.5 * f), f'{v:.1f}'.rstrip('0').rstrip('.'))
        p.end()

    def _cbar_val_at_y(self, y):
        lo_c, hi_c = self.ui.bounds
        r = self.cbarBarRect
        frac = max(0.0, min(1.0, (r.bottom() - y) / max(1, r.height())))
        return lo_c + frac * (hi_c - lo_c)

    def _context_menu(self, global_pos, pos_f):
        u = self.ui
        xy = self.pixel(pos_f)
        if not xy:
            return
        menu = SilverMenu(self)
        if len(u.points) < 5:
            act_add = menu.addAction('在此添加测点')
            act_add.triggered.connect(lambda: u.addSpotAt(xy))
        if u.auto.isChecked():
            act_lock = menu.addAction('锁定当前温区')
            act_lock.triggered.connect(u.lockCurrentSpan)
        else:
            act_auto = menu.addAction('恢复自动温区')
            act_auto.triggered.connect(lambda: u.auto.setChecked(True))
        if u.refFrame is None:
            act_ref = menu.addAction('设为 ΔT 参考帧')
            act_ref.triggered.connect(lambda: u.setRefDelta(True))
        else:
            act_ref_upd = menu.addAction('重新采集 ΔT 参考帧')
            act_ref_upd.triggered.connect(lambda: u.setRefDelta(True))
            act_ref_off = menu.addAction('退出 ΔT 模式')
            act_ref_off.triggered.connect(lambda: u.setRefDelta(False))
        act_copy = menu.addAction('复制坐标与温度')
        def copy_coord():
            if u.a is not None:
                val = fmt_temp(float(u.a[xy[1], xy[0]]), u.unit, 2)
                Q.QApplication.clipboard().setText(f'X={xy[0]} Y={xy[1]}  {val} {u.unit}')
                u.statusBar().showMessage('已复制坐标与温度', 3000)
        act_copy.triggered.connect(copy_coord)
        act_csv = menu.addAction('导出当前帧 CSV')
        act_csv.triggered.connect(u.exportFrameCsv)

        # Target-specific delete
        spot_hit = self._hit_test_spot(pos_f)
        roi_hit = self._hit_test_roi(pos_f)
        line_hit = self._hit_test_line(pos_f)
        if spot_hit and len(u.points) > 1:
            menu.addSeparator()
            menu.addAction(f'删除测点 {spot_hit}').triggered.connect(lambda _, k=spot_hit: u.removeSpot(k))
        elif roi_hit:
            rid = u.rois[roi_hit[0]]['id']
            menu.addSeparator()
            menu.addAction(f'删除选区 {rid}').triggered.connect(lambda _, i=roi_hit[0]: u.removeRoi(i))
        elif line_hit:
            lid = u.lines[line_hit[0]]['id']
            menu.addSeparator()
            menu.addAction(f'删除剖面线 {lid}').triggered.connect(lambda _, i=line_hit[0]: u.removeLine(i))

        if u.rois or u.lines:
            menu.addSeparator()
            menu.addAction('清除选区与剖面线').triggered.connect(u.clearRoisAndLines)
        menu.exec(global_pos.toPoint() if hasattr(global_pos, 'toPoint') else global_pos)

    def mousePressEvent(self, e):
        if self.im is None:
            return
        pos_f = e.position()
        pt = pos_f.toPoint()
        u = self.ui

        # Right-click pan (when zoomed) or context menu on release
        if e.button() == Qt.MouseButton.RightButton:
            self._rightPressPos = pos_f
            self._rightPanMoved = False
            if self.zoom > 1.0 and self.target.contains(pt):
                self.drag = ('rpan', pos_f, self.left, self.top)
            return

        if e.button() == Qt.MouseButton.MiddleButton and self.target.contains(pt):
            self.drag = ('pan', pos_f, self.left, self.top)
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            return

        if e.button() != Qt.MouseButton.LeftButton:
            return

        # Interactive colorbar handles
        cbar_hit = self._hit_test_cbar(pt)
        if cbar_hit:
            self.drag = (cbar_hit, float(u.bounds[0]), float(u.bounds[1]))
            self.setCursor(Qt.CursorShape.SizeVerCursor)
            return

        xy = self.pixel(pos_f)
        if not xy:
            return
        vx, vy = self._widget_to_view_pt(pos_f)
        tool = u.tool

        # Draw new ROI
        if tool in ('roi', 'A1'):
            u.remember()
            idx = u.beginNewRoi((xy[0], xy[1], xy[0] + 1, xy[1] + 1))
            self.drag = ('roi_new', idx, vx, vy)
            return

        # Draw new Profile Line
        if tool == 'line':
            u.remember()
            idx = u.beginNewLine((float(xy[0]), float(xy[1]), float(xy[0]), float(xy[1])))
            self.drag = ('line_b', idx)
            return

        # Explicit Spot placement/selection
        if tool in u.points:
            u.remember()
            u.points[tool] = xy
            self.drag = ('spot', tool)
            u.chooseTool(tool)
            u.measure()
            return

        if tool == 'spot':
            hit = self._hit_test_spot(pos_f)
            if hit:
                u.remember()
                u.points[hit] = xy
                self.drag = ('spot', hit)
                u.chooseTool(hit)
                u.measure()
                return
            u.remember()
            key = u.addSpotAt(xy, remember=False)
            self.drag = ('spot', key)
            return

        # Pick mode: spot -> line -> ROI resize/move -> pan (if zoomed) -> move P1
        spot_hit = self._hit_test_spot(pos_f)
        if spot_hit:
            u.remember()
            self.drag = ('spot', spot_hit)
            u.points[spot_hit] = xy
            u.chooseTool(spot_hit)
            u.measure()
            return

        line_hit = self._hit_test_line(pos_f)
        if line_hit:
            idx, part = line_hit
            u.remember()
            if part == 'move':
                self.drag = ('line_move', idx, xy, u.lines[idx]['coords'])
                self.setCursor(Qt.CursorShape.SizeAllCursor)
            else:
                self.drag = ('line_' + part, idx)
            return

        roi_hit = self._hit_test_roi(pos_f)
        if roi_hit:
            idx, mode = roi_hit
            u.remember()
            vrect = sensor_rect_to_view(*u.rois[idx]['rect'], u.rot, u.flipH, u.flipV)
            self.drag = ('roi_edit', idx, mode, vx, vy, vrect)
            self.setCursor(self._cursor_for_roi_mode(mode))
            return

        if self.zoom > 1.0:
            self.drag = ('pan', pos_f, self.left, self.top)
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            return

        # Default fallback click moves P1 (keeps v1 muscle memory & tests)
        if 'P1' in u.points:
            u.remember()
            u.points['P1'] = xy
            self.drag = ('spot', 'P1')
            u.chooseTool('P1')
            u.measure()

    def mouseMoveEvent(self, e):
        pos_f = e.position()
        u = self.ui
        if self.drag:
            kind = self.drag[0]
            if kind in ('pan', 'rpan'):
                _, origin, ox, oy = self.drag
                diff = pos_f - origin
                if kind == 'rpan' and (abs(diff.x()) > 4 or abs(diff.y()) > 4):
                    self._rightPanMoved = True
                    self.setCursor(Qt.CursorShape.ClosedHandCursor)
                if kind == 'pan' or self._rightPanMoved:
                    dw, dh = self._dims()
                    self.left = ox - diff.x() * dw / max(1, self.target.width()) / self.zoom
                    self.top = oy - diff.y() * dh / max(1, self.target.height()) / self.zoom
                    self.constrain()
                return
            if kind in ('cbar_hi', 'cbar_lo'):
                _, orig_lo, orig_hi = self.drag
                val = self._cbar_val_at_y(pos_f.y())
                if kind == 'cbar_hi':
                    hi_new = max(orig_lo + 0.5, val)
                    u.setManualBounds(orig_lo, hi_new)
                else:
                    lo_new = min(orig_hi - 0.5, val)
                    u.setManualBounds(lo_new, orig_hi)
                return

        xy = self.pixel(pos_f)
        if xy and u.a is not None:
            x, y = xy
            u.cursorRead.setText(f'X {x:03}   Y {y:03}    {fmt_temp(float(u.a[y, x]), u.unit, 2)} {u.unit}')

        if not self.drag:
            # Update hover cursors
            if self._hit_test_cbar(pos_f.toPoint()):
                self.setCursor(Qt.CursorShape.SizeVerCursor)
            elif u.tool == 'pick' and self.target.contains(pos_f.toPoint()):
                if self._hit_test_spot(pos_f):
                    self.setCursor(Qt.CursorShape.PointingHandCursor)
                else:
                    lh = self._hit_test_line(pos_f)
                    if lh:
                        self.setCursor(Qt.CursorShape.SizeAllCursor if lh[1] == 'move' else Qt.CursorShape.CrossCursor)
                    else:
                        rh = self._hit_test_roi(pos_f)
                        if rh:
                            self.setCursor(self._cursor_for_roi_mode(rh[1]))
                        else:
                            self.unsetCursor()
            elif u.tool in ('roi', 'A1', 'line', 'spot') or u.tool in u.points:
                self.setCursor(Qt.CursorShape.CrossCursor if self.target.contains(pos_f.toPoint()) else Qt.CursorShape.ArrowCursor)
            else:
                self.unsetCursor()
            return

        if not xy:
            return
        kind = self.drag[0]
        if kind == 'spot':
            u.points[self.drag[1]] = xy
            u.measure()
        elif kind == 'roi_new':
            _, idx, vx0, vy0 = self.drag
            vx, vy = self._widget_to_view_pt(pos_f)
            u.rois[idx]['rect'] = view_rect_to_sensor(vx0, vy0, vx, vy, u.rot, u.flipH, u.flipV)
            u.measure()
        elif kind == 'roi_edit':
            _, idx, mode, svx, svy, (vx0, vy0, vx1, vy1) = self.drag
            vx, vy = self._widget_to_view_pt(pos_f)
            dw, dh = self._dims()
            dvx, dvy = vx - svx, vy - svy
            if mode == 'move':
                rw, rh = vx1 - vx0, vy1 - vy0
                nx0 = max(0.0, min(dw - rw, vx0 + dvx))
                ny0 = max(0.0, min(dh - rh, vy0 + dvy))
                vx0, vy0, vx1, vy1 = nx0, ny0, nx0 + rw, ny0 + rh
            else:
                if 'w' in mode:
                    vx0 = max(0.0, min(vx1 - 2.0, vx0 + dvx))
                if 'e' in mode:
                    vx1 = min(float(dw), max(vx0 + 2.0, vx1 + dvx))
                if 'n' in mode:
                    vy0 = max(0.0, min(vy1 - 2.0, vy0 + dvy))
                if 's' in mode:
                    vy1 = min(float(dh), max(vy0 + 2.0, vy1 + dvy))
            u.rois[idx]['rect'] = view_rect_to_sensor(vx0, vy0, vx1, vy1, u.rot, u.flipH, u.flipV)
            u.measure()
        elif kind == 'line_a':
            _, idx = self.drag
            _, _, x1, y1 = u.lines[idx]['coords']
            u.lines[idx]['coords'] = (float(xy[0]), float(xy[1]), x1, y1)
            u.measure()
            u.updateProfilePlot()
        elif kind == 'line_b':
            _, idx = self.drag
            x0, y0, _, _ = u.lines[idx]['coords']
            u.lines[idx]['coords'] = (x0, y0, float(xy[0]), float(xy[1]))
            u.measure()
            u.updateProfilePlot()
        elif kind == 'line_move':
            _, idx, (ox, oy), (x0, y0, x1, y1) = self.drag
            dx, dy = xy[0] - ox, xy[1] - oy
            dx = max(-min(x0, x1), min(W - 1 - max(x0, x1), dx))
            dy = max(-min(y0, y1), min(H - 1 - max(y0, y1), dy))
            u.lines[idx]['coords'] = (x0 + dx, y0 + dy, x1 + dx, y1 + dy)
            u.measure()
            u.updateProfilePlot()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.RightButton:
            was_pan = self._rightPanMoved
            self.drag = None
            self._rightPanMoved = False
            self.unsetCursor()
            if not was_pan and self._rightPressPos is not None:
                self._context_menu(e.globalPosition(), e.position())
            self._rightPressPos = None
            return
        if self.drag:
            kind = self.drag[0]
            self.drag = None
            self.unsetCursor()
            if kind == 'spot':
                self.ui.rebuildPoints()
            elif kind in ('roi_new', 'roi_edit'):
                self.ui.rebuildInspectorTargets()
                self.ui.measure()
            elif kind in ('line_a', 'line_b', 'line_move'):
                self.ui.rebuildInspectorTargets()
                self.ui.measure()
                self.ui.updateProfilePlot()

    def leaveEvent(self, e):
        self.ui.cursorRead.clear()
