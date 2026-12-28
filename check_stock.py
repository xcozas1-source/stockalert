"""Checks Shopify product pages (e.g. aloyoga.com) for wanted sizes and sends a
Telegram message when one comes (back) in stock.

Secrets come from environment variables:
  TELEGRAM_TOKEN    (required)
  TELEGRAM_CHAT_ID  (optional; found automatically from the last /start message)
Run with --dry-run to only print the status.
"""
import json
import os
import sys
import urllib.parse
import urllib.request
from pathlib import Path

DIR = Path(__file__).resolve().parent
CONFIG = json.loads((DIR / "config.json").read_text(encoding="utf-8"))
STATE_PATH = DIR / "state.json"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
DRY_RUN = "--dry-run" in sys.argv


def get_json(url, data=None):
    headers = {"User-Agent": UA}
    if data is not None:
        data = json.dumps(data).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def telegram(method, payload=None):
    token = os.environ["TELEGRAM_TOKEN"].strip()
    return get_json(f"https://api.telegram.org/bot{token}/{method}", payload)


def find_chat_id(state):
    if os.environ.get("TELEGRAM_CHAT_ID", "").strip():
        return os.environ["TELEGRAM_CHAT_ID"].strip()
    if state.get("chat_id"):
        return state["chat_id"]
    updates = telegram("getUpdates").get("result", [])
    chats = [u["message"]["chat"]["id"] for u in updates if "message" in u]
    if not chats:
        sys.exit("Geen chat gevonden: stuur je bot /start in Telegram en probeer opnieuw.")
    state["chat_id"] = str(chats[-1])
    print(f"Chat id gevonden: {state['chat_id']}")
    return state["chat_id"]


def main():
    state = json.loads(STATE_PATH.read_text(encoding="utf-8")) if STATE_PATH.exists() else {}
    seen = state.setdefault("available", {})
    chat_id = None if DRY_RUN else find_chat_id(state)

    if not DRY_RUN and not state.get("welcomed"):
        telegram("sendMessage", {"chat_id": chat_id, "text":
                 "StockAlert draait. Je krijgt hier een bericht zodra je maat op voorraad is."})
        state["welcomed"] = True

    for p in CONFIG["products"]:
        base = p["url"].split("?")[0].rstrip("/")
        try:
            prod = get_json(base + ".js")
        except Exception as e:
            print(f"FOUT bij ophalen {p['name']}: {e}")
            continue
        wanted = {s.upper() for s in p["sizes"]}
        for v in prod["variants"]:
            opts = [o for o in (v.get("option1"), v.get("option2"), v.get("option3")) if o]
            size = next((o for o in opts if o.upper() in wanted), None)
            if not size:
                continue
            key, avail = str(v["id"]), bool(v["available"])
            print(f"{p['name']} - maat {size}: {'OP VOORRAAD' if avail else 'uitverkocht'}")
            prev = seen.get(key)  # None = nog nooit gezien
            changed = (avail if prev is None else prev != avail)
            if changed:
                status = "Op voorraad!" if avail else "Weer uitverkocht."
                msg = (f"{status}\n{p['name']}\nMaat: {size}\n"
                       f"Prijs: EUR {v['price'] / 100:.2f}\n{base}?variant={key}")
                if DRY_RUN:
                    print("  (dry-run) zou sturen:\n" + msg)
                else:
                    try:
                        telegram("sendMessage", {"chat_id": chat_id, "text": msg})
                        print("  Telegram-melding verstuurd.")
                    except Exception as e:
                        print(f"  FOUT bij Telegram: {e}")
                        continue
            seen[key] = avail

    if not DRY_RUN:
        STATE_PATH.write_text(json.dumps(state, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
