#!/usr/bin/env python3
"""Lovelace-lint: hittar fel i Home Assistant-dashboards som inte syns förrän man trycker.

Kontrollerar en eller flera storage-dashboards:
  1. Entiteter som refereras men inte finns (även states['x'] i button-card-JS)
  2. Popup-länkar (#hash) utan en popup med samma hash i vyn
  3. Vy-länkar som pekar på en vy som inte finns
  4. Kort som använder en button-card-mall som inte är definierad
  5. button-card som läser entiteter i JS utan att ha dem i triggers_update
  6. (informativt) Definierade men oanvända button-card-mallar

Körs mot Home Assistants API, t.ex. från shell_command:

    python3 /config/lovelace_lint.py --token-file /config/lint_token.txt min-dashboard

eller mot sparade JSON-filer (för test):

    python3 lovelace_lint.py --config dash.json --states states.json min-dashboard

Exitkoder:
  0  allt i ordning (skriver ingenting)
  1  fel hittades (skriver fynden)
  2  linten kunde inte köras (fel token, fel adress, dashboarden finns inte ...)

https://github.com/Kenn1b/ha-lovelace-lint
"""

import argparse
import json
import re
import sys
import urllib.error
import urllib.request

# Nycklar vars värden är entitets-ID:n
ENTITY_KEYS = ("entity", "entity_id", "entities", "camera_image")
# Domäner vi tror på som entitetsreferenser i fri text
DOMAINS = (
    "sensor|binary_sensor|switch|light|input_boolean|input_select|input_number|input_text|"
    "input_datetime|input_button|automation|script|scene|media_player|person|device_tracker|"
    "climate|vacuum|weather|calendar|button|select|number|update|camera|timer|counter|cover|"
    "fan|lock|sun|zone|event|todo|image|text|humidifier|siren|valve|lawn_mower|water_heater"
)
ENTITY_RE = re.compile(r"\b(?:%s)\.[a-z0-9_]+" % DOMAINS)
# states['x'] / states["x"] / states('x') i button-card-JS
JS_STATES_RE = re.compile(r"""states[\[(]\s*['"]((?:%s)\.[a-z0-9_]+)['"]\s*[\])]""" % DOMAINS)


class LintFel(Exception):
    """Linten kunde inte köras (inte samma sak som att den hittade fel)."""


def hamta_dashboard(url, token, url_path):
    """Dashboardens config serveras bara över WebSocket, inte REST."""
    import asyncio
    try:
        import aiohttp
    except ImportError:
        raise LintFel("Python-paketet aiohttp saknas. Kör linten via shell_command i Home Assistant "
                      "(där finns det), eller installera det med: pip install aiohttp")

    ws_url = url.rstrip("/").replace("https://", "wss://").replace("http://", "ws://") + "/api/websocket"

    async def kor():
        async with aiohttp.ClientSession() as sess:
            async with sess.ws_connect(ws_url, timeout=30) as ws:
                while True:
                    msg = await ws.receive_json()
                    if msg.get("type") == "auth_required":
                        await ws.send_json({"type": "auth", "access_token": token})
                    elif msg.get("type") == "auth_ok":
                        break
                    elif msg.get("type") == "auth_invalid":
                        raise LintFel("Autentisering misslyckades: kontrollera token/tokenfilen")
                begaran = {"id": 1, "type": "lovelace/config"}
                if url_path not in ("lovelace", "default"):
                    begaran["url_path"] = url_path
                await ws.send_json(begaran)
                while True:
                    msg = await ws.receive_json()
                    if msg.get("id") == 1 and msg.get("type") == "result":
                        if not msg.get("success"):
                            fel = msg.get("error") or {}
                            raise LintFel("Kunde inte läsa dashboarden '%s': %s" % (url_path, fel.get("message", fel)))
                        return msg["result"]

    return asyncio.run(kor())


def hamta(url, token, path):
    req = urllib.request.Request(url.rstrip("/") + path, headers={"Authorization": "Bearer " + token})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def platta(obj):
    """Ger (förälder, nyckel, värde) för varje nod i trädet."""
    stack = [(None, None, obj)]
    while stack:
        parent, key, node = stack.pop()
        yield parent, key, node
        if isinstance(node, dict):
            for k, v in node.items():
                stack.append((node, k, v))
        elif isinstance(node, list):
            for v in node:
                stack.append((parent, key, v))


def kort(obj):
    """Alla dict-noder som ser ut som kort."""
    for _, _, node in platta(obj):
        if isinstance(node, dict) and "type" in node and isinstance(node["type"], str):
            yield node


