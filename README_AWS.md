# AWS Lambda + S3 Deployment for Spotify Tracker

## What this project now includes

- `lambda_app.py` — AWS Lambda handler for the API that reads CSV files from S3
- `lambda_tracker.py` — scheduled AWS Lambda handler that polls Spotify, writes CSVs to S3, and keeps track data up to date
- `template.yaml` — AWS SAM deployment template with API Gateway and scheduled EventBridge trigger
- `requirements.txt` — includes `boto3` for S3 access
- `.env.example` — environment variable examples for local testing

## Architecture

- CSV files live in S3 under the prefix `csvs/`
- The web API is served by `lambda_app.py`
- The tracker runs every minute in `lambda_tracker.py`
- Download endpoints return pre-signed S3 URLs for full history or specific day CSVs

## AWS setup

### 1. Install prerequisites

- AWS CLI: https://aws.amazon.com/cli/
- AWS SAM CLI: https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/serverless-sam-cli-install.html
- Python 3.14
- An AWS account and credentials configured locally (`aws configure`)

### 2. Create or choose an S3 bucket

Create a bucket that will store CSVs and the Spotify token cache.

```bash
aws s3 mb s3://my-spotify-csv-bucket
```

### 3. Prepare Spotify credentials

Set up a Spotify Developer app and configure:

- `SPOTIFY_CLIENT_ID`
- `SPOTIFY_CLIENT_SECRET`
- `SPOTIFY_REDIRECT_URI`

You will need these values for the tracker Lambda.

### 4. Deploy with SAM

From the repo root:

```bash
sam build
sam deploy --guided
```

Provide these parameters when prompted:

- `CsvBucketName` → your bucket name
- `SpotifyClientId`
- `SpotifyClientSecret`
- `SpotifyRedirectUri`

Accept defaults for stack name and region, or customize them.

**One-command option (PowerShell)**

From the repo root, run:

```powershell
./deploy_one_command.ps1
```

This command builds and deploys SAM, syncs `.spotify_cache` to S3 token cache, and uploads `index.html`, `index.css`, `index.js`, and `app-config.json` to the deployed web bucket.

### 5. Generate the Spotify token cache

The Lambda tracker expects a Spotify token cache in S3. You can generate it locally using the existing script and then upload it.

1. Set local env vars in `.env` or shell:

```bash
export SPOTIFY_CLIENT_ID=...
export SPOTIFY_CLIENT_SECRET=...
export SPOTIFY_REDIRECT_URI=...
export CSV_BUCKET=my-spotify-csv-bucket
export CSV_PREFIX=csvs
```

2. Run the tracker locally once and complete Spotify auth if prompted.

3. Upload the resulting token cache file to S3 if needed:

```bash
aws s3 cp /tmp/.spotify_token_cache.json s3://my-spotify-csv-bucket/csvs/spotify_token_cache.json
```

### 6. Confirm deployment

After deployment, SAM outputs the API URL.

Use the API endpoints:

- `GET /api/history`
- `GET /api/stats/daily`
- `GET /api/stats/weekly`
- `GET /api/stats/monthly`
- `GET /api/stats/yearly`
- `GET /api/stats/ytd`
- `GET /current_song`
- `GET /download/history`
- `GET /download/day/2026-05-06`

### 7. Host the UI

Host `index.html` as a static website in S3 or behind CloudFront.

1. Upload `index.html`, `index.css`, `index.js`, `app-config.example.json`, and any static assets to your S3 website bucket.
2. Copy `app-config.example.json` to `app-config.json` and edit the `apiBaseUrl` value in the same bucket with:

```json
{
  "apiBaseUrl": "https://<your-api-id>.execute-api.<region>.amazonaws.com/Prod"
}
```

3. The page will read `app-config.json` at startup and route API calls to the deployed Lambda API.
4. Use the `/download/*` endpoints to provide CSV downloads from the API.

> If `app-config.json` is missing, the UI falls back to the page origin and will only work when the UI and API share the same origin.

## Future improvements

- Add an authentication layer to the API
- Add a UI route or an S3-hosted static website
- Use DynamoDB or Aurora for larger history storage
- Add a separate CloudFront distribution for the UI
