#!/usr/bin/env python3
"""RESQ-BOX Social-Bot: freigegebene, fällige Beiträge auf Instagram veröffentlichen.

Läuft stündlich als GitHub Action. Zugangsdaten nur aus Umgebungsvariablen (GitHub Secrets):
  META_PAGE_TOKEN, META_PAGE_ID, IG_USER_ID   (optional MEDIA_BASE_URL, GRAPH_VERSION)
Aufruf: python3 bot/publish.py [--dry] [--nur <post-id>] [--check]
  --dry    legt Medien-Container an und prüft sie, veröffentlicht nichts
  --check  prüft nur Token und Kontingent
TikTok: über Buffer (bot/tiktok_buffer.py), wenn BUFFER_API_KEY gesetzt ist.
Regeln: nur status "freigegeben", nur wenn Zeitpunkt (Zürich) erreicht, höchstens 3 pro Lauf,
mehr als 24 h überfällig -> "verpasst" (nicht mehr posten, z.B. abgelaufene Aktionen).
"""
import json, os, sys, time, glob, uuid, datetime, urllib.request, urllib.parse, urllib.error
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tiktok_buffer

TZ = ZoneInfo("Europe/Zurich")
V = os.environ.get("GRAPH_VERSION", "v21.0")
TOK = os.environ.get("META_PAGE_TOKEN", "").strip().strip('"').strip("'").strip().rstrip(",").strip('"')
PAGE = os.environ.get("META_PAGE_ID", "")
IG = os.environ.get("IG_USER_ID", "")
# Öffentliche Adresse der Medien: <BASE_URL>/<post-id>/<datei>
BASE_URL = (os.environ.get("MEDIA_BASE_URL") or "https://resq-box.github.io/resq-social-bot/posts").rstrip("/")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAX_PRO_LAUF = 3
MAX_VERSPAETUNG_H = 24


class ApiFehler(Exception):
    pass


def _open(req, timeout=120):
    try:
        return json.load(urllib.request.urlopen(req, timeout=timeout))
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")
        body = body.replace(TOK, "***") if TOK else body
        raise ApiFehler(f"HTTP {e.code}: {body[:600]}")


def call(method, path, **p):
    p["access_token"] = TOK
    data = urllib.parse.urlencode(p)
    url = f"https://graph.facebook.com/{V}/{path}"
    if method == "GET":
        return _open(urllib.request.Request(url + "?" + data))
    return _open(urllib.request.Request(url, data=data.encode(), method=method))


def upload_page_photo(path):
    """Bild unveröffentlicht auf die Facebook-Seite laden und dessen öffentliche CDN-Adresse nutzen.
    So braucht es keinen eigenen Webspace für Bilder."""
    b = uuid.uuid4().hex
    fields = {"published": "false", "temporary": "true", "access_token": TOK}
    body = b""
    for k, v in fields.items():
        body += f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
    body += (f'--{b}\r\nContent-Disposition: form-data; name="source"; filename="{os.path.basename(path)}"\r\n'
             f'Content-Type: image/jpeg\r\n\r\n').encode() + open(path, "rb").read() + f"\r\n--{b}--\r\n".encode()
    req = urllib.request.Request(f"https://graph.facebook.com/{V}/{PAGE}/photos", data=body, method="POST",
                                 headers={"Content-Type": f"multipart/form-data; boundary={b}"})
    pid = _open(req)["id"]
    imgs = call("GET", pid, fields="images")["images"]
    return max(imgs, key=lambda i: i["width"])["source"]


def image_url(post_dir, f):
    if BASE_URL:
        return f"{BASE_URL}/{os.path.basename(post_dir)}/{f}"
    return upload_page_photo(os.path.join(post_dir, f))


