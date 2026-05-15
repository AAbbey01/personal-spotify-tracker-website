import os
import time
import csv
import sys
from datetime import datetime, timezone
import spotipy
from spotipy.oauth2 import SpotifyOAuth
from dotenv import load_dotenv

load_dotenv()
#pqrswxyznef

# src.py
# Polls Spotify "currently playing" and logs plays to CSV.
# Requires: pip install spotipy
# Set environment variables: SPOTIFY_CLIENT_ID, SPOTIFY_CLIENT_SECRET, SPOTIFY_REDIRECT_URI
# Scope required: user-read-playback-state user-read-currently-playing

POLL_INTERVAL = int(os.environ.get("SPOTIFY_POLL_INTERVAL", "10"))  # seconds
SUMMARY_CSV = os.environ.get("SPOTIFY_SUMMARY_CSV", "spotify_summary.csv")
HISTORY_CSV = os.environ.get("SPOTIFY_HISTORY_CSV", "spotify_history.csv")
SCOPE = "user-read-playback-state user-read-currently-playing user-top-read"
CACHE_PATH = os.environ.get("SPOTIFY_CACHE_PATH", ".spotify_cache")
DAILY_CSV_PREFIX = os.environ.get("SPOTIFY_DAILY_PREFIX", "spotify_daily_")

def get_daily_csv_path():
    today = datetime.now().strftime("%Y-%m-%d")
    return f"{DAILY_CSV_PREFIX}{today}.csv"

DAILY_CSV = os.environ.get("SPOTIFY_DAILY_CSV", get_daily_csv_path())

def iso_from_ms_epoch(ms_epoch):
    return datetime.fromtimestamp(ms_epoch / 1000.0, tz=timezone.utc).isoformat()

