# -*- coding: utf-8 -*-
"""
Logitech G316 X 98 - Dalga (tepki) Rengi
=========================================
Bekleme rengini ve tuşa basınca çıkacak rengi ayrı ayrı seçersiniz.
G HUB / Logitech SDK gerekmez; klavyeyle doğrudan USB (HID++) üzerinden konuşur.

Çalıştırma (Windows, 64-bit Python 3.8+):   python klavye_dalga.py
(İlk açılışta 'hidapi' paketini kendisi kurmayı dener.)
G HUB'ı kapatın; aynı ışığı kontrol etmeye çalışır.

Protokol bilgisi: topluluğun G316 X 98 için yayımladığı araştırma notları
(purrk0t/g316x-signalrgb-plugin, docs/PROTOCOL.md).
Kayıt dosyası: ~/klavye_dalga_log.txt
"""
import colorsys
import ctypes
import ctypes.wintypes as wt
import json
import math
import os
import queue
import subprocess
import sys
import threading
import time

APP_TITLE = "Klavye Dalga Rengi - G316 X 98"
HOME = os.path.expanduser("~")
CONFIG_PATH = os.path.join(HOME, ".klavye_dalga.json")
LOG_PATH = os.path.join(HOME, "klavye_dalga_log.txt")

DEFAULT_CFG = {
    "base": [0, 90, 255],
    "press": [255, 40, 0],
    "fade": 1.2,
    "radius": 6,
    "layout": "ISO (Türkçe)",
    "bar": True,
    "pkt": "grouped",
    "cfg_ver": 2,
    "effect": "wave_all",
    "rainbow": True,
    "speed": 40,
}

# ----------------------------------------------------------------------------
# Kayıt (log)
# ----------------------------------------------------------------------------
LOG_Q = queue.Queue()


def log(msg):
    line = time.strftime("%H:%M:%S ") + str(msg)
    LOG_Q.put(line)
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except Exception:
        pass


# ----------------------------------------------------------------------------
# Tuş tabloları
# DIK (Windows tarama kodu, genişletilmişler |0x80) -> HID kullanım kodu.
# LED numarası: normal tuşlarda HID-3, modifiye tuşlarda HID-0x78.
# ----------------------------------------------------------------------------
def _build_dik_to_led():
    hid = {
        # harfler
        0x10: 0x14, 0x11: 0x1A, 0x12: 0x08, 0x13: 0x15, 0x14: 0x17, 0x15: 0x1C,
        0x16: 0x18, 0x17: 0x0C, 0x18: 0x12, 0x19: 0x13,
        0x1E: 0x04, 0x1F: 0x16, 0x20: 0x07, 0x21: 0x09, 0x22: 0x0A, 0x23: 0x0B,
        0x24: 0x0D, 0x25: 0x0E, 0x26: 0x0F,
        0x2C: 0x1D, 0x2D: 0x1B, 0x2E: 0x06, 0x2F: 0x19, 0x30: 0x05, 0x31: 0x11,
        0x32: 0x10,
        # noktalama ve özel
        0x0C: 0x2D, 0x0D: 0x2E, 0x0E: 0x2A, 0x0F: 0x2B, 0x1A: 0x2F, 0x1B: 0x30,
        0x2B: 0x32, 0x27: 0x33, 0x28: 0x34, 0x29: 0x35, 0x33: 0x36, 0x34: 0x37,
        0x35: 0x38, 0x1C: 0x28, 0x01: 0x29, 0x39: 0x2C, 0x3A: 0x39, 0x56: 0x64,
        0xDD: 0x65, 0x57: 0x44, 0x58: 0x45,
        # gezinme
        0xB7: 0x46, 0x46: 0x47, 0xD2: 0x49, 0xC7: 0x4A, 0xC9: 0x4B, 0xD3: 0x4C,
        0xCF: 0x4D, 0xD1: 0x4E, 0xCD: 0x4F, 0xCB: 0x50, 0xD0: 0x51, 0xC8: 0x52,
        # nümerik tuş takımı
        0x45: 0x53, 0xB5: 0x54, 0x37: 0x55, 0x4A: 0x56, 0x4E: 0x57, 0x9C: 0x58,
        0x4F: 0x59, 0x50: 0x5A, 0x51: 0x5B, 0x4B: 0x5C, 0x4C: 0x5D, 0x4D: 0x5E,
        0x47: 0x5F, 0x48: 0x60, 0x49: 0x61, 0x52: 0x62, 0x53: 0x63,
    }
    for i, dik in enumerate(range(0x02, 0x0C)):      # 1..0
        hid[dik] = 0x1E + i
    for i, dik in enumerate(range(0x3B, 0x45)):      # F1..F10
        hid[dik] = 0x3A + i
    led = {d: h - 3 for d, h in hid.items()}
    led.update({0x1D: 0x68, 0x2A: 0x69, 0x38: 0x6A, 0xDB: 0x6B,
                0x9D: 0x6C, 0x36: 0x6D, 0xB8: 0x6E, 0xDC: 0x6F})
    return led


DIK2LED = _build_dik_to_led()
KEY_LEDS = list(range(0x01, 0x70))
BAR_LEDS = list(range(0xA0, 0xB4)) + list(range(0xD4, 0xDE))
SPECIAL_SINGLE = {0x61, 0x65, 0x68}    # tek paketle gönderilmesi gereken LED'ler


