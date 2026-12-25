# Play-Store-Spaeher (Spur B): findet Android-Apps kleiner Entwickler, die Geld verdienen (In-App-Kaeufe oder
# Kaufpreis) und bei denen Nutzer in den letzten Wochen wiederholt ueber Fehler klagen (Absturz, Login, haengt ...).
# Die Entwickler-Mail ist im Play Store Pflichtangabe. Keine KI, keine Kosten: nur oeffentliche Store-Daten.
# Ergebnis: leads/out/play_<Datum>.md + .json; schon gesehene Apps in leads/gesehen_play.tsv.
import datetime as dt
import json
import os
import re
import sys
import time

from google_play_scraper import Sort, app, reviews, search

D = os.environ.get("LEADS_DIR", "leads")
TAGE = int(os.environ.get("REVIEW_TAGE", "45"))
MIN_KLAGEN = int(os.environ.get("MIN_KLAGEN", "2"))
MAX_APPS = int(os.environ.get("MAX_APPS", "400"))
SUCHEN_JE_LAUF = int(os.environ.get("SUCHEN_JE_LAUF", "40"))
NEU_PRUEFEN_TAGE = int(os.environ.get("NEU_PRUEFEN_TAGE", "30"))
MIN_INSTALLS, MAX_INSTALLS = 1_000, 1_000_000

FEHLER = re.compile(
  r"\b(crash\w*|bug\w*|glitch\w*|freez\w*|frozen|stuck|black screen|white screen|blank screen|won'?t (?:load|open|"
  r"start|sync|work|let me)|doesn'?t (?:load|open|work|sync|save)|does not (?:load|open|work|sync|save)|not working|"
  r"stopped working|keeps? (?:closing|crashing|logging me out)|can'?t (?:log ?in|sign ?in|login|open|save|restore)|"
  r"cannot (?:log ?in|sign ?in|login|open|save|restore)|error message|error code|lost (?:all )?my|deleted my|"
  r"charged (?:me )?twice|restore purchase|subscription (?:not|isn'?t|doesn'?t)|paid (?:for|but))\b", re.I)
EU = ("germany", "deutschland", "austria", "österreich", "france", "italy", "italia", "spain", "españa", "netherlands",
      "nederland", "belgium", "poland", "polska", "sweden", "sverige", "denmark", "danmark", "finland", "suomi",
      "ireland", "portugal", "greece", "czech", "slovenia", "slovakia", "hungary", "romania", "bulgaria", "croatia",
      "estonia", "latvia", "lithuania", "luxembourg", "malta", "cyprus")

# Suchbegriffe: Nischen, in denen kleine Studios Abos/In-App-Kaeufe verkaufen. Jeder Lauf nimmt einen anderen Ausschnitt.
BEGRIFFE = """habit tracker|budget planner|expense tracker|invoice maker|receipt scanner|time tracker|shift planner
|workout planner|meal planner|calorie counter|intermittent fasting|meditation timer|sleep sounds|journal diary
|mood tracker|period tracker|baby tracker|pregnancy tracker|language flashcards|vocabulary builder|chess trainer
|guitar tuner|piano lessons|metronome|drum machine|music practice|photo editor pro|video editor pro|collage maker
|pdf scanner|pdf editor|note taking|to do list|calendar planner|password manager|vpn|file manager|cleaner
|launcher|widget|wallpaper|keyboard theme|qr scanner|translator|ocr text|voice recorder|transcription
|call recorder|teleprompter|subtitle|podcast player|audiobook|ebook reader|manga reader|recipe book
|grocery list|plant care|dog training|cat|aquarium|fishing log|hunting|golf scorecard|tennis|running tracker
|cycling|hiking map|offline maps|gps tracker|speedometer|car maintenance|fuel log|parking|ev charging
|crypto portfolio|stock tracker|loan calculator|tip calculator|unit converter|scientific calculator|construction
|contractor estimate|invoice for contractors|field service|inspection checklist|real estate|property manager
|landlord|salon booking|barber|appointment booking|clinic|dental|pharmacy|church|school planner|homework
|teacher|tutor|kids learning|math practice|typing tutor|coding learn|astronomy|weather radar|tide|surf
|ham radio|bluetooth|smart home|security camera|baby monitor|dashcam|drone|3d printer|electrician|plumber
|truck driver|logbook|fleet|delivery driver|taxi|pos cash register|inventory|barcode|small business|crm
|sales tracker|signature|fax|business card|resume builder|ai chat|ai photo|ai avatar|ai voice|ai writer""".split("|")
BEGRIFFE = [b.strip() for b in BEGRIFFE if b.strip()]


