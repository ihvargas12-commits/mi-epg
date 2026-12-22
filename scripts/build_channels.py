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
    value = re.sub(r"^canal\\s+", "", value)
    value = re.sub(r"\\s*\\([^)]*\\)\\s*$", "", value)
    value = re.sub(r"\\b(hd|uhd|4k|sd|fhd|latinoamerica|latino|panregional|centroamerica|mexico|mx|sur|norte|este|oeste)\\b", " ", value)
    value = re.sub(r"[^a-z0-9]+", "", value)
    value = value.replace("premiere", "premier")
    value = value.replace("discoveryhh", "discoveryhomehealth")
    value = value.replace("homeandhealth", "homehealth")
    value = value.replace("sonychanel", "sony")
    value = value.replace("investigationdiscovery", "id")
    return value

def region_rank(item):
    value = (item.get("site_id", "") + " " + item.get("name", "")).lower()
    if "mexico" in value or value.endswith("_mx"):
        return 0
    if "panregional" in value or "latinoamerica" in value:
        return 1
    if "centroamerica" in value:
        return 2
    return 3

def main():
    raw = urllib.request.urlopen(DB_URL, timeout=30).read()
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
        display = old.get("display") or item["name"]
        epg_id = old.get("id") or norm(display) + "." + item["id"]
        wanted = norm(item["name"])
        if not wanted:
            unmatched.append(item["name"])
            continue

        exact = [x for x in source if x["norm"] == wanted]
        if exact:
            chosen = sorted(exact, key=region_rank)[0]
        else:
            scored = [(difflib.SequenceMatcher(None, wanted, x["norm"]).ratio(), x) for x in source]
            scored = [x for x in scored if x[0] >= 0.76]
            if not scored:
                unmatched.append(item["name"])
                continue
            best_score = max(x[0] for x in scored)
            candidates = [x[1] for x in scored if x[0] >= best_score - 0.025]
            chosen = sorted(candidates, key=region_rank)[0]

        node = ET.SubElement(output_channels, "channel", {
            "site": "gatotv.com",
            "site_id": chosen["site_id"],
            "lang": "es",
            "xmltv_id": ""
        })
        node.text = display
        mapping.append({
            "source_id": chosen["site_id"],
            "source_name": chosen["name"],
            "display_name": display,
            "epg_id": epg_id,
            "playlist_name": item["name"]
        })

    if not mapping:
        raise SystemExit("No se pudo asociar ningun canal con GatoTV; no se generara una EPG vacia.")

    ET.indent(output_channels, space="  ")
    ET.ElementTree(output_channels).write(ROOT / "gatotv.channels.xml", encoding="utf-8", xml_declaration=True)
    (ROOT / "gatotv.mapping.json").write_text(json.dumps(mapping, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Canales IPTV: {len(channels)} | Coincidencias GatoTV: {len(mapping)} | Sin coincidencia: {len(unmatched)}")
    if unmatched:
        print("Sin coincidencia: " + " | ".join(unmatched[:80]))

if __name__ == "__main__":
    main()
