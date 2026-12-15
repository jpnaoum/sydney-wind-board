// Weather app calendar fire check.
// Gives the app the places in your Google Calendar around today, so it can warn you when one is close
// to a fire. It runs inside your own Google account, so your events never go to GitHub.
// Setup: paste this into a new project at script.google.com, then Deploy > New deployment > Web app,
// "Execute as: Me", "Who has access: Anyone", and paste the web app link into the app.
// Anyone with that link can see the titles and places of these events, so keep it to yourself.
function doGet() {
  const now = new Date();
  const from = new Date(now.getTime() - 24 * 3600e3), to = new Date(now.getTime() + 48 * 3600e3);
  const cache = CacheService.getScriptCache(), geo = Maps.newGeocoder().setRegion('au');
  const events = [];
  CalendarApp.getDefaultCalendar().getEvents(from, to).forEach(ev => {
    const place = (ev.getLocation() || '').trim();
    if (!place) return;
    const key = 'g' + Utilities.base64EncodeWebSafe(Utilities.computeDigest(Utilities.DigestAlgorithm.MD5, place));
    let ll = cache.get(key);
    if (!ll) {
      const r = geo.geocode(place);
      ll = r.status === 'OK' && r.results.length ? JSON.stringify(r.results[0].geometry.location) : 'null';
      cache.put(key, ll, 6 * 3600);
    }
    const p = JSON.parse(ll);
    if (!p) return;
    events.push({ title: ev.getTitle(), place: place, start: ev.getStartTime().toISOString(), end: ev.getEndTime().toISOString(),
      allDay: ev.isAllDayEvent(), lat: p.lat, lon: p.lng });
  });
  return ContentService.createTextOutput(JSON.stringify({ at: now.toISOString(), events: events }))
    .setMimeType(ContentService.MimeType.JSON);
}
