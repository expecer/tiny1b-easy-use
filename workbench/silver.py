"""Silver workstation. Vector controls and light, softly tinted instrument surfaces."""
from .qt_binding import C,G,Q,QtSvg,Qt

INK='#202026'
TEAL='#00867d'
RED='#d73432'
CSS="""
QWidget {color:#1b1b22; font: 15px "Microsoft YaHei UI"; selection-background-color:#54545f; selection-color:white}
QMainWindow, QDialog, QMessageBox {background:#ececf0}
QLabel, QCheckBox, QSplitter, QSplitter::handle, QStackedWidget, QStatusBar {background:transparent}
QLabel#wordmark {font:700 24px "Segoe UI";color:#121218}
QLabel#title {font:bold 21px "Microsoft YaHei UI"; color:#17171e}
QLabel#section {font:bold 17px "Microsoft YaHei UI"}
QLabel#meta, QLabel#note {font-size:13px;color:#53535f}
QLabel#note {font-size:14px}
QLabel#bold {font-weight:600}
QLabel#unit {font:500 20px "Segoe UI"}
QLabel#big {font:700 42px "Segoe UI";color:#16161c}
QLabel#medium {font:600 30px "Segoe UI"}
QLabel#number {font:600 22px "Segoe UI"}
QLabel#clock {font:500 14px "Segoe UI"}
QPushButton, QComboBox, QDoubleSpinBox, QSpinBox {background:rgba(255,255,255,196);border:1px solid #dcdce4;
    padding:4px 10px; min-height:22px; border-radius:9px;color:#1c1c23;font-weight:500}
QComboBox {padding:4px 26px 4px 10px}
QComboBox::drop-down {subcontrol-origin:border; subcontrol-position:top right; width:24px; border:none; background:transparent}
QComboBox::down-arrow {image:none; width:0; height:0}
QPushButton#flat,QComboBox#flat,QPushButton#tab,QPushButton#disclose {background:transparent; border:1px solid transparent;}
QPushButton#disclose {text-align:left;min-height:26px;padding-left:10px}
QPushButton#disclose:hover {background:rgba(255,255,255,160)}
QPushButton#tab {font:bold 16px "Microsoft YaHei UI";padding:6px 18px;border-radius:13px}
QPushButton:hover,QComboBox:hover,QPushButton#flat:hover,QComboBox#flat:hover,QPushButton#tab:hover {background:rgba(255,255,255,135); border-color:rgba(255,255,255,190)}
QPushButton:checked,QPushButton#flat:checked,QPushButton#tab:checked {
background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #ffffff,stop:1 #f1f1f6);
border:1px solid white;border-bottom-color:#bcbcc5;color:#121218}
QPushButton#action {background:#323239;color:white;border:1px solid #303036}
QPushButton#action:hover {background:#50505b}
QPushButton#record:checked {background:#a9232b;color:white;border-color:#a9232b}
QPushButton:pressed,QPushButton#flat:pressed {background:#d1d1db}
QPushButton:disabled,QPushButton#flat:disabled,QComboBox:disabled,QDoubleSpinBox:disabled,QSpinBox:disabled,QPushButton#action:disabled {
color:#8e8e9a;background:rgba(244,244,248,145);border-color:rgba(130,130,148,48)}
QPushButton:focus,QComboBox:focus,QDoubleSpinBox:focus,QSpinBox:focus {border-color:#7d7d8c}
QPushButton::menu-indicator {image:none;width:0}
QMenu {background:#f8f8fb;color:#1b1b22;border:1px solid #dcdce6;outline:0;padding:6px}
QMenu::item {padding:7px 18px 7px 34px;border-radius:7px;margin:1px 2px;background:transparent}
QMenu::item:selected {background:#e6e6ef;color:#121218}
QMenu::item:disabled {color:#8c8c98;background:transparent}
QMenu::separator {height:1px;background:#e5e5ee;margin:5px 8px}
QMenu::indicator {width:0px;height:0px;image:none;background:transparent;border:none}
QComboBox QAbstractItemView {background:#f8f8fb;color:#1b1b22;border:1px solid #dcdce6;outline:0;padding:5px;
    selection-background-color:#e6e6ef;selection-color:#121218}
QComboBox QAbstractItemView::item {padding:6px 10px;border-radius:6px;min-height:22px}
QSpinBox, QDoubleSpinBox {padding:4px 24px 4px 9px; min-height:22px}
QSpinBox::up-button, QDoubleSpinBox::up-button {
    subcontrol-origin:border; subcontrol-position:top right; width:22px;
    background:transparent; border:none; border-left:1px solid #e4e4ec; border-top-right-radius:8px}
QSpinBox::down-button, QDoubleSpinBox::down-button {
    subcontrol-origin:border; subcontrol-position:bottom right; width:22px;
    background:transparent; border:none; border-left:1px solid #e4e4ec; border-top:1px solid #ececf2; border-bottom-right-radius:8px}
QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover,
QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover {background:rgba(28,28,40,14)}
QSpinBox::up-button:pressed, QDoubleSpinBox::up-button:pressed,
QSpinBox::down-button:pressed, QDoubleSpinBox::down-button:pressed {background:rgba(28,28,40,28)}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow,
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {image:none; width:0; height:0}
QLabel#amber {color:#87581d;font-size:13px}
QLabel#muted {color:#64646d;font-size:13px}
QLabel#alarmBadge {color:#a9232b;font-weight:600;font-size:13px}
QScrollArea#control {background:transparent;border:none}
QScrollBar:vertical {width:8px; background:transparent; margin:0}
QScrollBar::handle:vertical {background:rgba(164,164,178,165); min-height:36px; border-radius:4px}
QScrollBar::handle:vertical:hover {background:rgba(130,130,146,210)}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {height:0; background:none}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {background:none}
QCheckBox {spacing:6px}
QSlider::groove:horizontal {height:4px;background:#c9c9d1;border-radius:2px}
QSlider::sub-page:horizontal {background:#494952;border-radius:2px}
QSlider::handle:horizontal {background:#fafaff;border:1px solid #9b9ba7;width:14px;margin:-6px 0;border-radius:8px}
QStatusBar {font-size:13px;color:#333341}
QStatusBar::item {border:0}
QToolTip {background:#fff;color:#17171e;padding:5px;border:1px solid #ceced5}
"""

