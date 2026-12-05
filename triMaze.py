import cv2
import mediapipe as mp
import socket
import time
import threading
import json
import os
import urllib.request
import zipfile
import numpy as np
import pyaudio
import vosk

# Vosk'un gereksiz terminal loglarını kapat
vosk.SetLogLevel(-1)

# --- 2K EKRAN AYARLARI ---
EKRAN_GENISLIK = 2560
EKRAN_YUKSEKLIK = 1440

# --- ÇEVRİMDIŞI TÜRKÇE SES MODELİ (SABİT DOSYA YOLU) ---
SCRIPT_DIZINI = os.path.dirname(os.path.abspath(__file__))
MODEL_KLASOR = os.path.join(SCRIPT_DIZINI, "vosk-model-small-tr-0.3")
MODEL_URL = "https://alphacephei.com/vosk/models/vosk-model-small-tr-0.3.zip"

# Mikrofon ses algılama eşiği (Gürültüde tetiklenirse artır, zor algılarsa düşür)
SES_ESIGI = 350

# --- 3 ROBOTUN IP LİSTESİ VE PORT ---
ROBOT_IPS = [
    "10.216.163.82",   # 1. Robot
    "10.216.163.147",  # 2. Robot
    "10.216.163.113"   # 3. Robot
]
UDP_PORT = 4210

# UDP Soketi
sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

# MediaPipe El Takibi
mp_hands = mp.solutions.hands
hands = mp_hands.Hands(
    static_image_mode=False,
    max_num_hands=1,
    min_detection_confidence=0.7,
    min_tracking_confidence=0.6
)
mp_draw = mp.solutions.drawing_utils

# Kamerayı hızlı işlem için 720p alıp ekranda 2K'ya ölçekleyeceğiz
cap = cv2.VideoCapture(0)
cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)

TIP_IDS = [4, 8, 12, 16, 20]
PIP_IDS = [2, 6, 10, 14, 18]

son_komut = ""
son_gonderim = 0

# Sesli komut durum değişkenleri
mikrofon_aktif = False
sesli_komut = 'S'
son_duyulan_metin = "-"
ses_durum_mesaji = "Kapali ('M' ile ac)"
anlik_ses_seviyesi = 0


def vosk_model_hazirla():
    """Türkçe çevrimdışı ses modeli klasörde varsa direkt kullanır, yoksa indirir."""
    global ses_durum_mesaji
    if os.path.isdir(MODEL_KLASOR) and len(os.listdir(MODEL_KLASOR)) > 0:
        return True

    try:
        zip_adi = os.path.join(SCRIPT_DIZINI, "vosk-model-small-tr-0.3.zip")
        ses_durum_mesaji = "Turkce ses modeli indiriliyor (35MB)..."
        print(ses_durum_mesaji)
        urllib.request.urlretrieve(MODEL_URL, zip_adi)

        ses_durum_mesaji = "Ses modeli aciliyor..."
        with zipfile.ZipFile(zip_adi, 'r') as zf:
            zf.extractall(SCRIPT_DIZINI)
        os.remove(zip_adi)
        return True
    except Exception as e:
        ses_durum_mesaji = f"HATA: Model indirilemedi ({str(e)[:20]})"
        return False


def komut_esle(kelime):
    global sesli_komut, son_duyulan_metin
    if kelime == "bir":
        sesli_komut = 'F'
        son_duyulan_metin = "1 (bir)"
    elif kelime == "iki":
        sesli_komut = 'B'
        son_duyulan_metin = "2 (iki)"
    elif kelime == "üç":
        sesli_komut = 'R'
        son_duyulan_metin = "3 (uc)"
    elif kelime == "dört":
        sesli_komut = 'L'
        son_duyulan_metin = "4 (dort)"
    elif kelime == "beş":
        sesli_komut = 'S'
        son_duyulan_metin = "5 (bes)"


