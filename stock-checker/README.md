# StockAlert — Lululemon & Alo Yoga

Uitgebreide versie van je persoonlijke voorraadchecker. De oude `check_stock.py` en `config.json` in de hoofdmap zijn ongewijzigd. De nieuwe monitor gebruikt uitsluitend de bestanden in `stock-checker/`.

## Status na de eerste GitHub-test

- **Alo Yoga werkt:** beide producten (4 kleurproducten per model, telkens 8 bevestigde maatvarianten) en de New Arrivals-pagina (40 productstijlen tijdens de test) zijn met succes gelezen vanaf de echte GitHub-runner.
- **Lululemon gepauzeerd:** de eerste echte GitHub-run gaf HTTP 403. De vier Lululemon-producten en de collectie blijven behouden in de configuratie, maar zijn voorlopig niet actief. Dit voorkomt herhaalde geweigerde aanvragen. Alleen hervatten nadat je hebt vastgesteld dat de webshop de gebruikte controlemethode toestaat; verwijder dan de sleutel `lululemon` in `paused_shops`. Gebruik intussen de officiële restockmelding van Lululemon voor gewenste kleur/maat waar die wordt aangeboden.
- Telegram-verzending moet nog worden geverifieerd met jouw eigen secrets.

## Producten

| Winkel | Product | Maat | Kleuren |
|---|---|---|---|
| Lululemon | Pace Breaker Jacket | L | Alle |
| Lululemon | Pace Breaker Jogger Regular | M | Alle, navy gemarkeerd met ⭐ |
| Lululemon | Cross Chill City-to-Trail Jacket | L | Alle |
| Lululemon | Zeroed In Slim-Fit Pant Regular | M | Alle |
| Alo Yoga | Elemental Full Zip Jacket | M en L | Alle zichtbare kleuren |
| Alo Yoga | Repetition Pant | M en L | Alle zichtbare kleuren |

Voor de artikelen zonder opgegeven maat gebruik ik L bij jassen en M bij broeken; bij Alo beide maten omdat de twee links naar M en L verwijzen. Wijzig alles naar wens in [config.json](config.json).

## Telegram verbinden