def scaled_style(width,height):
    """Use logical sizes. Qt applies the physical screen's DPI scaling."""
    import re
    factor=max(1.,min(1.55,width/1620,height/990))
    return re.sub(r'(\d+)px',lambda m:str(round(int(m[1])*factor))+'px',CSS)
paths={
 'wave':'M1 8 Q5 3 11 6 T23 4 M1 14 Q5 9 11 12 T23 10 M1 20 Q5 15 11 18 T23 16',
 'pointer':'M5 3 L20 13 L13 14 L17 21 L14 22 L10 15 L5 20 Z',
 'camera':'M3 7H7L9 4H15L17 7H21Q23 7 23 9V19Q23 21 21 21H3Q1 21 1 19V9Q1 7 3 7Z M16 13A4 4 0 1 1 8 13A4 4 0 1 1 16 13',
 'plus':'M12 3V21M3 12H21',
 'box':'M3 8V4H7 M11 4H14 M18 4H21V8 M21 11V14 M21 17V20H17 M13 20H10 M6 20H3V16 M3 13V11',
 'undo':'M4 9H15C23 9 23 20 15 20H11 M9 4L4 9L9 14',
 'temp':'M9 13V5A3 3 0 0 1 15 5V13A5 5 0 1 1 9 13Z M12 8V18',
 'fit':'M3 9V3H9 M15 3H21V9 M21 15V21H15 M9 21H3V15 M14 12A2 2 0 1 1 10 12A2 2 0 1 1 14 12',
 'trend':'M2 17L8 10L13 15L22 5',
 'folder':'M2 19V5Q2 4 3 4H9L12 7H20Q22 7 22 9V19Q22 20 21 20H3Z M2 10H22',
 'play':'M6 4 L20 12L6 20 Z','pause':'M8 5V19M16 5V19',
 'stop':'M5 5H19V19H5Z', 'chev':'M8 5L15 12L8 19','down':'M5 9L12 16L19 9',
 'export':'M12 15V2M7 7L12 2L17 7M4 11V20H20V11',
 'usb':'M6 8H18V11A6 6 0 0 1 6 11Z M9 3V8M15 3V8M12 17V22',
 'refresh':'M20 10A8 8 0 1 0 19 16 M20 4V10H14',
 'iris':'M22 12A10 10 0 1 1 2 12A10 10 0 1 1 22 12M7 4L13 14 M18 4L12 14 M22 14H10 M17 20L11 10 M6 20L12 10 M2 10H14',
 'gain':'M4 20V15M10 20V11M16 20V7M22 20V3',
 'pauseAuto':'M7 5V19M16 5V19',
 'close':'M6 6L18 18M6 18L18 6',
 'tick':'M3 13L9 19L21 5',
 'record':'M19 12A7 7 0 1 1 5 12A7 7 0 1 1 19 12',
 'hot':'M12 4L22 21H2Z','cold':'M12 20L22 3H2Z',
 'more':'M4 12h.1M12 12h.1M20 12h.1',
 'line':'M5 19L19 5 M5 19m-2.2 0a2.2 2.2 0 1 0 4.4 0a2.2 2.2 0 1 0 -4.4 0 M19 5m-2.2 0a2.2 2.2 0 1 0 4.4 0a2.2 2.2 0 1 0 -4.4 0',
 'rotate':'M20 12a8 8 0 1 1-2.3-5.7 M20 4v5h-5',
 'flip_h':'M12 3v18 M8 7L3 12l5 5z M16 7l5 5-5 5z',
 'flip_v':'M3 12h18 M7 8l5-5 5 5z M7 16l5 5 5-5z',
 'delta':'M12 4L21 20H3Z',
 'bell':'M6 16v-5a6 6 0 1 1 12 0v5l2 2H4z M10 21h4',
 'iso':'M3 17l5-5 4 3 6-7 3 2 M3 10h18',
 'lock':'M6 11h12v9H6z M8 11V8a4 4 0 0 1 8 0v3',
 'step_prev':'M6 5v14 M18 5L9 12l9 7z',
 'step_next':'M18 5v14 M6 5l9 7-9 7z',
 'flame':'M12 3c1.5 3 5 4.8 5 9a5 5 0 1 1-10 0c0-2.5 1.5-4.3 2.7-5.5-.1 1.5.7 2.5 1.8 2.5C11.4 7 12 5 12 3z',
 'trash':'M4 7h16 M9 7V4h6v3 M7 7l1 13h8l1-13',
 'sliders':'M4 6h16 M4 12h16 M4 18h16 M9 4v4 M15 10v4 M10 16v4',
 'tag':'M4 12V5h7l9 9-7 7z M8.5 8.5h.1',
 'csv':'M6 3h9l4 4v14H6z M14 3v5h5 M9 13h6 M9 17h4'
}

