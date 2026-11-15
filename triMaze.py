import cv2
import mediapipe as mp
import socket
import time

# --- 3 ROBOTUN IP LİSTESİ VE PORT ---
ROBOT_IPS = [
    "10.69.10.82",  # 1. Robot
    "10.69.10.147",  # 2. Robot
    "10.69.10.113"   # 3. Robot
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

cap = cv2.VideoCapture(0)

TIP_IDS = [4, 8, 12, 16, 20]
PIP_IDS = [2, 6, 10, 14, 18]

son_komut = ""
son_gonderim = 0

def coklu_komut_gonder(komut):
    global son_komut, son_gonderim
    suan = time.time()
    
    # Komut değiştiğinde veya her 0.2 saniyede bir paketi 3 robota da tazele
    if komut != son_komut or (suan - son_gonderim > 0.2):
        veri = komut.encode()
        for ip in ROBOT_IPS:
            try:
                sock.sendto(veri, (ip, UDP_PORT))
            except Exception as e:
                pass  # Bağlantı kopan robot olursa döngü donmasın
        son_komut = komut
        son_gonderim = suan

print("3 Robot Senkron Takip Sistemi Baslatildi...")

while True:
    success, img = cap.read()
    if not success or img is None:
        time.sleep(0.05)
        continue

    img = cv2.flip(img, 1)
    img_rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    
    komut = 'S'
    durum_metni = "DUR (El Yok)"
    renk = (0, 0, 255)

    try:
        results = hands.process(img_rgb)
        if results.multi_hand_landmarks:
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
                    durum_metni = "DUR (Yumruk)"
                    renk = (0, 0, 255)

    except Exception:
        pass

    coklu_komut_gonder(komut)

    # UI Paneli
    cv2.rectangle(img, (20, 20), (380, 105), (0, 0, 0), -1)
    cv2.putText(img, f"Hedef: 3 Robot (Port: {UDP_PORT})", (30, 45), 
                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (180, 180, 180), 1)
    cv2.putText(img, f"DURUM: {durum_metni}", (30, 75), 
                cv2.FONT_HERSHEY_SIMPLEX, 0.65, renk, 2)
    cv2.putText(img, f"Komut: '{komut}'", (30, 98), 
                cv2.FONT_HERSHEY_SIMPLEX, 0.55, (220, 220, 220), 1)

    cv2.imshow("3x ESP32 Senkron Kontrol", img)
    if cv2.waitKey(1) & 0xFF == ord('q'):
        break

coklu_komut_gonder('S')
sock.close()
cap.release()
cv2.destroyAllWindows()
