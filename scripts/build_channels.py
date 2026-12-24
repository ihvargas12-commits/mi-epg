#!/usr/bin/env python3
import base64
import difflib
import json
import re
import unicodedata
import urllib.request
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB_URL = "https://raw.githubusercontent.com/iptv-org/epg/master/sites/gatotv.com/gatotv.com.channels.xml"

def norm(value):
    value = unicodedata.normalize("NFKD", value or "")
    value = "".join(c for c in value if not unicodedata.combining(c)).lower()
    value = re.sub(r"^\s*\d+[_\s-]+", "", value)
    value = re.sub(r"_[a-z0-9]{3,}$", "", value)
    value = re.sub(r"^canal\s+", "", value)
    value = re.sub(r"\s*\([^)]*\)\s*$", "", value)
    value = re.sub(r"\b(hd|uhd|4k|sd|fhd|latinoamerica|latino|panregional|centroamerica|mexico|mx|sur|norte|este|oeste|honduras|hnd|guatemala|gua|elsalvador|esa|nicaragua|nic|costarica|cr|panama|dominicana|rd)\b", " ", value)
    value = re.sub(r"\b(de|del|la|el)\b", " ", value)
    value = re.sub(r"[^a-z0-9]+", "", value)
    aliases = {
        "premiere": "premier",
        "discoveryhh": "discoveryhomehealth",
        "homeandhealth": "homehealth",
        "sonychanel": "sony",
        "investigationdiscovery": "id",
        "cinecanal": "cinecanal",
        "starchannel": "starchannel",
        "nationalgeographic": "natgeo",
    }
    for old, new in aliases.items():
        value = value.replace(old, new)
    return value

def region_rank(item, playlist_name=""):
    hint = (playlist_name or "").lower()
    value = (item.get("site_id", "") + " " + item.get("name", "")).lower()
    preferences = []
    for token, marker in [
        ("honduras", "honduras"), ("hnd", "honduras"),
        ("guatemala", "guatemala"), ("gua", "guatemala"),
        ("el salvador", "el_salvador"), ("esa", "el_salvador"),
        ("nicaragua", "nicaragua"), ("nic", "nicaragua"),
        ("costa rica", "costa_rica"), ("cr", "costa_rica"),
        ("panama", "panama"), ("panamá", "panama"),
        ("dominicana", "republica_dominicana"), ("rd", "republica_dominicana"),
        ("mexico", "mexico"), ("mx", "mexico"),
    ]:
        if re.search(r"\b" + re.escape(token) + r"\b", hint):
            preferences.append(marker)
    for i, marker in enumerate(preferences):
        if marker in value:
            return i
    if "mexico" in value or value.endswith("_mx"):
        return 10
    if "panregional" in value or "latinoamerica" in value:
        return 11
    if "centroamerica" in value:
        return 12
    return 20

def match_score(a, b):
    if not a or not b:
        return 0.0
    # Numeric channel labels (ESPN 1 vs ESPN 2, Canal 5 vs Canal 6) must agree.
    na = re.findall(r"\\d+", a)
    nb = re.findall(r"\\d+", b)
    if na and nb and na != nb:
        return 0.0
    if a == b:
        return 1.0
    ratio = difflib.SequenceMatcher(None, a, b).ratio()
    shorter, longer = sorted((a, b), key=len)
    containment = len(shorter) / len(longer) if shorter and shorter in longer else 0.0
    ta, tb = set(re.findall(r"[a-z]+|\\d+", a)), set(re.findall(r"[a-z]+|\\d+", b))
    overlap = len(ta & tb) / max(1, len(ta | tb))
    # Favor complete brand/name tokens over a raw character-only similarity.
    return max(ratio, containment * 0.94, overlap * 0.92)

def main():
    raw = urllib.request.urlopen(DB_URL, timeout=45).read()
    source_root = ET.fromstring(raw)
    source = []
    for node in source_root.findall("channel"):
        site_id = node.get("site_id")
        name = (node.text or "").strip()
        if site_id and name:
            source.append({"site_id": site_id, "name": name, "norm": norm(name)})

    packed = (ROOT / "channels.json.zlib.b64").read_text(encoding="utf-8").strip()
    channels = json.loads(zlib.decompress(base64.b64decode(packed)).decode("utf-8"))
    old_epg = ET.parse(ROOT / "epg.xml").getroot()
    playlist_root = ET.parse(ROOT / "playlist_channels.xml").getroot()
    playlist_names = {}
    for node in playlist_root.findall("channel"):
        original_id = node.get("id", "")
        original_name = next((x.text for x in node.findall("display-name") if x.text), "")
        for item in channels:
            if original_id.endswith("." + item["id"]) or original_id == item["id"]:
                playlist_names[item["id"]] = original_name
                break
    existing = {}
    for node in old_epg.findall("channel"):
        display = next((x.text for x in node.findall("display-name") if x.text), "")
        channel_id = node.get("id", "")
        for item in channels:
            if channel_id.endswith("." + item["id"]) or display.endswith("_" + item["id"]):
                existing[item["id"]] = {"id": channel_id, "display": display or item["name"]}
                break

    output_channels = ET.Element("channels")
    mapping = []
    unmatched = []
    for item in channels:
        old = existing.get(item["id"], {})
        display = playlist_names.get(item["id"]) or old.get("display") or item["name"]
        number_prefix = re.match(r"^\s*(\d+)[_\s-]+", display)
        base_id = norm(display) or "channel"
        epg_id = (number_prefix.group(1) + " " if number_prefix else "") + base_id + "." + item["id"]
        wanted = norm(display)
        chosen = None
        if wanted:
            exact = [x for x in source if x["norm"] == wanted]
            if exact:
                chosen = sorted(exact, key=lambda x: region_rank(x, display))[0]
            else:
                scored = [(match_score(wanted, x["norm"]), x) for x in source]
                scored = [x for x in scored if x[0] >= 0.62]
                if scored:
                    best_score = max(x[0] for x in scored)
                    candidates = [x[1] for x in scored if x[0] >= best_score - 0.035]
                    # Prefer a close regional edition, then the most specific/longest source name.
                    chosen = sorted(candidates, key=lambda x: (region_rank(x, display), -len(x["norm"])))[0]

        record = {
            "source_id": chosen["site_id"] if chosen else None,
            "source_name": chosen["name"] if chosen else None,
            "display_name": display,
            "epg_id": epg_id,
            "playlist_name": item["name"]
        }
        mapping.append(record)
        if chosen:
            node = ET.SubElement(output_channels, "channel", {
                "site": "gatotv.com", "site_id": chosen["site_id"],
                "lang": "es", "xmltv_id": epg_id
            })
            node.text = display
        else:
            unmatched.append(display)

    if not any(x["source_id"] for x in mapping):
        raise SystemExit("No se pudo asociar ningun canal con GatoTV; no se generara una EPG vacia.")

    ET.indent(output_channels, space="  ")
    ET.ElementTree(output_channels).write(ROOT / "gatotv.channels.xml", encoding="utf-8", xml_declaration=True)
    (ROOT / "gatotv.mapping.json").write_text(json.dumps(mapping, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Canales IPTV: {len(channels)} | Coincidencias GatoTV: {len(mapping)-len(unmatched)} | Sin coincidencia: {len(unmatched)}")
    if unmatched:
        print("Sin coincidencia: " + " | ".join(unmatched[:100]))

if __name__ == "__main__":
    main()
