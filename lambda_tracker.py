import csv
import io
import os
import time
from datetime import datetime, timezone

import boto3
import spotipy
from botocore.exceptions import ClientError
from spotipy.oauth2 import SpotifyOAuth

SCOPE = os.environ.get("SPOTIFY_SCOPE", "user-read-playback-state user-read-currently-playing")
CSV_BUCKET = os.environ.get("CSV_BUCKET")
CSV_PREFIX = os.environ.get("CSV_PREFIX", "csvs").strip("/")
TOKEN_CACHE_KEY = os.environ.get("SPOTIFY_CACHE_S3_KEY", "spotify_token_cache.json")
LOCAL_CACHE_PATH = os.environ.get("SPOTIFY_CACHE_PATH", "/tmp/.spotify_token_cache.json")
POLL_INTERVAL_SECONDS = int(os.environ.get("TRACKER_POLL_INTERVAL_SECONDS", "15"))
RUN_SECONDS = int(os.environ.get("TRACKER_RUN_SECONDS", "55"))
SAME_PLAY_TOLERANCE_MS = int(os.environ.get("TRACKER_SAME_PLAY_TOLERANCE_MS", "30000"))
RECENT_DUPLICATE_SCAN_ROWS = int(os.environ.get("TRACKER_RECENT_DUPLICATE_SCAN_ROWS", "50"))

if not CSV_BUCKET:
    raise RuntimeError("CSV_BUCKET environment variable is required")

S3 = boto3.client("s3")

HISTORY_FILE = "spotify_history.csv"
SUMMARY_FILE = "spotify_summary.csv"
DAILY_PREFIX = "spotify_daily_"

FIELDNAMES_SUMMARY = [
    "track_id",
    "track_name",
    "artists",
    "album",
    "album_art",
    "artist_art",
    "duration_ms",
    "first_played",
    "last_played",
    "play_count",
]
FIELDNAMES_HISTORY = [
    "played_at",
    "track_id",
    "track_name",
    "artists",
    "album",
    "album_art",
    "artist_art",
    "duration_ms",
]


def get_s3_key(name):
    return f"{CSV_PREFIX}/{name}" if CSV_PREFIX else name


def download_file_if_exists(key, local_path):
    try:
        S3.download_file(CSV_BUCKET, key, local_path)
        return True
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code")
        if code in ("NoSuchKey", "404"):
            return False
        raise


def upload_file(key, local_path):
    S3.upload_file(local_path, CSV_BUCKET, key)


def read_csv_rows(key):
    try:
        response = S3.get_object(Bucket=CSV_BUCKET, Key=key)
        body = response["Body"].read().decode("utf-8")
        reader = csv.DictReader(io.StringIO(body))
        return [row for row in reader if any(row.values())]
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code")
        if code in ("NoSuchKey", "404"):
            return []
        raise


def write_csv_rows(rows, key, fieldnames):
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=fieldnames)
    writer.writeheader()
    writer.writerows(rows)
    S3.put_object(Bucket=CSV_BUCKET, Key=key, Body=buffer.getvalue().encode("utf-8"))


def get_track_key(track_id, track_name, artists, album):
    if track_id:
        return track_id
    return f"{(track_name or '').strip()}|{(artists or '').strip()}|{(album or '').strip()}"


def load_summary(rows):
    summary = {}
    for row in rows:
        key = get_track_key(
            row.get("track_id"),
            row.get("track_name"),
            row.get("artists"),
            row.get("album"),
        )
        summary[key] = row
    return summary


def iso_from_ms_epoch(ms_epoch):
    return datetime.fromtimestamp(ms_epoch / 1000.0, tz=timezone.utc).isoformat()


def parse_iso_to_ms(iso_value):
    try:
        dt = datetime.fromisoformat(iso_value)
        return int(dt.timestamp() * 1000)
    except Exception:
        return None


def is_same_play(last_key, last_start_ms, track_key, start_ms):
    if last_key != track_key:
        return False
    if last_start_ms is None or start_ms is None:
        return True
    return abs(last_start_ms - start_ms) <= SAME_PLAY_TOLERANCE_MS


