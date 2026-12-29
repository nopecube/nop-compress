# SPDX-License-Identifier: GPL-3.0-only
"""Language selection shared by the CLI and desktop frontends."""

import os
import tempfile
from contextvars import ContextVar
from pathlib import Path


LANGUAGES = {
    "en": "English", "tr": "Türkçe", "zh": "简体中文", "hi": "हिन्दी",
    "es": "Español", "ar": "العربية", "fr": "Français", "bn": "বাংলা",
    "pt": "Português",
}
explicit_language = ContextVar("nop_explicit_language", default=None)


def _preference():
    code = explicit_language.get() or os.getenv("NOP_LANG")
    return code if code in LANGUAGES else None


def gui_language():
    code = _preference()
    if code:
        return code
    try:
        with (Path.home() / ".nop-language").open("r", encoding="ascii") as src:
            code = src.read(4).removesuffix("\n")
    except (OSError, UnicodeError, RuntimeError):
        return "en"
    return code if code in LANGUAGES else "en"


def set_gui_language(lang):
    if lang not in LANGUAGES:
        raise ValueError(lang)
    path = Path.home() / ".nop-language"
    stage = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with stage:
            stage.write(lang.encode("ascii"))
        os.replace(stage.name, path)
    finally:
        Path(stage.name).unlink(missing_ok=True)


