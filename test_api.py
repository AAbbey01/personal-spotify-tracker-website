import os
from dotenv import load_dotenv
import spotipy
from spotipy.oauth2 import SpotifyOAuth

load_dotenv()

client_id = os.getenv('SPOTIFY_CLIENT_ID') or os.getenv('SPOTIPY_CLIENT_ID')
client_secret = os.getenv('SPOTIFY_CLIENT_SECRET') or os.getenv('SPOTIPY_CLIENT_SECRET')
redirect_uri = os.getenv('SPOTIFY_REDIRECT_URI') or os.getenv('SPOTIPY_REDIRECT_URI')
scope = 'user-read-playback-state user-read-currently-playing user-top-read'

print(f"Testing Spotify API with scope: {scope}")
print(f"Client ID: {client_id[:10]}...")

auth_manager = SpotifyOAuth(
    client_id=client_id,
    client_secret=client_secret,
    redirect_uri=redirect_uri,
    scope=scope,
    cache_path='.spotify_cache'
)
sp = spotipy.Spotify(auth_manager=auth_manager)

try:
    print("\nAttempting to fetch top tracks (long_term)...")
    top_tracks = sp.current_user_top_tracks(limit=5, time_range='long_term')
    print(f'✓ Success! Got {len(top_tracks["items"])} tracks')
    print("\nTop tracks:")
    for i, track in enumerate(top_tracks['items'], 1):
        print(f'  {i}. {track["name"]} - {", ".join([a["name"] for a in track["artists"]])}')
except Exception as e:
    print(f'✗ Error: {type(e).__name__}: {e}')
    import traceback
    traceback.print_exc()
