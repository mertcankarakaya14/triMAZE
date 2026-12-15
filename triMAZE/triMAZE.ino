/*
 * ESP32-S3 + TB6612FNG Senkron UDP Motor Sürücü Kodu (PWM hız ayarlı)
 *
 * Robot 1 ve 2: PWMA -> GPIO1, PWMB -> GPIO2 (hız yazılımdan ayarlanır)
 * Robot 3     : PWMA/PWMB donanımsal 3.3V'a bağlı (hız sabit, referans robot)
 *
 * Amaç: Robot 1 ve 2'nin hızını Robot 3'ün hızına eşitlemek.
 *
 * Hız ayarı iki şekilde yapılır:
 *  1) Aşağıdaki SPEED_A / SPEED_B varsayılan değerleri (0-255)
 *  2) Çalışırken UDP ile canlı ayar (yeniden yüklemeye gerek yok):
 *       "VA180" -> sadece A motoru (sol) hızı 180
 *       "VB170" -> sadece B motoru (sağ) hızı 170
 *       "V175"  -> ikisi birden 175
 *     Seri monitörde yazdırılan değeri bulunca aşağıya SPEED_A/SPEED_B olarak yaz.
 */

#include <WiFi.h>
#include <WiFiUdp.h>

// ==========================================
// HANGİ ROBOTA YÜKLÜYORSAN BURAYI DEĞİŞTİR:
// 1, 2 veya 3 yaz
// ==========================================
#define ROBOT_ID 3

// --- HER ROBOTUN KENDİNE ÖZEL PİN BAĞLANTILARI VE HIZ AYARLARI ---
#if ROBOT_ID == 1
  #define PIN_AIN1 5
  #define PIN_AIN2 4
  #define PIN_BIN1 15
  #define PIN_BIN2 7
  #define PIN_STBY 6
  #define HAS_PWM 1
  #define PIN_PWMA 1
  #define PIN_PWMB 2
  // Robot 3'ün hızına denk gelecek şekilde kalibre et (0-255)
  #define SPEED_A 120
  #define SPEED_B 120

#elif ROBOT_ID == 2
  #define PIN_AIN1 15
  #define PIN_AIN2 7
  #define PIN_BIN1 4
  #define PIN_BIN2 5
  #define PIN_STBY 6
  #define HAS_PWM 1
  #define PIN_PWMA 1
  #define PIN_PWMB 2
  // Robot 3'ün hızına denk gelecek şekilde kalibre et (0-255)
  #define SPEED_A 222
  #define SPEED_B 245

#elif ROBOT_ID == 3
  #define PIN_AIN1 4
  #define PIN_AIN2 5
  #define PIN_BIN1 15
  #define PIN_BIN2 7
  #define PIN_STBY 6
  #define HAS_PWM 1
  #define PIN_PWMA 1
  #define PIN_PWMB 2

  #define SPEED_A 245
  #define SPEED_B 245

  

#else
  #error "Gecersiz ROBOT_ID! Lutfen 1, 2 veya 3 secin."
#endif

// --- PWM AYARLARI ---
#if HAS_PWM
  const int PWM_FREKANS = 20000;   // 20 kHz (motor sesi duyulmasın)
  const int PWM_COZUNURLUK = 8;    // 8 bit -> 0-255
  const int PWM_KANAL_A = 0;       // sadece eski çekirdek (2.x) için
  const int PWM_KANAL_B = 1;

  int hizA = SPEED_A;
  int hizB = SPEED_B;

  void pwmBaslat() {
  #if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
    ledcAttach(PIN_PWMA, PWM_FREKANS, PWM_COZUNURLUK);
    ledcAttach(PIN_PWMB, PWM_FREKANS, PWM_COZUNURLUK);
  #else
    ledcSetup(PWM_KANAL_A, PWM_FREKANS, PWM_COZUNURLUK);
    ledcSetup(PWM_KANAL_B, PWM_FREKANS, PWM_COZUNURLUK);
    ledcAttachPin(PIN_PWMA, PWM_KANAL_A);
    ledcAttachPin(PIN_PWMB, PWM_KANAL_B);
  #endif
  }

  void pwmYaz() {
  #if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
    ledcWrite(PIN_PWMA, hizA);
    ledcWrite(PIN_PWMB, hizB);
  #else
    ledcWrite(PWM_KANAL_A, hizA);
    ledcWrite(PWM_KANAL_B, hizB);
  #endif
  }
