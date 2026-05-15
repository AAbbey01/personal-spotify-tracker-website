from flask import Flask, jsonify, send_from_directory
import os
import csv
import subprocess
from datetime import datetime, timezone, timedelta
import spotipy
from spotipy.oauth2 import SpotifyOAuth
from dotenv import load_dotenv
import json
from pathlib import Path

load_dotenv()

app = Flask(__name__)

# Cache for stats with TTL
STATS_CACHE = {}
CACHE_TTL = 600  # 10 minutes
CACHE_FILE = 'stats_cache.json'
HISTORY_ART_CACHE = {}
HISTORY_ART_CACHE_FILE = 'history_art_cache.json'

def load_cache():
    global STATS_CACHE
    if Path(CACHE_FILE).exists():
        try:
            with open(CACHE_FILE, 'r') as f:
                STATS_CACHE = json.load(f)
        except:
            STATS_CACHE = {}
    else:
        STATS_CACHE = {}

def save_cache():
    try:
        with open(CACHE_FILE, 'w') as f:
            json.dump(STATS_CACHE, f)
    except:
        pass


def load_history_art_cache():
    global HISTORY_ART_CACHE
    if Path(HISTORY_ART_CACHE_FILE).exists():
        try:
            with open(HISTORY_ART_CACHE_FILE, 'r', encoding='utf-8') as f:
                HISTORY_ART_CACHE = json.load(f)
        except:
            HISTORY_ART_CACHE = {}
    else:
        HISTORY_ART_CACHE = {}


def save_history_art_cache():
    try:
        with open(HISTORY_ART_CACHE_FILE, 'w', encoding='utf-8') as f:
            json.dump(HISTORY_ART_CACHE, f)
    except:
        pass

load_cache()
load_history_art_cache()

SCOPE = "user-read-playback-state user-read-currently-playing user-top-read"
CACHE_PATH = os.environ.get("SPOTIFY_CACHE_PATH", ".spotify_cache")
DAILY_CSV_PREFIX = os.environ.get("SPOTIFY_DAILY_PREFIX", "spotify_daily_")
CURRENT_SONG_TTL = 15  # seconds
CURRENT_SONG_CACHE = {
    'timestamp': datetime.min,
    'data': {'track_name': '', 'artists': '', 'album_art': None}
}

def get_spotify_client():
    client_id = os.getenv('SPOTIFY_CLIENT_ID') or os.getenv('SPOTIPY_CLIENT_ID')
    client_secret = os.getenv('SPOTIFY_CLIENT_SECRET') or os.getenv('SPOTIPY_CLIENT_SECRET')
    redirect_uri = os.getenv('SPOTIFY_REDIRECT_URI') or os.getenv('SPOTIPY_REDIRECT_URI')
    if not (client_id and client_secret and redirect_uri):
        return None
    auth_manager = SpotifyOAuth(
        client_id=client_id,
        client_secret=client_secret,
        redirect_uri=redirect_uri,
        scope=SCOPE,
        cache_path=CACHE_PATH
    )
    return spotipy.Spotify(auth_manager=auth_manager)

def get_daily_csv_path(date=None):
    """Get the CSV file path for a specific date (default: today)"""
    if date is None:
        date = datetime.now()
    return f"{DAILY_CSV_PREFIX}{date.strftime('%Y-%m-%d')}.csv"

def load_csv_tracks(file_path):
    """Load tracks from a CSV file and aggregate by track_id"""
    tracks = {}
    if not os.path.exists(file_path):
        return tracks
    
    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            for row in reader:
                track_id = row['track_id']
                if track_id not in tracks:
                    tracks[track_id] = {
                        'track_name': row['track_name'],
                        'artists': row['artists'],
                        'album': row['album'],
                        'play_count': int(row['play_count']),
                        'duration_ms': row['duration_ms']
                    }
                else:
                    # Sum play counts if track appears multiple times
                    tracks[track_id]['play_count'] += int(row['play_count'])
    except Exception as e:
        print(f"Error loading CSV {file_path}: {e}")
    
    return tracks

def get_period_csv_files(period):
    """Get list of CSV files for the specified period"""
    today = datetime.now()
    csv_files = []
    
    if period == 'daily':
        # Just today's file
        csv_files = [get_daily_csv_path(today)]
    elif period == 'weekly':
        # Last 7 days
        for i in range(7):
            date = today - timedelta(days=i)
            csv_files.append(get_daily_csv_path(date))
    elif period == 'monthly':
        # Last 30 days
        for i in range(30):
            date = today - timedelta(days=i)
            csv_files.append(get_daily_csv_path(date))
    elif period == 'yearly':
        # Last 365 days
        for i in range(365):
            date = today - timedelta(days=i)
            csv_files.append(get_daily_csv_path(date))
    elif period == 'ytd':
        # From January 1 to today
        year_start = datetime(today.year, 1, 1)
        current = year_start
        while current <= today:
            csv_files.append(get_daily_csv_path(current))
            current += timedelta(days=1)
    
    return csv_files

