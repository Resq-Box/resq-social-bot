#!/usr/bin/env python3
"""RESQ-BOX Social-Bot: Wochenpaket rendern.

Aufruf:  python3 render.py <batch.json> --src <Fotos & Videos-Ordner> --out <posts-Ordner>

batch.json beschreibt die Beiträge einer Woche (Texte schreibt Claude):
{
 "woche": "2026-KW50",
 "posts": [
  {"id": "2026-12-08-reel", "typ": "reel", "wann": "2026-12-08T18:30",
   "kanaele": ["instagram", "tiktok"], "text": "...", "tiktok_text": "... (optional)",
   "ton": "original" | "stumm",
   "musik": "Musik/track.mp3" (optional, lizenzierte Musik), "musik_lautstaerke": 0.35,
   "overlay": [{"text": "Strom weg?", "von": 0, "bis": 2.5}],
   "quellen": [{"datei": "Reel 1 (1).mov", "start": 3, "dauer": 6, "fokus": [0.5, 0.5]},
               {"datei": "Fotos/IMG_3876.jpg", "dauer": 2.5, "fokus": [0.5, 0.5]}]},
  {"id": "...", "typ": "feed" | "karussell" | "story", ...}
 ]
}
Typen: feed (1 Bild, 4:5), karussell (2-10 Bilder, 4:5), story (1 Bild oder Video, 9:16), reel (Video, 9:16).
Ausgabe: <out>/<id>/post.json + Medien, <out>/../vorschau/<woche>.html, TikTok-Dateien in <out>/../tiktok/<woche>/.
"""
import argparse, json, os, shutil, subprocess, sys, tempfile, html, datetime
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

FEED = (1080, 1350)
VERT = (1080, 1920)
FONTS = ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "C:/Windows/Fonts/arialbd.ttf",
         "/usr/share/fonts/opentype/urw-base35/NimbusSans-Bold.otf"]
VIDEO_EXT = (".mov", ".mp4", ".m4v")


def font():
    for f in FONTS:
        if os.path.exists(f):
            return f
    sys.exit("Keine Schrift für Overlays gefunden")


def cover(img, size, fokus=(0.5, 0.5)):
    """Bild auf Zielgrösse zuschneiden (wie CSS object-fit: cover), mit Fokuspunkt."""
    img = ImageOps.exif_transpose(img).convert("RGB")
    tw, th = size
    s = max(tw / img.width, th / img.height)
    w, h = round(img.width * s), round(img.height * s)
    img = img.resize((w, h), Image.LANCZOS)
    x = int((w - tw) * fokus[0]); y = int((h - th) * fokus[1])
    return img.crop((x, y, x + tw, y + th))


def vertical(img, fokus=(0.5, 0.5), fit="unscharf"):
    """9:16. fit="unscharf": Querformat mittig auf unscharfem Hintergrund; fit="fuellen": formatfüllend zuschneiden."""
    img = ImageOps.exif_transpose(img).convert("RGB")
    if fit == "fuellen" or img.height / img.width >= 1.2:
        return cover(img, VERT, fokus)
    bg = cover(img, VERT, fokus).filter(ImageFilter.GaussianBlur(40))
    bg = Image.blend(bg, Image.new("RGB", VERT, (0, 0, 0)), 0.45)
    fg = img.copy(); fg.thumbnail((VERT[0], VERT[1]), Image.LANCZOS)
    bg.paste(fg, ((VERT[0] - fg.width) // 2, (VERT[1] - fg.height) // 2))
    return bg


def text_overlay(img, text, y_rel=0.16):
    """Kurzer Text auf Bild (Story/Feed), weiss auf halbtransparentem Balken."""
    img = img.convert("RGBA"); W = img.width
    f = ImageFont.truetype(font(), int(W * 0.062))
    d0 = ImageDraw.Draw(img)
    box = d0.multiline_textbbox((0, 0), text, font=f, spacing=14, align="center")
    tw, th = box[2] - box[0], box[3] - box[1]; pad = int(W * 0.035)
    x = (W - tw) // 2; y = int(img.height * y_rel)
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0)); d = ImageDraw.Draw(layer)
    d.rounded_rectangle((x - pad, y - pad, x + tw + pad, y + th + pad * 1.3), radius=18, fill=(0, 0, 0, 150))
    d.multiline_text((x - box[0], y - box[1]), text, font=f, fill="white", spacing=14, align="center")
    return Image.alpha_composite(img, layer).convert("RGB")


