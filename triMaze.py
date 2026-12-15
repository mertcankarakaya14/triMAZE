import copy
import ctypes
import json
import os
import socket
import subprocess
import threading
import time
import urllib.request
import zipfile

import cv2
import mediapipe as mp
import numpy as np
import pyaudio
import vosk

# Vosk'un gereksiz terminal loglarını kapat
vosk.SetLogLevel(-1)

# --- DOSYA YOLLARI VE ÇEVRİMDIŞI TÜRKÇE SES MODELİ ---
SCRIPT_DIZINI = os.path.dirname(os.path.abspath(__file__))
MODEL_KLASOR = os.path.join(SCRIPT_DIZINI, "vosk-model-small-tr-0.3")
MODEL_URL = "https://alphacephei.com/vosk/models/vosk-model-small-tr-0.3.zip"
HIZ_DOSYASI = os.path.join(SCRIPT_DIZINI, "hiz_ayarlari.json")
ROTA_DOSYASI = os.path.join(SCRIPT_DIZINI, "son_rota.json")

# Mikrofon ses algılama eşiği (Gürültüde tetiklenirse artır, zor algılarsa düşür)
SES_ESIGI = 350

# --- 3 ROBOTUN IP LİSTESİ, PORT VE VARSAYILAN PWM HIZLARI ---
ROBOT_IPS = [
    "10.216.205.82",   # 1. Robot
    "10.216.205.147",  # 2. Robot
    "10.216.205.113",  # 3. Robot
]
UDP_PORT = 4210

VARSAYILAN_HIZLAR = {
    "1": {"ileri": {"A": 120, "B": 120}, "geri": {"A": 120, "B": 120}},
    "2": {"ileri": {"A": 222, "B": 245}, "geri": {"A": 222, "B": 245}},
    "3": {"ileri": {"A": 245, "B": 245}, "geri": {"A": 245, "B": 245}},
}

HIZ_ADIMI = 5
KLAVYE_KOMUT_SURESI = 0.65

TIP_IDS = [4, 8, 12, 16, 20]
PIP_IDS = [2, 6, 10, 14, 18]

# Sesli komut -> (UDP kodu, ekranda görünecek ASCII etiket)
SES_KOMUT_HARITASI = {
    "bir": ("F", "ileri (1)"),
    "ileri": ("F", "ileri"),
    "iki": ("B", "geri (2)"),
    "geri": ("B", "geri"),
    "üç": ("R", "saga (3)"),
    "sağ": ("R", "sag"),
    "sağa": ("R", "saga"),
    "dört": ("L", "sola (4)"),
    "sol": ("L", "sol"),
    "sola": ("L", "sola"),
    "beş": ("S", "dur (5)"),
    "dur": ("S", "dur"),
}

KOMUT_GORUNUM = {
    "F": ("ILERI", (0, 255, 0)),
    "B": ("GERI", (0, 255, 255)),
    "R": ("SAGA", (255, 165, 0)),
    "L": ("SOLA", (255, 0, 255)),
    "S": ("DUR", (0, 0, 255)),
}

KLAVYE_YON_TUSLARI = {
    ord("w"): ("F", "W"),
    ord("W"): ("F", "W"),
    ord("s"): ("B", "S"),
    ord("S"): ("B", "S"),
    ord("a"): ("L", "A"),
    ord("A"): ("L", "A"),
    ord("d"): ("R", "D"),
    ord("D"): ("R", "D"),
}

# Paylaşılan durum (ses / ağ / kalibrasyon iş parçacıkları arasında)
durum_kilidi = threading.Lock()
mikrofon_aktif = False
sesli_komut = "S"
son_duyulan_metin = "-"
ses_durum_mesaji = "Kapali ('M' ile ac)"
anlik_ses_seviyesi = 0
robot_online = [False, False, False]


def ekran_cozunurlugu_al():
    """Windows ana monitör çözünürlüğünü dinamik olarak okur."""
    try:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            ctypes.windll.user32.SetProcessDPIAware()
        w = ctypes.windll.user32.GetSystemMetrics(0)
        h = ctypes.windll.user32.GetSystemMetrics(1)
        if w >= 640 and h >= 480:
            return int(w), int(h)
    except Exception:
        pass
    return 1920, 1080


def hiz_sinirla(deger):
    """PWM hız değerini 0-255 aralığına sabitler."""
    return max(0, min(255, int(deger)))


def hizlari_yukle(dosya_yolu=HIZ_DOSYASI):
    """Kayıtlı ileri/geri hız kalibrasyonlarını yükler; eski formatı otomatik dönüştürür."""
    hizlar = copy.deepcopy(VARSAYILAN_HIZLAR)
    if not os.path.isfile(dosya_yolu):
        return hizlar
    try:
        with open(dosya_yolu, "r", encoding="utf-8") as f:
            veri = json.load(f)
        for rid in ("1", "2", "3"):
            kayit = veri.get(rid)
            if not isinstance(kayit, dict):
                continue
            if "ileri" in kayit or "geri" in kayit:
                for yon in ("ileri", "geri"):
                    yon_veri = kayit.get(yon)
                    if isinstance(yon_veri, dict):
                        a = yon_veri.get("A", hizlar[rid][yon]["A"])
                        b = yon_veri.get("B", hizlar[rid][yon]["B"])
                        hizlar[rid][yon]["A"] = hiz_sinirla(a)
                        hizlar[rid][yon]["B"] = hiz_sinirla(b)
            elif "A" in kayit or "B" in kayit:
                # Eski tek profilli JSON dosyasını ileri & geri olarak aktar
                a = hiz_sinirla(kayit.get("A", hizlar[rid]["ileri"]["A"]))
                b = hiz_sinirla(kayit.get("B", hizlar[rid]["ileri"]["B"]))
                hizlar[rid]["ileri"] = {"A": a, "B": b}
                hizlar[rid]["geri"] = {"A": a, "B": b}
    except Exception:
        pass
    return hizlar