def get_stats_from_csv(period):
    """Load stats from CSV files instead of using API"""
    csv_files = get_period_csv_files(period)
    all_tracks = {}
    
    # Load and aggregate tracks from all relevant CSV files
    for csv_file in csv_files:
        tracks = load_csv_tracks(csv_file)
        for track_id, track_info in tracks.items():
            if track_id not in all_tracks:
                all_tracks[track_id] = track_info
            else:
                # Sum play counts
                all_tracks[track_id]['play_count'] += track_info['play_count']
    
    # Sort by play count and get top 5
    sorted_tracks = sorted(all_tracks.items(), key=lambda x: x[1]['play_count'], reverse=True)[:5]
    
    songs_with_img = []
    album_counts = {}
    artist_counts = {}
    
    # Default and local placeholder image URLs
    default_album_img = "https://i.scdn.co/image/ab67616d0000b273c5649add07ed3720be9d5526"
    default_artist_img = "https://i.scdn.co/image/ab6761610000e5eb5a00969a4698c313c84c6e7b"
    local_placeholder = "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 200 200'%3E%3Crect fill='%23888' width='200' height='200'/%3E%3Ctext x='50%25' y='50%25' font-size='24' fill='%23fff' text-anchor='middle' dominant-baseline='middle'%3ELocal%3C/text%3E%3C/svg%3E"
    
    # Get Spotify client for fetching images
    sp = get_spotify_client()
    
    for idx, (track_id, track_info) in enumerate(sorted_tracks):
        song_name = track_info['track_name']
        play_count = track_info['play_count']
        album_name = track_info['album']
        artists = track_info['artists']
        
        # Try to fetch album image from Spotify API
        img = default_album_img
        found_on_spotify = False
        
        if sp:
            try:
                results = sp.search(q=f'track:{song_name} artist:{artists}', type='track', limit=1)
                if results['tracks']['items']:
                    track_data = results['tracks']['items'][0]
                    if track_data.get('album', {}).get('images'):
                        img = track_data['album']['images'][0]['url']
                        found_on_spotify = True
            except Exception as e:
                print(f"Error fetching image for {song_name}: {e}")
        
        # Use local placeholder if not found on Spotify
        if not found_on_spotify:
            img = local_placeholder
            display_name = "Local"
        else:
            display_name = song_name
        
        songs_with_img.append((display_name, play_count, img))
        
        # Count albums
        album_counts[album_name] = album_counts.get(album_name, 0) + play_count
        
        # Count artists
        for artist in artists.split(', '):
            artist_name = artist.strip()
            artist_counts[artist_name] = artist_counts.get(artist_name, 0) + play_count
    
    # Get top albums and artists from counts
    top_albums_list = sorted(album_counts.items(), key=lambda x: x[1], reverse=True)[:5]
    top_artists_list = sorted(artist_counts.items(), key=lambda x: x[1], reverse=True)[:5]
    
    # Create albums with images
    albums_with_img = []
    for album_name, count in top_albums_list:
        album_img = default_album_img
        found_on_spotify = False
        
        if sp:
            try:
                results = sp.search(q=f'album:{album_name}', type='album', limit=1)
                if results['albums']['items']:
                    album_data = results['albums']['items'][0]
                    if album_data.get('images'):
                        album_img = album_data['images'][0]['url']
                        found_on_spotify = True
            except Exception as e:
                print(f"Error fetching image for album {album_name}: {e}")
        
        # Use local placeholder if not found on Spotify
        if not found_on_spotify:
            album_img = local_placeholder
            display_album_name = "Local"
        else:
            display_album_name = album_name
        
        albums_with_img.append((display_album_name, count, album_img))
    
    # Create artists with images
    artists_with_img = []
    for artist_name, count in top_artists_list:
        artist_img = default_artist_img
        found_on_spotify = False
        
        if sp:
            try:
                results = sp.search(q=f'artist:{artist_name}', type='artist', limit=1)
                if results['artists']['items']:
                    artist_data = results['artists']['items'][0]
                    if artist_data.get('images'):
                        artist_img = artist_data['images'][0]['url']
                        found_on_spotify = True
            except Exception as e:
                print(f"Error fetching image for artist {artist_name}: {e}")
        
        # Use local placeholder if not found on Spotify
        if not found_on_spotify:
            artist_img = local_placeholder
            display_artist_name = "Local"
        else:
            display_artist_name = artist_name
        
        artists_with_img.append((display_artist_name, count, artist_img))
    
    result = {
        'songs': songs_with_img,
        'albums': albums_with_img,
        'artists': artists_with_img
    }
    
    print(f"Successfully compiled stats from CSV: {len(songs_with_img)} songs, {len(albums_with_img)} albums, {len(artists_with_img)} artists")
    return result