def ensure_csv(path, fieldnames):
    if not os.path.exists(path):
        with open(path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()


def get_track_key(track_id, track_name, artists, album):
    if track_id:
        return track_id
    return f"{(track_name or '').strip()}|{(artists or '').strip()}|{(album or '').strip()}"


def load_summary(path):
    if not os.path.exists(path):
        return {}
    with open(path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        return {row["track_id"]: row for row in reader}

def save_summary(path, records):
    fieldnames = ["track_id", "track_name", "artists", "album", "duration_ms", "first_played", "last_played", "play_count"]
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for rec in records.values():
            writer.writerow(rec)

def append_history(path, record):
    fieldnames = ["played_at", "track_id", "track_name", "artists", "album", "duration_ms"]
    ensure_csv(path, fieldnames)
    with open(path, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writerow(record)

def save_daily_summary(path, records):
    # overwrite the daily file with only today's records (not the full global summary)
    fieldnames = ["track_id", "track_name", "artists", "album", "duration_ms", "first_played", "last_played", "play_count"]
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for rec in records.values():
            writer.writerow(rec)

def wait_or_break_if_skipped(sp, current_unique, remaining_ms, check_interval=10.0):
    """Wait up to remaining_ms milliseconds, but poll Spotify every check_interval seconds.
    If the currently playing track changes (unique != current_unique), return the new unique
    immediately so the caller can continue without waiting the full duration.

    Returns the last observed unique (either the same current_unique if nothing changed,
    or the new unique tuple (track_id, start_ms) if changed).
    """
    if remaining_ms <= 0:
        return current_unique
    end_time = time.time() + (remaining_ms / 1000.0)
    check_interval = max(0.5, float(check_interval))
    while time.time() < end_time:
        to_sleep = min(check_interval, end_time - time.time())
        if to_sleep > 0:
            time.sleep(to_sleep)
        try:
            cur = sp.current_user_playing_track()
        except Exception as e:
            print("Spotify API error during wait:", str(e))
            continue

        if cur and cur.get("item"):
            timestamp = cur.get("timestamp")
            progress_ms = cur.get("progress_ms", 0)
            start_ms = (timestamp - progress_ms) if (timestamp is not None) else None
            cur_unique = (cur["item"].get("id"), start_ms)
            if cur_unique != current_unique:
                return cur_unique
        else:
            return (None, None)

    return current_unique

def get_spotify_client():
    load_dotenv()
    client_id = os.getenv('SPOTIFY_CLIENT_ID') or os.getenv('SPOTIPY_CLIENT_ID')
    client_secret = os.getenv('SPOTIFY_CLIENT_SECRET') or os.getenv('SPOTIPY_CLIENT_SECRET')
    redirect_uri = os.getenv('SPOTIFY_REDIRECT_URI') or os.getenv('SPOTIPY_REDIRECT_URI')
    if not (client_id and client_secret and redirect_uri):
        print("Please set SPOTIFY_CLIENT_ID, SPOTIFY_CLIENT_SECRET, and SPOTIFY_REDIRECT_URI environment variables.")
        sys.exit(1)
    auth_manager = SpotifyOAuth(
        client_id=client_id,
        client_secret=client_secret,
        redirect_uri=redirect_uri,
        scope=SCOPE,
        cache_path=CACHE_PATH
    )
    return spotipy.Spotify(auth_manager=auth_manager)

def main():
    sp = get_spotify_client()
    # Prepare CSVs
    ensure_csv(HISTORY_CSV, ["played_at", "track_id", "track_name", "artists", "album", "duration_ms"])
    ensure_csv(SUMMARY_CSV, ["track_id", "track_name", "artists", "album", "duration_ms", "first_played", "last_played", "play_count"])
    ensure_csv(DAILY_CSV, ["track_id", "track_name", "artists", "album", "duration_ms", "first_played", "last_played", "play_count"]) # Get daily CSV path

    # load global summary and today's daily summary separately
    summary = load_summary(SUMMARY_CSV)
    daily_summary = load_summary(DAILY_CSV)

    last_play_unique = None
    last_played_at = None
    try:
        # try to get last played track id and start time from history, if available
        if os.path.exists(HISTORY_CSV):
            rows = list(csv.DictReader(open(HISTORY_CSV, encoding='utf-8')))
            if rows:
                last_track_id = rows[-1].get("track_id")
                last_track_name = rows[-1].get("track_name", "")
                last_artists = rows[-1].get("artists", "")
                last_album = rows[-1].get("album", "")
                last_played_at = rows[-1].get("played_at")
                try:
                    last_played_dt = datetime.fromisoformat(last_played_at)
                    last_play_start_ms = int(last_played_dt.timestamp() * 1000)
                except Exception:
                    last_play_start_ms = None
                last_track_key = get_track_key(last_track_id, last_track_name, last_artists, last_album)
                last_play_unique = (last_track_key, last_play_start_ms)
    except Exception:
        last_play_unique = None

    print("Starting Spotify tracker. Poll interval:", POLL_INTERVAL, "s")
    try:
        while True:
            try:
                currently = sp.current_user_playing_track()
            except Exception as e:
                print("Spotify API error:", str(e))
                time.sleep(POLL_INTERVAL)
                continue

            if currently and currently.get("item"):
                is_playing = currently.get("is_playing", False)
                item = currently["item"]
                track_id = item.get("id")
                track_name = item.get("name")
                artists = ", ".join(a.get("name") for a in item.get("artists", []) if a.get("name"))
                album = item.get("album", {}).get("name")
                duration_ms = item.get("duration_ms", 0)

                timestamp = currently.get("timestamp")
                progress_ms = currently.get("progress_ms", 0)
                start_ms = (timestamp - progress_ms) if (timestamp is not None) else None
                track_key = get_track_key(track_id, track_name, artists, album)
                unique_play = (track_key, start_ms)

                if is_playing and last_play_unique == unique_play:
                    # This is the same playing instance; do not log again.
                    pass
                elif is_playing and unique_play[0] != last_play_unique[0]:
                    
                    played_at_iso = iso_from_ms_epoch(start_ms) if start_ms else datetime.now(timezone.utc).isoformat()
                    append_history(HISTORY_CSV, {
                        "played_at": played_at_iso,
                        "track_id": track_id,
                        "track_name": track_name,
                        "artists": artists,
                        "album": album,
                        "duration_ms": duration_ms
                    })

                    # update global summary
                    rec = summary.get(track_key)
                    if rec:
                        rec["play_count"] = str(int(rec.get("play_count", "0")) + 1)
                        rec["last_played"] = played_at_iso
                    else:
                        summary[track_key] = {
                            "track_id": track_id,
                            "track_name": track_name,
                            "artists": artists,
                            "album": album,
                            "duration_ms": str(duration_ms),
                            "first_played": played_at_iso,
                            "last_played": played_at_iso,
                            "play_count": "1"
                        }

                    # update only today's daily summary (so it contains counts for today's plays only)
                    drec = daily_summary.get(track_key)
                    if drec:
                        drec["play_count"] = str(int(drec.get("play_count", "0")) + 1)
                        drec["last_played"] = played_at_iso
                    else:
                        daily_summary[track_key] = {
                            "track_id": track_id,
                            "track_name": track_name,
                            "artists": artists,
                            "album": album,
                            "duration_ms": str(duration_ms),
                            "first_played": played_at_iso,
                            "last_played": played_at_iso,
                            "play_count": "1"
                        }

                    # persist both files: global summary and today's summary
                    save_summary(SUMMARY_CSV, summary)
                    save_daily_summary(DAILY_CSV, daily_summary)

                    last_play_unique = unique_play
                    last_played_at = datetime.now(timezone.utc).isoformat()
                    print(f"Logged: {track_name} — {artists} [{played_at_iso}] (count={summary[track_id]['play_count']})")
            else:
                time.sleep(POLL_INTERVAL)
                # if(datetime.now(timezone.utc).isoformat()-last_played_at) > POLL_INTERVAL*10:
                #     sys.exit(0)
            time.sleep(POLL_INTERVAL)
    except KeyboardInterrupt:
        print("Stopping tracker.")

if __name__ == "__main__":
    main()