def ses_dinleyici():
    global sesli_komut, son_duyulan_metin, mikrofon_aktif, ses_durum_mesaji, anlik_ses_seviyesi

    if not vosk_model_hazirla():
        return

    try:
        model = vosk.Model(MODEL_KLASOR)
    except Exception:
        ses_durum_mesaji = "HATA: Vosk modeli yuklenemedi!"
        return

    aday_kelimeler = ["bir", "iki", "üç", "dört", "beş"]
    gramer = json.dumps(aday_kelimeler, ensure_ascii=False)

    p = pyaudio.PyAudio()

    while True:
        if not mikrofon_aktif:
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
                frames_per_buffer=1024
            )
            stream.start_stream()
            ses_durum_mesaji = "ACIK - Konusabilirsiniz"
            son_ses_zamani = 0
            konusma_aktif = False

            while mikrofon_aktif:
                veri = stream.read(1024, exception_on_overflow=False)

                # Mikrofondan gelen canlı ses şiddetini ölç (RMS)
                ornekler = np.frombuffer(veri, dtype=np.int16)
                rms = int(np.sqrt(np.mean(ornekler.astype(np.float32) ** 2)))
                anlik_ses_seviyesi = rms

                suan = time.time()
                if rms > SES_ESIGI:
                    son_ses_zamani = suan
                    konusma_aktif = True

                # Ses algılandıysa ve bitişinin üzerinden 0.5 sn geçmediyse işle
                if konusma_aktif and (suan - son_ses_zamani < 0.5):
                    if rec.AcceptWaveform(veri):
                        sonuc = json.loads(rec.Result())
                        metin = sonuc.get("text", "").strip()
                    else:
                        kismi = json.loads(rec.PartialResult())
                        metin = kismi.get("partial", "").strip()

                    if metin:
                        son_kelime = metin.split()[-1]
                        komut_esle(son_kelime)
                elif konusma_aktif:
                    # Konuşma bittiğinde son kalan sesi çöz ve tamponu temizle
                    sonuc = json.loads(rec.FinalResult())
                    metin = sonuc.get("text", "").strip()
                    if metin:
                        komut_esle(metin.split()[-1])
                    rec.Reset()
                    konusma_aktif = False

        except OSError:
            ses_durum_mesaji = "HATA: Mikrofon bulunamadi!"
            mikrofon_aktif = False
        except Exception as e:
            ses_durum_mesaji = f"Mic Hata: {str(e)[:22]}"
            mikrofon_aktif = False
        finally:
            if stream is not None:
                try:
                    stream.stop_stream()
                    stream.close()
                except Exception:
                    pass


def coklu_komut_gonder(komut):
    global son_komut, son_gonderim
    suan = time.time()

    # Komut değiştiğinde veya her 0.2 saniyede bir paketi 3 robota da tazele
    if komut != son_komut or (suan - son_gonderim > 0.2):
        veri = komut.encode()
        for ip in ROBOT_IPS:
            try:
                sock.sendto(veri, (ip, UDP_PORT))
            except Exception:
                pass
        son_komut = komut
        son_gonderim = suan


def parmak_ikonu_ciz(img, x, y, parmak_sayisi, aktif_renk):
    """2K ekran için büyütülmüş 1, 2, 3 veya 4 parmak açık el ikonu çizer."""
    cv2.rectangle(img, (x, y), (x + 52, y + 40), aktif_renk, -1)
    cv2.rectangle(img, (x - 12, y + 12), (x - 2, y + 34), aktif_renk, -1)

    for i in range(4):
        px = x + 3 + (i * 13)
        if i < parmak_sayisi:
            cv2.rectangle(img, (px, y - 36), (px + 9, y), aktif_renk, -1)
        else:
            cv2.rectangle(img, (px, y - 10), (px + 9, y), (90, 90, 90), -1)