def strangar(node):
    """Alla strängvärden direkt i en dict (inte nästlade kort)."""
    for k, v in node.items():
        if isinstance(v, str):
            yield k, v
        elif isinstance(v, dict):
            for kk, vv in v.items():
                if isinstance(vv, str):
                    yield kk, vv


def mallkedja(namn, mallar, sedda=None):
    """Namn på mallen och allt den ärver."""
    sedda = sedda or set()
    if not namn or namn in sedda:
        return sedda
    sedda.add(namn)
    mall = mallar.get(namn)
    if isinstance(mall, dict):
        arv = mall.get("template")
        for a in [arv] if isinstance(arv, str) else (arv or []):
            mallkedja(a, mallar, sedda)
    return sedda


def arvda_triggers(node, mallar):
    """triggers_update på kortet eller någon mall det ärver."""
    t = node.get("triggers_update")
    if t is not None:
        return t if isinstance(t, list) else [t]
    tn = node.get("template")
    for namn in [tn] if isinstance(tn, str) else (tn or []):
        for m in mallkedja(namn, mallar):
            mt = (mallar.get(m) or {}).get("triggers_update")
            if mt is not None:
                return mt if isinstance(mt, list) else [mt]
    return []


def arvd_entity(node, mallar):
    if node.get("entity"):
        return node["entity"]
    tn = node.get("template")
    for namn in [tn] if isinstance(tn, str) else (tn or []):
        for m in mallkedja(namn, mallar):
            e = (mallar.get(m) or {}).get("entity")
            if e:
                return e
    return None


def granska(config, finns, url_path, alla_vypaths):
    fynd = []
    info = []
    mallar = config.get("button_card_templates", {}) or {}
    text = json.dumps(config, ensure_ascii=False)

    # 1. Refererade entiteter ska finnas.
    #    Bara fält som faktiskt bär entitets-ID räknas — annars fastnar
    #    tjänstenamn (switch.turn_on) och JS-egenskaper (sun.state) i nätet.
    refererade = set()
    for _, key, node in platta(config):
        if isinstance(node, str) and key in ENTITY_KEYS:
            refererade.update(ENTITY_RE.findall(node))
        elif isinstance(node, dict) and key == "variables":
            for v in node.values():
                if isinstance(v, str):
                    refererade.update(ENTITY_RE.findall(v))
    refererade.update(JS_STATES_RE.findall(text))
    saknade = sorted(e for e in refererade if e not in finns)
    for e in saknade:
        fynd.append("SAKNAD ENTITET  %s refereras men finns inte" % e)

    # 2. Hash-navigering ska ha en popup med samma hash, i samma vy
    vy_hashar = {}
    for i, vy in enumerate(config.get("views", [])):
        vtext = json.dumps(vy, ensure_ascii=False)
        hashar = set(re.findall(r'"hash":\s*"(#[^"]+)"', vtext))
        vy_hashar[str(vy.get("path", i))] = hashar
        navs = set(re.findall(r'"navigation_path":\s*"(#[^"]+)"', vtext))
        for h in sorted(navs - hashar):
            fynd.append("TRASIG POPUP    vy '%s' navigerar till %s men har ingen popup med den hashen"
                        % (vy.get("path", i), h))

    # 3. Vy-navigering ska peka på en vy som finns — och, om länken har
    #    en #hash (popup i en annan vy), på en popup som finns i den vyn
    for p in sorted(set(re.findall(r'"navigation_path":\s*"(/[^"]+)"', text))):
        utan_query = p.split("?")[0]
        sokvag, _, hash_del = utan_query.partition("#")
        delar = [d for d in sokvag.split("/") if d]
        if len(delar) < 2 or delar[0] != url_path:
            continue
        if delar[1] not in alla_vypaths:
            fynd.append("TRASIG VY-LÄNK  %s pekar på en vy som inte finns" % p)
        elif hash_del and "#" + hash_del not in vy_hashar.get(delar[1], set()):
            fynd.append("TRASIG POPUP    %s pekar på popupen #%s som inte finns i vy '%s'"
                        % (p, hash_del, delar[1]))

    # 4. Mallreferenser ska finnas
    for node in kort(config.get("views", [])):
        tn = node.get("template")
        for namn in [tn] if isinstance(tn, str) else (tn or []):
            if namn not in mallar:
                fynd.append("SAKNAD MALL     ett kort använder mallen '%s' som inte är definierad" % namn)

    # 5. Kort som läser entiteter i JS ska lyssna på dem
    for node in kort(config.get("views", [])):
        if node.get("type") != "custom:button-card":
            continue
        kropp = json.dumps({k: v for k, v in node.items() if k != "triggers_update"}, ensure_ascii=False)
        tn = node.get("template")
        for namn in [tn] if isinstance(tn, str) else (tn or []):
            for m in mallkedja(namn, mallar):
                kropp += json.dumps(mallar.get(m, {}), ensure_ascii=False)
        laser = set(JS_STATES_RE.findall(kropp))
        lyssnar = set(arvda_triggers(node, mallar))
        egen = arvd_entity(node, mallar)
        if "all" in lyssnar:
            continue
        glomda = sorted(laser - lyssnar - {egen} - set(v for v in node.get("variables", {}).values() if isinstance(v, str)))
        if glomda:
            namn_pa_kort = node.get("name") or node.get("template") or node["type"]
            if isinstance(namn_pa_kort, str) and namn_pa_kort.startswith("[[["):
                namn_pa_kort = node.get("template") or node["type"]
            fynd.append("OLYSSNAD        kortet '%s' läser %s utan att ha dem i triggers_update"
                        % (namn_pa_kort, ", ".join(glomda)))

    # 6. Informativt: definierade men oanvända mallar
    anvanda = set()
    for node in kort(config.get("views", [])):
        tn = node.get("template")
        for namn in [tn] if isinstance(tn, str) else (tn or []):
            anvanda |= mallkedja(namn, mallar)
    oanvanda = sorted(set(mallar) - anvanda)
    for m in oanvanda:
        info.append("OANVÄND MALL    '%s' är definierad men används inte" % m)

    return fynd, info


