# -*- coding: utf-8 -*-
"""G316 X 98 tanılama: her adımı ekrana yazar. Çalıştır: python tani.py"""
import sys, struct, time, subprocess

def p(*a):
    print(*a, flush=True)

p("Python:", sys.version.split()[0], "-", struct.calcsize("P") * 8, "bit")
p("1) hid paketi yükleniyor...")
try:
    import hid
    p("   hid dosyası:", getattr(hid, "__file__", "?"))
    if not hasattr(hid, "device"):
        p("   !! YANLIŞ 'hid' paketi. Çalıştırın: pip uninstall -y hid   sonra:  pip install hidapi")
        input("Enter'a basın..."); sys.exit()
except Exception as e:
    p("   !! hid yok:", e)
    p("   Çalıştırın: pip install hidapi")
    input("Enter'a basın..."); sys.exit()

p("2) Logitech aygıtları listeleniyor...")
devs = hid.enumerate(0x046D, 0)
p("   toplam Logitech arayüzü:", len(devs))
for d in devs:
    p("   - %s | PID %04X | arayüz %s | usage_page 0x%04X usage 0x%04X" % (
        d.get("product_string"), d["product_id"], d.get("interface_number"),
        d.get("usage_page", 0), d.get("usage", 0)))

vend = [d for d in devs if d.get("usage_page") == 0xFF00]
p("3) HID++ (0xFF00) arayüzleri:", len(vend))
for d in vend:
    p("   -> açılıyor: %s usage 0x%04X ..." % (d.get("product_string"), d.get("usage", 0)))
    h = hid.device()
    try:
        h.open_path(d["path"])
    except Exception as e:
        p("      açılamadı:", e); continue
    p("      açıldı.")
    for fid in (0x8081, 0x8071):
        req = bytearray(20); req[:6] = bytes([0x11, 0xFF, 0x00, 0x0D, fid >> 8, fid & 0xFF])
        try:
            n = h.write(bytes(req))
        except Exception as e:
            p("      yazma hatası:", e); break
        if n is None or n < 0:
            p("      yazma başarısız (bu arayüz uzun rapor almıyor olabilir)"); break
        t = time.time(); got = None
        while time.time() - t < 1.0:
            r = h.read(20, 100)
            if r:
                r = list(r)
                got = r; break
        p("      özellik 0x%04X -> yanıt:" % fid, got and bytes(got[:8]).hex())
    h.close()
p("Bitti. Bu ekranın tamamını bana gönderin.")
input("Kapatmak için Enter'a basın...")
