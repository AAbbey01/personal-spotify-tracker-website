/* --------------------------------------------------
   GLOBAL CONFIG
-------------------------------------------------- */

let currentSong = { track_name: '', artists: '', album_art: '', song_url: '' };
let currentSongTimer = null;
let historyTimer = null;
let historyItems = [];
let historyKeys = new Set();
let currentPeriod = null;
let API_BASE_URL = window.location.origin;

/* --------------------------------------------------
   CONFIG LOADING
-------------------------------------------------- */

async function loadAppConfig() {
    try {
        const response = await fetch(new URL('app-config.json', window.location.href));
        if (!response.ok) return;
        const config = await response.json();
        if (config.apiBaseUrl) {
            API_BASE_URL = config.apiBaseUrl.replace(/\/$/, '');
        }
    } catch (err) {
        console.warn('Could not load app-config.json; using same origin for API calls.', err);
    }
}

function apiUrl(path) {
    if (!path.startsWith('/')) path = '/' + path;
    return `${API_BASE_URL}${path}`;
}

/* --------------------------------------------------
   HEADER OFFSET (NO MORE CLIPPING)
-------------------------------------------------- */

function adjustMainOffset() {
    const header = document.querySelector('header');
    const main = document.querySelector('main');
    if (!header || !main) return;

    const headerHeight = header.getBoundingClientRect().height;
    main.style.marginTop = headerHeight + 20 + 'px';
}

window.addEventListener('resize', adjustMainOffset);
document.addEventListener('DOMContentLoaded', adjustMainOffset);

/* --------------------------------------------------
   CURRENT SONG DISPLAY
-------------------------------------------------- */

function normalizeSong(song) {
    return {
        track_name: (song.track_name || '').trim(),
        artists: (song.artists || '').trim(),
        album_art: song.album_art || '',
        song_url: song.song_url || ''
    };
}

function isSameSong(a, b) {
    return (
        a.track_name === b.track_name &&
        a.artists === b.artists &&
        a.album_art === b.album_art
    );
}

function createPlaceholderImage(trackName, artists) {
    const text = (trackName || 'S').trim().charAt(0).toUpperCase();
    const svg = `<svg xmlns='http://www.w3.org/2000/svg' width='220' height='220'>
        <rect width='220' height='220' rx='26' ry='26' fill='%23222222'/>
        <text x='50%' y='56%' dominant-baseline='middle' text-anchor='middle'
              font-family='Arial, sans-serif' font-size='96' fill='%23ffffff'>${text}</text>
        <text x='50%' y='80%' dominant-baseline='middle' text-anchor='middle'
              font-family='Arial, sans-serif' font-size='20' fill='%23b3b3b3'>
              ${artists ? artists.split(',')[0] : ''}
        </text>
    </svg>`;
    return `data:image/svg+xml,${encodeURIComponent(svg)}`;
}

async function updateSongDisplay(song) {
    const pill = document.getElementById('currentSongPill');
    const artElement = document.getElementById('currentSongArt');
    const titleElement = document.getElementById('currentSongTitle');
    const artistElement = document.getElementById('currentSongArtist');

    const normalized = normalizeSong(song);

    if (isSameSong(normalized, currentSong)) return;

    if (normalized.track_name) {
        pill.classList.add('show');
        artElement.src = normalized.album_art || createPlaceholderImage(normalized.track_name, normalized.artists);
        titleElement.textContent = normalized.track_name;
        artistElement.textContent = normalized.artists;

        if (normalized.song_url) {
            pill.href = normalized.song_url;
            pill.classList.remove('disabled');
        } else {
            pill.removeAttribute('href');
            pill.classList.add('disabled');
        }
    } else {
        pill.classList.remove('show');
    }

    currentSong = normalized;
    adjustMainOffset();
}

function fetchCurrentSong() {
    fetch(apiUrl('/current_song'))
        .then(r => r.json())
        .then(updateSongDisplay)
        .catch(() => updateSongDisplay({ track_name: '', artists: '', album_art: '' }));
}

/* --------------------------------------------------
   HISTORY RENDERING + FIXED MERGE LOGIC
-------------------------------------------------- */

function historyKey(row) {
    return `${row.played_at}|${row.track_name}|${row.artists}`;
}

function normalizeHistorySong(row) {
    return {
        track_name: row.track_name || 'Unknown',
        artists: row.artists || 'Unknown',
        album: row.album || 'Unknown album',
        album_art: row.album_art || '',
        playedAt: row.played_at || ''
    };
}