def build_layout(name):
    """DIK -> (x, y) yaklaşık konum; dalganın yayılması için."""
    iso = name.startswith("ISO")
    pos = {}

    def row(y, items, x0=0.0):
        x = x0
        for code, w in items:
            if code is not None:
                pos[code] = (x + w / 2.0, float(y))
            x += w

    k = lambda a, b: [(c, 1) for c in range(a, b)]
    row(0, [(0x01, 1), (None, 1)] + k(0x3B, 0x3F) + [(None, .5)] + k(0x3F, 0x43)
        + [(None, .5)] + [(0x43, 1), (0x44, 1), (0x57, 1), (0x58, 1)])
    row(1, [(0x29, 1)] + k(0x02, 0x0E) + [(0x0E, 2)])
    row(1, [(0x45, 1), (0xB5, 1), (0x37, 1), (0x4A, 1)], 15.5)
    if iso:
        row(2, [(0x0F, 1.5)] + k(0x10, 0x1C) + [(0x1C, 1.5)])
        row(3, [(0x3A, 1.75)] + k(0x1E, 0x27) + [(0x27, 1), (0x28, 1), (0x2B, 1)])
        row(4, [(0x2A, 1.25), (0x56, 1)] + k(0x2C, 0x36) + [(0x36, 2.75)])
    else:
        row(2, [(0x0F, 1.5)] + k(0x10, 0x1C) + [(0x2B, 1.5)])
        row(3, [(0x3A, 1.75)] + k(0x1E, 0x27) + [(0x27, 1), (0x28, 1), (0x1C, 2.25)])
        row(4, [(0x2A, 2.25)] + k(0x2C, 0x36) + [(0x36, 2.75)])
    row(5, [(0x1D, 1.25), (0xDB, 1.25), (0x38, 1.25), (0x39, 6.25), (0xB8, 1.25),
            (None, 1.25), (0xDD, 1.25), (0x9D, 1.25)])
    row(2, [(0x47, 1), (0x48, 1), (0x49, 1), (0x4E, 1)], 15.5)
    row(3, [(0x4B, 1), (0x4C, 1), (0x4D, 1)], 15.5)
    row(4, [(0x4F, 1), (0x50, 1), (0x51, 1), (0x9C, 1)], 15.5)
    row(5, [(0x52, 2), (0x53, 1)], 15.5)
    return pos


# ----------------------------------------------------------------------------
# hidapi yükleme (gerekirse kurar)
# ----------------------------------------------------------------------------
def import_hid():
    def try_import():
        import importlib
        mod = importlib.import_module("hid")
        if not hasattr(mod, "device"):
            raise ImportError("yanlış 'hid' paketi")
        return mod
    try:
        return try_import()
    except Exception:
        pass
    log("hidapi kuruluyor...")
    flags = 0x08000000 if os.name == "nt" else 0   # CREATE_NO_WINDOW
    try:
        subprocess.run([sys.executable, "-m", "pip", "uninstall", "-y", "hid"],
                       capture_output=True, creationflags=flags, timeout=120)
        r = subprocess.run([sys.executable, "-m", "pip", "install", "hidapi"],
                           capture_output=True, text=True, creationflags=flags, timeout=300)
        if r.returncode != 0:
            log("pip çıktısı: " + (r.stderr or r.stdout)[-400:])
    except Exception as e:
        log("pip çalıştırılamadı: %s" % e)
    import importlib
    importlib.invalidate_caches()
    for m in [m for m in list(sys.modules) if m == "hid"]:
        del sys.modules[m]
    try:
        return try_import()
    except Exception:
        raise RuntimeError("'hidapi' paketi kurulamadı. Komut satırında şunu çalıştırın:\n"
                           "pip uninstall hid\npip install hidapi")


def ghub_running():
    if os.name != "nt":
        return False
    try:
        out = subprocess.run(["tasklist"], capture_output=True, text=True,
                             creationflags=0x08000000, timeout=10).stdout.lower()
        return "lghub" in out or "lcore" in out
    except Exception:
        return False


