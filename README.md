# Spotify Tracker and Database

A full-stack Spotify listening tracker with a static web dashboard, local Python tracker, AWS Lambda tracker, API Lambda, and one-command AWS deployment script.

## Included Files

- `src.py` - local Spotify tracker that can poll Spotify and write local CSV files.
- `app.py` - local Flask web server/API for development.
- `lambda_tracker.py` - AWS Lambda tracker that polls Spotify and writes CSV files to S3.
- `lambda_app.py` - AWS Lambda API that reads CSV files from S3 and returns JSON to the frontend.
- `index.html`, `index.css`, `index.js` - static frontend dashboard.
- `template.yaml` - AWS SAM template for Lambda, API Gateway, EventBridge, S3, and CloudFront.
- `deploy_one_command.ps1` - one-step PowerShell deployment script.
- `requirements.txt` - Python dependency list.
- `README_AWS.md` - AWS setup and deployment notes.
- `.env.example` - example environment configuration.

## Not Included

This export intentionally excludes:

- `.env`
- `.spotify_cache`
- generated CSV listening data
- AWS SAM build artifacts
- local Python package/vendor folders
- cache files

Do not commit real Spotify credentials or token cache files to GitHub.

## Basic Deploy

Install and configure the AWS CLI and AWS SAM CLI, copy `.env.example` to `.env`, fill in your values, then run:

```powershell
.\deploy_one_command.ps1 -CsvBucket your-s3-bucket-name
```

See `README_AWS.md` for the fuller setup notes.
