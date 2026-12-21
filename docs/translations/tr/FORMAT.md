# NOP arşiv biçimi

[İngilizce özgün belge](../../../FORMAT.md)

NOP 1.8, Dengeli ve Maksimum modlarında sıkıştırılabilir büyük dosyalar, JPEG ve TrueType için yöntem 14–16’yı ekler. İlk gösterimler 1.8.0 ile okunabilir. Sonraki gösterimlerin gerektirdiği sürümler aşağıda belirtilmiştir. `NSB1`, `NJS2` ve XOR dönüşümlü TrueType kanalları için NOP 1.8.5 gerekir. Paralel kaynak tablolarını içeren `NSI2` gösterimi NOP 1.8.6 gerektirir. Yöntem 13 içindeki `NPQ1` ve `NSB1` kodu 129 için NOP 1.8.7 gerekir.

NOP 1.7, bir dosyanın tamamını kapsayan yöntem 13’ü ekler. Tüm sıkıştırma modlarında kullanılabilir. `--compatible` bu yöntemi kapatır.

NOP 1.6, v1 dizinlerinde ardışık küçük dosyaların adlarını ve içeriklerini birlikte sıkıştıran `S` kaydını ekler. Bu kaydı içeren arşivleri açmak için en az 1.6 gerekir. Önceki sürümler için `--compatible` seçeneği `S` kaydını ve yöntem 11'i kapatır. Bu seçenek parola korumasıyla birlikte kullanılamaz.

NOP 1.5, v1 çerçevesine yöntem 11'i ve parola koruması için ayrı bir v2 dış çerçeve ekler. Her ikisi de en az 1.5 okuyucusu gerektirir. 1.4 ile paylaşım için `--compatible` kullanın. RGB ve RGBA fark süzgeci, yöntem 3 içinde standart XZ Delta başlığı kullanır.

NOP 1.3, `--embedded` seçilirse yöntem 10'u, `media backup --photos` seçilirse sürüm 2 medya bildirimini kullanabilir. Bu kayıtları yorumlamak için en az NOP 1.3 gerekir. İsteğe bağlı `.nopd` ve `.nopr` bağımsız dosyalardır. Bunların oluşturulması `.nop` dosyasını değiştirmez.

NOP 1.2 aynı çerçeveye yöntem 252 ve 253'ü ekler. Bunları kullanan arşivler en az 1.2 okuyucusu gerektirir. Yöntem 3'teki x86 süzgeci XZ akışının kendi başlığında tarif edilir.

NOP 1.1 aynı çerçeveye yöntem 9'u ekler. 1.1 okuyucusu 1.0 arşivlerini açar. 1.0 okuyucusu, yöntem 9 içeren bir arşive rastladığında bilinmeyen blok yöntemi bildirir. Sadece eski yöntemlerle yazılmış dosyalar iki sürüm arasında taşınabilir.

Çok baytlı tamsayılar küçük uçlu yazılır. Aşağıdaki harfler tek bir ASCII baytına karşılık gelir. Sıkıştırma modu yalnızca kodlayıcının aday seçimini etkiler. Açmak için mod, harici sözlük veya model dosyası gerekmez.

## Çerçeve

| Alan | Baytlar |
|---|---|
| İmza ve sürüm | `4e 4f 50 1a 01` |
| Kök tipi | `F` dosya, `D` dizin |
| Kök verisi | Aşağıdaki dosya veya dizin gövdesi |
| Bütünlük | 32 ham bayt SHA-256, ardından akış sonu |

Dosya gövdesi bir `uint64` özgün uzunlukla başlar. Yöntem 13–16 kullanıldığında bu uzunluğu tek bir çerçeve karşılar. Diğer yöntemlerde dosya başından hizalanmış, her biri en çok 1.048.576 baytlık ardışık veri blokları bu uzunluğu tamamlar. Son blok dışında tüm bloklar tam boydadır. Boş dosyanın blok başlığı yoktur. Dosya adı kökte yazılmaz.

Dizin gövdesinde tekil çocuk için `F` veya `D`, `uint8` UTF-8 ad uzunluğu, ad ve ilgili gövde yazılır. `S` aynı dizindeki birkaç dosyayı temsil eder. `E` o dizini kapatır. Ad tek bir bileşendir. Kardeşler `NFC(name.casefold())` anahtarına göre kesin artan sıradadır. Eşit anahtar reddedilir. Referans uygulamanın ad politikası ve çıkarma sınırları kullanım kılavuzunda yer alır. [Kullanım kılavuzu](../../../README.md)

Özet girdisi, imza/sürüm, kök tipi, tüm dizin komutları ve ad kayıtları, dosyaların sekiz baytlık uzunlukları ve özgün dosya baytlarının aynı akış sırasındaki birleşimidir. Sıkıştırılmış blok başlıkları ve yükleri yerine, dosyaların geri açılmış baytları özete girer. Böylece farklı sıkıştırma modları aynı mantıksal ağaç için aynı özeti üretir.

## Dosya boyunca XOR kuralları

Yöntem 13 ilk blok başlığında bir kez yer alır ve dosyanın tamamını temsil eder. Başlıktaki `uint32` uzunluk kural yükünün bayt sayısıdır. Bu sayı 1–1.048.576 aralığındadır ve özgün dosya uzunluğunu aşamaz. Açıcı dosyanın `uint64` uzunluğunu çıktı kotasına sayar. Diğer dosyaların blok geçmişi bu çerçeveyi okumaz veya yazmaz.

Yükün ilk dört baytı `NPQ1` ise aşağıdaki sayısal gösterim uygulanır. Diğer durumlarda kural yükü `uint32` kural sayısıyla başlar. Kurallar sırayla numaralanır. Her kayıt bir ASCII etiketle başlar. Aşağıdaki maskeler 32 bit küçük uçludur. Bir başvuru en çok üç baytlık işaretsiz, en kısa biçimde yazılmış LEB128 dizisidir. En çok 32.768 kural bulunabilir.

