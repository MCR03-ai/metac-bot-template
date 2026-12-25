# Lead-Engine fuer Spur B: mehrere KIs suchen Firmen mit Bezahlprodukt (wechselnde Suchwinkel),
# das Skript holt die Seiten selbst (Startseite, Preise, FAQ, AGB, Doku), zieht Kontaktadressen heraus
# und laesst eine guenstige KI Widersprueche suchen. Jedes Zitat wird gegen den echten Seitentext geprueft.
# Ergebnis: leads/out/<Datum>.md + .json. Kostenbremsen: MIN_REST_USD (Reserve) und MAX_RUN_USD (je Lauf, Standard 0,35 USD).
import concurrent.futures as cf
import datetime as dt
import html as htmlmod
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

# MODUS=cloud: OpenRouter (Websuche ueber die KIs). MODUS=lokal: eigenes Sprachmodell ueber eine
# OpenAI-kompatible Schnittstelle (Ollama, llama.cpp-Server, LM Studio) + eigene Suchmaschine SearXNG.
MODUS = os.environ.get("MODUS", "cloud")
LOKAL = MODUS == "lokal"
API = os.environ.get("LLM_BASE", "http://localhost:11434/v1" if LOKAL else "https://openrouter.ai/api/v1")
KEY = os.environ.get("OPENROUTER_API_KEY", "") or os.environ.get("LLM_KEY", "lokal")
LOKAL_MODELL = os.environ.get("LOKAL_MODELL", "qwen3:14b")
SEARXNG = os.environ.get("SEARXNG_URL", "http://localhost:8888")
SUCHEN_JE_WINKEL = int(os.environ.get("SUCHEN_JE_WINKEL", "8"))
MIN_REST_USD = float(os.environ.get("MIN_REST_USD", "5"))
MAX_RUN_USD = float(os.environ.get("MAX_RUN_USD", "0.35"))
WINKEL_JE_LAUF = int(os.environ.get("WINKEL_JE_LAUF", "15" if os.environ.get("MODUS") == "lokal" else "3"))
MAX_KANDIDATEN = int(os.environ.get("MAX_KANDIDATEN", "300" if os.environ.get("MODUS") == "lokal" else "30"))
D = os.environ.get("LEADS_DIR", "leads")

# Such-KIs: (Modell, Websuche-Plugin noetig?). Nicht verfuegbare werden uebersprungen.
# Guenstige zuerst: Perplexity Sonar (eigene Suche) + zwei guenstige Modelle mit Websuche-Plugin.
SUCHER = [("perplexity/sonar", False), ("deepseek/deepseek-v4.1-flash", True), ("z-ai/glm-5.3", True),
          ("perplexity/sonar-pro", False), ("qwen/qwen4-max", True), ("moonshotai/kimi-k3.1-pro", True)]
MAX_SUCHER = int(os.environ.get("MAX_SUCHER", "3"))
PRUEFER = ["deepseek/deepseek-v4.1-flash", "z-ai/glm-5.3", "qwen/qwen4-max"]

SEITEN_WORTE = ("pricing", "price", "plans", "faq", "terms", "tos", "legal", "refund", "billing",
                "docs", "help", "compare", "alternative", "vs", "about", "contact", "imprint", "privacy")
# Laender/Endungen, die Moritz' Regeln ausschliessen (Deutschland, uebrige EU im Zweifel)
EU = ("germany", "deutschland", "austria", "france", "italy", "spain", "netherlands", "belgium", "poland",
      "sweden", "denmark", "finland", "ireland", "portugal", "greece", "czech", "slovenia", "slovakia",
      "hungary", "romania", "bulgaria", "croatia", "estonia", "latvia", "lithuania", "luxembourg",
      "malta", "cyprus")
EU_TLD = (".de", ".at", ".fr", ".it", ".es", ".nl", ".be", ".pl", ".se", ".dk", ".fi", ".ie", ".pt", ".gr",
          ".cz", ".si", ".sk", ".hu", ".ro", ".bg", ".hr", ".ee", ".lv", ".lt", ".lu", ".mt", ".cy", ".eu")
KEINE_LEADS = ("google.", "apple.com", "microsoft.", "github.", "youtube.", "twitter.", "x.com", "reddit.",
               "linkedin.", "facebook.", "producthunt.", "ycombinator.", "tinylaunch.", "uneed.", "betalist.",
               "fazier.", "microlaunch.", "peerlist.", "appsumo.", "shopify.", "wordpress.", "medium.",
               "substack.", "crunchbase.", "techcrunch.", "g2.com", "capterra.", "indiehackers.", "stripe.com")