#else
  void pwmBaslat() {}
  void pwmYaz() {}
#endif

// --- WI-FI AĞ BİLGİLERİ ---
const char* ssid = "WIFI_ADINIZ";
const char* password = "WIFI_SIFRENIZ";

const unsigned int UDP_PORT = 4210;
WiFiUDP udp;
char packetBuffer[32];

unsigned long sonPaketZamani = 0;
const unsigned long TIMEOUT_SURESI = 600; // 600 ms veri gelmezse güvenlik kilidi

// 1. İLERİ
void ileriGit() {
  digitalWrite(PIN_STBY, HIGH);
  pwmYaz();
  digitalWrite(PIN_AIN1, LOW);
  digitalWrite(PIN_AIN2, HIGH);
  digitalWrite(PIN_BIN1, HIGH);
  digitalWrite(PIN_BIN2, LOW);
}

// 2. GERİ
void geriGit() {
  digitalWrite(PIN_STBY, HIGH);
  pwmYaz();
  digitalWrite(PIN_AIN1, HIGH);
  digitalWrite(PIN_AIN2, LOW);
  digitalWrite(PIN_BIN1, LOW);
  digitalWrite(PIN_BIN2, HIGH);
}

// 3. SAĞA DÖN (kendi ekseninde)
void sagaGit() {
  digitalWrite(PIN_STBY, HIGH);
  pwmYaz();
  digitalWrite(PIN_AIN1, LOW);
  digitalWrite(PIN_AIN2, HIGH);
  digitalWrite(PIN_BIN1, LOW);
  digitalWrite(PIN_BIN2, HIGH);
}