def hizlari_kaydet(hizlar, dosya_yolu=HIZ_DOSYASI):
    """Güncel hız kalibrasyonlarını JSON dosyasına kaydeder."""
    try:
        with open(dosya_yolu, "w", encoding="utf-8") as f:
            json.dump(hizlar, f, indent=2, ensure_ascii=False)
    except Exception:
        pass


def rotayi_yukle(dosya_yolu=ROTA_DOSYASI):
    """Kaydedilmiş son rotayı diskten yükler."""
    if not os.path.isfile(dosya_yolu):
        return []
    try:
        with open(dosya_yolu, "r", encoding="utf-8") as f:
            veri = json.load(f)
        if isinstance(veri, list):
            temiz = []
            for oge in veri:
                if (
                    isinstance(oge, (list, tuple))
                    and len(oge) == 2
                    and oge[0] in ("F", "B", "R", "L", "S")
                    and isinstance(oge[1], (int, float))
                    and oge[1] > 0
                ):
                    temiz.append([oge[0], float(oge[1])])
            return temiz
    except Exception:
        pass
    return []


def rotayi_kaydet(rota, dosya_yolu=ROTA_DOSYASI):
    """Kaydedilen rotayı JSON dosyasına yazar."""
    try:
        with open(dosya_yolu, "w", encoding="utf-8") as f:
            json.dump(rota, f, indent=2, ensure_ascii=False)
    except Exception:
        pass


def hiz_gonder(sock, robot_idx, hizlar, yon="ileri"):
    """Tek bir robotun belirtilen yön ('ileri'/'geri') A ve B hızlarını gönderir."""
    rid = str(robot_idx + 1)
    ip = ROBOT_IPS[robot_idx]
    with durum_kilidi:
        a = hizlar[rid][yon]["A"]
        b = hizlar[rid][yon]["B"]
    for paket in (f"VA{a}".encode(), f"VB{b}".encode()):
        try:
            sock.sendto(paket, (ip, UDP_PORT))
        except Exception:
            pass


def tum_hizlari_gonder(sock, hizlar, yon="ileri"):
    """Kayıtlı kalibrasyon hızlarını 3 robota da gönderir."""
    for idx in range(len(ROBOT_IPS)):
        hiz_gonder(sock, idx, hizlar, yon)


def komut_gonder(sock, komut, hedef_robot, gonderim_durumu, hizlar=None):
    """Seçili robot(lar)a hareket komutunu yollar; ileri/geri geçişinde hız profilini günceller."""
    suan = time.time()
    gereken_yon = gonderim_durumu.get("yon", "ileri")
    if komut == "B":
        gereken_yon = "geri"
    elif komut in ("F", "R", "L"):
        gereken_yon = "ileri"

    if hizlar is not None and gereken_yon != gonderim_durumu.get("yon", "ileri"):
        tum_hizlari_gonder(sock, hizlar, gereken_yon)
        gonderim_durumu["yon"] = gereken_yon

    degisti = (
        komut != gonderim_durumu["komut"]
        or hedef_robot != gonderim_durumu["hedef"]
    )
    if not degisti and (suan - gonderim_durumu["zaman"] <= 0.2):
        return

    for idx, ip in enumerate(ROBOT_IPS):
        robot_no = idx + 1
        gidecek = komut if (hedef_robot == 0 or hedef_robot == robot_no) else "S"
        try:
            sock.sendto(gidecek.encode(), (ip, UDP_PORT))
        except Exception:
            pass

    gonderim_durumu["komut"] = komut
    gonderim_durumu["hedef"] = hedef_robot
    gonderim_durumu["zaman"] = suan


def vosk_model_hazirla():
    """Türkçe çevrimdışı ses modeli klasörde varsa direkt kullanır, yoksa indirir."""
    global ses_durum_mesaji
    if os.path.isdir(MODEL_KLASOR) and len(os.listdir(MODEL_KLASOR)) > 0:
        return True

    try:
        zip_adi = os.path.join(SCRIPT_DIZINI, "vosk-model-small-tr-0.3.zip")
        with durum_kilidi:
            ses_durum_mesaji = "Turkce ses modeli indiriliyor (35MB)..."
        print("Turkce ses modeli indiriliyor (35MB)...")
        urllib.request.urlretrieve(MODEL_URL, zip_adi)

        with durum_kilidi:
            ses_durum_mesaji = "Ses modeli aciliyor..."
        with zipfile.ZipFile(zip_adi, "r") as zf:
            zf.extractall(SCRIPT_DIZINI)
        os.remove(zip_adi)
        return True
    except Exception as e:
        with durum_kilidi:
            ses_durum_mesaji = f"HATA: Model indirilemedi ({str(e)[:20]})"
        return False


