#!/usr/bin/env python3
"""TikTok über Buffer: freigegebene TikTok-Videos bei Buffer einplanen, Buffer postet sie zur Zeit.

Warum Buffer: TikTok lässt Eigenbau-Apps ohne Audit nur private Posts zu. Buffer ist offizieller
TikTok-Partner, hat einen Gratis-Plan mit API-Key und postet öffentlich.

Zugang nur aus Umgebungsvariablen (GitHub Secrets / Variables):
  BUFFER_API_KEY              (Secret, Buffer -> Settings -> API)
  BUFFER_TIKTOK_CHANNEL_ID    (optional; sonst wird der einzige TikTok-Kanal im Buffer-Konto genommen)

Regeln:
- nur Posts mit "tiktok" in kanaele, einem Feld "tiktok_wann" (Zürich-Zeit) und Freigabe
  (status freigegeben/veröffentlicht/fehler/verpasst; Instagram-Fehler blockieren TikTok nicht)
- eingeplant wird, sobald tiktok_wann höchstens EINPLANEN_TAGE in der Zukunft liegt
- schon vorbei, aber weniger als 24 h: sofort posten; mehr als 24 h: "verpasst"
- optional "tiktok_video": eigene Datei für TikTok (z. B. Kurzfassung), sonst das erste .mp4 aus medien
- Ergebnis steht in post.json unter "tiktok" (status eingeplant/gepostet/fehler/verpasst)
"""
import json, os, time, datetime, urllib.request, urllib.error
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Zurich")
API = "https://api.buffer.com"
UPLOAD = "https://uploads.buffer.com/uploads/url"
KEY = os.environ.get("BUFFER_API_KEY", "").strip()
CHANNEL = os.environ.get("BUFFER_TIKTOK_CHANNEL_ID", "").strip()
FREIGEGEBEN = {"freigegeben", "veröffentlicht", "fehler", "verpasst"}
EINPLANEN_TAGE = 8
MAX_VERSPAETUNG_H = 24
MAX_VERSUCHE = 3


class BufferFehler(Exception):
    pass


def _req(url, payload, extra_headers=None, timeout=120):
    h = {"Authorization": f"Bearer {KEY}", "Content-Type": "application/json"}
    h.update(extra_headers or {})
    req = urllib.request.Request(url, data=json.dumps(payload, ensure_ascii=False).encode(), headers=h, method="POST")
    try:
        r = urllib.request.urlopen(req, timeout=timeout)
        return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace").replace(KEY, "***")
        raise BufferFehler(f"HTTP {e.code}: {body[:600]}")


def gql(query):
    _, r = _req(API, {"query": query})
    if r.get("errors"):
        raise BufferFehler("GraphQL: " + "; ".join(e.get("message", "?") for e in r["errors"])[:600])
    return r["data"]


def s(v):
    """Python-String als GraphQL-String-Literal."""
    return json.dumps(v, ensure_ascii=False)


def organisation():
    orgs = gql("query { account { organizations { id name } } }")["account"]["organizations"]
    if not orgs:
        raise BufferFehler("Keine Organisation im Buffer-Konto gefunden")
    return orgs[0]["id"]


def kanaele(org):
    q = f"query {{ channels(input: {{ organizationId: {s(org)} }}) {{ id name service isQueuePaused }} }}"
    return gql(q)["channels"]


def tiktok_kanal(org):
    if CHANNEL:
        return CHANNEL
    tk = [c for c in kanaele(org) if c.get("service") == "tiktok"]
    if len(tk) != 1:
        raise BufferFehler(f"{len(tk)} TikTok-Kanäle in Buffer gefunden; BUFFER_TIKTOK_CHANNEL_ID setzen")
    return tk[0]["id"]


def video_hochladen(url, name, org):
    """Buffer holt das Video selbst von der öffentlichen Adresse (GitHub Pages) und gibt eine Asset-ID zurück."""
    _, r = _req(UPLOAD, {"url": url, "metadata": {"name": name, "organizationId": org}},
                {"Prefer": "wait=60"}, timeout=180)
    aid = r.get("id")
    if not aid:
        raise BufferFehler(f"Upload ohne Asset-ID: {json.dumps(r)[:300]}")
    warte = 5
    for _ in range(20):
        status = r.get("status", "ready") if r else "processing"
        if status == "ready":
            return aid
        if status == "failed":
            raise BufferFehler(f"Buffer konnte das Video nicht laden: {url}")
        time.sleep(warte); warte = min(warte * 2, 60)
        q = (f"query {{ assets(input: {{ organizationId: {s(org)}, ids: [{s(aid)}] }}) "
             f"{{ edges {{ node {{ id status }} }} }} }}")
        edges = gql(q)["assets"]["edges"]
        r = edges[0]["node"] if edges else None
    raise BufferFehler(f"Video {aid} nach mehreren Minuten noch nicht bereit")