def was_recently_recorded(history_rows, track_key, start_ms):
    for row in reversed(history_rows[-RECENT_DUPLICATE_SCAN_ROWS:]):
        row_key = get_track_key(
            row.get("track_id"),
            row.get("track_name"),
            row.get("artists"),
            row.get("album"),
        )
        row_start_ms = parse_iso_to_ms(row.get("played_at"))
        if is_same_play(row_key, row_start_ms, track_key, start_ms):
            return True
    return False


def reset_token_cache():
    if os.path.exists(LOCAL_CACHE_PATH):
        os.remove(LOCAL_CACHE_PATH)


def sync_token_cache_from_s3():
    cache_key = get_s3_key(TOKEN_CACHE_KEY)
    download_file_if_exists(cache_key, LOCAL_CACHE_PATH)


def sync_token_cache_to_s3():
    if os.path.exists(LOCAL_CACHE_PATH):
        upload_file(get_s3_key(TOKEN_CACHE_KEY), LOCAL_CACHE_PATH)


def get_spotify_client():
    client_id = os.environ.get("SPOTIFY_CLIENT_ID")
    client_secret = os.environ.get("SPOTIFY_CLIENT_SECRET")
    redirect_uri = os.environ.get("SPOTIFY_REDIRECT_URI")

    if not (client_id and client_secret and redirect_uri):
        raise RuntimeError(
            "SPOTIFY_CLIENT_ID, SPOTIFY_CLIENT_SECRET, and SPOTIFY_REDIRECT_URI are required"
        )

    sync_token_cache_from_s3()
    if not os.path.exists(LOCAL_CACHE_PATH):
        raise RuntimeError(
            "Spotify token cache is missing in S3. Run local auth once and upload "
            "spotify_token_cache.json to s3://<bucket>/<prefix>/."
        )

    auth_manager = SpotifyOAuth(
        client_id=client_id,
        client_secret=client_secret,
        redirect_uri=redirect_uri,
        scope=SCOPE,
        cache_path=LOCAL_CACHE_PATH,
        open_browser=False,
    )

    token_info = auth_manager.get_cached_token()
    if not token_info:
        raise RuntimeError(
            "Spotify token cache is invalid or empty. Re-auth locally and upload a fresh cache file."
        )

    sp = spotipy.Spotify(
        auth_manager=auth_manager,
        requests_timeout=10,
        retries=1,
        status_retries=1,
        backoff_factor=0.1,
    )
    sync_token_cache_to_s3()
    return sp