# Columns follow LANGUAGES in order. Command names, option values, paths
# and checksums stay literal so scripts can use the same syntax everywhere.
_TEXT = {
    "grouped": "Grouped files|Gruplanmış dosyalar|分组文件|समूहबद्ध फ़ाइलें|Archivos agrupados|ملفات مجمعة|Fichiers groupés|একত্রিত ফাইল|Arquivos agrupados",
    "intro": "Lossless file and folder archiver|Kayıpsız dosya ve klasör arşivleyicisi|无损文件与文件夹归档工具|फ़ाइलों और फ़ोल्डरों का दोषरहित संपीड़न|Compresión sin pérdida de archivos y carpetas|أرشفة الملفات والمجلدات دون فقدان|Compression sans perte de fichiers et de dossiers|ফাইল ও ফোল্ডারের ক্ষতিহীন সংকোচন|Compressão sem perdas de arquivos e pastas",
    "gui": "Graphical interface|Grafik arayüz|图形界面|ग्राफ़िकल इंटरफ़ेस|Interfaz gráfica|واجهة رسومية|Interface graphique|গ্রাফিক্যাল ইন্টারফেস|Interface gráfica",
    "usage": "usage|kullanım|用法|प्रयोग|uso|الاستخدام|utilisation|ব্যবহার|uso",
    "args": "arguments|argümanlar|参数|तर्क|argumentos|المعاملات|arguments|আর্গুমেন্ট|argumentos",
    "options": "options|seçenekler|选项|विकल्प|opciones|الخيارات|options|বিকল্প|opções",
    "help": "Show help|Yardımı göster|显示帮助|सहायता दिखाएँ|Mostrar ayuda|عرض المساعدة|Afficher l’aide|সাহায্য দেখান|Mostrar ajuda",
    "lang": "Language|Dil|语言|भाषा|Idioma|اللغة|Langue|ভাষা|Idioma",
    "version": "Show version|Sürümü göster|显示版本|संस्करण दिखाएँ|Mostrar versión|عرض الإصدار|Afficher la version|সংস্করণ দেখান|Mostrar versão",
    "source": "Input|Girdi|输入|इनपुट|Entrada|المدخل|Entrée|ইনপুট|Entrada",
    "archive": "Archive|Arşiv|归档|संग्रह|Archivo|الأرشيف|Archive|আর্কাইভ|Arquivo",
    "base": "Base|Eski|原版|पुराना|Base|الأصل|Base|মূল|Base",
    "folder": "Folder|Klasör|文件夹|फ़ोल्डर|Carpeta|المجلد|Dossier|ফোল্ডার|Pasta",
    "path": "Path|Yol|路径|पथ|Ruta|المسار|Chemin|পথ|Caminho",
    "output": "New destination path|Yeni hedef yolu|新目标路径|नया गंतव्य पथ|Nueva ruta de destino|مسار الوجهة الجديدة|Nouveau chemin de destination|নতুন গন্তব্যের পথ|Novo caminho de destino",
    "compress": "Compress a file or folder|Dosyayı veya klasörü sıkıştır|压缩文件或文件夹|फ़ाइल या फ़ोल्डर संपीड़ित करें|Comprimir un archivo o carpeta|ضغط ملف أو مجلد|Compresser un fichier ou un dossier|ফাইল বা ফোল্ডার সংকুচিত করুন|Comprimir um arquivo ou pasta",
    "verify": "Read back and verify|Geri oku ve doğrula|回读并验证|फिर पढ़ें और जाँचें|Volver a leer y verificar|إعادة القراءة والتحقق|Relire et vérifier|পুনরায় পড়ে যাচাই করুন|Reler e verificar",
    "progress": "Show stage progress, time left and size savings on stderr (automatic for terminals)|Aşama ilerlemesini, kalan süreyi ve boyut kazancını stderr üzerinde göster (terminalde otomatik)|在 stderr 显示各阶段进度、剩余时间和空间节省（终端默认显示）|हर चरण की प्रगति, शेष समय और बचत stderr पर दिखाएँ (टर्मिनल में स्वतः)|Mostrar avance por etapa, tiempo restante y ahorro en stderr (automático en terminales)|عرض تقدم المرحلة والوقت المتبقي وتوفير المساحة على stderr (تلقائياً في الطرفية)|Afficher la progression par étape, le temps restant et le gain sur stderr (automatique dans un terminal)|stderr-এ প্রতি ধাপের অগ্রগতি, বাকি সময় ও সাশ্রয় দেখান (টার্মিনালে স্বয়ংক্রিয়)|Mostrar progresso por etapa, tempo restante e economia em stderr (automático no terminal)",
    "no_progress": "Hide live progress|Anlık ilerlemeyi gizle|隐藏实时进度|प्रगति छिपाएँ|Ocultar el progreso|إخفاء التقدم المباشر|Masquer la progression|অগ্রগতি লুকান|Ocultar progresso",
    "stage_prepare": "Preparing|Hazırlanıyor|准备中|तैयारी|Preparando|التحضير|Préparation|প্রস্তুতি|Preparando",
    "stage_compress": "Compressing|Sıkıştırılıyor|压缩中|संपीड़न|Comprimiendo|الضغط|Compression|সংকোচন|Comprimindo",
    "stage_verify": "Verifying|Doğrulanıyor|验证中|सत्यापन|Verificando|التحقق|Vérification|যাচাই|Verificando",
    "stage_extract": "Extracting|Dosyalar çıkarılıyor|正在解压|फ़ाइलें निकाली जा रही हैं|Extrayendo|جارٍ الاستخراج|Extraction|ফাইল বের করা হচ্ছে|Extraindo",
    "stage_recovery": "Repair file|Onarım dosyası|修复文件|मरम्मत फ़ाइल|Archivo de reparación|ملف الإصلاح|Fichier de réparation|মেরামত ফাইল|Arquivo de reparo",
    "stage_trash": "Moving to Trash|Çöpe taşınıyor|移至回收站|कूड़ेदान में भेजना|Enviando a la papelera|النقل إلى السلة|Mise à la corbeille|ট্র্যাশে সরানো|Enviando à lixeira",
    "stage_finish": "Finishing|Sonlandırılıyor|正在完成|अंतिम चरण|Finalizando|الإنهاء|Finalisation|শেষ ধাপ|Finalizando",
    "eta": "Remaining|Kalan|剩余|शेष|Restante|المتبقي|Temps restant|বাকি|Restante",
    "savings": "Savings|Kazanç|节省|बचत|Ahorro|التوفير|Gain|সাশ্রয়|Economia",
    "growth": "Size increase|Boyut artışı|体积增加|आकार वृद्धि|Aumento de tamaño|زيادة الحجم|Augmentation de taille|আকার বৃদ্ধি|Aumento de tamanho",
    "estimating": "Estimating…|Hesaplanıyor…|估算中…|अनुमान लगाया जा रहा है…|Calculando…|جارٍ التقدير…|Estimation…|হিসাব করা হচ্ছে…|Calculando…",
    "encrypt": "Encrypt contents and names|İçeriği ve adları şifrele|加密内容和名称|सामग्री और नाम एन्क्रिप्ट करें|Cifrar contenido y nombres|تشفير المحتوى والأسماء|Chiffrer le contenu et les noms|বিষয়বস্তু ও নাম এনক্রিপ্ট করুন|Criptografar conteúdo e nomes",
    "password": "Password|Parola|密码|पासवर्ड|Contraseña|كلمة المرور|Mot de passe|পাসওয়ার্ড|Senha",
    "confirm_password": "Confirm password|Parolayı doğrula|确认密码|पासवर्ड की पुष्टि करें|Confirmar contraseña|تأكيد كلمة المرور|Confirmer le mot de passe|পাসওয়ার্ড নিশ্চিত করুন|Confirmar senha",
    "bad_password": "Wrong password or damaged encrypted archive|Parola yanlış veya şifreli arşiv hasarlı|密码错误或加密归档已损坏|पासवर्ड गलत है या एन्क्रिप्टेड संग्रह क्षतिग्रस्त है|Contraseña incorrecta o archivo cifrado dañado|كلمة مرور خاطئة أو أرشيف مشفر تالف|Mot de passe erroné ou archive chiffrée endommagée|পাসওয়ার্ড ভুল অথবা এনক্রিপ্ট করা আর্কাইভ ক্ষতিগ্রস্ত|Senha incorreta ou arquivo criptografado danificado",
    "short_password": "Use 12–1024 Unicode characters (NFC)|12–1024 Unicode karakteri kullanın (NFC)|请输入 12–1024 个 Unicode 字符（NFC）|12–1024 यूनिकोड अक्षर लिखें (NFC)|Usa 12–1024 caracteres Unicode (NFC)|استخدم من 12 إلى 1024 حرف يونيكود (NFC)|Utilisez 12 à 1024 caractères Unicode (NFC)|১২–১০২৪টি ইউনিকোড অক্ষর লিখুন (NFC)|Use 12 a 1024 caracteres Unicode (NFC)",
    "mismatch": "Passwords do not match|Parolalar eşleşmiyor|两次输入的密码不一致|पासवर्ड मेल नहीं खाते|Las contraseñas no coinciden|كلمتا المرور غير متطابقتين|Les mots de passe diffèrent|পাসওয়ার্ড দুটি মেলেনি|As senhas não coincidem",
    "trash": "Move originals to Trash after verification|Doğrulamadan sonra asılları çöp kutusuna taşı|验证后将原件移至回收站|जाँच के बाद मूल फ़ाइलें कूड़ेदान में भेजें|Mover originales a la papelera tras verificar|نقل الأصول إلى سلة المحذوفات بعد التحقق|Mettre les originaux à la corbeille après vérification|যাচাই শেষে মূল ফাইল ট্র্যাশে পাঠান|Mover originais para a lixeira após verificar",
    "post_create_error": "Archive saved. A later step failed. Check originals, Trash and repair file.|Arşiv kaydedildi. Sonraki adım başarısız oldu. Asılları, çöp kutusunu ve onarım dosyasını kontrol edin.|归档已保存，后续步骤失败。请检查原件、回收站和修复文件。|संग्रह सहेजा गया। अगला चरण विफल रहा। मूल फ़ाइलें, कूड़ेदान और मरम्मत फ़ाइल जाँचें।|Archivo guardado. Falló un paso posterior. Revisa originales, papelera y archivo de reparación.|حُفظ الأرشيف وفشلت خطوة لاحقة. تحقّق من الأصول وسلة المحذوفات وملف الإصلاح.|Archive enregistrée. Une étape a échoué. Vérifiez les originaux, la corbeille et le fichier de réparation.|আর্কাইভ রাখা হয়েছে। পরবর্তী ধাপ ব্যর্থ। মূল ফাইল, ট্র্যাশ ও মেরামত ফাইল দেখুন।|Arquivo salvo. Uma etapa posterior falhou. Confira originais, lixeira e arquivo de reparo.",
    "recovery_copy": "Create a repair file|Onarım dosyası oluştur|创建修复文件|मरम्मत फ़ाइल बनाएँ|Crear archivo de reparación|إنشاء ملف إصلاح|Créer un fichier de réparation|মেরামত ফাইল তৈরি করুন|Criar arquivo de reparo",
    "password_stdin": "Read one password line from a pipe (UTF-8)|Parolayı borudan tek satır olarak oku (UTF-8)|从管道读取一行密码（UTF-8）|पाइप से पासवर्ड की एक पंक्ति पढ़ें (UTF-8)|Leer una línea de contraseña de una tubería (UTF-8)|قراءة سطر كلمة المرور من قناة الإدخال (UTF-8)|Lire le mot de passe sur une ligne via un tube (UTF-8)|পাইপ থেকে পাসওয়ার্ডের একটি লাইন পড়ুন (UTF-8)|Ler uma linha de senha via pipe (UTF-8)",
    "hidden_input": "Use a terminal with hidden input or --password-stdin|Girişi gizleyen bir terminal veya --password-stdin kullanın|请使用支持隐藏输入的终端或 --password-stdin|छिपे इनपुट वाला टर्मिनल या --password-stdin उपयोग करें|Usa un terminal con entrada oculta o --password-stdin|استخدم طرفية تخفي الإدخال أو --password-stdin|Utilisez un terminal à saisie masquée ou --password-stdin|গোপন ইনপুটের টার্মিনাল বা --password-stdin ব্যবহার করুন|Use um terminal com entrada oculta ou --password-stdin",
    "listing_limit": "Encrypted listing exceeds the memory limit|Şifreli liste bellek sınırını aştı|加密列表超出内存上限|एन्क्रिप्टेड सूची स्मृति सीमा से बड़ी है|La lista cifrada excede el límite de memoria|تجاوزت القائمة المشفرة حد الذاكرة|La liste chiffrée dépasse la limite mémoire|এনক্রিপ্ট করা তালিকা মেমরির সীমা ছাড়িয়েছে|A lista criptografada excede o limite de memória",
    "mode": "Mode (default balanced)|Mod (varsayılan balanced)|模式（默认 balanced）|मोड (डिफ़ॉल्ट balanced)|Modo (por defecto balanced)|الوضع (الافتراضي balanced)|Mode (par défaut balanced)|মোড (ডিফল্ট balanced)|Modo (padrão balanced)",
    "workers": "Threads in fast/balanced/max/hybrid mode (auto)|fast/balanced/max/hybrid modunda iş parçacığı sayısı (otomatik)|fast/balanced/max/hybrid 模式线程数（自动）|fast/balanced/max/hybrid मोड में थ्रेड (स्वचालित)|Hilos en modo fast/balanced/max/hybrid (automático)|عدد الخيوط في وضع fast/balanced/max/hybrid (تلقائي)|Threads en mode fast/balanced/max/hybrid (auto)|fast/balanced/max/hybrid মোডে থ্রেড (স্বয়ংক্রিয়)|Threads no modo fast/balanced/max/hybrid (automático)",
    "extract": "Extract to a new destination|Yeni hedefe çıkar|解压到新位置|नए स्थान पर निकालें|Extraer a un nuevo destino|استخراج إلى وجهة جديدة|Extraire vers une nouvelle destination|নতুন গন্তব্যে বের করুন|Extrair para um novo destino",
    "only": "Restore one listed path|Listedeki tek yolu geri al|仅还原一个列出的路径|सूची का एक पथ बहाल करें|Restaurar una ruta de la lista|استعادة مسار واحد من القائمة|Restaurer un chemin de la liste|তালিকার একটি পথ পুনরুদ্ধার করুন|Restaurar um caminho listado",
    "indexed": "Verify and extract one file via .nopi|.nopi ile tek dosyayı doğrula ve çıkar|通过 .nopi 验证并解压单个文件|.nopi से एक फ़ाइल जाँचें और निकालें|Verificar y extraer un archivo con .nopi|التحقق من ملف واحد واستخراجه عبر .nopi|Vérifier et extraire un fichier via .nopi|.nopi দিয়ে একটি ফাইল যাচাই করে বের করুন|Verificar e extrair um arquivo com .nopi",
    "index": "Verify and create an index (.nopi)|Doğrula ve dizin oluştur (.nopi)|验证并建立索引 (.nopi)|जाँचें और सूचकांक बनाएँ (.nopi)|Verificar y crear un índice (.nopi)|التحقق وإنشاء فهرس (.nopi)|Vérifier et créer un index (.nopi)|যাচাই করে সূচি তৈরি করুন (.nopi)|Verificar e criar um índice (.nopi)",
    "protect": "Create recovery data (.nopr)|Onarım verisi oluştur (.nopr)|创建恢复数据 (.nopr)|मरम्मत डेटा बनाएँ (.nopr)|Crear datos de recuperación (.nopr)|إنشاء بيانات الاسترداد (.nopr)|Créer les données de réparation (.nopr)|পুনরুদ্ধার তথ্য তৈরি করুন (.nopr)|Criar dados de recuperação (.nopr)",
    "repair": "Repair a damaged archive using .nopr|.nopr ile hasarlı arşivi onar|用 .nopr 修复受损归档|.nopr से क्षतिग्रस्त संग्रह सुधारें|Reparar un archivo dañado con .nopr|إصلاح أرشيف تالف باستخدام .nopr|Réparer une archive endommagée via .nopr|.nopr দিয়ে ক্ষতিগ্রস্ত আর্কাইভ মেরামত করুন|Reparar arquivo danificado com .nopr",
    "diff": "Create a patch between archives (.nopd)|İki arşivden güncelleme oluştur (.nopd)|从两个归档生成补丁 (.nopd)|दो संग्रहों से पैच बनाएँ (.nopd)|Crear un parche entre archivos (.nopd)|إنشاء تحديث بين أرشيفين (.nopd)|Créer un correctif entre archives (.nopd)|দুটি আর্কাইভ থেকে প্যাচ তৈরি করুন (.nopd)|Criar atualização entre arquivos (.nopd)",
    "apply": "Apply .nopd to create a new archive|.nopd ile yeni arşivi oluştur|应用 .nopd 生成新归档|.nopd लगाकर नया संग्रह बनाएँ|Aplicar .nopd para crear un archivo|تطبيق .nopd لإنشاء أرشيف جديد|Appliquer .nopd pour créer une archive|.nopd দিয়ে নতুন আর্কাইভ তৈরি করুন|Aplicar .nopd para criar novo arquivo",
    "media": "Manage phone media backups|Telefon medya yedeklerini yönet|管理手机媒体备份|फ़ोन मीडिया बैकअप प्रबंधित करें|Gestionar copias del móvil|إدارة نسخ وسائط الهاتف|Gérer les sauvegardes du téléphone|ফোনের মিডিয়া ব্যাকআপ পরিচালনা করুন|Gerenciar backups de mídia do celular",
    "scan": "Find identical copies|Birebir kopyaları bul|查找相同副本|समान प्रतियाँ ढूँढें|Buscar copias idénticas|البحث عن نسخ متطابقة|Rechercher les doublons|অভিন্ন কপি খুঁজুন|Localizar cópias idênticas",
    "backup": "Store duplicates once and verify|Kopyaları bir kez sakla ve doğrula|去重备份并验证|प्रतियाँ एक बार रखें और जाँचें|Guardar duplicados una vez y verificar|حفظ المكررات مرة واحدة والتحقق|Stocker les doublons une seule fois et vérifier|কপি একবার রেখে যাচাই করুন|Armazenar duplicatas uma vez e verificar",
    "photos": "Share matching JPEG image data|Eşleşen JPEG görüntü verisini paylaş|共享相同的 JPEG 图像数据|समान JPEG छवि डेटा साझा करें|Compartir datos JPEG idénticos|مشاركة بيانات صور JPEG المتطابقة|Mutualiser les données JPEG identiques|অভিন্ন JPEG তথ্য ভাগ করুন|Compartilhar dados JPEG idênticos",
    "restore": "Restore original media paths|Özgün medya yollarını geri yükle|还原原始媒体路径|मूल मीडिया पथ बहाल करें|Restaurar rutas originales|استعادة مسارات الوسائط الأصلية|Restaurer les chemins d’origine|মিডিয়ার মূল পথ ফিরিয়ে আনুন|Restaurar caminhos originais",
    "test": "Verify archive integrity|Arşiv bütünlüğünü doğrula|验证归档完整性|संग्रह की अखंडता जाँचें|Verificar integridad del archivo|التحقق من سلامة الأرشيف|Vérifier l’intégrité de l’archive|আর্কাইভের অখণ্ডতা যাচাই করুন|Verificar integridade do arquivo",
    "list": "Verify and list paths and sizes|Doğrula, yolları ve boyutları listele|验证并列出路径和大小|जाँचें और पथ व आकार दिखाएँ|Verificar y mostrar rutas y tamaños|التحقق وعرض المسارات والأحجام|Vérifier et afficher les chemins et tailles|যাচাই করে পথ ও আকার দেখান|Verificar e listar caminhos e tamanhos",
    "stats": "Show sizes and block methods|Boyutları ve blok yöntemlerini göster|显示大小及块编码方法|आकार और ब्लॉक विधियाँ दिखाएँ|Mostrar tamaños y métodos de bloques|عرض الأحجام وطرق ترميز الكتل|Afficher les tailles et méthodes par bloc|আকার ও ব্লক পদ্ধতি দেখান|Mostrar tamanhos e métodos por bloco",
    "max_bytes": "Maximum decoded bytes|Açılmış bayt sınırı|解压字节数上限|निष्कर्षण की बाइट सीमा|Límite de bytes extraídos|الحد الأقصى للبايتات المستخرجة|Limite en octets décompressés|খোলার পর বাইটের সীমা|Limite de bytes extraídos",
    "max_entries": "Maximum files and folders|Dosya ve klasör sınırı|文件和文件夹总数上限|फ़ाइल और फ़ोल्डर सीमा|Límite de archivos y carpetas|الحد الأقصى للملفات والمجلدات|Limite de fichiers et de dossiers|ফাইল ও ফোল্ডারের সীমা|Limite de arquivos e pastas",
    "format": "Archive format|Arşiv biçimi|归档格式|संग्रह प्रारूप|Formato de archivo|صيغة الأرشيف|Format d’archive|আর্কাইভ বিন্যাস|Formato do arquivo",
    "expected": "Trusted NOP content digest|Güvenilir NOP içerik özeti|可信 NOP 内容摘要|विश्वसनीय NOP सामग्री हैश|Huella fiable del contenido NOP|بصمة موثوقة لمحتوى NOP|Empreinte de confiance du contenu NOP|বিশ্বস্ত NOP বিষয়বস্তুর হ্যাশ|Hash confiável do conteúdo NOP",
    "verified": "Archive and SHA-256 verified|Arşiv ve SHA-256 doğrulandı|归档及 SHA-256 验证通过|संग्रह और SHA-256 सत्यापित|Archivo y SHA-256 verificados|تم التحقق من الأرشيف و SHA-256|Archive et SHA-256 vérifiés|আর্কাইভ ও SHA-256 যাচাই সম্পন্ন|Arquivo e SHA-256 verificados",
    "checked": "Selected file verified|Seçili dosya doğrulandı|所选文件验证通过|चुनी फ़ाइल सत्यापित|Archivo seleccionado verificado|تم التحقق من الملف المحدد|Fichier sélectionné vérifié|নির্বাচিত ফাইল যাচাই সম্পন্ন|Arquivo selecionado verificado",
    "done": "Done|Tamamlandı|完成|पूर्ण|Finalizado|تم|Terminé|সম্পন্ন|Concluído",
    "burst": "Repairable continuous damage|Onarılabilir kesintisiz hasar|可修复的连续损坏|सुधार योग्य लगातार क्षति|Daño continuo reparable|التلف المتصل القابل للإصلاح|Dommage continu réparable|মেরামতযোগ্য একটানা ক্ষতি|Dano contínuo reparável",
    "tail": "Repairable truncation at end|Onarılabilir sondan eksilme|可修复的尾部缺失|सुधार योग्य अंतिम कटाव|Truncamiento final reparable|البتر القابل للإصلاح في النهاية|Troncature finale réparable|শেষে পুনরুদ্ধারযোগ্য ঘাটতি|Truncamento final reparável",
    "fixed": "Repaired chunks|Onarılan parçalar|已修复片段|सुधारे गए खंड|Fragmentos reparados|الأجزاء المُصلحة|Segments réparés|মেরামত করা খণ্ড|Trechos reparados",
    "reused": "Reused from base|Eskiden alınan|复用原版|मूल से पुनः उपयोग|Reutilizado de la base|المعاد استخدامه من الأصل|Réutilisé de la base|মূল থেকে পুনর্ব্যবহৃত|Reutilizado da base",
    "send": "Send the full .nop to save space.|Yer kazanmak için tüm .nop dosyasını gönderin.|直接发送完整 .nop 可节省空间。|स्थान बचाने के लिए पूरा .nop भेजें।|Envía el .nop completo para ahorrar espacio.|أرسل ملف .nop الكامل لتوفير المساحة.|Envoyez le .nop complet pour gagner de la place.|জায়গা বাঁচাতে সম্পূর্ণ .nop পাঠান।|Envie o .nop completo para economizar espaço.",
    "files": "Files|Dosyalar|文件|फ़ाइलें|Archivos|الملفات|Fichiers|ফাইল|Arquivos",
    "copies": "Extra copies|Fazladan kopyalar|重复副本|अतिरिक्त प्रतियाँ|Copias adicionales|النسخ الزائدة|Doublons|অতিরিক্ত কপি|Cópias extras",
    "shared_images": "JPEG groups and shared data|JPEG grupları ve ortak veriler|JPEG 组及共享数据|JPEG समूह और साझा डेटा|Grupos JPEG y datos comunes|مجموعات JPEG والبيانات المشتركة|Groupes JPEG et données communes|JPEG দল ও অভিন্ন তথ্য|Grupos JPEG e dados comuns",
    "bytes": "bytes|bayt|字节|बाइट|bytes|بايت|octets|বাইট|bytes",
    "blocks": "Blocks|Bloklar|块|ब्लॉक|Bloques|الكتل|Blocs|ব্লক|Blocos",
    "content": "Content|İçerik|内容|सामग्री|Contenido|المحتوى|Contenu|বিষয়বস্তু|Conteúdo",
    "read": "Read|Okunan|读取|पढ़ा|Leído|المقروء|Lu|পঠিত|Lido",
    "raw": "Raw|Ham|原始|कच्चा|Sin comprimir|خام|Brut|অসংকুচিত|Sem compressão",
    "numeric": "Numeric model|Sayısal model|数值模型|संख्यात्मक मॉडल|Modelo numérico|نموذج عددي|Modèle numérique|সংখ্যার মডেল|Modelo numérico",
    "motif": "Motif|Motif|重复模式|पैटर्न|Patrón|نمط|Motif|প্যাটার্ন|Padrão",
    "table": "Table|Tablo|表格|तालिका|Tabla|جدول|Tableau|সারণী|Tabela",
    "delta": "Difference ladder|Fark basamakları|差分阶梯|अंतर के स्तर|Niveles de diferencias|مستويات الفروق|Différences successives|পার্থক্যের ধাপ|Níveis de diferenças",
    "records": "Binary records|İkili kayıtlar|二进制记录|बाइनरी रिकॉर्ड|Registros binarios|سجلات ثنائية|Enregistrements binaires|বাইনারি রেকর্ড|Registros binários",
    "json": "JSON digits and hex|JSON rakamları ve onaltılık değerler|JSON 数字和十六进制|JSON अंक और हेक्स|Dígitos JSON y hexadecimales|أرقام JSON وقيم سداسية عشرية|Chiffres JSON et hexadécimaux|JSON অঙ্ক ও হেক্স|Dígitos JSON e hexadecimais",
    "compatible": "Write for NOP 1.4 readers|NOP 1.4 ile açılabilen arşiv yaz|兼容 NOP 1.4 解压|NOP 1.4 के लिए संग्रह बनाएँ|Compatible con NOP 1.4|متوافق مع NOP 1.4|Compatible avec NOP 1.4|NOP 1.4-এর সাথে সামঞ্জস্যপূর্ণ|Compatível com NOP 1.4",
    "embedded": "Embedded Base64|Gömülü Base64|嵌入 Base64|अंतर्निहित Base64|Base64 integrado|Base64 مضمن|Base64 intégré|এম্বেড করা Base64|Base64 incorporado",
    "match": "Base64 match|Base64 eşleştirmesi|Base64 匹配|Base64 मिलान|Coincidencia Base64|مطابقة Base64|Correspondance Base64|Base64 মিল|Correspondência Base64",
    "chunks": "Shared chunks|Ortak parçalar|共享片段|साझा खंड|Fragmentos compartidos|أجزاء مشتركة|Segments partagés|অভিন্ন খণ্ড|Trechos compartilhados",
    "difference": "Block difference|Blok farkı|块差异|ब्लॉक अंतर|Diferencia entre bloques|فرق الكتل|Différence entre blocs|ব্লকের পার্থক্য|Diferença entre blocos",
    "copy": "Exact copy|Tam kopya|完整副本|सटीक प्रति|Copia exacta|نسخة مطابقة|Copie exacte|হুবহু কপি|Cópia exata",
    "cancelled": "Cancelled|İşlem iptal edildi|已取消|रद्द|Cancelado|أُلغي|Annulé|বাতিল|Cancelado",
    "exists": "Destination exists. Choose a new path with -o.|Hedef zaten var. -o ile yeni bir yol seçin.|目标已存在。用 -o 指定新路径。|गंतव्य मौजूद है। -o से नया पथ चुनें।|El destino existe. Elige otra ruta con -o.|الوجهة موجودة. اختر مساراً جديداً باستخدام -o.|La destination existe. Choisissez un autre chemin avec -o.|গন্তব্যটি আছে। -o দিয়ে নতুন পথ বেছে নিন।|O destino existe. Escolha outro caminho com -o.",
    "need_only": "Select one file with --only|--only ile tek dosya seçin|请用 --only 选择单个文件|--only से एक फ़ाइल चुनें|Elige un archivo con --only|اختر ملفاً واحداً باستخدام --only|Sélectionnez un fichier avec --only|--only দিয়ে একটি ফাইল বাছুন|Escolha um arquivo com --only",
    "invalid": "Invalid arguments|Geçersiz argümanlar|参数无效|अमान्य तर्क|Argumentos no válidos|معاملات غير صالحة|Arguments invalides|অবৈধ আর্গুমেন্ট|Argumentos inválidos",
    "failed": "Operation failed|İşlem başarısız|操作失败|कार्य विफल|Operación fallida|فشلت العملية|Échec de l’opération|কাজ ব্যর্থ|Falha na operação",
    "missing": "Path not found|Yol bulunamadı|找不到路径|पथ नहीं मिला|Ruta no encontrada|المسار غير موجود|Chemin introuvable|পথ পাওয়া যায়নি|Caminho não encontrado",
    "denied": "Access denied|Erişim reddedildi|拒绝访问|पहुँच अस्वीकृत|Acceso denegado|رُفض الوصول|Accès refusé|অনুমতি নেই|Acesso negado",
    "skip_links": "Skip links inside folders; keep originals (NOP only)|Klasör içindeki bağlantıları atla; kaynakları koru (yalnız NOP)|跳过文件夹内的链接并保留原文件（仅 NOP）|फ़ोल्डर के अंदर लिंक छोड़ें; मूल फ़ाइलें रखें (केवल NOP)|Omitir enlaces dentro de carpetas y conservar originales (solo NOP)|تخطي الروابط داخل المجلدات والاحتفاظ بالأصول (NOP فقط)|Ignorer les liens dans les dossiers et conserver les originaux (NOP uniquement)|ফোল্ডারের ভেতরের লিংক বাদ দিন; মূল ফাইল রাখুন (শুধু NOP)|Ignorar links dentro das pastas e manter os originais (somente NOP)",
    "skipped_links": "Skipped links|Atlanan bağlantılar|已跳过的链接|छोड़े गए लिंक|Enlaces omitidos|الروابط المتخطاة|Liens ignorés|বাদ দেওয়া লিংক|Links ignorados",
    "source_link": "A link cannot be archived. Select its local file or skip links inside folders.|Bağlantı arşivlenemiyor. Yerel dosyasını seçin veya klasör içindeki bağlantıları atlayın.|无法归档链接。请选择本地文件或跳过文件夹内的链接。|लिंक संग्रहीत नहीं किया जा सकता। उसकी स्थानीय फ़ाइल चुनें या फ़ोल्डर के अंदर लिंक छोड़ें।|No se puede archivar un enlace. Selecciona su archivo local u omite los enlaces dentro de las carpetas.|لا يمكن أرشفة الرابط. اختر ملفه المحلي أو تخط الروابط داخل المجلدات.|Un lien ne peut pas être archivé. Sélectionnez son fichier local ou ignorez les liens dans les dossiers.|লিংক আর্কাইভ করা যায় না। এর স্থানীয় ফাইল বাছুন বা ফোল্ডারের ভেতরের লিংক বাদ দিন।|Não é possível arquivar um link. Selecione seu arquivo local ou ignore links dentro das pastas.",
    "source_offline": "Download this file to the device before archiving it.|Arşivlemeden önce bu dosyayı cihaza indirin.|请先将此文件下载到设备，再进行归档。|संग्रह बनाने से पहले यह फ़ाइल डिवाइस पर डाउनलोड करें।|Descarga este archivo al dispositivo antes de archivarlo.|نزّل هذا الملف إلى الجهاز قبل أرشفته.|Téléchargez ce fichier sur l’appareil avant de l’archiver.|আর্কাইভ করার আগে এই ফাইলটি ডিভাইসে ডাউনলোড করুন।|Baixe este arquivo para o dispositivo antes de arquivá-lo.",
    "skip_links_trash": "Skipping links cannot be combined with moving originals to Trash.|Bağlantıları atlarken kaynaklar çöpe taşınamaz.|跳过链接时不能将原文件移到回收站。|लिंक छोड़ते समय मूल फ़ाइलों को कूड़ेदान में नहीं भेजा जा सकता।|No se pueden omitir enlaces y mover los originales a la papelera a la vez.|لا يمكن تخطي الروابط مع نقل الأصول إلى سلة المهملات.|Impossible d’ignorer les liens et de déplacer les originaux dans la corbeille.|লিংক বাদ দেওয়ার সঙ্গে মূল ফাইল ট্র্যাশে পাঠানো যায় না।|Não é possível ignorar links e mover os originais para a Lixeira ao mesmo tempo.",
}