| Etiket | Alanlar | Ürettiği baytlar |
|---|---|---|
| `L` | 252 bayt | Dört sıfır baytını izleyen 252 baytlık yaprak |
| `A` | Altı adet `uint32` | 64 sözcüklük yaprak. İndeksin 1 olan bitlerine karşılık gelen katsayılar XOR ile birleştirilir. |
| `J` | Sol başvuru, sağ başvuru, maske | Eşit yükseklikteki iki alt ağacın birleşimi. Sağ tarafta her sözcüğe ayrıca maske uygulanır. |
| `D` | Tek başvuru, maske | Aynı alt ağacın iki kopyası. İkinci kopyadaki her sözcüğe ayrıca maske uygulanır. |

Her alt ağaç yalnızca önceki kurallara başvurur. Dosyadaki tam 256 baytlık parça sayısının ikili gösteriminde 1 olan her bit için, en büyükten küçüğe, bir kök başvurusu ve dört baytlık başlangıç maskesi yazılır. Her kökün yüksekliği ilgili bit konumuna eşit olmalıdır. Son `dosya_uzunluğu % 256` bayt doğrudan saklanır. Normal NOP SHA-256 özeti açılmış tüm dosya baytlarını kapsar.

### NPQ1 sayısal kayıtları

1.8.7, yöntem 13’te geçerli hiçbir kural sayısıyla karışmayan dört ASCII baytını (`NPQ1`) ayırır. En az 2 MiB’lik dosyalarda kullanılır. Devamında birer baytla sözcük genişliği `w` (1, 2, 4 veya 8) ve sütun sayısı `k`, ardından `uint16` düzeltme sayısı `n` vardır. Tüm sayılar işaretsiz ve küçük sonludur. Satır genişliği `1 ≤ w × k ≤ 128` bayttır. `n ≤ 4096` olmalıdır.

Her sütun için sırasıyla `a, b, c` katsayıları, her biri `w` bayt olarak kaydedilir. Sıfırdan başlayan `r` satırında her sütunun değeri `(a + r × b + r × (r − 1) / 2 × c) mod 2^(8w)` olur. Bölme tam sayılar üzerinde, mod işleminden önce yapılır. Sütunlar sırayla yazılır. Son kayıt özgün uzunlukta kesilir.

Düzeltmeler `uint64` mutlak konum ve tek baytlık özgün değerden oluşur. Konumlar dosyanın içinde ve kesin artan sırada olmalıdır. Düzeltme tahmini etkilemez. Toplam yük uzunluğu tam olarak `8 + 3wk + 9n` bayttır. Kodlayıcı ilk 64 KiB’den aday bulur ve her baytı kontrol eder. Düzeltme sınırı aşılırsa girdiyi yeniden okuyarak olağan yöntemlere döner.

## Büyük dosya, JPEG ve TrueType çerçeveleri

Yöntem 14–16 dosyanın ilk ve tek çerçevesinde yazılır. Her birinde `0 < yük_uzunluğu ≤ özgün_uzunluk ≤ 64 MiB` olmalıdır. Açıcı önce dosyayı çıktı kotasına sayar. Arşiv özeti ve dosya özeti özgün dosya baytlarını kapsar. Bu çerçeveler 32 yuvalı blok geçmişinden bağımsızdır.