# ----------------------------------------------------------------------------
# Klavye ile HID++ iletişimi
# ----------------------------------------------------------------------------
class G316:
    SWID = 0x0D

    def __init__(self):
        self.hid = None
        self.hl = None      # uzun rapor (0x11)
        self.hs = None      # kısa rapor (0x10)
        self.f8071 = None
        self.f8081 = None
        self.info = ""
        self.mode = "single"
        self.stat_p = 0
        self.stat_t = 0.0
        self.busy_hits = 0

    def _wr(self, handle, data):
        n = handle.write(bytes(data))
        if n is None or n < 0:
            try:
                err = handle.error()
            except Exception:
                err = ""
            raise IOError("HID yazma hatası %s" % err)

    def _long(self, payload):
        p = bytearray(20)
        p[:len(payload)] = bytes(payload)[:20]
        self._wr(self.hl, p)

    def _short(self, payload):
        if self.hs is not None:
            p = bytearray(7)
            p[:len(payload)] = bytes(payload)[:7]
            self._wr(self.hs, p)
        else:
            self._long([0x11] + list(payload)[1:])

    def _read(self, handle, timeout_ms):
        r = handle.read(20, timeout_ms)
        if not r:
            return None
        r = list(r)
        if r[0] not in (0x10, 0x11, 0x12):
            r = [0x11] + r
        return r

    def _drain(self):
        for _ in range(64):
            try:
                # DİKKAT: hidapi'de zaman aşımı 0 = sonsuza kadar bekle. Bu yüzden 1 ms.
                if not self.hl.read(20, 1):
                    break
            except Exception:
                break

    def _feature_index(self, fid, wait=1.0):
        self._long([0x11, 0xFF, 0x00, self.SWID, fid >> 8, fid & 0xFF])
        end = time.time() + wait
        while time.time() < end:
            r = self._read(self.hl, 150)
            if not r or len(r) < 7:
                continue
            if r[2] == 0x00 and r[3] == self.SWID:
                return r[4]
            if r[2] == 0xFF:
                return 0
        return None

    def open(self):
        self.close()
        if self.hid is None:
            self.hid = import_hid()
        hid = self.hid
        entries = [d for d in hid.enumerate(0x046D, 0) if d.get("usage_page") == 0xFF00]
        log("Logitech vendor arayüzleri: %d" % len(entries))
        if not entries:
            raise RuntimeError("Logitech HID++ arayüzü bulunamadı. Klavye USB ile takılı mı?")
        cands = sorted(entries, key=lambda d: 0 if d.get("usage") == 2 else 1)
        errors = []
        for d in cands:
            name = d.get("product_string") or "?"
            h = hid.device()
            try:
                h.open_path(d["path"])
            except Exception as e:
                errors.append("%s: açılamadı (%s)" % (name, e))
                continue
            self.hl = h
            try:
                self._drain()
                f81 = self._feature_index(0x8081, 0.8)
                f71 = self._feature_index(0x8071, 0.8) if f81 else None
            except Exception as e:
                errors.append("%s (usage %s): %s" % (name, d.get("usage"), e))
                try:
                    h.close()
                except Exception:
                    pass
                self.hl = None
                continue
            if f81 and f71:
                self.f8081, self.f8071 = f81, f71
                for s in entries:
                    if (s.get("usage") == 1 and s is not d and
                            s.get("interface_number") == d.get("interface_number") and
                            s.get("product_id") == d.get("product_id")):
                        try:
                            hs = hid.device()
                            hs.open_path(s["path"])
                            self.hs = hs
                        except Exception as e:
                            log("kısa arayüz açılamadı: %s" % e)
                        break
                self.info = "%s (PID %04X) | 0x8071=%02X 0x8081=%02X | kısa arayüz: %s" % (
                    name, d.get("product_id", 0), f71, f81, "var" if self.hs else "yok")
                log("Bağlandı: " + self.info)
                return self.info
            try:
                h.close()
            except Exception:
                pass
            self.hl = None
        raise RuntimeError("Tuş başına RGB destekleyen klavye bulunamadı. " + "; ".join(errors))

    def init_software_control(self):
        i = self.f8071
        seq = [
            ("s", [0x10, 0xFF, i, 0x3D, 0x00, 0x00, 0x20]),
            ("s", [0x10, 0xFF, i, 0x5D, 0x00, 0x00, 0x00]),
            ("s", [0x10, 0xFF, i, 0x5D, 0x01, 0x03, 0x07]),
            ("l", [0x11, 0xFF, i, 0x7D, 0x01, 0x00, 0x00, 0x00, 0x3C, 0x01, 0x2C, 0x00]),
            ("l", [0x11, 0xFF, i, 0x7D, 0x01, 0x00, 0x00, 0x00, 0x00, 0x00, 0x5A, 0x00]),
            ("s", [0x10, 0xFF, i, 0x5D, 0x01, 0x03, 0x05]),
            ("s", [0x10, 0xFF, i, 0x3D, 0x00, 0x00, 0x01]),
        ]
        for kind, data in seq:
            if kind == "s":
                self._short(data)
            else:
                self._long(data)
            time.sleep(0.03)
        time.sleep(0.15)
        self._drain()
        log("Yazılım ışık kontrolü başlatıldı.")

    def _packet(self, records):
        p = bytearray(20)
        p[0], p[1], p[2], p[3] = 0x11, 0xFF, self.f8081, 0x1D
        pos = 4
        for led, (r, g, b) in records:
            p[pos:pos + 4] = bytes([led & 0xFF, r, g, b])
            pos += 4
        if pos < 20:
            p[pos] = 0xFF
        self._wr(self.hl, p)

    def send(self, changes, _retry=True):
        """changes: {led_id: (r, g, b)} -> gönder ve uygula."""
        t0 = time.perf_counter()
        cl = lambda v: max(0, min(255, int(v)))
        items = [(led, (cl(c[0]), cl(c[1]), cl(c[2]))) for led, c in sorted(changes.items())]
        mode = self.mode
        n = 0
        if mode == "grouped":
            # Aynı renkteki tuşları tek pakette gönder: 0x8081 işlev 6 (setRgbZonesSingleValue)
            groups = {}
            for led, col in items:
                if led in SPECIAL_SINGLE:
                    self._packet([(led, col)])
                    n += 1
                else:
                    groups.setdefault(col, []).append(led)
            for col, leds in groups.items():
                for i in range(0, len(leds), 13):
                    chunk = leds[i:i + 13]
                    p = bytearray(20)
                    p[0:4] = bytes([0x11, 0xFF, self.f8081, 0x6D])
                    p[4:7] = bytes(col)
                    p[7:7 + len(chunk)] = bytes(chunk)
                    if 7 + len(chunk) < 20:
                        p[7 + len(chunk)] = 0xFF
                    self._wr(self.hl, p)
                    n += 1
        elif mode == "triple":
            buf = []
            for led, col in items:
                if led in SPECIAL_SINGLE:
                    if buf:
                        self._packet(buf)
                        n += 1
                        buf = []
                    self._packet([(led, col)])
                    n += 1
                else:
                    buf.append((led, col))
                    if len(buf) == 3:
                        self._packet(buf)
                        n += 1
                        buf = []
            if buf:
                self._packet(buf)
                n += 1
        else:
            for led, col in items:
                self._packet([(led, col)])
                n += 1
                if mode == "slow" and n % 6 == 0:
                    time.sleep(0.002)
        commit = bytearray(20)
        commit[0], commit[1], commit[2], commit[3] = 0x11, 0xFF, self.f8081, 0x7D
        self._wr(self.hl, commit)
        self.stat_p += n + 1
        self.stat_t += time.perf_counter() - t0
        if _retry and self._saw_busy():
            self.busy_hits += 1
            if self.busy_hits <= 3 or self.busy_hits % 50 == 0:
                log("Klavye 'meşgul' yanıtı verdi, kare yeniden gönderiliyor (%d)." % self.busy_hits)
            time.sleep(0.03)
            self.send(changes, _retry=False)

    def _saw_busy(self):
        """Bekleyen yanıtlara bak: HID++ hata raporu (0xFF) ve hata kodu 8 = meşgul."""
        busy = False
        for _ in range(8):
            try:
                r = self.hl.read(20, 1)
            except Exception:
                break
            if not r:
                break
            if len(r) >= 6 and r[2] == 0xFF and r[5] == 0x08:
                busy = True
        return busy

    def close(self):
        for h in (self.hl, self.hs):
            try:
                if h:
                    h.close()
            except Exception:
                pass
        self.hl = self.hs = None