def ses_komutu_coz(kelime):
    """Vosk'tan gelen kelimeyi (kod, etiket) çiftine çevirir."""
    return SES_KOMUT_HARITASI.get(kelime.lower().strip())


def komut_esle(kelime):
    global sesli_komut, son_duyulan_metin
    eslesen = ses_komutu_coz(kelime)
    if eslesen is None:
        return
    kod, etiket = eslesen
    with durum_kilidi:
        sesli_komut = kod
        son_duyulan_metin = etiket


def ses_dinleyici(stop_event):
    """Arka planda mikrofonu dinleyip Türkçe yön/sayı komutlarını çözer."""
    global mikrofon_aktif, ses_durum_mesaji, anlik_ses_seviyesi

    if not vosk_model_hazirla():
        return

    try:
        model = vosk.Model(MODEL_KLASOR)
    except Exception:
        with durum_kilidi:
            ses_durum_mesaji = "HATA: Vosk modeli yuklenemedi!"
        return

    aday_kelimeler = list(SES_KOMUT_HARITASI.keys())
    gramer = json.dumps(aday_kelimeler, ensure_ascii=False)
    p = pyaudio.PyAudio()

    try:
        while not stop_event.is_set():
            with durum_kilidi:
                aktif = mikrofon_aktif
            if not aktif:
                with durum_kilidi:
                    anlik_ses_seviyesi = 0
                    ses_durum_mesaji = "Kapali ('M' ile ac)"
                time.sleep(0.05)
                continue

            stream = None
            try:
                rec = vosk.KaldiRecognizer(model, 16000, gramer)
                stream = p.open(
                    format=pyaudio.paInt16,
                    channels=1,
                    rate=16000,
                    input=True,
                    frames_per_buffer=1024,
                )
                stream.start_stream()
                with durum_kilidi:
                    ses_durum_mesaji = "ACIK - Konusabilirsiniz"
                son_ses_zamani = 0.0
                konusma_aktif = False

                while not stop_event.is_set():
                    with durum_kilidi:
                        if not mikrofon_aktif:
                            break
                    veri = stream.read(1024, exception_on_overflow=False)

                    ornekler = np.frombuffer(veri, dtype=np.int16)
                    rms = int(np.sqrt(np.mean(ornekler.astype(np.float32) ** 2)))
                    with durum_kilidi:
                        anlik_ses_seviyesi = rms

                    suan = time.time()
                    if rms > SES_ESIGI:
                        son_ses_zamani = suan
                        konusma_aktif = True

                    if konusma_aktif and (suan - son_ses_zamani < 0.5):
                        if rec.AcceptWaveform(veri):
                            sonuc = json.loads(rec.Result())
                            metin = sonuc.get("text", "").strip()
                        else:
                            kismi = json.loads(rec.PartialResult())
                            metin = kismi.get("partial", "").strip()

                        if metin:
                            komut_esle(metin.split()[-1])
                    elif konusma_aktif:
                        sonuc = json.loads(rec.FinalResult())
                        metin = sonuc.get("text", "").strip()
                        if metin:
                            komut_esle(metin.split()[-1])
                        rec.Reset()
                        konusma_aktif = False

            except OSError:
                with durum_kilidi:
                    ses_durum_mesaji = "HATA: Mikrofon bulunamadi!"
                    mikrofon_aktif = False
            except Exception as e:
                with durum_kilidi:
                    ses_durum_mesaji = f"Mic Hata: {str(e)[:22]}"
                    mikrofon_aktif = False
            finally:
                if stream is not None:
                    try:
                        stream.stop_stream()
                        stream.close()
                    except Exception:
                        pass
    finally:
        p.terminate()


def ip_ping_at(ip):
    """Tek bir IP'ye hızlı ICMP ping atar; erişilebilir ise True döner."""
    if os.name == "nt":
        komut = ["ping", "-n", "1", "-w", "600", ip]
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    else:
        komut = ["ping", "-c", "1", "-W", "1", ip]
        flags = 0

    try:
        sonuc = subprocess.run(
            komut,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
            timeout=1.5,
        )
        return sonuc.returncode == 0
    except Exception:
        return False


def ping_izleyici(sock, hizlar, stop_event):
    """Robotların ağ bağlantısını izler; yeni bağlanan robota hızlarını yollar."""
    while not stop_event.is_set():
        for idx, ip in enumerate(ROBOT_IPS):
            if stop_event.is_set():
                break
            acik = ip_ping_at(ip)
            with durum_kilidi:
                onceki = robot_online[idx]
                robot_online[idx] = acik
            if acik and not onceki:
                hiz_gonder(sock, idx, hizlar)
        stop_event.wait(2.0)