def post_anlegen(kanal, text, asset_id, due_utc=None):
    zeit = f"mode: customScheduled, dueAt: {s(due_utc)}" if due_utc else "mode: shareNow"
    q = (f"mutation {{ createPost(input: {{ text: {s(text)}, channelId: {s(kanal)}, "
         f"schedulingType: automatic, {zeit}, assets: [{{ video: {{ id: {s(asset_id)} }} }}] }}) {{ "
         f"... on PostActionSuccess {{ post {{ id }} }} ... on MutationError {{ message }} }} }}")
    r = gql(q)["createPost"]
    if r.get("message") or not r.get("post"):
        raise BufferFehler(f"createPost: {r.get('message') or r}")
    return r["post"]["id"]


def check():
    if not KEY:
        print("TikTok/Buffer: BUFFER_API_KEY nicht gesetzt (TikTok wird übersprungen)")
        return
    org = organisation()
    print("Buffer-Organisation:", org)
    for c in kanaele(org):
        print(f"  Kanal {c['service']:<10} {c['name']:<30} id={c['id']} pausiert={c.get('isQueuePaused')}")


def faellige(posts, now):
    """posts: Liste (pfad, post). Liefert (pfad, post, wann, aktion) mit aktion einplanen/sofort/verpasst."""
    for path, post in posts:
        if "tiktok" not in post.get("kanaele", []) or not post.get("tiktok_wann"):
            continue
        if post.get("status") not in FREIGEGEBEN:
            continue
        tk = post.get("tiktok", {})
        if tk.get("status") in ("eingeplant", "gepostet", "verpasst") or tk.get("versuche", 0) >= MAX_VERSUCHE:
            continue
        wann = datetime.datetime.fromisoformat(post["tiktok_wann"]).replace(tzinfo=TZ)
        diff = (wann - now).total_seconds()
        if diff > EINPLANEN_TAGE * 86400:
            continue
        if diff > 600:
            yield path, post, wann, "einplanen"
        elif -diff <= MAX_VERSPAETUNG_H * 3600:
            yield path, post, wann, "sofort"
        else:
            yield path, post, wann, "verpasst"


def run(posts, base_url, save, dry=False):
    """Gibt (ok, fehler) zurück. save(path, post) schreibt post.json."""
    if not KEY:
        print("TikTok/Buffer: BUFFER_API_KEY nicht gesetzt, TikTok übersprungen")
        return 0, 0
    now = datetime.datetime.now(TZ)
    todo = list(faellige(posts, now))
    if not todo:
        print("TikTok: nichts einzuplanen")
        return 0, 0
    ok = fehler = 0
    org = kanal = None
    for path, post, wann, aktion in todo:
        tk = post.setdefault("tiktok", {})
        if aktion == "verpasst":
            tk.update(status="verpasst", hinweis=f"mehr als {MAX_VERSPAETUNG_H} h überfällig, nicht gepostet")
            if not dry:
                save(path, post)
            print("TIKTOK VERPASST", post["id"]); continue
        # eigene TikTok-Fassung (z. B. gekürzt) hat Vorrang vor dem Instagram-Video
        video = post.get("tiktok_video") or next((m for m in post.get("medien", []) if m.endswith(".mp4")), None)
        if not video:
            continue
        url = f"{base_url}/{post['id']}/{video}"
        try:
            if org is None:
                org = organisation(); kanal = tiktok_kanal(org)
            if dry:
                print("TIKTOK TEST OK (nichts eingeplant):", post["id"], aktion, wann.isoformat(), url); ok += 1; continue
            aid = video_hochladen(url, f"{post['id']}.mp4", org)
            due = None
            if aktion == "einplanen":
                due = wann.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
            pid = post_anlegen(kanal, post.get("tiktok_text") or post.get("text", ""), aid, due)
            tk.pop("fehler", None)
            tk.update(status="eingeplant" if due else "gepostet", buffer_post_id=pid,
                      geplant_fuer=wann.isoformat(timespec="minutes"),
                      uebergeben=datetime.datetime.now(TZ).isoformat(timespec="minutes"))
            save(path, post); ok += 1
            print("TIKTOK", tk["status"].upper(), post["id"], tk["geplant_fuer"])
        except (BufferFehler, urllib.error.URLError, KeyError, TypeError) as e:
            fehler += 1
            tk["versuche"] = tk.get("versuche", 0) + 1; tk["fehler"] = str(e)[:500]
            if tk["versuche"] >= MAX_VERSUCHE:
                tk["status"] = "fehler"
            if not dry:
                save(path, post)
            print("TIKTOK FEHLER", post["id"], e)
    return ok, fehler
