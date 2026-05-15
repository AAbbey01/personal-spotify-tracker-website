import csv
import io
import json
import os
from datetime import datetime, timedelta, timezone

import boto3
import spotipy
from botocore.exceptions import ClientError
from spotipy.oauth2 import SpotifyClientCredentials

# ---------- Config ----------

CSV_BUCKET = os.environ.get("CSV_BUCKET")
CSV_PREFIX = os.environ.get("CSV_PREFIX", "csvs").strip("/")

if not CSV_BUCKET:
    raise RuntimeError("CSV_BUCKET environment variable is required")

S3 = boto3.client("s3")

SPOTIFY_CLIENT_ID = os.environ.get("SPOTIFY_CLIENT_ID")
SPOTIFY_CLIENT_SECRET = os.environ.get("SPOTIFY_CLIENT_SECRET")
SPOTIFY_SEARCH_CLIENT = None
ART_CACHE = {}

ALLOWED_PERIODS = ["daily", "weekly", "monthly", "yearly", "ytd"]


# ---------- Helpers ----------

def get_s3_key(name: str) -> str:
    return f"{CSV_PREFIX}/{name}" if CSV_PREFIX else name


def strip_bom(s):
    return s.lstrip("\ufeff") if isinstance(s, str) else s


def read_csv_from_s3(key: str):
    try:
        response = S3.get_object(Bucket=CSV_BUCKET, Key=key)
        body = response["Body"].read().decode("utf-8")
        body = strip_bom(body)
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code")
        if code in ("NoSuchKey", "404"):
            return []
        raise

    reader = csv.DictReader(io.StringIO(body))
    rows = []
    for row in reader:
        clean_row = {strip_bom(k): strip_bom(v) for k, v in row.items()}
        if any(clean_row.values()):
            rows.append(clean_row)
    return rows


def presign_url(key, expires=600):
    return S3.generate_presigned_url(
        ClientMethod="get_object",
        Params={"Bucket": CSV_BUCKET, "Key": key},
        ExpiresIn=expires,
    )


def get_period_dates(period: str):
    today = datetime.now(timezone.utc).date()
    dates = []

    if period == "daily":
        dates = [today]

    elif period == "weekly":
        dates = [today - timedelta(days=i) for i in range(7)]

    elif period == "monthly":
        dates = [today - timedelta(days=i) for i in range(30)]

    elif period == "yearly":
        # Past 365 days (rolling window)
        dates = [today - timedelta(days=i) for i in range(365)]

    elif period == "ytd":
        # January 1st → today (calendar year)
        start = datetime(today.year, 1, 1).date()
        while start <= today:
            dates.append(start)
            start += timedelta(days=1)

    return dates


def get_csv_key_for_date(date):
    return get_s3_key(f"spotify_daily_{date.strftime('%Y-%m-%d')}.csv")


def get_spotify_search_client():
    global SPOTIFY_SEARCH_CLIENT
    if SPOTIFY_SEARCH_CLIENT:
        return SPOTIFY_SEARCH_CLIENT
    if not (SPOTIFY_CLIENT_ID and SPOTIFY_CLIENT_SECRET):
        return None
    auth_manager = SpotifyClientCredentials(
        client_id=SPOTIFY_CLIENT_ID,
        client_secret=SPOTIFY_CLIENT_SECRET,
    )
    SPOTIFY_SEARCH_CLIENT = spotipy.Spotify(
        auth_manager=auth_manager,
        requests_timeout=5,
        retries=1,
    )
    return SPOTIFY_SEARCH_CLIENT


def first_image(item):
    images = (item or {}).get("images") or []
    return images[0].get("url") if images else None


def spotify_search_image(search_type, query):
    if not query:
        return None
    cache_key = f"{search_type}:{query}".lower()
    if cache_key in ART_CACHE:
        return ART_CACHE[cache_key]
    sp = get_spotify_search_client()
    if not sp:
        return None
    image = None
    try:
        results = sp.search(q=query, type=search_type, limit=1)
        items = results.get(f"{search_type}s", {}).get("items", [])
        if items:
            if search_type == "track":
                album_images = items[0].get("album", {}).get("images") or []
                image = album_images[0].get("url") if album_images else None
            else:
                image = first_image(items[0])
    except Exception as exc:
        print(f"Could not fetch {search_type} art for {query}: {exc}")
    ART_CACHE[cache_key] = image
    return image


# ---------- History + stats from history.csv ----------

def filter_history_by_period(period: str):
    """Return history rows filtered to the given period using played_at date."""
    if period not in ALLOWED_PERIODS:
        raise ValueError(f"Unsupported period: {period}")

    target_dates = set(get_period_dates(period))
    rows = read_csv_from_s3(get_s3_key("spotify_history.csv"))
    filtered = []

    for r in rows:
        played_at = r.get("played_at")
        if not played_at:
            continue
        try:
            d = datetime.fromisoformat(played_at.replace("Z", "+00:00")).date()
        except Exception:
            continue
        if d in target_dates:
            filtered.append(r)

    return filtered


