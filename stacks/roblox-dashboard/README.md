# Roblox games dashboard

One private page with the numbers of the owner's Roblox games: who is playing,
whether anybody is new, for how long, on what, and who wins. It asks Roblox once an
hour through the official
[analytics API](https://create.roblox.com/docs/cloud/guides/analytics).

Deployment entrypoint: [`compose.yaml`](compose.yaml). Address:
`https://roblox.pownet.uk`, private network only.

## Service

| Service | Role | Network exposure |
|---|---|---|
| `roblox-dashboard` | Python standard-library server and one page | `general_brg` only; no host port |

It is stateless. Roblox keeps the history, so there is no volume, no database and
nothing to back up; a restart asks again and is ready in a few seconds.

## Adding a game

1. Add an entry to [`app/games.json`](app/games.json). `universe` (the number on the
   game's page in the Creator Dashboard) and `name` are enough.
2. Check that the Roblox key covers the new game. A key made with **Restrict by
   Experience** switched off covers all of the owner's games, later ones included.
3. Merge, then sync and deploy the stack in Dockhand.

Optional parts of an entry, both based on the game's own
[custom events](https://create.roblox.com/docs/production/analytics/custom-events):

- `counts`: events to add up, each with a label.
- `results`: one event per player at the end of a round, with a field naming the side
  (matched by `prefix`) and a field holding `Won` or `Lost`. A side's loss counts as
  the other side's win.

A person who played on several days is counted once in "different people". A round with
two players gives two results.

## What a day means

Roblox releases a day's numbers between the next morning and the next evening. Until
then the page says "Not in yet" instead of showing a zero. If two full days pass without
any numbers, it takes it that nobody played. Days run from midnight to midnight UTC.

## Environment

| Variable | Default | Purpose |
|---|---|---|
| `ROBLOX_API_KEY` | required, secret | Roblox Open Cloud key with `universe.analytics:read` only |
| `REFRESH_MINUTES` | `60` | How often to ask Roblox (at least 15) |
| `PUID` / `PGID` | `1000` | Container identity |
| `ROBLOX_DASHBOARD_MEMORY_LIMIT` | `128m` | Memory bound |
| `ROBLOX_DASHBOARD_CPUS` | `0.5` | CPU bound |

The key is a Dockhand encrypted variable. Roblox switches off a key that has not been
used for 60 days, so a long outage can need a new one; the page says so when Roblox
refuses the key.

## Private access

The page has no login. It shows how often a small group of people play, so keep it on
the private network: NPMplus forwards `roblox.pownet.uk` to
`http://roblox-dashboard:8080`, with UniFi A records to `192.168.110.102`. Do not add a
Cloudflare Tunnel route or public DNS record.

## Checks

```sh
python -m unittest discover -s stacks/roblox-dashboard/tests -v
```

After a deployment, `/healthz` answers `ok`, and the log says `numbers read` for each game.

The font is [Atkinson Hyperlegible Next](https://github.com/googlefonts/atkinson-hyperlegible-next),
under the SIL Open Font License (`app/static/atkinson-next-OFL.txt`).
