# Free badminton courts – Laindon (shareable web page)

A web page your friends can open on any phone or computer. It lists every free slot on
Court 1, 2 and 3 for the next 365 days:
Mon/Wed/Thu/Fri 7–8pm and Sat 10–11am. It refreshes itself about every 30 minutes.
It only reads the club's public calendar and never books anything.

## One-time setup (about 10 minutes, free)

1. **Create a GitHub account** at https://github.com/signup (skip this if you already have one).
2. **Create a new repository.** Click **+** at the top right, then **New repository**.
   - Name: `laindon-courts` (this becomes part of the link)
   - Choose **Public**. GitHub Pages is free only for public repos. The code has no personal data in it.
   - Click **Create repository**.
3. **Upload the files.** On the new repo page, click **uploading an existing file**.
   - Unzip `laindon-courts-site.zip` on your PC and open the `laindon-courts-site` folder.
   - Select **everything inside it** (including the `.github` folder) and drag it into the browser.
     The `.github` folder is hidden by default. In File Explorer, go to **View → Show → Hidden items**.
   - Click **Commit changes**.
4. **Turn on Pages.** Go to **Settings → Pages**. Under **Build and deployment → Source**,
   choose **GitHub Actions**.
5. **Run it the first time.** Go to the **Actions** tab, click **Publish free courts page**,
   then click **Run workflow** and **Run workflow** again. Wait about 4 minutes until you see a green tick.
6. **Your link** is `https://YOUR-GITHUB-USERNAME.github.io/laindon-courts/`
   (it's also shown under Settings → Pages). Share it with your friends.

From then on the page updates itself automatically.

## Changing what it checks
Edit `court_watch.py` on GitHub (pencil icon):
- `TARGET_SLOTS` sets the days and times
- `COURTS` sets which courts

Edit `.github/workflows/publish.yml` to change how often it refreshes (the `cron` line).