def get_stats_from_history(period: str):
    """
    Build top songs / albums / artists from spotify_history.csv
    using simple play counts (option A: each row = 1 play).
    """
    rows = filter_history_by_period(period)

    song_counts = {}
    album_counts = {}
    artist_counts = {}

    for r in rows:
        track_name = (r.get("track_name") or "").strip()
        artists_text = (r.get("artists") or "").strip()
        album_name = (r.get("album") or "").strip()
        album_art = r.get("album_art") or ""
        artist_art = r.get("artist_art") or ""

        # SONGS
        song_key = f"{track_name}|{artists_text}"
        if song_key not in song_counts:
            song_counts[song_key] = {
                "name": track_name,
                "artists": artists_text,
                "count": 0,
                "image": album_art,
            }
        song_counts[song_key]["count"] += 1
        if not song_counts[song_key]["image"] and album_art:
            song_counts[song_key]["image"] = album_art

        # ALBUMS
        if album_name:
            if album_name not in album_counts:
                album_counts[album_name] = {
                    "name": album_name,
                    "count": 0,
                    "image": album_art,
                }
            album_counts[album_name]["count"] += 1
            if not album_counts[album_name]["image"] and album_art:
                album_counts[album_name]["image"] = album_art

        # ARTISTS (split on comma, primary first)
        if artists_text:
            for idx, artist in enumerate(artists_text.split(",")):
                artist = artist.strip()
                if not artist:
                    continue
                if artist not in artist_counts:
                    artist_counts[artist] = {
                        "name": artist,
                        "count": 0,
                        "image": artist_art if idx == 0 else "",
                    }
                artist_counts[artist]["count"] += 1
                if not artist_counts[artist]["image"] and artist_art and idx == 0:
                    artist_counts[artist]["image"] = artist_art

    # Build sorted lists (top 5)
    songs = sorted(
        song_counts.values(), key=lambda x: x["count"], reverse=True
    )[:5]

    albums = sorted(
        album_counts.values(), key=lambda x: x["count"], reverse=True
    )[:5]

    artists = sorted(
        artist_counts.values(), key=lambda x: x["count"], reverse=True
    )[:5]

    return {
        "songs": [
            {
                "name": s["name"],
                "count": s["count"],
                "image": s["image"],
            }
            for s in songs
        ],
        "albums": [
            {
                "name": a["name"],
                "count": a["count"],
                "image": a["image"],
            }
            for a in albums
        ],
        "artists": [
            {
                "name": ar["name"],
                "count": ar["count"],
                "image": ar["image"],
            }
            for ar in artists
        ],
    }


def get_history_data(limit=150, enrich_art=False):
    rows = read_csv_from_s3(get_s3_key("spotify_history.csv"))
    rows.sort(key=lambda r: r.get("played_at", ""), reverse=True)
    rows = rows[:limit]

    if enrich_art:
        for row in rows:
            if not row.get("album_art"):
                row["album_art"] = spotify_search_image(
                    "track",
                    f"track:{row.get('track_name', '')} artist:{row.get('artists', '')}",
                ) or ""

    return rows

FORCE_REST=1

def get_current_song():
    rows = get_history_data(1, enrich_art=False)
    if not rows:
        return {"track_name": "", "artists": "", "album_art": None}
    latest = rows[0]
    return {
        "track_name": latest.get("track_name", ""),
        "artists": latest.get("artists", ""),
        "album_art": latest.get("album_art", None),
        "played_at": latest.get("played_at", ""),
    }


# ---------- Streaks ----------

def get_primary_artist(artists_text: str) -> str:
    if not artists_text:
        return ""
    return artists_text.split(",")[0].strip()


def compute_artist_streaks(rows):
    # rows should be oldest → newest
    streaks = []
    current_artist = None
    current_count = 0

    for row in rows:
        artists_text = row.get("artists", "")
        primary = get_primary_artist(artists_text)
        if not primary:
            continue

        if primary == current_artist:
            current_count += 1
        else:
            if current_artist is not None:
                streaks.append({"artist": current_artist, "count": current_count})
            current_artist = primary
            current_count = 1

    if current_artist is not None and current_count > 0:
        streaks.append({"artist": current_artist, "count": current_count})

    if not streaks:
        return {
            "current_streak": None,
            "longest_streak": None,
            "all_streaks": [],
        }

    current_streak = streaks[-1]
    longest_streak = max(streaks, key=lambda s: s["count"])

    return {
        "current_streak": current_streak,
        "longest_streak": longest_streak,
        "all_streaks": streaks,
    }


