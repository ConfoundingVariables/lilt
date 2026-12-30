"""Win32 glue: low-level keyboard hook, foreground app, window screenshot, synthetic paste."""
import ctypes, base64, io, os, threading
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

RALT, LCTRL, ESC, KEY_Z, CTRL, KEY_V, ALT, BACKSLASH = 0xA5, 0xA2, 0x1B, 0x5A, 0x11, 0x56, 0x12, 0xDC
ALTGR_CTRL = 0x21D  # scan code of the Left Ctrl that AltGr layouts synthesise before Right Alt
MODIFIERS = (0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5, 0x5B, 0x5C)  # Left/Right Shift, Ctrl, Alt, Win
EXTENDED = {0xA3, 0xA5, 0x5B, 0x5C}
MENU_KEYS, NO_KEY = {0xA4, 0xA5, 0x5B, 0x5C}, 0xE8
MARK = 0x4C494C54  # dwExtraInfo on every key Lilt sends, so its own hook never mistakes them for the user's
SHELL = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"}

class KBD(ctypes.Structure):
    _fields_ = [("vk", wintypes.DWORD), ("scan", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]

class Hook:
    """Calls handler(vk, down, scan, extended) for physical keys. handler returns True to swallow the key.
    The hook runs on its own thread with its own message loop, so a busy Qt thread (opening the mic, a slow clipboard
    owner) rarely makes Windows time the hook out and pass a key through that the handler meant to swallow."""
    skip_injected = True  # verify.py turns this off to drive the hook with SendInput; Lilt's own keys are always skipped
    def __init__(self, handler):
        self.handler, self.handle, self.tid = handler, None, 0
        self.proc = HOOKPROC(self.callback)
        ready = threading.Event()
        self.thread = threading.Thread(target=self.run, args=(ready,), daemon=True)
        self.thread.start()
        ready.wait(2)
    def run(self, ready):
        self.tid = kernel.GetCurrentThreadId()
        self.handle = user.SetWindowsHookExW(13, self.proc, kernel.GetModuleHandleW(None), 0)
        ready.set()
        msg = wintypes.MSG()
        while user.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user.TranslateMessage(ctypes.byref(msg))
            user.DispatchMessageW(ctypes.byref(msg))
        if self.handle: user.UnhookWindowsHookEx(self.handle)
        self.handle = None
    def callback(self, code, wparam, lparam):
        if code == 0:
            k = KBD.from_address(lparam)
            if k.extra != MARK and not (self.skip_injected and k.flags & 0x10):
                try:
                    if self.handler(k.vk, wparam in (0x100, 0x104), k.scan, bool(k.flags & 1)):
                        return 1
                except Exception:
                    pass
        return user.CallNextHookEx(None, code, wparam, lparam)
    def close(self):
        if self.thread.is_alive():
            user.PostThreadMessageW(self.tid, 0x12, 0, 0)  # WM_QUIT
            self.thread.join(2)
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

def frame(hwnd, caption, text, edge):
    """Asks Windows 11 to draw a window's title bar, title and edge in these 0xRRGGBB colours, with light caption
    buttons. Older Windows ignores it."""
    dark = ctypes.c_int(1)
    dwm.DwmSetWindowAttribute(wintypes.HWND(hwnd), 20, ctypes.byref(dark), 4)  # DWMWA_USE_IMMERSIVE_DARK_MODE
    for attr, rgb in ((35, caption), (36, text), (34, edge)):  # DWMWA_CAPTION_COLOR, _TEXT_COLOR, _BORDER_COLOR
        ref = wintypes.DWORD(((rgb & 0xFF) << 16) | (rgb & 0xFF00) | (rgb >> 16))  # a COLORREF is 0x00BBGGRR
        dwm.DwmSetWindowAttribute(wintypes.HWND(hwnd), attr, ctypes.byref(ref), 4)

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

def send(vk, down, scan=0, extended=False):
    user.keybd_event(vk, scan & 0xFF, (0 if down else 2) | (1 if extended else 0), MARK)

def is_held(vk):
    return bool(user.GetAsyncKeyState(vk) & 0x8000)

def release(*keys):
    """Lift whichever of these modifiers Windows thinks is down. Alt or Win going up alone would open a menu, so an
    unassigned key is tapped first."""
    held = [vk for vk in keys if is_held(vk)]
    if MENU_KEYS.intersection(held):
        send(NO_KEY, True)
        send(NO_KEY, False)
    for vk in held: send(vk, False, 0, vk in EXTENDED)

def repeat_delay():
    """Seconds before a held key starts repeating (Control Panel keyboard delay)."""
    n = ctypes.c_uint()
    user.SystemParametersInfoW(0x16, 0, ctypes.byref(n), 0)  # SPI_GETKEYBOARDDELAY: 0..3
    return (n.value + 1) * .25

def chord(*keys):
    release(*MODIFIERS)  # so the app gets exactly this chord
    for vk in keys: send(vk, True)
    for vk in reversed(keys): send(vk, False)
