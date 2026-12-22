#!/usr/bin/env python3
import json
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

def main():
    mapping = json.loads((ROOT / "gatotv.mapping.json").read_text(encoding="utf-8"))
    by_display = {x["display_name"]: x for x in mapping}
    by_source = {x["source_id"]: x for x in mapping if x.get("source_id")}
    tree = ET.parse(ROOT / "guide-source.xml")
    root = tree.getroot()
    changed = {}
    matched_ids = set()
    kept = 0

    for channel in root.findall("channel"):
        display = next((x.text for x in channel.findall("display-name") if x.text), "")
        old_id = channel.get("id", "")
        item = by_display.get(display) or by_source.get(old_id)
        if item is None:
            item = next((v for k, v in by_source.items() if old_id.endswith(k)), None)
        if item is not None:
            changed[old_id] = item["epg_id"]
            matched_ids.add(item["epg_id"])
            channel.set("id", item["epg_id"])
            for node in channel.findall("display-name"):
                node.text = item["display_name"]
            kept += 1

    for programme in root.findall("programme"):
        old = programme.get("channel", "")
        if old in changed:
            programme.set("channel", changed[old])

    # Mantener también los 385 canales originales aunque GatoTV no tenga datos para ellos.
    for item in mapping:
        if item["epg_id"] not in matched_ids:
            channel = ET.SubElement(root, "channel", {"id": item["epg_id"]})
            ET.SubElement(channel, "display-name").text = item["display_name"]

    programme_count = len(root.findall("programme"))
    if programme_count == 0:
        raise SystemExit("GatoTV no devolvio programas; se conserva la EPG anterior.")

    root.set("generator-info-name", "mi-epg / GatoTV via iptv-org EPG")
    ET.indent(root, space="  ")
    tree.write(ROOT / "epg.xml", encoding="utf-8", xml_declaration=True)
    print(f"Canales de la lista conservados: {len(mapping)} | Canales con fuente GatoTV: {len(by_source)} | Canales XMLTV descargados: {kept} | Programas: {programme_count}")

if __name__ == "__main__":
    main()