def icon(name,color=INK):
    fill=color if name in ('record','hot','cold','stop') else 'none'
    width=2.7 if name in ('wave','pause','more','pauseAuto') else 1.85
    svg=f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="{paths[name]}" fill="{fill}" stroke="{color}" stroke-width="{width}" stroke-linecap="round" stroke-linejoin="round"/></svg>'
    pix=G.QPixmap(96,96)
    pix.fill(Qt.GlobalColor.transparent)
    p=G.QPainter(pix)
    QtSvg.QSvgRenderer(svg.encode()).render(p)
    p.end()
    return G.QIcon(pix)

def glyph(key,size=19,color=INK):
    l=Q.QLabel()
    l.setFixedSize(size,size)
    l.setPixmap(icon(key,color).pixmap(C.QSize(size,size),l.devicePixelRatioF()))
    return l

def label(text='',style=''):
    w=Q.QLabel(text)
    w.setObjectName(style)
    return w

def button(text,action=None,check=False,*,image=None,style='',tip=''):
    b=Q.QPushButton(text)
    b.setObjectName(style)
    b.setCheckable(check)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    if action:b.clicked.connect(action)
    if image:
        b.setIcon(icon(image,RED if image=='record' else INK))
        b.setIconSize(C.QSize(19,19))
    if tip:
        b.setToolTip(tip)
        b.setAccessibleName(tip)
    return b

def row(layout,*items,spacing=9):
    r=Q.QHBoxLayout()
    r.setSpacing(spacing)
    for obj in items:
        if obj is None:r.addStretch()
        elif isinstance(obj,int):r.addSpacing(obj)
        else:r.addWidget(obj)
    layout.addLayout(r)
    return r

def divider(vertical=False):
    d=Q.QFrame()
    if vertical:d.setFixedSize(1,21)
    else:d.setFixedHeight(1)
    d.setStyleSheet('background:rgba(50,48,68,33)')
    return d

