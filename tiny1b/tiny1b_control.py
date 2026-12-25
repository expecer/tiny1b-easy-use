"""Tiny1-B transport adapter, independent of capture or vendor binaries.

Expects an already available PyUSB-like vendor control endpoint. A DirectShow
camera handle does not implement this interface. Never changes USB drivers.
Read fields matched by a separate Linux usbfs probe. Read-only protocol fields.
"""
from dataclasses import dataclass
from typing import Protocol


class ControlEndpoint(Protocol):
    idVendor: int
    idProduct: int

    def ctrl_transfer(self, request_type, request, value, index, data_or_length, timeout):
        ...


@dataclass(frozen=True)
class ShutterState:
    auto_raw: int
    minimum_raw: int
    maximum_raw: int


class Tiny1BControl:
    """Read the verified Tiny1-B fields via a serialized endpoint."""
    def __init__(self, endpoint: ControlEndpoint):
        if (endpoint.idVendor, endpoint.idProduct) != (0x0BDA, 0x3901):
            raise ValueError('Expected Tiny1-B 0BDA:3901')
        self._device = endpoint

    def _read(self, field, index=0x038A):
        response = self._device.ctrl_transfer(0xC1, 0x19, field, index, 1, timeout=1000)
        if isinstance(response, int) or len(response) != 1:
            raise IOError('Expected a one-byte control reply')
        return int(response[0])

    def read_shutter(self):
        return ShutterState(self._read(0x0100), self._read(0x0102), self._read(0x0103))

    def read_gain_raw(self):
        """Sensor flag, without assuming the firmware's gain or temperature range."""
        return self._read(0x0100, 0x018A)