// 4. SOLA DÖN (kendi ekseninde)
void solaGit() {
  digitalWrite(PIN_STBY, HIGH);
  pwmYaz();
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

// Canlı hız ayarı: "VA180", "VB170", "V175"
// Robot 3'te PWM olmadığı için sadece bilgi yazdırır.
void hizKomutuIsle(const char* p) {
#if HAS_PWM
  char hedef = 'X';
  const char* sayi = p + 1;
  if (p[1] == 'A' || p[1] == 'a') { hedef = 'A'; sayi = p + 2; }
  else if (p[1] == 'B' || p[1] == 'b') { hedef = 'B'; sayi = p + 2; }
  else { hedef = 'X'; }

  int deger = constrain(atoi(sayi), 0, 255);

  if (hedef == 'A' || hedef == 'X') hizA = deger;
  if (hedef == 'B' || hedef == 'X') hizB = deger;

  pwmYaz();
  Serial.printf("[HIZ] Robot %d -> A: %d | B: %d\n", ROBOT_ID, hizA, hizB);
#else
  Serial.printf("[HIZ] Robot %d'te PWM yok, komut yok sayildi.\n", ROBOT_ID);
#endif
}

void setup() {
  Serial.begin(115200);

  pinMode(PIN_AIN1, OUTPUT);
  pinMode(PIN_AIN2, OUTPUT);
  pinMode(PIN_BIN1, OUTPUT);
  pinMode(PIN_BIN2, OUTPUT);
  pinMode(PIN_STBY, OUTPUT);

  pwmBaslat();
  pwmYaz();

  digitalWrite(PIN_STBY, HIGH);
  motorlariDurdur();

  Serial.println("\n=================================");
  Serial.printf(">>> ROBOT %d BASLATILIYOR <<<\n", ROBOT_ID);
#if HAS_PWM
  Serial.printf("PWM aktif | A: %d | B: %d\n", hizA, hizB);
#else
  Serial.println("PWM yok (PWMA/PWMB 3.3V sabit)");
#endif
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

      // Hız ayar komutu hareket komutu değildir, zaman aşımını sıfırlamaz
      if (komut == 'V' || komut == 'v') {
        hizKomutuIsle(packetBuffer);
        return;
      }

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

/*
 * ROBOT 2 - Motor Test Kodu (Wi-Fi yok, seri monitör gerekmez)
 *
 * Yüklenince robot sürekli şu döngüyü yapar:
 *   1) Sadece A motoru ileri (2 sn)
 *   2) Dur (1 sn)
 *   3) Sadece B motoru ileri (2 sn)
 *   4) Dur (1 sn)
 *   5) İki motor birden ileri (2 sn)
 *   6) Dur (2 sn) ve başa dön
 *
 * Gözlem:
 *   - Hiçbiri dönmüyorsa: PWMA/PWMB hattı (GPIO1/GPIO2), STBY veya
 *     sürücü/pil tarafında sorun var.
 *   - Sadece biri dönüyorsa: dönmeyen kanalın PWM veya motor lehimi.
 *   - Hepsi dönüyorsa: donanım sağlam, sorun Wi-Fi/UDP tarafında.
 */

/*// Robot 2 pinleri
#define PIN_AIN1 5
#define PIN_AIN2 4
#define PIN_BIN1 7
#define PIN_BIN2 15
#define PIN_STBY 6
#define PIN_PWMA 1
#define PIN_PWMB 2

const int PWM_FREKANS = 20000;
const int PWM_COZUNURLUK = 8;
const int PWM_KANAL_A = 0;   // sadece eski çekirdek (2.x) için
const int PWM_KANAL_B = 1;

void pwmBaslat() {
#if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
  ledcAttach(PIN_PWMA, PWM_FREKANS, PWM_COZUNURLUK);
  ledcAttach(PIN_PWMB, PWM_FREKANS, PWM_COZUNURLUK);
#else
  ledcSetup(PWM_KANAL_A, PWM_FREKANS, PWM_COZUNURLUK);
  ledcSetup(PWM_KANAL_B, PWM_FREKANS, PWM_COZUNURLUK);
  ledcAttachPin(PIN_PWMA, PWM_KANAL_A);
  ledcAttachPin(PIN_PWMB, PWM_KANAL_B);
#endif
}

void pwmYaz(int a, int b) {
#if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
  ledcWrite(PIN_PWMA, a);
  ledcWrite(PIN_PWMB, b);
#else
  ledcWrite(PWM_KANAL_A, a);
  ledcWrite(PWM_KANAL_B, b);
#endif
}

void hepsiniDurdur() {
  pwmYaz(0, 0);
  digitalWrite(PIN_AIN1, LOW);
  digitalWrite(PIN_AIN2, LOW);
  digitalWrite(PIN_BIN1, LOW);
  digitalWrite(PIN_BIN2, LOW);
}

// A motoru ileri (robot 2'deki ileri yönü: AIN1 LOW, AIN2 HIGH)
void aIleri(int hiz) {
  digitalWrite(PIN_AIN1, LOW);
  digitalWrite(PIN_AIN2, HIGH);
  pwmYaz(hiz, 0);
}

// B motoru ileri (robot 2'deki ileri yönü: BIN1 HIGH, BIN2 LOW)
void bIleri(int hiz) {
  digitalWrite(PIN_BIN1, HIGH);
  digitalWrite(PIN_BIN2, LOW);
  pwmYaz(0, hiz);
}

void ikisiIleri(int hiz) {
  digitalWrite(PIN_AIN1, LOW);
  digitalWrite(PIN_AIN2, HIGH);
  digitalWrite(PIN_BIN1, HIGH);
  digitalWrite(PIN_BIN2, LOW);
  pwmYaz(hiz, hiz);
}

void setup() {
  pinMode(PIN_AIN1, OUTPUT);
  pinMode(PIN_AIN2, OUTPUT);
  pinMode(PIN_BIN1, OUTPUT);
  pinMode(PIN_BIN2, OUTPUT);
  pinMode(PIN_STBY, OUTPUT);

  pwmBaslat();
  digitalWrite(PIN_STBY, HIGH);
  hepsiniDurdur();

  delay(3000); // Yüklemeden sonra robotu yere koymak için süre
}

void loop() {
  aIleri(255);
  delay(2000);
  hepsiniDurdur();
  delay(1000);

  bIleri(255);
  delay(2000);
  hepsiniDurdur();
  delay(1000);

  ikisiIleri(255);
  delay(2000);
  hepsiniDurdur();
  delay(2000);
}
*/