class Surface(Q.QWidget):
    def __init__(self,tone):
        super().__init__()
        self.tone=tone

    def paintEvent(self,event):
        p=G.QPainter(self)
        p.setRenderHint(G.QPainter.RenderHint.Antialiasing)
        r=C.QRectF(self.rect())
        g=G.QLinearGradient(0,0,self.width(),self.height())
        if self.tone=='base':
            for t,c in [(0,'#e2e2e9'),(.44,'#eeeeF3'),(.78,'#e3e2ea'),(1,'#eeedf1')]:
                g.setColorAt(t,G.QColor(c))
            p.fillRect(self.rect(),g)
        else:
            r.adjust(1,1,-1,-1)
            if self.tone=='paper':
                g.setColorAt(0,G.QColor('#fdfdfd'))
                g.setColorAt(1,G.QColor('#f7f7fa'))
            elif self.tone=='side':
                for t,c in [(0,'#faf8fb'),(.27,'#f5f0f5'),(.64,'#eae9f1'),(1,'#f0eff3')]:
                    g.setColorAt(t,G.QColor(c))
            else:
                g.setColorAt(0,G.QColor(255,255,255,110))
                g.setColorAt(1,G.QColor(250,250,255,69))
            p.setPen(G.QPen(G.QColor(255,255,255,210),1.35))
            p.setBrush(g)
            p.drawRoundedRect(r,16,16)
            if self.tone=='side':
                blush=G.QRadialGradient(0,r.height()*.60,r.width()*.86)
                blush.setColorAt(0,G.QColor(253,205,222,62))
                blush.setColorAt(1,G.QColor(253,205,222,0))
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(blush)
                p.drawRoundedRect(r,16,16)
        p.end()

def card(horizontal=False,pad=14,tone='bar'):
    c=Surface(tone)
    lay=(Q.QHBoxLayout if horizontal else Q.QVBoxLayout)(c)
    lay.setContentsMargins(pad,pad,pad,pad)
    lay.setSpacing(8)
    return c,lay


