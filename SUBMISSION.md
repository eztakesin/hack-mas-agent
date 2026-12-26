# Hack-mas submission checklist

Deadline: before midnight PST, Friday Jan 1, 2027 (= Jan 2, 13:45 Kathmandu).
One entry per person. Judges: Box, Pinecone, Deepgram, WorkOS.

## Required
- [x] Built during Hack-mas (started Dec 26, 2026, after 13:45 Kathmandu)
- [x] Personal agent code: https://github.com/eztakesin/hack-mas-agent
- [ ] Runs on a Sprite — deploy with `scripts/deploy-sprite.sh dawei-jiang snowglobe`,
      record the Sprite URL here: __________
- [ ] At least one Sprites connector connected + granted to the Sprite
      (GitHub OAuth and/or OpenRouter managed/BYOK) — verify in the UI
      "Connectors" card shows `connected`, and GitHub pulse lists real repos
- [ ] Share: post a short demo on X / Bluesky / LinkedIn / Reddit, tag @flydotio
- [ ] Submit: code link + demo link + 1–2 sentence description (see README blurb)

## 60-second demo script
1. Open the Sprite URL — briefing is already there (persistent memory).
2. Point at the Connectors card: GitHub/OpenRouter `connected`, no keys on the Sprite.
3. GitHub pulse: real repos + open issues, fetched through the gateway.
4. Ask "What should I do next?" — model answer grounded in deadlines + GitHub.
5. Add a deadline, mark one done, refresh — state survived on the Sprite disk.
6. Zoom out on the sweater. It blinks. That is the whole pitch for the
   Ugliest Sweater Award.

## Draft share post
> 🎄 I built Snowglobe for @flydotio Hack-mas: a personal chief-of-staff agent
> living on a Sprite. It tracks my deadlines across two timezones, pulls a
> GitHub pulse and model answers through Sprites connectors (no API key ever
> touches the Sprite), and wears an aggressively ugly sweater.
> Code: https://github.com/eztakesin/hack-mas-agent
> Demo: <sprite-url / video>
