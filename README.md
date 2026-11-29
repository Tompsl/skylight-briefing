# Morning Briefing for Skylight

One event at the top of each day on the Skylight, updated automatically twice a day.

**Includes:** Tom's drive to the office, Frankie's commute (drive to Harlow, or the train to
London with what time to leave), weather, rain timing, frost warning, site weather alert, sunrise/sunset,
bins, bank holidays, clock changes, Spurs fixtures and results, PSL appointments
(count and first time only), drive time to the office, JonTec sales, wedding countdown
with milestones.

## Setup (about 15 minutes)

1. **Create a GitHub account** at github.com (free).
2. **Create a new repository** called `skylight-briefing`. Set it to **Public**
   (needed for the free calendar link). Nothing private goes in the files.
3. **Upload these files**: `briefing.py`, `config.json`, and the
   `.github/workflows/briefing.yml` file (keep the folder path).
4. **Turn on Pages**: Settings → Pages → Source: **GitHub Actions**.
5. **Add your secrets**: Settings → Secrets and variables → Actions → New repository secret.
   Add any you want (each one is optional):
   - `PSL_ICS_URL` – your published Outlook calendar link
   - `TOMTOM_KEY` – free key from developer.tomtom.com, for drive time
   - `SHOPIFY_TOKEN` – Shopify Admin API token with read_orders, for JonTec sales
   - `FRANKIE_ICS_URL` – Frankie's published Outlook.com calendar link, so it knows her London days
6. **Run it**: Actions tab → Morning briefing → Run workflow.
7. **Add to Skylight**: Sync New Calendar → Calendar URL →
   `https://Tompsl.github.io/skylight-briefing/briefing.ics`

## Changing things

Edit `config.json` – bin dates, wedding milestones, frost and wind limits,
what time you leave for the office.

## Privacy

The calendar link is public. The briefing only shows counts and times for PSL,
never customer names. The secrets are stored safely by GitHub and never appear
in the feed.
