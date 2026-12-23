"""Public storefront availability monitor; never purchases or reserves stock."""
import argparse
import copy
import json
import os
import re
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, urlunsplit, urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent


class ShopError(Exception):
    pass


class AccessDenied(ShopError):
    """Stop requests to this shop for this run."""


def status_error(code):
    if code in (401, 403, 429):
        return AccessDenied(f"HTTP {code}: toegang geweigerd of verzoeklimiet")
    return ShopError(f"HTTP {code}")


def clean_url(url):
    p = urlsplit(url)
    return urlunsplit((p.scheme, p.netloc, p.path, "", ""))


def with_query(url, **values):
    return clean_url(url) + "?" + urlencode(values)


def normalize_size(value):
    return str(value).strip().upper().replace("XXXL", "3XL").replace("XXL", "2XL")


def wanted(product, size):
    sizes = [normalize_size(s) for s in product.get("sizes", [])]
    return not sizes or normalize_size(size) in sizes


def check_url(url, shop):
    parsed = urlsplit(url)
    hosts = {"alo": {"www.aloyoga.com", "aloyoga.com"},
             "lululemon": {"www.eu.lululemon.com", "eu.lululemon.com"}}
    locale = {"alo": "/fr-be/", "lululemon": "/en-lu/"}[shop]
    if parsed.scheme != "https" or parsed.hostname not in hosts[shop] or not parsed.path.startswith(locale):
        raise ShopError("Onverwachte webshop-URL")
    return url


def formatted_price(cents):
    if type(cents) not in (int, float):
        return None
    return f"€{cents / 100:.2f}".replace(".", ",")


class Alo:
    def __init__(self, pause):
        self.pause = pause

    def get(self, url, json_mode=False):
        check_url(url, "alo")
        time.sleep(self.pause)
        try:
            request = Request(url, headers={"Accept": "application/json" if json_mode else "text/html",
                                          "User-Agent": "PersonalStockMonitor/1.0"})
            with urlopen(request, timeout=20) as response:
                check_url(response.url, "alo")
                content = response.read(12_000_000).decode("utf-8")
        except HTTPError as exc:
            raise status_error(exc.code) from None
        except (URLError, TimeoutError, UnicodeError):
            raise ShopError("Netwerkfout bij Alo Yoga") from None
        if json_mode:
            try:
                return json.loads(content)
            except ValueError:
                raise ShopError("Geen geldige product-JSON") from None
        return content

    def product(self, product):
        seed = clean_url(product["url"])
        slug = seed.rsplit("/", 1)[-1]
        prefix = slug.split("-", 1)[0].lower()
        base = seed.rsplit("/", 1)[0]
        html = self.get(seed).replace(r"\/", "/")
        # ProductGroup structured data contains sibling product handles by style.
        handles = sorted(set(re.findall(r"/products/(" + re.escape(prefix) + r"-[a-z0-9-]+)", html, re.I)))
        if not handles:
            raise ShopError("Geen kleurvarianten gevonden op de Alo-productpagina")
        if slug not in handles:
            raise ShopError("Oorspronkelijk product niet gevonden op pagina")
        colors, variants, failures = {}, {}, []
        for handle in handles:
            try:
                url = base + "/" + handle
                data = self.get(url + ".js", True)
                color, rows = parse_alo(data, url, product)
                colors[handle] = color
                variants.update(rows)
            except AccessDenied:
                raise
            except (ShopError, KeyError, TypeError, ValueError) as exc:
                failures.append(f"{handle}: {type(exc).__name__}")
        if not colors:
            raise ShopError("Geen enkele kleur kon worden gecontroleerd")
        return {"colors": colors, "variants": variants}, failures

    def collection(self, item):
        html = self.get(item["url"]).replace(r"\/", "/")
        if "productVariants" not in html:
            raise ShopError("Geen collectiegegevens gevonden")
        handles = list(dict.fromkeys(re.findall(r"/products/([a-z][0-9]{3,5}[a-z0-9]*-[a-z0-9-]+)", html, re.I)))
        base = item["url"].split("/collections/")[0] + "/products/"
        # One new-product alert per style, not per color.
        items = {}
        for slug in handles:
            style = slug.split("-", 1)[0].lower()
            items.setdefault(style, {"name": slug.replace("-", " ").title(), "url": base + slug})
        if len(items) < 3:
            raise ShopError("Collectie lijkt onvolledig")
        return items