def sag_ust_rehber_ciz(img, aktif_komut):
    """2K ekranın sağ üst köşesine büyük parmak görselleri ve yönleri çizer."""
    kutu_w = 560
    kutu_h = 460
    x1 = EKRAN_GENISLIK - kutu_w - 30
    y1 = 30
    x2 = EKRAN_GENISLIK - 30
    y2 = y1 + kutu_h

    overlay = img.copy()
    cv2.rectangle(overlay, (x1, y1), (x2, y2), (15, 15, 15), -1)
    cv2.addWeighted(overlay, 0.78, img, 0.22, 0, img)
    cv2.rectangle(img, (x1, y1), (x2, y2), (90, 90, 90), 2)

    rehber_ogeleri = [
        (1, "1 PARMAK : ILERI", 'F', (0, 255, 0)),
        (2, "2 PARMAK : GERI",  'B', (0, 255, 255)),
        (3, "3 PARMAK : SAGA",  'R', (255, 165, 0)),
        (4, "4 PARMAK : SOLA",  'L', (255, 0, 255)),
    ]

    for idx, (sayi, etiket, kod, vurgu_rengi) in enumerate(rehber_ogeleri):
        satir_y = y1 + 78 + (idx * 102)
        aktif = (aktif_komut == kod)
        ikon_renk = vurgu_rengi if aktif else (180, 180, 180)
        yazi_renk = vurgu_rengi if aktif else (230, 230, 230)

        parmak_ikonu_ciz(img, x1 + 42, satir_y, sayi, ikon_renk)
        cv2.putText(img, etiket, (x1 + 118, satir_y + 28),
                    cv2.FONT_HERSHEY_SIMPLEX, 1.12, yazi_renk, 3 if aktif else 2)


# Arka planda çevrimdışı ses dinleyiciyi başlat
threading.Thread(target=ses_dinleyici, daemon=True).start()

# Tam ekran pencere ayarı
pencere_adi = "3x ESP32 Senkron Kontrol"
cv2.namedWindow(pencere_adi, cv2.WND_PROP_FULLSCREEN)
cv2.setWindowProperty(pencere_adi, cv2.WND_PROP_FULLSCREEN, cv2.WINDOW_FULLSCREEN)

