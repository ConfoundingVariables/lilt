"""Win32 glue: low-level keyboard hook, foreground app, window screenshot, synthetic paste."""
import ctypes, base64, io, os
from ctypes import wintypes

user = ctypes.windll.user32
kernel = ctypes.windll.kernel32
dwm = ctypes.windll.dwmapi
LRESULT = ctypes.c_ssize_t
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
user.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
user.SetWindowsHookExW.restype = ctypes.c_void_p
user.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
user.CallNextHookEx.restype = LRESULT
user.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
user.GetForegroundWindow.restype = wintypes.HWND
kernel.GetModuleHandleW.restype = wintypes.HMODULE
kernel.OpenProcess.restype = wintypes.HANDLE

RCTRL, ESC, KEY_Z, CTRL, KEY_V = 0xA3, 0x1B, 0x5A, 0x11, 0x56
SHELL = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"}

class KBD(ctypes.Structure):
    _fields_ = [("vk", wintypes.DWORD), ("scan", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]

class Hook:
    """Calls handler(vk, down) for physical keys. handler returns True to swallow the key."""
    def __init__(self, handler):
        self.handler = handler
        self.proc = HOOKPROC(self.callback)
        self.handle = user.SetWindowsHookExW(13, self.proc, kernel.GetModuleHandleW(None), 0)
    def callback(self, code, wparam, lparam):
        if code == 0:
            k = KBD.from_address(lparam)
            if not k.flags & 0x10:  # ignore injected keys, including our own paste
                try:
                    if self.handler(k.vk, wparam in (0x100, 0x104)):
                        return 1
                except Exception:
                    pass
        return user.CallNextHookEx(None, code, wparam, lparam)
    def close(self):
        if self.handle: user.UnhookWindowsHookEx(self.handle)
        self.handle = None

def foreground():
    return user.GetForegroundWindow() or 0

def window_class(hwnd):
    buf = ctypes.create_unicode_buffer(256)
    user.GetClassNameW(hwnd, buf, 256)
    return buf.value

def title(hwnd):
    buf = ctypes.create_unicode_buffer(512)
    user.GetWindowTextW(hwnd, buf, 512)
    return buf.value

def process(hwnd):
    pid = wintypes.DWORD()
    user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    handle = kernel.OpenProcess(0x1000, False, pid.value)
    if not handle: return ""
    try:
        buf, size = ctypes.create_unicode_buffer(520), wintypes.DWORD(520)
        ok = kernel.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size))
        return os.path.basename(buf.value) if ok else ""
    finally:
        kernel.CloseHandle(handle)

def typable(hwnd, own=()):
    """Best guess that a paste will land: a real foreground window, not the desktop, taskbar or Lilt."""
    return bool(hwnd) and int(hwnd) not in own and window_class(hwnd) not in SHELL

def rect(hwnd):
    r = wintypes.RECT()
    if dwm.DwmGetWindowAttribute(wintypes.HWND(hwnd), 9, ctypes.byref(r), ctypes.sizeof(r)) != 0:
        user.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom

def screenshot(hwnd, longest=1280):
    """JPEG of the front window only, as base64, never written to disk."""
    from PIL import ImageGrab
    box = rect(hwnd)
    if box[2] - box[0] < 50 or box[3] - box[1] < 50: return None
    img = ImageGrab.grab(bbox=box, all_screens=True).convert("RGB")
    img.thumbnail((longest, longest))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=72)
    return base64.b64encode(buf.getvalue()).decode()

def chord(*keys):
    for vk in keys: user.keybd_event(vk, 0, 0, 0)
    for vk in reversed(keys): user.keybd_event(vk, 0, 2, 0)