def parmak_komutu_coz(lm):
    """MediaPipe el noktalarından komut, durum yazısı ve renk üretir."""
    parmaklar = [1 if lm[TIP_IDS[i]].y < lm[PIP_IDS[i]].y else 0 for i in range(1, 5)]
    isaret, orta, yuzuk, serce = parmaklar

    if (isaret, orta, yuzuk, serce) == (1, 0, 0, 0):
        return "F", "ILERI (1 Parmak)", (0, 255, 0)
    if (isaret, orta, yuzuk, serce) == (1, 1, 0, 0):
        return "B", "GERI (2 Parmak)", (0, 255, 255)
    if (isaret, orta, yuzuk, serce) == (1, 1, 1, 0):
        return "R", "SAGA (3 Parmak)", (255, 165, 0)
    if (isaret, orta, yuzuk, serce) == (1, 1, 1, 1):
        return "L", "SOLA (4 Parmak)", (255, 0, 255)
    return "S", "DUR (Yumruk)", (0, 0, 255)


def ekrana_sigdir(img, hedef_w, hedef_h):
    """Kamera görüntüsünü en-boy oranını bozmadan hedef ekrana doldurur."""
    h, w = img.shape[:2]
    if w == hedef_w and h == hedef_h:
        return img
    oran_kaynak = w / float(h)
    oran_hedef = hedef_w / float(hedef_h)
    if abs(oran_kaynak - oran_hedef) < 0.02:
        return cv2.resize(img, (hedef_w, hedef_h))

    if oran_kaynak > oran_hedef:
        yeni_w = int(h * oran_hedef)
        x0 = (w - yeni_w) // 2
        img = img[:, x0:x0 + yeni_w]
    else:
        yeni_h = int(w / oran_hedef)
        y0 = (h - yeni_h) // 2
        img = img[y0:y0 + yeni_h, :]
    return cv2.resize(img, (hedef_w, hedef_h))


def yari_saydam_kutu(img, x1, y1, x2, y2, kenar_rengi=(90, 90, 90), kalinlik=2):
    """Ekrana koyu yarı saydam bilgi kutusu çizer."""
    overlay = img.copy()
    cv2.rectangle(overlay, (x1, y1), (x2, y2), (15, 15, 15), -1)
    cv2.addWeighted(overlay, 0.78, img, 0.22, 0, img)
    cv2.rectangle(img, (x1, y1), (x2, y2), kenar_rengi, kalinlik)


def parmak_ikonu_ciz(img, x, y, parmak_sayisi, aktif_renk, olcek):
    """Ölçeklenebilir 1, 2, 3 veya 4 parmak açık el ikonu çizer."""
    sc = lambda v: max(1, int(round(v * olcek)))
    cv2.rectangle(img, (x, y), (x + sc(42), y + sc(32)), aktif_renk, -1)
    cv2.rectangle(img, (x - sc(10), y + sc(10)), (x - sc(2), y + sc(27)), aktif_renk, -1)

    for i in range(4):
        px = x + sc(2 + i * 10.5)
        if i < parmak_sayisi:
            cv2.rectangle(img, (px, y - sc(29)), (px + sc(7), y), aktif_renk, -1)
        else:
            cv2.rectangle(img, (px, y - sc(8)), (px + sc(7), y), (90, 90, 90), -1)