1. Open Telegram en maak indien nodig een bot aan via [@BotFather](https://t.me/BotFather), met het commando `/newbot`. Open de aangemaakte bot en stuur `/start`.
2. Ga naar GitHub → [Settings / Actions secrets](https://github.com/xcozas1-source/stockalert/settings/secrets/actions).
3. Voeg de volgende twee **repository secrets** toe, of gebruik de al bestaande geheimen:

   | Naam | Waarde |
   |---|---|
   | TELEGRAM_BOT_TOKEN | Token van BotFather (als `TELEGRAM_TOKEN` al bestaat, mag je die behouden) |
   | TELEGRAM_CHAT_ID | Het getal van je persoonlijke chat-ID |

   Zet deze waarden nooit in een bestand, commit, publieke log of chat met ChatGPT.
4. Ontbreekt het chat-ID? Stuur in de privéchat met je eigen bot het commando `/stockalert_setup`. Ga binnen 15 minuten naar [Actions / Stock checker](https://github.com/xcozas1-source/stockalert/actions/workflows/stock-check.yml), klik **Run workflow**, selecteer `chat-id` en start de run. De bot zoekt uitsluitend een recente, unieke privéchat met dit commando en stuurt het getal privé terug via Telegram (niet in de openbare workflowlog). Sla het getal op als repository secret `TELEGRAM_CHAT_ID`. Als meerdere chats het commando stuurden of er een webhook actief is, stopt deze stap veilig. Je kunt eventueel [get_chat_id.ps1](get_chat_id.ps1) lokaal gebruiken.
5. Ga naar [Actions / Stock checker](https://github.com/xcozas1-source/stockalert/actions/workflows/stock-check.yml) en klik **Run workflow**. Kies `telegram-test` en klik op de groene Run workflow-knop. Je bot stuurt een testbericht.
6. Start daarna nog een run met modus `live`. De monitor geeft een eerste overzicht van beschikbare gekozen maten. Vervolgens draait GitHub vanzelf om de 15 minuten (minuut 7, 22, 37 en 52 van elk uur).
7. Je computer mag uit. De openbare repository gebruikt de normale gratis GitHub-hosted Linux runner. De code, productvoorkeuren, voorraadstatus en logs zijn openbaar; Telegram-geheimen blijven privé. GitHub kan geplande runs vertragen of overslaan.

## Hoe de monitor werkt

- Alo Yoga: ontdekt kleuren van hetzelfde model in openbare productpagina's en leest de locale Shopify-variant-JSON.
- Lululemon: opent de gewone publieke productpagina in Chromium, leest de kleurstalen en controleert de uitgekozen maat per kleur. Het programma leest alleen; het plaatst geen bestellingen en reserveert geen voorraad.
- Meldingen voor restocks, nieuwe kleuren, nieuwe maatvarianten, uitverkochte maten, bevestigde prijswijzigingen en nieuwe productstijlen op de geladen eerste pagina van de twee heren-New Arrivals-collecties.
- Bij voorraad- of prijsvelden die ontbreken bewaart hij oude informatie in plaats van die ten onrechte als uitverkocht of prijsdaling te melden.
- Status staat in `stock-checker/state.json` en wordt alleen opgeslagen na succesvolle verzending. Geen chat-ID of token in de status. Dubbele meldingen worden normaal voorkomen (een onderbroken run na Telegram-verzending maar vóór de statuscommit kan opnieuw melden).
- Bij HTTP 401/403/429 of expliciete menselijke verificatie stopt de controle van die webshop 24 uur; geen CAPTCHA-bypass, proxy of stealth. Respecteer de voorwaarden en verzoeklimieten. Bij herhaalde weigering moet je deze bron uitschakelen of officiële restockmeldingen gebruiken.
- De workflow start bij wijzigingen in de monitor een droogtest; die schrijft geen voorraadstatus en stuurt geen Telegram-meldingen. Handmatig kan modus `dry-run` hetzelfde uitvoeren. De lichtgewicht test `telegram-test` en eenmalige modus `chat-id` vereisen geen browser.
- Als je secrets nog ontbreken, slaan geplande controles de installatie en voorraadcontrole over. Handmatige echte runs melden dat de secrets ontbreken.

## Instellingen

Open [config.json](config.json) en klik Edit. Maten: bijvoorbeeld `"sizes": ["L"]`. Een lege matenlijst controleert alle maten. Zet een alert in `alerts` op `false` om hem uit te schakelen. De collectiemonitor meldt pas eerder ongeziene producten nadat de nulmeting is gemaakt. Deze monitor kijkt niet naar alle artikelen op de volledige webshop.

De controlefrequentie staat in de workflow `.github/workflows/stock-check.yml`. GitHub ondersteunt ten minste 5 minuten tussen ingeplande runs, maar 15 minuten is een voorzichtige start. Openbare repositories kunnen na 60 dagen zonder repo-activiteit het schema verliezen; activeer het opnieuw via Actions indien nodig.

## Lokaal testen

Open de terminal in `stock-checker/`.

```bash
python -m unittest -v
python monitor.py --only alo --dry-run
```

Voor Lululemon:

```bash
python -m pip install playwright==1.62.0
python -m playwright install chromium
python monitor.py --only lululemon --dry-run
```

De twee Alo-producten en de Alo-collectie zijn succesvol getest vanaf GitHub. De Lululemon-velden zijn geïnspecteerd in een echte Chrome-productpagina, maar GitHub kreeg HTTP 403 toen de gewone browser de productpagina probeerde te openen; deze bron is gepauzeerd.

Documentatie: [GitHub Actions](https://docs.github.com/en/actions), [Telegram Bot API](https://core.telegram.org/bots/api), [Shopify Ajax API](https://shopify.dev/docs/api/ajax/reference/product).