def video_container(path, media_type, caption=None):
    """Video-Container: per öffentlicher URL (Standard) oder, ohne BASE_URL, per Direkt-Upload."""
    p = {"media_type": media_type}
    if caption is not None:
        p["caption"] = caption
    if media_type == "REELS":
        p["share_to_feed"] = "true"
    if BASE_URL:
        d = os.path.dirname(path)
        return call("POST", f"{IG}/media", video_url=f"{BASE_URL}/{os.path.basename(d)}/{os.path.basename(path)}", **p)["id"]
    p["upload_type"] = "resumable"
    r = call("POST", f"{IG}/media", **p)
    cid, uri = r["id"], r.get("uri") or f"https://rupload.facebook.com/ig-api-upload/{V}/{r['id']}"
    data = open(path, "rb").read()
    req = urllib.request.Request(uri, data=data, method="POST", headers={
        "Authorization": f"OAuth {TOK}", "offset": "0", "file_size": str(len(data)),
        "Content-Type": "application/octet-stream"})
    print("  Upload an", uri.split("?")[0].replace(cid, "<id>"), len(data), "Bytes")
    print("  Antwort:", _open(req, timeout=600))
    return cid


def wait_ready(cid, tries=60):
    for _ in range(tries):
        s = call("GET", cid, fields="status_code,status").get("status_code")
        if s == "FINISHED":
            return
        if s in ("ERROR", "EXPIRED"):
            raise ApiFehler(f"Container {cid} Status {s}: {call('GET', cid, fields='status').get('status')}")
        time.sleep(5)
    raise ApiFehler(f"Container {cid} nach {tries*5}s nicht bereit")


def build_container(post, d):
    typ, med, cap = post["typ"], post["medien"], post.get("text", "")
    if typ == "reel":
        return video_container(os.path.join(d, med[0]), "REELS", cap)
    if typ == "story":
        if med[0].endswith(".mp4"):
            return video_container(os.path.join(d, med[0]), "STORIES")
        return call("POST", f"{IG}/media", media_type="STORIES", image_url=image_url(d, med[0]))["id"]
    if typ == "feed" or len(med) == 1:
        return call("POST", f"{IG}/media", image_url=image_url(d, med[0]), caption=cap)["id"]
    kids = [call("POST", f"{IG}/media", image_url=image_url(d, f), is_carousel_item="true")["id"] for f in med[:10]]
    for k in kids:
        wait_ready(k)
    return call("POST", f"{IG}/media", media_type="CAROUSEL", children=",".join(kids), caption=cap)["id"]


def token_pruefen():
    if not (TOK.startswith("EAA") and TOK.isalnum() and len(TOK) > 150):
        sys.exit(f"META_PAGE_TOKEN sieht falsch aus (Länge {len(TOK)}, Anfang {TOK[:3]!r}). "
                 "Erwartet: langer Wert, beginnt mit EAA, nur Buchstaben und Ziffern.")


