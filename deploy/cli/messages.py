import os

LANGUAGES = ("en", "ro", "de", "fr", "es", "it")
INDEX = 0


def language(lang=None):
    global INDEX
    if not lang:
        lang = next((os.environ[k] for k in ("DUAVIA_LANG", "LC_ALL", "LC_MESSAGES", "LANG") if os.getenv(k)), "en")
    code = lang[:2].lower()
    INDEX = LANGUAGES.index(code) if code in LANGUAGES else 0


def msg(key):
    return MESSAGES[key][INDEX]


MESSAGES = {
    "troubleshooting": ("en/getting-started/troubleshooting", "ro/instalare/erori-frecvente",
                        "de/installation/fehlerbehebung", "fr/installation/depannage",
                        "es/instalacion/errores-frecuentes", "it/installazione/errori-frequenti"),
    "connector": ("Event processing, retries and delivery", "Procesare, reluări și livrare",
                  "Ereignisverarbeitung, Wiederholungen und Zustellung", "Traitement, reprises et livraison",
                  "Procesamiento, reintentos y entrega", "Elaborazione, nuovi tentativi e consegna"),
    "protect": ("Keep the original master key and matching backup offline. Stop writes and automatic restarts.",
                "Păstrează offline cheia principală și copia aferentă. Oprește scrierile și repornirile automate.",
                "Bisherigen Hauptschlüssel und Sicherung offline aufbewahren. Schreibzugriffe und automatische Neustarts stoppen.",
                "Conservez la clé principale et la sauvegarde hors ligne. Arrêtez les écritures et les redémarrages automatiques.",
                "Guarde la clave maestra y la copia sin conexión. Detenga las escrituras y los reinicios automáticos.",
                "Conserva offline la chiave principale e il backup. Ferma le scritture e i riavvii automatici."),
    "rotation": ("Rotation pending. Preserve master and rotation, then retry duavia rotate-key.",
                 "Rotație în curs. Păstrează fișierele master și rotation și reia duavia rotate-key.",
                 "Rotation ausstehend. master und rotation aufbewahren und duavia rotate-key erneut ausführen.",
                 "Rotation en attente. Conservez master et rotation puis relancez duavia rotate-key.",
                 "Rotación pendiente. Conserve master y rotation y repita duavia rotate-key.",
                 "Rotazione in corso. Conserva master e rotation e ripeti duavia rotate-key."),
    "required_pause": ("Exclusive access and duavia pause required", "Sunt necesare exclusivitate și duavia pause",
                       "Exklusiver Zugriff und duavia pause erforderlich", "Accès exclusif et duavia pause requis",
                       "Se requieren acceso exclusivo y duavia pause", "Sono necessari accesso esclusivo e duavia pause"),
    "missing": ("Required", "Necesar", "Erforderlich", "Requis", "Se necesita", "Richiesto"),
    "space": ("Free space", "Spațiu liber", "Freier Speicher", "Espace libre", "Espacio libre", "Spazio libero"),
    "private": ("Private directory required", "Director privat obligatoriu", "Privates Verzeichnis erforderlich",
                "Dossier privé requis", "Se requiere un directorio privado", "È richiesta una cartella privata"),
    "mode": ("Installation mode", "Mod de instalare", "Installationsmodus", "Mode d’installation",
             "Modo de instalación", "Modalità di installazione"),
    "unsupported": ("Unsupported host", "Gazdă incompatibilă", "Nicht unterstützter Host",
                    "Hôte incompatible", "Host incompatible", "Host non supportato"),
    "confirm": ("Type the action to confirm", "Scrie acțiunea pentru a confirma",
                "Zur Bestätigung den Befehl eingeben", "Saisissez l’action pour confirmer",
                "Escriba la acción para confirmar", "Digita l’azione per confermare"),
    "cancel": ("Cancelled", "Anulat", "Abgebrochen", "Annulé", "Cancelado", "Annullato"),
    "token": ("Single-use token valid for 15 minutes", "Token unic valabil 15 minute",
              "Einmaltoken für 15 Minuten", "Jeton à usage unique valable 15 minutes",
              "Token de un solo uso válido 15 minutos", "Token monouso valido per 15 minuti"),
    "fingerprint": ("Certificate fingerprint", "Amprenta certificatului", "Zertifikat-Fingerabdruck",
                    "Empreinte du certificat", "Huella del certificado", "Impronta del certificato"),
    "user": ("MySQL user", "Utilizator MySQL", "MySQL-Benutzer", "Utilisateur MySQL",
             "Usuario MySQL", "Utente MySQL"),
    "password": ("Password", "Parolă", "Passwort", "Mot de passe", "Contraseña", "Password"),
    "host": ("MySQL host or Unix socket", "Gazdă MySQL sau socket Unix", "MySQL-Host oder Unix-Socket",
             "Hôte MySQL ou socket Unix", "Servidor MySQL o socket Unix", "Host MySQL o socket Unix"),
    "database": ("Database", "Bază de date", "Datenbank", "Base de données", "Base de datos", "Database"),
    "ca": ("MySQL CA file", "Fișier CA MySQL", "MySQL-CA-Datei", "Fichier CA MySQL", "Archivo CA MySQL", "File CA MySQL"),
    "stop": ("Stop all source writes and coordinate a matching monolith backup before continuing.",
             "Oprește scrierile sursă și coordonează o copie corespunzătoare a monolitului înainte de a continua.",
             "Vor dem Fortfahren Quellschreibvorgänge stoppen und ein passendes Monolith-Backup koordinieren.",
             "Arrêtez les écritures et coordonnez une sauvegarde correspondante du monolithe avant de poursuivre.",
             "Detenga las escrituras y coordine una copia correspondiente del monolito antes de continuar.",
             "Ferma le scritture e coordina un backup corrispondente del monolite prima di continuare."),
    "invalid": ("Incompatible backup or key", "Copie sau cheie incompatibilă", "Inkompatibles Backup oder Schlüssel",
                "Sauvegarde ou clé incompatible", "Copia o clave incompatible", "Backup o chiave incompatibile"),
    "busy": ("Port unavailable", "Port indisponibil", "Port nicht verfügbar", "Port indisponible",
             "Puerto no disponible", "Porta non disponibile"),
    "offline": ("Service unavailable", "Serviciu indisponibil", "Dienst nicht verfügbar",
                "Service indisponible", "Servicio no disponible", "Servizio non disponibile"),
    "reconcile": ("Reconcile before resuming.", "Reconciliază înainte de reluare.", "Vor dem Fortsetzen abgleichen.",
                  "Réconciliez avant de reprendre.", "Reconcilie antes de reanudar.", "Riconcilia prima di riprendere."),
    "interactive": ("Interactive terminal required", "Este necesar un terminal interactiv", "Interaktives Terminal erforderlich",
                    "Terminal interactif requis", "Se requiere terminal interactivo", "Terminale interattivo richiesto")
}