def parse_alo(data, url, product):
    if not isinstance(data, dict) or not data.get("variants") or not data.get("options"):
        raise ShopError("Onvolledige product-JSON")
    option_names = {str(x["name"]).lower(): int(x["position"]) for x in data["options"]}
    if "color" not in option_names or "size" not in option_names:
        raise ShopError("Kleur- of maatoptie ontbreekt")
    color_position, size_position = option_names["color"], option_names["size"]
    slug = url.rsplit("/", 1)[-1]
    result = {}
    colors = set()
    for row in data["variants"]:
        color = row.get(f"option{color_position}")
        size = row.get(f"option{size_position}")
        if not color or not size or type(row.get("available")) is not bool:
            raise ShopError("Variantgegevens onvolledig")
        colors.add(color)
        if wanted(product, size):
            result[f"{slug}:{normalize_size(size)}"] = {
                "color_id": slug, "color": color, "size": normalize_size(size),
                "available": row["available"], "price": formatted_price(row.get("price")),
                "url": with_query(url, variant=row["id"])
            }
    if len(colors) != 1:
        raise ShopError("Onverwachte combinatie van kleuren in product-JSON")
    return next(iter(colors)), result


# These selectors were verified against the actual Pace Breaker product page.
# Each separate public product page is loaded as a normal browser navigation.
LULU_DOM = """() => ({
    colors: Array.from(document.querySelectorAll('button[data-color-title][data-attr-value]')).map(e=>{
        let price=null;
        for(let parent=e.parentElement, n=0; parent && n<5; parent=parent.parentElement,n++){
            const prices=[...new Set([...parent.querySelectorAll('.markdown-prices[aria-label]')].map(p=>p.getAttribute('aria-label')))];
            if(prices.length===1){price=prices[0];break;}
            if(prices.length>1)break;
        }
        return {id:e.getAttribute('data-attr-value'), name:e.getAttribute('data-color-title'),
          selected:e.classList.contains('selected')||e.getAttribute('aria-current')==='true', price};
    }),
    sizes: Array.from(document.querySelectorAll('input[name="select-size"][data-attr-value]')).map(e=>({
        size:e.getAttribute('data-attr-value'), label:e.getAttribute('aria-label'),
        disabled:e.disabled||e.classList.contains('disabled')||e.getAttribute('aria-disabled')==='true',
        url:e.getAttribute('value')
    }))
})"""


def parse_lulu_colors(dom):
    colors = {}
    for c in dom.get("colors", []):
        if not c.get("id") or not c.get("name"):
            continue
        entry = colors.setdefault(c["id"], {"name": c["name"], "selected": False, "price": None})
        entry["selected"] |= bool(c.get("selected"))
        if c.get("price"):
            m = re.search(r"€\s*[\d.,]+", c["price"])
            if m:
                entry["price"] = m.group(0).replace(" ", "")
    if not colors:
        raise ShopError("Geen Lululemon-kleurvelden gevonden")
    return colors


def parse_lulu_sizes(dom, color_id, color, url, product):
    row_map = {}
    if not dom.get("sizes"):
        raise ShopError("Geen maatvelden gevonden")
    # Verify that the site actually selected the requested color.
    current_colors = parse_lulu_colors(dom)
    if not current_colors.get(color_id, {}).get("selected"):
        raise ShopError("De gevraagde kleur is niet geselecteerd")
    for row in dom["sizes"]:
        size, label = row.get("size"), row.get("label")
        if not size or not label or type(row.get("disabled")) is not bool:
            raise ShopError("Onvolledig maatveld")
        # An absent size is unknown, never assumed sold out.
        if not wanted(product, size):
            continue
        label_lower = label.lower()
        available = not (row["disabled"] or "sold out" in label_lower or "out of stock" in label_lower)
        key = f"{color_id}:{normalize_size(size)}"
        info = {
            "color_id": color_id, "color": color["name"], "size": normalize_size(size),
            "available": available, "price": current_colors[color_id].get("price") or color.get("price"),
            "url": url
        }
        if key in row_map and row_map[key]["available"] != available:
            raise ShopError("Tegenstrijdige voorraadvelden")
        row_map[key] = info
    return row_map