def _paint_spin_chevrons(widget):
    opt = Q.QStyleOptionSpinBox()
    widget.initStyleOption(opt)
    style = widget.style()
    up_rect = style.subControlRect(Q.QStyle.ComplexControl.CC_SpinBox, opt, Q.QStyle.SubControl.SC_SpinBoxUp, widget)
    dn_rect = style.subControlRect(Q.QStyle.ComplexControl.CC_SpinBox, opt, Q.QStyle.SubControl.SC_SpinBoxDown, widget)
    p = G.QPainter(widget)
    p.setRenderHint(G.QPainter.RenderHint.Antialiasing)
    col = G.QColor('#3a3a46' if widget.isEnabled() else '#a5a5b0')
    p.setPen(G.QPen(col, 1.45, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.setBrush(Qt.BrushStyle.NoBrush)
    for rect, up in ((up_rect, True), (dn_rect, False)):
        if rect.isValid() and rect.width() >= 8 and rect.height() >= 6:
            cx = rect.center().x()
            cy = rect.center().y() + (0.6 if up else -0.4)
            dx = 3.2
            dy = 1.9 if up else -1.9
            path = G.QPainterPath()
            path.moveTo(cx - dx, cy + dy)
            path.lineTo(cx, cy - dy)
            path.lineTo(cx + dx, cy + dy)
            p.drawPath(path)
    p.end()


class SilverSpinBox(Q.QSpinBox):
    """Flat Silver Workstation integer spinbox with vector chevrons."""
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

    def paintEvent(self, event):
        super().paintEvent(event)
        _paint_spin_chevrons(self)

    def wheelEvent(self, event):
        if not self.hasFocus():
            event.ignore()
            return
        super().wheelEvent(event)


class SilverDoubleSpinBox(Q.QDoubleSpinBox):
    """Flat Silver Workstation decimal spinbox with vector chevrons."""
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

    def paintEvent(self, event):
        super().paintEvent(event)
        _paint_spin_chevrons(self)

    def wheelEvent(self, event):
        if not self.hasFocus():
            event.ignore()
            return
        super().wheelEvent(event)


class SilverComboBox(Q.QComboBox):
    """Flat Silver Workstation combo box with a single vector downward chevron."""
    def showPopup(self):
        super().showPopup()
        from . import win_chrome
        win_chrome.apply_popup_round(self.view().window())

    def paintEvent(self, event):
        super().paintEvent(event)
        opt = Q.QStyleOptionComboBox()
        self.initStyleOption(opt)
        rect = self.style().subControlRect(
            Q.QStyle.ComplexControl.CC_ComboBox, opt, Q.QStyle.SubControl.SC_ComboBoxArrow, self
        )
        if not rect.isValid() or rect.width() < 8:
            rect = C.QRect(self.width() - 24, 0, 24, self.height())
        p = G.QPainter(self)
        p.setRenderHint(G.QPainter.RenderHint.Antialiasing)
        col = G.QColor('#3a3a46' if self.isEnabled() else '#a5a5b0')
        p.setPen(G.QPen(col, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.setBrush(Qt.BrushStyle.NoBrush)
        cx, cy = rect.center().x(), rect.center().y() + 0.5
        dx, dy = 3.6, 2.1
        path = G.QPainterPath()
        path.moveTo(cx - dx, cy - dy)
        path.lineTo(cx, cy + dy)
        path.lineTo(cx + dx, cy - dy)
        p.drawPath(path)
        p.end()


class SilverMenu(Q.QMenu):
    """Rounded Silver Workstation menu with vector radio dots and checkboxes."""
    def showEvent(self, event):
        super().showEvent(event)
        from . import win_chrome
        win_chrome.apply_popup_round(self)

    def paintEvent(self, event):
        super().paintEvent(event)
        p = G.QPainter(self)
        p.setRenderHint(G.QPainter.RenderHint.Antialiasing)
        teal = G.QColor(TEAL)
        teal_ring = G.QColor(0, 134, 125, 95)
        muted = G.QColor('#b8b8c4')
        for act in self.actions():
            if not act.isVisible() or act.isSeparator() or not act.isCheckable():
                continue
            r = self.actionGeometry(act)
            if not r.isValid():
                continue
            cx = r.left() + 18.0
            cy = r.center().y() + 0.5
            ag = act.actionGroup()
            is_radio = ag is not None and ag.isExclusive()
            if is_radio:
                if act.isChecked():
                    p.setPen(G.QPen(teal_ring, 1.4))
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    p.drawEllipse(C.QPointF(cx, cy), 6.2, 6.2)
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(teal)
                    p.drawEllipse(C.QPointF(cx, cy), 3.4, 3.4)
                else:
                    p.setPen(G.QPen(muted, 1.25))
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    p.drawEllipse(C.QPointF(cx, cy), 5.4, 5.4)
            else:
                box = C.QRectF(cx - 6.5, cy - 6.5, 13.0, 13.0)
                if act.isChecked():
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(teal)
                    p.drawRoundedRect(box, 3.5, 3.5)
                    p.setPen(G.QPen(G.QColor('white'), 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    chk = G.QPainterPath()
                    chk.moveTo(cx - 3.3, cy + 0.1)
                    chk.lineTo(cx - 1.0, cy + 2.6)
                    chk.lineTo(cx + 3.5, cy - 2.6)
                    p.drawPath(chk)
                else:
                    p.setPen(G.QPen(muted, 1.25))
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    p.drawRoundedRect(box, 3.5, 3.5)
        p.end()


class Switch(Q.QAbstractButton):
    """Keyboard-accessible switch. Hardware state is supplied by readback."""
    def __init__(self, name, action):
        super().__init__()
        self.setAccessibleName(name)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setCheckable(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(Q.QSizePolicy.Policy.Fixed,Q.QSizePolicy.Policy.Fixed)
        self.clicked.connect(action)
        self.animation=C.QVariantAnimation(self)
        self.animation.setDuration(125)
        self.progress=0.
        self.animation.valueChanged.connect(self.animate)
        self.toggled.connect(self.transition)

    def sizeHint(self):
        h=max(28,self.fontMetrics().height()+7)
        return C.QSize(round(h*1.85),h)

    def transition(self,checked):
        self.animation.stop()
        if not self.isVisible():
            self.animate(float(checked))
            return
        self.animation.setStartValue(self.progress)
        self.animation.setEndValue(float(checked))
        self.animation.start()

    def animate(self,value):
        self.progress=value
        self.update()

    def paintEvent(self,e):
        p=G.QPainter(self)
        p.setRenderHint(G.QPainter.RenderHint.Antialiasing)
        r=C.QRectF(self.rect()).adjusted(2,2,-2,-2)
        shade=G.QColor('#207968' if self.isChecked() else '#898993')
        if self.underMouse():shade=shade.darker(110)
        if not self.isEnabled():shade.setAlpha(105)
        p.setBrush(shade)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(r,r.height()/2,r.height()/2)
        p.setBrush(G.QColor('white'))
        d=r.height()-6
        p.drawEllipse(C.QRectF(5+self.progress*(r.width()-r.height()),5,d,d))
        if self.hasFocus():
            p.setPen(G.QColor('#50505c'))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(r.adjusted(-1,-1,1,1),r.height()/2,r.height()/2)
        p.end()


class CaptionButton(Q.QAbstractButton):
    """Vector window control button matched to the Silver Workstation header."""
    def __init__(self, kind, tip=''):
        super().__init__()
        self.kind = kind
        self._scale = 1.0
        self._winHover = False
        self._winPressed = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        if tip:
            self.setToolTip(tip)
            self.setAccessibleName(tip)
        self.setScale(1.0)

    def setKind(self, kind):
        if self.kind != kind:
            self.kind = kind
            self.update()

    def setScale(self, factor):
        self._scale = float(factor)
        self.setFixedSize(round(38 * self._scale), round(34 * self._scale))
        self.update()

    def setWinHover(self, active):
        active = bool(active)
        if self._winHover != active:
            self._winHover = active
            self.update()

    def setWinPressed(self, active):
        active = bool(active)
        if self._winPressed != active:
            self._winPressed = active
            self.update()

    def isWinPressed(self):
        return self._winPressed

    def paintEvent(self, event):
        p = G.QPainter(self)
        p.setRenderHint(G.QPainter.RenderHint.Antialiasing)
        r = C.QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        hovered = self.underMouse() or self._winHover
        pressed = self.isDown() or self._winPressed
        radius = 9.0 * self._scale

        is_close = self.kind == 'close'
        glyph_color = G.QColor(INK)
        if pressed:
            if is_close:
                p.setBrush(G.QColor('#b32524'))
                p.setPen(Qt.PenStyle.NoPen)
                glyph_color = G.QColor('white')
            else:
                p.setBrush(G.QColor('#d1d1db'))
                p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(r, radius, radius)
        elif hovered:
            if is_close:
                p.setBrush(G.QColor('#d73432'))
                p.setPen(Qt.PenStyle.NoPen)
                glyph_color = G.QColor('white')
            else:
                p.setBrush(G.QColor(255, 255, 255, 165))
                p.setPen(G.QPen(G.QColor(255, 255, 255, 215), 1.0))
            p.drawRoundedRect(r, radius, radius)

        cx, cy = r.center().x(), r.center().y()
        s = 10.5 * self._scale
        half = s / 2.0
        stroke = max(1.25, 1.35 * self._scale)
        pen = G.QPen(glyph_color, stroke, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)

        if self.kind == 'minimize':
            p.drawLine(C.QPointF(cx - half, cy), C.QPointF(cx + half, cy))
        elif self.kind == 'maximize':
            p.drawRoundedRect(C.QRectF(cx - half, cy - half, s, s), 1.4 * self._scale, 1.4 * self._scale)
        elif self.kind == 'restore':
            front_s = 8.4 * self._scale
            shift = 2.6 * self._scale
            fx = cx - front_s / 2.0 - shift / 2.0
            fy = cy - front_s / 2.0 + shift / 2.0
            bx = fx + shift
            by = fy - shift
            # Back L-shaped outline (top + right) so the two squares don't overlap.
            rad = 1.1 * self._scale
            path = G.QPainterPath()
            path.moveTo(bx, fy)
            path.lineTo(bx, by + rad)
            path.quadTo(bx, by, bx + rad, by)
            path.lineTo(bx + front_s - rad, by)
            path.quadTo(bx + front_s, by, bx + front_s, by + rad)
            path.lineTo(bx + front_s, by + front_s - rad)
            path.quadTo(bx + front_s, by + front_s, bx + front_s - rad, by + front_s)
            path.lineTo(fx + front_s, by + front_s)
            p.drawPath(path)
            p.drawRoundedRect(C.QRectF(fx, fy, front_s, front_s), rad, rad)
        elif self.kind == 'close':
            h = 4.9 * self._scale
            p.drawLine(C.QPointF(cx - h, cy - h), C.QPointF(cx + h, cy + h))
            p.drawLine(C.QPointF(cx + h, cy - h), C.QPointF(cx - h, cy + h))

        p.end()


class TitleSpace(Q.QWidget):
    def mousePressEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton:
            self.window().windowHandle().startSystemMove()

    def mouseDoubleClickEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton:
            w=self.window()
            w.showNormal() if w.isMaximized() else w.showMaximized()