# ----------------------------------------------------------------------------
# Global klavye dinleyicisi
# ----------------------------------------------------------------------------
class KeyHook(threading.Thread):
    def __init__(self, q):
        super().__init__(daemon=True)
        self.q = q
        self.tid = None
        self.ready = threading.Event()
        self.error = ""

    def run(self):
        try:
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int,
                                          ctypes.c_size_t, ctypes.c_ssize_t)

            class KBD(ctypes.Structure):
                _fields_ = [("vkCode", wt.DWORD), ("scanCode", wt.DWORD),
                            ("flags", wt.DWORD), ("time", wt.DWORD),
                            ("dwExtraInfo", ctypes.c_size_t)]

            user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wt.HINSTANCE, wt.DWORD]
            user32.SetWindowsHookExW.restype = ctypes.c_void_p
            user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int,
                                              ctypes.c_size_t, ctypes.c_ssize_t]
            user32.CallNextHookEx.restype = ctypes.c_ssize_t
            user32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
            user32.GetMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT]
            user32.GetMessageW.restype = ctypes.c_int
            user32.PostThreadMessageW.argtypes = [wt.DWORD, wt.UINT, ctypes.c_size_t, ctypes.c_ssize_t]
            kernel32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
            kernel32.GetModuleHandleW.restype = wt.HMODULE
            kernel32.GetCurrentThreadId.restype = wt.DWORD
            self._user32 = user32
            q = self.q

            def proc(n, w, l):
                try:
                    if n == 0:
                        k = ctypes.cast(l, ctypes.POINTER(KBD)).contents
                        scan = k.scanCode & 0xFF
                        ext = k.flags & 0x01
                        if k.vkCode == 0x90:
                            code = 0x45
                        elif scan in (0x2A, 0x36) and ext:
                            code = 0
                        else:
                            code = (scan | 0x80) if ext else scan
                        if code:
                            if w in (0x100, 0x104):
                                q.put((code, True))
                            elif w in (0x101, 0x105):
                                q.put((code, False))
                except Exception:
                    pass
                return user32.CallNextHookEx(None, n, w, l)

            self._proc = HOOKPROC(proc)
            hook = user32.SetWindowsHookExW(13, self._proc,
                                            kernel32.GetModuleHandleW(None), 0)
            if not hook:
                self.error = "Klavye dinleyicisi kurulamadı (hata %d)." % ctypes.get_last_error()
                self.ready.set()
                return
            self.tid = kernel32.GetCurrentThreadId()
            self.ready.set()
            msg = wt.MSG()
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                pass
            user32.UnhookWindowsHookEx(hook)
        except Exception as e:
            self.error = "%s: %s" % (type(e).__name__, e)
            self.ready.set()

    def stop(self):
        if self.tid:
            try:
                self._user32.PostThreadMessageW(self.tid, 0x12, 0, 0)
            except Exception:
                pass


