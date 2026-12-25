# Kleine Selbsttests ohne Netz: python leads/test_leads.py
import os
import sys
sys.path.insert(0, os.path.dirname(__file__))
import leads as L

assert L.cf_mail("cdbeb8bdbda2bfb98db4a2aba1b8a8a3b9e3aea2a0") == "support@yofluent.com"
h = ('<a href="/cdn-cgi/l/email-protection#a2d6c7c3cfe2d0c7c5c7ccd6cbd18cc3cb">x</a>'
     '<a href="mailto:hello@acme.io?subject=Hi">Mail</a> jane@example.com <span data-cfemail="cdbeb8bdbda2bfb98db4a2aba1b8a8a3b9e3aea2a0"></span>')
assert L.mails_aus(h) == ["hello@acme.io", "support@yofluent.com", "team@regentis.ai"], L.mails_aus(h)
page = '<nav><a href="/pricing">P</a><a href="https://acme.io/faq?x=1">F</a><a href="https://other.com/terms">T</a><a href="/logo.png">i</a><a href="/blog/post">b</a></nav>'
assert L.links_aus(page, "https://www.acme.io/") == ["https://www.acme.io/pricing", "https://acme.io/faq"], L.links_aus(page, "https://www.acme.io/")
assert L.text_aus("<p>Pro is&nbsp;$19</p><script>x=1</script><div>Cancel   anytime</div>") == "Pro is\xa0$19\nCancel anytime"
assert L.norm("Cancel any’time — “yes”") == "cancel any'time - \"yes\""
assert L.domain_von("https://www.Acme.io/pricing?x") == "acme.io" and L.domain_von("acme") == ""
t = "Intro\nLEAD: https://www.acme.io | Acme | $29/mo | https://tinylaunch.com/x\n- LEAD: github.com/a/b | x\nLEAD: **beta.co** | Beta"
r = L.leads_aus_antwort(t)
assert [x["domain"] for x in r] == ["acme.io", "beta.co"] and r[0]["preis_hinweis"] == "$29/mo", r
assert L.json_aus('ok ```json\n{"land": "USA", "funde": []}\n```')["land"] == "USA"

# Pruefung mit gefaelschtem Netz: ein echtes Zitatpaar, ein erfundenes
seiten = {"/": "Start your 5-day trial for $2 today. Cancel anytime from the billing page." + " x" * 300,
          "/terms": "You must cancel at least seven days before the next renewal date." + " y" * 300}
L.sammle_seiten = lambda dom: (seiten, {"founder@acme.io": "/terms", "x@other.com": "/"})
antwort = ('{"firma": "Acme Inc", "land": "USA", "preis": "$99/mo", "bug_bounty": false, "funde": ['
           '{"thema": "cancel", "gewicht": "hoch", "seite_a": "/", "zitat_a": "Cancel anytime from the billing page", '
           '"seite_b": "/terms", "zitat_b": "cancel at least seven days before the next renewal date"},'
           '{"thema": "erfunden", "gewicht": "hoch", "seite_a": "/", "zitat_a": "Trial costs $1 only", "seite_b": "/terms", "zitat_b": "seven days before"}]}')
L.chat = lambda *a, **k: (antwort, 0.001)
lead = L.pruefe({"domain": "acme.io", "name": "Acme"}, "m", "auftrag")
assert lead["status"] == "LEAD" and len(lead["funde"]) == 1 and lead["mails"] == {"founder@acme.io": "/terms"}, lead
L.chat = lambda *a, **k: (antwort.replace('"USA"', '"Germany"'), 0.0)
assert L.pruefe({"domain": "acme.io", "name": "Acme"}, "m", "a")["status"].startswith("EU")
kaputt = '{"firma": "A \\"B\\" Inc", "land": "USA", "preis": "$9/mo", "bug_bounty": false, "funde": [{"thema": "t", "seite_a": "/", "zitat_a": "one two three four", "seite_b": "/p", "zitat_b": "five six seven eight"}, {"thema": "abgeschn'
r = L.json_aus(kaputt)
assert r["firma"] == 'A "B" Inc' and r["land"] == "USA" and len(r["funde"]) == 1, r
assert L.json_aus("") == {} and L.json_aus("kein json") == {}
antworten = iter([("", 0.0), (antwort, 0.001)])
L.chat = lambda *a, **k: next(antworten)
assert L.pruefe({"domain": "acme.io", "name": "Acme"}, ["m1", "m2"], "a")["status"] == "LEAD"
# Links mit einfachen Anfuehrungszeichen und ohne (minifiziertes HTML)
assert L.links_aus("<a href='/pricing'>P</a><a href=/terms>T</a><a class=x href=/faq?y>F</a>", "https://acme.io/") == ["https://acme.io/pricing", "https://acme.io/faq", "https://acme.io/terms"], L.links_aus("<a href='/pricing'>P</a><a href=/terms>T</a><a class=x href=/faq?y>F</a>", "https://acme.io/")
assert L.mails_aus("<span data-cfemail=cdbeb8bdbda2bfb98db4a2aba1b8a8a3b9e3aea2a0></span>") == ["support@yofluent.com"]
# Launch-Text wird als eigene Seite mitgeprueft
L.hole = lambda u, groesse=0: ("<p>" + "x " * 200 + "Acme Pro launch offer: 50 free entries, then $249/year. " + "y " * 200 + "</p>", u)
assert L.launch_text({"domain": "acme.io", "name": "Acme Pro", "quelle": "https://www.tinylaunch.com/launch/123"})[0] == "launch:tinylaunch.com"
assert L.launch_text({"domain": "acme.io", "name": "Acme Pro", "quelle": "https://news.example.com/x"}) is None
print("alle Tests ok")

# Lokaler Modus: Suchanfragen -> SearXNG -> LEAD-Zeilen
L.LOKAL = True
aufrufe = []
def fake_chat(model, prompt, **k):
  aufrufe.append(prompt[:40])
  if prompt.startswith("Write"):
    return "1. saas pricing new plans\n- shopify app pricing\nx", 0.0
  assert "acme.io/pricing" in prompt and "You cannot browse" in prompt
  return "LEAD: https://acme.io | Acme | $19/mo | https://news.example/x", 0.0
L.chat = fake_chat
L.searx = lambda q, seite=1: [{"url": "https://acme.io/pricing", "title": "Acme pricing", "content": "Pro $19/mo"}]
text, _ = L.lokale_suche("m", "basis", "Angle text")
assert [x["domain"] for x in L.leads_aus_antwort(text)] == ["acme.io"] and len(aufrufe) == 2, (text, aufrufe)
L.searx = lambda q, seite=1: []
assert L.lokale_suche("m", "b", "w") == ("", 0.0)
print("lokaler Modus ok")