def get_global_streaks():
    rows = read_csv_from_s3(get_s3_key("spotify_history.csv"))
    rows.sort(key=lambda r: r.get("played_at", ""))  # oldest → newest
    return compute_artist_streaks(rows)


def get_period_streaks(period):
    dates = set(get_period_dates(period))
    if not dates:
        return {
            "current_streak": None,
            "longest_streak": None,
            "all_streaks": [],
        }

    rows = read_csv_from_s3(get_s3_key("spotify_history.csv"))
    filtered = []
    for r in rows:
        played_at = r.get("played_at")
        if not played_at:
            continue
        try:
            d = datetime.fromisoformat(played_at.replace("Z", "+00:00")).date()
        except Exception:
            continue
        if d in dates:
            filtered.append(r)

    filtered.sort(key=lambda r: r.get("played_at", ""))  # oldest → newest
    return compute_artist_streaks(filtered)


# ---------- Hours map ----------

def get_hours_map(period=None):
    """
    Returns a dict: { 'YYYY-MM-DD': hours_listened_float }
    If period is provided, restrict to that period's dates.
    """
    allowed_dates = None
    if period in ALLOWED_PERIODS:
        allowed_dates = set(get_period_dates(period))

    rows = read_csv_from_s3(get_s3_key("spotify_history.csv"))
    hours = {}

    for r in rows:
        played_at = r.get("played_at")
        duration_ms = r.get("duration_ms") or "0"
        if not played_at:
            continue
        try:
            d = datetime.fromisoformat(played_at.replace("Z", "+00:00")).date()
        except Exception:
            continue

        if allowed_dates is not None and d not in allowed_dates:
            continue

        try:
            dur_ms = int(duration_ms)
        except ValueError:
            dur_ms = 0

        key = d.strftime("%Y-%m-%d")
        hours[key] = hours.get(key, 0.0) + (dur_ms / 3600000.0)

    return hours


# ---------- HTTP helpers ----------

def build_response(body, status=200):
    return {
        "statusCode": status,
        "headers": {
            "Content-Type": "application/json; charset=utf-8",
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Headers": "*",
        },
        "body": json.dumps(body, ensure_ascii=False),
    }


def get_path(event):
    path = event.get("rawPath") or event.get("path") or "/"
    prefix = "/spotify_tracker"
    if path == prefix:
        return "/"
    if path.startswith(prefix + "/"):
        return path[len(prefix):]
    return path


# ---------- Lambda handler ----------

def handler(event, context):
    method = event.get("httpMethod", "GET").upper()
    path = get_path(event)
    query = event.get("queryStringParameters") or {}

    if method == "OPTIONS":
        return build_response({"status": "ok"})

    if path == "/":
        return build_response(
            {
                "message": "Spotify tracker Lambda API",
                "endpoints": [
                    "/api/history",
                    "/api/stats/{period}",
                    "/api/streaks",
                    "/api/hours",
                    "/current_song",
                    "/download/history",
                    "/download/day/{date}",
                ],
            }
        )

    if path == "/api/history":
        limit = min(int((query or {}).get("limit") or 150), 2500)
        rows = get_history_data(limit)

        rows.sort(key=lambda r: r.get("played_at", ""), reverse=True)

        return build_response({"history": rows})


    if path.startswith("/api/stats"):
        period = path.split("/")[-1]
        if period not in ALLOWED_PERIODS:
            return build_response({"error": "Unsupported period"}, status=400)
        stats = get_stats_from_history(period)
        streaks = get_period_streaks(period)
        hours = get_hours_map(period)
        return build_response(
            {
                "period": period,
                **stats,
                "streaks": streaks,
                "hours": hours,
            }
        )

    if path == "/api/streaks":
        return build_response(get_global_streaks())

    if path == "/api/hours":
        period = (query or {}).get("period")
        if period and period not in ALLOWED_PERIODS:
            return build_response({"error": "Unsupported period"}, status=400)
        return build_response({"period": period or "all", "hours": get_hours_map(period)})

    if path == "/current_song":
        return build_response(get_current_song())

    if path == "/download/history":
        key = get_s3_key("spotify_history.csv")
        return build_response({"download_url": presign_url(key)})

    if path.startswith("/download/day/"):
        date_part = path.split("/download/day/")[-1]
        try:
            datetime.strptime(date_part, "%Y-%m-%d")
        except ValueError:
            return build_response(
                {"error": "Invalid date format. Use YYYY-MM-DD."}, status=400
            )
        key = get_csv_key_for_date(datetime.strptime(date_part, "%Y-%m-%d").date())
        return build_response({"download_url": presign_url(key)})

    return build_response({"error": "Route not found"}, status=404)
