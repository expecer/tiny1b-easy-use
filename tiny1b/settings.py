"""Session-scoped working settings for the 0409 module. Never save to flash."""
import time
from dataclasses import dataclass


@dataclass(frozen=True)
class Intervals:
    minimum: int
    maximum: int

    def __post_init__(self):
        if (type(self.minimum) is not int or type(self.maximum) is not int
                or not 1 <= self.minimum <= self.maximum <= 120):
            raise ValueError('实验间隔需满足 1 ≤ 最小值 ≤ 最大值 ≤ 120')


@dataclass(frozen=True)
class VTempThreshold:
    value: int

    def __post_init__(self):
        if type(self.value) is not int or not 1 <= self.value <= 100:
            raise ValueError('温漂阈值需满足 1 ≤ 值 ≤ 100')


class WorkingSettings:
    def __init__(self, dev, initial, initial_vtemp_thd=None):
        self.dev = dev
        self.initial = self.current = initial.copy()
        self.initial_vtemp_thd = self.current_vtemp_thd = initial_vtemp_thd
        self.dirty = False

    def check(self):
        if self.dev.checked_profile() != self.current:
            raise RuntimeError('机芯状态已变化，停止操作')

    def field(self, name, value):
        if self.current[name] == value:
            return
        self.check()
        self.dirty = True
        self.dev.set_shutter_field(name, value)
        self.current = dict(self.current, **{name:value})
        self.check()

    def _checked_vtemp_thd(self):
        v = self.dev.read_vtemp_thd()
        if v != self.dev.read_vtemp_thd():
            raise RuntimeError('温漂阈值两次读回不一致，停止操作')
        return v

    def vtemp_thd(self, value):
        if self.current_vtemp_thd is None:
            raise RuntimeError('未读取当前温漂阈值')
        if self.current_vtemp_thd == value:
            return
        if self._checked_vtemp_thd() != self.current_vtemp_thd:
            raise RuntimeError('机芯温漂阈值已变化，停止操作')
        self.dirty = True
        self.dev.set_shutter_field('vtemp_thd_raw', value)
        self.current_vtemp_thd = value
        if self._checked_vtemp_thd() != value:
            raise RuntimeError('温漂阈值写入未确认')

    def intervals(self, lo, hi):
        # Widen the old range first. This also works for partial rollback.
        if lo > self.current['maximum_raw']:
            self.field('maximum_raw', hi)
        self.field('minimum_raw', lo)
        self.field('maximum_raw', hi)

    def gain(self, high, restart=True):
        if self.current['gain_raw'] == high:
            return
        if not self.current['auto_raw']:
            raise RuntimeError('切换增益前请先开启自动校正')
        self.dev.stop_stream()
        time.sleep(.5)
        self.check()
        self.dirty = True
        self.dev.action('high' if high else 'low')
        time.sleep(8)
        self.current = dict(self.current, gain_raw=high)
        self.check()
        if restart:
            self.dev.start()

    def snapshot_dict(self):
        data = dict(self.current)
        if self.current_vtemp_thd is not None:
            data['vtemp_thd_raw'] = self.current_vtemp_thd
        return data

    def restore(self):
        if not self.dirty:
            return
        try:
            self.current = self.dev.checked_profile()
            initial = self.initial
            if self.current['gain_raw'] != initial['gain_raw']:
                self.field('auto_raw', 1)
            self.intervals(initial['minimum_raw'], initial['maximum_raw'])
            self.gain(initial['gain_raw'], restart=False)
            if self.initial_vtemp_thd is not None:
                self.current_vtemp_thd = self._checked_vtemp_thd()
                if self.current_vtemp_thd != self.initial_vtemp_thd:
                    self.dev.set_shutter_field('vtemp_thd_raw', self.initial_vtemp_thd)
                    self.current_vtemp_thd = self.initial_vtemp_thd
                    if self._checked_vtemp_thd() != self.initial_vtemp_thd:
                        raise IOError('Unexpected final vtemp_thd')
            self.field('auto_raw', initial['auto_raw'])
            if self.dev.checked_profile() != initial:
                raise IOError('Unexpected final settings')
        except Exception as exc:
            raise RuntimeError('未确认增益、校正开关、阈值和间隔已恢复，请重新读取机芯设置。') from exc
