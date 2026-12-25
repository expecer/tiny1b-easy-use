"""Native Windows 11 DWM frame and custom title bar hit-testing."""
import ctypes
from ctypes import wintypes
import sys

from .qt_binding import G, Q

WM_NCCALCSIZE = 0x0083
WM_NCHITTEST = 0x0084
WM_NCMOUSEMOVE = 0x00A0
WM_NCLBUTTONDOWN = 0x00A1
WM_NCLBUTTONUP = 0x00A2
WM_MOUSEMOVE = 0x0200
WM_NCMOUSELEAVE = 0x02A2

HTCLIENT = 1
HTCAPTION = 2
HTMAXBUTTON = 9
HTLEFT = 10
HTRIGHT = 11
HTTOP = 12
HTTOPLEFT = 13
HTTOPRIGHT = 14
HTBOTTOM = 15
HTBOTTOMLEFT = 16
HTBOTTOMRIGHT = 17

SM_CXFRAME = 32
SM_CYFRAME = 33
SM_CXPADDEDBORDER = 92

SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_FRAMECHANGED = 0x0020

DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWCP_ROUND = 2

TME_LEAVE = 0x00000002
TME_NONCLIENT = 0x00000010

ABM_GETSTATE = 0x00000004
ABM_GETTASKBARPOS = 0x00000005
ABS_AUTOHIDE = 0x00000001
ABE_LEFT = 0
ABE_TOP = 1
ABE_RIGHT = 2
ABE_BOTTOM = 3

INTERACTIVE_TYPES = (
    Q.QAbstractButton,
    Q.QComboBox,
    Q.QAbstractSpinBox,
    Q.QLineEdit,
    Q.QSlider,
)