def sag_ust_rehber_ciz(img, aktif_komut, ekran_w, olcek):
    """Sağ üst köşeye parmak görselleri ve yön rehberini çizer."""
    sx = lambda v: int(round(v * olcek))
    kutu_w = sx(440)
    kutu_h = sx(350)
    x2 = ekran_w - sx(24)
    x1 = x2 - kutu_w
    y1 = sx(24)
    y2 = y1 + kutu_h

    yari_saydam_kutu(img, x1, y1, x2, y2, kalinlik=max(1, sx(2)))

    rehber_ogeleri = [
        (1, "1 PARMAK : ILERI", "F", (0, 255, 0)),
        (2, "2 PARMAK : GERI", "B", (0, 255, 255)),
        (3, "3 PARMAK : SAGA", "R", (255, 165, 0)),
        (4, "4 PARMAK : SOLA", "L", (255, 0, 255)),
    ]

    for idx, (sayi, etiket, kod, vurgu_rengi) in enumerate(rehber_ogeleri):
        satir_y = y1 + sx(60 + idx * 77)
        aktif = aktif_komut == kod
        ikon_renk = vurgu_rengi if aktif else (180, 180, 180)
        yazi_renk = vurgu_rengi if aktif else (230, 230, 230)

        parmak_ikonu_ciz(img, x1 + sx(34), satir_y, sayi, ikon_renk, olcek)
        cv2.putText(
            img,
            etiket,
            (x1 + sx(95), satir_y + sx(22)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.85 * olcek,
            yazi_renk,
            max(1, sx(3 if aktif else 2)),
        )


def alt_robot_paneli_ciz(
    img,
    ekran_w,
    ekran_h,
    olcek,
    hedef_robot,
    kalibrasyon_yonu,
    hizlar,
    online_durum,
    bilgi_mesaji,
):
    """Alt kısma 3 robotun bağlantı durumunu ve ileri/geri PWM kalibrasyon panelini çizer."""
    sc = lambda v: int(round(v * olcek))
    margin = sc(24)
    panel_h = sc(184)
    y2 = ekran_h - margin
    y1 = y2 - panel_h
    x1 = margin
    x2 = ekran_w - margin

    yari_saydam_kutu(img, x1, y1, x2, y2, kalinlik=max(1, sc(2)))

    kart_bosluk = sc(16)
    toplam_ic_w = (x2 - x1) - sc(32) - (2 * kart_bosluk)
    kart_w = toplam_ic_w // 3
    kart_y1 = y1 + sc(14)
    kart_y2 = y1 + sc(130)

    for idx in range(3):
        rid = str(idx + 1)
        kx1 = x1 + sc(16) + idx * (kart_w + kart_bosluk)
        kx2 = kx1 + kart_w
        secili = hedef_robot == 0 or hedef_robot == (idx + 1)
        kenar = (0, 220, 255) if secili else (80, 80, 80)
        cv2.rectangle(img, (kx1, kart_y1), (kx2, kart_y2), (28, 28, 28), -1)
        cv2.rectangle(img, (kx1, kart_y1), (kx2, kart_y2), kenar, max(1, sc(2 if secili else 1)))

        acik = online_durum[idx]
        nokta_renk = (0, 255, 0) if acik else (0, 0, 255)
        durum_yazi = "ONLINE" if acik else "OFFLINE"
        cv2.circle(img, (kx1 + sc(22), kart_y1 + sc(22)), max(4, sc(8)), nokta_renk, -1)

        baslik = f"ROBOT {rid} ({ROBOT_IPS[idx]}) - {durum_yazi}"
        cv2.putText(
            img,
            baslik,
            (kx1 + sc(40), kart_y1 + sc(29)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55 * olcek,
            (235, 235, 235) if secili else (150, 150, 150),
            max(1, sc(2 if secili else 1)),
        )

        with durum_kilidi:
            ia = hizlar[rid]["ileri"]["A"]
            ib = hizlar[rid]["ileri"]["B"]
            ga = hizlar[rid]["geri"]["A"]
            gb = hizlar[rid]["geri"]["B"]

        ileri_aktif = secili and kalibrasyon_yonu == "ileri"
        geri_aktif = secili and kalibrasyon_yonu == "geri"

        ileri_yazi = f"{'> ' if ileri_aktif else '  '}Ileri -> A:{ia:3d}  B:{ib:3d}"
        geri_yazi = f"{'> ' if geri_aktif else '  '}Geri  -> A:{ga:3d}  B:{gb:3d}"

        cv2.putText(
            img,
            ileri_yazi,
            (kx1 + sc(18), kart_y1 + sc(66)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.66 * olcek,
            (120, 255, 160) if ileri_aktif else (165, 165, 165),
            max(1, sc(2 if ileri_aktif else 1)),
        )
        cv2.putText(
            img,
            geri_yazi,
            (kx1 + sc(18), kart_y1 + sc(98)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.66 * olcek,
            (0, 255, 255) if geri_aktif else (165, 165, 165),
            max(1, sc(2 if geri_aktif else 1)),
        )

    mod_etiket = kalibrasyon_yonu.upper()
    alt_metin = (
        f"[0] Hepsi [1/2/3] Sec  |  [G] Mod: {mod_etiket}  |  [U/J] A +-5  [I/K] B +-5"
        "  |  [V] Gonder  [X] Sifirla"
    )
    cv2.putText(
        img,
        alt_metin,
        (x1 + sc(18), y2 - sc(18)),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.55 * olcek,
        (200, 225, 255),
        max(1, sc(2)),
    )
    if bilgi_mesaji:
        cv2.putText(
            img,
            bilgi_mesaji,
            (x2 - sc(410), y2 - sc(18)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.56 * olcek,
            (0, 255, 255),
            max(1, sc(2)),
        )


def sol_ust_paneli_ciz(
    img,
    olcek,
    hedef_robot,
    komut,
    durum_metni,
    renk,
    kaynak,
    rota_durum_metni,
    mik_aktif,
    ses_mesaj,
    ses_seviye,
    son_metin,
):
    """Sol üst köşedeki ana kontrol ve ses bilgi panelini çizer."""
    sc = lambda v: int(round(v * olcek))
    x1, y1 = sc(24), sc(24)
    x2, y2 = sc(840), sc(386)
    yari_saydam_kutu(img, x1, y1, x2, y2, kalinlik=max(1, sc(2)))

    hedef_etiket = "HEPSI (SENKRON)" if hedef_robot == 0 else f"SADECE ROBOT {hedef_robot}"
    cv2.putText(
        img,
        f"Hedef: {hedef_etiket}  |  Port: {UDP_PORT}",
        (x1 + sc(22), y1 + sc(42)),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.74 * olcek,
        (210, 225, 255),
        max(1, sc(2)),
    )
    cv2.putText(
        img,
        f"DURUM: {durum_metni}",
        (x1 + sc(22), y1 + sc(94)),
        cv2.FONT_HERSHEY_SIMPLEX,
        1.02 * olcek,
        renk,
        max(1, sc(3)),
    )
    cv2.putText(
        img,
        f"Komut: '{komut}' ({kaynak})  |  Son Ses: {son_metin}",
        (x1 + sc(22), y1 + sc(142)),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.72 * olcek,
        (235, 235, 235),
        max(1, sc(2)),
    )

    mik_renk = (0, 255, 0) if mik_aktif else (120, 120, 255)
    if "HATA" in ses_mesaj:
        mik_renk = (0, 0, 255)
    cv2.putText(
        img,
        f"Mikrofon: {ses_mesaj}",
        (x1 + sc(22), y1 + sc(188)),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.72 * olcek,
        mik_renk,
        max(1, sc(2)),
    )
    cv2.putText(
        img,
        f"Ses Seviyesi: {ses_seviye} (Esik: {SES_ESIGI})",
        (x1 + sc(22), y1 + sc(232)),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.68 * olcek,
        (180, 255, 180) if ses_seviye > SES_ESIGI else (180, 180, 180),
        max(1, sc(2)),
    )
    cv2.putText(
        img,
        "Ses: ileri/1 | geri/2 | sag/3 | sol/4 | dur/5",
        (x1 + sc(22), y1 + sc(276)),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.65 * olcek,
        (200, 225, 255),
        max(1, sc(2)),
    )
    cv2.putText(
        img,
        f"Rota: {rota_durum_metni}",
        (x1 + sc(22), y1 + sc(316)),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.64 * olcek,
        (255, 220, 140),
        max(1, sc(2)),
    )
    cv2.putText(
        img,
        "[WASD] Sur  [SPACE] Acil Dur  [M] Mic  [R] Kayit  [P] Oynat  [Q] Cik",
        (x1 + sc(22), y1 + sc(350)),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.55 * olcek,
        (170, 170, 170),
        max(1, sc(2)),
    )


def hiz_ayarla(hizlar, hedef_robot, yon, kanal, delta, sock, canli_yon=None):
    """Seçili robot(lar)ın ileri/geri A veya B hızını değiştirir, kaydeder ve gerekiyorsa yollar."""
    hedefler = ["1", "2", "3"] if hedef_robot == 0 else [str(hedef_robot)]
    with durum_kilidi:
        for rid in hedefler:
            hizlar[rid][yon][kanal] = hiz_sinirla(hizlar[rid][yon][kanal] + delta)
    if canli_yon is None or canli_yon == yon:
        for rid in hedefler:
            hiz_gonder(sock, int(rid) - 1, hizlar, yon)
    hizlari_kaydet(hizlar)


def hizlari_sifirla(hizlar, hedef_robot, yon, sock, canli_yon=None):
    """Seçili robot(lar)ın belirtilen yön hızlarını .ino varsayılanlarına döndürür."""
    hedefler = ["1", "2", "3"] if hedef_robot == 0 else [str(hedef_robot)]
    with durum_kilidi:
        for rid in hedefler:
            hizlar[rid][yon] = copy.deepcopy(VARSAYILAN_HIZLAR[rid][yon])
    if canli_yon is None or canli_yon == yon:
        for rid in hedefler:
            hiz_gonder(sock, int(rid) - 1, hizlar, yon)
    hizlari_kaydet(hizlar)


def main():
    global mikrofon_aktif, sesli_komut, son_duyulan_metin

    ekran_w, ekran_h = ekran_cozunurlugu_al()
    olcek = min(ekran_w / 1920.0, ekran_h / 1080.0)

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    hizlar = hizlari_yukle()
    tum_hizlari_gonder(sock, hizlar)

    mp_hands = mp.solutions.hands
    hands = mp_hands.Hands(
        static_image_mode=False,
        max_num_hands=1,
        min_detection_confidence=0.7,
        min_tracking_confidence=0.6,
    )
    mp_draw = mp.solutions.drawing_utils

    cap = cv2.VideoCapture(0)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)

    stop_event = threading.Event()
    threading.Thread(target=ses_dinleyici, args=(stop_event,), daemon=True).start()
    threading.Thread(target=ping_izleyici, args=(sock, hizlar, stop_event), daemon=True).start()

    pencere_adi = "3x ESP32 Senkron Kontrol"
    cv2.namedWindow(pencere_adi, cv2.WND_PROP_FULLSCREEN)
    cv2.setWindowProperty(pencere_adi, cv2.WND_PROP_FULLSCREEN, cv2.WINDOW_FULLSCREEN)

    hedef_robot = 0  # 0: Hepsi, 1/2/3: Tekil robot
    kalibrasyon_yonu = "ileri"  # 'ileri' veya 'geri'
    gonderim_durumu = {"komut": "", "hedef": -1, "zaman": 0.0, "yon": "ileri"}

    klavye_komut = None
    klavye_etiket = ""
    klavye_son_zaman = 0.0

    bilgi_mesaji = ""
    bilgi_bitis = 0.0

    # Rota kayıt ve tekrar oynatma durumu
    kayitli_rota = rotayi_yukle()
    rota_kayit_aktif = False
    kayit_adimlari = []
    kayit_aktif_komut = "S"
    kayit_baslangic = 0.0

    rota_oynat_aktif = False
    oynat_indeks = 0
    oynat_adim_bitis = 0.0

    try:
        while True:
            success, img = cap.read()
            if not success or img is None:
                time.sleep(0.02)
                continue

            suan = time.time()
            img = cv2.flip(img, 1)
            img_rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
            img_rgb.flags.writeable = False

            el_algilandi = False
            el_komut = "S"
            el_metin = "DUR (El Yok)"
            el_renk = (0, 0, 255)

            try:
                results = hands.process(img_rgb)
                if results.multi_hand_landmarks:
                    el_algilandi = True
                    for hand_landmarks in results.multi_hand_landmarks:
                        mp_draw.draw_landmarks(img, hand_landmarks, mp_hands.HAND_CONNECTIONS)
                        el_komut, el_metin, el_renk = parmak_komutu_coz(hand_landmarks.landmark)
                        if el_komut == "S":
                            with durum_kilidi:
                                sesli_komut = "S"
            except Exception:
                pass

            # Aktif komut önceliği: Klavye (WASD) -> Rota Oynatma -> El -> Ses -> Dur
            komut = "S"
            durum_metni = "DUR (Beklemede)"
            renk = (0, 0, 255)
            kaynak = "Yok"

            if klavye_komut is not None and (suan - klavye_son_zaman) < KLAVYE_KOMUT_SURESI:
                komut = klavye_komut
                etiket, renk = KOMUT_GORUNUM[komut]
                durum_metni = f"KLAVYE: {etiket} [{klavye_etiket}]"
                kaynak = "Klavye"
            elif rota_oynat_aktif and kayitli_rota:
                if suan >= oynat_adim_bitis:
                    oynat_indeks += 1
                    if oynat_indeks >= len(kayitli_rota):
                        rota_oynat_aktif = False
                        bilgi_mesaji = "Rota tamamlandi"
                        bilgi_bitis = suan + 2.5
                    else:
                        oynat_adim_bitis = suan + kayitli_rota[oynat_indeks][1]

                if rota_oynat_aktif:
                    komut = kayitli_rota[oynat_indeks][0]
                    etiket, renk = KOMUT_GORUNUM[komut]
                    durum_metni = f"ROTA ({oynat_indeks + 1}/{len(kayitli_rota)}): {etiket}"
                    kaynak = "Rota"
            elif el_algilandi:
                komut = el_komut
                durum_metni = el_metin
                renk = el_renk
                kaynak = "El"
            else:
                with durum_kilidi:
                    mic_acik = mikrofon_aktif
                    ses_kodu = sesli_komut
                if mic_acik and ses_kodu != "S":
                    komut = ses_kodu
                    etiket, renk = KOMUT_GORUNUM[komut]
                    durum_metni = f"SESLI: {etiket}"
                    kaynak = "Ses"
                else:
                    durum_metni = "DUR (El Yok)"

            # Rota kaydı açıksa komut değişimlerini kaydet
            if rota_kayit_aktif and komut != kayit_aktif_komut:
                sure = suan - kayit_baslangic
                if sure >= 0.05:
                    kayit_adimlari.append([kayit_aktif_komut, round(sure, 3)])
                kayit_aktif_komut = komut
                kayit_baslangic = suan

            komut_gonder(sock, komut, hedef_robot, gonderim_durumu, hizlar)

            # Görüntüyü monitöre sığdır ve arayüzü çiz
            img = ekrana_sigdir(img, ekran_w, ekran_h)

            with durum_kilidi:
                mik_acik = mikrofon_aktif
                ses_mesaj = ses_durum_mesaji
                ses_seviye = anlik_ses_seviyesi
                son_metin = son_duyulan_metin
                online_kopya = list(robot_online)

            if rota_kayit_aktif:
                rota_durum_metni = f"KAYITTA ({len(kayit_adimlari)} adim)"
            elif rota_oynat_aktif:
                rota_durum_metni = f"OYNATILIYOR ({oynat_indeks + 1}/{len(kayitli_rota)})"
            elif kayitli_rota:
                toplam_sure = sum(adim[1] for adim in kayitli_rota)
                rota_durum_metni = f"Hazir ({len(kayitli_rota)} adim, {toplam_sure:.1f}s)"
            else:
                rota_durum_metni = "Bos ([R] ile kaydet)"

            aktif_bilgi = bilgi_mesaji if suan < bilgi_bitis else ""

            sol_ust_paneli_ciz(
                img,
                olcek,
                hedef_robot,
                komut,
                durum_metni,
                renk,
                kaynak,
                rota_durum_metni,
                mik_acik,
                ses_mesaj,
                ses_seviye,
                son_metin,
            )
            sag_ust_rehber_ciz(img, komut, ekran_w, olcek)
            alt_robot_paneli_ciz(
                img,
                ekran_w,
                ekran_h,
                olcek,
                hedef_robot,
                kalibrasyon_yonu,
                hizlar,
                online_kopya,
                aktif_bilgi,
            )

            cv2.imshow(pencere_adi, img)

            tus = cv2.waitKey(1) & 0xFF
            if tus in (ord("q"), ord("Q"), 27):  # Q veya ESC
                break
            elif tus == 32:  # SPACE -> Acil durdur
                klavye_komut = None
                rota_oynat_aktif = False
                with durum_kilidi:
                    sesli_komut = "S"
                komut_gonder(sock, "S", 0, {"komut": "", "hedef": -1, "zaman": 0.0})
                bilgi_mesaji = "ACIL DURDURMA!"
                bilgi_bitis = suan + 1.5
            elif tus in KLAVYE_YON_TUSLARI:
                klavye_komut, klavye_etiket = KLAVYE_YON_TUSLARI[tus]
                klavye_son_zaman = suan
                rota_oynat_aktif = False
            elif tus in (ord("m"), ord("M")):
                with durum_kilidi:
                    mikrofon_aktif = not mikrofon_aktif
                    if not mikrofon_aktif:
                        sesli_komut = "S"
                        son_duyulan_metin = "-"
            elif tus in (ord("0"), ord("1"), ord("2"), ord("3")):
                hedef_robot = int(chr(tus))
                bilgi_mesaji = "Hedef: Hepsi" if hedef_robot == 0 else f"Hedef: Robot {hedef_robot}"
                bilgi_bitis = suan + 2.0
            elif tus in (ord("g"), ord("G")):
                kalibrasyon_yonu = "geri" if kalibrasyon_yonu == "ileri" else "ileri"
                bilgi_mesaji = f"Hiz Modu: {kalibrasyon_yonu.upper()}"
                bilgi_bitis = suan + 2.0
            elif tus in (ord("u"), ord("U")):
                canli = None if komut == "S" else gonderim_durumu["yon"]
                hiz_ayarla(hizlar, hedef_robot, kalibrasyon_yonu, "A", HIZ_ADIMI, sock, canli)
                bilgi_mesaji = f"{kalibrasyon_yonu.upper()} Sol(A) +5"
                bilgi_bitis = suan + 1.5
            elif tus in (ord("j"), ord("J")):
                canli = None if komut == "S" else gonderim_durumu["yon"]
                hiz_ayarla(hizlar, hedef_robot, kalibrasyon_yonu, "A", -HIZ_ADIMI, sock, canli)
                bilgi_mesaji = f"{kalibrasyon_yonu.upper()} Sol(A) -5"
                bilgi_bitis = suan + 1.5
            elif tus in (ord("i"), ord("I")):
                canli = None if komut == "S" else gonderim_durumu["yon"]
                hiz_ayarla(hizlar, hedef_robot, kalibrasyon_yonu, "B", HIZ_ADIMI, sock, canli)
                bilgi_mesaji = f"{kalibrasyon_yonu.upper()} Sag(B) +5"
                bilgi_bitis = suan + 1.5
            elif tus in (ord("k"), ord("K")):
                canli = None if komut == "S" else gonderim_durumu["yon"]
                hiz_ayarla(hizlar, hedef_robot, kalibrasyon_yonu, "B", -HIZ_ADIMI, sock, canli)
                bilgi_mesaji = f"{kalibrasyon_yonu.upper()} Sag(B) -5"
                bilgi_bitis = suan + 1.5
            elif tus in (ord("v"), ord("V")):
                tum_hizlari_gonder(sock, hizlar, kalibrasyon_yonu)
                bilgi_mesaji = f"{kalibrasyon_yonu.upper()} hizlari yollandi"
                bilgi_bitis = suan + 2.0
            elif tus in (ord("x"), ord("X")):
                canli = None if komut == "S" else gonderim_durumu["yon"]
                hizlari_sifirla(hizlar, hedef_robot, kalibrasyon_yonu, sock, canli)
                bilgi_mesaji = f"{kalibrasyon_yonu.upper()} varsayilana dondu"
                bilgi_bitis = suan + 2.0
            elif tus in (ord("r"), ord("R")):
                if not rota_kayit_aktif:
                    rota_oynat_aktif = False
                    rota_kayit_aktif = True
                    kayit_adimlari = []
                    kayit_aktif_komut = komut
                    kayit_baslangic = suan
                    bilgi_mesaji = "Rota kaydi basladi"
                    bilgi_bitis = suan + 2.0
                else:
                    sure = suan - kayit_baslangic
                    if sure >= 0.05:
                        kayit_adimlari.append([kayit_aktif_komut, round(sure, 3)])
                    rota_kayit_aktif = False
                    if kayit_adimlari:
                        kayitli_rota = kayit_adimlari
                        rotayi_kaydet(kayitli_rota)
                        bilgi_mesaji = f"Rota kaydedildi ({len(kayitli_rota)} adim)"
                    else:
                        bilgi_mesaji = "Bos rota kaydedilmedi"
                    bilgi_bitis = suan + 2.5
            elif tus in (ord("p"), ord("P")):
                if rota_oynat_aktif:
                    rota_oynat_aktif = False
                    bilgi_mesaji = "Rota durduruldu"
                    bilgi_bitis = suan + 2.0
                elif kayitli_rota and not rota_kayit_aktif:
                    rota_oynat_aktif = True
                    oynat_indeks = 0
                    oynat_adim_bitis = suan + kayitli_rota[0][1]
                    bilgi_mesaji = "Rota oynatiliyor..."
                    bilgi_bitis = suan + 2.0
                else:
                    bilgi_mesaji = "Oynatilacak rota yok"
                    bilgi_bitis = suan + 2.0
    finally:
        stop_event.set()
        komut_gonder(sock, "S", 0, {"komut": "", "hedef": -1, "zaman": 0.0})
        sock.close()
        cap.release()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