class Lulu:
    def __init__(self, pause):
        self.pause = pause
        self.manager = self.browser = self.context = None

    def start(self):
        if self.browser is None:
            from playwright.sync_api import sync_playwright
            self.manager = sync_playwright().start()
            self.browser = self.manager.chromium.launch(headless=True)
            self.context = self.browser.new_context(locale="en-BE")
            self.page = self.context.new_page()
            # Avoid downloading unnecessary visual media; no stealth, proxies or CAPTCHA handling.
            self.page.route("**/*", lambda route: route.abort() if route.request.resource_type in {"image","media","font"} else route.continue_())

    def load(self, url, selector):
        check_url(url, "lululemon")
        self.start()
        time.sleep(self.pause)
        try:
            response = self.page.goto(url, wait_until="domcontentloaded", timeout=25000)
            if response and response.status >= 400:
                raise status_error(response.status)
            check_url(self.page.url, "lululemon")
            title = self.page.title().lower()
            if any(x in title for x in ("access denied", "just a moment", "verify you are human", "captcha")):
                raise AccessDenied("Webshop vraagt menselijke verificatie")
            self.page.locator(selector).first.wait_for(state="attached", timeout=12000)
        except (AccessDenied, ShopError):
            raise
        except Exception:
            raise ShopError("Pagina of verwachte voorraadvelden niet bereikbaar") from None

    def product(self, product):
        url = product["url"]
        pid = urlsplit(url).path.rsplit("/", 1)[-1].removesuffix(".html")
        self.load(url, 'button[data-color-title][data-attr-value]')
        dom = self.page.evaluate(LULU_DOM)
        colors = parse_lulu_colors(dom)
        all_variants, failures = {}, []
        for cid, c in colors.items():
            color_url = with_query(url, **{f"dwvar_{pid}_color":cid})
            try:
                current = dom
                if not c["selected"]:
                    self.load(color_url, 'input[name="select-size"][data-attr-value]')
                    current = self.page.evaluate(LULU_DOM)
                all_variants.update(parse_lulu_sizes(current, cid, c, color_url, product))
            except AccessDenied:
                raise
            except ShopError:
                failures.append(f"{c['name']}: maatvelden niet bevestigd")
        if len(failures) == len(colors):
            raise ShopError("Kon voor geen enkele kleur voorraad bevestigen")
        return {"colors": {k:v["name"] for k,v in colors.items()}, "variants": all_variants}, failures

    def collection(self, item):
        self.load(item["url"], 'main a[href*="/p/"], #main-content a[href*="/p/"]')
        links = self.page.evaluate("""() => [...document.querySelectorAll('main a[href*="/p/"], #main-content a[href*="/p/"]')].map(e=>({url:e.href,name:e.getAttribute('aria-label')||e.textContent.trim()}))""")
        result = {}
        for link in links:
            p = urlsplit(link["url"])
            m = re.search(r"/p/([^/]+)/([^/]+)\.html$", p.path)
            if not m or p.hostname not in {"www.eu.lululemon.com", "eu.lululemon.com"}:
                continue
            result.setdefault(m.group(2), {"name": m.group(1).replace("-", " ").title(), "url":clean_url(link["url"])})
        if len(result) < 3:
            raise ShopError("Collectie lijkt onvolledig")
        return result

    def close(self):
        try:
            if self.browser:
                self.browser.close()
        finally:
            if self.manager:
                self.manager.stop()


def variant_text(row, product):
    priority = "⭐ " if any(s.lower() in row["color"].lower() for s in product.get("priority_colors", [])) else ""
    return f"{priority}{row['color']} · maat {row['size']}" + (f" · {row['price']}" if row.get("price") else "")


def product_changes(product, previous, current, alerts):
    """Use only positively observed stock; preserve prior values on partial or missing data."""
    old = previous or {"colors": {}, "variants": {}}
    new = copy.deepcopy(old)
    # A missing color is not evidence that it is unavailable. Keep historical colors.
    new["colors"].update(current["colors"])
    lines = []
    first = previous is None
    reported_prices = set()
    for cid, cname in current["colors"].items():
        if not first and cid not in old["colors"] and alerts.get("new_color"):
            link = next((v["url"] for v in current["variants"].values() if v["color_id"] == cid), product["url"])
            lines.append(f"🎨 Nieuwe kleur: {cname}\n{link}")
    for key, row in current["variants"].items():
        past = old["variants"].get(key)
        # Preserve known price if a page no longer exposes the price field.
        if past and row.get("price") is None:
            row = {**row, "price":past.get("price")}
        new["variants"][key] = row
        label = variant_text(row, product)
        if first and alerts.get("initial_stock") and row["available"]:
            lines.append(f"✅ Nu beschikbaar: {label}\n{row['url']}")
        elif not first and past is None:
            if alerts.get("new_size"):
                state = "beschikbaar" if row["available"] else "uitverkocht"
                lines.append(f"🆕 Nieuwe variant: {label} ({state})\n{row['url']}")
            elif row["available"] and alerts.get("restock"):
                lines.append(f"✅ Beschikbaar: {label}\n{row['url']}")
        elif past:
            if not past["available"] and row["available"] and alerts.get("restock"):
                lines.append(f"🚨 RESTOCK: {label}\n{row['url']}")
            if past["available"] and not row["available"] and alerts.get("sold_out"):
                lines.append(f"⚪ Uitverkocht: {label}")
            if past.get("price") and row.get("price") and past["price"] != row["price"] and alerts.get("price"):
                price_key = (row["color_id"],past["price"],row["price"])
                if price_key not in reported_prices:
                    reported_prices.add(price_key)
                    lines.append(f"💶 Prijs: {row['color']} · maat {row['size']}: {past['price']} → {row['price']}\n{row['url']}")
    if first and alerts.get("initial_stock") and not lines:
        lines.append("Startcontrole: geen bevestigde voorraad in je gekozen maten.")
    return new, lines