kosten = 0.0


def lies(name):
  return open(f"{D}/{name}", encoding="utf-8").read()


def call(path, body=None, timeout=300):
  req = urllib.request.Request(
    API + path, data=json.dumps(body).encode() if body is not None else None,
    headers={"Authorization": f"Bearer {KEY}", "Content-Type": "application/json"})
  with urllib.request.urlopen(req, timeout=timeout) as r:
    return json.loads(r.read())


def chat(model, prompt, web=False, maxt=4000, results=5):
  """Eine Anfrage, bei Ueberlast einmal wiederholen. Gibt (Text, Kosten) zurueck."""
  body = {"model": model, "messages": [{"role": "user", "content": prompt}], "max_tokens": maxt,
          "reasoning": {"effort": "low"}, "usage": {"include": True}}
  if LOKAL:
    body = {"model": model, "messages": [{"role": "user", "content": prompt}], "max_tokens": maxt,
            "temperature": 0.2}
  elif web:
    body["plugins"] = [{"id": "web", "max_results": results}]
  for versuch in range(2):
    try:
      r = call("/chat/completions", body, timeout=1800 if LOKAL else 300)
      msg = (r.get("choices") or [{}])[0].get("message") or {}
      text = re.sub(r"(?s)<think>.*?</think>", "", msg.get("content") or "").strip()  # Denkteil lokaler Modelle
      return text, float((r.get("usage") or {}).get("cost", 0) or 0)
    except urllib.error.HTTPError as e:
      if (e.code == 429 or e.code >= 500) and versuch == 0:
        time.sleep(20)
        continue
      return f"FEHLER HTTP {e.code}", 0.0
    except Exception as e:
      return f"FEHLER {str(e)[:200]}", 0.0
  return "", 0.0


# ---------- Lokale Suche (SearXNG) ----------

def searx(frage, seite=1):
  q = urllib.parse.urlencode({"q": frage, "format": "json", "pageno": seite})
  try:
    with urllib.request.urlopen(f"{SEARXNG}/search?{q}", timeout=40) as r:
      return json.loads(r.read()).get("results") or []
  except Exception as e:
    print(f"  SearXNG-Fehler bei {frage!r}: {e}", flush=True)
    return []


def lokale_suche(modell, basis, winkel_text):
  """Wie eine Such-KI: Anfragen ausdenken, mit SearXNG suchen, aus Titeln/Ausschnitten LEAD-Zeilen machen."""
  anfragen_text, _ = chat(modell, "Write " + str(SUCHEN_JE_WINKEL) + " different web search queries (English, "
                          "varied wording, some very specific, some unusual) for this research angle. One query per line, "
                          "no numbering, no quotes around the whole line.\n\nAngle: " + winkel_text, maxt=800)
  anfragen = [re.sub(r"^\s*(\d+[.)]|[-*\u2022])\s*", "", z).strip().strip('"') for z in anfragen_text.splitlines()]
  anfragen = [z for z in anfragen if len(z) > 6][:SUCHEN_JE_WINKEL]
  treffer, gesehen = [], set()
  for a in anfragen:
    for t in searx(a)[:10]:
      u = t.get("url") or ""
      if u and u not in gesehen:
        gesehen.add(u)
        treffer.append(f"- {t.get('title', '')} | {u} | {(t.get('content') or '')[:300]}")
  if not treffer:
    return "", 0.0
  block = "\n".join(treffer[:120])
  return chat(modell, basis + "\n\nYou cannot browse. Instead, here are web search results for the angle '"
              + winkel_text[:300] + "'. Use ONLY these results. A result may be the company itself or a list/article "
              "that names companies; take the company's own domain.\n\n" + block, maxt=3000)


# ---------- Seiten holen und auslesen ----------

def hole(url, groesse=900_000):
  try:
    req = urllib.request.Request(url, headers={
      "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36",
      "Accept-Language": "en-US,en;q=0.9"})
    with urllib.request.urlopen(req, timeout=20) as r:
      if "html" not in (r.headers.get("Content-Type") or "html"):
        return "", r.geturl()
      return r.read(groesse).decode("utf-8", "ignore"), r.geturl()
  except Exception:
    return "", url


def cf_mail(hexwert):
  """Cloudflare-Verschleierung aufloesen: erstes Byte ist der XOR-Schluessel."""
  try:
    b = bytes.fromhex(hexwert)
    return "".join(chr(x ^ b[0]) for x in b[1:])
  except Exception:
    return ""


MAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")


def mails_aus(html):
  funde = set(MAIL_RE.findall(urllib.parse.unquote(" ".join(re.findall(r'mailto:([^"\'?>\s]+)', html)))))
  for h in re.findall(r'data-cfemail=["\']?([0-9a-fA-F]+)', html) + re.findall(r"email-protection#([0-9a-fA-F]+)", html):
    funde.update(MAIL_RE.findall(cf_mail(h)))
  roh = re.sub(r"(?s)<(script|style|noscript|svg).*?</\1>", " ", html)
  funde.update(MAIL_RE.findall(re.sub(r"<[^>]+>", " ", roh)))
  schlecht = ("example.", "sentry", "wixpress", "@2x", ".png", ".jpg", ".webp", ".svg", "yourname", "you@",
              "name@", "email@", "user@", "jane@", "john@", "noreply", "no-reply", "domain.com", "company.com")
  return sorted(m.lower().strip(".") for m in funde if not any(s in m.lower() for s in schlecht))


def text_aus(html):
  t = re.sub(r"(?s)<(script|style|noscript|svg|template).*?</\1>", " ", html)
  t = re.sub(r"(?s)<!--.*?-->", " ", t)
  t = re.sub(r"<(br|/p|/div|/li|/h[1-6]|/tr|/section)[^>]*>", "\n", t, flags=re.I)
  t = htmlmod.unescape(re.sub(r"<[^>]+>", " ", t))
  t = re.sub(r"[ \t\r\f\v]+", " ", t)
  t = re.sub(r" *\n *", "\n", t)
  return re.sub(r"\n\s*\n+", "\n", t).strip()


def links_aus(html, basis):
  host = urllib.parse.urlparse(basis).netloc.replace("www.", "")
  gefunden = {}
  for href in re.findall(r'href\s*=\s*["\']?([^"\'\s>#]+)', html):  # auch href='..' und href=/pricing (minifiziertes HTML)
    u = urllib.parse.urljoin(basis, href).split("?")[0]
    p = urllib.parse.urlparse(u)
    if p.scheme not in ("http", "https") or p.netloc.replace("www.", "") != host:
      continue
    pfad = p.path.lower()
    if re.search(r"\.(png|jpe?g|svg|css|js|pdf|zip|dmg|exe|xml|ico|webp|mp4)$", pfad):
      continue
    for rang, wort in enumerate(SEITEN_WORTE):
      if wort in pfad and len(pfad) < 70:
        gefunden.setdefault(u, rang)
        break
  return [u for u, _ in sorted(gefunden.items(), key=lambda x: (x[1], len(x[0])))]


def norm(s):
  s = htmlmod.unescape(s).lower()
  for a, b in (("’", "'"), ("‘", "'"), ("“", '"'), ("”", '"'), ("–", "-"),
               ("—", "-"), (" ", " ")):
    s = s.replace(a, b)
  return re.sub(r"\s+", " ", s).strip()


def domain_von(u):
  u = u.strip().strip("`*<>()[],.;")
  if not re.match(r"https?://", u):
    u = "https://" + u
  try:
    host = urllib.parse.urlparse(u).netloc.lower().split(":")[0]
  except Exception:
    return ""
  host = host[4:] if host.startswith("www.") else host
  return host if re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", host) else ""


def leads_aus_antwort(text):
  """Zeilen der Form 'LEAD: https://domain | Name | Preis | Quelle' auslesen."""
  out = []
  for zeile in text.splitlines():
    m = re.search(r"LEAD\s*:\s*(.+)", zeile, flags=re.I)
    if not m:
      continue
    teile = [t.strip(" *`") for t in m.group(1).split("|")]
    dom = domain_von(teile[0]) if teile and teile[0] else ""
    if dom and not any(k in dom for k in KEINE_LEADS):
      out.append({"domain": dom, "name": teile[1] if len(teile) > 1 else dom,
                  "preis_hinweis": teile[2] if len(teile) > 2 else "", "quelle": teile[3] if len(teile) > 3 else ""})
  return out