_TEXT = {key: row.split("|") for key, row in _TEXT.items()}
_TEXT["follow_links"] = "Follow directory links whose targets stay inside selected folders (Windows NOP)|Hedefi seçili klasörlerin içinde kalan dizin bağlantılarını izle (Windows NOP)|跟随目标仍在所选文件夹内的目录链接（Windows NOP）|चुने हुए फ़ोल्डर के अंदर लक्ष्य वाले निर्देशिका लिंक का अनुसरण करें (Windows NOP)|Seguir enlaces de directorios con destino dentro de las carpetas seleccionadas (Windows NOP)|اتباع روابط المجلدات التي تبقى أهدافها داخل المجلدات المحددة (Windows NOP)|Suivre les liens de dossiers dont la cible reste dans les dossiers sélectionnés (Windows NOP)|নির্বাচিত ফোল্ডারের ভেতরের ডিরেক্টরি লিংক অনুসরণ করুন (Windows NOP)|Seguir links de diretórios com destino dentro das pastas selecionadas (Windows NOP)".split("|")
_TEXT["followed_links"] = "Included directory links|İçeriği eklenen dizin bağlantıları|已包含的目录链接|शामिल निर्देशिका लिंक|Enlaces de directorios incluidos|روابط المجلدات المضمنة|Liens de dossiers inclus|অন্তর্ভুক্ত ডিরেক্টরি লিংক|Links de diretórios incluídos".split("|")
_COLUMNS = {lang: n for n, lang in enumerate(LANGUAGES)}


def text(key, lang=None):
    return _TEXT[key][_COLUMNS[lang or _preference() or "en"]]


def error_message(exc, lang=None):
    from nop_archive import PostCreateError, SourcePathError
    from nop_crypto import AuthenticationError

    key = "failed"
    if isinstance(exc, AuthenticationError):
        return text("bad_password", lang)
    if isinstance(exc, SourcePathError):
        message = text("source_link" if exc.reason == "link" else "source_offline", lang)
        return message + ("\n" + exc.source_path if exc.source_path else "")
    if str(exc) == "Skipping links cannot be combined with moving originals to Trash":
        return text("skip_links_trash", lang)
    if isinstance(exc, PostCreateError):
        key = "post_create_error"
    elif isinstance(exc, FileExistsError):
        key = "exists"
    elif isinstance(exc, PermissionError):
        key = "denied"
    elif isinstance(exc, FileNotFoundError):
        key = "missing"
    return f"{text(key, lang)} ({exc})"