def heute():
  return dt.datetime.now(dt.timezone.utc)


def lade_gesehen():
  pfad = f"{D}/gesehen_play.tsv"
  if not os.path.exists(pfad):
    return pfad, set()
  # Apps mit zu wenigen Fehler-Bewertungen nach NEU_PRUEFEN_TAGE erneut pruefen (Bewertungen kommen nach),
  # alles andere (kein Umsatz, EU, zu gross/klein, schon Lead) bleibt dauerhaft abgelegt.
  grenze = (heute() - dt.timedelta(days=NEU_PRUEFEN_TAGE)).strftime("%Y-%m-%d")
  gesehen = {}
  for z in open(pfad, encoding="utf-8"):
    t = z.rstrip("\n").split("\t")
    if not t or not t[0]:
      continue
    alt_und_wenig = len(t) >= 3 and t[2].startswith("nur ") and t[1] < grenze
    if alt_und_wenig and t[0] not in gesehen:
      continue
    gesehen[t[0]] = alt_und_wenig
  return pfad, {i for i, alt in gesehen.items() if not alt}


def ruhig(f, *a, **k):
  for versuch in range(3):
    try:
      return f(*a, **k)
    except Exception as e:
      if versuch == 2:
        print(f"  Fehler {f.__name__} {a[:1]}: {str(e)[:120]}", flush=True)
        return None
      time.sleep(3 + 5 * versuch)


def pruefe_app(app_id):
  d = ruhig(app, app_id, lang="en", country="us")
  if not d:
    return None, "nicht lesbar"
  inst = d.get("minInstalls") or 0
  if not (MIN_INSTALLS <= inst <= MAX_INSTALLS):
    return None, f"Installationen {inst}"
  if not (d.get("offersIAP") or (d.get("price") or 0) > 0):
    return None, "verdient kein Geld im Store"
  mail = (d.get("developerEmail") or "").strip()
  if not mail or "@" not in mail:
    return None, "keine Entwickler-Mail"
  adresse = (d.get("developerAddress") or "").lower()
  if any(e in adresse for e in EU):
    return None, "Sitz EU/Deutschland"
  akt = d.get("updated")
  if akt and (heute().timestamp() - akt) > 365 * 86400:
    return None, "seit ueber einem Jahr nicht aktualisiert"
  rs, _ = ruhig(reviews, app_id, lang="en", country="us", sort=Sort.NEWEST, count=200) or ([], None)
  grenze = heute().replace(tzinfo=None) - dt.timedelta(days=TAGE)
  klagen = []
  for r in rs or []:
    if r.get("at") and r["at"] < grenze:
      break
    text = (r.get("content") or "").strip()
    if (r.get("score") or 5) <= 3 and FEHLER.search(text) and len(text) > 25:
      klagen.append({"datum": r["at"].strftime("%Y-%m-%d"), "sterne": r.get("score"), "text": text[:400],
                     "version": r.get("appVersion") or r.get("reviewCreatedVersion") or "",
                     "antwort_entwickler": bool(r.get("replyContent"))})
  if len(klagen) < MIN_KLAGEN:
    return None, f"nur {len(klagen)} Fehler-Bewertungen in {TAGE} Tagen"
  unbeantwortet = sum(1 for k in klagen if not k["antwort_entwickler"])
  lead = {
    "app_id": app_id, "name": d.get("title"), "entwickler": d.get("developer"), "mail": mail,
    "website": d.get("developerWebsite") or "", "adresse": d.get("developerAddress") or "",
    "installs": d.get("installs"), "bewertung": round(d.get("score") or 0, 2), "preis": d.get("price") or 0,
    "iap": d.get("inAppProductPrice") or "", "genre": d.get("genre"), "version": d.get("version") or "",
    "aktualisiert": dt.datetime.fromtimestamp(akt, dt.timezone.utc).strftime("%Y-%m-%d") if akt else "",
    "link": f"https://play.google.com/store/apps/details?id={app_id}", "klagen": klagen[:8],
    "anzahl_klagen": len(klagen), "unbeantwortet": unbeantwortet,
  }
  return lead, "LEAD"