def save(path, post):
    json.dump(post, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def main():
    dry = "--dry" in sys.argv
    nur = sys.argv[sys.argv.index("--nur") + 1] if "--nur" in sys.argv else None
    if not (TOK and IG and PAGE):
        sys.exit("Secrets fehlen: META_PAGE_TOKEN, META_PAGE_ID, IG_USER_ID")
    if "--check" in sys.argv:
        token_pruefen()
        print(f"Token: Länge {len(TOK)}, beginnt mit {TOK[:3]!r}, nur Buchstaben/Ziffern: {TOK.isalnum()}")
        try:
            tiktok_buffer.check()
        except Exception as e:
            print("TikTok/Buffer-Check fehlgeschlagen:", e)
        print(call("GET", IG, fields="username,media_count"))
        print(call("GET", f"{IG}/content_publishing_limit", fields="config,quota_usage"))
        for metr, extra in (("online_followers", {"period": "lifetime"}),
                            ("reach,follower_count", {"period": "day"})):
            try:
                print(metr, json.dumps(call("GET", f"{IG}/insights", metric=metr, **extra))[:3000])
            except ApiFehler as e:
                print("Insights", metr, "nicht verfügbar:", str(e)[:200])
        print(call("GET", IG, fields="followers_count,follows_count"))
        r = call("GET", f"{IG}/media", fields="id,timestamp,media_type,media_product_type,caption,permalink,like_count,comments_count", limit="50")
        for m in r.get("data", []):
            cap = (m.get("caption") or "").replace("\n", " ")[:70]
            ins = ""
            try:
                mt = "reach,views,saved,shares" if m.get("media_product_type") != "STORY" else "reach"
                d = call("GET", f"{m['id']}/insights", metric=mt)["data"]
                ins = " ".join(f"{x['name']}={x['values'][0]['value']}" for x in d)
            except ApiFehler as e:
                ins = "insights: " + str(e)[:80]
            print(m["timestamp"][:16], m.get("media_product_type"), m.get("media_type"),
                  f"likes={m.get('like_count')} komm={m.get('comments_count')}", ins, "|", cap[:50])
        return
    now = datetime.datetime.now(TZ)
    done, fehler = 0, 0
    for path in sorted(glob.glob(os.path.join(ROOT, "posts", "*", "post.json"))):
        post = json.load(open(path, encoding="utf-8")); d = os.path.dirname(path)
        if nur and post["id"] != nur:
            continue
        test_einzeln = dry and nur
        if "instagram" not in post.get("kanaele", []):
            continue
        if post.get("status") != "freigegeben" and not test_einzeln:
            continue
        ig = post.setdefault("instagram", {})
        if ig.get("permalink"):
            continue
        wann = datetime.datetime.fromisoformat(post["wann"]).replace(tzinfo=TZ)
        if wann > now and not (dry and nur):
            continue
        if (now - wann).total_seconds() > MAX_VERSPAETUNG_H * 3600 and not dry:
            post["status"] = "verpasst"; ig["hinweis"] = f"mehr als {MAX_VERSPAETUNG_H} h überfällig, nicht gepostet"
            save(path, post); print("VERPASST", post["id"]); continue
        if done >= MAX_PRO_LAUF:
            break
        token_pruefen()
        try:
            cid = ig.get("container") or build_container(post, d)
            wait_ready(cid)
            if dry:
                print("TEST OK (nichts veröffentlicht):", post["id"], cid); done += 1; continue
            ig["container"] = cid; save(path, post)
            mid = call("POST", f"{IG}/media_publish", creation_id=cid)["id"]
            ig.pop("container", None)
            ig.update(media_id=mid, permalink=call("GET", mid, fields="permalink").get("permalink"),
                      veroeffentlicht=datetime.datetime.now(TZ).isoformat(timespec="minutes"))
            post["status"] = "veröffentlicht"; save(path, post); done += 1
            print("VERÖFFENTLICHT", post["id"], ig["permalink"])
        except ApiFehler as e:
            fehler += 1
            ig["versuche"] = ig.get("versuche", 0) + 1; ig["fehler"] = str(e)[:500]; ig.pop("container", None)
            if ig["versuche"] >= 3:
                post["status"] = "fehler"
            if not dry:
                save(path, post)
            print("FEHLER", post["id"], e)
    alle = []
    for path in sorted(glob.glob(os.path.join(ROOT, "posts", "*", "post.json"))):
        post = json.load(open(path, encoding="utf-8"))
        if not nur or post["id"] == nur:
            alle.append((path, post))
    tk_ok, tk_fehler = tiktok_buffer.run(alle, BASE_URL, save, dry=dry)
    print(f"Fertig: Instagram {done} ok, {fehler} Fehler · TikTok {tk_ok} ok, {tk_fehler} Fehler")
    fehler += tk_fehler
    if fehler:
        sys.exit(1)  # macht den Lauf in GitHub rot -> E-Mail-Benachrichtigung


if __name__ == "__main__":
    main()