def record_current_track(sp):
    currently = sp.current_user_playing_track()
    if not currently or not currently.get("item") or not currently.get("is_playing"):
        return "No active playing track detected"

    item = currently["item"]
    track_id = item.get("id")
    track_name = item.get("name")
    artists = ", ".join(
        a.get("name") for a in item.get("artists", []) if a.get("name")
    )
    album_info = item.get("album", {})
    album = album_info.get("name")
    album_images = album_info.get("images") or []
    album_art = album_images[0].get("url") if album_images else ""
    artist_art = ""
    primary_artist_id = next(
        (a.get("id") for a in item.get("artists", []) if a.get("id")), None
    )
    if primary_artist_id:
        try:
            artist_images = (sp.artist(primary_artist_id).get("images") or [])
            artist_art = artist_images[0].get("url") if artist_images else ""
        except Exception as exc:
            print(f"Could not fetch artist art: {exc}")
    duration_ms = item.get("duration_ms", 0)
    timestamp = currently.get("timestamp")
    progress_ms = currently.get("progress_ms", 0)
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    start_ms = now_ms - progress_ms if progress_ms is not None else None
    track_key = get_track_key(track_id, track_name, artists, album)
    unique_play = (track_key, start_ms)

    history_rows = read_csv_rows(get_s3_key(HISTORY_FILE))
    summary_rows = read_csv_rows(get_s3_key(SUMMARY_FILE))
    daily_key = get_s3_key(
        f"{DAILY_PREFIX}{datetime.now(timezone.utc).date().strftime('%Y-%m-%d')}.csv"
    )
    daily_rows = read_csv_rows(daily_key)

    # figure out last play, if any
    last_play_unique = None
    if history_rows:
        last_row = history_rows[-1]
        last_key = get_track_key(
            last_row.get("track_id"),
            last_row.get("track_name"),
            last_row.get("artists"),
            last_row.get("album"),
        )
        last_start_ms = parse_iso_to_ms(last_row.get("played_at"))
        last_play_unique = (last_key, last_start_ms)

    # only check for "same play" if we actually have a previous play
    if last_play_unique is not None:
        if is_same_play(
            last_play_unique[0],
            last_play_unique[1],
            unique_play[0],
            unique_play[1],
        ):
            return "Track already recorded for current play instance"

    if was_recently_recorded(history_rows, track_key, start_ms):
        return "Track already recorded for current play instance"

    played_at_iso = (
        iso_from_ms_epoch(start_ms)
        if start_ms
        else datetime.now(timezone.utc).isoformat()
    )
    history_rows.append(
        {
            "played_at": played_at_iso,
            "track_id": track_id,
            "track_name": track_name,
            "artists": artists,
            "album": album,
            "album_art": album_art,
            "artist_art": artist_art,
            "duration_ms": duration_ms,
        }
    )

    summary = load_summary(summary_rows)
    if track_key in summary:
        summary[track_key]["play_count"] = str(
            int(summary[track_key].get("play_count", "0")) + 1
        )
        summary[track_key]["last_played"] = played_at_iso
        summary[track_key]["album_art"] = (
            summary[track_key].get("album_art") or album_art
        )
        summary[track_key]["artist_art"] = (
            summary[track_key].get("artist_art") or artist_art
        )
    else:
        summary[track_key] = {
            "track_id": track_id,
            "track_name": track_name,
            "artists": artists,
            "album": album,
            "album_art": album_art,
            "artist_art": artist_art,
            "duration_ms": str(duration_ms),
            "first_played": played_at_iso,
            "last_played": played_at_iso,
            "play_count": "1",
        }

    daily_summary = load_summary(daily_rows)
    if track_key in daily_summary:
        daily_summary[track_key]["play_count"] = str(
            int(daily_summary[track_key].get("play_count", "0")) + 1
        )
        daily_summary[track_key]["last_played"] = played_at_iso
        daily_summary[track_key]["album_art"] = (
            daily_summary[track_key].get("album_art") or album_art
        )
        daily_summary[track_key]["artist_art"] = (
            daily_summary[track_key].get("artist_art") or artist_art
        )
    else:
        daily_summary[track_key] = {
            "track_id": track_id,
            "track_name": track_name,
            "artists": artists,
            "album": album,
            "album_art": album_art,
            "artist_art": artist_art,
            "duration_ms": str(duration_ms),
            "first_played": played_at_iso,
            "last_played": played_at_iso,
            "play_count": "1",
        }

    print("Writing CSVs to S3…")
    write_csv_rows(history_rows, get_s3_key(HISTORY_FILE), FIELDNAMES_HISTORY)
    write_csv_rows(list(summary.values()), get_s3_key(SUMMARY_FILE), FIELDNAMES_SUMMARY)
    write_csv_rows(
        list(daily_summary.values()), daily_key, FIELDNAMES_SUMMARY
    )

    sync_token_cache_to_s3()

    print(f"Logged track: {track_name} ({track_id}) at {played_at_iso}")
    return f"Logged track {track_name} ({track_id})"


def handler(event, context):
    try:
        sp = get_spotify_client()
    except Exception as exc:
        print(f"Tracker error: {exc}")
        return {"statusCode": 500, "body": str(exc)}

    started = time.monotonic()
    deadline = started + RUN_SECONDS
    results = []

    while True:
        try:
            result = record_current_track(sp)
            results.append(result)
            print(result)
        except Exception as exc:
            print(f"Tracker poll error: {exc}")
            results.append(f"error: {exc}")

        remaining_by_run_time = deadline - time.monotonic()
        remaining_by_lambda = None
        if context and hasattr(context, "get_remaining_time_in_millis"):
            remaining_by_lambda = (context.get_remaining_time_in_millis() / 1000.0) - 5

        remaining = remaining_by_run_time
        if remaining_by_lambda is not None:
            remaining = min(remaining, remaining_by_lambda)

        if remaining <= POLL_INTERVAL_SECONDS:
            break
        time.sleep(POLL_INTERVAL_SECONDS)

    return {"statusCode": 200, "body": "\n".join(results[-10:])}


if __name__ == "__main__":
    print(handler({}, None))