function formatHistoryDate(playedAt) {
    const d = new Date(playedAt);
    return d.toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' });
}

function formatHistoryTime(playedAt) {
    const d = new Date(playedAt);
    return d.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' });
}

function createHistoryFlag(dateString) {
    const flag = document.createElement('div');
    flag.className = 'history-flag';
    flag.textContent = dateString;
    return flag;
}

function createHistoryCard(song) {
    const card = document.createElement('div');
    card.className = 'history-card';

    const img = song.album_art || createPlaceholderImage(song.track_name, song.artists);

    card.innerHTML = `
        <img src="${img}" alt="${song.track_name}">
        <div class="history-details">
            <div class="history-title">${song.track_name}</div>
            <div class="history-subtitle">${song.artists}</div>
            <div class="history-album">${song.album}</div>
            <div class="history-meta">${formatHistoryTime(song.playedAt)}</div>
        </div>
    `;

    return card;
}

function renderHistory(rows) {
    const stack = document.getElementById('historyStack');
    stack.innerHTML = '';
    historyKeys = new Set();

    // Always sort newest → oldest
    rows.sort((a, b) => new Date(b.played_at) - new Date(a.played_at));

    let lastDate = '';

    rows.forEach(row => {
        historyKeys.add(historyKey(row));

        const date = new Date(row.played_at).toDateString();
        if (date !== lastDate) {
            stack.appendChild(createHistoryFlag(formatHistoryDate(row.played_at)));
            lastDate = date;
        }

        stack.appendChild(createHistoryCard(normalizeHistorySong(row)));
    });
}

function mergeHistory(rows) {
    const newRows = rows.filter(r => !historyKeys.has(historyKey(r)));
    if (!newRows.length) return;

    // Prepend new rows
    historyItems = [...newRows, ...historyItems];

    // Always sort newest → oldest
    historyItems.sort((a, b) => new Date(b.played_at) - new Date(a.played_at));

    renderHistory(historyItems);
}

/* --------------------------------------------------
   HISTORY FETCHING
-------------------------------------------------- */

function loadHistory() {
    fetch(apiUrl('/api/history?limit=2000'))
        .then(r => r.json())
        .then(data => {
            historyItems = data.history;
            renderHistory(historyItems);
        });
}

function refreshHistory() {
    if (currentPeriod !== null) return;

    fetch(apiUrl('/api/history?limit=200'))
        .then(r => r.json())
        .then(data => mergeHistory(data.history));
}

/* --------------------------------------------------
   WRAPPED STATS
-------------------------------------------------- */

function loadStats(period) {
    currentPeriod = period;

    document.querySelectorAll('.period-btn').forEach(btn => btn.classList.remove('active'));
    event.target.classList.add('active');

    document.getElementById('historySection').style.display = 'none';
    document.getElementById('headerSection').classList.add('show');

    fetch(apiUrl(`/api/stats/${period}`))
        .then(r => r.json())
        .then(data => {
            const statsContainer = document.getElementById('statsContainer');
            statsContainer.innerHTML = '';

            document.getElementById('periodTitle').textContent =
                `Your ${period.charAt(0).toUpperCase() + period.slice(1)} Wrapped`;

            function makeBubble(title, items) {
                const bubble = document.createElement('div');
                bubble.className = 'stats-bubble';
                bubble.innerHTML = `<h2>${title}</h2>` + items;
                statsContainer.appendChild(bubble);
            }

            makeBubble("Top Songs",
                data.songs.map((s, i) => `
                    <div class="item">
                        <div class="rank-badge">#${i+1}</div>
                        <img src="${s.image}" class="item-img">
                        <div class="item-info">
                            <div class="item-name">${s.name}</div>
                            <div class="item-count">${s.count} plays</div>
                        </div>
                    </div>
                `).join('')
            );

            makeBubble("Top Albums",
                data.albums.map((a, i) => `
                    <div class="item">
                        <div class="rank-badge">#${i+1}</div>
                        <img src="${a.image}" class="item-img">
                        <div class="item-info">
                            <div class="item-name">${a.name}</div>
                            <div class="item-count">${a.count} plays</div>
                        </div>
                    </div>
                `).join('')
            );

            makeBubble("Top Artists",
                data.artists.map((a, i) => `
                    <div class="item">
                        <div class="rank-badge">#${i+1}</div>
                        <img src="${a.image}" class="item-img">
                        <div class="item-info">
                            <div class="item-name">${a.name}</div>
                            <div class="item-count">${a.count} plays</div>
                        </div>
                    </div>
                `).join('')
            );

            if (data.streaks?.longest_streak) {
                makeBubble("Streaks", `
                    <div class="item">
                        <div class="item-name">Current streak</div>
                        <div class="item-count">${data.streaks.current_streak.count} songs of ${data.streaks.current_streak.artist}</div>
                    </div>
                    <div class="item">
                        <div class="item-name">Longest streak</div>
                        <div class="item-count">${data.streaks.longest_streak.count} songs of ${data.streaks.longest_streak.artist}</div>
                    </div>
                `);
            }

            if (data.hours) {
                makeBubble("Hours Listened",
                    Object.entries(data.hours)
                        .sort(([a], [b]) => a.localeCompare(b))
                        .map(([date, hours]) => `
                            <div class="item">
                                <div class="item-name">${date}</div>
                                <div class="item-count">${hours.toFixed(2)} hrs</div>
                            </div>
                        `).join('')
                );
            }
        });
}

