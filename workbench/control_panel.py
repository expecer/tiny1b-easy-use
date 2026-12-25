"""Device control tab mixin binding confirmed sensor state separately from pending edits.

Detects whether Tiny1-B is bound to libusbK (zero-UAC single-connection mode)
or standard Windows UVC (with optional usbipd-win fallback) without opening
the device on startup.
"""
import sys
import time
from .qt_binding import Q,C,G,Qt,QProcess,QTimer
from .silver import icon
from tiny1b.experimental import detect_backend
from tiny1b.inspection import save_calibration_backup, save_report, snapshot
from tiny1b.libusbk_stream import is_libusbk_driver_configured
from tiny1b.settings import Intervals, VTempThreshold
from . import win_chrome


def elapsed(seconds):
    m,s=divmod(int(seconds),60)
    return f'{m//60:02d}:{m%60:02d}:{s:02d}'


class DeviceControls:
    def initControls(self,root):
        self.logFolder=root/'logs'
        self.prefs=C.QSettings(str(self.logFolder/'workbench.ini'), C.QSettings.Format.IniFormat)
        self.clearControls()
        self.exitAfterCleanup=False
        self.customChrome=(sys.platform=='win32' and Q.QApplication.platformName()=='windows')
        self._chromeApplied=False

    def clearControls(self):
        self.profile={}
        self.controlEvent=''
        self.usbRevision=None
        self.vtempRaw=None
        self.vtempThdRaw=None
        self.lastVtempThd=None
        self.envData=None
        self.overheatData=None
        self.startPending=self.restoreAfterRecord=False
        self.offSince=self.connectedAt=None
        self.switched=False
        self.lastSettings=None
        self.lastTick=-1

    def showEvent(self,e):
        super().showEvent(e)
        if self.customChrome and not self._chromeApplied:
            self._chromeApplied=True
            win_chrome.apply_dwm_frame(self)
        self.syncWindowButtons()

    def nativeEvent(self,eventType,message):
        if self.customChrome:
            handled,result=win_chrome.handle_native_event(self,eventType,message)
            if handled:
                return True,result
        # Return (False, 0) explicitly: PyQt6 6.11's super().nativeEvent() returns
        # (False, None), which crashes SIP's Windows return handler.
        return False,0

    def changeEvent(self,event):
        super().changeEvent(event)
        if event.type()==C.QEvent.Type.WindowStateChange:
            self.syncWindowButtons()

    def toggleMaximized(self):
        self.showNormal() if self.isMaximized() else self.showMaximized()

    def syncWindowButtons(self):
        btn=getattr(self,'maxBtn',None)
        if btn is None:
            return
        maximized=self.isMaximized()
        btn.setKind('restore' if maximized else 'maximize')
        tip='向下还原' if maximized else '最大化'
        btn.setToolTip(tip)
        btn.setAccessibleName(tip)

    def pref(self,key):
        return self.prefs.value(key,False,type=bool)

    def setFollowRecord(self,checked):
        self.prefs.setValue('follow',checked)

    def openLibusbK(self):
        if self.camera or self.probe.state()!=QProcess.ProcessState.NotRunning:
            return
        if detect_backend()!='libusbk' and not is_libusbk_driver_configured():
            Q.QMessageBox.information(self,'未检测到 libusbK',
                '当前未检测到绑定 libusbK 驱动的 Tiny1-B (0BDA:3901)。可先使用 Windows UVC 或临时共享模式。')
            return
        self.toggleCamera(native=True,backend='libusbk')

    def liveAction(self):
        if detect_backend()=='libusbk' or is_libusbk_driver_configured():
            self.openLibusbK()
        else:
            self.openNative()

    def connectChoice(self):
        if self.camera:
            self.stopCamera()
        elif detect_backend()=='libusbk' or is_libusbk_driver_configured():
            self.openLibusbK()
        elif self.pref('native'):
            self.openNative()
        else:
            self.toggleCamera()

    def pageChanged(self,index):
        self.pages.setCurrentIndex(index)
        self.syncUi()

    def syncUi(self):
        cam=self.camera
        native=bool(cam and cam.native)
        is_libusbk=native and cam.backend=='libusbk'
        has_libusbk=(not cam) and (detect_backend()=='libusbk')
        busy=self.probe.state()!=QProcess.ProcessState.NotRunning
        stopping=bool(cam and cam.isInterruptionRequested())
        ready=native and self.controlEvent=='ready' and not stopping
        locked=self.recordStart is not None or self.startPending
        active=ready and not locked
        shutterActive=ready and not self.startPending
        auto=self.profile.get('auto_raw')
        gain=self.profile.get('gain_raw')
        name={0:'低增益',1:'高增益'}.get(gain,'未读取')
        state={0:'关闭',1:'开启'}.get(auto,'未读取')
        live=bool(cam and self.last is not None)
        link='libusbK 原生驱动' if is_libusbk else '控制预览 (USB/IP)' if native else 'Windows UVC' if cam else '未连接'
        self.link.setText('读取中' if busy else 'RAW 回放' if self.seq else link)
        self.linkDot.setPixmap(icon('record','#078567' if live else '#777780').pixmap(12,12))
        self.deviceSource.setText('停止中' if stopping else '在线' if live else '连接中' if cam else
                                  '上次读取' if self.profile else '离线')
        self.fields['连接方式'].setText(link)
        self.fields['增益档位'].setText(name)
        self.fields['USB 版本号'].setText(self.usbRevision or '未获取')
        self.fields['自动校正'].setText(state)
        self.fields['校正间隔'].setText(f"{self.profile['minimum_raw']} – {self.profile['maximum_raw']} 秒" if self.profile else '未读取')
        self.fields['机芯温度'].setText(f'{self.vtempRaw} (raw)' if self.vtempRaw is not None else '—')
        if self.envData:
            e=self.envData
            self.fields['环境参数'].setText(f"ε={e['ems_raw']/128:.2f} · τ={e['tau_raw']/128:.2f}")
            self.envDetail.setText(
                f"EMS {e['ems_raw']/128:.2f}  ·  TAU {e['tau_raw']/128:.2f}  ·  "
                f"Ta {e['ta_k']-273.15:.1f}°C  ·  Tu {e['tu_k']-273.15:.1f}°C")
        else:
            self.fields['环境参数'].setText('—')
            self.envDetail.setText('未读取')
        if self.overheatData:
            o=self.overheatData
            self.overheat.setText(
                f"使能 {o['enabled']}  ·  阈值 {o['threshold']}  ·  计数 {o['count']}  ·  关闭 {o['closed_time']}")
        if not cam:
            for key in ('帧率','运行时间','重复帧'):self.fields[key].setText('—')
        self.gainLabel.setText(name if native else '')
        self.gainLabel.setVisible(native)
        self.shutterState.setText(state)
        self.deviceAuto.setChecked(auto==1)
        self.autoPaused=auto==0
        self.autoSummary.setText('自动校正  '+state if native else '校正与量程')
        self.autoFoot.setText(('自动校正 '+state+(' · 注意温漂' if auto==0 else '')) if native else '')
        self.controlLink.setVisible(not native)
        self.autoBtn.setVisible(native)
        self.autoBtn.setText('开启' if auto==0 else '关闭')
        self.autoBtn.setEnabled(shutterActive)
        self.deviceAuto.setEnabled(shutterActive)
        self.followRecord.setEnabled(not locked and not stopping)
        self.shutterBtn.setEnabled(shutterActive)
        if hasattr(self,'quickShutterBtn'):
            self.quickShutterBtn.setVisible(native)
            self.quickShutterBtn.setEnabled(shutterActive)
        shutter_msg=(
            '普通预览不可写参数' if cam and not native else
            '自动校正已关闭，可能温漂' if auto==0 else '')
        self.shutterNote.setText(shutter_msg)
        self.shutterNote.setVisible(bool(shutter_msg))
        dev_msg=(
            'libusbK 原生直连' if is_libusbk else
            'USB/IP 临时共享中' if native else
            '已检测到 libusbK 驱动' if has_libusbk else '')
        self.deviceNote.setText(dev_msg)
        self.deviceNote.setVisible(bool(dev_msg))
        self.transport.setVisible(bool(self.seq))
        self.modeMenu.setVisible(not cam)
        self.modeMenu.setEnabled(not busy)
        if not cam:
            self.connectBtn.setText('连接设备' if has_libusbk else ('控制预览' if self.pref('native') else '连接设备'))
            self.connectBtn.setToolTip('libusbK 原生直连 · 免 UAC' if has_libusbk else '连接 Tiny1-B')
        self.libusbkAction.setEnabled(has_libusbk)
        self.libusbkAction.setChecked(has_libusbk)
        self.nativeAction.setChecked((not has_libusbk) and self.pref('native'))
        self.plainAction.setChecked((not has_libusbk) and (not self.pref('native')))
        self.connectionMenu.setActiveAction(
            self.libusbkAction if has_libusbk else (self.nativeAction if self.pref('native') else self.plainAction))
        self.connectBtn.setEnabled(not busy and not stopping)
        self.liveBtn.setText('原生直连' if has_libusbk else '控制预览')
        self.liveBtn.setEnabled(not cam and not busy)
        self.probeBtn.setEnabled(not busy and (not cam or active))
        self.saveSettings.setEnabled(bool(self.profile) and not busy and (not native or ready))
        self.inspectBtn.setEnabled(active)
        self.backupBtn.setEnabled(active)
        self.gainChoice.setEnabled(active and auto==1)
        gain_msg=(
            '正在切档…' if self.controlEvent in ('switching','restarting') else
            '低增益在室温下偏差较大' if self.switched else
            '请先开启自动校正' if auto==0 else '')
        self.gainStatus.setText(gain_msg)
        self.gainStatus.setVisible(bool(gain_msg))
        if self.lastSettings!=self.profile:
            self.lastSettings=self.profile.copy()
            self.gainChoice.setCurrentIndex(self.gainChoice.findData(gain) if gain is not None else -1)
            for spin,key in [(self.minimum,'minimum_raw'),(self.maximum,'maximum_raw')]:
                value=self.profile.get(key,0)
                spin.setMaximum(max(120,value))
                spin.setValue(value)
        if self.lastVtempThd!=self.vtempThdRaw:
            self.lastVtempThd=self.vtempThdRaw
            self.vtempThd.setValue(self.vtempThdRaw if self.vtempThdRaw is not None else 0)
        for spin in (self.minimum,self.maximum):
            spin.setEnabled(active and auto==1)
        self.vtempThd.setEnabled(active and auto==1 and self.vtempThdRaw is not None)
        self.refreshApply()
        self.snapBtn.setEnabled(self.view.im is not None and self.controlEvent not in ('switching','restarting'))
        self.recordBtn.setEnabled(live and not stopping and (not native or ready) and not self.startPending)
        if not cam and not self.seq:self.fps.setText('— fps')

    def refreshApply(self,*args):
        self.gainBtn.setEnabled(self.gainChoice.isEnabled() and
            self.gainChoice.currentData()!=self.profile.get('gain_raw'))
        lo,hi=self.minimum.value(),self.maximum.value()
        self.applyInterval.setEnabled(self.minimum.isEnabled() and 1<=lo<=hi<=120 and
            (lo,hi)!=(self.profile.get('minimum_raw'),self.profile.get('maximum_raw')))
        vt=self.vtempThd.value()
        self.applyVtempThd.setEnabled(self.vtempThd.isEnabled() and 1<=vt<=100 and vt!=self.vtempThdRaw)

    def setVtempThd(self):
        if not self.applyVtempThd.isEnabled():return
        req=VTempThreshold(self.vtempThd.value())
        if Q.QMessageBox.question(self,'设置温漂阈值',
             f'将自动快门温漂阈值设为 {req.value}（当前 {self.vtempThdRaw}）？'
             '写入后立即双读核验，正常断开时尝试恢复。继续？',
             Q.QMessageBox.StandardButton.Yes|Q.QMessageBox.StandardButton.No,
             Q.QMessageBox.StandardButton.No)==Q.QMessageBox.StandardButton.Yes:
            self.queueControl(req)

    def backupTables(self):
        if self.backupBtn.isEnabled():
            self.queueControl('backup_tables')

    def setGain(self):
        if not self.gainBtn.isEnabled():return
        if Q.QMessageBox.question(self,'切换增益','将在同一连接内暂停取流并切换到'+
              self.gainChoice.currentText()+'。恢复画面后读数可能继续变化。确认切换？',
              Q.QMessageBox.StandardButton.Yes|Q.QMessageBox.StandardButton.No,
              Q.QMessageBox.StandardButton.No)==Q.QMessageBox.StandardButton.Yes:
            self.queueControl('high' if self.gainChoice.currentData() else 'low')

    def setIntervals(self):
        if not self.applyInterval.isEnabled():return
        req=Intervals(self.minimum.value(),self.maximum.value())
        if Q.QMessageBox.question(self,'实验性间隔设置',
             f'试设最小 {req.minimum}、最大 {req.maximum}。单位与有效范围尚未实机验证，'
             '仅写入快门调度字段并读回。正常断开时尝试恢复。继续？',
             Q.QMessageBox.StandardButton.Yes|Q.QMessageBox.StandardButton.No,
             Q.QMessageBox.StandardButton.No)==Q.QMessageBox.StandardButton.Yes:
            self.queueControl(req)

    def toggleAuto(self,*args):
        self.deviceAuto.setChecked(self.profile.get('auto_raw')==1)
        if self.deviceAuto.isEnabled():
            self.queueControl('auto_on' if self.autoPaused else 'auto_off')

    def manualShutter(self):
        if self.shutterBtn.isEnabled():
            self.queueControl('shutter')

    def inspectSettings(self):
        if self.inspectBtn.isEnabled():self.queueControl('inspect')

    def exportSettings(self):
        if self.profile:
            self.saveReport(dict(snapshot(self.profile),usb_revision=self.usbRevision))

    def saveReport(self,report):
        try:
            path=save_report(report,self.logFolder)
            self.statusBar().showMessage('已导出工作参数（不含完整标定表）  '+str(path),9000)
        except OSError as exc:
            Q.QMessageBox.warning(self,'参数未保存',str(exc))

    def showSamples(self,report):
        data=report['samples']
        fields=('overheat_enabled','overheat_threshold','overheat_count','overheat_closed_time')
        self.overheat.setText('  ·  '.join(f'{s} {data[k][0].upper()}' for s,k in
            zip(('使能','阈值','计数','关闭'),fields)))
        kt_len=len(bytes.fromhex(data['kt_prefix'][0]))
        empty=all(not any(bytes.fromhex(data[k][0])) for k in ('kt_prefix','nuct_prefix'))
        self.calNote.setText(f'前 {kt_len}B'+('（全零）' if empty else ''))
        self.saveReport(report)

    def queueControl(self,name):
        cam=self.camera
        safe_during_record=name in ('shutter','auto_on','auto_off')
        if (not cam or not cam.native or cam.isInterruptionRequested()
                or (self.recordStart is not None and not safe_during_record)
                or self.controlEvent!='ready' or not cam.session.request(name)):
            return False
        self.controlEvent='pending'
        self.syncUi()
        self.statusBar().showMessage('等待有效帧与机芯确认…')
        return True

    def controlStatus(self,event,values):
        if not self.camera or self.sender()!=self.camera or self.camera.isInterruptionRequested():
            return
        if event=='telemetry':
            if 'vtemp_raw' in values:
                self.vtempRaw=values['vtemp_raw']
                self.fields['机芯温度'].setText(f'{self.vtempRaw} (raw)')
            return
        if event=='samples':
            self.showSamples(values)
            return
        if event=='tables':
            try:
                out_dir,manifest=save_calibration_backup(values,self.logFolder)
                self.calNote.setText(f"KT {manifest['kt']['bytes']}B · NUC_T {manifest['nuct']['bytes']}B")
                self.calNote.setToolTip(str(out_dir))
                self.statusBar().showMessage('已备份 KT / NUC_T 出厂表  '+str(out_dir),10000)
            except OSError as exc:
                Q.QMessageBox.warning(self,'备份未保存',str(exc))
            return
        previous=self.controlEvent
        self.controlEvent=event
        if event=='opening' and values.get('usb_revision'):
            self.usbRevision=str(values['usb_revision'])
        if 'gain_raw' in values:
            self.profile={k:values[k] for k in ('gain_raw','auto_raw','minimum_raw','maximum_raw')}
            if self.profile['auto_raw']:self.offSince=None
            elif self.offSince is None:self.offSince=time.monotonic()
        if 'vtemp_thd_raw' in values:
            self.vtempThdRaw=values['vtemp_thd_raw']
        if 'vtemp_raw' in values:
            self.vtempRaw=values['vtemp_raw']
        if 'env' in values:
            self.envData=values['env']
        if 'overheat' in values:
            self.overheatData=values['overheat']
        if event=='switching':
            self.switched=True
            self.enh.history.clear()
            self.resetGraph()
        if event=='ready' and self.startPending:
            self.startPending=False
            if self.profile['auto_raw']==0:
                self.restoreAfterRecord=True
                self.writeRecording(True)
            else:
                self.recordBtn.setChecked(False)
                self.recordBtn.setText('开始录制')
                self.statusBar().showMessage('校正开关未确认，未开始录制。',8000)
        self.syncUi()
        msg={'opening':'正在等待有效帧…','sent':'已发送单次校正请求…',
             'switching':'正在停流切换增益，请保持连接…','restarting':'已确认档位，等待预览恢复…',
             'cleanup':'正在撤销共享…','unshared':'共享已撤销','closed':'已断开'}.get(event)
        if msg:self.statusBar().showMessage(msg)
        elif event=='ready' and previous=='restarting':
            self.statusBar().showMessage('画面已恢复，测温可能仍在恢复，请核对读数。',25000)
        elif event=='ready' and not any(k in self.statusBar().currentMessage() for k in ('导出','备份')):
            self.statusBar().clearMessage()

    def deviceClock(self):
        now=time.monotonic()
        if int(now)==self.lastTick:return
        self.lastTick=int(now)
        if self.connectedAt is not None:
            self.fields['运行时间'].setText(elapsed(now-self.connectedAt))
            self.fields['重复帧'].setText(str(self.camera.duplicates))
        if self.offSince is not None:
            self.shutterState.setText('关闭  ·  '+elapsed(now-self.offSince))