def json_aus(text):
  m = re.search(r"\{.*\}", text, flags=re.S)
  if m:
    try:
      return json.loads(m.group(0))
    except Exception:
      pass
  # Abgeschnittene oder leicht kaputte Antwort: Kopf-Felder und vollstaendige Fund-Objekte einzeln retten
  d = {}
  for feld in ("firma", "land", "preis"):
    f = re.search(r'"%s"\s*:\s*"((?:[^"\\]|\\.)*)"' % feld, text)
    if f:
      try:
        d[feld] = json.loads('"' + f.group(1) + '"')
      except Exception:
        d[feld] = f.group(1)
  if not d:
    return {}
  d["bug_bounty"] = bool(re.search(r'"bug_bounty"\s*:\s*true', text))
  d["funde"] = []
  for obj in re.findall(r'\{[^{}]*"zitat_a"[^{}]*\}', text, flags=re.S):
    try:
      d["funde"].append(json.loads(obj))
    except Exception:
      pass
  return d


def sammle_seiten(dom):
  """Startseite + bis zu 5 wichtige Unterseiten holen. Gibt Seiten {pfad: text} und Mails {mail: pfad} zurueck."""
  html, final = hole(f"https://{dom}/")
  if len(text_aus(html)) < 400:
    return {}, {}
  if domain_von(final) and domain_von(final).split(".")[-2:] != dom.split(".")[-2:]:
    return {}, {}  # leitet auf fremde Seite um
  seiten, mails = {"/": text_aus(html)[:7000]}, {m: "/" for m in mails_aus(html)}
  for u in links_aus(html, final)[:5]:
    h, _ = hole(u)
    t = text_aus(h)
    if len(t) < 300:
      continue
    pfad = urllib.parse.urlparse(u).path or "/"
    seiten[pfad] = t[:7000]
    for m in mails_aus(h):
      mails.setdefault(m, pfad)
  return seiten, mails


LAUNCH_SEITEN = ("tinylaunch.", "uneed.", "fazier.", "microlaunch.", "peerlist.", "betalist.", "producthunt.",
                 "indiehackers.", "devhunt.", "launchingnext.", "saashub.", "appsumo.")


def launch_text(lead):
  """Text der Launch-Seite, auf der die Firma gefunden wurde (nur der Teil um den Produktnamen). (name, text) oder None."""
  q = (lead.get("quelle") or "").strip(" <>()[]")
  if not q.startswith("http") or not any(k in q for k in LAUNCH_SEITEN):
    return None
  html, _ = hole(q, groesse=600_000)
  t = text_aus(html)
  name = (lead.get("name") or "").strip()
  i = t.lower().find(name.lower()) if len(name) >= 3 else -1
  if i < 0 and lead["domain"].split(".")[0] in t.lower():
    i = t.lower().find(lead["domain"].split(".")[0])
  if i < 0 or len(t) < 200:
    return None
  return "launch:" + domain_von(q), t[max(0, i - 500):i + 3500]