# ----------------------------------------------------------------------------
# Işık motoru
# ----------------------------------------------------------------------------
class Engine(threading.Thread):
    FPS = 40.0
    REFRESH = 10.0  # boştayken 10 saniyede bir tüm renkleri yeniden gönder
    STEPS = 12      # renk geçişi basamak sayısı

    def __init__(self, dev, cfg, q):
        super().__init__(daemon=True)
        self.dev, self.cfg, self.q = dev, cfg, q
        self.stop_evt = threading.Event()
        self.layout_name = None
        self.pos = {}
        self.allpos = {}
        self._set_layout(cfg["layout"])
        self.cur = {}
        self.sig = None
        self.last_full = 0.0
        self.flash = {}
        self.held = set()
        self.ripples = []
        self.fill_until = 0.0
        self.waves = []
        self.fcol = {}
        self.hue = 0.0
        self.all_col = None
        self.all_rel = -1e9
        self.busy = False
        self.last_err_t = 0.0
        self.stat_log_t = time.perf_counter()
        self.err_count = 0

    def _set_layout(self, name):
        self.layout_name = name
        self.pos = {DIK2LED[d]: p for d, p in build_layout(name).items() if d in DIK2LED}
        ap = {}
        for led in KEY_LEDS:
            ap[led] = self.pos.get(led, (8.0, 3.0))
        for i, led in enumerate(BAR_LEDS):
            ap[led] = (0.5 + i * (19.0 / 29.0), -1.2)
        self.allpos = ap

    def fill_test(self, seconds=1.5):
        self.fill_until = time.perf_counter() + seconds

    def run(self):
        frame = 1.0 / self.FPS
        while not self.stop_evt.is_set():
            t = time.perf_counter()
            try:
                self.step(t)
                self.err_count = 0
            except Exception as e:
                self.err_count += 1
                if t - self.last_err_t > 2.0:
                    self.last_err_t = t
                    log("Hata: %s: %s" % (type(e).__name__, e))
                    self._reconnect()
            if t - self.stat_log_t > 3.0:
                self.stat_log_t = t
                if self.dev.stat_p > 40:
                    log("Gönderim: son 3 sn'de %d paket, ortalama %.2f ms/paket (mod: %s)" % (
                        self.dev.stat_p, 1000.0 * self.dev.stat_t / self.dev.stat_p, self.dev.mode))
                self.dev.stat_p = 0
                self.dev.stat_t = 0.0
            dt = time.perf_counter() - t
            self.stop_evt.wait(max(0.001, frame - dt))

    def _reconnect(self):
        try:
            self.dev.open()
            self.dev.init_software_control()
            self.sig = None
            log("Yeniden bağlanıldı.")
        except Exception as e:
            log("Yeniden bağlanılamadı: %s" % e)

    def _next_color(self, press):
        """Paylaşılan koddaki gibi: her basışta gökkuşağında bir sonraki renk."""
        if self.cfg.get("rainbow", True):
            self.hue = (self.hue + 0.06) % 1.0
            r, g, b = colorsys.hsv_to_rgb(self.hue, 1.0, 1.0)
            return (int(r * 255), int(g * 255), int(b * 255))
        return press

    @staticmethod
    def _blend(base, contribs):
        sv = sum(i for i, _ in contribs)
        if sv <= 0.0:
            return base
        tv = min(1.0, sv)
        wr = sum(c[0] * i for i, c in contribs) / sv
        wg = sum(c[1] * i for i, c in contribs) / sv
        wb = sum(c[2] * i for i, c in contribs) / sv
        return tuple(int(round(bc * (1.0 - tv) + wc * tv)) for bc, wc in zip(base, (wr, wg, wb)))

    def step(self, now):
        cfg = self.cfg
        if cfg["layout"] != self.layout_name:
            self._set_layout(cfg["layout"])
        base = tuple(int(v) for v in cfg["base"])
        press = tuple(int(v) for v in cfg["press"])
        fade = max(0.05, float(cfg["fade"]))
        radius = float(cfg["radius"])
        use_bar = bool(cfg["bar"])
        self.dev.mode = cfg.get("pkt", "grouped")
        changes = {}

        sig = (base, use_bar)
        if sig != self.sig or (now - self.last_full > self.REFRESH and not self.busy):
            if sig != self.sig:
                self.cur = {}
                self.sig = sig
            for led in KEY_LEDS + (BAR_LEDS if use_bar else []):
                self.cur.setdefault(led, base)
            changes = dict(self.cur)
            self.last_full = now
            try:
                self.dev._drain()
            except Exception:
                pass

        # tüm klavyeyi yakma testi
        if now < self.fill_until:
            for led in list(self.cur):
                if self.cur[led] != press:
                    self.cur[led] = press
                    changes[led] = press
            if changes:
                self.dev.send(changes)
            return

        effect = cfg.get("effect", "wave_all")
        speed = max(5.0, float(cfg.get("speed", 40)))
        STEPS = float(self.STEPS)

        while True:
            try:
                code, down = self.q.get_nowait()
            except queue.Empty:
                break
            led = DIK2LED.get(code)
            real = led is not None
            if not real:
                led = 0x1000 + code      # eşlenmemiş tuş: yine de tepki ver
            if down:
                if led not in self.held:
                    self.held.add(led)
                    pc = self._next_color(press)
                    self.all_col = pc
                    if real:
                        self.flash[led] = None
                        self.fcol[led] = pc
                    if effect == "wave_all":
                        cx, cy = self.allpos.get(led, (8.0, 3.0))
                        self.waves.append((cx, cy, now, pc))
                        del self.waves[:-8]
                    elif effect == "ring" and radius > 0 and led in self.pos:
                        cx, cy = self.pos[led]
                        self.ripples.append((cx, cy, now, pc))
            else:
                self.held.discard(led)
                if led in self.flash:
                    self.flash[led] = now
                if not self.held:
                    self.all_rel = now

        wave_life = 26.0 / speed + fade
        self.waves = [w for w in self.waves if now - w[2] < wave_life]
        self.ripples = [r for r in self.ripples if now - r[2] < fade]

        if effect == "all":
            inten = 1.0 if self.held else max(0.0, 1.0 - (now - self.all_rel) / fade)
            inten = round(inten * STEPS) / STEPS
            col = self._blend(base, [(inten, self.all_col or press)])
            for led in self.cur:
                if self.cur[led] != col:
                    self.cur[led] = col
                    changes[led] = col
            self.flash.clear()
            self.waves = []
            self.ripples = []
            self.busy = bool(self.held) or inten > 0
        else:
            nonbase = {l for l, c in self.cur.items() if c != base}
            self.busy = bool(self.flash or self.ripples or self.waves or nonbase)
            if self.busy:
                targets = set(self.flash) | nonbase
                if self.waves:
                    targets |= set(self.cur)
                elif self.ripples:
                    targets |= set(self.pos)
                for led in targets:
                    if led not in self.cur:
                        continue
                    contribs = []
                    if led in self.flash:
                        rel = self.flash[led]
                        fi = 1.0 if rel is None else max(0.0, 1.0 - (now - rel) / fade)
                        if fi > 0.0:
                            contribs.append((fi, self.fcol.get(led, press)))
                    if self.waves and led in self.allpos:
                        x, y = self.allpos[led]
                        for cx, cy, t0, wc in self.waves:
                            t = (now - t0) - math.hypot(x - cx, y - cy) / speed
                            if t >= 0:
                                iw = round(max(0.0, 1.0 - t / fade) * STEPS) / STEPS
                                if iw > 0.0:
                                    contribs.append((iw, wc))
                    if self.ripples and led in self.pos:
                        x, y = self.pos[led]
                        for cx, cy, t0, rc in self.ripples:
                            age = (now - t0) / fade
                            d = math.hypot(x - cx, y - cy)
                            band = 1.0 - abs(d - radius * age) / 1.3
                            if band > 0:
                                contribs.append((band * (1.0 - age), rc))
                    col = self._blend(base, contribs)
                    if col != self.cur[led]:
                        self.cur[led] = col
                        changes[led] = col
                    if led in self.flash and self.flash[led] is not None and not contribs:
                        del self.flash[led]
                        self.fcol.pop(led, None)

        if changes:
            self.dev.send(changes)

    def stop(self):
        self.stop_evt.set()


# ----------------------------------------------------------------------------
# Arayüz
# ----------------------------------------------------------------------------
def load_cfg():
    cfg = dict(DEFAULT_CFG)
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as fh:
            cfg.update(json.load(fh))
    except Exception:
        pass
    if cfg.get("cfg_ver", 0) < 2:
        cfg["pkt"] = "grouped"
        cfg["cfg_ver"] = 2
    return cfg


def save_cfg(cfg):
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as fh:
            json.dump(cfg, fh)
    except Exception:
        pass


