# ALDI UK feed

Merges several feeds, keeps only posts mentioning ALDI, sorts newest first, and publishes
a web page (`docs/index.html`) plus an RSS feed (`docs/feed.xml`) on GitHub Pages. Free.

## Setup (about 15 minutes)

1. **Get an RSS feed URL for each Facebook source** (the one part this project can't do itself).
   Try RSS.app, FetchRSS or a RSS-Bridge instance. This works for public *Pages* only,
   not personal profiles or groups.
2. Put the feed URLs in `feeds.txt` (format: `Name | URL`).
3. Create a **public** GitHub repository and upload everything in this folder
   (including the hidden `.github` folder).
4. Repo **Settings > Pages**: Source = "Deploy from a branch", Branch = `main`, folder = `/docs`.
5. Repo **Actions** tab: run "Update ALDI feed" once manually. After that it runs every 30 minutes.
6. Your feed will be at `https://YOUR-USERNAME.github.io/YOUR-REPO/`

Posts are kept in `docs/items.json`, so older ALDI posts stay even after they drop out of the source feeds.
If one source breaks, the others still work and the page shows a warning.