- **14** — Dört ASCII baytı `NSL2`, bir LZMA2 sözlük özellik baytı ve sonlandırılmış tek ham LZMA2 akışı. Sözlük en çok 16 MiB’dir. Harici sözlük gerekmez.
  1.8.4 ayrıca küçük sonlu ICU `CmnD` paketlerini `NSI1` imzasıyla saklayabilir. Sözlük baytı ve LZMA2 akışı aynı kuralları izler. LZMA2 çıktısında kaynaklar veri biçimi, 16 KiB'lik boyut dilimi ve ilk takma ada göre sıralıdır. İçindekiler tablosundaki konumlar bu düzeni gösterir. Açıcı kayıtları ilk adlarına göre fiziksel sıraya döndürür ve konumları yeniden yazar. Kayıtların hizalama dolguları ve aynı konumu kullanan takma adlar korunur.
  1.8.5 ile gelen `NSB1` imzasını bir baytlık dönüşüm kodu, küçük sonlu `uint32` ara uzunluk ve kod 129 dışında tek Brotli akışı izler. Özgün dosya en çok 8 MiB, ara uzunluk 1 ile özgün uzunluk arasındadır. Akış tam olarak ara uzunluk kadar bayt üretir. Artan girdi, erken bitiş ve özgün uzunlukla uyuşmayan sonuçlar reddedilir.
  - Kod `1` doğrudan veridir. `2–64` değerleri kayıt genişliği `w` anlamına gelir. İki durumda da ara uzunluk özgün uzunluğa eşittir. Sütun `j` içinde özgün dosyanın `j, j+w, j+2w, …` konumları vardır. Açıcı sütunları sıfırdan başlayarak artan sırayla okur. Sondaki eksik kayda dolgu eklenmez.
  - Kod `128`, her satırı LF ile biten, NUL içermeyen ASCII metin için kullanılır. Her satırda üst biti bir olan işaretçinin alt yedi biti, önceki satırın başından kopyalanacak bayt sayısını verir. Önceki satırın LF baytı kopyaya girmez. İlk satırda sayı sıfırdır. Ardından bir sonraki işaretçiye veya akışın sonuna dek üst biti sıfır olan kalan baytlar gelir. Açıcı LF baytını geri ekler. Kalan baytlarda NUL ve LF bulunamaz. Diğer dönüşüm kodları geçersizdir.
  - Kod `129` iki CPU ailesi barındıran çok mimarili Mach-O dosyaları içindir. Ara uzunluk özgün uzunluğa eşittir. Önce özgün büyük sonlu `CA FE BA BE` başlığı, 32 bit mimari sayısı (2–32) ve her mimarinin 20 baytlık özgün tablosu gelir. Ardından büyük sonlu `uint32` olarak ilk sıkıştırılmış akışın uzunluğu ve iki bağımsız Brotli akışı yazılır. İkinci akış kalan alanı tam doldurur. Her iki akış da sıfırdan uzun ve ilgili ham bölgesinden büyük olamaz.
    1. Tablodaki CPU türü tam bir kez değişir. Her başlangıç tablo sonrasında olmalı ve bir önceki dilimle çakışmamalıdır. Bildirilen boyut en az 4096 bayttır ve dilim dosya içinde kalır. Her dilim bir sonraki başlangıca veya dosya sonuna kadar olan dolguyu da taşır.
    2. Her CPU ailesindeki dilimler kendi başlangıçlarından itibaren 512 KiB’lik şeritlere bölünür. Aynı sıra numaralı şeritler tablo sırasıyla art arda gelir. Bitmiş dilimler atlanır. Tablo sonu ile ilk dilim arasındaki dolgu ilk aile akışının sonuna eklenir.
    3. CPU türü 7 veya `0x01000007` ise her şerit soldan sağa taranır. Beş bayt sığıyorsa ve ilk bayt `E8` veya `E9`, beşinci bayt `00` veya `FF` ise aradaki küçük sonlu üç bayta ilk baytın dilim içi konumu mod 2²⁴ eklenir. Açarken aynı değer çıkarılır. Beş bayt sığıyorsa her `E8` ve `E9` kodunda, yüksek bayt dönüşüme uygun olmasa bile beş bayt ilerlenir. Diğer durumda bir bayt ilerlenir. Şeritler arasında eşleşme aranmaz.
  - 1.8.6, büyük ICU `CmnD` paketleri için `NSI2` imzasını ekler. Özgün uzunluk 16–64 MiB aralığında ve 16’nın katıdır. Yük özgün uzunluktan küçüktür. Aşağıdaki tüm sayılar küçük sonludur.
    1. Dört adet `uint16` sırayla diğer bölgelerin, `ResB`, `Dict` ve `cnvt` bölgelerinin sayılarını verir. İlk grup en az bir bölge, diğer üç grup birlikte en az bir bölge içerir. Toplam en fazla 25.001’dir. Birden çok adın paylaştığı bir konum bir kez saklanır. 1.8.7 kodlayıcısı uygun `ResB` kayıtlarının anahtar, metin ve tablo alanlarını 16 bayt sınırlarında ayrı bölgelere ayırabilir. Açıcı aynı konum tablosunu kullanır.
    2. Her bölge için özgün dosya içindeki başlangıç konumu `uint32` olarak grup sırasıyla yazılır. İlk konum sıfırdır. Konumlar benzersiz, 16 bayta hizalı ve dosya boyutundan küçük olmalıdır. Bir bölgenin sonu fiziksel olarak sonraki başlangıç konumudur. Son bölge dosya sonunda biter. Başlık, içindekiler tablosu, adlar ve dolgu baytları da tam olarak bu bölgelerin içindedir.
    3. Her dolu grupta bölgeler listelendikleri sırayla birleştirilir. Önce sıfırdan başlayan çift konumlardaki, ardından tek konumlardaki baytlar saklanır. Her iki dizinin uzunluğu `h` ve parça sayısı `p = ceil(h / 3145728)` olur. Her dizide `i` sıfırdan başlayarak artar. Bir parça `floor(h × i / p)` konumundan `floor(h × (i+1) / p)` konumuna kadar uzanır. Son konum parçaya girmez.
    4. Her parçanın önünde `uint32` yük uzunluğu vardır. Sıfır, hesaplanan parça uzunluğunda ham veri anlamına gelir. Diğer değerler parça uzunluğundan küçük olmalı ve tek bir Brotli akışının uzunluğunu vermelidir. Pencere en fazla 22 bittir. Açıcı bütün girdi baytlarını tüketmeli, her parçadan tam olarak beklenen sayıda bayt üretmeli ve son parçadan sonra fazladan veri kalmadığını doğrulamalıdır. Çift ve tek baytlar birleştirilip bölgeler özgün konumlarına yazılır.
- **15** — Klasik gösterim tek Brunsli akışıdır. Çözücü JPEG’in DCT katsayılarıyla birlikte dosya yapısını, üstverisini ve kodlama ayrıntılarını geri kurar. Sonuç arşivde bildirilen uzunluğa eşit olmalıdır.
  1.8.4 okuyucusu ayrıca `NJS1` imzalı dört bağımsız JPEG şeridini açar. İmzadan sonraki beş küçük sonlu `uint32` alan özgün tarama başlığının bayt uzunluğunu, SOF yüksekliğinin başlık içindeki konumunu, özgün yüksekliği, EOI sonrasındaki ekin uzunluğunu ve yeniden başlatma işareti kullanımını (0 veya 1) verir. Sonraki dört `(açılmış JPEG uzunluğu, Brunsli uzunluğu)` çifti küçük sonlu `uint32` kullanır. Ek baytlarını dört Brunsli akışı izler. Açıcı, yükseklik alanı dışında başlıkların özdeş olduğunu ve şerit yüksekliklerinin toplamını denetler. İlk başlıktaki yüksekliği geri yazar, her şeridin tarama baytlarını sırayla birleştirir, gerekirse araya `FF D7` ekler ve özgün EOI ile eki yazar. Her şerit 64 MiB çözücü bellek tahmini sınırına tabidir.
  1.8.5 sürümünde `NJS2` aynı yapıyı altı uzunluk çifti ve altı şeritle kullanır. Şerit başına çözücü tahmini toplam 256 MiB sınırının altıda birini aşamaz. Katılma noktaları tam bayt ve MCU satırı sınırlarına denk gelir. Kodlayıcı, altı şeridin boyları fazla dengesizse dört şeridi dener. 1.8.6 her iki durumda da tarama baytlarını şeritlere dengeli dağıtmaya çalışır. Şerit sayısına ait imzalar değişmez.
