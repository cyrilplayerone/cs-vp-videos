#!/usr/bin/env python3
"""Envoie la vidéo du jour dans les brouillons (boîte de réception) TikTok du compte.

API officielle TikTok (Content Posting API, envoi en brouillon, portée video.upload).
Secrets attendus (GitHub → Settings → Secrets → Actions) : TIKTOK_CLIENT_KEY, TIKTOK_CLIENT_SECRET.
Le jeton de renouvellement est gardé chiffré (avec le client secret) dans state/tiktok.enc.
N'affiche jamais un jeton : les journaux de ce dépôt sont publics.
"""
import datetime, json, os, subprocess, sys, time, urllib.parse, urllib.request, zoneinfo

API = "https://open.tiktokapis.com"
RAW = "https://raw.githubusercontent.com/cyrilplayerone/cs-vp-videos/refs/heads/claude/videos/{}.mp4"
REDIRECT = "https://cyrilplayerone.github.io/cs-vp-videos/callback.html"
STATE, SENT = "state/tiktok.enc", "state/envoyes.json"
KEY, SECRET = os.environ.get("TIKTOK_CLIENT_KEY", "").strip(), os.environ.get("TIKTOK_CLIENT_SECRET", "").strip()
if not KEY or not SECRET:
    print("::notice::Appli TikTok pas encore configurée (secrets TIKTOK_CLIENT_KEY / TIKTOK_CLIENT_SECRET absents) : rien à faire.")
    sys.exit(0)


def req(method, url, data=None, headers=None, form=False):
    h = dict(headers or {})
    if data is not None:
        if form:
            data = urllib.parse.urlencode(data).encode(); h["Content-Type"] = "application/x-www-form-urlencoded"
        elif not isinstance(data, bytes):
            data = json.dumps(data).encode(); h["Content-Type"] = "application/json; charset=UTF-8"
    r = urllib.request.Request(url, data=data, headers=h, method=method)
    try:
        with urllib.request.urlopen(r, timeout=300) as f:
            body = f.read()
    except urllib.error.HTTPError as e:
        body = e.read()
        print(f"HTTP {e.code} sur {url.split('?')[0]}"); print(body[:500].decode(errors="replace")); sys.exit(1)
    return json.loads(body) if body else {}


def crypt(args, data):
    return subprocess.run(["openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-iter", "200000", "-a", "-A", *args, "-pass", "env:TIKTOK_CLIENT_SECRET"],
                          input=data, capture_output=True, check=True).stdout


def tokens():
    code = os.environ.get("CODE", "").strip()
    if code:
        d = {"client_key": KEY, "client_secret": SECRET, "code": urllib.parse.unquote(code),
             "grant_type": "authorization_code", "redirect_uri": REDIRECT}
    else:
        if not os.path.exists(STATE):
            print("::notice::Pas encore connecté à TikTok : lance une première fois avec le code d'autorisation. Rien à faire.")
            sys.exit(0)
        refresh = crypt(["-d"], open(STATE, "rb").read()).decode()
        d = {"client_key": KEY, "client_secret": SECRET, "grant_type": "refresh_token", "refresh_token": refresh}
    t = req("POST", API + "/v2/oauth/token/", d, form=True)
    if "access_token" not in t:
        print("Échec de l'authentification :", t.get("error"), t.get("error_description")); sys.exit(1)
    for k in ("access_token", "refresh_token"):
        print(f"::add-mask::{t[k]}")
    open(STATE, "wb").write(crypt([], t["refresh_token"].encode()))
    print("Connexion OK. Portées :", t.get("scope"), "| renouvellement valable", t.get("refresh_expires_in", 0) // 86400, "jours")
    return t["access_token"]


def main():
    acc = tokens()
    auth = {"Authorization": "Bearer " + acc}
    u = req("GET", API + "/v2/user/info/?fields=display_name", headers=auth)
    print("Compte connecté :", u.get("data", {}).get("user", {}).get("display_name"))

    jour = datetime.datetime.now(zoneinfo.ZoneInfo("Europe/Paris")).date().isoformat()
    video = os.environ.get("VIDEO", "").strip()
    if not video:
        if os.environ.get("CODE", "").strip():
            print("Première connexion faite. Aucune vidéo envoyée (champ « video » vide)."); return
        plan = json.load(open("docs/planning.json", encoding="utf-8"))
        if jour not in plan:
            print(f"Aucune vidéo prévue le {jour}."); return
        video = plan[jour]["video"]
    sent = json.load(open(SENT)) if os.path.exists(SENT) else {}
    if not os.environ.get("VIDEO") and sent.get(jour) == video:
        print(f"Vidéo {video} déjà envoyée aujourd'hui."); return

    mp4 = urllib.request.urlopen(RAW.format(video), timeout=300).read()
    n = len(mp4)
    if not 1_000_000 < n <= 64_000_000:
        sys.exit(f"Taille inattendue pour {video}.mp4 : {n} octets")
    init = req("POST", API + "/v2/post/publish/inbox/video/init/",
               {"source_info": {"source": "FILE_UPLOAD", "video_size": n, "chunk_size": n, "total_chunk_count": 1}}, auth)
    if init.get("error", {}).get("code") != "ok":
        print("Échec init :", init.get("error")); sys.exit(1)
    pid, url = init["data"]["publish_id"], init["data"]["upload_url"]
    req("PUT", url, mp4, {"Content-Type": "video/mp4", "Content-Length": str(n), "Content-Range": f"bytes 0-{n-1}/{n}"})
    for _ in range(40):
        time.sleep(15)
        s = req("POST", API + "/v2/post/publish/status/fetch/", {"publish_id": pid}, auth)
        st = s.get("data", {}).get("status")
        print("Statut :", st)
        if st == "SEND_TO_USER_INBOX" or st == "PUBLISH_COMPLETE":
            sent[jour] = video
            json.dump(sent, open(SENT, "w"), indent=1)
            print(f"✅ Vidéo {video} dans tes brouillons TikTok. Description : https://cyrilplayerone.github.io/cs-vp-videos/aujourdhui.html")
            return
        if st == "FAILED":
            print("❌ Échec TikTok :", s.get("data", {}).get("fail_reason")); sys.exit(1)
    sys.exit("❌ Délai dépassé sans confirmation de TikTok.")


if __name__ == "__main__":
    main()