def pruefe(lead, modell, auftrag):
  """KI sucht Widersprueche; danach werden beide Zitate gegen den echten Seitentext geprueft."""
  global kosten
  seiten, mails = sammle_seiten(lead["domain"])
  lead["seiten"] = sorted(seiten)
  dom2 = ".".join(lead["domain"].split(".")[-2:])
  lead["mails"] = {m: p for m, p in mails.items() if m.split("@")[-1].endswith(dom2) or "gmail." in m}
  if len(seiten) < 2:
    lead["status"] = "zu wenig lesbarer Text (evtl. JavaScript-Seite)"
    return lead
  launch = launch_text(lead)  # Launch-Texte sind oft aelter als die Website: ergiebigste Widerspruchsquelle
  if launch:
    seiten[launch[0]] = launch[1]
    lead["seiten"] = sorted(seiten)
  block = "\n\n".join(f"=== SEITE {p} ===\n{t}" for p, t in seiten.items())
  d, antwort = {}, ""
  for m in (modell if isinstance(modell, (list, tuple)) else [modell])[:2]:  # leere Antwort -> naechste Pruef-KI
    antwort, c = chat(m, auftrag + "\n\n" + block, maxt=6000)
    kosten += c
    d = json_aus(antwort)
    if d:
      break
  if not d:
    lead["status"] = "nicht geprueft (Pruef-KI ohne lesbare Antwort)"
    print(f"  {lead['domain']}: Pruef-KI ohne JSON, Antwort beginnt: {antwort[:160]!r}", flush=True)
    return lead
  lead["land"], lead["firma"] = str(d.get("land", ""))[:60], str(d.get("firma", ""))[:120]
  lead["preis"], lead["bug_bounty"] = str(d.get("preis", ""))[:160], bool(d.get("bug_bounty"))
  normseiten = {p: norm(t) for p, t in seiten.items()}
  funde = []
  for f in d.get("funde") or []:
    try:
      pa, pb, za, zb = f["seite_a"], f["seite_b"], f["zitat_a"], f["zitat_b"]
    except Exception:
      continue
    ok = (pa in normseiten and pb in normseiten and len(za) >= 12 and len(zb) >= 12
          and norm(za) in normseiten[pa] and norm(zb) in normseiten[pb] and norm(za) != norm(zb))
    if ok:
      funde.append({"thema": str(f.get("thema", ""))[:120], "seite_a": pa, "zitat_a": za[:300],
                    "seite_b": pb, "zitat_b": zb[:300], "gewicht": str(f.get("gewicht", ""))[:20]})
  lead["funde"] = funde
  if not lead["preis"] and re.search(r"[$\u00a3\u20ac]\s?\d|\bUSD\s?\d|\d\s?USD\b", block):
    lead["preis"] = "Preisangabe im Seitentext (von der Pruef-KI nicht benannt)"
  print(f"  {lead['domain']}: {len(seiten)} Seiten, Preis={'ja' if lead['preis'] else 'nein'}, "
        f"Funde roh={len(d.get('funde') or [])}, belegt={len(funde)}, Mails={len(lead['mails'])}", flush=True)
  land = lead["land"].lower()
  if lead["bug_bounty"]:
    lead["status"] = "hat eigenes Bug-Bounty"
  elif any(e in land for e in EU) or lead["domain"].endswith(EU_TLD):
    lead["status"] = f"EU/Deutschland ({lead['land'] or lead['domain']})"
  elif not lead["preis"]:
    lead["status"] = "kein Bezahlpreis gefunden"
  elif not funde:
    lead["status"] = "kein belegter Widerspruch"
  elif not lead["mails"]:
    lead["status"] = "Fund, aber keine Kontaktadresse"
  else:
    lead["status"] = "LEAD"
  return lead