- **16** — Önce özgün `glyf` tablosunun başlangıcı ve uzunluğu iki `uint32` olarak yazılır. Ardından aşağıdaki 14 kanalın her biri için iki `uint32` gelir. İlki özgün kanal uzunluğudur. İkincinin alt 30 biti saklanan uzunluğu verir. Üst iki bit `00` ise 4 MiB sözlüklü ham LZMA2, `10` ise zlib, `01` ise Brotli (NOP 1.8.3) kullanılır. 1.8.5 sürümünde `11`, Brotli açıldıktan sonra ardışık XOR farklarının geri alınacağını bildirir. İlk bayt değişmez. Sonraki her bayt, ara bayt ile bir önceki özgün baytın XOR sonucudur. Kodlayıcı bunu PUSH bayt kanalında kullanabilir. Boş kanalın iki alanı da sıfırdır. Başlıktan sonra kanal yükleri aynı sırayla gelir. Açılmış kanal uzunlukları toplamı dosya uzunluğuna eşit olmalıdır.

TrueType kanalları sırasıyla `glyf` dışındaki dosya baytları, 10 baytlık glif başlıkları, kontur uç indeksleri, komut uzunlukları, basit olmayan glif gövdeleri, özgün bayrak dizileri, X koordinatları, Y koordinatları, dolgu, komut kodları, değişken PUSH sayıları, PUSH baytları, PUSH sözcüklerinin yüksek baytları ve düşük baytlarıdır. Başlık ve uç indeksleri, kayıt içindeki bayt konumuna göre sütunlara ayrılır. `loca` tablosu özgün glif sınırlarını verir. Açıcı her kanaldan beklenen baytları tüketir ve boşluklar dahil özgün yerlerine yazar.

## Küçük dosya grubu

`S` baytını aşağıdaki başlık ve yük izler. Grup iç içe olamaz. Kök ve klasör kayıtları bu gruba giremez.

| Alan | Gösterim | Koşul |
|---|---|---|
| Grup yöntemi | `uint8` | 0, 1, 3, 5, 7 veya 10 |
| Dosya sayısı | `uint16` | 2–4096 |
| Açılmış satır verisi uzunluğu | `uint32` | En çok 1.048.576 bayt |
| Yük uzunluğu | `uint32` | Pozitif ve açılmış satır verisi uzunluğunu aşmaz |
| Yük | Bayt dizisi | Yukarıdaki yük uzunluğu kadar |

Satır düzeninde her dosyanın ad uzunluğu (`uint8`), içerik uzunluğu (`uint16`), UTF-8 adı ve içeriği yazılır. Ad 1–255 bayt, içerik 0–4096 bayttır. Açılmış satır verisi uzunluğu, dosyaların ad ve içerik uzunlukları toplamına dosya başına üç bayt eklenerek bulunur.

Sütun düzeninde önce tüm uzunluk çiftleri satır sırasıyla yazılır. Sonra satırlar ad ve içerik uzunluklarının toplamına göre ayrılır. Aynı toplamı veren satırlar ilk görüldükleri sırayı korur. Farklı uzunlukların verisi de o uzunluğun ilk görüldüğü sırayla yazılır. Her uzunluk için satırdaki ad ve içerik yan yana konur. Önce tüm satırların ilk baytı, sonra ikinci baytı, ardından tüm kalan sütunlar yazılır. Uzunluk tablosu, çözülen her dosyayı özgün sırasına yerleştirmeye yeter.

| Grup yöntemi | Yük |
|---|---|
| 0 | Satır düzeninde özgün baytlar |
| 1 veya 3 | Satır düzeninde sırasıyla zlib veya XZ |
| 5 veya 7 | Sütun düzeninde sırasıyla zlib veya XZ |
| 10 | Sütun düzenindeki bayt farklarına uygulanmış bzip2 |

Yöntem 10 tüm sütun gösteriminde, uzunluk tablosu dahil, her bayttan önceki baytı çıkarır ve sonucu mod 256 saklar. İlk bayttan sıfır çıkarılır. Açıcı bzip2 çıktısının mod 256 birikimli toplamını alır. Sıkıştırılmış yük tek bir akıştan oluşur. Eksik, fazla veya belirtilen uzunluğu aşan veri reddedilir.

Açıcı her dosyayı sıradan bir `F` kaydı gibi özete dahil eder. `S` başlığı, yükü ve kısa uzunluk alanları özete girmez. Normal ad denetimi, sıralama ve çıktı sınırları grup sınırlarında da geçerlidir. Grup, blok geçmişini okumaz veya değiştirmez. İstatistiklerdeki 12, gruplarda bulunan dosya sayısını belirtir. Blok yöntem numarası olarak kullanılmaz.

Kodlayıcı aynı dizinde en az 16 uygun dosya varsa grubu dener. Grubun boyutunu önce tekil kayıtların asgari boyutuyla karşılaştırır. Sonuç kesin değilse dosyaları mevcut blok geçmişiyle ayrı ayrı kodlayabilir. Tekil kayıtlarla aynı boyutta veya daha büyük çıkan grubu kullanmaz. Sonraki dosyaların geçmişe başvuruları değişebildiği için bu karar yalnızca ilgili grubun boyutunu karşılaştırır.

## Blok kaydı

Her kayıtta `uint8 yöntem`, `uint32 yük_uzunluğu` ve bu uzunlukta yük bulunur. Yük, bloğun özgün uzunluğunu aşamaz. Açıcı her kaydın dosya uzunluğundan türetilen tam sayıda bayt ürettiğini doğrular.