while True:
    success, img = cap.read()
    if not success or img is None:
        time.sleep(0.02)
        continue

    img = cv2.flip(img, 1)
    img_rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    img_rgb.flags.writeable = False

    komut = 'S'
    durum_metni = "DUR (El Yok)"
    renk = (0, 0, 255)
    el_algilandi = False

    try:
        results = hands.process(img_rgb)
        if results.multi_hand_landmarks:
            el_algilandi = True
            for hand_landmarks in results.multi_hand_landmarks:
                mp_draw.draw_landmarks(img, hand_landmarks, mp_hands.HAND_CONNECTIONS)
                lm = hand_landmarks.landmark

                parmaklar = []
                for i in range(1, 5):
                    parmaklar.append(1 if lm[TIP_IDS[i]].y < lm[PIP_IDS[i]].y else 0)

                isaret, orta, yuzuk, serce = parmaklar

                # 1 Parmak -> İLERİ
                if isaret == 1 and orta == 0 and yuzuk == 0 and serce == 0:
                    komut = 'F'
                    durum_metni = "ILERI (1 Parmak)"
                    renk = (0, 255, 0)
                # 2 Parmak -> GERİ
                elif isaret == 1 and orta == 1 and yuzuk == 0 and serce == 0:
                    komut = 'B'
                    durum_metni = "GERI (2 Parmak)"
                    renk = (0, 255, 255)
                # 3 Parmak -> SAĞA
                elif isaret == 1 and orta == 1 and yuzuk == 1 and serce == 0:
                    komut = 'R'
                    durum_metni = "SAGA (3 Parmak)"
                    renk = (255, 165, 0)
                # 4 Parmak -> SOLA
                elif isaret == 1 and orta == 1 and yuzuk == 1 and serce == 1:
                    komut = 'L'
                    durum_metni = "SOLA (4 Parmak)"
                    renk = (255, 0, 255)
                # Yumruk / Boşta -> DUR
                else:
                    komut = 'S'
                    sesli_komut = 'S'
                    durum_metni = "DUR (Yumruk)"
                    renk = (0, 0, 255)

    except Exception:
        pass

    # Kamerada el yoksa ve mikrofon açıksa aktif sesli komutu uygula
    if not el_algilandi and mikrofon_aktif and sesli_komut != 'S':
        komut = sesli_komut
        ses_etiketleri = {
            'F': ("SESLI: ILERI (1)", (0, 255, 0)),
            'B': ("SESLI: GERI (2)",  (0, 255, 255)),
            'R': ("SESLI: SAGA (3)",  (255, 165, 0)),
            'L': ("SESLI: SOLA (4)",  (255, 0, 255)),
        }
        durum_metni, renk = ses_etiketleri.get(komut, ("DUR", (0, 0, 255)))

    coklu_komut_gonder(komut)

    # Görüntüyü 2K tam ekrana ölçekle ve arayüzü çiz
    img = cv2.resize(img, (EKRAN_GENISLIK, EKRAN_YUKSEKLIK))

    # Sol Üst UI Paneli (2K için büyütülmüş ve yarı saydam)
    overlay_sol = img.copy()
    cv2.rectangle(overlay_sol, (30, 30), (1090, 475), (15, 15, 15), -1)
    cv2.addWeighted(overlay_sol, 0.78, img, 0.22, 0, img)
    cv2.rectangle(img, (30, 30), (1090, 475), (90, 90, 90), 2)

    cv2.putText(img, f"Hedef: 3 Robot (Port: {UDP_PORT})", (55, 80),
                cv2.FONT_HERSHEY_SIMPLEX, 1.0, (200, 200, 200), 2)
    cv2.putText(img, f"DURUM: {durum_metni}", (55, 145),
                cv2.FONT_HERSHEY_SIMPLEX, 1.35, renk, 3)
    cv2.putText(img, f"Komut: '{komut}'  |  Son Ses: {son_duyulan_metin}", (55, 205),
                cv2.FONT_HERSHEY_SIMPLEX, 1.0, (235, 235, 235), 2)

    mik_renk = (0, 255, 0) if mikrofon_aktif else (120, 120, 255)
    if "HATA" in ses_durum_mesaji:
        mik_renk = (0, 0, 255)

    cv2.putText(img, f"Mikrofon: {ses_durum_mesaji}", (55, 265),
                cv2.FONT_HERSHEY_SIMPLEX, 1.0, mik_renk, 2)
    cv2.putText(img, f"Ses Seviyesi: {anlik_ses_seviyesi} (Esik: {SES_ESIGI})", (55, 322),
                cv2.FONT_HERSHEY_SIMPLEX, 0.92, (180, 255, 180) if anlik_ses_seviyesi > SES_ESIGI else (180, 180, 180), 2)
    cv2.putText(img, "Ses: 1:Ileri | 2:Geri | 3:Sag | 4:Sol | 5:Dur", (55, 385),
                cv2.FONT_HERSHEY_SIMPLEX, 0.88, (200, 225, 255), 2)
    cv2.putText(img, "Kisayollar: [M] Mikrofon Ac/Kapat  |  [Q] Cikis", (55, 445),
                cv2.FONT_HERSHEY_SIMPLEX, 0.82, (170, 170, 170), 2)

    # Sağ Üst Parmak Rehber Paneli
    sag_ust_rehber_ciz(img, komut)

    cv2.imshow(pencere_adi, img)

    tus = cv2.waitKey(1) & 0xFF
    if tus == ord('q'):
        break
    elif tus == ord('m') or tus == ord('M'):
        mikrofon_aktif = not mikrofon_aktif
        if not mikrofon_aktif:
            sesli_komut = 'S'
            son_duyulan_metin = "-"

coklu_komut_gonder('S')
sock.close()
cap.release()
cv2.destroyAllWindows()