def get_history_rows(limit=24):
    rows = []
    if not Path('spotify_history.csv').exists():
        return rows
    try:
        with open('spotify_history.csv', 'r', encoding='utf-8', newline='') as f:
            reader = csv.DictReader(f)
            for row in reader:
                rows.append(row)
    except Exception as e:
        print(f"Error reading spotify_history.csv: {e}")
        return []
    return rows[-limit:]


def get_history_album_art_key(track_name, artists, album):
    return f"{(track_name or '').strip().lower()}|{(artists or '').strip().lower()}|{(album or '').strip().lower()}"


def get_history_album_art(track_name, artists, album):
    key = get_history_album_art_key(track_name, artists, album)
    if key in HISTORY_ART_CACHE:
        return HISTORY_ART_CACHE[key]

    sp = get_spotify_client()
    if not sp:
        HISTORY_ART_CACHE[key] = None
        save_history_art_cache()
        return None

    query_terms = []
    if track_name:
        query_terms.append(f'track:"{track_name}"')
    if artists:
        primary_artist = artists.split(',')[0].strip()
        query_terms.append(f'artist:"{primary_artist}"')
    if album:
        query_terms.append(f'album:"{album}"')

    query = ' '.join(query_terms).strip()
    if not query:
        HISTORY_ART_CACHE[key] = None
        save_history_art_cache()
        return None

    album_art_url = None
    try:
        results = sp.search(q=query, type='track', limit=1)
        items = results.get('tracks', {}).get('items', [])
        if items:
            album_images = items[0].get('album', {}).get('images')
            if album_images:
                album_art_url = album_images[0].get('url')

        if not album_art_url:
            fallback_query = f'{track_name} {artists}'
            results = sp.search(q=fallback_query, type='track', limit=1)
            items = results.get('tracks', {}).get('items', [])
            if items:
                album_images = items[0].get('album', {}).get('images')
                if album_images:
                    album_art_url = album_images[0].get('url')
    except Exception as e:
        print(f"Error fetching album art for {track_name}: {e}")

    HISTORY_ART_CACHE[key] = album_art_url
    save_history_art_cache()
    return album_art_url


def get_history_data(limit=24):
    rows = get_history_rows(limit)
    output = []
    placeholder = "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 200 200'%3E%3Crect fill='%23888' width='200' height='200'/%3E%3Ctext x='50%25' y='50%25' font-size='24' fill='%23fff' text-anchor='middle' dominant-baseline='middle'%3ELocal%3C/text%3E%3C/svg%3E"

    for row in rows:
        track_name = row.get('track_name') or row.get('name') or ''
        artists = row.get('artists') or row.get('artist') or ''
        album = row.get('album') or ''
        album_art = row.get('album_art') or ''
        if not album_art:
            art = get_history_album_art(track_name, artists, album)
            album_art = art if art else placeholder
        output.append({
            'track_name': track_name,
            'artists': artists,
            'album': album,
            'played_at': row.get('played_at', ''),
            'track_id': row.get('track_id', ''),
            'album_art': album_art
        })
    return output


