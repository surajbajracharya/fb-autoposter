# Facebook Autoposter

Every 10 minutes cron-job.org starts the GitHub workflow, which checks each website's feed. For every new article it:

1. takes the featured image and title
2. puts them on your template
3. posts the image to your Facebook Page with the title as caption
4. comments the article link on that post

Free. Runs on GitHub Actions, nothing to host.

---

## Step 1: Get your Facebook Page token (once per page)

1. Go to **developers.facebook.com**, log in with the account that is admin of the page.
2. **My Apps > Create App**. Name: `Page Autoposter`. Use case: **Other**, type **Business**.
3. Open **Tools > Graph API Explorer**.
   - Meta App: `Page Autoposter`
   - User or Page: **Get User Access Token**
   - Add permissions: `pages_show_list`, `pages_manage_posts`, `pages_read_engagement`, `pages_manage_engagement`
   - Click **Generate Access Token**, approve your page in the popup.
4. Open **Tools > Access Token Debugger**, paste the token, click **Debug**, then **Extend Access Token**. Copy the new token.
5. Back in Graph API Explorer, paste the extended token, run `GET me/accounts`.
6. From the result copy your page's `id` and `access_token`. This page token does not expire.

Keep the token private. Never paste it in chat or in any file.

## Step 2: Create the GitHub repo

1. Sign up / log in at **github.com**.
2. Top right **+ > New repository**.
   - Name: `fb-autoposter`
   - **Public** (unlimited free minutes). Your token stays secret either way.
     If you choose Private, change `*/15` to `*/30` in `.github/workflows/autopost.yml`, private repos get 2,000 free minutes per month.
3. Click **Create repository**, then **uploading an existing file**.
4. Drag in everything from this folder **including the `.github` folder** and click **Commit changes**.
   (If the browser skips `.github`, create the file manually: **Add file > Create new file**, name it `.github/workflows/autopost.yml`, paste its content.)

## Step 3: Add the secrets

Repo **Settings > Secrets and variables > Actions > New repository secret**. Add:

| Name | Value |
|---|---|
| `FB_PAGE_ID_INDESIGNMEDIA` | page `id` from Step 1 |
| `FB_PAGE_TOKEN_INDESIGNMEDIA` | page `access_token` from Step 1 |

## Step 4: First run

1. Repo **Actions** tab. If asked, click **I understand my workflows, go ahead and enable them**.
2. Click **Facebook autopost > Run workflow**.
3. First run posts **nothing**: it only records the articles already on the site, so old posts are never shared.
   A file `sites/indesignmedia/posted.json` appears in the repo.
4. From now on, any new article is posted within about 10 minutes.

To test right away: open `posted.json`, delete the line with your newest article, commit, and run the workflow again.

## Step 5: Use your real Canva template

1. In Canva, open your template, **hide the photo and the title text**, and download as **PNG** with **Transparent background** ticked (needs Canva Pro; otherwise leave the photo area as one flat color).
2. Upload it to `sites/indesignmedia/` as `template.png` (replace the placeholder).
3. Put your title font file (`.ttf`) in the `fonts/` folder and set in `sites/indesignmedia/config.json`:
   `"font": "../../fonts/YourFont-Bold.ttf"`
4. Set the box positions in `config.json` (pixels, `[left, top, width, height]` on a 1080x1080 canvas):
   - `photo_box`: where the featured image goes
   - `title_box`: where the title goes
   - `title_color`, `title_align` (`left` / `center` / `right`), `font_size_max`, `font_size_min`
   Long titles shrink automatically; if still too long they end with `...`.

Preview locally (optional, needs Python):
```
pip install -r requirements.txt
python autopost.py preview sites/indesignmedia "Some test title" https://example.com/photo.jpg preview.jpg
```

## Adding the second website

1. Copy the folder `sites/indesignmedia` to `sites/<newname>` and delete `posted.json` inside it if present.
2. In its `config.json` change `feed_url`, `page_id_env`, `token_env` (e.g. `FB_PAGE_ID_SITE2`, `FB_PAGE_TOKEN_SITE2`), template and boxes.
3. Add those two secrets in GitHub (Step 3).
4. In `.github/workflows/autopost.yml` the `SITE2` lines are already there; rename them if you used other names.

If both sites post to the same Facebook page, both configs can point to the same secrets.

## Good to know

- **Feed for indesignmedia.net** is `https://indesignmedia.net/feed/?post_type=blog` because the articles use a custom "blog" post type (the normal `/feed/` is empty).
- GitHub may run the schedule a few minutes late at busy times.
- GitHub pauses scheduled workflows in a repo with no activity for 60 days. Every post commits `posted.json`, so this only happens if nothing is published for 60 days. Re-enable in the Actions tab.
- If a post fails (for example an expired token), the run shows red in the Actions tab and GitHub emails you. The article is retried next run.
- Caption and comment text are set by `caption` and `comment` in `config.json`. `{title}` and `{link}` are replaced.