| Yöntem | Yük |
|---:|---|
| 0 | Özgün baytlar |
| 1 | zlib çerçevesinde tek DEFLATE akışı |
| 2 | Tek bzip2 akışı |
| 3 | Tek XZ akışı, kodlayıcı LZMA2 kullanır |
| 4 | Aşağıdaki sayısal gösterim |
| 5 | zlib çerçevesinde yöntem 4'ün yükü |
| 6 | Boş olmayan motif. Özgün uzunluğa ulaşıncaya kadar tekrarlanır ve son kopya gerekirse kesilir. |
| 7 | zlib çerçevesinde aşağıdaki tablo gösterimi |
| 8 | bzip2 içinde bayt basamaklarına ayrılmış birinci farklar |
| 9 | bzip2 içinde türe ve uzunluğa göre gruplandırılmış ikili kayıtlar (NOP 1.1) |
| 10 | Gömülü Base64 alanlarını ikili biçimde saklayan bağımsız blok (NOP 1.3) |
| 11 | Ondalık basamakları ve onaltılık alanları ayıran metin bloğu (NOP 1.5) |
| 13 | Dosya boyunca XOR kuralları (1.7) veya NPQ1 sayısal kayıtları (1.8.7) |
| 14 | Bağımsız LZMA2 dosyası, dönüşümlü Brotli akışı veya paralel kaynak tabloları ve ikili dilimler (NOP 1.8.7) |
| 15 | Brunsli ile yeniden paketlenmiş JPEG (NOP 1.8) |
| 16 | Kanallara ayrılmış TrueType (NOP 1.8) |
| 252 | İkili veri ile Base64 metni arasında dönüşüm ve yeni baytlar (NOP 1.2) |
| 253 | Önceki bloklardan ortak parçalar ve yeni baytlar (NOP 1.2) |
| 254 | Önceki bir bloktan fark kaydı |
| 255 | Aynı uzunlukta önceki bloğun `uint8` yuva numarası |

32 yuvalı geçmiş arşiv başında boştur. Dosya çerçeveleri (13–16) ve yöntem 255 dışındaki her çözümlenmiş blok sıradaki yuvaya yerleşir. İlk yuva 0, 31'den sonraki yuva yine 0'dır. Yöntem 255 pencereyi ilerletmez.

Fark kaydının ilk iki baytı temel yuva ve şema kimliğidir. Şema 0'da kalan yük, temel blokla XOR yapılacak tam uzunlukta farkın zlib akışıdır. Şema 1'de `boşluk, uzunluk, yeni_baytlar` üçlüleri yük bitene dek okunur. Boşluk önceki değişikliğin bitişinden sayılır, ilk bitiş sıfırdır. Boşluk ve pozitif uzunluk en çok üçer baytlık işaretsiz LEB128 değerleridir. Değişmeyen baytlar temel bloktan alınır.

## Yöntem 11 için metin alanları

İlk dört bayt, küçük uçlu işaretsiz sayı olarak iskelet uzunluğudur. Geri kalanı 1 MiB sözlüklü tek bir ham LZMA2 akışıdır. Açılan akış iskelet, basamak grupları ve ikili özetlerden oluşur. Özgün boyut n ise bu akış en fazla `n + floor(n/4)` bayt olabilir. Uzunluklar, akış sonu ve basamakların ASCII 0–9 aralığında olması kontrol edilir.

İskelette 0, 1 ve 2 işaretleri sırasıyla 64, 32 ve 40 karakterlik küçük harfli onaltılık metinleri temsil eder. İkili veri bu işaretlerin iskeletteki sırasını izler. 14–30 işaretleri, işaret değerinden 10 çıkarılarak bulunan genişlikteki ondalık alanları temsil eder. Gruplar genişliğe göre artan sıradadır. Her grup önce tüm ilk basamakları, sonra tüm ikinci basamakları içerir ve bu şekilde devam eder. Baştaki sıfırlar korunur. Diğer iskelet baytları aynen kopyalanır.

## Şifreli dış çerçeve v2