def main():
    import tkinter as tk
    from tkinter import ttk, colorchooser, messagebox

    if os.name != "nt" and not os.environ.get("KD_PREVIEW"):
        print("Bu uygulama sadece Windows'ta çalışır.")
        return

    for fn in (lambda: ctypes.windll.shcore.SetProcessDpiAwareness(1),
               lambda: ctypes.windll.winmm.timeBeginPeriod(1)):
        try:
            fn()
        except Exception:
            pass

    # ---- renk paleti
    BG, CARD, FIELD, TRACK, BORDER = "#12141a", "#1c1f28", "#262a36", "#2c3140", "#323848"
    FG, MUTED = "#e8eaf1", "#8d93a6"
    ACCENT, ACCENT_H = "#5b8cff", "#7aa2ff"
    OK, WARN, BAD = "#3ddc97", "#ffb454", "#ff5d6c"
    FONT, SMALL, BOLD = ("Segoe UI", 10), ("Segoe UI", 9), ("Segoe UI Semibold", 10)

    cfg = load_cfg()
    root = tk.Tk()
    root.title(APP_TITLE)
    root.configure(bg=BG)
    root.resizable(False, False)
    state = {"dev": None, "engine": None, "hook": None, "q": None, "running": False}
    hexcol = lambda rgb: "#%02x%02x%02x" % tuple(int(v) for v in rgb)

    # ---- ttk stilleri
    st = ttk.Style(root)
    try:
        st.theme_use("clam")
    except Exception:
        pass
    st.configure(".", background=CARD, foreground=FG, font=FONT, bordercolor=CARD, focuscolor=CARD)
    st.configure("TCombobox", fieldbackground=FIELD, background=FIELD, foreground=FG,
                 arrowcolor=MUTED, bordercolor=BORDER, lightcolor=FIELD, darkcolor=FIELD,
                 padding=6, relief="flat")
    st.map("TCombobox", fieldbackground=[("readonly", FIELD)], foreground=[("readonly", FG)],
           background=[("readonly", FIELD)], selectbackground=[("readonly", FIELD)],
           selectforeground=[("readonly", FG)], arrowcolor=[("active", FG)])
    st.configure("Horizontal.TScale", background=ACCENT, troughcolor=TRACK, bordercolor=CARD,
                 lightcolor=ACCENT, darkcolor=ACCENT, gripcount=0)
    st.map("Horizontal.TScale", background=[("active", ACCENT_H), ("disabled", TRACK)],
           lightcolor=[("active", ACCENT_H), ("disabled", TRACK)],
           darkcolor=[("active", ACCENT_H), ("disabled", TRACK)])
    for opt, val in (("background", FIELD), ("foreground", FG),
                     ("selectBackground", ACCENT), ("selectForeground", "#ffffff")):
        root.option_add("*TCombobox*Listbox." + opt, val)
    root.option_add("*TCombobox*Listbox.font", FONT)

    # ---- yardımcı bileşenler
    class Switch(tk.Canvas):
        W, H = 42, 22

        def __init__(self, parent, value, command=None):
            super().__init__(parent, width=self.W, height=self.H, bg=CARD,
                             highlightthickness=0, cursor="hand2")
            self.value, self.command = bool(value), command
            self.bind("<Button-1>", self._toggle)
            self._draw()

        def _draw(self):
            self.delete("all")
            col = ACCENT if self.value else TRACK
            r = self.H / 2
            self.create_oval(0, 0, self.H, self.H, fill=col, outline=col)
            self.create_oval(self.W - self.H, 0, self.W, self.H, fill=col, outline=col)
            self.create_rectangle(r, 0, self.W - r, self.H, fill=col, outline=col)
            x = self.W - r - 1 if self.value else r + 1
            self.create_oval(x - 8, r - 8, x + 8, r + 8, fill="#ffffff", outline="#ffffff")

        def _toggle(self, _=None):
            self.value = not self.value
            self._draw()
            if self.command:
                self.command(self.value)

    def make_button(parent, text, command, kind="secondary"):
        colors = {"primary": (ACCENT, ACCENT_H, "#ffffff"),
                  "danger": (BAD, "#ff7f8b", "#ffffff"),
                  "secondary": (FIELD, TRACK, FG)}
        b = tk.Button(parent, text=text, command=command, relief="flat", bd=0, cursor="hand2",
                      font=BOLD, padx=16, pady=8, activeforeground="#ffffff",
                      highlightthickness=0, takefocus=0)
        b.kind = kind

        def paint(hover=False):
            bg, bgh, fg = colors[b.kind]
            b.config(bg=bgh if hover else bg, fg=fg, activebackground=bgh)
        b.paint = paint
        b.bind("<Enter>", lambda e: paint(True) if str(b["state"]) != "disabled" else None)
        b.bind("<Leave>", lambda e: paint(False))
        paint()
        return b

    def card(parent, title):
        outer = tk.Frame(parent, bg=CARD, highlightthickness=1, highlightbackground=BORDER)
        outer.pack(fill="x", pady=(0, 12))
        inner = tk.Frame(outer, bg=CARD)
        inner.pack(fill="x", padx=16, pady=(12, 14))
        tk.Label(inner, text=title.upper(), bg=CARD, fg=MUTED, font=("Segoe UI Semibold", 8)
                 ).grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 8))
        inner.columnconfigure(1, weight=1)
        return inner

    def lbl(parent, text, row, muted=False):
        l = tk.Label(parent, text=text, bg=CARD, fg=MUTED if muted else FG, font=FONT, anchor="w")
        l.grid(row=row, column=0, sticky="w", pady=6)
        return l

    # ---- sayfa
    page = tk.Frame(root, bg=BG)
    page.pack(fill="both", expand=True, padx=18, pady=16)

    head = tk.Frame(page, bg=BG)
    head.pack(fill="x", pady=(0, 14))
    tk.Label(head, text="Klavye Dalga Rengi", bg=BG, fg=FG, font=("Segoe UI Semibold", 17)).pack(anchor="w")
    tk.Label(head, text="Logitech G316 X 98  ·  tuşa basınca renkli dalga", bg=BG, fg=MUTED,
             font=SMALL).pack(anchor="w")
    pill = tk.Frame(head, bg=BG)
    pill.place(relx=1.0, rely=0.5, anchor="e")
    dot = tk.Canvas(pill, width=12, height=12, bg=BG, highlightthickness=0)
    dot.pack(side="left", padx=(0, 6))
    dot_item = dot.create_oval(1, 1, 11, 11, fill=MUTED, outline=MUTED)
    status_lbl = tk.Label(pill, text="Hazır", bg=BG, fg=MUTED, font=SMALL)
    status_lbl.pack(side="left")

    def set_status(text, kind="idle"):
        col = {"idle": MUTED, "busy": WARN, "ok": OK, "err": BAD}[kind]
        dot.itemconfig(dot_item, fill=col, outline=col)
        status_lbl.config(text=text, fg=col if kind != "idle" else MUTED)

    # ---- Renkler kartı
    c1 = card(page, "Renkler")
    lbl(c1, "Bekleme rengi", 1)
    base_tile = tk.Label(c1, width=9, bg=hexcol(cfg["base"]), cursor="hand2",
                         highlightthickness=2, highlightbackground=BORDER)
    base_tile.grid(row=1, column=2, sticky="e")
    lbl(c1, "Basınca çıkacak renk", 2)
    press_tile = tk.Label(c1, width=9, bg=hexcol(cfg["press"]), cursor="hand2",
                          highlightthickness=2, highlightbackground=BORDER)
    press_tile.grid(row=2, column=2, sticky="e")
    lbl(c1, "Gökkuşağı (her basışta farklı renk)", 3)
    pv = tk.Canvas(c1, height=14, bg=CARD, highlightthickness=0)
    pv.grid(row=4, column=0, columnspan=3, sticky="ew", pady=(6, 0))

    def draw_preview(_=None):
        pv.delete("all")
        w = max(pv.winfo_width(), 100)
        n = 64
        b0, p0 = cfg["base"], cfg["press"]
        for i in range(n):
            if cfg.get("rainbow", True):
                r, g, b = colorsys.hsv_to_rgb(i / float(n), 1.0, 1.0)
                col = (int(r * 255), int(g * 255), int(b * 255))
            else:
                f = i / float(n - 1)
                col = tuple(int(b0[k] + (p0[k] - b0[k]) * f) for k in range(3))
            pv.create_rectangle(i * w / n, 0, (i + 1) * w / n + 1, 14, fill=hexcol(col), outline="")
    pv.bind("<Configure>", draw_preview)

    def pick(key, tile, title):
        def go(_=None):
            res = colorchooser.askcolor(color=hexcol(cfg[key]), title=title, parent=root)
            if res and res[0]:
                cfg[key] = [int(v) for v in res[0]]
                tile.config(bg=hexcol(cfg[key]))
                save_cfg(cfg)
                draw_preview()
        tile.bind("<Button-1>", go)
    pick("base", base_tile, "Bekleme rengi")
    pick("press", press_tile, "Basınca çıkacak renk")

    def on_rainbow(v):
        cfg["rainbow"] = bool(v)
        save_cfg(cfg)
        draw_preview()
    Switch(c1, cfg.get("rainbow", True), on_rainbow).grid(row=3, column=2, sticky="e")

    # ---- Dalga kartı
    c2 = card(page, "Dalga efekti")
    EFFECTS = {"Dalga: tüm klavyeye yayılır": "wave_all",
               "Tüm klavye aynı anda": "all",
               "İnce halka dalga": "ring",
               "Sadece basılan tuş": "key"}
    einv = {v: k for k, v in EFFECTS.items()}
    lbl(c2, "Efekt", 1)
    eff_var = tk.StringVar(value=einv.get(cfg.get("effect", "wave_all"), "Dalga: tüm klavyeye yayılır"))
    eff = ttk.Combobox(c2, textvariable=eff_var, state="readonly", values=list(EFFECTS), width=28)
    eff.grid(row=1, column=1, columnspan=2, sticky="e")

    sliders = {}

    def slider(row, label, key, lo, hi, fmt, rnd):
        lbl(c2, label, row)
        var = tk.DoubleVar(value=cfg[key])
        val = tk.Label(c2, text=fmt % cfg[key], bg=CARD, fg=MUTED, font=SMALL, width=7, anchor="e")
        val.grid(row=row, column=2, sticky="e")

        def cb(_=None):
            cfg[key] = rnd(float(var.get()))
            val.config(text=fmt % cfg[key])
            save_cfg(cfg)
        sc = ttk.Scale(c2, from_=lo, to=hi, variable=var, command=cb, length=200)
        sc.grid(row=row, column=1, sticky="ew", padx=(14, 8))
        sliders[key] = sc

    slider(2, "Sönme süresi", "fade", 0.2, 3.0, "%.1f sn", lambda v: round(v, 2))
    slider(3, "Dalga hızı", "speed", 10, 120, "%.0f", lambda v: int(round(v)))
    slider(4, "Halka genişliği", "radius", 0, 15, "%.0f tuş", lambda v: int(round(v)))

    def refresh_enabled(_=None):
        e = cfg.get("effect", "wave_all")
        sliders["speed"].state(["!disabled"] if e == "wave_all" else ["disabled"])
        sliders["radius"].state(["!disabled"] if e == "ring" else ["disabled"])

    def on_eff(_=None):
        cfg["effect"] = EFFECTS[eff_var.get()]
        save_cfg(cfg)
        refresh_enabled()
    eff.bind("<<ComboboxSelected>>", on_eff)
    refresh_enabled()

    lbl(c2, "Klavye düzeni", 5)
    lay_var = tk.StringVar(value=cfg["layout"])
    lay = ttk.Combobox(c2, textvariable=lay_var, state="readonly", width=28,
                       values=["ISO (Türkçe)", "ANSI (ABD)"])
    lay.grid(row=5, column=1, columnspan=2, sticky="e")
    lay.bind("<<ComboboxSelected>>", lambda e: (cfg.__setitem__("layout", lay_var.get()), save_cfg(cfg)))

    lbl(c2, "Üstteki ışık çubuğu da katılsın", 6)
    Switch(c2, cfg.get("bar", True),
           lambda v: (cfg.__setitem__("bar", bool(v)), save_cfg(cfg))).grid(row=6, column=2, sticky="e")

    # ---- Gönderim kartı
    c3 = card(page, "Gönderim")
    MODES = {"Hızlı: renk grupları (önerilen)": "grouped",
             "Tek tek (yavaş ama güvenli)": "single",
             "Tek tek + yavaş": "slow",
             "Üçlü gruplar (bazı tuşlar eksik yanabilir)": "triple"}
    inv = {v: k for k, v in MODES.items()}
    lbl(c3, "Gönderim modu", 1)
    pkt_var = tk.StringVar(value=inv.get(cfg.get("pkt", "grouped"), "Hızlı: renk grupları (önerilen)"))
    pkt = ttk.Combobox(c3, textvariable=pkt_var, state="readonly", values=list(MODES), width=34)
    pkt.grid(row=1, column=1, columnspan=2, sticky="e")
    pkt.bind("<<ComboboxSelected>>",
             lambda e: (cfg.__setitem__("pkt", MODES[pkt_var.get()]), save_cfg(cfg),
                        log("Gönderim modu: " + pkt_var.get())))

    # ---- Düğmeler
    bar = tk.Frame(page, bg=BG)
    bar.pack(fill="x", pady=(2, 8))
    btn = make_button(bar, "▶  Başlat", None, "primary")
    btn.pack(side="left")
    fill_btn = make_button(bar, "Tüm klavyeyi yak", None, "secondary")
    fill_btn.pack(side="left", padx=(8, 0))
    wave_btn = make_button(bar, "Test dalgası", None, "secondary")
    wave_btn.pack(side="left", padx=(8, 0))

    hint = tk.Label(page, text="G HUB kapalıyken çalışır. Durdurunca klavye son rengini korur.",
                    bg=BG, fg=MUTED, font=SMALL, anchor="w")
    hint.pack(fill="x", pady=(2, 8))

    # ---- Ayrıntılar (kayıt)
    log_open = tk.BooleanVar(value=False)
    log_btn = tk.Label(page, text="Ayrıntıları göster  ▾", bg=BG, fg=MUTED, font=SMALL, cursor="hand2")
    log_btn.pack(anchor="w")
    log_wrap = tk.Frame(page, bg=BG)
    logbox = tk.Text(log_wrap, width=64, height=8, state="disabled", font=("Consolas", 8),
                     bg=CARD, fg=MUTED, relief="flat", highlightthickness=1,
                     highlightbackground=BORDER, insertbackground=FG, padx=8, pady=6)
    logbox.pack(fill="x")

    def toggle_log(_=None):
        if log_open.get():
            log_wrap.pack_forget()
            log_btn.config(text="Ayrıntıları göster  ▾")
            log_open.set(False)
        else:
            log_wrap.pack(fill="x", pady=(6, 0))
            log_btn.config(text="Ayrıntıları gizle  ▴")
            log_open.set(True)
    log_btn.bind("<Button-1>", toggle_log)

    # ---- İşlevler
    def stop_all():
        e, h, d = state["engine"], state["hook"], state["dev"]
        if e:
            e.stop()
            e.join(timeout=1.5)
        if h:
            h.stop()
        if d:
            d.close()
        state.update(dev=None, engine=None, hook=None, q=None, running=False)

    result_q = queue.Queue()

    def worker():
        dev = G316()
        try:
            log("Başlatılıyor...")
            if ghub_running():
                log("UYARI: G HUB çalışıyor görünüyor. Işık çakışırsa G HUB'ı tamamen kapatın.")
            log("Klavye aranıyor...")
            info = dev.open()
            log("Yazılım ışık kontrolü başlatılıyor...")
            dev.init_software_control()
            q = queue.Queue()
            hook = KeyHook(q)
            hook.start()
            hook.ready.wait(3)
            if hook.error or not hook.tid:
                raise RuntimeError(hook.error or "Klavye dinleyicisi başlatılamadı.")
            engine = Engine(dev, cfg, q)
            engine.start()
            result_q.put(("ok", dev, engine, hook, q, info))
        except Exception as ex:
            log("Başlatılamadı: %s" % ex)
            try:
                dev.close()
            except Exception:
                pass
            result_q.put(("err", str(ex)))

    def set_btn(text, kind, enabled=True):
        btn.kind = kind
        btn.config(text=text, state="normal" if enabled else "disabled")
        btn.paint()

    def toggle():
        if state["running"]:
            stop_all()
            set_btn("▶  Başlat", "primary")
            set_status("Durduruldu", "idle")
        else:
            set_btn("Bağlanılıyor...", "secondary", False)
            set_status("Bağlanılıyor...", "busy")
            threading.Thread(target=worker, daemon=True).start()
    btn.config(command=toggle)

    def check_result():
        try:
            res = result_q.get_nowait()
        except queue.Empty:
            return
        if res[0] == "ok":
            _, dev, engine, hook, q, info = res
            state.update(dev=dev, engine=engine, hook=hook, q=q, running=True)
            set_btn("■  Durdur", "danger")
            set_status("Çalışıyor", "ok")
        else:
            set_btn("▶  Başlat", "primary")
            set_status("Bağlanamadı", "err")
            if not log_open.get():
                toggle_log()
            messagebox.showerror(APP_TITLE, "Başlatılamadı:\n\n%s\n\nKayıt dosyası:\n%s" % (res[1], LOG_PATH))

    def do_fill():
        if state["running"]:
            state["engine"].fill_test(1.5)
        else:
            set_status("Önce Başlat'a basın", "busy")
    fill_btn.config(command=do_fill)

    def do_wave():
        if not state["running"]:
            set_status("Önce Başlat'a basın", "busy")
            return
        state["q"].put((0x22, True))
        root.after(150, lambda: state["q"] and state["q"].put((0x22, False)))
    wave_btn.config(command=do_wave)

    def poll():
        check_result()
        try:
            while True:
                line = LOG_Q.get_nowait()
                logbox.config(state="normal")
                logbox.insert("end", line + "\n")
                logbox.see("end")
                logbox.config(state="disabled")
        except queue.Empty:
            pass
        root.after(300, poll)
    poll()

    def on_close():
        stop_all()
        save_cfg(cfg)
        try:
            ctypes.windll.winmm.timeEndPeriod(1)
        except Exception:
            pass
        root.destroy()
    root.protocol("WM_DELETE_WINDOW", on_close)

    # koyu başlık çubuğu (Windows 10/11)
    def dark_titlebar():
        try:
            root.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
            val = ctypes.c_int(1)
            for attr in (20, 19):
                if ctypes.windll.dwmapi.DwmSetWindowAttribute(
                        hwnd, attr, ctypes.byref(val), ctypes.sizeof(val)) == 0:
                    break
        except Exception:
            pass
    root.after(30, dark_titlebar)

    log("Hazır. Kayıt dosyası: " + LOG_PATH)
    if os.environ.get("KD_PREVIEW_SHOT"):
        root.after(600, lambda: (open(os.environ["KD_PREVIEW_SHOT"] + ".ok", "w").write("x"), None))
    root.mainloop()


if __name__ == "__main__":
    main()
