"""Layout and controls for the Tiny1-B silver desktop workbench."""
from .qt_binding import C, G, Q, Qt, QProcess
from .silver import (
    CaptionButton,
    SilverComboBox,
    SilverDoubleSpinBox,
    SilverMenu,
    SilverSpinBox,
    Surface,
    Switch,
    TitleSpace,
    button,
    card,
    divider,
    glyph,
    icon,
    label,
    row,
    INK,
    RED,
    TEAL,
)
from .analysis import EMISSIVITY_PRESETS, UNITS
from .thermal import PALETTES
import pyqtgraph as pg


def _make_disclose_section(w, title_text, icon_key, right_badge_attr=None):
    btn = button(title_text, check=True, image=icon_key, style='disclose')
    badge = label('', 'meta') if right_badge_attr else None
    if right_badge_attr:
        setattr(w, right_badge_attr, badge)
    box, lay = card(False, 8)
    box.hide()

    def _toggle(show, _box=box, _btn=btn):
        _box.setVisible(show)
        _btn.setChecked(show)

    btn.toggled.connect(_toggle)
    return btn, badge, box, lay


def build(w, Canvas):
    w.setWindowIcon(icon('wave'))
    w.root = Surface('base')
    w.setCentralWidget(w.root)
    base = Q.QVBoxLayout(w.root)
    base.setContentsMargins(10, 6, 10, 4)
    base.setSpacing(7)

    w.pages = Q.QStackedWidget()
    w.tabs = Q.QButtonGroup(w)
    w.measureTab = button('实时测量', check=True, style='tab')
    w.deviceTab = button('设备控制', check=True, style='tab')
    for i, tab in enumerate((w.measureTab, w.deviceTab)):
        w.tabs.addButton(tab, i)
    w.tabs.idClicked.connect(w.pageChanged)
    w.measureTab.setChecked(True)

    w.source = label('未连接', 'note')
    w.linkDot = glyph('record', 12, '#777780')
    w.gainLabel = label('', 'note')
    w.connectBtn = button('连接设备', w.connectChoice, image='usb')
    w.connectionMenu = SilverMenu(w)
    w.connectionMenu.aboutToShow.connect(w.syncUi)
    w.libusbkAction = w.connectionMenu.addAction('原生直连   ·   libusbK（免 UAC）')
    w.plainAction = w.connectionMenu.addAction('普通预览   ·   Windows UVC')
    w.nativeAction = w.connectionMenu.addAction('控制预览   ·   临时共享 USB (usbipd)')
    for item in (w.libusbkAction, w.plainAction, w.nativeAction):
        item.setCheckable(True)
    w.libusbkAction.triggered.connect(w.openLibusbK)
    w.plainAction.triggered.connect(lambda: w.toggleCamera())
    w.nativeAction.triggered.connect(w.openNative)
    w.modeMenu = button('', image='down', style='flat', tip='选择连接方式')
    w.modeMenu.setMenu(w.connectionMenu)

    w.recordBtn = button('开始录制', w.record, True, image='record', style='record', tip='开始/停止录制 (Ctrl+R)')
    w.recordBtn.setEnabled(False)
    w.recordMenu = SilverMenu(w)
    fmt_group = G.QActionGroup(w)
    fmt_group.setExclusive(True)
    w.recFmtActions = {}
    for label_txt, key in [
        ('无损压缩 (.t1b)', 't1b'),
        ('MP4 视频 (.mp4)', 'mp4'),
        ('双路录制 (.t1b + .mp4)', 'dual'),
        ('原始未压缩 (.raw)', 'raw'),
    ]:
        act = w.recordMenu.addAction(label_txt)
        act.setCheckable(True)
        act.setChecked(w._initPrefs['rec_format'] == key)
        act.triggered.connect(lambda _, k=key: w.setRecFormat(k))
        fmt_group.addAction(act)
        w.recFmtActions[key] = act
    w.recordMenu.addSeparator()
    w.recCurveAction = w.recordMenu.addAction('同步记录温度曲线 (.csv)')
    w.recCurveAction.setCheckable(True)
    w.recCurveAction.setChecked(w._initPrefs['rec_curve'])
    w.recCurveAction.toggled.connect(w.setRecCurve)
    w.recordMenu.addSeparator()
    res_group = G.QActionGroup(w)
    res_group.setExclusive(True)
    w.recResActions = {}
    for label_txt, key in [
        ('MP4 画质：超分 (1024×768)', 'sr'),
        ('MP4 画质：原始 (256×192)', 'raw'),
    ]:
        act = w.recordMenu.addAction(label_txt)
        act.setCheckable(True)
        act.setChecked(w._initPrefs['rec_mp4_res'] == key)
        act.triggered.connect(lambda _, k=key: w.setRecMp4Res(k))
        res_group.addAction(act)
        w.recResActions[key] = act
    w.recOverlayAction = w.recordMenu.addAction('MP4 含色标与标记')
    w.recOverlayAction.setCheckable(True)
    w.recOverlayAction.setChecked(w._initPrefs['rec_mp4_overlay'])
    w.recOverlayAction.toggled.connect(w.setRecMp4Overlay)
    w.recordMenu.addSeparator()
    w.recDirInfo = w.recordMenu.addAction('')
    w.recDirInfo.setEnabled(False)
    w.recordMenu.addAction('更改保存目录…').triggered.connect(w.chooseRecordDir)
    w.recordMenu.addAction('打开保存目录').triggered.connect(w.openRecordDir)
    w.recordMenu.aboutToShow.connect(w.refreshRecordMenu)
    w.recordOptBtn = button('', image='down', style='flat', tip='录制格式与保存目录')
    w.recordOptBtn.setMenu(w.recordMenu)

    w.snapBtn = button('快照', w.snapshot, image='camera', tip='保存 PNG 与原始帧 (Space)')
    w.recordBtn.setShortcut('Ctrl+R')
    w.snapshotKey = G.QShortcut(G.QKeySequence('Space'), w)
    w.snapshotKey.activated.connect(w.shortSnapshot)
    w.shutterKey = G.QShortcut(G.QKeySequence('F5'), w)
    w.shutterKey.activated.connect(w.manualShutter)
    w.autoKey = G.QShortcut(G.QKeySequence('F6'), w)
    w.autoKey.activated.connect(w.toggleAuto)
    w.openBtn = button('打开记录', w.openFile, image='folder', style='flat')

    w.job = QProcess(w)
    w.job.finished.connect(w.exportDone)
    w.job.errorOccurred.connect(w.exportError)

    # Custom Windows titlebar
    w.dragSpace = TitleSpace()
    w.dragSpace.setMinimumSize(22, 30)
    w.titleBar = Q.QWidget()
    w.header = Q.QHBoxLayout(w.titleBar)
    w.header.setContentsMargins(4, 2, 2, 2)
    w.header.setSpacing(6)
    w.winDivider = divider(True)
    w.minBtn = CaptionButton('minimize', '最小化')
    w.maxBtn = CaptionButton('maximize', '最大化')
    w.closeBtn = CaptionButton('close', '关闭')
    w.minBtn.clicked.connect(w.showMinimized)
    w.maxBtn.clicked.connect(w.toggleMaximized)
    w.closeBtn.clicked.connect(w.close)
    winBox = Q.QWidget()
    winLayout = Q.QHBoxLayout(winBox)
    winLayout.setContentsMargins(0, 0, 0, 0)
    winLayout.setSpacing(4)
    for b in (w.minBtn, w.maxBtn, w.closeBtn):
        winLayout.addWidget(b, 0, Qt.AlignmentFlag.AlignVCenter)
    for obj in (6, glyph('wave', 31), label('Tiny1-B', 'wordmark'), 14, w.measureTab, w.deviceTab,
                w.dragSpace, w.linkDot, w.source, w.gainLabel, divider(True), w.connectBtn, w.modeMenu,
                w.snapBtn, w.recordBtn, w.recordOptBtn, w.winDivider, winBox):
        if isinstance(obj, int):
            w.header.addSpacing(obj)
        else:
            w.header.addWidget(obj, 0, Qt.AlignmentFlag.AlignVCenter)
    w.header.setStretch(6, 1)
    w.dragSpace.setSizePolicy(Q.QSizePolicy.Policy.Expanding, Q.QSizePolicy.Policy.Expanding)
    for el in (w.winDivider, winBox):
        el.setVisible(w.customChrome)
    base.addWidget(w.titleBar)
    base.addWidget(w.pages, 1)

    # --- Measure Page ---
    measure = Q.QWidget()
    w.pages.addWidget(measure)
    layout = Q.QVBoxLayout(measure)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(7)

    bar, tools = card(True, 7)
    tools.setSpacing(4)
    layout.addWidget(bar)
    w.tools = Q.QButtonGroup(w)
    w.toolKeys = {}
    for key, text, img, tip in [
        ('pick', '', 'pointer', '指针 · 拖动目标 / 缩放平移'),
        ('spot', '测点', 'plus', '点击放置或选中测点 (最多 5 个)'),
        ('roi', '选区', 'box', '拖动绘制选区 (最多 5 个)'),
        ('line', '剖面', 'line', '拖动绘制温度剖面线 (最多 3 条)'),
    ]:
        b = button(text, lambda _, v=key: w.chooseTool(v), True, image=img, style='flat', tip=tip)
        w.tools.addButton(b)
        w.toolKeys[key] = b
        tools.addWidget(b)
    w.toolKeys['A1'] = w.toolKeys['roi']
    w.toolKeys['pick'].setChecked(True)
    w.tool = 'pick'

    w.undoBtn = button('', w.undo, style='flat', image='undo', tip='撤销 (Ctrl+Z)')
    w.undoBtn.setShortcut('Ctrl+Z')
    w.undoBtn.setEnabled(False)
    tools.addWidget(w.undoBtn)
    tools.addWidget(divider(True))

    w.high = Q.QCheckBox('最高')
    w.low = Q.QCheckBox('最低')
    w.showTagVals = Q.QCheckBox('标值')
    w.showTagVals.setToolTip('在热图标签中显示温度数值')
    w.high.setChecked(True)
    w.low.setChecked(True)
    w.showTagVals.setChecked(w._initPrefs['show_tag_values'])
    for c in (w.high, w.low):
        c.setCursor(Qt.CursorShape.PointingHandCursor)
        c.toggled.connect(w.measure)
        tools.addSpacing(5)
        tools.addWidget(c)
    w.showTagVals.setCursor(Qt.CursorShape.PointingHandCursor)
    w.showTagVals.toggled.connect(w.onTagValsToggled)
    tools.addSpacing(5)
    tools.addWidget(w.showTagVals)

    w.refDeltaBtn = button('ΔT', w.setRefDelta, check=True, image='delta', style='flat', tip='以当前帧为参考，显示相对温升')
    tools.addSpacing(4)
    tools.addWidget(w.refDeltaBtn)
    tools.addStretch()

    w.pal = SilverComboBox()
    w.pal.setObjectName('flat')
    w.pal.setToolTip('调色板')
    w.pal.setIconSize(C.QSize(44, 15))
    for name, colors in PALETTES.items():
        g = G.QLinearGradient(0, 0, 144, 0)
        for i, c in enumerate(colors):
            g.setColorAt(i / (len(colors) - 1), G.QColor('#' + c))
        pm = G.QPixmap(144, 44)
        pm.fill(Qt.GlobalColor.transparent)
        painter = G.QPainter(pm)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(g)
        painter.drawRoundedRect(0, 0, 144, 44, 9, 9)
        painter.end()
        w.pal.addItem(G.QIcon(pm), name)
    idx_pal = w.pal.findText(w._initPrefs['palette'])
    if idx_pal >= 0:
        w.pal.setCurrentIndex(idx_pal)

    w.mode = SilverComboBox()
    w.mode.setObjectName('flat')
    w.mode.setToolTip('仅影响显示，测温使用原始矩阵')
    for text, key in [('多帧融合 (自适应)', '自适应'), ('双三次 4×', '双三次'), ('双线性 4×', '双线性'), ('原始像素', '原始')]:
        w.mode.addItem(text, key)
    idx_mode = w.mode.findData(w._initPrefs['enhance_mode'])
    if idx_mode >= 0:
        w.mode.setCurrentIndex(idx_mode)

    w.geomMenu = SilverMenu(w)
    w.rotAction = w.geomMenu.addAction('顺时针旋转 90°')
    w.rotAction.triggered.connect(w.rotateCW)
    w.flipHAction = w.geomMenu.addAction('水平镜像')
    w.flipHAction.setCheckable(True)
    w.flipHAction.setChecked(w._initPrefs['flip_h'])
    w.flipHAction.toggled.connect(w.setFlipH)
    w.flipVAction = w.geomMenu.addAction('垂直镜像')
    w.flipVAction.setCheckable(True)
    w.flipVAction.setChecked(w._initPrefs['flip_v'])
    w.flipVAction.toggled.connect(w.setFlipV)
    w.geomMenu.addSeparator()
    w.geomResetAction = w.geomMenu.addAction('重置方向')
    w.geomResetAction.triggered.connect(w.resetGeometry)
    w.geomBtn = button('', image='rotate', style='flat', tip='旋转与镜像')
    w.geomBtn.setMenu(w.geomMenu)

    w.view = Canvas(w)
    w.fitBtn = button('适应窗口', w.view.fit, image='fit', style='flat', tip='复位缩放 (F)')
    w.fitBtn.setShortcut('F')
    tools.addWidget(w.pal)
    tools.addWidget(divider(True))
    tools.addWidget(w.mode)
    tools.addWidget(divider(True))
    tools.addWidget(w.geomBtn)
    tools.addWidget(w.fitBtn)

    # Vertical split: main area + bottom trend/profile dock
    w.split = Q.QSplitter(Qt.Orientation.Vertical)
    w.split.setChildrenCollapsible(False)
    w.split.setHandleWidth(7)
    layout.addWidget(w.split, 1)

    main = Q.QWidget()
    content = Q.QHBoxLayout(main)
    content.setContentsMargins(0, 0, 0, 0)
    content.setSpacing(6)
    w.split.addWidget(main)

    image = Q.QWidget()
    lay = Q.QVBoxLayout(image)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(3)
    lay.addWidget(w.view, 1)
    content.addWidget(image, 1)

    # Playback transport bar
    w.transport, strip = card(True, 4)
    strip.setSpacing(4)
    lay.addWidget(w.transport)
    w.playBtn = button('播放', w.play, image='play', style='flat')
    w.prevFrameBtn = button('', lambda: w.stepFrame(-1), image='step_prev', style='flat', tip='上一帧 (←)')
    w.nextFrameBtn = button('', lambda: w.stepFrame(1), image='step_next', style='flat', tip='下一帧 (→)')
    w.prevKey = G.QShortcut(G.QKeySequence(Qt.Key.Key_Left), w)
    w.nextKey = G.QShortcut(G.QKeySequence(Qt.Key.Key_Right), w)
    w.prevKey.activated.connect(lambda: w.shortStep(-1))
    w.nextKey.activated.connect(lambda: w.shortStep(1))
    w.speedBox = SilverComboBox()
    w.speedBox.setObjectName('flat')
    w.speedBox.setToolTip('回放速度')
    for text, mult in [('0.25×', 0.25), ('0.5×', 0.5), ('1×', 1.0), ('2×', 2.0)]:
        w.speedBox.addItem(text, mult)
    w.speedBox.setCurrentIndex(2)
    w.speedBox.currentIndexChanged.connect(w.onSpeedChanged)
    w.slider = Q.QSlider(Qt.Orientation.Horizontal)
    w.slider.setTracking(False)
    w.slider.sliderPressed.connect(w.pause)
    w.slider.valueChanged.connect(w.userSeek)
    w.stamp = label('0.00 s', 'clock')
    w.hotFrameBtn = button('', w.jumpHottestFrame, image='flame', style='flat', tip='跳至最热帧')
    w.exportMenu = SilverMenu(w)
    w.exportMenu.addAction('无标记 MP4').triggered.connect(lambda: w.exportMovie(overlays=False))
    w.exportMenu.addAction('含色标与标记 MP4').triggered.connect(lambda: w.exportMovie(overlays=True))
    w.exportMenu.addSeparator()
    w.exportMenu.addAction('当前帧温度矩阵 CSV').triggered.connect(w.exportFrameCsv)
    w.exportBtn = button('导出', image='export', style='flat', tip='导出视频或温度矩阵 CSV')
    w.exportBtn.setMenu(w.exportMenu)
    for item in (w.playBtn, w.prevFrameBtn, w.nextFrameBtn, w.speedBox, w.slider, w.stamp, w.hotFrameBtn, w.exportBtn):
        strip.addWidget(item)

    # Right Inspector (fixed scrollbar gutter prevents flicker)
    panel, col = card(False, 16, 'side')
    w.panel = panel
    w.inspector = Q.QScrollArea()
    w.inspector.setWidgetResizable(True)
    w.inspector.setWidget(panel)
    w.inspector.setFrameShape(Q.QFrame.Shape.NoFrame)
    w.inspector.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    w.inspector.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
    w.inspector.setStyleSheet('QScrollArea,QScrollArea>QWidget>QWidget{background:transparent}')
    w.inspector.setMinimumWidth(304)
    col.setSpacing(6)
    content.addWidget(w.inspector)

    w.unitBox = SilverComboBox()
    w.unitBox.setObjectName('flat')
    w.unitBox.setToolTip('温度单位')
    for u_str in UNITS:
        w.unitBox.addItem(u_str, u_str)
    idx_unit = w.unitBox.findData(w._initPrefs['unit'])
    if idx_unit >= 0:
        w.unitBox.setCurrentIndex(idx_unit)
    w.unitBox.currentIndexChanged.connect(w.onUnitChanged)
    row(col, label('测量读数', 'title'), None, w.unitBox)

    w.values = {}
    w.unitLabels = []
    col.addSpacing(4)
    for name, title, symbol, color in [('H', '最高温', 'hot', RED), ('L', '最低温', 'cold', TEAL), ('span', '温差', None, INK)]:
        val = label('—', 'medium' if name == 'span' else 'big')
        w.values[name] = val
        ul = label(w.unit, 'unit')
        w.unitLabels.append(ul)
        row(col, glyph(symbol, 15, color) if symbol else 15, label(title, 'section'), None, val, ul)

    w.deltaBadge = label('ΔT 相对模式', 'amber')
    w.deltaBadge.hide()
    row(col, w.deltaBadge, None)

    col.addWidget(divider())

    # Dynamic spots header + container
    w.values['Δ'] = label('—', 'note')
    w.deltaPairLabel = label('P2 − P1', 'meta')
    w.addSpotBtn = button('', lambda: w.addSpotAt((128, 96)), image='plus', style='flat', tip='添加测点')
    w.addSpotBtn.setFixedSize(26, 26)
    row(col, label('测点', 'section'), None, w.deltaPairLabel, w.values['Δ'], w.addSpotBtn, spacing=6)
    w.spotsContainer = Q.QVBoxLayout()
    w.spotsContainer.setSpacing(3)
    col.addLayout(w.spotsContainer)
    w.pointButtons = {}

    # Dynamic ROIs section (also aliased as w.areaBox for compatibility)
    w.roisSection, roi_head = card(False, 8)
    w.areaBox = w.roisSection
    w.area = label('', 'meta')
    w.area.setWordWrap(True)
    w.area.hide()
    row(roi_head, label('选区', 'bold'), None, button('清除', w.clearAreas, style='flat'))
    w.roisContainer = Q.QVBoxLayout()
    w.roisContainer.setSpacing(4)
    roi_head.addLayout(w.roisContainer)
    w.roisSection.hide()
    col.addWidget(w.roisSection)

    # Dynamic Lines section
    w.linesSection, line_head = card(False, 8)
    row(line_head, label('剖面线', 'bold'), None, button('清除', w.clearLines, style='flat'))
    w.linesContainer = Q.QVBoxLayout()
    w.linesContainer.setSpacing(4)
    line_head.addLayout(w.linesContainer)
    w.linesSection.hide()
    col.addWidget(w.linesSection)

    w.trendBtn = button('查看趋势 / 剖面', w.toggleTrend, True, image='trend', style='disclose')
    col.addWidget(w.trendBtn)

    col.addStretch(1)
    col.addWidget(divider())

    # Compact collapsible settings: Span, Emissivity, Isotherm, Alarm
    w.auto = Q.QCheckBox('自动')
    w.auto.setChecked(True)
    w.autoMode = SilverComboBox()
    w.autoMode.setObjectName('flat')
    w.autoMode.addItem('全幅', 'minmax')
    w.autoMode.addItem('P2–P98', 'percentile')
    idx_sm = w.autoMode.findData(w._initPrefs['span_mode'])
    if idx_sm >= 0:
        w.autoMode.setCurrentIndex(idx_sm)
    w.autoMode.currentIndexChanged.connect(w.onSpanModeChanged)
    w.lockSpanBtn = button('锁定', w.lockCurrentSpan, image='lock', style='flat', tip='锁定当前温区')

    w.lo, w.hi = SilverDoubleSpinBox(), SilverDoubleSpinBox()
    for box, val in [(w.lo, 20.0), (w.hi, 42.0)]:
        box.setRange(-100.0, 1000.0)
        box.setDecimals(1)
        box.setSingleStep(0.5)
        box.setValue(val)
        box.setEnabled(False)
        box.valueChanged.connect(w.draw)
    w.auto.toggled.connect(w.draw)

    w.rangeBtn, w.rangeLabel, w.rangeBox, rbox = _make_disclose_section(w, '显示温区', 'temp', 'rangeLabel')
    w.rangeBtn.setChecked(False)
    row(col, w.rangeBtn, None, w.rangeLabel)
    row(rbox, w.auto, w.autoMode, None, w.lockSpanBtn, spacing=4)
    row(rbox, w.lo, label('–'), w.hi, spacing=5)
    col.addWidget(w.rangeBox)

    # Emissivity
    w.emisBtn, w.emisLabel, w.emisBox, ebox = _make_disclose_section(w, '发射率', 'sliders', 'emisLabel')
    w.emisLabel.setText(f"ε {w._initPrefs['emissivity']:.2f}")
    w.emisPreset = SilverComboBox()
    w.emisPreset.setObjectName('flat')
    for pname, pval in EMISSIVITY_PRESETS:
        w.emisPreset.addItem(f'{pname} ({pval:.2f})', pval)
    w.emisPreset.currentIndexChanged.connect(w.onEmisPresetChanged)
    w.emisSpin = SilverDoubleSpinBox()
    w.emisSpin.setRange(0.05, 1.00)
    w.emisSpin.setSingleStep(0.01)
    w.emisSpin.setDecimals(2)
    w.emisSpin.setValue(w._initPrefs['emissivity'])
    w.emisSpin.valueChanged.connect(w.onEmissivityChanged)
    w.reflSpin = SilverDoubleSpinBox()
    w.reflSpin.setRange(-40.0, 500.0)
    w.reflSpin.setSingleStep(1.0)
    w.reflSpin.setDecimals(1)
    w.reflSpin.setValue(w._initPrefs['refl_temp_c'])
    w.reflSpin.valueChanged.connect(w.onReflTempChanged)
    row(col, w.emisBtn, None, w.emisLabel)
    ebox.addWidget(w.emisPreset)
    row(ebox, label('ε', 'meta'), w.emisSpin, 6, label('反射', 'meta'), w.reflSpin, spacing=4)
    col.addWidget(w.emisBox)

    # Isotherm
    w.isoBtn, w.isoLabel, w.isoBox, ibox = _make_disclose_section(w, '等温线', 'iso', 'isoLabel')
    w.isoLabel.setText('关闭')
    w.isoMode = SilverComboBox()
    w.isoMode.setObjectName('flat')
    for text, key in [('关闭', 'off'), ('高温', 'above'), ('低温', 'below'), ('区间', 'band')]:
        w.isoMode.addItem(text, key)
    w.isoMode.currentIndexChanged.connect(w.onIsoChanged)
    w.isoLo, w.isoHi = SilverDoubleSpinBox(), SilverDoubleSpinBox()
    for sp, val in [(w.isoLo, 40.0), (w.isoHi, 60.0)]:
        sp.setRange(-100.0, 1000.0)
        sp.setDecimals(1)
        sp.setSingleStep(0.5)
        sp.setValue(val)
        sp.valueChanged.connect(w.onIsoChanged)
    row(col, w.isoBtn, None, w.isoLabel)
    ibox.addWidget(w.isoMode)
    row(ibox, w.isoLo, label('–'), w.isoHi, spacing=5)
    col.addWidget(w.isoBox)

    # Alarm
    w.alarmBtn, w.alarmLabel, w.alarmBox, abox = _make_disclose_section(w, '温度报警', 'bell', 'alarmLabel')
    w.alarmLabel.setText('关闭')
    w.alarmEnable = Q.QCheckBox('启用')
    w.alarmEnable.toggled.connect(w.onAlarmConfigChanged)
    w.alarmTarget = SilverComboBox()
    w.alarmTarget.setObjectName('flat')
    for text, key in [('最高温 H', 'H'), ('最低温 L', 'L'), ('测点 P1', 'P1'), ('选区 A1', 'A1')]:
        w.alarmTarget.addItem(text, key)
    w.alarmTarget.currentIndexChanged.connect(w.onAlarmConfigChanged)
    w.alarmCond = SilverComboBox()
    w.alarmCond.setObjectName('flat')
    w.alarmCond.addItem('>', '>')
    w.alarmCond.addItem('<', '<')
    w.alarmCond.currentIndexChanged.connect(w.onAlarmConfigChanged)
    w.alarmThresh = SilverDoubleSpinBox()
    w.alarmThresh.setRange(-100.0, 1000.0)
    w.alarmThresh.setDecimals(1)
    w.alarmThresh.setSingleStep(1.0)
    w.alarmThresh.setValue(80.0)
    w.alarmThresh.valueChanged.connect(w.onAlarmConfigChanged)
    w.alarmBeep = Q.QCheckBox('声音')
    w.alarmBeep.setChecked(True)
    w.alarmAutoSnap = Q.QCheckBox('自动快照')
    row(col, w.alarmBtn, None, w.alarmLabel)
    row(abox, w.alarmEnable, w.alarmTarget, spacing=4)
    row(abox, w.alarmCond, w.alarmThresh, spacing=4)
    row(abox, w.alarmBeep, w.alarmAutoSnap, None, spacing=8)
    col.addWidget(w.alarmBox)

    col.addWidget(divider())
    w.csvBtn = button('帧 CSV', w.exportFrameCsv, image='csv', style='flat', tip='导出当前帧 256×192 温度矩阵')
    w.autoSummary = label('自动校正', 'note')
    w.quickShutterBtn = button('', w.manualShutter, image='refresh', style='flat', tip='手动快门校正 (F5)')
    w.quickShutterBtn.setVisible(False)
    w.quickShutterBtn.setEnabled(False)
    w.autoBtn = button('关闭', w.toggleAuto, tip='切换自动快门 (F6)')
    w.autoBtn.setEnabled(False)
    w.controlLink = button('设备控制', lambda: w.deviceTab.click(), image='chev', style='flat')
    row(col, w.csvBtn, None, w.autoSummary, w.quickShutterBtn, w.autoBtn, w.controlLink, spacing=4)

    # Bottom Analysis Dock (Trend + Line Profile)
    w.trend, graph = card(False, 8)
    w.split.addWidget(w.trend)
    w.trendModeBtn = button('温度趋势', lambda: w.setAnalysisTab(0), check=True, style='flat')
    w.profileModeBtn = button('线剖面', lambda: w.setAnalysisTab(1), check=True, style='flat')
    w.analysisTabGroup = Q.QButtonGroup(w)
    w.analysisTabGroup.addButton(w.trendModeBtn, 0)
    w.analysisTabGroup.addButton(w.profileModeBtn, 1)
    w.trendModeBtn.setChecked(True)

    w.trendWindow = SilverComboBox()
    w.trendWindow.setObjectName('flat')
    for text, sec in [('30 秒', 30), ('2 分钟', 120), ('5 分钟', 300), ('全部', 0)]:
        w.trendWindow.addItem(text, sec)
    idx_tw = w.trendWindow.findData(w._initPrefs['trend_window_s'])
    if idx_tw >= 0:
        w.trendWindow.setCurrentIndex(idx_tw)
    w.trendWindow.currentIndexChanged.connect(w.onTrendWindowChanged)

    w.rateLabel = label('', 'note')
    w.hoverReadout = label('', 'meta')
    w.saveDockCsvBtn = button('CSV', w.saveActiveDockCsv, image='export', style='flat', tip='导出当前曲线 CSV')
    w.seriesChecks = {}
    for key, label_txt, checked in [('H', 'H', False), ('L', 'L', False), ('P1', 'P1', True), ('P2', 'P2', True)]:
        cb = Q.QCheckBox(label_txt)
        cb.setChecked(checked)
        cb.toggled.connect(w.updatePlot)
        w.seriesChecks[key] = cb
    w.dockHeader = row(
        graph, w.trendModeBtn, w.profileModeBtn, divider(True),
        w.trendWindow, w.seriesChecks['H'], w.seriesChecks['L'], w.seriesChecks['P1'], w.seriesChecks['P2'],
        w.rateLabel, None, w.hoverReadout, w.saveDockCsvBtn,
        button('', w.trendBtn.click, style='flat', image='close', tip='收起'),
        spacing=6,
    )

    w.analysisStack = Q.QStackedWidget()
    graph.addWidget(w.analysisStack)

    # Trend plot
    w.plot = pg.PlotWidget(background='#fcfbfd')
    w.plot.setMinimumHeight(82)
    w.plot.showGrid(x=True, y=True, alpha=0.14)
    for ax, unit_str in [('bottom', 's'), ('left', w.unit)]:
        axis = w.plot.getAxis(ax)
        axis.setPen('#c4c4cb')
        axis.setTextPen('#494956')
        axis.setLabel(units=unit_str)
    w.curves = [w.plot.plot(pen=pg.mkPen(c, width=2), connect='finite') for c in (INK, TEAL)]
    w.extraCurves = {
        'H': w.plot.plot(pen=pg.mkPen(RED, width=1.6, style=Qt.PenStyle.DashLine), connect='finite'),
        'L': w.plot.plot(pen=pg.mkPen('#2078c8', width=1.6, style=Qt.PenStyle.DashLine), connect='finite'),
    }
    w.trendVLine = pg.InfiniteLine(angle=90, movable=False, pen=pg.mkPen('#888896', width=1, style=Qt.PenStyle.DashLine))
    w.trendVLine.hide()
    w.plot.addItem(w.trendVLine, ignoreBounds=True)
    w.plot.scene().sigMouseMoved.connect(w.onTrendHover)
    w.analysisStack.addWidget(w.plot)

    # Profile plot
    w.profilePlot = pg.PlotWidget(background='#fcfbfd')
    w.profilePlot.setMinimumHeight(82)
    w.profilePlot.showGrid(x=True, y=True, alpha=0.14)
    for ax, unit_str in [('bottom', 'px'), ('left', w.unit)]:
        axis = w.profilePlot.getAxis(ax)
        axis.setPen('#c4c4cb')
        axis.setTextPen('#494956')
        axis.setLabel(units=unit_str)
    w.profileCurves = []
    w.profileMaxLine = pg.InfiniteLine(angle=0, movable=False, pen=pg.mkPen('#d73432', width=1, style=Qt.PenStyle.DotLine))
    w.profileMinLine = pg.InfiniteLine(angle=0, movable=False, pen=pg.mkPen('#00867d', width=1, style=Qt.PenStyle.DotLine))
    w.profileMaxLine.hide()
    w.profileMinLine.hide()
    w.profilePlot.addItem(w.profileMaxLine, ignoreBounds=True)
    w.profilePlot.addItem(w.profileMinLine, ignoreBounds=True)
    w.profileVLine = pg.InfiniteLine(angle=90, movable=False, pen=pg.mkPen('#888896', width=1, style=Qt.PenStyle.DashLine))
    w.profileVLine.hide()
    w.profilePlot.addItem(w.profileVLine, ignoreBounds=True)
    w.profilePlot.scene().sigMouseMoved.connect(w.onProfileHover)
    w.analysisStack.addWidget(w.profilePlot)

    w.trend.hide()
    w.mode.currentIndexChanged.connect(w.onEnhanceChanged)
    w.pal.currentIndexChanged.connect(w.onPaletteChanged)

    device(w)

    # Footer
    w.info = label('', 'meta')
    w.info.setSizePolicy(Q.QSizePolicy.Policy.Ignored, Q.QSizePolicy.Policy.Preferred)
    w.cursorRead = label('', 'note')
    w.fps = label('', 'clock')
    w.link = label('离线', 'meta')
    w.footer, footer = card(True, 4)
    footer.setContentsMargins(12, 2, 8, 2)
    w.autoFoot = label('', 'note')
    w.recStatus = label('', 'alarmBadge')
    w.recStatus.hide()
    for el in (label('256 × 192', 'clock'), w.fps, divider(True), w.link, divider(True), w.info, w.cursorRead, w.recStatus, w.autoFoot, w.openBtn):
        footer.addWidget(el, 1 if el == w.info else 0)
    base.addWidget(w.footer)

    w.statusBar().setSizeGripEnabled(False)
    w.statusBar().hide()
    w.statusBar().messageChanged.connect(lambda msg: w.statusBar().setVisible(bool(msg)))
    w.probe = QProcess(w)
    w.probe.finished.connect(w.probeFinished)
    w.probe.errorOccurred.connect(w.probeError)
    w.setMinimumSize(1060, 700)
    w.rebuildInspectorTargets()
    w.syncUi()