Başlık, beş bayt `4e 4f 50 1a 02` ve rastgele üretilen 32 bayt tuzdan oluşur. NFC ile normalleştirilmiş parola UTF-8 olarak kodlanır. [scrypt](https://www.rfc-editor.org/rfc/rfc7914) parametreleri `N=131072, r=8, p=1, dkLen=32` olarak sabittir. scrypt tuz girdisi başlığın 37 baytının tamamıdır.

İçeride dosya adları ve son SHA-256 dahil eksiksiz bir v1 arşivi yer alır. Açık veri 1 MiB parçalara ayrılır. Son parça 1–1048576 bayttır. Her kayıt şifreli baytlar ve 16 bayt kimlik doğrulama etiketi içerir. Kayıt sayısı ve son kaydın uzunluğu fiziksel boyuttan hesaplanır.

- Sıfırdan başlayan kayıt numarası **büyük uçlu** 11 bayttır. Son kayıtta 1, diğerlerinde 0 olan bir bayt eklenerek 12 baytlık nonce elde edilir.
- Her kaydın anahtarı, scrypt çıktısı anahtar alınarak `ASCII("NOP2 frame") || nonce` üzerinden hesaplanan HMAC-SHA256 değeridir.
- [AES-256-GCM](https://www.pycryptodome.org/src/cipher/modern) her kayıt için bu anahtar ve nonce ile çalışır. Ek doğrulanan veri (AAD) tam başlıktır. Doğrulanamayan kayıtlar reddedilir. Son kayıt işaretinin sayaçla birleştirilmesinde [age akış tasarımından](https://age-encryption.org/v1) yararlanılmıştır. NOP ayrı bir biçimdir.
- Dış dosya adı, boyut, şifreleme kullanıldığı ve varsa onarım dosyası görünür. Onarım verisi şifreli arşivden üretilir. Dizin ve sürüm farkı şifreli arşivlere uygulanmaz.

## Yöntem 10 için gömülü veriler

Yük `uint8 iç_yöntem`, `uint32 gövde_uzunluğu` ve kodlanmış gövdeden oluşur. İç yöntem yalnızca 0, 1 veya 3 olabilir. Açılan gövde tam bildirilen uzunlukta olmalı ve özgün blok boyunu aşmamalıdır. Önceki bloklara başvuru yapılmaz.

Gövde, 1–256 arasında bir `uint16 alan_sayısı` ile başlar. Her alan için sırasıyla `uint32 boşluk`, `uint32 n`, `boşluk` bayt düz veri ve `n` bayt ikili veri bulunur. `n` en az 96'dır. Açıcı düz veriyi kopyalar, ardından ikili veriyi RFC 4648 bölüm 4'teki standart alfabe ve `=` dolgusuyla, satır sonu eklemeden Base64 olarak yazar. Son alandan sonra kalan baytlar olduğu gibi kopyalanır. Hiçbir ara adım giriş veya çıkış sınırını aşamaz. Sonuç tam olarak özgün blok uzunluğunda olmalıdır.

## Yöntem 252 için komut akışı

Başlık bir `uint8` gösterim ve 1–256 arası `uint16` komut sayısıdır. Her komutta `uint8 etiket`, ardından üç `uint32` değer sırasıyla boşluk, kaynak ofseti ve pozitif ikili bayt sayısı `n` bulunur. Komutların ardından yeni baytlar gelir. Gösterim 0 bunları ham, 1 tek zlib akışı içinde saklar.

Açıcı her komutun önce boşluk kadar yeni baytını yazar. Etiket 0–31 ise bu yuvadan ofsette başlayan `n` baytı standart dolgulu Base64'e çevirir. Etiket 32–63 ise etiket eksi 32 numaralı yuvadan aynı ofsette `4 × ceil(n/3)` baytı Base64 olarak çözer. İkinci durumda sonuç tam `n` bayt olmalı, geri kodlama kaynak metni aynen üretmelidir. Son komuttan sonra kalan yeni baytlar yazılır. Yuva aralıkları ve toplam çıktı boyu denetlenir.

## Yöntem 253 için komut akışı

İlk bayt gösterimi belirler. `0` kalan baytları doğrudan komut akışı olarak alır. `1` kalan baytları tek bir zlib akışı olarak çözer. `2` ilk bayttan sonra bir `uint8` sözlük yuvası ve hazır sözlük kullanan tek bir zlib akışı içerir. `FDICT` bayrağı zorunludur. zlib sözlük kimliğini denetler. Bütün gösterimlerde çözümlenmiş komut akışının uzunluğu özgün blok boyutunu aşamaz. Zlib akışından sonra fazladan bayt kabul edilmez.

Gösterim 2'nin sözlüğü belirtilen dolu geçmiş yuvasından elde edilir. Yuvanın uzunluğu `L ≤ 32768` ise tüm baytlar kullanılır. Daha büyük yuvalarda `i = 0..31` sırasıyla, `floor(i × (L − 1024) / 31)` konumundan başlayan 1.024'er bayt birleştirilir. Sözlük arşivden türetilir.

| Bir baytlık etiket | Arkasından gelen alanlar | Üretilen baytlar |
|---|---|---|
| 0–31 | Başlangıç, uzunluk | Etiket numaralı dolu yuvadaki aralık |
| 32 | Uzunluk, belirtilen sayıda yeni bayt | Yeni baytların kendisi |

Başlangıç sıfırdan sayılan mutlak konumdur. Başlangıç ve pozitif uzunluk en çok üçer baytlık işaretsiz LEB128 değerleridir. Komutlar akış sonuna kadar sırayla uygulanır. En fazla 1.025 komut ve en az bir yuvadan kopya gerekir. Her aralık kendi kaynağı içinde kalmalı ve üretilen toplam özgün blok boyutuna eşit olmalıdır. Birden fazla yuvadan, farklı uzunluktaki bloklardan ve aynı yuvanın farklı konumlarından veri alınabilir. Çıktı ancak tüm komutlar tamamlandıktan sonra geçmişe katılır.

## Tür ve uzunluk başlıklı ikili kayıtlar

Yöntem 9, her kaydı iki baytlık tür ve iki baytlık veri uzunluğuyla başlayan akışlar içindir. Tek bzip2 akışı açıldıktan sonraki alanlar sırayla şöyledir.

| Alan | Kodlama |
|---|---|
| Başlık | `uint16` grup sayısı (1–256), ardından üç `uint32` değer olarak kayıt sayısı, önek uzunluğu, sonek uzunluğu |
| Sözlük | Grup başına özgün 4 baytlık tür ve uzunluk başlığı |
| Kenar verileri | Özgün önek, ardından özgün sonek |
| Kayıt sırası | Her kayıt için bir bayt, sözlükte sıfırdan başlayan grup numarası |
| Kayıt gövdeleri | Sözlük sırasıyla her grubun kayıt gövdeleri. 1–256 bayt genişliğinde gövdeler aynı konumdaki baytlar yan yana gelecek şekilde yazılır. Daha genişleri kayıt sırasında kalır. Sıfır uzunluklu grubun gövde verisi yoktur. |

Açıcı kayıt sırasından grup başına kayıt sayısını hesaplar, her grubun bayt konumlarını eski düzene getirir, sonra kayıt sırasını izleyerek dört başlık baytını ve ilgili gövdeyi birleştirir. Önek ve sonek özgün yerlerine döner. Açılmış blok uzunluğu `önek + sonek + 4 × kayıt_sayısı + tüm_kayıt_gövdeleri` olmalıdır.

## Sayısal gösterim

İlk iki bayt kelime genişliğini (`1, 2, 4, 8` bayt) ve kanal sayısını (`1, 2, 3, 4, 8`) bildirir. Özgün bloktaki tam kelimeler kanal numarası dönüşümlü artacak biçimde sıralanır. Yükte ise her kanalın akışı tek parça olarak kanal sırasıyla yazılır. Bloğun sonunda tam kelime oluşturmayan özgün baytlar en sona kopyalanır.

| Kanal etiketi | İçerik |
|---:|---|
| 0 | Sabit değer |
| 1 | Başlangıç değeri ve sabit birinci fark |
| 2 | Başlangıç değeri, ilk birinci fark ve sabit ikinci fark |
| 3 | Başlangıç değeri ve paketlenmiş birinci farklar |
| 4 | Başlangıç değeri, ilk birinci fark ve paketlenmiş ikinci farklar |

Başlangıç değerleri ve model katsayıları seçilen kelime genişliğindedir. Yeniden kurmada toplama `2^(8 × genişlik)` modülünde yapılır. Etiket 2'de ilk artış ilk birinci farktır. Bu artış sonraki her adımda sabit ikinci fark kadar değişir.

Paketlenmiş farklar ikiye tümleyen işaretli değerler olarak yorumlanır ve en çok 64 farklık gruplara ayrılır. Her grup önce en küçük farkı ZigZag ve işaretsiz LEB128 ile yazar. Sonraki bayt bit genişliğidir. Her farkın en küçükten sapması bu kadar bit tutar. İlk sapma en düşük bitlerden başlar ve yüksek uçtaki son dolgu bitleri sıfırdır. Bit genişliği sıfırsa tüm farklar gruptaki en küçük değere eşittir.

Yöntem 8'de bzip2 akışı özgün bloktan tam iki bayt daha uzun bir gösterime açılır. İlk iki bayt yöntem 4'teki kelime genişliği ve kanal sayısıdır. Ardından her kanal için ilk değer ve ZigZag kodlu işaretli modüler birinci farklar gelir. Bir kanalın farklarının önce en düşük anlamlı baytları, sonra sıradaki basamakları yazılır. Her basamakta kanaldaki kelime sayısından bir eksik bayt bulunur. Kanallar tamamlanınca özgün bloğun sonundaki eksik kelime baytları doğrudan eklenir.

## Tablo gösterimi

zlib açıldıktan sonra başlık sırasıyla ayraç (`uint8`), sütun sayısı (`uint8`), satır sayısı, önek ve sonek uzunluğunu (üç `uint32`) içerir. Önek ve sonek baytları başlığı izler. Ayraç sekme, virgül, dik çizgi, noktalı virgül veya boşluktur. Gövde 2–32 sütun, en az 8 satır ve en fazla 65.536 hücre içerir.

Her sütun `uint8 etiket`, `uint32 uzunluk` ve yükten oluşur. Etiket 0'da hücreler LF ile birleştirilmiş özgün baytlardır. Etiket 1 ve 2'de yük kelime genişliği (`uint8`), sütun tabanı (işaretli `int64`) ve tek sayısal kanal içerir. Hücre, çözülen işaretsiz değerin sütun tabanıyla toplamının standart ondalık ASCII yazımıdır. Etiket 2 her hücrenin sonuna ayrıca CR ekler. Her satırın hücreleri ayraçla, satırlar LF ile birleştirilir. Önek ve sonek bu orta bölümün iki yanına olduğu gibi yerleştirilir.

## İsteğe bağlı .nopi hızlı erişim dizini

Dizin imzası `4e 4f 50 49 1a 01` ve arşiv uzunluğu (`uint64`) yazılır. Ardından NOP imzasından başlayarak ağaç ve dosya üstverileri aynen gelir. Her blok başlığı ve yükü yerine 41 bayt yazılır. Alanlar sırasıyla yöntem (`uint8`), sıkıştırılmış yük uzunluğu (`uint32`), bu bloğu çözerken okunan geçmiş yuvalarının bit maskesi (`uint32`) ve sıkıştırılmış yükün 32 bayt SHA-256 özetidir. En düşük bit yuva 0'dır. Her dosyanın blokları sonunda açılmış içeriğinin SHA-256 özeti gelir. Son 64 bayt, arşivin son özeti ve dizinde o ana dek yazılan tüm baytların SHA-256 özetidir.

Yöntem 13–16 için dizinde tek bir 41 baytlık kayıt bulunur. Geçmiş maskesi sıfırdır ve kayıt dosya boyutunun tamamını temsil eder. İçerik özeti çözülen tüm baytlar üzerinden hesaplanır.

Gruplar için `S`, özgün 11 baytlık grup başlığı ve yükün SHA-256 özeti yazılır. Ardından her dosya için sırasıyla ad uzunluğu (`uint8`), adın UTF-8 baytları ve içerik uzunluğu (`uint16`) gelir. Grubun geçmiş bağımlılığı yoktur. Bu dosyalara ayrı içerik özeti yazılmaz. Dizinli çıkarma seçilen grubun başlığını ve yük özetini, ardından açılan üyenin adını ve boyutunu kontrol eder.

Açıcı blok konumlarını ağaç ve uzunluklardan türetir. Seçilen dosyadan geriye doğru tarayarak her gerekli yuvaya en son yazan bloğu ve onun bağımlılıklarını işaretler. Gereken bloklar özgün yuva sırasına göre çözülür. Dizin, tam doğrulama sonrasında yerel olarak üretilmelidir. Seçimli okuma, atlanan yüklerin güncel durumunu doğrulamaz.

## Telefon yedeği

Kökü dizin olan normal bir NOP arşividir. İlk dosya `manifest.tsv`, diğerleri `u-<sha256>` adında benzersiz nesnelerdir. UTF-8 bildirimin ilk satırı `NOP-MEDIA<TAB>1` değerini taşır. Sonraki satırlar klasörler için `D<TAB>yol`, dosyalar için `F<TAB>yol<TAB>boyut<TAB>sha256` olarak yazılır. Satır sonu LF, yol ayracı `/`, boyut ondalık ve özet 64 küçük harfli onaltılık rakamdır. Üst klasör alt girdilerinden önce bildirilir.

Bildirimin üst sınırı 64 MiB'dır. Her ad tekil, her nesnenin dosya boyutu ve açılmış SHA-256 özeti bildirimle tutarlı olmalıdır. Kopyalar dahil toplam boyut ve girdi sayısına çıkarma sınırları uygulanır. `media restore` özgün adları yeniden kurar. Genel `x` komutu bildirimi ve nesneleri olduğu gibi açar.

### JPEG sürümlerini paylaşan bildirim

Sürüm 2'de ilk satır `NOP-MEDIA<TAB>2` olur. `D` ve `F` satırları aynıdır. Sonlarında her grup için bir `J<TAB>özet:uzunluk<TAB>özet:uzunluk…` satırı yer alır. Her alan bir `F` özetini ve o dosyadan saklanan önekin bayt sayısını belirtir. Uzunluk başında sıfır olmayan pozitif ondalık tamsayıdır. Grupta kesin artan sırayla 2–256 farklı özet yer alır. Bir özet en fazla bir grupta bulunabilir. Aynı dosyanın birden çok yolu aynı özete başvurabilir.

Grup üyelerinin `u-` nesnelerinin yerine `p-<gruptaki ilk özet>` dosyası yazılır. İçinde satırdaki sırayla önekler, ardından ortak son bölüm vardır. Her üyenin dosya uzunluğu eksi önek uzunluğu aynı ve en az 8192 bayt olmalıdır. Öneklerin toplamı en çok 1 MiB, grup nesnesi en çok 16 MiB olabilir. Her dosya kendi öneki ve ortak son bölümle yeniden oluşturulup `F` özetiyle doğrulanır. Grupta olmayan dosyalar sürüm 1'deki gibi saklanır. Grup bulunmadığında kodlayıcı sürüm 1 yazar.

Kodlayıcı JPEG işaretçilerini izler. İlk tarama başlangıcı (SOS) ve dosya sonuna kadar tüm baytlar ortak kısma girer. Önceki başlıklar, renk tabloları ve yön bilgisi özgün haliyle korunur. Görüntü çözümleme ve tekrar kodlama gerekmez. İçerik özeti bildirim ve saklanan nesnelerin ağacını kapsar, dolayısıyla aynı kaynakların iki ayrı bildirim biçimindeki NOP özetleri farklı olabilir.

## Sürümler arası güncelleme (.nopd v1)

Taban ve hedef arşivlerin boyutları ve özetleri sıkıştırılmış `.nop` dosyalarının tamamı üzerinden alınır. Aynı içerikten başka ayarlarla üretilen bir arşiv taban olarak kullanılamayabilir.

| Sıra | Biçim |
|---|---|
| Başlık | `4e 4f 50 44 1a 01`, `uint64 taban_boyu`, 32 bayt taban SHA-256, `uint64 hedef_boyu` |
| Komutlar | `uint8 tür`, `uint32 n`, ardından aşağıda belirtilen alan |
| Hedef özeti | 32 bayt hedef SHA-256 |
| Güncelleme özeti | Önceki tüm `.nopd` baytlarının 32 bayt SHA-256 özeti, ardından dosya sonu |

Tür 0 için takip eden `n` bayt doğrudan hedefe eklenir. Tür 1 için bir `uint64 ofset` okunur, tabandan bu mutlak ofsetten itibaren `n` bayt kopyalanır. Başka tür kabul edilmez. `1 ≤ n ≤ 1 MiB` olmalıdır. Kopyalar için en az 64 bayt gerekir ve aralık tabanın içinde kalmalıdır. İki ardışık tür 0 komutundan ilki 1 MiB uzunluğunda olmalıdır. Komutlar hedef boyu tamamlandığında sona erer ve onu aşamaz. `apply` tabanı ve oluşan yeni arşivi ayrıca NOP okuyucusuyla doğrular.

## Onarım verisi (.nopr v1)

Başlık `4e 4f 50 52 1a 01`, `uint64 N` ve özgün `.nop` dosyasının tamamını kapsayan 32 bayt SHA-256 içerir. `N` sağlam arşivin fiziksel uzunluğudur. Sütun sayısı `C`, parça boyu `K` ve parça sayısı `Q` aşağıdaki gibi türetilir.

```text
C = max(2, ceil(N / 2097152))
K = ceil(N / (32 × C))
N < 65536 ise K = max(K, min(ceil(N / 4), floor(sqrt(16 × N))))
Q = ceil(N / K)
```

Sıfırdan sayılan `i` parçası `i × K` konumunda başlar ve `i mod C` sütununa girer. Parçalar `K` bayttır, son parça daha kısa olabilir. Sütunlar soldan sağa en çok 128 sütunluk gruplara ayrılır. **Her grup için** önce o gruba düşen parçaların artan `i` sırasıyla 32 baytlık SHA-256 özetleri, ardından sütun sırasıyla `K` baytlık XOR değerleri yazılır. Kısa son parça yalnızca XOR hesabı için sağdan sıfırlarla tamamlanır. Sonda önceki bütün `.nopr` baytlarının 32 baytlık SHA-256 özeti vardır. Dosya uzunluğu tam `78 + 32 × Q + C × K` bayttır.

Sağlam bir `.nopr` ile sütun başına bir bozuk veya eksik parça kurtarılabilir. Tek bir kesintisiz bozulmada, konumdan bağımsız kapasite `(C − 1) × K + 1` bayttır. Yalnız sondan kesilmede kapasite `N − (Q − C) × K` bayttır. Aynı sütunda iki bozuk parça, araya bayt eklenmesi veya ötelenmesi bu güvenceye girmez. `repair` çıktı boyutunu, fiziksel özeti ve NOP içeriğini doğruladıktan sonra yeni dosyayı yayımlar.

Her iki yardımcı dosya okuyucusu fiziksel arşiv boyunu, açılmış bayt sınırı `B` ve girdi sınırı `E` için `39 … 46 + 270 × E + B + 5 × floor(B / 1048576)` aralığında tutar. Özetler hata tespitine yarar. Kaynağın kimliğini doğrulamak için güvenilir ayrı bir kanaldan alınan NOP içerik özetiyle `--expect-sha256` kullanılabilir.

<!-- SPDX-License-Identifier: GPL-3.0-only -->