/* --------------------------------------------------
   HOME
-------------------------------------------------- */

function goHome() {
    currentPeriod = null;

    document.querySelectorAll('.period-btn').forEach(btn => btn.classList.remove('active'));
    document.getElementById('home-btn').classList.add('active');

    document.getElementById('historySection').style.display = 'block';
    document.getElementById('headerSection').classList.remove('show');
    document.getElementById('statsContainer').innerHTML = '';

    adjustMainOffset();
}

/* --------------------------------------------------
   DOWNLOAD WRAPPED
-------------------------------------------------- */

function downloadStats() {
    if (!currentPeriod) return;

    const element = document.getElementById('statsContainer');
    html2canvas(element, {
        backgroundColor: '#1e1e1e',
        scale: 2
    }).then(canvas => {
        const link = document.createElement('a');
        link.href = canvas.toDataURL('image/png');
        link.download = `spotify-wrapped-${currentPeriod}.png`;
        link.click();
    });
}

/* --------------------------------------------------
   CALENDAR MODAL
-------------------------------------------------- */

let calendarMonth = new Date();

function openCalendar() {
    document.getElementById('calendarModal').classList.add('show');
    loadCalendar();
}

function closeCalendar() {
    document.getElementById('calendarModal').classList.remove('show');
}

function prevMonth() {
    calendarMonth.setMonth(calendarMonth.getMonth() - 1);
    loadCalendar();
}

function nextMonth() {
    calendarMonth.setMonth(calendarMonth.getMonth() + 1);
    loadCalendar();
}

async function loadCalendar() {
    const year = calendarMonth.getFullYear();
    const month = calendarMonth.getMonth();

    const monthStart = new Date(year, month, 1);
    const monthEnd = new Date(year, month + 1, 0);

    document.getElementById('calendarMonthLabel').textContent =
        monthStart.toLocaleString('default', { month: 'long', year: 'numeric' });

    const response = await fetch(apiUrl('/api/hours'));
    const data = await response.json();
    const hours = data.hours || {};

    const grid = document.getElementById('calendarGrid');
    grid.innerHTML = '';

    const firstDay = monthStart.getDay();
    for (let i = 0; i < firstDay; i++) {
        grid.appendChild(document.createElement('div'));
    }

    for (let day = 1; day <= monthEnd.getDate(); day++) {
        const dateKey = `${year}-${String(month + 1).padStart(2, '0')}-${String(day).padStart(2, '0')}`;
        const h = hours[dateKey] || 0;

        const cell = document.createElement('div');
        cell.className = 'calendar-day';
        cell.dataset.hours = h;
        cell.style.setProperty('--intensity', Math.min(h / 4, 1));

        cell.innerHTML = `
            <span>${day}</span>
            <div class="calendar-day-label-hours">${h > 0 ? h.toFixed(1) : ''}</div>
        `;

        grid.appendChild(cell);
    }
}

/* --------------------------------------------------
   INITIAL LOAD
-------------------------------------------------- */

loadAppConfig().then(() => {
    fetchCurrentSong();
    startSongPolling();
    loadHistory();
    startHistoryPolling();
    adjustMainOffset();
});

/* --------------------------------------------------
   POLLING
-------------------------------------------------- */

function startSongPolling() {
    if (!currentSongTimer)
        currentSongTimer = setInterval(fetchCurrentSong, 5000);
}

function startHistoryPolling() {
    if (!historyTimer)
        historyTimer = setInterval(refreshHistory, 10000);
}