def device(w):
    page = Q.QWidget()
    w.pages.addWidget(page)
    shell = Q.QVBoxLayout(page)
    shell.setContentsMargins(12, 8, 12, 6)
    shell.setSpacing(12)

    w.probeBtn = button('读取机芯参数', w.readCamera, image='refresh')
    w.liveBtn = button('控制预览', w.liveAction, image='usb', style='action')
    w.saveSettings = button('导出参数', w.exportSettings, image='export', tip='导出最近读取的工作参数')
    row(shell, label('设备控制', 'title'), None, w.saveSettings, w.probeBtn, w.liveBtn)

    scroll = Q.QScrollArea()
    scroll.setObjectName('control')
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(Q.QFrame.Shape.NoFrame)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    # Reserve vertical scrollbar gutter permanently to avoid width jump/flash when expanding sections.
    scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
    scroll.viewport().setAutoFillBackground(False)
    w.controlScroll = scroll
    shell.addWidget(scroll, 1)

    body = Q.QWidget()
    scroll.setWidget(body)
    body.setAutoFillBackground(False)
    grid = Q.QHBoxLayout(body)
    grid.setContentsMargins(0, 0, 4, 0)
    grid.setSpacing(14)

    # Left: Device details card
    left, details = card(False, 20, 'paper')
    grid.addWidget(left, 34)
    w.deviceSource = label('', 'meta')
    row(details, glyph('iris', 34), label('Tiny1-B', 'title'), None, w.deviceSource)
    details.addSpacing(4)
    w.fields = {}
    for title, keys in [
        ('设备信息', ['连接方式', 'USB 版本号', '固件版本', '原始分辨率']),
        ('运行状态', ['帧率', '运行时间', '重复帧', '机芯温度', '增益档位', '自动校正', '校正间隔', '环境参数']),
    ]:
        details.addWidget(divider())
        details.addSpacing(4)
        details.addWidget(label(title, 'section'))
        for key in keys:
            val = w.fields[key] = label('—', 'bold')
            row(details, label(key, 'note'), None, val)
        details.addSpacing(6)
    w.fields['原始分辨率'].setText('256 × 192')
    w.fields['固件版本'].setText('未获取')
    w.fields['USB 版本号'].setToolTip('USB bcdDevice')
    details.addStretch(1)
    w.deviceNote = label('', 'meta')
    w.deviceNote.setWordWrap(True)
    details.addWidget(w.deviceNote)

    # Right: Controls column (no vertical stretch factors on cards -> zero bounce/flash when lab expands)
    right = Q.QVBoxLayout()
    right.setSpacing(12)
    grid.addLayout(right, 66)

    shutter, s = card(False, 18, 'paper')
    right.addWidget(shutter)
    w.shutterBtn = button('手动校正', lambda: w.queueControl('shutter'), image='refresh', tip='立即触发一次快门校正')
    row(s, glyph('iris', 22), label('快门校正', 'section'), None, w.shutterBtn)
    s.addWidget(divider())
    w.deviceAuto = Switch('自动快门校正', w.toggleAuto)
    w.shutterState = label('', 'note')
    row(s, label('自动快门校正', 'bold'), None, w.shutterState, w.deviceAuto)
    w.shutterNote = label('', 'muted')
    w.shutterNote.setWordWrap(True)
    s.addWidget(w.shutterNote)
    w.followRecord = Switch('录像期间暂停自动校正', w.setFollowRecord)
    w.followRecord.setChecked(w.pref('follow'))
    w.followRecord.setToolTip('仅控制预览生效，停录后自动恢复')
    row(s, label('录像期间暂停自动校正', 'bold'), None, w.followRecord)
    s.addWidget(divider())

    w.minimum, w.maximum = SilverSpinBox(), SilverSpinBox()
    for spin, name in [(w.minimum, '最小校正间隔'), (w.maximum, '最大校正间隔')]:
        spin.setRange(0, 120)
        spin.setSpecialValueText('—')
        spin.setSuffix(' 秒')
        spin.setMinimumWidth(96)
        spin.setAccessibleName(name)
        spin.valueChanged.connect(w.refreshApply)
    w.applyInterval = button('应用间隔', w.setIntervals, tip='正常断开时尝试恢复')
    row(s, label('最小间隔'), w.minimum, 12, label('最大间隔'), w.maximum, None, w.applyInterval)

    w.vtempThd = SilverSpinBox()
    w.vtempThd.setRange(0, 100)
    w.vtempThd.setSpecialValueText('—')
    w.vtempThd.setMinimumWidth(96)
    w.vtempThd.setAccessibleName('自动快门温漂阈值')
    w.vtempThd.setToolTip('机芯温度漂移触发阈值（默认 2，断开时尝试恢复）')
    w.vtempThd.valueChanged.connect(w.refreshApply)
    w.applyVtempThd = button('应用阈值', w.setVtempThd, tip='正常断开时尝试恢复')
    row(s, label('温漂阈值'), w.vtempThd, label('默认 2', 'meta'), None, w.applyVtempThd)

    gain, g = card(False, 18, 'paper')
    right.addWidget(gain)
    row(g, glyph('gain', 22), label('增益与量程', 'section'), None)
    g.addWidget(divider())
    w.gainChoice = SilverComboBox()
    w.gainChoice.addItem('高增益   ·   常温测量', 1)
    w.gainChoice.addItem('低增益   ·   高温测量', 0)
    w.gainChoice.setPlaceholderText('等待读取档位')
    w.gainChoice.setCurrentIndex(-1)
    w.gainChoice.currentIndexChanged.connect(w.refreshApply)
    w.gainBtn = button('应用增益', w.setGain, tip='切档会短暂暂停取流')
    row(g, label('测量模式', 'bold'), None, w.gainChoice, w.gainBtn)
    w.gainStatus = label('', 'amber')
    w.gainStatus.setWordWrap(True)
    g.addWidget(w.gainStatus)

    # Compact collapsible Advanced / Experimental card
    lab, area = card(False, 14, 'paper')
    right.addWidget(lab)
    w.experiment = button('高级参数', check=True, image='chev', style='disclose')
    row(area, w.experiment, None, label('只读', 'meta'))
    w.lab = Q.QWidget()
    inner = Q.QVBoxLayout(w.lab)
    inner.setContentsMargins(10, 4, 10, 4)
    inner.setSpacing(8)
    w.inspectBtn = button('读取参数', w.inspectSettings, image='refresh', tip='读取过热保护与环境参数')
    w.overheat = label('未读取', 'note')
    row(inner, label('过热保护', 'bold'), None, w.overheat, w.inspectBtn)
    inner.addWidget(divider())
    w.envDetail = label('未读取', 'note')
    row(inner, label('环境参数', 'bold'), None, w.envDetail)
    inner.addWidget(divider())
    w.backupBtn = button('备份 KT / NUC_T', w.backupTables, image='export', tip='只读导出出厂表至 logs 目录（无写回接口）')
    w.calNote = label('未备份', 'note')
    row(inner, label('出厂表存档', 'bold'), None, w.calNote, w.backupBtn)
    w.lab.hide()
    area.addWidget(w.lab)

    right.addStretch(1)

    def expand(show):
        scroll.viewport().setUpdatesEnabled(False)
        try:
            w.lab.setVisible(show)
            w.experiment.setIcon(icon('down' if show else 'chev'))
            if body.layout():
                body.layout().activate()
        finally:
            scroll.viewport().setUpdatesEnabled(True)
        if show:
            C.QTimer.singleShot(0, lambda: scroll.ensureWidgetVisible(lab, 0, 12))

    w.experiment.toggled.connect(expand)
