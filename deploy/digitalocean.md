# Deploy the daily sync on DigitalOcean

[Hướng dẫn tiếng Việt](digitalocean.vi.md)

The [App Platform spec](digitalocean.app.yaml) defines one scheduled job that
builds the existing Dockerfile from `master`. GitHub Actions runs the Docker
build and tests. DigitalOcean runs the sync every day at 03:17 Vietnam time.

## 1. Create a Space for logs

1. In DigitalOcean, open **Spaces Object Storage → Create Bucket**. Choose
   **Standard Storage** and **Singapore (SGP1)**. Keep file listing restricted.
   Use the origin URL with CDN disabled.
2. Under **Access Keys**, create a Limited Access key for this bucket with
   **Read/Write/Delete** object access. Copy the access key ID and secret.
3. Save the bucket name and region for the scheduled job.

[Create a Spaces bucket](https://docs.digitalocean.com/products/spaces/getting-started/quickstart/)
· [Manage Spaces access keys](https://docs.digitalocean.com/products/spaces/how-to/manage-access/)

## 2. Deploy with dry-run enabled

1. Push the migration changes to `master` and confirm CI passes.
2. In **App Platform → Create App**, connect GitHub and choose
   `luudatphat/chat-bot`, branch `master`, and the repository root. Choose
   region **Singapore**, resource type **Job**, and trigger **On a schedule**.
   Use the root `Dockerfile` and one instance. Leave **Autodeploy** off
   during setup.
3. Set the run command below. To test sooner, choose a temporary cron time
   that leaves enough time for deployment. The cron recurs daily at that time
   until you switch it to the production schedule.

   ```sh
   python -m deploy.digitalocean_job --dry-run
   ```

4. Add the following environment variables to the job with **Run time** scope.
   Reuse credentials from the existing OpenAI project and Vector Store.

   | Variable | Value | Encrypt |
   |---|---|---|
   | `OPENAI_API_KEY` | OpenAI project key | Yes |
   | `VECTOR_STORE_ID` | Existing `vs_...` ID | Yes |
   | `SPACES_BUCKET` | Name of the log bucket | No |
   | `SPACES_REGION` | `sgp1` if using Singapore | No |
   | `SPACES_ACCESS_KEY_ID` | Spaces access key ID | Yes |
   | `SPACES_SECRET_ACCESS_KEY` | Spaces access key secret | Yes |

5. Deploy. Open **Activity → Jobs** after the test time and verify the
   scheduled invocation succeeded. Open the origin URL below in a private
   browser window and confirm the timestamp, `mode`, `status`, and counts
   match that invocation.

   ```text
   https://<bucket>.<region>.digitaloceanspaces.com/latest-dry-run.log
   ```

[Create an App Platform app](https://docs.digitalocean.com/products/app-platform/how-to/create-apps/)
· [Manage scheduled jobs](https://docs.digitalocean.com/products/app-platform/how-to/manage-jobs/)

## 3. Enable the daily sync and verify the public link

1. In the job settings, set the run command to
   `python -m deploy.digitalocean_job` and apply this schedule.

   ```yaml
   schedule:
     cron: "17 3 * * *"
     time_zone: Asia/Ho_Chi_Minh
   ```

2. After the first scheduled live run, verify its status in **Activity → Jobs**.
   Open the URL below without signing in and confirm it shows `"mode": "sync"`,
   the latest run timestamp, and the counts for that run. Add this URL with
   the real bucket and region to the README.

   ```text
   https://<bucket>.<region>.digitaloceanspaces.com/latest.log
   ```

Each run writes a private summary under `runs/` and updates the public summary
for its mode. Public summaries contain timestamps, status, and counts.
Use **Activity → Jobs** for error details. If the upload fails or the process
stops before publishing, the previous summary can still be at the public URL.
Check the timestamp against the expected run.

## 4. Enable continuous deployment

Require the GitHub CI check for changes merged into `master`, then enable
**Autodeploy** for the job source in DigitalOcean. App Platform rebuilds after
a merge, and the scheduled job uses the active deployment. Keep the DigitalOcean
schedule as the single automatic writer to the Vector Store. To pause production
updates, restore `--dry-run` on the DigitalOcean run command.

[Manage App Platform deployments](https://docs.digitalocean.com/products/app-platform/how-to/manage-deployments/)
