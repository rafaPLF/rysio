from __future__ import annotations


def render_logs_viewer_page(api_base_url: str = "") -> str:
    api_base_url = api_base_url.replace("&", "&amp;").replace('"', "&quot;")
    api_base_url_js = api_base_url.replace("\\", "\\\\").replace("`", "\\`")
    return f"""<!DOCTYPE html>
<html lang="de">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Rysio Control Panel</title>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Space+Grotesk:wght@400;500;700&display=swap" rel="stylesheet">
  <style>
    :root {{
      color-scheme: dark;
      --bg: #2d333b;
      --panel: rgba(52, 59, 68, 0.9);
      --panel-strong: rgba(58, 66, 77, 0.96);
      --panel-soft: rgba(53, 60, 70, 0.92);
      --text: #f7fbff;
      --muted: #c5d3e4;
      --accent: #8fd8ff;
      --accent-soft: rgba(143, 216, 255, 0.16);
      --brand: #5b88ff;
      --brand-soft: #72acff;
      --green: #7bf0c3;
      --yellow: #ffd779;
      --danger: #ff8585;
      --border: rgba(255, 255, 255, 0.08);
      --shadow: 0 20px 50px rgba(0, 0, 0, 0.16);
      --radius: 22px;
    }}

    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      min-height: 100vh;
      font-family: "Space Grotesk", sans-serif;
      color: var(--text);
      background:
        radial-gradient(circle at top left, rgba(122, 220, 255, 0.12), transparent 22%),
        radial-gradient(circle at top right, rgba(91, 136, 255, 0.12), transparent 20%),
        linear-gradient(180deg, #2d333b 0%, #313841 100%);
    }}
    body.notice-open {{ overflow: hidden; }}

    .notice-overlay {{
      position: fixed; inset: 0; z-index: 120;
      display: flex; align-items: center; justify-content: center; padding: 20px;
      background: rgba(8, 12, 20, 0.72); backdrop-filter: blur(10px);
    }}
    .notice-overlay.hidden {{ display: none; }}
    .notice-modal {{
      width: min(560px, 100%);
      padding: 28px;
      border-radius: 28px;
      border: 1px solid rgba(255, 255, 255, 0.12);
      background: linear-gradient(180deg, rgba(52, 59, 68, 0.98), rgba(45, 51, 59, 0.98));
      box-shadow: 0 28px 80px rgba(0, 0, 0, 0.34);
    }}
    .notice-kicker {{
      display: inline-flex; align-items: center; padding: 8px 12px; border-radius: 999px;
      background: rgba(143, 216, 255, 0.12); border: 1px solid rgba(143, 216, 255, 0.22);
      color: #dff5ff; font-size: 0.84rem; font-weight: 700; letter-spacing: 0.04em; text-transform: uppercase;
    }}
    .notice-modal h2 {{
      margin: 16px 0 12px; font-size: clamp(2rem, 4vw, 2.8rem); line-height: 0.98; letter-spacing: -0.05em;
    }}
    .notice-copy {{ margin: 0; color: var(--muted); line-height: 1.7; }}
    .notice-points {{ margin: 18px 0 0; padding-left: 18px; color: var(--muted); line-height: 1.75; }}
    .notice-actions {{ display: flex; gap: 12px; flex-wrap: wrap; margin-top: 22px; }}
    .notice-button, .notice-secondary {{
      width: auto; min-height: 52px; padding: 0 22px; border-radius: 999px;
      display: inline-flex; align-items: center; justify-content: center; font-weight: 700;
      border: 1px solid transparent;
    }}
    .notice-button {{ background: #ffffff; color: #1b2030; }}
    .notice-secondary {{ background: rgba(255, 255, 255, 0.06); border-color: rgba(255, 255, 255, 0.14); color: var(--text); }}

    .page {{ width: min(1460px, calc(100% - 28px)); margin: 18px auto 42px; }}
    .topbar {{
      display: flex; justify-content: space-between; align-items: center; gap: 16px;
      padding: 14px 18px; margin-bottom: 18px; border-radius: 20px; border: 1px solid var(--border);
      background: rgba(58, 65, 74, 0.94); box-shadow: var(--shadow); backdrop-filter: blur(14px); flex-wrap: wrap;
    }}
    .brand {{ display: flex; flex-direction: column; gap: 4px; }}
    .brand-mark {{ display: inline-flex; align-items: center; gap: 10px; font-size: 28px; font-weight: 700; letter-spacing: -0.03em; }}
    .brand-sub {{ color: var(--muted); font-size: 13px; max-width: 840px; line-height: 1.5; }}
    .top-actions {{ display: flex; gap: 12px; align-items: center; flex-wrap: wrap; }}
    .session-summary {{ display: flex; gap: 12px; align-items: center; flex-wrap: wrap; }}
    .summary-card {{
      display: inline-flex; align-items: center; gap: 10px; padding: 8px 12px; min-height: 54px;
      border-radius: 999px; border: 1px solid var(--border); background: rgba(47, 55, 66, 0.98);
      min-width: 220px;
    }}
    .summary-avatar {{
      width: 36px; height: 36px; border-radius: 50%; object-fit: cover; display: none;
      border: 1px solid rgba(255,255,255,0.12);
      background: rgba(255,255,255,0.08);
    }}
    .summary-avatar.visible {{ display: block; }}
    .summary-copy {{ display: flex; flex-direction: column; gap: 2px; line-height: 1.15; }}
    .summary-title {{ font-size: 14px; font-weight: 700; color: var(--text); }}
    .summary-sub {{ font-size: 12px; color: var(--muted); }}
    .pill {{
      display: inline-flex; align-items: center; gap: 8px; padding: 10px 14px; border-radius: 999px;
      border: 1px solid var(--border); background: rgba(47, 55, 66, 0.98); color: var(--muted); font-size: 13px;
    }}
    .layout {{ display: grid; grid-template-columns: 250px minmax(0, 1fr); gap: 18px; }}
    .layout.gated {{ grid-template-columns: 1fr; }}
    .sidebar, .content-shell {{
      border: 1px solid var(--border); border-radius: 24px; background: rgba(52, 59, 68, 0.92);
      box-shadow: var(--shadow); backdrop-filter: blur(14px);
    }}
    .sidebar {{ padding: 18px; display: grid; gap: 16px; align-content: start; }}
    .content-shell {{ padding: 18px; display: grid; gap: 18px; }}
    .workspace {{ display: grid; gap: 18px; }}
    .hidden {{ display: none !important; }}
    .block, .hero, .metric, .card, .entry {{
      border: 1px solid var(--border); border-radius: var(--radius);
      background: linear-gradient(180deg, var(--panel-strong), var(--panel-soft)); padding: 16px;
      transition: transform 0.18s ease, border-color 0.18s ease, box-shadow 0.18s ease;
    }}
    .metric:hover, .card:hover, .entry:hover, .panel-card:hover, .ticket-card:hover {{
      transform: translateY(-3px);
      border-color: rgba(143, 216, 255, 0.18);
      box-shadow: 0 18px 38px rgba(0, 0, 0, 0.18);
    }}
    .hero {{
      padding: 20px;
      background: linear-gradient(135deg, rgba(77, 121, 255, 0.2), rgba(106, 168, 255, 0.2)), linear-gradient(180deg, var(--panel-strong), var(--panel-soft));
    }}
    .gate-card {{
      max-width: 760px;
      margin: 0 auto;
      text-align: center;
      padding: 28px;
    }}
    .gate-card h1 {{ margin-bottom: 14px; }}
    .gate-card p {{ max-width: 560px; margin: 0 auto; }}
    .gate-actions {{ display: flex; justify-content: center; gap: 12px; flex-wrap: wrap; margin-top: 18px; }}
    .gate-actions button {{ width: auto; min-width: 180px; }}
    h1, h2, h3, p {{ margin: 0; }}
    h1 {{ font-size: clamp(30px, 4vw, 44px); line-height: 0.98; margin-bottom: 10px; letter-spacing: -0.04em; }}
    h2 {{ font-size: 18px; margin-bottom: 12px; }}
    h3 {{ font-size: 15px; margin-bottom: 10px; }}
    .muted, .hint, .meta, .empty, .error {{ color: var(--muted); }}
    .empty {{ padding: 12px; border-radius: 14px; border: 1px dashed var(--border); background: rgba(47, 55, 66, 0.68); }}
    .metrics, .ticket-grid, .log-grid {{ display: grid; gap: 14px; }}
    .metrics {{ grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); }}
    .ticket-grid {{ grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); }}
    .log-grid {{ grid-template-columns: minmax(0, 1fr); }}
    .metric-value {{ font-size: 30px; color: var(--accent); margin-top: 8px; }}
    .status-row {{ display: flex; gap: 10px; flex-wrap: wrap; margin-top: 16px; }}
    .status-chip {{
      display: inline-flex; align-items: center; gap: 8px; padding: 9px 12px; border-radius: 999px;
      font-size: 12px; border: 1px solid var(--border); background: rgba(47, 55, 66, 0.95);
    }}
    .good {{ color: var(--green); border-color: rgba(123, 240, 195, 0.35); background: rgba(123, 240, 195, 0.08); }}
    .warn {{ color: var(--yellow); border-color: rgba(255, 215, 121, 0.35); background: rgba(255, 215, 121, 0.08); }}
    label {{ display: block; margin-bottom: 8px; font-size: 12px; text-transform: uppercase; letter-spacing: 0.08em; color: var(--muted); }}
    input, select, textarea, button {{
      width: 100%; padding: 12px 14px; border-radius: 14px; border: 1px solid var(--border);
      background: rgba(43, 50, 60, 0.98); color: var(--text); font: inherit;
    }}
    textarea {{ min-height: 110px; resize: vertical; }}
    button {{
      cursor: pointer; background: linear-gradient(135deg, rgba(77, 121, 255, 0.34), rgba(106, 168, 255, 0.26));
      transition: transform 0.15s ease, border-color 0.15s ease, filter 0.15s ease;
      font-weight: 700;
    }}
    button:hover {{ transform: translateY(-1px); border-color: rgba(143, 216, 255, 0.4); filter: brightness(1.05); }}
    button:disabled {{ opacity: 0.55; cursor: not-allowed; transform: none; filter: none; }}
    .ghost {{ background: rgba(43, 50, 60, 0.98); }}
    .danger-button {{ background: linear-gradient(135deg, rgba(255, 133, 133, 0.18), rgba(255, 80, 80, 0.16)); }}
    .button-row {{ display: flex; gap: 12px; flex-wrap: wrap; }}
    .button-row button {{ width: auto; min-width: 150px; }}
    .stack {{ display: grid; gap: 14px; }}
    .sidebar-title {{
      font-size: 12px; text-transform: uppercase; letter-spacing: 0.14em; color: var(--muted);
      margin-bottom: 6px;
    }}
    .sidebar-nav {{ display: grid; gap: 10px; }}
    .nav-button {{
      display: flex; align-items: center; justify-content: space-between; gap: 12px;
      text-align: left; background: rgba(43, 50, 60, 0.98); color: var(--text);
    }}
    .nav-button span:last-child {{
      font-size: 11px; color: var(--muted); padding: 4px 8px; border-radius: 999px;
      border: 1px solid var(--border); background: rgba(255,255,255,0.03);
    }}
    .nav-button.active {{
      border-color: rgba(143, 216, 255, 0.4);
      background: linear-gradient(135deg, rgba(77, 121, 255, 0.34), rgba(106, 168, 255, 0.26));
      box-shadow: 0 14px 32px rgba(0, 0, 0, 0.18);
    }}
    .nav-hint {{
      padding: 12px 14px; border-radius: 16px; border: 1px solid var(--border);
      background: rgba(47, 55, 66, 0.72); color: var(--muted); font-size: 13px; line-height: 1.5;
    }}
    .login-box {{ background: linear-gradient(135deg, rgba(77, 121, 255, 0.22), rgba(106, 168, 255, 0.1)), linear-gradient(180deg, var(--panel-strong), var(--panel-soft)); }}
    .discord-button {{ background: linear-gradient(135deg, rgba(77, 121, 255, 0.42), rgba(106, 168, 255, 0.24)); border-color: rgba(106, 168, 255, 0.4); }}
    .session-box {{ margin-top: 14px; padding: 12px; border-radius: 14px; border: 1px solid var(--border); background: rgba(47, 55, 66, 0.74); }}
    .session-name {{ color: var(--text); margin-bottom: 8px; }}
    .small {{ font-size: 12px; }}
    .panel-list, .ticket-list, .entry-list {{ display: grid; gap: 14px; }}
    .panel-view-title {{ margin-bottom: 8px; }}
    .panel-card, .ticket-card {{
      border: 1px solid var(--border); border-radius: 18px; padding: 14px;
      background: linear-gradient(180deg, rgba(57, 64, 75, 0.96), rgba(52, 59, 68, 0.94));
    }}
    .panel-head, .ticket-head, .entry-head {{
      display: flex; justify-content: space-between; gap: 12px; align-items: center; flex-wrap: wrap; margin-bottom: 12px;
    }}
    .panel-tag, .ticket-tag, .entry-type {{
      display: inline-flex; align-items: center; padding: 6px 10px; border-radius: 999px;
      background: rgba(143, 216, 255, 0.12); border: 1px solid rgba(143, 216, 255, 0.28); color: var(--accent); font-size: 12px;
    }}
    .ticket-tag.warn-tag {{
      background: rgba(255, 215, 121, 0.12);
      border-color: rgba(255, 215, 121, 0.3);
      color: var(--yellow);
    }}
    .panel-meta, .ticket-meta {{ display: grid; gap: 8px; color: var(--muted); font-size: 13px; margin-top: 10px; }}
    .topic-route-list {{ display: grid; gap: 10px; }}
    .topic-route-card {{
      padding: 12px;
      border-radius: 16px;
      border: 1px solid var(--border);
      background: rgba(47, 55, 66, 0.72);
    }}
    .topic-route-grid {{
      display: grid;
      grid-template-columns: minmax(0, 1fr) minmax(180px, 1fr) minmax(180px, 1fr);
      gap: 10px;
      align-items: end;
    }}
    .topic-route-name {{
      display: flex;
      align-items: center;
      min-height: 48px;
      padding: 0 14px;
      border-radius: 14px;
      border: 1px solid var(--border);
      background: rgba(43, 50, 60, 0.98);
      color: var(--text);
      font-weight: 700;
    }}
    .topic-route-hint {{
      margin-top: 10px;
      padding: 10px 12px;
      border-radius: 14px;
      border: 1px dashed var(--border);
      background: rgba(47, 55, 66, 0.58);
      color: var(--muted);
      font-size: 13px;
      line-height: 1.5;
    }}
    .ticket-note-list {{ display: grid; gap: 8px; margin-top: 12px; }}
    .ticket-note {{
      padding: 10px; border-radius: 12px; border: 1px solid var(--border); background: rgba(47, 55, 66, 0.7);
    }}
    pre {{
      margin: 0; padding: 12px; border-radius: 14px; background: rgba(35, 41, 49, 0.96);
      border: 1px solid var(--border); color: #dbe8f5; white-space: pre-wrap; word-break: break-word; overflow-x: auto;
      font-family: Consolas, "Courier New", monospace;
    }}
    @media (max-width: 1100px) {{ .layout, .ticket-grid {{ grid-template-columns: 1fr; }} }}
    @media (max-width: 720px) {{
      .page {{ width: calc(100% - 18px); margin: 10px auto 24px; }}
      .topbar, .sidebar, .content-shell {{ padding: 14px; }}
      .summary-card {{ min-width: 100%; }}
      .topic-route-grid {{ grid-template-columns: 1fr; }}
    }}
  </style>
</head>
<body>
  <div class="notice-overlay" id="siteNoticeOverlay">
    <div class="notice-modal">
      <span class="notice-kicker">Hinweis</span>
      <h2>Rysio ist noch in Vorbereitung.</h2>
      <p class="notice-copy">Dieses Panel und der Bot sind aktuell nur testweise online. Einzelne Bereiche koennen noch unvollstaendig sein oder sich kurzfristig aendern.</p>
      <ul class="notice-points">
        <li>Gerade ist das noch keine finale Kunden-Version.</li>
        <li>Features, Rollenlogik und Panel-Ablaufe werden noch erweitert.</li>
        <li>Bitte aktuell nur als Vorschau- und Testsystem verstehen.</li>
      </ul>
      <div class="notice-actions">
        <button class="notice-button" id="siteNoticeConfirm" type="button">Verstanden</button>
        <button class="notice-secondary" id="siteNoticeClose" type="button">Trotzdem fortfahren</button>
      </div>
    </div>
  </div>
  <main class="page">
    <header class="topbar">
      <div class="brand">
        <div class="brand-mark">RYSIO PANEL</div>
        <div class="brand-sub">Erst Discord Login, dann Server Auswahl, danach erst der eigentliche Workspace.</div>
      </div>
      <div class="top-actions">
        <div class="session-summary">
          <div class="summary-card">
            <img id="headerUserAvatar" class="summary-avatar" alt="Discord Profilbild">
            <div class="summary-copy">
              <span id="headerUserName" class="summary-title">Nicht eingeloggt</span>
              <span id="headerUserMeta" class="summary-sub">Discord Login erforderlich</span>
            </div>
          </div>
          <div class="summary-card">
            <img id="headerGuildAvatar" class="summary-avatar" alt="Server Bild">
            <div class="summary-copy">
              <span id="headerGuildName" class="summary-title">Kein Server ausgewaehlt</span>
              <span id="headerGuildMeta" class="summary-sub">Waehle nach dem Login einen Server aus</span>
            </div>
          </div>
          <button class="ghost hidden" type="button" id="changeGuildButton">Server wechseln</button>
          <button class="ghost hidden" type="button" id="headerLogoutButton">Logout</button>
        </div>
      </div>
    </header>
    <div class="layout gated" id="panelLayout">
      <aside class="sidebar hidden" id="panelSidebar">
        <section class="block">
          <div class="sidebar-title">Navigation</div>
          <div class="sidebar-nav">
            <button class="nav-button active" type="button" data-nav-view="overview"><span>Overview</span><span>Start</span></button>
            <button class="nav-button" type="button" data-nav-view="stats"><span>Stats</span><span>Voice</span></button>
            <button class="nav-button" type="button" data-nav-view="notifications"><span>Notifications</span><span>Live</span></button>
            <button class="nav-button" type="button" data-nav-view="verification"><span>Verification</span><span>Access</span></button>
            <button class="nav-button" type="button" data-nav-view="tickets"><span>Tickets</span><span>Support</span></button>
            <button class="nav-button" type="button" data-nav-view="logs"><span>Logs</span><span>Audit</span></button>
            <button class="nav-button" type="button" data-nav-view="connection"><span>Verbindung</span><span>API</span></button>
          </div>
        </section>
        <section class="nav-hint">
          Links waehlt man nur den Bereich. In der Mitte wird immer genau der aktive Workspace gezeigt.
        </section>
      </aside>
      <section class="content-shell">
        <section class="hero gate-card" id="authGate">
          <h1>Login zuerst</h1>
          <p class="muted">Ohne Discord Anmeldung kommst du nicht in das Panel. Danach kannst du im naechsten Schritt deinen Server auswaehlen.</p>
          <div class="gate-actions">
            <button class="discord-button" type="button" id="discordLoginButton">Mit Discord anmelden</button>
          </div>
          <div class="session-box" style="margin-top:18px;">
            <p class="session-name" id="sessionUserText">Noch nicht eingeloggt.</p>
            <p class="hint small" id="sessionGuildCountText">0 verwaltbare Server von Discord geladen.</p>
            <p class="hint small" id="oauthErrorText" hidden></p>
          </div>
        </section>

        <section class="hero gate-card hidden" id="guildGate">
          <h1>Server auswaehlen</h1>
          <p class="muted">Dein Discord Login ist aktiv. Waehle jetzt den Server aus, den du im Panel verwalten willst.</p>
          <div class="stack" style="max-width:520px; margin:18px auto 0;">
            <div>
              <label for="guildSelect">Discord Server</label>
              <select id="guildSelect">
                <option value="">Server auswaehlen</option>
              </select>
            </div>
          </div>
          <div class="gate-actions">
            <button type="button" id="selectGuildButton">Server laden</button>
          </div>
          <div class="session-box" style="margin-top:18px; max-width:520px; margin-left:auto; margin-right:auto;">
            <p class="small">Guild ID</p>
            <p id="selectedGuildIdText" class="session-name">-</p>
            <p id="selectedGuildNameText" class="hint small">Noch kein Server ausgewaehlt.</p>
          </div>
        </section>

        <div id="panelWorkspace" class="workspace hidden">
        <section class="hero panel-view" data-panel-view="overview">
          <h1>Tickets werden jetzt wirklich web-faehig</h1>
          <p class="muted">Das ist der Schritt vom reinen Tech-Demo-Panel zum ersten echten Support-Panel. Panels koennen bearbeitet werden und offene Tickets werden im Browser sichtbar und bedienbar.</p>
          <div class="status-row">
            <span class="status-chip good">Panel Edit live</span>
            <span class="status-chip good">Open Ticket Übersicht</span>
            <span class="status-chip good">Claim / Waiting / Close</span>
            <span class="status-chip warn">Moderation danach</span>
          </div>
        </section>
        <section class="metrics panel-view" data-panel-view="overview">
          <article class="metric"><h3>Verwaltbare Server</h3><div class="metric-value" id="guildCountStat">0</div><p class="muted">Kommt direkt aus deinem Discord Login.</p></article>
          <article class="metric"><h3>Notifications</h3><div class="metric-value" id="notificationCountStat">0</div><p class="muted">Twitch, Kick und YouTube pro Server.</p></article>
          <article class="metric"><h3>Stats-Channels</h3><div class="metric-value" id="statsCountStat">0</div><p class="muted">Voice-Stats fuer Mitglieder und Online-Zahlen.</p></article>
          <article class="metric"><h3>Ticket-Panels</h3><div class="metric-value" id="ticketPanelCountStat">0</div><p class="muted">Panels fuer den aktuell ausgewaehlten Server.</p></article>
          <article class="metric"><h3>Offene Tickets</h3><div class="metric-value" id="activeTicketCountStat">0</div><p class="muted">Open, claimed und waiting_user im Web.</p></article>
          <article class="metric"><h3>Geladene Logs</h3><div class="metric-value" id="loadedStat">0</div><p class="muted">Audit-Logs bleiben parallel nutzbar.</p></article>
        </section>
        <section class="card panel-view hidden" data-panel-view="stats">
          <div class="panel-head">
            <div>
              <h2 class="panel-view-title">Stats</h2>
              <p class="muted">Erstelle Voice-Stats fuer Mitglieder, Bots oder Online-Zahlen direkt aus der Console.</p>
            </div>
            <span class="panel-tag">Voice Stats</span>
          </div>
          <div class="ticket-grid">
            <section class="card">
              <h3>Neuen Stats-Channel anlegen</h3>
              <div class="stack">
                <div>
                  <label for="statsMetricSelect">Metrik</label>
                  <select id="statsMetricSelect">
                    <option value="members_total">Alle Mitglieder</option>
                    <option value="members_humans">Nur Mitglieder</option>
                    <option value="members_bots">Nur Bots</option>
                    <option value="members_online">Online Mitglieder</option>
                    <option value="twitch_followers">Twitch Follower</option>
                  </select>
                </div>
                <div>
                  <label for="statsCategorySelect">Kategorie</label>
                  <select id="statsCategorySelect">
                    <option value="">Keine Kategorie</option>
                  </select>
                </div>
                <div id="statsTargetField" class="hidden">
                  <label for="statsTargetInput">Twitch Kanalname</label>
                  <input id="statsTargetInput" placeholder="z. B. lukisteve">
                </div>
                <div>
                  <label for="statsTemplateInput">Anzeige-Template</label>
                  <input id="statsTemplateInput" placeholder="z. B. {{target}} Twitch Follower: {{value}}">
                </div>
              </div>
              <div class="button-row" style="margin-top:14px;">
                <button id="saveStatsButton" type="button">Stats speichern</button>
                <button id="refreshStatsButton" type="button" class="ghost">Jetzt aktualisieren</button>
                <button id="resetStatsButton" type="button" class="ghost">Formular zuruecksetzen</button>
              </div>
              <p id="statsStatusText" class="meta" style="margin-top:12px;">Bereit.</p>
              <p id="statsErrorText" class="error" hidden style="margin-top:8px;"></p>
            </section>
            <section class="card">
              <h3>Bestehende Stats-Channels</h3>
              <div id="statsList" class="panel-list">
                <div class="empty">Noch kein Server geladen.</div>
              </div>
            </section>
          </div>
        </section>
        <section class="card panel-view hidden" data-panel-view="notifications">
          <div class="panel-head">
            <div>
              <h2 class="panel-view-title">Notifications</h2>
              <p class="muted">Benachrichtigungen fuer Twitch, Kick und YouTube direkt im Panel verwalten und manuell pruefen.</p>
            </div>
            <span class="panel-tag">Live Alerts</span>
          </div>
          <div class="ticket-grid">
            <section class="card">
              <h3 id="notificationFormHeading">Neue Notification erstellen</h3>
              <div class="stack">
                <div>
                  <label for="notificationPlatformSelect">Plattform</label>
                  <select id="notificationPlatformSelect">
                    <option value="twitch">Twitch</option>
                    <option value="kick">Kick</option>
                    <option value="youtube">YouTube</option>
                  </select>
                </div>
                <div>
                  <label for="notificationTargetInput">Target</label>
                  <input id="notificationTargetInput" placeholder="Twitch/Kick Username oder YouTube Channel-ID">
                </div>
                <div>
                  <label for="notificationChannelSelect">Discord Channel</label>
                  <select id="notificationChannelSelect">
                    <option value="">Channel auswaehlen</option>
                  </select>
                </div>
                <div>
                  <label for="notificationMentionRoleSelect">Mention Rolle</label>
                  <select id="notificationMentionRoleSelect">
                    <option value="">Keine Mention Rolle</option>
                  </select>
                </div>
              </div>
              <div class="button-row" style="margin-top:14px;">
                <button id="saveNotificationButton" type="button">Notification speichern</button>
                <button id="cancelNotificationEditButton" type="button" class="ghost">Bearbeiten abbrechen</button>
                <button id="checkNotificationsButton" type="button" class="ghost">Jetzt pruefen</button>
              </div>
              <p id="notificationStatusText" class="meta" style="margin-top:12px;">Bereit.</p>
              <p id="notificationErrorText" class="error" hidden style="margin-top:8px;"></p>
            </section>
            <section class="card">
              <h3>Bestehende Notifications</h3>
              <div id="notificationList" class="panel-list">
                <div class="empty">Noch kein Server geladen.</div>
              </div>
            </section>
          </div>
        </section>
        <section class="card panel-view hidden" data-panel-view="verification">
          <div class="panel-head">
            <div>
              <h2 class="panel-view-title">Verification</h2>
              <p class="muted">Lege fest, in welchem Channel das Verification-Panel steht und welche Rolle nach erfolgreicher Verifikation vergeben wird.</p>
            </div>
            <span class="panel-tag">Access Setup</span>
          </div>
          <div class="ticket-grid">
            <section class="card">
              <h3 id="verificationFormHeading">Verification einrichten</h3>
              <div class="stack">
                <div>
                  <label for="verificationChannelSelect">Verification Channel</label>
                  <select id="verificationChannelSelect">
                    <option value="">Channel auswaehlen</option>
                  </select>
                </div>
                <div>
                  <label for="verificationRoleSelect">Verified Rolle</label>
                  <select id="verificationRoleSelect">
                    <option value="">Rolle auswaehlen</option>
                  </select>
                </div>
                <div>
                  <label for="verificationTitleInput">Panel Titel</label>
                  <input id="verificationTitleInput" placeholder="Standardtitel von Rysio verwenden">
                </div>
                <div>
                  <label for="verificationDescriptionInput">Panel Beschreibung</label>
                  <textarea id="verificationDescriptionInput" placeholder="Standardbeschreibung von Rysio verwenden"></textarea>
                </div>
                <div>
                  <label for="verificationCaptchaSelect">Captcha / Methode</label>
                  <select id="verificationCaptchaSelect">
                    <option value="button">Button</option>
                    <option value="reaction">Reaction</option>
                  </select>
                </div>
                <div id="verificationReactionEmojiWrap" hidden>
                  <label for="verificationReactionEmojiInput">Reaction Emoji</label>
                  <input id="verificationReactionEmojiInput" placeholder="z. B. ✅ oder <:rysio:123456789>">
                </div>
              </div>
              <div class="button-row" style="margin-top:14px;">
                <button id="saveVerificationButton" type="button">Verification speichern</button>
                <button id="resetVerificationButton" type="button" class="ghost">Formular zuruecksetzen</button>
                <button id="deleteVerificationButton" type="button" class="danger-button">Verification loeschen</button>
              </div>
              <p id="verificationStatusText" class="meta" style="margin-top:12px;">Bereit.</p>
              <p id="verificationErrorText" class="error" hidden style="margin-top:8px;"></p>
            </section>
            <section class="card">
              <h3>Aktuelle Verification</h3>
              <div id="verificationCurrentCard" class="panel-list">
                <div class="empty">Noch kein Server geladen.</div>
              </div>
            </section>
          </div>
        </section>
        <section class="card panel-view hidden" data-panel-view="tickets">
          <div class="panel-head">
            <div>
              <h2 class="panel-view-title">Tickets</h2>
              <p class="muted">Neue Panels erstellen oder bestehende Panels im gleichen Formular bearbeiten.</p>
            </div>
            <span class="panel-tag">Create + Edit</span>
          </div>
          <div class="ticket-grid">
            <section class="card">
              <h3 id="ticketFormHeading">Neues Ticket-Panel erstellen</h3>
              <div class="stack">
                <div>
                  <label for="ticketChannelSelect">Panel Channel</label>
                  <select id="ticketChannelSelect">
                    <option value="">Channel auswaehlen</option>
                  </select>
                </div>
                <div>
                  <label for="ticketCategorySelect">Standard Kategorien</label>
                  <select id="ticketCategorySelect" multiple size="5">
                  </select>
                </div>
                <div>
                  <label for="ticketSupportRoleSelect">Standard Support Rolle</label>
                  <select id="ticketSupportRoleSelect">
                    <option value="">Keine Support Rolle</option>
                  </select>
                </div>
                <div>
                  <label for="ticketTitleInput">Panel Titel</label>
                  <input id="ticketTitleInput" value="Support Ticket">
                </div>
                <div>
                  <label for="ticketDescriptionInput">Panel Beschreibung</label>
                  <textarea id="ticketDescriptionInput">Klicke unten auf den Button, um ein Ticket zu erstellen.</textarea>
                </div>
                <div>
                  <label for="ticketWelcomeInput">Erste Auto-Nachricht im Ticket</label>
                  <textarea id="ticketWelcomeInput" placeholder="Optional: z. B. Hallo User, beschreibe bitte dein Anliegen."></textarea>
                </div>
                <div>
                  <label for="ticketTopicsInput">Ticket Themen</label>
                  <textarea id="ticketTopicsInput" placeholder="Optional: z. B. Bug, Finanzen, Bewerbung&#10;Ein Thema pro Zeile oder kommagetrennt."></textarea>
                </div>
                <div>
                  <label>Themen Routing</label>
                  <div id="ticketTopicRoutesList" class="topic-route-list">
                    <div class="topic-route-hint">Wenn du Themen eintraegst, kannst du hier pro Thema eine eigene Kategorie und eine eigene zustaendige Rolle setzen.</div>
                  </div>
                </div>
              </div>
              <div class="button-row" style="margin-top:14px;">
                <button id="saveTicketPanelButton" type="button">Ticket-Panel erstellen</button>
                <button id="cancelTicketEditButton" type="button" class="ghost">Bearbeiten abbrechen</button>
                <button id="reloadOverviewButton" type="button" class="ghost">Serverdaten neu laden</button>
              </div>
            </section>
            <section class="card">
              <h3>Bestehende Ticket-Panels</h3>
              <div id="ticketPanelsList" class="panel-list">
                <div class="empty">Noch kein Server geladen.</div>
              </div>
            </section>
          </div>
        </section>
        <section class="card panel-view hidden" data-panel-view="tickets">
          <div class="ticket-head">
            <div>
              <h2>Offene Tickets im Web</h2>
              <p class="muted">Hier sehen Supporter direkt offene Tickets, Claims und interne Notizen, ohne alles in Discord suchen zu muessen.</p>
            </div>
            <span class="ticket-tag">Staff View</span>
          </div>
          <div id="activeTicketsList" class="ticket-list">
            <div class="empty">Noch kein Server geladen.</div>
          </div>
        </section>
        <section class="card panel-view hidden" data-panel-view="logs">
          <h2 class="panel-view-title">Audit Logs</h2>
          <p class="muted">Die Logs bleiben live nutzbar und helfen spaeter fuer Moderation, Tickets und Support-Kontext.</p>
          <p id="statusText" class="meta" style="margin-top:12px;">Bereit.</p>
          <p id="errorText" class="error" hidden style="margin-top:8px;"></p>
          <section id="entries" class="entry-list" style="margin-top:16px;"><div class="empty">Noch keine Daten geladen.</div></section>
        </section>
        <section class="card panel-view hidden" data-panel-view="connection">
          <div class="panel-head">
            <div>
              <h2 class="panel-view-title">API Verbindung</h2>
              <p class="muted">API laeuft separat auf `api.rysio.app`. Spaeter koennen wir diesen Bereich fuer normale Nutzer noch weiter ausblenden.</p>
            </div>
            <span class="panel-tag">Connection</span>
          </div>
          <div class="stack">
            <div>
              <label for="apiBaseUrl">API Base URL</label>
              <input id="apiBaseUrl" placeholder="https://api.deinedomain.de" value="{api_base_url}">
            </div>
            <div>
              <label for="apiToken">Fallback API Token</label>
              <input id="apiToken" type="password" placeholder="Nur noetig ohne Discord-Session">
            </div>
            <div>
              <label for="limit">Log Limit</label>
              <input id="limit" type="number" min="1" max="200" value="25">
            </div>
            <div>
              <label for="eventType">Event Filter</label>
              <select id="eventType">
                <option value="">Alle</option>
                <option value="member.join">member.join</option>
                <option value="member.leave">member.leave</option>
                <option value="message.delete">message.delete</option>
                <option value="message.edit">message.edit</option>
                <option value="voice.join">voice.join</option>
                <option value="voice.leave">voice.leave</option>
                <option value="voice.move">voice.move</option>
              </select>
            </div>
          </div>
          <div class="button-row" style="margin-top:14px;">
            <button id="loadButton" type="button">Logs laden</button>
            <button id="saveButton" type="button" class="ghost">Panel Daten speichern</button>
          </div>
        </section>
        </div>
      </section>
    </div>
  </main>
  <script>
    const DEFAULT_API_BASE_URL = `{api_base_url_js}`;
    const STORAGE_KEY = "rysio-control-panel";
    const SITE_NOTICE_KEY = "rysio-prelive-notice-v1";

    const apiBaseUrlInput = document.getElementById("apiBaseUrl");
    const guildSelect = document.getElementById("guildSelect");
    const apiTokenInput = document.getElementById("apiToken");
    const limitInput = document.getElementById("limit");
    const eventTypeInput = document.getElementById("eventType");
    const statusText = document.getElementById("statusText");
    const errorText = document.getElementById("errorText");
    const oauthErrorText = document.getElementById("oauthErrorText");
    const loadedStat = document.getElementById("loadedStat");
    const guildCountStat = document.getElementById("guildCountStat");
    const notificationCountStat = document.getElementById("notificationCountStat");
    const statsCountStat = document.getElementById("statsCountStat");
    const ticketPanelCountStat = document.getElementById("ticketPanelCountStat");
    const activeTicketCountStat = document.getElementById("activeTicketCountStat");
    const entries = document.getElementById("entries");
    const sessionUserText = document.getElementById("sessionUserText");
    const sessionGuildCountText = document.getElementById("sessionGuildCountText");
    const selectedGuildIdText = document.getElementById("selectedGuildIdText");
    const selectedGuildNameText = document.getElementById("selectedGuildNameText");
    const panelLayout = document.getElementById("panelLayout");
    const panelSidebar = document.getElementById("panelSidebar");
    const panelWorkspace = document.getElementById("panelWorkspace");
    const panelViewButtons = [...document.querySelectorAll("[data-nav-view]")];
    const panelViews = [...document.querySelectorAll("[data-panel-view]")];
    const authGate = document.getElementById("authGate");
    const guildGate = document.getElementById("guildGate");
    const selectGuildButton = document.getElementById("selectGuildButton");
    const headerUserAvatar = document.getElementById("headerUserAvatar");
    const headerUserName = document.getElementById("headerUserName");
    const headerUserMeta = document.getElementById("headerUserMeta");
    const headerGuildAvatar = document.getElementById("headerGuildAvatar");
    const headerGuildName = document.getElementById("headerGuildName");
    const headerGuildMeta = document.getElementById("headerGuildMeta");
    const changeGuildButton = document.getElementById("changeGuildButton");
    const headerLogoutButton = document.getElementById("headerLogoutButton");
    const siteNoticeOverlay = document.getElementById("siteNoticeOverlay");
    const siteNoticeConfirm = document.getElementById("siteNoticeConfirm");
    const siteNoticeClose = document.getElementById("siteNoticeClose");
    const ticketChannelSelect = document.getElementById("ticketChannelSelect");
    const ticketCategorySelect = document.getElementById("ticketCategorySelect");
    const ticketSupportRoleSelect = document.getElementById("ticketSupportRoleSelect");
    const ticketTitleInput = document.getElementById("ticketTitleInput");
    const ticketDescriptionInput = document.getElementById("ticketDescriptionInput");
    const ticketWelcomeInput = document.getElementById("ticketWelcomeInput");
    const ticketTopicsInput = document.getElementById("ticketTopicsInput");
    const ticketTopicRoutesList = document.getElementById("ticketTopicRoutesList");
    const ticketPanelsList = document.getElementById("ticketPanelsList");
    const activeTicketsList = document.getElementById("activeTicketsList");
    const ticketFormHeading = document.getElementById("ticketFormHeading");
    const saveTicketPanelButton = document.getElementById("saveTicketPanelButton");
    const cancelTicketEditButton = document.getElementById("cancelTicketEditButton");
    const notificationPlatformSelect = document.getElementById("notificationPlatformSelect");
    const notificationTargetInput = document.getElementById("notificationTargetInput");
    const notificationChannelSelect = document.getElementById("notificationChannelSelect");
    const notificationMentionRoleSelect = document.getElementById("notificationMentionRoleSelect");
    const statsMetricSelect = document.getElementById("statsMetricSelect");
    const statsCategorySelect = document.getElementById("statsCategorySelect");
    const statsTargetField = document.getElementById("statsTargetField");
    const statsTargetInput = document.getElementById("statsTargetInput");
    const statsTemplateInput = document.getElementById("statsTemplateInput");
    const statsList = document.getElementById("statsList");
    const saveStatsButton = document.getElementById("saveStatsButton");
    const refreshStatsButton = document.getElementById("refreshStatsButton");
    const resetStatsButton = document.getElementById("resetStatsButton");
    const statsStatusText = document.getElementById("statsStatusText");
    const statsErrorText = document.getElementById("statsErrorText");
    const notificationList = document.getElementById("notificationList");
    const notificationFormHeading = document.getElementById("notificationFormHeading");
    const saveNotificationButton = document.getElementById("saveNotificationButton");
    const cancelNotificationEditButton = document.getElementById("cancelNotificationEditButton");
    const notificationStatusText = document.getElementById("notificationStatusText");
    const notificationErrorText = document.getElementById("notificationErrorText");
    const verificationChannelSelect = document.getElementById("verificationChannelSelect");
    const verificationRoleSelect = document.getElementById("verificationRoleSelect");
    const verificationTitleInput = document.getElementById("verificationTitleInput");
    const verificationDescriptionInput = document.getElementById("verificationDescriptionInput");
    const verificationCaptchaSelect = document.getElementById("verificationCaptchaSelect");
    const verificationReactionEmojiWrap = document.getElementById("verificationReactionEmojiWrap");
    const verificationReactionEmojiInput = document.getElementById("verificationReactionEmojiInput");
    const verificationCurrentCard = document.getElementById("verificationCurrentCard");
    const verificationFormHeading = document.getElementById("verificationFormHeading");
    const saveVerificationButton = document.getElementById("saveVerificationButton");
    const resetVerificationButton = document.getElementById("resetVerificationButton");
    const deleteVerificationButton = document.getElementById("deleteVerificationButton");
    const verificationStatusText = document.getElementById("verificationStatusText");
    const verificationErrorText = document.getElementById("verificationErrorText");

    let sessionToken = "";
    let preferredGuildId = "";
    let currentOverview = null;
    let currentSession = null;
    let currentPanelView = "overview";
    let editingPanelId = null;
    let editingNotificationId = null;

    const STAT_DEFAULT_TEMPLATES = {{
      members_total: "All Members: {{value}}",
      members_humans: "Members: {{value}}",
      members_bots: "Bots: {{value}}",
      members_online: "Online Members: {{value}}",
      twitch_followers: "{{target}} Twitch Follower: {{value}}",
    }};

    function escapeHtml(value) {{
      return String(value).replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;").replaceAll("'", "&#39;");
    }}

    function normalizeBaseUrl(value) {{
      return value.trim().replace(/\\/$/, "");
    }}

    function getDefaultStatsTemplate(metric) {{
      return STAT_DEFAULT_TEMPLATES[metric] || "Members: {{value}}";
    }}

    function metricNeedsTarget(metric) {{
      return metric === "twitch_followers";
    }}

    function updateStatsTargetVisibility() {{
      const shouldShow = metricNeedsTarget(statsMetricSelect.value);
      statsTargetField.classList.toggle("hidden", !shouldShow);
      statsTargetInput.toggleAttribute("required", shouldShow);
    }}

    function defaultAvatarUrl() {{
      return "https://cdn.discordapp.com/embed/avatars/0.png";
    }}

    function getDiscordAvatarUrl(user) {{
      if (!user?.id) return defaultAvatarUrl();
      if (!user?.avatar) return defaultAvatarUrl();
      return `https://cdn.discordapp.com/avatars/${{user.id}}/${{user.avatar}}.png?size=128`;
    }}

    function getGuildIconUrl(guild) {{
      if (!guild?.id || !guild?.icon) return "";
      return `https://cdn.discordapp.com/icons/${{guild.id}}/${{guild.icon}}.png?size=128`;
    }}

    function setAvatarImage(image, url, alt) {{
      if (!url) {{
        image.removeAttribute("src");
        image.classList.remove("visible");
        image.alt = alt;
        return;
      }}
      image.src = url;
      image.alt = alt;
      image.classList.add("visible");
    }}

    function updateHeaderGuild() {{
      const guildId = guildSelect.value || preferredGuildId || "";
      const guild = currentSession?.guilds?.find((entry) => String(entry.id) === String(guildId));
      if (!guild) {{
        headerGuildName.textContent = "Kein Server ausgewaehlt";
        headerGuildMeta.textContent = currentSession ? "Waehle einen Server aus" : "Waehle nach dem Login einen Server aus";
        setAvatarImage(headerGuildAvatar, "", "Kein Server");
        return;
      }}
      headerGuildName.textContent = guild.name || "Discord Server";
      headerGuildMeta.textContent = guild.bot_in_guild ? "Server bereit fuer das Panel" : "Bot ist noch nicht auf dem Server";
      setAvatarImage(headerGuildAvatar, getGuildIconUrl(guild), `${{guild.name}} Icon`);
    }}

    function setActivePanelView(view) {{
      currentPanelView = view || "overview";
      for (const button of panelViewButtons) {{
        button.classList.toggle("active", button.getAttribute("data-nav-view") === currentPanelView);
      }}
      for (const viewSection of panelViews) {{
        viewSection.classList.toggle("hidden", viewSection.getAttribute("data-panel-view") !== currentPanelView);
      }}
      if (currentPanelView === "verification" && guildSelect.value) {{
        if (!currentOverview) {{
          loadOverview();
        }} else {{
          loadVerificationSettings();
        }}
      }}
    }}

    function updateGateState() {{
      const hasSession = Boolean(sessionToken && currentSession);
      const hasGuild = Boolean(guildSelect.value);
      panelLayout.classList.toggle("gated", !hasSession || !hasGuild);
      panelSidebar.classList.toggle("hidden", !hasSession || !hasGuild);
      panelWorkspace.classList.toggle("hidden", !hasSession || !hasGuild);
      authGate.classList.toggle("hidden", hasSession);
      guildGate.classList.toggle("hidden", !hasSession || hasGuild);
      changeGuildButton.classList.toggle("hidden", !hasSession);
      headerLogoutButton.classList.toggle("hidden", !hasSession);
      selectGuildButton.disabled = !guildSelect.value;
      if (hasSession && hasGuild) {{
        setActivePanelView(currentPanelView);
      }}
      updateHeaderGuild();
    }}

    function getAuthHeaders() {{
      const headers = {{}};
      if (sessionToken) {{
        headers["X-Rysio-Panel-Token"] = sessionToken;
      }} else {{
        const apiToken = apiTokenInput.value.trim();
        if (apiToken) headers["Authorization"] = `Bearer ${{apiToken}}`;
      }}
      return headers;
    }}

    function loadSavedState() {{
      try {{
        const raw = localStorage.getItem(STORAGE_KEY);
        if (!raw) return;
        const saved = JSON.parse(raw);
        apiBaseUrlInput.value = saved.apiBaseUrl || DEFAULT_API_BASE_URL;
        apiTokenInput.value = saved.apiToken || "";
        limitInput.value = saved.limit || "25";
        eventTypeInput.value = saved.eventType || "";
        ticketTitleInput.value = saved.ticketTitle || "Support Ticket";
        ticketDescriptionInput.value = saved.ticketDescription || "Klicke unten auf den Button, um ein Ticket zu erstellen.";
        ticketWelcomeInput.value = saved.ticketWelcome || "";
        ticketTopicsInput.value = saved.ticketTopics || "";
        sessionToken = saved.sessionToken || "";
        preferredGuildId = saved.selectedGuildId || "";
        currentPanelView = saved.panelView || "overview";
      }} catch {{}}
    }}

    function saveState() {{
      localStorage.setItem(STORAGE_KEY, JSON.stringify({{
        apiBaseUrl: apiBaseUrlInput.value.trim(),
        apiToken: apiTokenInput.value.trim(),
        limit: limitInput.value.trim(),
        eventType: eventTypeInput.value,
        ticketTitle: ticketTitleInput.value,
        ticketDescription: ticketDescriptionInput.value,
        ticketWelcome: ticketWelcomeInput.value,
        ticketTopics: ticketTopicsInput.value,
        sessionToken,
        selectedGuildId: preferredGuildId || guildSelect.value || "",
        panelView: currentPanelView,
      }}));
      statusText.textContent = "Panel-Daten lokal gespeichert.";
    }}

    function setError(message) {{
      if (!message) {{
        errorText.hidden = true;
        errorText.textContent = "";
        return;
      }}
      errorText.hidden = false;
      errorText.textContent = message;
    }}

    function setOauthError(message) {{
      if (!message) {{
        oauthErrorText.hidden = true;
        oauthErrorText.textContent = "";
        return;
      }}
      oauthErrorText.hidden = false;
      oauthErrorText.textContent = message;
    }}

    function setNotificationError(message) {{
      if (!message) {{
        notificationErrorText.hidden = true;
        notificationErrorText.textContent = "";
        return;
      }}
      notificationErrorText.hidden = false;
      notificationErrorText.textContent = message;
    }}

    function setStatsError(message) {{
      if (!message) {{
        statsErrorText.hidden = true;
        statsErrorText.textContent = "";
        return;
      }}
      statsErrorText.hidden = false;
      statsErrorText.textContent = message;
    }}

    function setVerificationError(message) {{
      if (!message) {{
        verificationErrorText.hidden = true;
        verificationErrorText.textContent = "";
        return;
      }}
      verificationErrorText.hidden = false;
      verificationErrorText.textContent = message;
    }}

    function getSelectedValues(selectElement) {{
      return [...selectElement.selectedOptions]
        .map((option) => option.value)
        .filter((value) => value);
    }}

    function setSelectedValues(selectElement, values) {{
      const selectedSet = new Set((values || []).map((value) => String(value)));
      for (const option of selectElement.options) {{
        option.selected = selectedSet.has(option.value);
      }}
    }}

    function parseTopicOptions(value) {{
      return [...new Set(
        String(value || "")
          .split(/\r?\n|,/)
          .map((entry) => entry.trim())
          .filter(Boolean)
      )].slice(0, 25);
    }}

    function normalizeTopicKey(topic) {{
      return String(topic || "").trim().toLowerCase();
    }}

    function readTicketTopicRoutesFromForm() {{
      return [...ticketTopicRoutesList.querySelectorAll("[data-ticket-topic-route]")]
        .map((row) => {{
          const topic = row.getAttribute("data-topic") || "";
          const categorySelect = row.querySelector("[data-topic-route-category]");
          const roleSelect = row.querySelector("[data-topic-route-role]");
          return {{
            topic,
            category_id: categorySelect?.value || null,
            support_role_id: roleSelect?.value || null,
          }};
        }})
        .filter((entry) => entry.topic);
    }}

    function renderTicketTopicRoutes(topics = [], initialRoutes = []) {{
      const normalizedRoutes = new Map(
        (initialRoutes || [])
          .filter((entry) => entry && entry.topic)
          .map((entry) => [normalizeTopicKey(entry.topic), entry])
      );

      if (!topics.length) {{
        ticketTopicRoutesList.innerHTML = '<div class="topic-route-hint">Wenn du Themen eintraegst, kannst du hier pro Thema eine eigene Kategorie und eine eigene zustaendige Rolle setzen.</div>';
        return;
      }}

      const categories = currentOverview?.categories || [];
      const roles = currentOverview?.roles || [];

      ticketTopicRoutesList.innerHTML = topics.map((topic) => {{
        const categoryOptions = ['<option value="">Standard Kategorie verwenden</option>']
          .concat(categories.map((category) => `<option value="${{escapeHtml(category.id)}}">${{escapeHtml(category.name)}}</option>`))
          .join("");
        const roleOptions = ['<option value="">Standard Support Rolle verwenden</option>']
          .concat(roles.map((role) => `<option value="${{escapeHtml(role.id)}}">${{escapeHtml(role.name)}}</option>`))
          .join("");

        return `
          <div class="topic-route-card" data-ticket-topic-route data-topic="${{escapeHtml(topic)}}">
            <div class="topic-route-grid">
              <div>
                <label>Thema</label>
                <div class="topic-route-name">${{escapeHtml(topic)}}</div>
              </div>
              <div>
                <label>Kategorie</label>
                <select data-topic-route-category>${{categoryOptions}}</select>
              </div>
              <div>
                <label>Zustaendige Rolle</label>
                <select data-topic-route-role>${{roleOptions}}</select>
              </div>
            </div>
          </div>
        `;
      }}).join("");

      for (const row of ticketTopicRoutesList.querySelectorAll("[data-ticket-topic-route]")) {{
        const topic = row.getAttribute("data-topic") || "";
        const route = normalizedRoutes.get(normalizeTopicKey(topic)) || {{}};
        const categorySelect = row.querySelector("[data-topic-route-category]");
        const roleSelect = row.querySelector("[data-topic-route-role]");
        if (categorySelect) categorySelect.value = route.category_id || "";
        if (roleSelect) roleSelect.value = route.support_role_id || "";
      }}
    }}

    function resetTicketForm() {{
      editingPanelId = null;
      ticketFormHeading.textContent = "Neues Ticket-Panel erstellen";
      saveTicketPanelButton.textContent = "Ticket-Panel erstellen";
      ticketChannelSelect.value = "";
      setSelectedValues(ticketCategorySelect, []);
      ticketSupportRoleSelect.value = "";
      ticketTitleInput.value = "Support Ticket";
      ticketDescriptionInput.value = "Klicke unten auf den Button, um ein Ticket zu erstellen.";
      ticketWelcomeInput.value = "";
      ticketTopicsInput.value = "";
      renderTicketTopicRoutes([]);
    }}

    function resetNotificationForm() {{
      editingNotificationId = null;
      notificationFormHeading.textContent = "Neue Notification erstellen";
      saveNotificationButton.textContent = "Notification speichern";
      notificationPlatformSelect.value = "twitch";
      notificationTargetInput.value = "";
      notificationChannelSelect.value = "";
      notificationMentionRoleSelect.value = "";
      notificationStatusText.textContent = "Bereit.";
      setNotificationError("");
    }}

    function resetStatsForm() {{
      statsMetricSelect.value = "members_total";
      statsCategorySelect.value = "";
      statsTargetInput.value = "";
      statsTemplateInput.value = getDefaultStatsTemplate(statsMetricSelect.value);
      statsStatusText.textContent = "Bereit.";
      setStatsError("");
      updateStatsTargetVisibility();
    }}

    function resetVerificationForm() {{
      verificationFormHeading.textContent = "Verification einrichten";
      verificationChannelSelect.value = currentOverview?.verification?.verification_channel_id || "";
      verificationRoleSelect.value = currentOverview?.verification?.verified_role_id || "";
      verificationTitleInput.value = currentOverview?.verification?.panel_title || "";
      verificationDescriptionInput.value = currentOverview?.verification?.panel_description || "";
      verificationCaptchaSelect.value = currentOverview?.verification?.captcha_type || "button";
      verificationReactionEmojiInput.value = currentOverview?.verification?.reaction_emoji || "";
      updateVerificationCaptchaState();
      verificationStatusText.textContent = "Bereit.";
      setVerificationError("");
    }}

    function updateVerificationCaptchaState() {{
      const isReactionMode = verificationCaptchaSelect.value === "reaction";
      verificationReactionEmojiWrap.hidden = !isReactionMode;
      if (!isReactionMode) {{
        verificationReactionEmojiInput.value = "";
      }}
    }}

    function fillTicketForm(panel) {{
      editingPanelId = panel.id;
      ticketFormHeading.textContent = `Ticket-Panel bearbeiten (#${{panel.channel_name}})`;
      saveTicketPanelButton.textContent = "Ticket-Panel speichern";
      ticketChannelSelect.value = panel.channel_id || "";
      setSelectedValues(ticketCategorySelect, panel.category_ids || (panel.category_id ? [panel.category_id] : []));
      ticketSupportRoleSelect.value = panel.support_role_id || "";
      ticketTitleInput.value = panel.title || "Support Ticket";
      ticketDescriptionInput.value = panel.description_text || "";
      ticketWelcomeInput.value = panel.welcome_message || "";
      ticketTopicsInput.value = (panel.topic_options || []).join("\n");
      renderTicketTopicRoutes(panel.topic_options || [], panel.topic_routes || []);
      statusText.textContent = `Bearbeitungsmodus fuer Panel #${{panel.id}} aktiviert.`;
      window.scrollTo({{ top: 0, behavior: "smooth" }});
    }}

    function fillNotificationForm(subscription) {{
      editingNotificationId = subscription.id;
      notificationFormHeading.textContent = `Notification bearbeiten (${{subscription.platform}})`;
      saveNotificationButton.textContent = "Notification aktualisieren";
      notificationPlatformSelect.value = subscription.platform || "twitch";
      notificationTargetInput.value = subscription.target || "";
      notificationChannelSelect.value = subscription.announce_channel_id || "";
      notificationMentionRoleSelect.value = subscription.mention_role_id || "";
      statusText.textContent = `Bearbeitungsmodus fuer Notification #${{subscription.id}} aktiviert.`;
      notificationStatusText.textContent = `Bearbeitungsmodus fuer Notification #${{subscription.id}} aktiviert.`;
      setNotificationError("");
      window.scrollTo({{ top: 0, behavior: "smooth" }});
    }}

    function renderVerification(verification) {{
      if (!verification || (!verification.verification_channel_id && !verification.verified_role_id)) {{
        verificationCurrentCard.innerHTML = '<div class="empty">Verification ist fuer diesen Server noch nicht eingerichtet.</div>';
        return;
      }}
      verificationCurrentCard.innerHTML = `
        <article class="panel-card">
          <div class="panel-head">
            <strong>Verification aktiv</strong>
            <span class="panel-tag">${{verification.enabled ? "Enabled" : "Pending"}}</span>
          </div>
          <div class="panel-meta">
            <div>Channel: <strong>#${{escapeHtml(verification.verification_channel_name || "Unbekannt")}}</strong></div>
            <div>Rolle: <strong>${{escapeHtml(verification.verified_role_name || "Unbekannt")}}</strong></div>
            <div>Methode: <strong>${{escapeHtml(verification.captcha_type || "button")}}</strong></div>
            <div>Titel: <strong>${{escapeHtml(verification.panel_title || "Rysio Standard")}}</strong></div>
            <div>Beschreibung: ${{escapeHtml(verification.panel_description || "Rysio Standardbeschreibung aktiv.")}}</div>
            <div>Emoji: <strong>${{escapeHtml(verification.reaction_emoji || "-")}}</strong></div>
            <div>Message ID: <code>${{escapeHtml(verification.panel_message_id || "-")}}</code></div>
          </div>
        </article>
      `;
    }}

    function populateGuildSelect(guilds) {{
      const currentValue = guildSelect.value;
      guildSelect.innerHTML = '<option value="">Server auswaehlen</option>';
      for (const guild of guilds) {{
        const option = document.createElement("option");
        option.value = guild.id;
        option.textContent = guild.bot_in_guild ? guild.name : `${{guild.name}} (Bot fehlt)`;
        option.disabled = !guild.bot_in_guild;
        guildSelect.appendChild(option);
      }}
      const nextValue = preferredGuildId || currentValue;
      if (nextValue && [...guildSelect.options].some((option) => option.value === nextValue && !option.disabled)) {{
        guildSelect.value = nextValue;
      }}
      guildCountStat.textContent = String(guilds.length);
    }}

    function renderSession(session) {{
      currentSession = session;
      if (!session) {{
        sessionUserText.textContent = "Noch nicht eingeloggt.";
        sessionGuildCountText.textContent = "0 verwaltbare Server von Discord geladen.";
        headerUserName.textContent = "Nicht eingeloggt";
        headerUserMeta.textContent = "Discord Login erforderlich";
        setAvatarImage(headerUserAvatar, "", "Kein User");
        populateGuildSelect([]);
        updateGateState();
        return;
      }}
      const username = session.user?.global_name || session.user?.username || "Discord User";
      sessionUserText.textContent = `Eingeloggt als ${{username}}.`;
      sessionGuildCountText.textContent = `${{session.guilds.length}} verwaltbare Server von Discord geladen.`;
       headerUserName.textContent = username;
       headerUserMeta.textContent = `${{session.guilds.length}} verwaltbare Server`;
       setAvatarImage(headerUserAvatar, getDiscordAvatarUrl(session.user), `${{username}} Avatar`);
      populateGuildSelect(session.guilds);
      updateGateState();
    }}

    function renderNotifications(subscriptions) {{
      notificationCountStat.textContent = String(subscriptions.length);
      if (!subscriptions.length) {{
        notificationList.innerHTML = '<div class="empty">Noch keine Notifications fuer diesen Server gefunden.</div>';
        return;
      }}
      notificationList.innerHTML = subscriptions.map((subscription) => `
        <article class="panel-card">
          <div class="panel-head">
            <strong>${{escapeHtml(subscription.platform)}} | ${{escapeHtml(subscription.target)}}</strong>
            <span class="panel-tag">Notification-ID ${{escapeHtml(subscription.id)}}</span>
          </div>
          <div class="panel-meta">
            <div>Channel: <strong>#${{escapeHtml(subscription.announce_channel_name)}}</strong></div>
            <div>Mention Rolle: ${{escapeHtml(subscription.mention_role_name || "Keine")}}</div>
            <div>Letzter Inhalt: <code>${{escapeHtml(subscription.last_seen_content_id || "-")}}</code></div>
            <div>Status: ${{subscription.enabled ? "aktiv" : "deaktiviert"}}</div>
          </div>
          <div class="button-row" style="margin-top:14px;">
            <button type="button" data-edit-notification-id="${{escapeHtml(subscription.id)}}">Bearbeiten</button>
            <button type="button" class="danger-button" data-delete-notification-id="${{escapeHtml(subscription.id)}}">Loeschen</button>
          </div>
        </article>
      `).join("");

      for (const button of notificationList.querySelectorAll("[data-edit-notification-id]")) {{
        button.addEventListener("click", () => {{
          const subscription = subscriptions.find((entry) => String(entry.id) === String(button.getAttribute("data-edit-notification-id")));
          if (subscription) fillNotificationForm(subscription);
        }});
      }}
      for (const button of notificationList.querySelectorAll("[data-delete-notification-id]")) {{
        button.addEventListener("click", async () => {{
          await deleteNotification(button.getAttribute("data-delete-notification-id"));
        }});
      }}
    }}

    function renderStats(stats) {{
      statsCountStat.textContent = String(stats.length);
      if (!stats.length) {{
        statsList.innerHTML = '<div class="empty">Noch keine Stats-Channels fuer diesen Server gefunden.</div>';
        return;
      }}

      statsList.innerHTML = stats.map((entry) => `
        <article class="panel-card">
          <div class="panel-head">
            <strong>${{escapeHtml(entry.channel_name)}}</strong>
            <span class="panel-tag">${{escapeHtml(entry.metric_type)}}</span>
          </div>
          <div class="panel-meta">
            <div>Kategorie: <strong>${{escapeHtml(entry.category_name || "Keine Kategorie")}}</strong></div>
            <div>Target: <strong>${{escapeHtml(entry.source_target || "-")}}</strong></div>
            <div>Template: <code>${{escapeHtml(entry.template || "")}}</code></div>
          </div>
          <div class="button-row" style="margin-top:14px;">
            <button type="button" class="danger-button" data-delete-stat-channel-id="${{entry.channel_id}}">Loeschen</button>
          </div>
        </article>
      `).join("");

      for (const button of statsList.querySelectorAll("[data-delete-stat-channel-id]")) {{
        button.addEventListener("click", () => {{
          deleteStatChannel(button.getAttribute("data-delete-stat-channel-id"));
        }});
      }}
    }}

    function renderTicketPanels(panels) {{
      ticketPanelCountStat.textContent = String(panels.length);
      if (!panels.length) {{
        ticketPanelsList.innerHTML = '<div class="empty">Noch keine Ticket-Panels fuer diesen Server gefunden.</div>';
        return;
      }}
      ticketPanelsList.innerHTML = panels.map((panel) => `
        <article class="panel-card">
          <div class="panel-head">
            <strong>#${{escapeHtml(panel.channel_name)}}</strong>
            <span class="panel-tag">Panel-ID ${{escapeHtml(panel.id)}}</span>
          </div>
          <div class="panel-meta">
            <div>Titel: <strong>${{escapeHtml(panel.title || "Support Ticket")}}</strong></div>
            <div>Beschreibung: ${{escapeHtml(panel.description_text || "-")}}</div>
            <div>Kategorien: ${{escapeHtml((panel.category_names && panel.category_names.length ? panel.category_names.join(", ") : (panel.category_name || "Keine")))}}</div>
            <div>Themen: ${{escapeHtml((panel.topic_options && panel.topic_options.length ? panel.topic_options.join(", ") : "Keine"))}}</div>
            <div>Support Rolle: ${{escapeHtml(panel.support_role_name || "Keine")}}</div>
            <div>Themen-Routing: ${{escapeHtml((panel.topic_routes && panel.topic_routes.length
              ? panel.topic_routes.map((route) => `${{route.topic}} -> ${{route.category_name || "Standard Kategorie"}} / ${{route.support_role_name || "Standard Rolle"}}`).join(" | ")
              : "Kein spezielles Routing"))}}</div>
            <div>Welcome: ${{escapeHtml(panel.welcome_message || "Keine Auto-Nachricht gesetzt.")}}</div>
            <div>Message ID: <code>${{escapeHtml(panel.message_id)}}</code></div>
          </div>
          <div class="button-row" style="margin-top:14px;">
            <button type="button" data-edit-panel-id="${{escapeHtml(panel.id)}}">Panel bearbeiten</button>
            <button type="button" class="danger-button" data-delete-panel-id="${{escapeHtml(panel.id)}}">Panel loeschen</button>
          </div>
        </article>
      `).join("");

      for (const button of ticketPanelsList.querySelectorAll("[data-edit-panel-id]")) {{
        button.addEventListener("click", () => {{
          const panel = panels.find((entry) => String(entry.id) === String(button.getAttribute("data-edit-panel-id")));
          if (panel) fillTicketForm(panel);
        }});
      }}
      for (const button of ticketPanelsList.querySelectorAll("[data-delete-panel-id]")) {{
        button.addEventListener("click", async () => {{
          await deleteTicketPanel(button.getAttribute("data-delete-panel-id"));
        }});
      }}
    }}

    function renderActiveTickets(tickets) {{
      activeTicketCountStat.textContent = String(tickets.length);
      if (!tickets.length) {{
        activeTicketsList.innerHTML = '<div class="empty">Keine offenen Tickets fuer diesen Server gefunden.</div>';
        return;
      }}
      activeTicketsList.innerHTML = tickets.map((ticket) => `
        <article class="ticket-card">
          <div class="ticket-head">
            <div>
              <strong>#${{escapeHtml(ticket.channel_name)}}</strong>
              <p class="muted small">Ticket-ID ${{escapeHtml(ticket.id)}} | Ersteller: ${{escapeHtml(ticket.opener_name)}}</p>
            </div>
            <span class="ticket-tag ${{ticket.status === "waiting_user" ? "warn-tag" : ""}}">${{escapeHtml(ticket.status)}}</span>
          </div>
          <div class="ticket-meta">
            <div>Claimed By: ${{escapeHtml(ticket.claimed_by_name || "-")}}</div>
            <div>Erstellt: ${{escapeHtml(ticket.created_at || "-")}}</div>
            <div>Transcript: ${{escapeHtml(ticket.transcript_path || "-")}}</div>
          </div>
          <div class="button-row" style="margin-top:14px;">
            <button type="button" data-claim-ticket-id="${{escapeHtml(ticket.id)}}">Claim</button>
            <button type="button" class="ghost" data-waiting-ticket-id="${{escapeHtml(ticket.id)}}">Wartet auf User</button>
            <button type="button" class="danger-button" data-close-ticket-id="${{escapeHtml(ticket.id)}}">Close</button>
          </div>
          <div class="stack" style="margin-top:14px;">
            <div>
              <label for="ticket-note-${{escapeHtml(ticket.id)}}">Team-Notiz</label>
              <textarea id="ticket-note-${{escapeHtml(ticket.id)}}" placeholder="Interne Notiz fuer das Team..."></textarea>
            </div>
            <div class="button-row">
              <button type="button" data-note-ticket-id="${{escapeHtml(ticket.id)}}">Notiz speichern</button>
            </div>
          </div>
          <div class="ticket-note-list">
            ${{ticket.notes && ticket.notes.length ? ticket.notes.map((note) => `
              <div class="ticket-note">
                <strong>${{escapeHtml(note.author_username)}}</strong>
                <div class="muted small">${{escapeHtml(note.created_at || "-")}}</div>
                <div>${{escapeHtml(note.note_text)}}</div>
              </div>
            `).join("") : '<div class="empty">Noch keine Team-Notizen.</div>'}}
          </div>
        </article>
      `).join("");

      for (const button of activeTicketsList.querySelectorAll("[data-claim-ticket-id]")) {{
        button.addEventListener("click", async () => runTicketAction(button.getAttribute("data-claim-ticket-id"), "claim"));
      }}
      for (const button of activeTicketsList.querySelectorAll("[data-waiting-ticket-id]")) {{
        button.addEventListener("click", async () => runTicketAction(button.getAttribute("data-waiting-ticket-id"), "waiting-user"));
      }}
      for (const button of activeTicketsList.querySelectorAll("[data-close-ticket-id]")) {{
        button.addEventListener("click", async () => runTicketAction(button.getAttribute("data-close-ticket-id"), "close"));
      }}
      for (const button of activeTicketsList.querySelectorAll("[data-note-ticket-id]")) {{
        button.addEventListener("click", async () => {{
          const ticketId = button.getAttribute("data-note-ticket-id");
          const textarea = document.getElementById(`ticket-note-${{ticketId}}`);
          await saveTicketNote(ticketId, textarea.value);
        }});
      }}
    }}

    function renderEntries(items) {{
      if (!items.length) {{
        entries.innerHTML = '<div class="empty">Keine Log-Eintraege fuer diese Auswahl gefunden.</div>';
        return;
      }}
      entries.innerHTML = items.map((item) => {{
        const details = item.details ? JSON.stringify(item.details, null, 2) : "{{}}";
        return `<article class="entry"><div class="entry-head"><span class="entry-type">${{escapeHtml(item.event_type)}}</span><span class="meta">${{escapeHtml(item.created_at || "unbekannt")}}</span></div><p class="meta">${{escapeHtml(item.summary)}}</p><pre>${{escapeHtml(details)}}</pre></article>`;
      }}).join("");
    }}

    function renderOverview(overview) {{
      currentOverview = overview;
      selectedGuildIdText.textContent = overview.guild.id;
      selectedGuildNameText.textContent = overview.guild.name;
      headerGuildName.textContent = overview.guild.name;
      headerGuildMeta.textContent = "Aktuell ausgewaehlter Server";
      updateHeaderGuild();

      ticketChannelSelect.innerHTML = '<option value="">Channel auswaehlen</option>';
      notificationChannelSelect.innerHTML = '<option value="">Channel auswaehlen</option>';
      verificationChannelSelect.innerHTML = '<option value="">Channel auswaehlen</option>';
      for (const channel of overview.channels || []) {{
        const option = document.createElement("option");
        option.value = channel.id;
        option.textContent = `#${{channel.name}}`;
        ticketChannelSelect.appendChild(option);

        const notificationOption = document.createElement("option");
        notificationOption.value = channel.id;
        notificationOption.textContent = `#${{channel.name}}`;
        notificationChannelSelect.appendChild(notificationOption);

        const verificationOption = document.createElement("option");
        verificationOption.value = channel.id;
        verificationOption.textContent = `#${{channel.name}}`;
        verificationChannelSelect.appendChild(verificationOption);
      }}

      const currentTopicRoutes = readTicketTopicRoutesFromForm();

      ticketCategorySelect.innerHTML = '';
      statsCategorySelect.innerHTML = '<option value="">Keine Kategorie</option>';
      for (const category of overview.categories || []) {{
        const option = document.createElement("option");
        option.value = category.id;
        option.textContent = category.name;
        ticketCategorySelect.appendChild(option);

        const statsOption = document.createElement("option");
        statsOption.value = category.id;
        statsOption.textContent = category.name;
        statsCategorySelect.appendChild(statsOption);
      }}

      ticketSupportRoleSelect.innerHTML = '<option value="">Keine Support Rolle</option>';
      notificationMentionRoleSelect.innerHTML = '<option value="">Keine Mention Rolle</option>';
      verificationRoleSelect.innerHTML = '<option value="">Rolle auswaehlen</option>';
      for (const role of overview.roles || []) {{
        const option = document.createElement("option");
        option.value = role.id;
        option.textContent = role.name;
        ticketSupportRoleSelect.appendChild(option);

        const notificationRoleOption = document.createElement("option");
        notificationRoleOption.value = role.id;
        notificationRoleOption.textContent = role.name;
        notificationMentionRoleSelect.appendChild(notificationRoleOption);

        const verificationRoleOption = document.createElement("option");
        verificationRoleOption.value = role.id;
        verificationRoleOption.textContent = role.name;
        verificationRoleSelect.appendChild(verificationRoleOption);
      }}

      renderTicketTopicRoutes(parseTopicOptions(ticketTopicsInput.value), currentTopicRoutes);
      renderStats(overview.stats || []);
      renderNotifications(overview.notifications || []);
      renderVerification(overview.verification || null);
      renderTicketPanels(overview.ticket_panels || []);
      renderActiveTickets(overview.active_tickets || []);
      resetStatsForm();
      resetVerificationForm();
    }}

    async function loadVerificationSettings() {{
      const guildId = guildSelect.value;
      const apiBaseUrl = normalizeBaseUrl(apiBaseUrlInput.value || DEFAULT_API_BASE_URL);
      if (!guildId) {{
        verificationCurrentCard.innerHTML = '<div class="empty">Waehle zuerst einen Server aus.</div>';
        return;
      }}

      try {{
        const response = await fetch(`${{apiBaseUrl}}/api/guilds/${{guildId}}/verification`, {{
          headers: getAuthHeaders(),
        }});
        const payload = await response.json();
        if (!response.ok) throw new Error(payload.error || `HTTP ${{response.status}}`);
        renderVerification(payload.verification || null);
        if (currentOverview) {{
          currentOverview.verification = payload.verification || null;
          resetVerificationForm();
        }}
      }} catch (error) {{
        setVerificationError(`Verification-Laden fehlgeschlagen: ${{error.message}}`);
        verificationCurrentCard.innerHTML = '<div class="empty">Verification konnte nicht geladen werden.</div>';
      }}
    }}

    function readHashState() {{
      const fragment = window.location.hash.startsWith("#") ? window.location.hash.slice(1) : "";
      const params = new URLSearchParams(fragment);
      const token = params.get("rysio_panel_token") || "";
      const oauthError = params.get("rysio_oauth_error") || "";
      if (token) {{
        sessionToken = token;
        saveState();
      }}
      if (oauthError) setOauthError(`Discord Login Fehler: ${{oauthError}}`);
      if (fragment) history.replaceState(null, "", window.location.pathname + window.location.search);
    }}

    async function fetchPanelSession() {{
      if (!sessionToken) {{
        renderSession(null);
        return;
      }}
      try {{
        const response = await fetch(`${{normalizeBaseUrl(apiBaseUrlInput.value || DEFAULT_API_BASE_URL)}}/api/panel/session`, {{
          headers: {{ "X-Rysio-Panel-Token": sessionToken }},
        }});
        const payload = await response.json();
        if (!response.ok) throw new Error(payload.error || "session_failed");
        renderSession(payload);
        setOauthError("");
        saveState();
      }} catch (error) {{
        sessionToken = "";
        preferredGuildId = "";
        renderSession(null);
        setOauthError("Discord-Session ist ungueltig oder abgelaufen.");
        statusText.textContent = error.message || "Session konnte nicht geladen werden.";
        saveState();
      }}
    }}

    async function loadOverview() {{
      const guildId = guildSelect.value;
      const apiBaseUrl = normalizeBaseUrl(apiBaseUrlInput.value || DEFAULT_API_BASE_URL);
      if (!guildId) {{
        currentOverview = null;
        selectedGuildIdText.textContent = "-";
        selectedGuildNameText.textContent = "Noch kein Server ausgewaehlt.";
        statsList.innerHTML = '<div class="empty">Waehle zuerst einen Server aus.</div>';
        notificationList.innerHTML = '<div class="empty">Waehle zuerst einen Server aus.</div>';
        verificationCurrentCard.innerHTML = '<div class="empty">Waehle zuerst einen Server aus.</div>';
        ticketPanelsList.innerHTML = '<div class="empty">Waehle zuerst einen Server aus.</div>';
        activeTicketsList.innerHTML = '<div class="empty">Waehle zuerst einen Server aus.</div>';
        statsCountStat.textContent = "0";
        notificationCountStat.textContent = "0";
        ticketPanelCountStat.textContent = "0";
        activeTicketCountStat.textContent = "0";
        resetStatsForm();
        resetTicketForm();
        resetNotificationForm();
        resetVerificationForm();
        return;
      }}

      saveState();
      setError("");
      statusText.textContent = "Serverdaten werden geladen...";
      try {{
        const response = await fetch(`${{apiBaseUrl}}/api/guilds/${{guildId}}/overview`, {{
          headers: getAuthHeaders(),
        }});
        const payload = await response.json();
        if (!response.ok) throw new Error(payload.error || `HTTP ${{response.status}}`);
        renderOverview(payload);
        statusText.textContent = `Serverdaten fuer ${{payload.guild.name}} geladen.`;
      }} catch (error) {{
        currentOverview = null;
        statsList.innerHTML = '<div class="empty">Stats konnten nicht geladen werden.</div>';
        notificationList.innerHTML = '<div class="empty">Notifications konnten nicht geladen werden.</div>';
        verificationCurrentCard.innerHTML = '<div class="empty">Verification konnte nicht geladen werden.</div>';
        ticketPanelsList.innerHTML = '<div class="empty">Serverdaten konnten nicht geladen werden.</div>';
        activeTicketsList.innerHTML = '<div class="empty">Tickets konnten nicht geladen werden.</div>';
        statsCountStat.textContent = "0";
        notificationCountStat.textContent = "0";
        ticketPanelCountStat.textContent = "0";
        activeTicketCountStat.textContent = "0";
        setError(`Serverdaten fehlgeschlagen: ${{error.message}}`);
        statusText.textContent = "Fehler beim Laden der Serverdaten.";
      }}
    }}

    async function saveStats() {{
      const guildId = guildSelect.value;
      const apiBaseUrl = normalizeBaseUrl(apiBaseUrlInput.value || DEFAULT_API_BASE_URL);
      const payload = {{
        metric_type: statsMetricSelect.value,
        category_id: statsCategorySelect.value,
        source_target: statsTargetInput.value.trim(),
        template: statsTemplateInput.value.trim(),
      }};

      if (!guildId) {{
        setError("Bitte zuerst einen Discord Server auswaehlen.");
        setStatsError("Bitte zuerst einen Discord Server auswaehlen.");
        statsStatusText.textContent = "Stats konnten nicht gespeichert werden.";
        return;
      }}
      if (!payload.metric_type) {{
        setError("Bitte zuerst eine Stats-Metrik auswaehlen.");
        setStatsError("Bitte zuerst eine Stats-Metrik auswaehlen.");
        statsStatusText.textContent = "Metrik fehlt.";
        return;
      }}
      if (metricNeedsTarget(payload.metric_type) && !payload.source_target) {{
        setError("Bitte einen Twitch Kanalnamen eintragen.");
        setStatsError("Bitte einen Twitch Kanalnamen eintragen.");
        statsStatusText.textContent = "Target fehlt.";
        return;
      }}

      setError("");
      setStatsError("");
      statusText.textContent = "Stats-Channel wird erstellt...";
      statsStatusText.textContent = "Stats-Channel wird erstellt...";
      try {{
        const response = await fetch(`${{apiBaseUrl}}/api/guilds/${{guildId}}/stats`, {{
          method: "POST",
          headers: {{
            ...getAuthHeaders(),
            "Content-Type": "application/json",
          }},
          body: JSON.stringify(payload),
        }});
        const body = await response.json();
        if (!response.ok) throw new Error(body.error || `HTTP ${{response.status}}`);
        await loadOverview();
        resetStatsForm();
        statusText.textContent = "Stats-Channel gespeichert.";
        statsStatusText.textContent = "Stats-Channel gespeichert.";
      }} catch (error) {{
        setError(`Stats fehlgeschlagen: ${{error.message}}`);
        setStatsError(`Stats fehlgeschlagen: ${{error.message}}`);
        statusText.textContent = "Stats konnten nicht gespeichert werden.";
        statsStatusText.textContent = "Stats konnten nicht gespeichert werden.";
      }}
    }}

    async function refreshStatsNow() {{
      const guildId = guildSelect.value;
      const apiBaseUrl = normalizeBaseUrl(apiBaseUrlInput.value || DEFAULT_API_BASE_URL);
      if (!guildId) {{
        setError("Bitte zuerst einen Discord Server auswaehlen.");
        setStatsError("Bitte zuerst einen Discord Server auswaehlen.");
        statsStatusText.textContent = "Kein Server ausgewaehlt.";
        return;
      }}

      setError("");
      setStatsError("");
      statusText.textContent = "Stats werden aktualisiert...";
      statsStatusText.textContent = "Stats werden aktualisiert...";
      try {{
        const response = await fetch(`${{apiBaseUrl}}/api/guilds/${{guildId}}/stats/refresh`, {{
          method: "POST",
          headers: getAuthHeaders(),
        }});
        const body = await response.json();
        if (!response.ok) throw new Error(body.error || `HTTP ${{response.status}}`);
        await loadOverview();
        statusText.textContent = `Stats aktualisiert. Channels geprueft: ${{body.updated ?? 0}}.`;
        statsStatusText.textContent = `Stats aktualisiert. Channels geprueft: ${{body.updated ?? 0}}.`;
      }} catch (error) {{
        setError(`Stats-Refresh fehlgeschlagen: ${{error.message}}`);
        setStatsError(`Stats-Refresh fehlgeschlagen: ${{error.message}}`);
        statusText.textContent = "Stats-Refresh fehlgeschlagen.";
        statsStatusText.textContent = "Stats-Refresh fehlgeschlagen.";
      }}
    }}

    async function deleteStatChannel(channelId) {{
      const guildId = guildSelect.value;
      const apiBaseUrl = normalizeBaseUrl(apiBaseUrlInput.value || DEFAULT_API_BASE_URL);
      if (!guildId || !channelId) return;
      if (!window.confirm("Diesen Stats-Channel wirklich loeschen?")) return;

      setError("");
      setStatsError("");
      statusText.textContent = "Stats-Channel wird geloescht...";
      statsStatusText.textContent = "Stats-Channel wird geloescht...";
      try {{
        const response = await fetch(`${{apiBaseUrl}}/api/guilds/${{guildId}}/stats/${{channelId}}`, {{
          method: "DELETE",
          headers: getAuthHeaders(),
        }});
        const body = await response.json();
        if (!response.ok) throw new Error(body.error || `HTTP ${{response.status}}`);
        await loadOverview();
        statusText.textContent = "Stats-Channel geloescht.";
        statsStatusText.textContent = "Stats-Channel geloescht.";
      }} catch (error) {{
        setError(`Stats-Loeschen fehlgeschlagen: ${{error.message}}`);
        setStatsError(`Stats-Loeschen fehlgeschlagen: ${{error.message}}`);
        statusText.textContent = "Stats-Channel konnte nicht geloescht werden.";
        statsStatusText.textContent = "Stats-Channel konnte nicht geloescht werden.";
      }}
    }}

    async function saveNotification() {{
      const guildId = guildSelect.value;
      const apiBaseUrl = normalizeBaseUrl(apiBaseUrlInput.value || DEFAULT_API_BASE_URL);
      const wasEditing = Boolean(editingNotificationId);
      const payload = {{
        platform: notificationPlatformSelect.value,
        target: notificationTargetInput.value.trim(),
        announce_channel_id: notificationChannelSelect.value,
        mention_role_id: notificationMentionRoleSelect.value,
      }};

      if (!guildId) {{
        setError("Bitte zuerst einen Discord Server auswaehlen.");
        setNotificationError("Bitte zuerst einen Discord Server auswaehlen.");
        notificationStatusText.textContent = "Notification konnte nicht gespeichert werden.";
        return;
      }}
      if (!payload.platform || !payload.target || !payload.announce_channel_id) {{
        setError("Bitte Plattform, Target und Channel fuellen.");
        setNotificationError("Bitte Plattform, Target und Channel fuellen.");
        notificationStatusText.textContent = "Pflichtfelder fehlen.";
        return;
      }}

      setError("");
      setNotificationError("");
      statusText.textContent = wasEditing ? "Notification wird aktualisiert..." : "Notification wird erstellt...";
      notificationStatusText.textContent = wasEditing ? "Notification wird aktualisiert..." : "Notification wird erstellt...";
      try {{
        const endpoint = wasEditing
          ? `${{apiBaseUrl}}/api/guilds/${{guildId}}/notifications/${{editingNotificationId}}`
          : `${{apiBaseUrl}}/api/guilds/${{guildId}}/notifications`;
        const method = wasEditing ? "PATCH" : "POST";
        const response = await fetch(endpoint, {{
          method,
          headers: {{
            ...getAuthHeaders(),
            "Content-Type": "application/json",
          }},
          body: JSON.stringify(payload),
        }});
        const body = await response.json();
        if (!response.ok) throw new Error(body.error || `HTTP ${{response.status}}`);
        resetNotificationForm();
        await loadOverview();
        statusText.textContent = wasEditing ? "Notification gespeichert." : "Notification erstellt.";
        notificationStatusText.textContent = wasEditing ? "Notification gespeichert." : "Notification erstellt.";
      }} catch (error) {{
        setError(`Notification fehlgeschlagen: ${{error.message}}`);
        setNotificationError(`Notification fehlgeschlagen: ${{error.message}}`);
        statusText.textContent = "Notification konnte nicht gespeichert werden.";
        notificationStatusText.textContent = "Notification konnte nicht gespeichert werden.";
      }}
    }}

    async function saveVerification() {{
      const guildId = guildSelect.value;
      const apiBaseUrl = normalizeBaseUrl(apiBaseUrlInput.value || DEFAULT_API_BASE_URL);
      const payload = {{
        verification_channel_id: verificationChannelSelect.value,
        verified_role_id: verificationRoleSelect.value,
        panel_title: verificationTitleInput.value.trim(),
        panel_description: verificationDescriptionInput.value.trim(),
        captcha_type: verificationCaptchaSelect.value,
        reaction_emoji: verificationReactionEmojiInput.value.trim(),
      }};

      if (!guildId) {{
        setError("Bitte zuerst einen Discord Server auswaehlen.");
        setVerificationError("Bitte zuerst einen Discord Server auswaehlen.");
        verificationStatusText.textContent = "Verification konnte nicht gespeichert werden.";
        return;
      }}
      if (!payload.verification_channel_id || !payload.verified_role_id) {{
        setError("Bitte Verification-Channel und Verified Rolle auswaehlen.");
        setVerificationError("Bitte Verification-Channel und Verified Rolle auswaehlen.");
        verificationStatusText.textContent = "Pflichtfelder fehlen.";
        return;
      }}
      if (payload.captcha_type === "reaction" && !payload.reaction_emoji) {{
        setError("Bitte fuer den Reaction-Modus ein Emoji eintragen.");
        setVerificationError("Bitte fuer den Reaction-Modus ein Emoji eintragen.");
        verificationStatusText.textContent = "Reaction-Emoji fehlt.";
        return;
      }}

      setError("");
      setVerificationError("");
      statusText.textContent = "Verification wird gespeichert...";
      verificationStatusText.textContent = "Verification wird gespeichert...";
      try {{
        const response = await fetch(`${{apiBaseUrl}}/api/guilds/${{guildId}}/verification`, {{
          method: "PUT",
          headers: {{
            ...getAuthHeaders(),
            "Content-Type": "application/json",
          }},
          body: JSON.stringify(payload),
        }});
        const body = await response.json();
        if (!response.ok) throw new Error(body.error || `HTTP ${{response.status}}`);
        await loadOverview();
        await loadVerificationSettings();
        verificationStatusText.textContent = "Verification gespeichert und Panel aktualisiert.";
        statusText.textContent = "Verification gespeichert und Panel aktualisiert.";
      }} catch (error) {{
        setError(`Verification fehlgeschlagen: ${{error.message}}`);
        setVerificationError(`Verification fehlgeschlagen: ${{error.message}}`);
        verificationStatusText.textContent = "Verification konnte nicht gespeichert werden.";
        statusText.textContent = "Verification konnte nicht gespeichert werden.";
      }}
    }}

    async function deleteVerification() {{
      const guildId = guildSelect.value;
      const apiBaseUrl = normalizeBaseUrl(apiBaseUrlInput.value || DEFAULT_API_BASE_URL);
      if (!guildId) {{
        setError("Bitte zuerst einen Discord Server auswaehlen.");
        setVerificationError("Bitte zuerst einen Discord Server auswaehlen.");
        verificationStatusText.textContent = "Kein Server ausgewaehlt.";
        return;
      }}

      setError("");
      setVerificationError("");
      statusText.textContent = "Verification wird geloescht...";
      verificationStatusText.textContent = "Verification wird geloescht...";
      try {{
        const response = await fetch(`${{apiBaseUrl}}/api/guilds/${{guildId}}/verification`, {{
          method: "DELETE",
          headers: getAuthHeaders(),
        }});
        const body = await response.json();
        if (!response.ok) throw new Error(body.error || `HTTP ${{response.status}}`);
        if (currentOverview) {{
          currentOverview.verification = body.verification || null;
        }}
        renderVerification(body.verification || null);
        resetVerificationForm();
        verificationStatusText.textContent = "Verification geloescht.";
        statusText.textContent = "Verification geloescht.";
      }} catch (error) {{
        setError(`Verification-Loeschen fehlgeschlagen: ${{error.message}}`);
        setVerificationError(`Verification-Loeschen fehlgeschlagen: ${{error.message}}`);
        verificationStatusText.textContent = "Verification konnte nicht geloescht werden.";
        statusText.textContent = "Verification konnte nicht geloescht werden.";
      }}
    }}

    async function deleteNotification(subscriptionId) {{
      const guildId = guildSelect.value;
      const apiBaseUrl = normalizeBaseUrl(apiBaseUrlInput.value || DEFAULT_API_BASE_URL);
      if (!guildId || !subscriptionId) return;
      setError("");
      setNotificationError("");
      statusText.textContent = "Notification wird geloescht...";
      notificationStatusText.textContent = "Notification wird geloescht...";
      try {{
        const response = await fetch(`${{apiBaseUrl}}/api/guilds/${{guildId}}/notifications/${{subscriptionId}}`, {{
          method: "DELETE",
          headers: getAuthHeaders(),
        }});
        const body = await response.json();
        if (!response.ok) throw new Error(body.error || `HTTP ${{response.status}}`);
        if (String(editingNotificationId) === String(subscriptionId)) resetNotificationForm();
        await loadOverview();
        statusText.textContent = "Notification geloescht.";
        notificationStatusText.textContent = "Notification geloescht.";
      }} catch (error) {{
        setError(`Notification-Loeschen fehlgeschlagen: ${{error.message}}`);
        setNotificationError(`Notification-Loeschen fehlgeschlagen: ${{error.message}}`);
        statusText.textContent = "Notification konnte nicht geloescht werden.";
        notificationStatusText.textContent = "Notification konnte nicht geloescht werden.";
      }}
    }}

    async function checkNotificationsNow() {{
      const guildId = guildSelect.value;
      const apiBaseUrl = normalizeBaseUrl(apiBaseUrlInput.value || DEFAULT_API_BASE_URL);
      if (!guildId) {{
        setError("Bitte zuerst einen Discord Server auswaehlen.");
        setNotificationError("Bitte zuerst einen Discord Server auswaehlen.");
        notificationStatusText.textContent = "Notification-Check konnte nicht gestartet werden.";
        return;
      }}
      setError("");
      setNotificationError("");
      statusText.textContent = "Notifications werden jetzt manuell geprueft...";
      notificationStatusText.textContent = "Notifications werden jetzt manuell geprueft...";
      try {{
        const response = await fetch(`${{apiBaseUrl}}/api/guilds/${{guildId}}/notifications/check`, {{
          method: "POST",
          headers: getAuthHeaders(),
        }});
        const body = await response.json();
        if (!response.ok) throw new Error(body.error || `HTTP ${{response.status}}`);
        statusText.textContent = `Notification-Check abgeschlossen. Geprueft: ${{body.processed ?? 0}}.`;
        notificationStatusText.textContent = `Notification-Check abgeschlossen. Geprueft: ${{body.processed ?? 0}}.`;
      }} catch (error) {{
        setError(`Notification-Check fehlgeschlagen: ${{error.message}}`);
        setNotificationError(`Notification-Check fehlgeschlagen: ${{error.message}}`);
        statusText.textContent = "Notification-Check fehlgeschlagen.";
        notificationStatusText.textContent = "Notification-Check fehlgeschlagen.";
      }}
    }}

    async function loadLogs() {{
      const apiBaseUrl = normalizeBaseUrl(apiBaseUrlInput.value || DEFAULT_API_BASE_URL);
      const guildId = guildSelect.value;
      const limit = limitInput.value.trim() || "25";
      const eventType = eventTypeInput.value;
      if (!apiBaseUrl) {{ setError("Bitte zuerst die API Base URL eintragen."); return; }}
      if (!guildId) {{ setError("Bitte zuerst einen Discord Server auswaehlen."); return; }}
      if (!sessionToken && !apiTokenInput.value.trim()) {{
        setError("Bitte per Discord einloggen oder den Fallback API Token eintragen.");
        return;
      }}
      saveState();
      setError("");
      statusText.textContent = "Logs werden geladen...";
      const params = new URLSearchParams({{ limit }});
      if (eventType) params.set("event_type", eventType);
      try {{
        const response = await fetch(`${{apiBaseUrl}}/api/guilds/${{guildId}}/logs?${{params.toString()}}`, {{
          headers: getAuthHeaders(),
        }});
        const payload = await response.json();
        if (!response.ok) throw new Error(payload.error || `HTTP ${{response.status}}`);
        loadedStat.textContent = String(payload.items?.length ?? 0);
        renderEntries(payload.items || []);
        statusText.textContent = `Erfolgreich geladen: ${{payload.items?.length ?? 0}} Log-Eintraege.`;
      }} catch (error) {{
        loadedStat.textContent = "0";
        entries.innerHTML = '<div class="empty">Keine Daten dargestellt.</div>';
        setError(`Abruf fehlgeschlagen: ${{error.message}}`);
        statusText.textContent = "Fehler beim Laden.";
      }}
    }}

    async function saveTicketPanel() {{
      const guildId = guildSelect.value;
      const apiBaseUrl = normalizeBaseUrl(apiBaseUrlInput.value || DEFAULT_API_BASE_URL);
      const wasEditing = Boolean(editingPanelId);
      const payload = {{
        channel_id: ticketChannelSelect.value,
        category_ids: getSelectedValues(ticketCategorySelect),
        category_id: ticketCategorySelect.value || "",
        support_role_id: ticketSupportRoleSelect.value,
        title: ticketTitleInput.value.trim(),
        description_text: ticketDescriptionInput.value.trim(),
        welcome_message: ticketWelcomeInput.value.trim(),
        topic_options: parseTopicOptions(ticketTopicsInput.value),
        topic_routes: readTicketTopicRoutesFromForm(),
      }};

      if (!guildId) {{ setError("Bitte zuerst einen Discord Server auswaehlen."); return; }}
      if (!payload.channel_id || !payload.title || !payload.description_text) {{
        setError("Bitte Channel, Titel und Beschreibung fuellen.");
        return;
      }}

      setError("");
      saveState();
      statusText.textContent = editingPanelId ? "Ticket-Panel wird gespeichert..." : "Ticket-Panel wird erstellt...";
      try {{
        const endpoint = editingPanelId
          ? `${{apiBaseUrl}}/api/guilds/${{guildId}}/tickets/panels/${{editingPanelId}}`
          : `${{apiBaseUrl}}/api/guilds/${{guildId}}/tickets/panels`;
        const method = editingPanelId ? "PATCH" : "POST";
        const response = await fetch(endpoint, {{
          method,
          headers: {{
            ...getAuthHeaders(),
            "Content-Type": "application/json",
          }},
          body: JSON.stringify(payload),
        }});
        const body = await response.json();
        if (!response.ok) throw new Error(body.error || `HTTP ${{response.status}}`);
        resetTicketForm();
        await loadOverview();
        statusText.textContent = wasEditing ? "Ticket-Panel gespeichert." : "Ticket-Panel erstellt.";
      }} catch (error) {{
        setError(`Ticket-Panel fehlgeschlagen: ${{error.message}}`);
        statusText.textContent = "Ticket-Panel konnte nicht gespeichert werden.";
      }}
    }}

    async function deleteTicketPanel(panelId) {{
      const guildId = guildSelect.value;
      const apiBaseUrl = normalizeBaseUrl(apiBaseUrlInput.value || DEFAULT_API_BASE_URL);
      if (!guildId || !panelId) return;
      setError("");
      statusText.textContent = "Ticket-Panel wird geloescht...";
      try {{
        const response = await fetch(`${{apiBaseUrl}}/api/guilds/${{guildId}}/tickets/panels/${{panelId}}`, {{
          method: "DELETE",
          headers: getAuthHeaders(),
        }});
        const body = await response.json();
        if (!response.ok) throw new Error(body.error || `HTTP ${{response.status}}`);
        if (String(editingPanelId) === String(panelId)) resetTicketForm();
        await loadOverview();
        statusText.textContent = "Ticket-Panel geloescht.";
      }} catch (error) {{
        setError(`Loeschen fehlgeschlagen: ${{error.message}}`);
        statusText.textContent = "Ticket-Panel konnte nicht geloescht werden.";
      }}
    }}

    async function runTicketAction(ticketId, action) {{
      const guildId = guildSelect.value;
      const apiBaseUrl = normalizeBaseUrl(apiBaseUrlInput.value || DEFAULT_API_BASE_URL);
      if (!guildId || !ticketId) return;
      setError("");
      statusText.textContent = `Ticket-Aktion '${{action}}' wird ausgefuehrt...`;
      try {{
        const response = await fetch(`${{apiBaseUrl}}/api/guilds/${{guildId}}/tickets/${{ticketId}}/${{action}}`, {{
          method: "POST",
          headers: getAuthHeaders(),
        }});
        const body = await response.json();
        if (!response.ok) throw new Error(body.error || `HTTP ${{response.status}}`);
        await loadOverview();
        statusText.textContent = `Ticket-Aktion '${{action}}' erfolgreich.`;
      }} catch (error) {{
        setError(`Ticket-Aktion fehlgeschlagen: ${{error.message}}`);
        statusText.textContent = "Ticket-Aktion fehlgeschlagen.";
      }}
    }}

    async function saveTicketNote(ticketId, noteText) {{
      const guildId = guildSelect.value;
      const apiBaseUrl = normalizeBaseUrl(apiBaseUrlInput.value || DEFAULT_API_BASE_URL);
      if (!guildId || !ticketId) return;
      if (!noteText.trim()) {{
        setError("Bitte zuerst einen Notiz-Text eintragen.");
        return;
      }}
      setError("");
      statusText.textContent = "Team-Notiz wird gespeichert...";
      try {{
        const response = await fetch(`${{apiBaseUrl}}/api/guilds/${{guildId}}/tickets/${{ticketId}}/note`, {{
          method: "POST",
          headers: {{
            ...getAuthHeaders(),
            "Content-Type": "application/json",
          }},
          body: JSON.stringify({{ note_text: noteText.trim() }}),
        }});
        const body = await response.json();
        if (!response.ok) throw new Error(body.error || `HTTP ${{response.status}}`);
        await loadOverview();
        statusText.textContent = "Team-Notiz gespeichert.";
      }} catch (error) {{
        setError(`Notiz fehlgeschlagen: ${{error.message}}`);
        statusText.textContent = "Notiz konnte nicht gespeichert werden.";
      }}
    }}

    for (const button of panelViewButtons) {{
      button.addEventListener("click", () => {{
        setActivePanelView(button.getAttribute("data-nav-view"));
        saveState();
      }});
    }}

    document.getElementById("loadButton").addEventListener("click", () => {{
      setActivePanelView("logs");
      saveState();
      loadLogs();
    }});
    document.getElementById("saveButton").addEventListener("click", saveState);
    document.getElementById("reloadOverviewButton").addEventListener("click", loadOverview);
    ticketTopicsInput.addEventListener("input", () => {{
      const existingRoutes = readTicketTopicRoutesFromForm();
      renderTicketTopicRoutes(parseTopicOptions(ticketTopicsInput.value), existingRoutes);
    }});
    saveStatsButton.addEventListener("click", saveStats);
    refreshStatsButton.addEventListener("click", refreshStatsNow);
    resetStatsButton.addEventListener("click", resetStatsForm);
    statsMetricSelect.addEventListener("change", () => {{
      statsTemplateInput.value = getDefaultStatsTemplate(statsMetricSelect.value);
      updateStatsTargetVisibility();
    }});
    document.getElementById("saveTicketPanelButton").addEventListener("click", saveTicketPanel);
    cancelTicketEditButton.addEventListener("click", resetTicketForm);
    saveNotificationButton.addEventListener("click", saveNotification);
    cancelNotificationEditButton.addEventListener("click", resetNotificationForm);
    saveVerificationButton.addEventListener("click", saveVerification);
    resetVerificationButton.addEventListener("click", resetVerificationForm);
    deleteVerificationButton.addEventListener("click", deleteVerification);
    verificationCaptchaSelect.addEventListener("change", updateVerificationCaptchaState);
    document.getElementById("checkNotificationsButton").addEventListener("click", checkNotificationsNow);
    document.getElementById("discordLoginButton").addEventListener("click", () => {{
      const apiBaseUrl = normalizeBaseUrl(apiBaseUrlInput.value || DEFAULT_API_BASE_URL);
      window.location.href = `${{apiBaseUrl}}/api/oauth/discord/login`;
    }});
    function logoutPanelSession() {{
      sessionToken = "";
      preferredGuildId = "";
      currentOverview = null;
      currentSession = null;
      currentPanelView = "overview";
      renderSession(null);
      guildSelect.value = "";
      selectedGuildIdText.textContent = "-";
      selectedGuildNameText.textContent = "Noch kein Server ausgewaehlt.";
      statsList.innerHTML = '<div class="empty">Discord-Session getrennt.</div>';
      notificationList.innerHTML = '<div class="empty">Discord-Session getrennt.</div>';
      verificationCurrentCard.innerHTML = '<div class="empty">Discord-Session getrennt.</div>';
      ticketPanelsList.innerHTML = '<div class="empty">Discord-Session getrennt.</div>';
      activeTicketsList.innerHTML = '<div class="empty">Discord-Session getrennt.</div>';
      statsCountStat.textContent = "0";
      notificationCountStat.textContent = "0";
      ticketPanelCountStat.textContent = "0";
      activeTicketCountStat.textContent = "0";
      resetStatsForm();
      resetTicketForm();
      resetNotificationForm();
      resetVerificationForm();
      setOauthError("");
      statusText.textContent = "Discord-Session lokal entfernt.";
      saveState();
      updateGateState();
    }}
    changeGuildButton.addEventListener("click", () => {{
      guildSelect.value = "";
      preferredGuildId = "";
      currentOverview = null;
      currentPanelView = "overview";
      selectedGuildIdText.textContent = "-";
      selectedGuildNameText.textContent = "Noch kein Server ausgewaehlt.";
      statsList.innerHTML = '<div class="empty">Waehle zuerst einen Server aus.</div>';
      notificationList.innerHTML = '<div class="empty">Waehle zuerst einen Server aus.</div>';
      verificationCurrentCard.innerHTML = '<div class="empty">Waehle zuerst einen Server aus.</div>';
      ticketPanelsList.innerHTML = '<div class="empty">Waehle zuerst einen Server aus.</div>';
      activeTicketsList.innerHTML = '<div class="empty">Waehle zuerst einen Server aus.</div>';
      statsCountStat.textContent = "0";
      notificationCountStat.textContent = "0";
      ticketPanelCountStat.textContent = "0";
      activeTicketCountStat.textContent = "0";
      resetStatsForm();
      resetTicketForm();
      resetNotificationForm();
      resetVerificationForm();
      saveState();
      updateGateState();
      statusText.textContent = "Bitte waehle einen anderen Server aus.";
    }});
    headerLogoutButton.addEventListener("click", logoutPanelSession);
    selectGuildButton.addEventListener("click", () => {{
      preferredGuildId = guildSelect.value;
      saveState();
      updateGateState();
      loadOverview();
    }});
    guildSelect.addEventListener("change", () => {{
      preferredGuildId = guildSelect.value;
      selectedGuildIdText.textContent = guildSelect.value || "-";
      const guild = currentSession?.guilds?.find((entry) => String(entry.id) === String(guildSelect.value));
      selectedGuildNameText.textContent = guild?.name || "Noch kein Server ausgewaehlt.";
      saveState();
      updateGateState();
    }});

    function hideSiteNotice() {{
      siteNoticeOverlay.classList.add("hidden");
      document.body.classList.remove("notice-open");
      localStorage.setItem(SITE_NOTICE_KEY, "dismissed");
    }}

    if (localStorage.getItem(SITE_NOTICE_KEY) === "dismissed") {{
      siteNoticeOverlay.classList.add("hidden");
    }} else {{
      document.body.classList.add("notice-open");
    }}

    siteNoticeConfirm.addEventListener("click", hideSiteNotice);
    siteNoticeClose.addEventListener("click", hideSiteNotice);

    loadSavedState();
    resetStatsForm();
    setActivePanelView(currentPanelView);
    readHashState();
    fetchPanelSession().then(() => {{
      if (guildSelect.value) loadOverview();
    }});
  </script>
</body>
</html>
"""
