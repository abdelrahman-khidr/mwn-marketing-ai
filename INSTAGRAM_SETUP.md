# Publishing clips to Instagram

The **Publish** button on each clip card posts the clip to Instagram as a Reel, with the clip's post text as the caption. It uses Instagram's official API, which needs a one-time setup (about 10 minutes). Meta renames menus on its site from time to time, so labels below may differ slightly.

## What you need

- An Instagram **Business** or **Creator** account. Personal accounts can't publish through the API.
  To switch: Instagram app → **Settings** → **Account type and tools** → **Switch to professional account**. It's free and can be switched back.
- A free **Meta developer** account: <https://developers.facebook.com> (log in with Facebook).

## 1. Create a Meta app

1. On developers.facebook.com, open **My Apps** → **Create app**.
2. Choose the use case for **Instagram** (for example "Manage messaging & content on Instagram"), then finish creating the app.

## 2. Get an access token for your Instagram account

1. In the app's dashboard, open **Instagram** → **API setup with Instagram login**.
2. Under **Generate access tokens**, click **Add account** and log in to the Instagram account you want to post to.
   - If asked, add the account as an **Instagram tester** (App roles → Roles), then accept the invite in Instagram: **Settings** → **Website permissions** / **Apps and websites** → **Tester invites**.
3. Make sure the token includes these permissions:
   - `instagram_business_basic`
   - `instagram_business_content_publish`
4. Click **Generate token** and copy it. It's a long-lived token and lasts **60 days**.

Keep this token private: anyone with it can post to your account.

## 3. Give the token to the app

Save it as a Windows user environment variable named `INSTAGRAM_ACCESS_TOKEN`, the same way as `OPENAI_API_KEY`:

1. Press **Start**, type **environment variables**, open **Edit environment variables for your account**.
2. Under **User variables**, click **New…**
   - Variable name: `INSTAGRAM_ACCESS_TOKEN`
   - Variable value: the token
3. Click **OK**, then **restart the app**.

Optional variables:

- `INSTAGRAM_USER_ID`: your Instagram account ID. Not needed; the app looks it up from the token.
- `INSTAGRAM_GRAPH_VERSION`: the API version (default `v23.0`). Change it only if Meta retires that version.

## Publishing

1. Open a project in the **Clip / Transcription Studio**.
2. Check the clip's post text. If it has none yet, press **Post text** to have ChatGPT write it, or **Edit post** to write it yourself. Instagram allows up to 2,200 characters and 30 hashtags.
3. Click **Publish** on the clip card and confirm. The app uploads the video, waits while Instagram processes it, and publishes it. This usually takes under a minute or two.
4. When it's done, the app shows the Reel's link and saves it in the project.

Published Reels are public immediately. To remove one, delete it in the Instagram app.

## Troubleshooting

- **"not set up yet"**: `INSTAGRAM_ACCESS_TOKEN` is missing. Add it, then restart the app.
- **"rejected the access token"**: the token expired (after 60 days) or was revoked. Generate a new one in step 2 and replace the variable's value.
- **"missing the permission to publish"**: the token lacks `instagram_business_content_publish`, or the account is not Business/Creator.
- **"publishing limit"**: Instagram limits how many posts an account can publish through the API per 24 hours. Try again later.
- **"could not process the video"**: Instagram rejected the file. Re-render the clip and try again.
