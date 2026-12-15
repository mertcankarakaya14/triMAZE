# triMAZE — Üç Robot, Tek Vizyon

Kocaeli Üniversitesi (FOİMYO) Öğrenci Projesi kapsamında geliştirilen; **görüntü işleme (MediaPipe)** ve **çevrimdışı Türkçe sesli komut (Vosk)** destekli, **3 adet ESP32-S3** mobil robotun **Wi-Fi (UDP)** üzerinden senkron kontrol sistemi.

🔗 **Canlı Proje Kartı & Demo:** https://mertcankarakaya14.github.io/triMAZE/

## Özellikler
- **El Hareketi ile Kontrol:** `OpenCV + MediaPipe Hands` ile `1` (İleri), `2` (Geri), `3` (Sağa), `4` (Sola) ve `Yumruk` (Dur).
- **Çevrimdışı Türkçe Sesli Komut:** `Vosk (vosk-model-small-tr-0.3)` ile gramer kısıtlı tanıma (`ileri / bir`, `geri / iki`, `sağ / üç`, `sol / dört`, `dur / beş`).
- **İleri / Geri Ayrı Canlı PWM Kalibrasyonu:** 3 robotun motor farklarını ve ileri-geri yön sapmalarını UDP (`VA...` / `VB...`) üzerinden canlı eşitleme ve `hiz_ayarlari.json` ile saklama.
- **Tekil veya Senkron Hedef Seçimi:** `0` ile 3 robotu senkron, `1/2/3` ile tekil kontrol; `WASD` klavye yedeği, `SPACE` acil durdurma ve rota kayıt/oynatma (`son_rota.json`).
- **Güvenlik Kilidi:** ESP32 tarafında `600 ms` veri kesilme zaman aşımı (failsafe).

## Donanım (Robot Başına)
- **Kontrolcü:** ESP32-S3
- **Motor Sürücü:** TB6612FNG + 2× DC redüktörlü motor
- **Güç:** 2× 18650 Li-ion pil + BMS koruma devresi + LM2596 voltaj düşürücü

## Kurulum & Çalıştırma
```bash
pip install -r requirements.txt
python triMaze.py
```
> İlk çalıştırmada `vosk-model-small-tr-0.3` Türkçe ses modeli klasörde yoksa otomatik indirilir.

`triMAZE/triMAZE.ino` dosyasındaki `WIFI_ADINIZ`, `WIFI_SIFRENIZ` ve `ROBOT_ID` (`1`, `2` veya `3`) alanlarını kendi ağınıza ve robotunuza göre düzenleyip ESP32-S3'lere yükleyin.

## Takım Üyeleri
- Mert Can Karakaya
- Arınç Yalçın
- Zehra Naz Taşkın
- Ebrar Tekin