def collection_changes(previous, current, enabled):
    old = previous or {}
    lines = []
    if previous is not None and enabled:
        for key in current.keys() - old.keys():
            row = current[key]
            lines.append(f"🆕 {row['name']}\n{row['url']}")
    return {**old, **current}, sorted(lines)


def telegram_api(token, method, payload):
    """Call the Bot API without printing credentials, raw errors or chat details."""
    if not re.fullmatch(r"\d+:[A-Za-z0-9_-]+", token):
        raise ShopError("Voeg een geldig TELEGRAM_BOT_TOKEN toe als GitHub Secret.")
    try:
        req = Request(
            f"https://api.telegram.org/bot{token}/{method}",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urlopen(req, timeout=20) as response:
            result = json.load(response)
        if result.get("ok") is not True:
            raise ValueError()
        return result.get("result")
    except Exception:
        raise ShopError("Telegram-aanvraag mislukt; controleer het token en je botinstellingen.") from None


def choose_setup_chat(updates, now):
    """Only accept a recent, explicit setup request in a private chat."""
    if not isinstance(updates, list):
        raise ShopError("Ongeldig antwoord van Telegram.")
    candidates = set()
    for update in updates:
        if not isinstance(update, dict):
            continue
        msg = update.get("message") or {}
        chat = msg.get("chat") or {}
        sender = msg.get("from") or {}
        date = msg.get("date")
        chat_id = chat.get("id")
        if (
            chat.get("type") == "private"
            and sender.get("id") == chat_id
            and not sender.get("is_bot")
            and type(chat_id) is int and chat_id > 0
            and type(date) is int and now - 900 <= date <= now + 60
            and msg.get("text", "").strip() == "/stockalert_setup"
        ):
            candidates.add(chat_id)
    if len(candidates) != 1:
        raise ShopError(
            "Geen unieke recente privéchat gevonden. Stuur /stockalert_setup naar je eigen bot "
            "en start deze stap opnieuw. Bij meerdere chats: gebruik je lokale chat-ID-hulpmiddel."
        )
    return candidates.pop()


def telegram_chat_setup():
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    updates = telegram_api(token, "getUpdates", {"limit": 100, "timeout": 0})
    chat_id = choose_setup_chat(updates, int(time.time()))
    telegram_api(token, "sendMessage", {
        "chat_id": chat_id,
        "text": (
            "✅ StockAlert: je Telegram-verbinding werkt.\n\n"
            f"Je TELEGRAM_CHAT_ID is: {chat_id}\n\n"
            "Voeg dit getal toe als repository secret TELEGRAM_CHAT_ID op GitHub. "
            "Start daarna de workflow in modus telegram-test of live."
        ),
        "link_preview_options": {"is_disabled": True},
    })
    print("Chat-ID is uitsluitend naar de bevestigde privéchat verzonden.", flush=True)
    return 0


class Telegram:
    def __init__(self, dry_run=False):
        self.dry_run = dry_run
        self.token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
        self.chat = os.environ.get("TELEGRAM_CHAT_ID", "")
        if not dry_run and (not re.fullmatch(r"\d+:[A-Za-z0-9_-]+", self.token) or not re.fullmatch(r"-?\d+", self.chat)):
            raise ShopError("Voeg TELEGRAM_BOT_TOKEN en TELEGRAM_CHAT_ID toe als GitHub Secrets.")

    def send(self, heading, lines):
        if not lines:
            return
        chunks = []
        current = heading
        for line in lines:
            if len(current) + len(line) + 2 > 3500:
                chunks.append(current)
                current = heading
            current += "\n\n" + line
        chunks.append(current)
        for text in chunks:
            if self.dry_run:
                print(text, flush=True)
                continue
            telegram_api(self.token, "sendMessage", {
                "chat_id": self.chat,
                "text": text,
                "link_preview_options": {"is_disabled": True},
            })
            time.sleep(0.35)


def save_state(path, state):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(path)


def run(args):
    config = json.loads(Path(args.config).read_text(encoding="utf-8"))
    path = Path(args.state)
    state = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"products":{},"collections":{},"errors":{}}
    if not all(isinstance(state.get(k),dict) for k in ("products","collections","errors")):
        raise ShopError("Ongeldig state.json; herstel eerdere versie voordat je verdergaat.")
    telegram = Telegram(args.dry_run)
    if args.telegram_test:
        telegram.send("✅ Stock checker online", ["Je Telegram-bot is correct verbonden."])
        return 0
    alerts = config["alerts"]
    pause = max(float(config.get("request_pause_seconds", 1.5)),1.0)
    shops = {"alo":Alo(pause), "lululemon":Lulu(pause)}
    blocked = state.setdefault("blocked", {})
    denied = set()
    paused = config.get("paused_shops", {})
    announced_pauses = set()
    failed = False
    def persist():
        if not args.dry_run:
            save_state(path, state)

    def report_error(item, message):
        nonlocal failed
        failed = True
        print(f"WAARSCHUWING {item['name']}: {message}", flush=True)
        if alerts.get("errors") and item["id"] not in state["errors"]:
            telegram.send("⚠️ Stock checker: bron niet volledig bereikbaar", [item["name"], message, "De vorige bevestigde voorraadstatus blijft behouden."])
        state["errors"][item["id"]] = message
        persist()

    def recover(item):
        if item["id"] in state["errors"]:
            if alerts.get("errors"):
                telegram.send("✅ Stock checker: bron hersteld", [item["name"]])
            del state["errors"][item["id"]]

    try:
        # Alo first: a Lululemon browser failure must not stop successful Alo checks.
        items = [(p,"products") for p in config["products"]] + [(p,"collections") for p in config["collections"]]
        items.sort(key=lambda t: (t[0]["shop"] != "alo", t[1] == "collections"))
        for item, bucket in items:
            if args.only and item["shop"] != args.only:
                continue
            shop = item["shop"]
            if shop in paused:
                if shop not in announced_pauses:
                    print(f"Gepauzeerd: {shop} — {paused[shop]}", flush=True)
                    announced_pauses.add(shop)
                continue
            if shop in denied or blocked.get(shop, 0) > time.time():
                report_error(item, "Webshop weigert toegang: 24 uur pauze voor deze webshop.")
                continue
            if bucket == "collections" and not alerts.get("new_product"):
                continue
            print(f"Controleren: {item['name']}", flush=True)
            try:
                if bucket == "products":
                    current, incomplete = shops[shop].product(item)
                else:
                    current = shops[shop].collection(item)
                    incomplete = []
            except AccessDenied as exc:
                denied.add(shop)
                blocked[shop] = int(time.time()) + 86400
                report_error(item, str(exc) + ". Deze webshop wordt 24 uur gepauzeerd.")
                continue
            except ShopError as exc:
                report_error(item, str(exc))
                continue
            except Exception as exc:
                report_error(item, "Onverwachte bronfout: " + type(exc).__name__)
                continue
            blocked.pop(shop, None)
            previous = state[bucket].get(item["id"])
            if bucket == "products":
                updated, lines = product_changes(item,previous,current,alerts)
                print(f"  {len(current['colors'])} kleuren / {len(current['variants'])} bevestigde maatvarianten", flush=True)
            else:
                updated, lines = collection_changes(previous,current,alerts.get("new_product"))
                print(f"  {len(current)} productstijlen op de collectiepagina", flush=True)
            # Save only after successful delivery; no data loss on Telegram failure.
            telegram.send(item["name"],lines)
            state[bucket][item["id"]] = updated
            if incomplete:
                report_error(item, "; ".join(incomplete)[:500])
            else:
                recover(item)
            persist()
    finally:
        shops["lululemon"].close()
    return 2 if failed else 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config",default=str(ROOT/"config.json"))
    parser.add_argument("--state",default=str(ROOT/"state.json"))
    parser.add_argument("--dry-run",action="store_true")
    parser.add_argument("--telegram-test",action="store_true")
    parser.add_argument("--telegram-chat-setup",action="store_true")
    parser.add_argument("--only",choices=["alo","lululemon"])
    args = parser.parse_args()
    try:
        if args.telegram_chat_setup:
            if args.dry_run:
                raise ShopError("Chat-ID setup is geen droogtest.")
            return telegram_chat_setup()
        return run(args)
    except ShopError as exc:
        print(f"FOUT: {exc}",file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