def get_stats(period):
    global STATS_CACHE
    # Check cache first
    # if period in STATS_CACHE:
    #     cached_time, cached_data = STATS_CACHE[period]
    #     if (datetime.now() - cached_time).total_seconds() < CACHE_TTL:
    #         return cached_data
    
    # Use CSV for daily, weekly, and ytd
    if period in ['daily', 'weekly', 'ytd']:
        try:
            print(f"Fetching {period} stats from CSV files")
            result = get_stats_from_csv(period)
            # Cache the result
            STATS_CACHE[period] = (datetime.now(), result)
            save_cache()
            return result
        except Exception as e:
            print(f"Error fetching {period} stats from CSV: {type(e).__name__}: {e}")
            import traceback
            traceback.print_exc()
            return {'songs': [], 'albums': [], 'artists': []}
    
    # Use CSV for all supported periods so app.py only reads files produced by src.py.
    csv_files = get_period_csv_files(period)
    all_tracks = {}

    for csv_file in csv_files:
        tracks = load_csv_tracks(csv_file)
        for track_id, track_info in tracks.items():
            if track_id not in all_tracks:
                all_tracks[track_id] = track_info.copy()
            else:
                all_tracks[track_id]['play_count'] += track_info['play_count']

    sorted_tracks = sorted(all_tracks.items(), key=lambda x: x[1]['play_count'], reverse=True)[:5]

    songs_with_img = []
    album_counts = {}
    artist_counts = {}

    default_album_img = "https://i.scdn.co/image/ab67616d0000b273c5649add07ed3720be9d5526"
    default_artist_img = "https://i.scdn.co/image/ab6761610000e5eb5a00969a4698c313c84c6e7b"
    local_placeholder = "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 200 200'%3E%3Crect fill='%23888' width='200' height='200'/%3E%3Ctext x='50%25' y='50%25' font-size='24' fill='%23fff' text-anchor='middle' dominant-baseline='middle'%3ELocal%3C/text%3E%3C/svg%3E"

    for idx, (track_id, track_info) in enumerate(sorted_tracks):
        song_name = track_info['track_name']
        artists = track_info['artists']
        album_name = track_info['album']
        play_count = track_info['play_count']
        img = local_placeholder

        songs_with_img.append((song_name, play_count, img))
        album_counts[album_name] = album_counts.get(album_name, 0) + play_count
        for artist in artists.split(', '):
            artist_name = artist.strip()
            artist_counts[artist_name] = artist_counts.get(artist_name, 0) + play_count

    top_albums_list = sorted(album_counts.items(), key=lambda x: x[1], reverse=True)[:5]
    top_artists_list = sorted(artist_counts.items(), key=lambda x: x[1], reverse=True)[:5]

    albums_with_img = [(album_name, count, default_album_img) for album_name, count in top_albums_list]
    artists_with_img = [(artist_name, count, default_artist_img) for artist_name, count in top_artists_list]

    result = {
        'songs': songs_with_img,
        'albums': albums_with_img,
        'artists': artists_with_img
    }

    STATS_CACHE[period] = (datetime.now(), result)
    save_cache()
    return result

@app.route('/')
@app.route('/spotify_tracker')
@app.route('/spotify_tracker/')
def index():
    return send_from_directory('.', 'index.html')


@app.route('/spotify_tracker/app-config.json')
def prefixed_app_config():
    return send_from_directory('.', 'app-config.json')

@app.route('/spotify_summary.csv')
def summary_csv():
    return send_from_directory('.', 'spotify_summary.csv')

@app.route('/spotify_history.csv')
def history_csv():
    return send_from_directory('.', 'spotify_history.csv')

@app.route('/api/history')
@app.route('/spotify_tracker/api/history')
def api_history():
    history = get_history_data(150)
    return jsonify({'history': history})

@app.route('/api/stats/<period>')
@app.route('/spotify_tracker/api/stats/<period>')
def api_stats(period):
    if period not in ['daily', 'weekly', 'monthly', 'yearly', 'ytd']:
        return jsonify({"error": "Invalid period"}), 404
    stats = get_stats(period)
    return jsonify({
        'period': period,
        'songs': [{'name': s[0], 'count': s[1], 'image': s[2]} for s in stats['songs']],
        'albums': [{'name': a[0], 'count': a[1], 'image': a[2]} for a in stats['albums']],
        'artists': [{'name': ar[0], 'count': ar[1], 'image': ar[2]} for ar in stats['artists']]
    })

@app.route('/current_song')
@app.route('/spotify_tracker/current_song')
def current_song():
    global CURRENT_SONG_CACHE

    if (datetime.now() - CURRENT_SONG_CACHE['timestamp']).total_seconds() < CURRENT_SONG_TTL:
        return jsonify(CURRENT_SONG_CACHE['data'])

    sp = get_spotify_client()
    if not sp:
        return jsonify({"error": "Spotify not configured"}), 500
    try:
        currently = sp.current_user_playing_track()
        if currently and currently.get("item"):
            item = currently["item"]
            track_name = item.get("name")
            artists = ", ".join(a.get("name") for a in item.get("artists", []) if a.get("name"))
            album_art = item.get("album", {}).get("images", [{}])[0].get("url") if item.get("album", {}).get("images") else None
            track_url = item.get("external_urls", {}).get("spotify")
            data = {
                "track_name": track_name,
                "artists": artists,
                "album_art": album_art,
                "song_url": track_url
            }
        else:
            data = {"track_name": "", "artists": "", "album_art": None}

        CURRENT_SONG_CACHE['data'] = data
        CURRENT_SONG_CACHE['timestamp'] = datetime.now()
        return jsonify(data)
    except Exception as e:
        if CURRENT_SONG_CACHE['data']:
            return jsonify(CURRENT_SONG_CACHE['data'])
        return jsonify({"error": str(e)}), 500

if __name__ == '__main__':
    # Prefer running src.py separately and let app.py read CSV updates.
    if os.environ.get('START_SPOTIFY_TRACKER', 'false').lower() in ('1', 'true', 'yes'):
        if os.environ.get('WERKZEUG_RUN_MAIN') == 'true' or os.environ.get('FLASK_RUN_MAIN') == 'true':
            subprocess.Popen(['python', 'src.py'])
    app.run(debug=True, use_reloader=True)