def has_audio(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index",
                        "-of", "csv=p=0", path], capture_output=True, text=True)
    return bool(r.stdout.strip())


def render_video(post, src, out_file, tmp):
    """Reel / Video-Story aus Videoausschnitten und/oder Fotos (mit leichtem Zoom) zusammensetzen."""
    args, chains, vlabels, alabels = [], [], [], []
    stumm = post.get("ton", "stumm") == "stumm"
    W, H = VERT
    for i, q in enumerate(post["quellen"]):
        path = os.path.join(src, q["datei"]); fx, fy = q.get("fokus", [0.5, 0.5]); d = float(q["dauer"])
        if not os.path.exists(path):
            sys.exit(f"Quelle fehlt: {path}")
        if path.lower().endswith(VIDEO_EXT):
            args += ["-ss", str(q.get("start", 0)), "-t", str(d), "-i", path]
            chains.append(f"[{i}:v]scale={W}:{H}:force_original_aspect_ratio=increase,"
                          f"crop={W}:{H}:(iw-{W})*{fx}:(ih-{H})*{fy},fps=30,setsar=1,format=yuv420p,"
                          f"trim=0:{d},setpts=PTS-STARTPTS[v{i}]")
            if not stumm and has_audio(path):
                chains.append(f"[{i}:a]aresample=44100,aformat=channel_layouts=stereo,atrim=0:{d},asetpts=PTS-STARTPTS[a{i}]")
            else:
                chains.append(f"anullsrc=r=44100:cl=stereo,atrim=0:{d}[a{i}]")
        else:
            still = os.path.join(tmp, f"still{i}.jpg")
            vertical(Image.open(path), (fx, fy), q.get("fit", "fuellen")).resize((W * 2, H * 2), Image.LANCZOS).save(still, quality=92)
            n = int(d * 30)
            args += ["-loop", "1", "-t", str(d), "-i", still]
            chains.append(f"[{i}:v]zoompan=z='min(zoom+0.0007,1.06)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
                          f":d={n}:s={W}x{H}:fps=30,setsar=1,format=yuv420p,trim=0:{d},setpts=PTS-STARTPTS[v{i}]")
            chains.append(f"anullsrc=r=44100:cl=stereo,atrim=0:{d}[a{i}]")
        vlabels.append(f"[v{i}][a{i}]")
    n = len(post["quellen"])
    chains.append("".join(vlabels) + f"concat=n={n}:v=1:a=1[vc][ac0]")
    total = sum(float(q["dauer"]) for q in post["quellen"])
    if post.get("musik"):
        mpath = os.path.join(src, post["musik"])
        if not os.path.exists(mpath):
            sys.exit(f"Musik fehlt: {mpath}")
        mi = n  # nächster Input-Index
        args += ["-stream_loop", "-1", "-i", mpath]
        vol = post.get("musik_lautstaerke", 0.35 if not stumm else 0.8)
        fade = min(2.0, total / 4)
        chains.append(f"[{mi}:a]aresample=44100,aformat=channel_layouts=stereo,atrim=0:{total},asetpts=PTS-STARTPTS,"
                      f"volume={vol},afade=t=in:d=0.5,afade=t=out:st={total - fade}:d={fade}[mus]")
        chains.append("[ac0][mus]amix=inputs=2:duration=first:normalize=0[ac]")
    else:
        chains.append("[ac0]anull[ac]")
    last = "vc"
    for k, o in enumerate(post.get("overlay", [])):
        tf = os.path.join(tmp, f"ov{k}.txt")
        open(tf, "w", encoding="utf-8").write(o["text"])
        tf_esc = tf.replace("\\", "/").replace(":", "\\:")
        chains.append(f"[{last}]drawtext=fontfile='{font()}':textfile='{tf_esc}':fontcolor=white:fontsize=72"
                      f":line_spacing=12:box=1:boxcolor=black@0.55:boxborderw=28:x=(w-text_w)/2:y=h*0.18"
                      f":enable='between(t,{o.get('von', 0)},{o.get('bis', 3)})'[o{k}]")
        last = f"o{k}"
    cmd = ["ffmpeg", "-y", "-v", "error", *args, "-filter_complex", ";".join(chains), "-map", f"[{last}]",
           "-map", "[ac]", "-c:v", "libx264", "-profile:v", "high", "-preset", "medium", "-crf", "21",
           "-maxrate", "8M", "-bufsize", "16M", "-pix_fmt", "yuv420p", "-r", "30", "-c:a", "aac", "-b:a", "128k",
           "-ar", "44100", "-movflags", "+faststart", out_file]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"ffmpeg-Fehler bei {post['id']}:\n{r.stderr[-1500:]}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("batch"); ap.add_argument("--src", required=True); ap.add_argument("--out", required=True)
    ap.add_argument("--used", help="used.json (bereits verwendete Quellen)")
    ap.add_argument("--nur", help="nur diese Post-ID rendern")
    ap.add_argument("--neu", action="store_true", help="auch bereits fertige Posts neu rendern")
    a = ap.parse_args()
    batch = json.load(open(a.batch, encoding="utf-8"))
    woche = batch["woche"]; base = os.path.dirname(os.path.abspath(a.out))
    tik_dir = os.path.join(base, "tiktok", woche); os.makedirs(tik_dir, exist_ok=True)
    used = json.load(open(a.used, encoding="utf-8")) if a.used and os.path.exists(a.used) else {}
    karten = []
    for p in batch["posts"]:
        d = os.path.join(a.out, p["id"]); os.makedirs(d, exist_ok=True)
        if a.nur and p["id"] != a.nur:
            continue
        if os.path.exists(os.path.join(d, "post.json")) and not a.neu:
            print("schon fertig", p["id"]); continue
        typ = p["typ"]; medien = []
        with tempfile.TemporaryDirectory() as tmp:
            is_video = typ == "reel" or (typ == "story" and (len(p["quellen"]) > 1 or
                                         p["quellen"][0]["datei"].lower().endswith(VIDEO_EXT)))
            if is_video:
                f = "video.mp4"; render_video(p, a.src, os.path.join(d, f), tmp); medien = [f]
            else:
                size = VERT if typ == "story" else FEED
                for k, q in enumerate(p["quellen"], 1):
                    img = Image.open(os.path.join(a.src, q["datei"]))
                    fok = tuple(q.get("fokus", [0.5, 0.5]))
                    if typ == "story":
                        out = vertical(img, fok, q.get("fit", "unscharf"))
                    elif p.get("format") == "original":
                        # Querformat behalten (Instagram erlaubt bis 1.91:1), Breite 1080
                        im = ImageOps.exif_transpose(img).convert("RGB")
                        r = min(max(im.width / im.height, 0.8), 1.91)
                        out = cover(im, (1080, round(1080 / r)), fok)
                    else:
                        out = cover(img, size, fok)
                    if q.get("overlay"):
                        out = text_overlay(out, q["overlay"])
                    f = f"bild{k}.jpg"; out.save(os.path.join(d, f), quality=90, optimize=True); medien.append(f)
        kanaele_p = list(p.get("kanaele", ["instagram"]))
        if ("tiktok" in kanaele_p and is_video and p.get("ton", "stumm") == "stumm"
                and not p.get("musik") and not p.get("tiktok_video")):
            # Auswertung 15.12.2026: stumme Foto-Videos bekamen auf TikTok 0 Aufrufe (13.12., Mai).
            print(f"WARNUNG {p['id']}: stummes Video ohne Musik -> nicht auf TikTok (Feld 'musik' setzen)")
            kanaele_p.remove("tiktok")
        p["kanaele"] = kanaele_p
        post = {"id": p["id"], "typ": typ, "wann": p["wann"], "kanaele": p.get("kanaele", ["instagram"]),
                "text": p.get("text", ""), "tiktok_text": p.get("tiktok_text", p.get("text", "")),
                "medien": medien, "quellen": [q["datei"] for q in p["quellen"]],
                "status": p.get("status", "entwurf"), "woche": woche}
        if "tiktok" in post["kanaele"]:
            post["tiktok_wann"] = p.get("tiktok_wann", p["wann"])  # Zeitpunkt für Buffer/TikTok (Zürich)
        json.dump(post, open(os.path.join(d, "post.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        if "tiktok" in post["kanaele"]:
            stamp = p.get("tiktok_wann", p["wann"])[:16].replace(":", "").replace("T", "_")
            for m in medien:
                shutil.copy(os.path.join(d, m), os.path.join(tik_dir, f"{stamp}_{p['id']}_{m}"))
            open(os.path.join(tik_dir, f"{stamp}_{p['id']}_text.txt"), "w", encoding="utf-8").write(post["tiktok_text"])
        for q in post["quellen"]:
            if p["id"] not in used.setdefault(q, []):
                used[q].append(p["id"])
        if a.used:
            json.dump(used, open(a.used, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print("OK", p["id"], medien, flush=True)
    if a.used:
        json.dump(used, open(a.used, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    # Vorschau
    vdir = os.path.join(base, "vorschau"); os.makedirs(vdir, exist_ok=True)
    karten = []
    for p in batch["posts"]:
        f = os.path.join(a.out, p["id"], "post.json")
        if os.path.exists(f):
            karten.append((json.load(open(f, encoding="utf-8")), os.path.dirname(f)))
    rows = []
    for post, d in sorted(karten, key=lambda x: x[0]["wann"]):
        rel = os.path.relpath(d, vdir).replace("\\", "/")
        m = "".join(f'<video src="{rel}/{x}" controls muted playsinline></video>' if x.endswith(".mp4")
                    else f'<img src="{rel}/{x}" loading="lazy">' for x in post["medien"])
        dt = datetime.datetime.fromisoformat(post["wann"]).strftime("%a %d.%m. %H:%M")
        st = post.get("status", "entwurf") + (f' ({post["hinweis"]})' if post.get("hinweis") else "")
        rows.append(f'<article><header><b>{dt}</b> · {post["typ"]} · {", ".join(post["kanaele"])} · <i>{html.escape(st)}</i>'
                    f'<code>{post["id"]}</code></header><div class="m">{m}</div>'
                    f'<pre>{html.escape(post["text"])}</pre></article>')
    page = f"""<!doctype html><html lang="de"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Vorschau {woche}</title><style>
body{{font-family:system-ui,sans-serif;background:#111;color:#eee;margin:0;padding:16px;max-width:1100px;margin:auto}}
h1{{font-size:22px}} article{{background:#1c1c1c;border-radius:12px;padding:14px;margin:0 0 16px}}
header{{display:flex;gap:8px;flex-wrap:wrap;align-items:center;color:#bbb}} header b{{color:#fff}} code{{margin-left:auto;color:#e23}}
.m{{display:flex;gap:8px;overflow-x:auto;margin:10px 0}} .m img,.m video{{height:340px;border-radius:8px}}
pre{{white-space:pre-wrap;font-family:inherit;background:#0b0b0b;padding:10px;border-radius:8px}}</style>
<h1>RESQ-BOX · Vorschau {woche}</h1><p>Zum Freigeben Claude im Projekt schreiben, z.B. «alles freigeben» oder «alles ausser 2026-12-10-story».</p>
{''.join(rows)}</html>"""
    open(os.path.join(vdir, f"{woche}.html"), "w", encoding="utf-8").write(page)
    print("Vorschau:", os.path.join(vdir, f"{woche}.html"))


if __name__ == "__main__":
    main()
