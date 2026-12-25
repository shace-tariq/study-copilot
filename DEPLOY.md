# Deploying

The app is one process: Streamlit with the API running inside it. It needs an AI key and, for data that survives a
restart, a Postgres URL.

## Which host

| Host | Cost | Fits? |
|---|---|---|
| **Streamlit Community Cloud** | Free | Yes. Sleeps after 12 hours without visitors |
| **Hugging Face Docker Space** | Needs a paid plan (PRO) | Yes, 16 GB RAM. [Creating a Docker or Gradio Space needs a paid plan](https://huggingface.co/docs/hub/en/spaces-overview); only static Spaces are free for everyone |
| Any container host | Varies | Yes, with 2 GB of RAM or more |

Checked in December 2026. Free tiers change, so look before you rely on one.

In testing, the container used about 850 MB of memory after a full tour of the app. Community Cloud lists
[a 2.7 GB maximum](https://docs.streamlit.io/deploy/streamlit-community-cloud/manage-your-app).

## 1. Database (free)

Both hosts wipe the disk on restart, so accounts and decks need an outside database.

1. Create a project at [supabase.com](https://supabase.com).
2. Click **Connect** and copy the **Session pooler** connection string (port 5432). The direct one may not work
   from hosts without IPv6, and the transaction pooler (port 6543) doesn't suit this app's driver.
3. Put your database password in it. That is your `DATABASE_URL`. Tables are created on first start.

The search index is rebuilt from the database when it is missing. Original PDFs are not stored there, so after a
restart a citation shows the page's text instead of its picture.

For a pure demo you can skip this step: guests still work, but accounts disappear on restart.

## 2. AI key

Pick one. The caps below limit what a public demo can spend.

- Free: a Gemini key from [Google AI Studio](https://aistudio.google.com/apikey). Google may use free-tier content
  to improve its products.
- Claude: a key from the [Claude Console](https://platform.claude.com). Set a monthly spend limit there too.

## 3a. Streamlit Community Cloud

1. Push this repo to GitHub.
2. At [share.streamlit.io](https://share.streamlit.io), choose **Create app** and pick the repo. The main file is
   `ui/app.py`. Under **Advanced settings**, choose Python 3.11.
3. Paste your secrets there:
   ```toml
   LLM_PROVIDER = "gemini"
   GEMINI_API_KEY = "..."
   DATABASE_URL = "postgresql://..."
   GUEST_DAILY_CALLS = "10"
   SITE_DAILY_CALLS = "200"
   ```
   Secrets are read once, at start-up. After changing them, choose **Reboot app** from the app's menu.
4. Deploy. The first start takes several minutes while it installs PyTorch and downloads two models.

## 3b. Hugging Face Docker Space (PRO)

1. Create a Space with the **Docker** SDK on the free CPU hardware.
2. Under **Settings > Variables and secrets**, add the same five values. The key and `DATABASE_URL` go under
   *Secrets*.
3. Add this at the very top of the Space's `README.md`:
   ```yaml
   ---
   title: AI study assistant
   sdk: docker
   app_port: 7860
   ---
   ```
4. Push this repo to the Space. The models are baked into the image.

## 4. Check it

1. Open the link in a private window and click **Try it with a sample course**.
2. Ask "What is an epoch?" and open the cited page. It should be page 4.
3. Create an account, add a card, restart the app from the host's dashboard, and log in again. The card should
   still be there.

## Urdu tags (optional)

Project 4's API is live. Add this line to the app's secrets:

```toml
CLASSIFIER_URL = "https://urdu-classifier-api.onrender.com"
```

It runs on a free host that sleeps when idle and can take a minute or two to wake up. The app pings it at login, so
it is usually ready by the first upload. If it isn't, the upload still works and the note stays untagged.
