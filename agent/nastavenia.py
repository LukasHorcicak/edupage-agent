#!/usr/bin/env python3
"""Nastavenia EduPage agenta (bez tajomstiev).

Poradie: predvolené hodnoty < config/agent.json < premenné prostredia EDUPAGE_AGENT_*.
Tajomstvá (heslá EduPage, HA token) sú zvlášť v secrets/ s právami 0600.

config/agent.json (príklad):
{
  "home_assistant_url": "http://homeassistant.local:8123",
  "ollama_url": "http://192.168.1.50:11434",     # prázdne = bez zhrnutí správ lokálnym modelom
  "ollama_model": "qwen3.5:9b-q4_K_M",
  "timezone": "Europe/Bratislava",
  "kalendar": "calendar.skola",                  # prázdne = bez zápisu do kalendára
  "llm_max_za_beh": 5
}
"""
import json, os
from pathlib import Path

VERZIA_AGENTA = "1.0.0-rc.1"
BASE = Path(os.environ.get("EDUPAGE_AGENT_BASE", "/var/lib/edupage-agent"))

PREDVOLENE = {
    "home_assistant_url": "http://homeassistant.local:8123",
    "ollama_url": "",
    "ollama_model": "qwen3.5:9b-q4_K_M",
    "timezone": "Europe/Bratislava",
    "kalendar": "calendar.skola",
    "llm_max_za_beh": 5,
}


class ChybaNastaveni(SystemExit):
    """Chyba v config/agent.json: jedna zrozumiteľná veta namiesto tracebacku, kód ukončenia 1."""


def nacitaj(p=None):
    cfg = dict(PREDVOLENE)
    p = p or BASE / "config/agent.json"
    try:
        udaje = json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        udaje = {}
    except json.JSONDecodeError as e:
        raise ChybaNastaveni(f"CONFIG_CHYBA: {p} nie je platný JSON (riadok {e.lineno}, stĺpec {e.colno}: {e.msg}). "
                             "Porovnaj so vzorom config/agent.example.json.")
    if not isinstance(udaje, dict):
        raise ChybaNastaveni(f"CONFIG_CHYBA: {p} musí obsahovať objekt JSON {{…}}.")
    nezname = sorted(set(udaje) - set(PREDVOLENE))
    if nezname:
        print(f"CONFIG_UPOZORNENIE: neznáme kľúče v {p.name}: {', '.join(nezname)} (ignorujú sa)")
    cfg.update({k: v for k, v in udaje.items() if k in PREDVOLENE})
    for k in PREDVOLENE:
        v = os.environ.get("EDUPAGE_AGENT_" + k.upper())
        if v is not None:
            cfg[k] = v
        if isinstance(PREDVOLENE[k], int):
            try:
                cfg[k] = int(cfg[k])
            except (TypeError, ValueError):
                raise ChybaNastaveni(f"CONFIG_CHYBA: {k} musí byť celé číslo (je {cfg[k]!r}).")
    cfg["home_assistant_url"] = str(cfg["home_assistant_url"]).rstrip("/")
    cfg["ollama_url"] = str(cfg["ollama_url"] or "").rstrip("/")
    return cfg


CFG = nacitaj()
