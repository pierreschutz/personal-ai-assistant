---
title: Trip App
created: 2027-01-02
updated: 2027-01-04
as_of: 2027-01-04
refresh: weekly
tags: [project]
---

# Trip App

A small web page that answers one question: where could Alex go this weekend? Alex picks a weekend and a longest drive
from Denver. The page suggests three places, with the drive time and the forecast for both days.

**Why:** on Friday evenings Alex opens ten tabs of maps and weather, then stays home. (Alex, 2027-01-02)

**Done when** Alex has planned one real weekend with it.

## Where it stands

It works for the coming weekend. Saved trips are lost when the app starts from another folder. The list of what is done
and what is left is in [[tasks/PS-12]].

## How it works

| File in the `trip-app` repo | What it does |
|---|---|
| `places.csv` | 25 places: name, drive time in minutes, one line on why to go |
| `pick.py` | Chooses three places for a weekend and a longest drive |
| `forecast.py` | Asks the US National Weather Service for each place. Free, no account |
| `store.py` | Saves chosen trips in a small database file, `trips.db` |
| `app.py` | The page itself, only on Alex's laptop |

## Things to know

- The forecast covers seven days. For a later weekend, the page says "no forecast yet". (2027-01-04)
- Map distance says little about a drive in the mountains. Every new place needs a drive time looked up by hand.
  (2027-01-04)
- The drive times are for winter roads. Some are shorter once the high passes open. (2027-01-04)

## Out of scope

Hotels, bookings, trips longer than a weekend, other people's trips. (Alex, 2027-01-02)

## Sessions

| Date | Result | Notes |
|---|---|---|
| 2027-01-02 | Scope, the list of places, the first page | |
| 2027-01-03 | Forecast next to each place | |
| 2027-01-04 | Real drive times, a first version of saving | [[session-handoffs/20270104-1810-trip-app]] |
