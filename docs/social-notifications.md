# Instagram- und TikTok-Benachrichtigungen einrichten

## Bot aktualisieren

Nach dem Push unter Windows im Ubuntu-Terminal ausführen:

```bash
cd /home/javiera/rysio
git pull --ff-only origin main
.venv/bin/python -m pip install -r requirements.txt
```

## Instagram

Rysio nutzt Meta Business Discovery. Richte eine Meta-App mit Instagram API und Facebook Login ein und verknüpfe dein professionelles Instagram-Konto mit einer Facebook-Seite. Erzeuge für das abfragende Konto ein Facebook-User-Access-Token mit `instagram_basic`, `instagram_manage_insights` und `pages_read_engagement`. Meta dokumentiert zusätzliche Berechtigungen bei über Business Manager vergebenen Seitenrollen. Die Konto-ID ist die numerische Instagram-ID des **abfragenden** Kontos. Benutzer wählen das Zielprofil in der Console per `@name`. [Meta-Berechtigungen für Business Discovery](https://developers.facebook.com/documentation/instagram-platform/instagram-graph-api/reference/ig-user/business_discovery)

In `/home/javiera/rysio/.env` eintragen:

```dotenv
INSTAGRAM_BUSINESS_ACCOUNT_ID=
INSTAGRAM_ACCESS_TOKEN=
INSTAGRAM_GRAPH_VERSION=v27.0
```

Wenn das konfigurierte Meta-Token abläuft, erneuere es und starte Rysio neu.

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

Lade `i18n.js` und danach `index.html` aus dem Upload-Ordner ins Hauptverzeichnis von `console.rysio.app`. Öffne **Benachrichtigungen → Neue Benachrichtigung**. Der Creator meldet sich für TikTok an und gibt seine öffentlichen Videos frei. Für Instagram genügt nach der zentralen Meta-Einrichtung der Profilname eines öffentlichen Creator- oder Business-Kontos.
