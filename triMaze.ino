/*
 * ESP32-S3 + TB6612FNG Senkron UDP Motor Sürücü Kodu
 * Çoklu Robot Pin Yapılandırması
 * PWMA ve PWMB -> Donanımsal 3.3V bağlı
 */

#include <WiFi.h>
#include <WiFiUdp.h>

// ==========================================
// HANGİ ROBOTA YÜKLÜYORSAN BURAYI DEĞİŞTİR:
// 1, 2 veya 3 yaz
// ==========================================
#define ROBOT_ID 3

// --- HER ROBOTUN KENDİNE ÖZEL PİN BAĞLANTILARI ---
#if ROBOT_ID == 1
  #define PIN_AIN1 5
  #define PIN_AIN2 4
  #define PIN_BIN1 15
  #define PIN_BIN2 7
  #define PIN_STBY 6

#elif ROBOT_ID == 2
  #define PIN_AIN1 5
  #define PIN_AIN2 4
  #define PIN_BIN1 7
  #define PIN_BIN2 15
  #define PIN_STBY 6

#elif ROBOT_ID == 3
  #define PIN_AIN1 4
  #define PIN_AIN2 5
  #define PIN_BIN1 7
  #define PIN_BIN2 15
  #define PIN_STBY 6

#else
  #error "Gecersiz ROBOT_ID! Lutfen 1, 2 veya 3 secin."
#endif

// --- WI-FI AĞ BİLGİLERİ ---
const char* ssid = "Mertcan";
const char* password = "MertcanK14";

const unsigned int UDP_PORT = 4210;
WiFiUDP udp;
char packetBuffer[32];

unsigned long sonPaketZamani = 0;
const unsigned long TIMEOUT_SURESI = 600; // 600 ms veri gelmezse güvenlik kilidi

// 1. İLERİ: Her iki motor da tekerleri ileri sürecek
void ileriGit() {
  digitalWrite(PIN_STBY, HIGH);
  // Eğer motorlardan biri geri dönüyorsa o kanalın HIGH/LOW yerini değiştir
  digitalWrite(PIN_AIN1, LOW);
  digitalWrite(PIN_AIN2, HIGH);
  digitalWrite(PIN_BIN1, HIGH);
  digitalWrite(PIN_BIN2, LOW);
}

// 2. GERİ: İleri fonksiyonunun tam tersi
void geriGit() {
  digitalWrite(PIN_STBY, HIGH);
  digitalWrite(PIN_AIN1, HIGH);
  digitalWrite(PIN_AIN2, LOW);
  digitalWrite(PIN_BIN1, LOW);
  digitalWrite(PIN_BIN2, HIGH);
}

// 3. SAĞA DÖN: Sol motor ileri basar, Sağ motor geri çeker (Kendi ekseninde döner)
void sagaGit() {
  digitalWrite(PIN_STBY, HIGH);
  digitalWrite(PIN_AIN1, LOW);
  digitalWrite(PIN_AIN2, HIGH);
  digitalWrite(PIN_BIN1, LOW);
  digitalWrite(PIN_BIN2, HIGH);
}

// 4. SOLA DÖN: Sol motor geri çeker, Sağ motor ileri basar (Kendi ekseninde döner)
void solaGit() {
  digitalWrite(PIN_STBY, HIGH);
  digitalWrite(PIN_AIN1, HIGH);
  digitalWrite(PIN_AIN2, LOW);
  digitalWrite(PIN_BIN1, HIGH);
  digitalWrite(PIN_BIN2, LOW);
}

void motorlariDurdur() {
  digitalWrite(PIN_AIN1, LOW);
  digitalWrite(PIN_AIN2, LOW);
  digitalWrite(PIN_BIN1, LOW);
  digitalWrite(PIN_BIN2, LOW);
}

void setup() {
  Serial.begin(115200);

  pinMode(PIN_AIN1, OUTPUT);
  pinMode(PIN_AIN2, OUTPUT);
  pinMode(PIN_BIN1, OUTPUT);
  pinMode(PIN_BIN2, OUTPUT);
  pinMode(PIN_STBY, OUTPUT);

  digitalWrite(PIN_STBY, HIGH);
  motorlariDurdur();

  Serial.println("\n=================================");
  Serial.printf(">>> ROBOT %d BASLATILIYOR <<<\n", ROBOT_ID);
  Serial.println("=================================");

  // Wi-Fi Bağlantısı
  WiFi.mode(WIFI_STA);
  WiFi.begin(ssid, password);

  int deneme = 0;
  while (WiFi.status() != WL_CONNECTED && deneme < 40) {
    delay(400);
    Serial.print(".");
    deneme++;
  }

  if (WiFi.status() == WL_CONNECTED) {
    Serial.printf("\n[BASARILI] Robot %d Baglandi!\n", ROBOT_ID);
    Serial.print("IP Adresi: ");
    Serial.println(WiFi.localIP());
    Serial.printf("Dinlenen Port: %d\n", UDP_PORT);
    udp.begin(UDP_PORT);
  } else {
    Serial.printf("\n[HATA] Robot %d Wi-Fi'a Baglanamadi!\n", ROBOT_ID);
  }
}

void loop() {
  int packetSize = udp.parsePacket();
  if (packetSize) {
    int len = udp.read(packetBuffer, sizeof(packetBuffer) - 1);
    if (len > 0) {
      packetBuffer[len] = '\0';
      char komut = packetBuffer[0];
      sonPaketZamani = millis();

      switch (komut) {
        case 'F':
        case 'f':
          ileriGit();
          break;

        case 'B':
        case 'b':
          geriGit();
          break;

        case 'R':
        case 'r':
          sagaGit();
          break;

        case 'L':
        case 'l':
          solaGit();
          break;

        case 'S':
        case 's':
        default:
          motorlariDurdur();
          break;
      }
    }
  }

  // Güvenlik zaman aşımı
  if (millis() - sonPaketZamani > TIMEOUT_SURESI) {
    motorlariDurdur();
  }
}