if sys.platform == 'win32':
    class MARGINS(ctypes.Structure):
        _fields_ = [
            ('cxLeftWidth', ctypes.c_int),
            ('cxRightWidth', ctypes.c_int),
            ('cyTopHeight', ctypes.c_int),
            ('cyBottomHeight', ctypes.c_int),
        ]

    class RECT(ctypes.Structure):
        _fields_ = [
            ('left', ctypes.c_long),
            ('top', ctypes.c_long),
            ('right', ctypes.c_long),
            ('bottom', ctypes.c_long),
        ]

    class NCCALCSIZE_PARAMS(ctypes.Structure):
        _fields_ = [
            ('rgrc', RECT * 3),
            ('lppos', ctypes.c_void_p),
        ]

    class MSG(ctypes.Structure):
        _fields_ = [
            ('hwnd', wintypes.HWND),
            ('message', wintypes.UINT),
            ('wParam', wintypes.WPARAM),
            ('lParam', wintypes.LPARAM),
            ('time', wintypes.DWORD),
            ('pt', wintypes.POINT),
        ]

    class TRACKMOUSEEVENT(ctypes.Structure):
        _fields_ = [
            ('cbSize', wintypes.DWORD),
            ('dwFlags', wintypes.DWORD),
            ('hwndTrack', wintypes.HWND),
            ('dwHoverTime', wintypes.DWORD),
        ]

    class APPBARDATA(ctypes.Structure):
        _fields_ = [
            ('cbSize', wintypes.DWORD),
            ('hWnd', wintypes.HWND),
            ('uCallbackMessage', wintypes.UINT),
            ('uEdge', wintypes.UINT),
            ('rc', RECT),
            ('lParam', wintypes.LPARAM),
        ]

    _user32 = ctypes.windll.user32
    _dwmapi = ctypes.windll.dwmapi
    _shell32 = ctypes.windll.shell32

    _dwmapi.DwmExtendFrameIntoClientArea.argtypes = [wintypes.HWND, ctypes.POINTER(MARGINS)]
    _dwmapi.DwmExtendFrameIntoClientArea.restype = ctypes.c_long

    _dwmapi.DwmSetWindowAttribute.argtypes = [
        wintypes.HWND,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    _dwmapi.DwmSetWindowAttribute.restype = ctypes.c_long

    _user32.SetWindowPos.argtypes = [
        wintypes.HWND,
        wintypes.HWND,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.UINT,
    ]
    _user32.SetWindowPos.restype = wintypes.BOOL

    _user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
    _user32.GetWindowRect.restype = wintypes.BOOL

    _user32.IsZoomed.argtypes = [wintypes.HWND]
    _user32.IsZoomed.restype = wintypes.BOOL

    _user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    _user32.GetSystemMetrics.restype = ctypes.c_int

    _has_dpi_api = hasattr(_user32, 'GetDpiForWindow') and hasattr(_user32, 'GetSystemMetricsForDpi')
    if _has_dpi_api:
        _user32.GetDpiForWindow.argtypes = [wintypes.HWND]
        _user32.GetDpiForWindow.restype = wintypes.UINT
        _user32.GetSystemMetricsForDpi.argtypes = [ctypes.c_int, wintypes.UINT]
        _user32.GetSystemMetricsForDpi.restype = ctypes.c_int

    _user32.TrackMouseEvent.argtypes = [ctypes.POINTER(TRACKMOUSEEVENT)]
    _user32.TrackMouseEvent.restype = wintypes.BOOL

    _shell32.SHAppBarMessage.argtypes = [wintypes.DWORD, ctypes.POINTER(APPBARDATA)]
    _shell32.SHAppBarMessage.restype = ctypes.c_size_t


def apply_dwm_frame(window):
    """Extend a 1px DWM frame into the client area to keep shadows and rounded corners."""
    if sys.platform != 'win32':
        return
    hwnd = int(window.winId())
    margins = MARGINS(0, 0, 1, 0)
    _dwmapi.DwmExtendFrameIntoClientArea(hwnd, ctypes.byref(margins))
    corner = ctypes.c_int(DWMWCP_ROUND)
    _dwmapi.DwmSetWindowAttribute(
        hwnd, DWMWA_WINDOW_CORNER_PREFERENCE, ctypes.byref(corner), ctypes.sizeof(corner)
    )
    _user32.SetWindowPos(
        hwnd,
        None,
        0,
        0,
        0,
        0,
        SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_FRAMECHANGED,
    )


def apply_popup_round(widget):
    """Apply Windows 11 rounded corners and native soft shadow to popup menus/dropdowns."""
    if sys.platform != 'win32' or Q.QApplication.platformName() != 'windows':
        return
    try:
        hwnd = int(widget.winId())
        corner = ctypes.c_int(DWMWCP_ROUND)
        _dwmapi.DwmSetWindowAttribute(
            hwnd, DWMWA_WINDOW_CORNER_PREFERENCE, ctypes.byref(corner), ctypes.sizeof(corner)
        )
    except Exception:
        pass


def frame_insets(hwnd):
    """Return physical (x, y) invisible frame border thicknesses for the window DPI."""
    if sys.platform != 'win32':
        return (0, 0)
    if _has_dpi_api:
        dpi = _user32.GetDpiForWindow(hwnd) or 96
        pad = _user32.GetSystemMetricsForDpi(SM_CXPADDEDBORDER, dpi)
        fx = _user32.GetSystemMetricsForDpi(SM_CXFRAME, dpi) + pad
        fy = _user32.GetSystemMetricsForDpi(SM_CYFRAME, dpi) + pad
    else:
        pad = _user32.GetSystemMetrics(SM_CXPADDEDBORDER)
        fx = _user32.GetSystemMetrics(SM_CXFRAME) + pad
        fy = _user32.GetSystemMetrics(SM_CYFRAME) + pad
    return (fx, fy)


def _trim_autohide_taskbar(rect):
    abd = APPBARDATA()
    abd.cbSize = ctypes.sizeof(APPBARDATA)
    state = _shell32.SHAppBarMessage(ABM_GETSTATE, ctypes.byref(abd))
    if not (state & ABS_AUTOHIDE):
        return
    if not _shell32.SHAppBarMessage(ABM_GETTASKBARPOS, ctypes.byref(abd)):
        return
    edge = abd.uEdge
    if edge == ABE_LEFT:
        rect.left += 1
    elif edge == ABE_TOP:
        rect.top += 1
    elif edge == ABE_RIGHT:
        rect.right -= 1
    elif edge == ABE_BOTTOM:
        rect.bottom -= 1


def _clear_max_btn_state(window):
    btn = getattr(window, 'maxBtn', None)
    if btn is None:
        return
    btn.setWinHover(False)
    btn.setWinPressed(False)


def _track_nc_leave(hwnd):
    tme = TRACKMOUSEEVENT()
    tme.cbSize = ctypes.sizeof(TRACKMOUSEEVENT)
    tme.dwFlags = TME_LEAVE | TME_NONCLIENT
    tme.hwndTrack = hwnd
    tme.dwHoverTime = 0
    _user32.TrackMouseEvent(ctypes.byref(tme))


def _hit_test(window, msg):
    hwnd = msg.hwnd
    x = ctypes.c_short(msg.lParam & 0xFFFF).value
    y = ctypes.c_short((msg.lParam >> 16) & 0xFFFF).value

    if not _user32.IsZoomed(hwnd):
        rect = RECT()
        if _user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            border = max(5, round(6 * window.devicePixelRatioF()))
            on_left = x < rect.left + border
            on_right = x >= rect.right - border
            on_top = y < rect.top + border
            on_bottom = y >= rect.bottom - border
            if on_top and on_left:
                return True, HTTOPLEFT
            if on_top and on_right:
                return True, HTTOPRIGHT
            if on_bottom and on_left:
                return True, HTBOTTOMLEFT
            if on_bottom and on_right:
                return True, HTBOTTOMRIGHT
            if on_left:
                return True, HTLEFT
            if on_right:
                return True, HTRIGHT
            if on_top:
                return True, HTTOP
            if on_bottom:
                return True, HTBOTTOM

    pt = window.mapFromGlobal(G.QCursor.pos())
    title_bar = getattr(window, 'titleBar', None)
    if title_bar is not None and title_bar.geometry().contains(pt):
        max_btn = getattr(window, 'maxBtn', None)
        if max_btn is not None and max_btn.isVisible():
            local_btn = max_btn.mapFrom(window, pt)
            if max_btn.rect().contains(local_btn):
                return True, HTMAXBUTTON

        child = window.childAt(pt)
        while child is not None and child is not title_bar:
            if isinstance(child, INTERACTIVE_TYPES):
                return True, HTCLIENT
            child = child.parentWidget()
        return True, HTCAPTION

    return False, 0


def handle_native_event(window, event_type, message):
    """Handle Win32 non-client messages for custom title bar Chrome."""
    if sys.platform != 'win32' or not getattr(window, 'customChrome', False):
        return False, 0
    if event_type != b'windows_generic_MSG':
        return False, 0

    msg = MSG.from_address(int(message))
    kind = msg.message

    if kind == WM_NCCALCSIZE:
        if msg.wParam:
            params = ctypes.cast(msg.lParam, ctypes.POINTER(NCCALCSIZE_PARAMS)).contents
            if _user32.IsZoomed(msg.hwnd):
                fx, fy = frame_insets(msg.hwnd)
                params.rgrc[0].left += fx
                params.rgrc[0].top += fy
                params.rgrc[0].right -= fx
                params.rgrc[0].bottom -= fy
                _trim_autohide_taskbar(params.rgrc[0])
            return True, 0
        return False, 0

    if kind == WM_NCHITTEST:
        return _hit_test(window, msg)

    if kind == WM_NCMOUSEMOVE:
        max_btn = getattr(window, 'maxBtn', None)
        if max_btn is not None:
            over = msg.wParam == HTMAXBUTTON
            max_btn.setWinHover(over)
            if over:
                _track_nc_leave(msg.hwnd)
        return False, 0

    if kind in (WM_NCMOUSELEAVE, WM_MOUSEMOVE):
        _clear_max_btn_state(window)
        return False, 0

    if kind == WM_NCLBUTTONDOWN and msg.wParam == HTMAXBUTTON:
        max_btn = getattr(window, 'maxBtn', None)
        if max_btn is not None:
            max_btn.setWinPressed(True)
        return True, 0

    if kind == WM_NCLBUTTONUP and msg.wParam == HTMAXBUTTON:
        max_btn = getattr(window, 'maxBtn', None)
        was_pressed = False
        if max_btn is not None:
            was_pressed = max_btn.isWinPressed()
            max_btn.setWinPressed(False)
            max_btn.setWinHover(False)
        if was_pressed:
            window.toggleMaximized()
        return True, 0

    return False, 0
