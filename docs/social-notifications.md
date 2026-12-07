# TikTok-Benachrichtigungen einrichten

## Bot aktualisieren

Nach dem Push unter Windows im Ubuntu-Terminal ausführen:

```bash
cd /home/javiera/rysio
git pull --ff-only origin main
.venv/bin/python -m pip install -r requirements.txt
```

## TikTok

Aktiviere für die Rysio-App **Login Kit (Web)** und **Display API**. Beantrage die Freigabe für `user.info.basic` und `video.list`. Hinterlege in Login Kit genau die unten angegebene HTTPS-Rückrufadresse. Sie muss zur Bot-API weitergeleitet werden. [TikTok Login Kit](https://developers.tiktok.com/docs/en/login-kit-web) · [TikTok Display API](https://developers.tiktok.com/docs/en/display-api-get-started)

In dieselbe `.env` eintragen:

```dotenv
TIKTOK_CLIENT_KEY=
TIKTOK_CLIENT_SECRET=
TIKTOK_REDIRECT_URI=https://api.rysio.app/api/notifications/tiktok/callback
TIKTOK_TOKEN_ENCRYPTION_KEY=
```

Erzeuge den Verschlüsselungsschlüssel einmalig mit dem Python der Bot-Umgebung und übernimm dessen Ausgabe in `TIKTOK_TOKEN_ENCRYPTION_KEY`. Bewahre denselben Schlüssel für spätere Neustarts und Wiederherstellungen auf.

```bash
.venv/bin/python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'
```

## Neustart und Upload

```bash
sudo systemctl restart rysio
```

Lade `i18n.js` und danach `index.html` aus dem Upload-Ordner ins Hauptverzeichnis von `console.rysio.app`. Öffne **Benachrichtigungen → Neue Benachrichtigung**. Der Creator meldet sich für TikTok an und gibt seine öffentlichen Videos frei.