def main():
  global kosten
  if LOKAL:
    sucher, pruefer = [(LOKAL_MODELL, False)], [LOKAL_MODELL]
    print(f"Lokaler Modus: Modell {LOKAL_MODELL} ueber {API}, Suche ueber {SEARXNG}", flush=True)
  else:
    d = call("/credits")["data"]
    rest = float(d["total_credits"]) - float(d["total_usage"])
    print(f"Restguthaben {rest:.2f} USD", flush=True)
    if rest < MIN_REST_USD:
      sys.exit(f"Abbruch: Restguthaben {rest:.2f} < {MIN_REST_USD} USD")
    vorhanden = {m["id"] for m in call("/models")["data"]}
    sucher = [(m, w) for m, w in SUCHER if m in vorhanden]
    if any(m == "perplexity/sonar" for m, _ in sucher):
      sucher = [s for s in sucher if s[0] != "perplexity/sonar-pro"]
    sucher = sucher[:MAX_SUCHER]
    pruefer = [m for m in PRUEFER if m in vorhanden]
    if not sucher or not pruefer:
      sys.exit("Abbruch: keine der eingetragenen KIs ist bei OpenRouter verfuegbar")

  winkel = [w.strip() for w in lies("winkel.txt").split("### ")[1:]]
  heute = dt.datetime.now(dt.timezone.utc)
  start = (heute.toordinal() * WINKEL_JE_LAUF) % len(winkel)
  dran = [winkel[(start + i) % len(winkel)] for i in range(WINKEL_JE_LAUF)]
  gesehen_pfad = f"{D}/gesehen.tsv"
  gesehen = {}
  if os.path.exists(gesehen_pfad):
    for z in open(gesehen_pfad, encoding="utf-8"):
      t = z.rstrip("\n").split("\t")
      if t and t[0]:
        gesehen[t[0]] = t
  basis = lies("prompt.txt")

  # 1) Suchen: jede KI bekommt jeden heutigen Winkel
  jobs = [(m, w, wk) for wk in dran for m, w in sucher]
  kandidaten, roh = {}, []

  def suche(job):
    m, web, wk = job
    titel, _, txt = wk.partition("\n")
    if LOKAL:
      return job, lokale_suche(m, basis, txt.strip())
    return job, chat(m, basis + "\n\nDein Suchwinkel heute: " + txt.strip(), web=web)

  with cf.ThreadPoolExecutor(1 if LOKAL else 8) as ex:
    for (m, web, wk), (text, c) in ex.map(suche, jobs):
      kosten += c
      titel = wk.partition("\n")[0]
      roh.append(f"\n---\n## {m} | {titel} ({c:.3f} USD)\n\n{text}\n")
      for l in leads_aus_antwort(text):
        k = kandidaten.setdefault(l["domain"], dict(l, gefunden_von=[]))
        k["gefunden_von"].append(f"{m.split('/')[-1]} [{titel}]")
      print(f"{m} [{titel}]: {len(text)} Zeichen, {c:.3f} USD", flush=True)

  neu = [k for dom, k in kandidaten.items() if dom not in gesehen]
  neu.sort(key=lambda k: -len(k["gefunden_von"]))
  neu = neu[:MAX_KANDIDATEN]
  print(f"{len(kandidaten)} Kandidaten, {len(neu)} neu. Kosten bisher {kosten:.3f} USD", flush=True)

  # 2) Seiten holen + pruefen, solange das Lauf-Budget reicht
  auftrag = lies("pruef.txt")
  fertig = []
  with cf.ThreadPoolExecutor(2 if LOKAL else 6) as ex:
    laufend = []
    for k in neu:
      if kosten >= MAX_RUN_USD and not LOKAL:
        k["status"] = "nicht geprueft (Lauf-Budget erreicht)"
        fertig.append(k)
        continue
      laufend.append(ex.submit(pruefe, k, pruefer, auftrag))
      if len(laufend) >= 6:
        fertig += [f.result() for f in laufend]
        laufend = []
    fertig += [f.result() for f in laufend]

  # 3) Ausgabe
  tag = heute.strftime("%Y-%m-%d")
  os.makedirs(f"{D}/out", exist_ok=True)
  os.makedirs("out", exist_ok=True)
  with open(f"out/rohantworten_{tag}.md", "w", encoding="utf-8") as f:
    f.write("".join(roh))
  leads = [k for k in fertig if k.get("status") == "LEAD"]
  leads.sort(key=lambda k: -len(k["funde"]))
  with open(f"{D}/out/{tag}.json", "w", encoding="utf-8") as f:
    json.dump({"datum": tag, "kosten_usd": round(kosten, 3), "leads": leads,
               "ohne_treffer": [{"domain": k["domain"], "status": k.get("status", "")} for k in fertig
                                if k.get("status") != "LEAD"]}, f, ensure_ascii=False, indent=1)
  with open(f"{D}/out/{tag}.md", "w", encoding="utf-8") as f:
    f.write(f"# Lead-Engine {tag}\n\nKosten {kosten:.3f} USD, Such-KIs: {', '.join(m for m, _ in sucher)}, "
            f"Winkel: {'; '.join(w.partition(chr(10))[0] for w in dran)}\n"
            f"{len(kandidaten)} Kandidaten, {len(neu)} neu geprueft, {len(leads)} Leads mit belegtem Widerspruch.\n"
            "Jedes Zitat wurde maschinell im Seitentext wiedergefunden. Vor einer Mail trotzdem an der echten Seite pruefen.\n")
    for k in leads:
      f.write(f"\n## {k['name']} ({k['domain']})\n- Firma/Land: {k['firma'] or 'unbekannt'} / {k['land'] or 'unbekannt'}\n"
              f"- Preis: {k['preis']}\n- Kontakt: " + ", ".join(f"{m} (von {p})" for m, p in k["mails"].items()) + "\n"
              f"- Gefunden von: {', '.join(k['gefunden_von'])}\n- Gelesene Seiten: {', '.join(k['seiten'])}\n")
      for i, fu in enumerate(k["funde"], 1):
        f.write(f"- Fund {i} ({fu['thema']}; {fu['gewicht']}):\n  - {fu['seite_a']}: \"{fu['zitat_a']}\"\n"
                f"  - {fu['seite_b']}: \"{fu['zitat_b']}\"\n")
    f.write("\n## Ohne Treffer (nicht verloren, nur abgelegt)\n")
    for k in fertig:
      if k.get("status") != "LEAD":
        f.write(f"- {k['domain']}: {k.get('status', '')}\n")
  with open(gesehen_pfad, "a", encoding="utf-8") as f:
    for k in fertig:
      if not k.get("status", "").startswith("nicht geprueft"):
        f.write(f"{k['domain']}\t{tag}\t{k.get('status', '')}\n")
  print(f"Fertig. {len(leads)} Leads, Kosten {kosten:.3f} USD.")


if __name__ == "__main__":
  main()
