<img src="https://raw.githubusercontent.com/Kenn1b/kenn1b/main/assets/logo.svg" width="72" align="right" alt="Kenn1b">

# 🔍 Lovelace-lint för Home Assistant

En nattlig kontroll av dina dashboards som hittar felen **innan du trycker på dem**: en knapp som pekar på en borttagen entitet, en popup-länk som inte går någonstans, eller ett kort som aldrig uppdateras.

Den är **tyst när allt är i ordning** och skickar en notis bara när något är fel.

```
== min-dashboard ==
SAKNAD ENTITET  sensor.gammal_temperatur refereras men finns inte
TRASIG POPUP    vy 'hem' navigerar till #lampor men har ingen popup med den hashen
TRASIG VY-LÄNK  /min-dashboard/bil pekar på en vy som inte finns
SAKNAD MALL     ett kort använder mallen 'min_knapp' som inte är definierad
OLYSSNAD        kortet 'Väder' läser sensor.ute_temp utan att ha dem i triggers_update
```

## Vad den kontrollerar

| Kontroll | Hittar |
|----------|--------|
| **Saknade entiteter** | Entiteter i kort, villkor, `variables` och `states['x']` i button-card-JS som inte längre finns. Det är vanligt efter att en integration bytts ut eller en enhet döpts om. |
| **Trasiga popup-länkar** | `navigation_path: '#hash'` utan en popup (t.ex. Bubble Card) med samma hash i vyn |
| **Trasiga vy-länkar** | Länkar till `/dashboard/vy` där vyn inte finns |
| **Saknade mallar** | Kort som använder en `button_card_templates`-mall som inte är definierad |
| **Olyssnade kort** | button-card som läser andra entiteter i JS utan att ha dem i `triggers_update`, så att kortet visar gamla värden |
| *Oanvända mallar* | *Informativt: mallar som inte används av något kort. Visas med `--visa-info` och påverkar inte notisen.* |

## Installation

### 1. Skapa en token

Klicka på ditt namn längst ner i sidomenyn, gå till fliken **Säkerhet** och välj **Långlivade åtkomsttokens** → **Skapa token**. Döp den till `Lint` och kopiera den.

> Linten läser bara. Vill du begränsa token kan du skapa den på en egen användare utan adminrättigheter.

### 2. Lägg filerna i `/config`

Med **File editor** (eller Samba/Studio Code Server):

- **`lovelace_lint.py`**: innehållet i [`lovelace_lint.py`](lovelace_lint.py), bredvid `configuration.yaml`.
- **`lint_token.txt`**: din token och ingenting annat, utan radbrytning efter.

> I File editor och Samba heter mappen `homeassistant`, men Home Assistant själv ser den som `/config`. Det är samma mapp.

### 3. Lägg till `shell_command`

Lägg till raden från [`configuration.yaml`](configuration.yaml) i din `configuration.yaml`, byt `min-dashboard` mot din dashboards url_path och starta om Home Assistant.

Url_path är det som står efter adressen i webbläsaren: `http://ha.local/`**`min-dashboard`**`/hem`. Flera dashboards skriver du efter varandra med mellanslag. Standarddashboarden heter `lovelace`.

### 4. Provkör

Öppna **Verktyg** (hette *Utvecklarverktyg* före 2026.8) → **Åtgärder**, välj `shell_command.lovelace_lint` och bocka i **Returnera svar**:

- `returncode: 0`: allt är i ordning.
- `returncode: 1`: fel hittades, och de står i `stdout`.
- `returncode: 2`: linten kunde inte köras. Orsaken står i `stdout` (fel token, fel adress, dashboarden finns inte …).

### 5. Automationen

Skapa en ny automation, välj **⋮** → **Redigera i YAML** och klistra in [`automation.yaml`](automation.yaml). Byt `notify.mobile_app_din_telefon` mot din telefon.

Den kör kl. 04:17 varje natt. Notisen går på en egen tyst kanal (`Lint`), så den ligger och väntar i notisfältet utan att låta. Rubriken visar om linten hittade fel eller inte kunde köras alls.

## Bra att veta

- **Bara storage-dashboards**, alltså sådana du redigerar i gränssnittet. YAML-dashboards stöds inte.
- **Annan port eller HTTPS?** Linten pratar med Home Assistant på `http://localhost:8123`. Har du ändrat port, eller har `ssl_certificate` under `http:`, lägger du till `--url` med rätt adress i `shell_command`-raden.
- **Testa offline** mot sparade filer: `python3 lovelace_lint.py --config dash.json --states states.json min-dashboard`
- **Lägg aldrig upp `lint_token.txt`** någonstans. Den ger läsåtkomst till hela ditt Home Assistant.