def main():
    ap = argparse.ArgumentParser(description="Hittar fel i Home Assistant-dashboards.")
    ap.add_argument("url_path", nargs="+",
                    help="dashboardens url_path, t.ex. dashboard-hemma (flera går bra; 'lovelace' = standarddashboarden)")
    ap.add_argument("--url", default="http://localhost:8123",
                    help="adress till Home Assistant sett inifrån (standard http://localhost:8123)")
    ap.add_argument("--token")
    ap.add_argument("--token-file", dest="token_file",
                    help="fil som innehåller long-lived token (undviker token i kommandoraden)")
    ap.add_argument("--config", help="läs dashboardens config från fil i stället för API")
    ap.add_argument("--states", help="läs /api/states från fil i stället för API")
    ap.add_argument("--visa-info", dest="visa_info", action="store_true",
                    help="skriv även informativa fynd (påverkar inte exitkoden)")
    args = ap.parse_args()

    try:
        return kor(args)
    except LintFel as e:
        print("LINTEN KUNDE INTE KÖRAS  %s" % e)
        return 2
    except urllib.error.HTTPError as e:
        if e.code == 401:
            print("LINTEN KUNDE INTE KÖRAS  Home Assistant godkände inte token (HTTP 401)")
        else:
            print("LINTEN KUNDE INTE KÖRAS  HTTP-fel %s från %s" % (e.code, args.url))
        return 2
    except OSError as e:
        print("LINTEN KUNDE INTE KÖRAS  %s (adress: %s)" % (e, args.url))
        return 2


def kor(args):
    if args.token_file and not args.token:
        try:
            args.token = open(args.token_file).read().strip()
        except OSError as e:
            raise LintFel("Kan inte läsa tokenfilen %s: %s" % (args.token_file, e.strerror))
    if not args.token and not (args.states and args.config):
        raise LintFel("Ingen token angiven. Använd --token-file /config/lint_token.txt")

    if args.states:
        states = json.load(open(args.states))
    else:
        states = hamta(args.url, args.token, "/api/states")
    if isinstance(states, list):
        finns = {s["entity_id"] if isinstance(s, dict) else s for s in states}
    else:
        finns = set(states)

    alla_fynd = []
    all_info = []
    for up in args.url_path:
        if args.config:
            config = json.load(open(args.config))
            config = config.get("config", config)
        else:
            config = hamta_dashboard(args.url, args.token, up)
        vypaths = {v.get("path") for v in config.get("views", [])}
        fynd, info = granska(config, finns, up, vypaths)
        if fynd:
            alla_fynd.append("== %s ==" % up)
            alla_fynd += fynd
        if info:
            all_info.append("== %s (informativt) ==" % up)
            all_info += info

    if alla_fynd:
        print("\n".join(alla_fynd))
        if all_info and args.visa_info:
            print("\n".join(all_info))
        return 1
    if all_info and args.visa_info:
        print("\n".join(all_info))
    return 0


if __name__ == "__main__":
    sys.exit(main())