def main():
  tag = heute().strftime("%Y-%m-%d")
  pfad, gesehen = lade_gesehen()
  start = (heute().toordinal() * SUCHEN_JE_LAUF) % len(BEGRIFFE)
  begriffe = [BEGRIFFE[(start + i) % len(BEGRIFFE)] for i in range(min(SUCHEN_JE_LAUF, len(BEGRIFFE)))]
  ids = []
  for b in begriffe:
    for t in ruhig(search, b, n_hits=30, lang="en", country="us") or []:
      i = t.get("appId")
      if i and i not in gesehen and i not in ids:
        ids.append(i)
    time.sleep(1)
  ids = ids[:MAX_APPS]
  print(f"{len(begriffe)} Suchbegriffe, {len(ids)} neue Apps", flush=True)
  leads, abgelegt = [], []
  for n, i in enumerate(ids, 1):
    lead, status = pruefe_app(i)
    (leads.append(lead) if lead else abgelegt.append((i, status)))
    if n % 25 == 0:
      print(f"  {n}/{len(ids)} geprueft, {len(leads)} Leads", flush=True)
    time.sleep(0.7)
  leads.sort(key=lambda l: (-l["unbeantwortet"], -l["anzahl_klagen"]))
  os.makedirs(f"{D}/out", exist_ok=True)
  with open(f"{D}/out/play_{tag}.json", "w", encoding="utf-8") as f:
    json.dump({"datum": tag, "begriffe": begriffe, "leads": leads}, f, ensure_ascii=False, indent=1)
  with open(f"{D}/out/play_{tag}.md", "w", encoding="utf-8") as f:
    f.write(f"# Play-Store-Spaeher {tag}\n\n{len(ids)} Apps geprueft, {len(leads)} Leads: kleine Entwickler "
            f"({MIN_INSTALLS:,}–{MAX_INSTALLS:,} Installationen), In-App-Kaeufe oder Kaufpreis, Sitz nicht EU, "
            f"mindestens {MIN_KLAGEN} Fehler-Bewertungen (1–3 Sterne) in den letzten {TAGE} Tagen.\n"
            "Die Zitate sind Nutzerbewertungen, kein eigener Nachweis. Vor einer Mail moeglichst selbst nachstellen.\n")
    for l in leads:
      f.write(f"\n## {l['name']} ({l['app_id']})\n- Entwickler: {l['entwickler']} | {l['mail']} | {l['website']}\n"
              f"- Adresse: {l['adresse'].replace(chr(10), ', ') or 'nicht angegeben'}\n"
              f"- {l['installs']} Installationen, {l['bewertung']} Sterne, Preis {l['preis']}, In-App {l['iap']}, "
              f"Version {l['version']} vom {l['aktualisiert']}\n- Link: {l['link']}\n"
              f"- {l['anzahl_klagen']} Fehler-Bewertungen, davon {l['unbeantwortet']} ohne Antwort des Entwicklers:\n")
      for k in l["klagen"][:5]:
        f.write(f"  - {k['datum']}, {k['sterne']}★, v{k['version']}: \"{k['text']}\"\n")
  with open(pfad, "a", encoding="utf-8") as f:
    for l in leads:
      f.write(f"{l['app_id']}\t{tag}\tLEAD\n")
    for i, s in abgelegt:
      f.write(f"{i}\t{tag}\t{s}\n")
  print(f"Fertig. {len(leads)} Leads.")


if __name__ == "__main__":
  main()
