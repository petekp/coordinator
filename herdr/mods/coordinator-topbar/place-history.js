// The places the user was in, in order, like a browser's history. A place is { tab, pane }.
// `openPanes` is every pane open now, each with its `tab` and `pane`.
// No Herdr imports, so Node can test it.

const MOST_PLACES = 100;
const SHORTEST_STAY_MS = 1000;

const isPaneOpen = (place, openPanes) => openPanes.some((p) => p.pane === place.pane);
const isOpen = (place, openPanes) => openPanes.some((p) => p.pane === place.pane || p.tab === place.tab);

// A place whose pane has closed stands for its whole tab.
function isSame(a, b, openPanes) {
  if (a.pane === b.pane) return true;
  const areBothPanesOpen = isPaneOpen(a, openPanes) && isPaneOpen(b, openPanes);
  return !areBothPanesOpen && a.tab === b.tab;
}

export class PlaceHistory {
  places = [];
  index = -1;
  // The place on screen. It joins `places` when the user leaves it, if they stayed long enough.
  here = null;
  arrivedAt = 0;

  show(place, openPanes, now) {
    if (this.here?.pane === place.pane) return;
    this.record(openPanes, now);
    this.here = place;
    this.arrivedAt = now;
  }

  canGoBack(openPanes) {
    return this.find(-1, openPanes) !== -1;
  }

  canGoForward(openPanes) {
    return this.find(1, openPanes) !== -1;
  }

  // Each returns the place to show, or null when there is nowhere to go.
  back(openPanes, now) {
    return this.go(-1, openPanes, now);
  }

  forward(openPanes, now) {
    return this.go(1, openPanes, now);
  }

  isHereRecorded(openPanes) {
    const last = this.places[this.index];
    return Boolean(last && this.here) && isSame(last, this.here, openPanes);
  }

  record(openPanes, now) {
    const stayedLongEnough = now - this.arrivedAt >= SHORTEST_STAY_MS;
    if (!this.here || !stayedLongEnough) return;
    if (this.isHereRecorded(openPanes)) {
      // An open pane takes over from the closed one that stood for its tab, never the other way.
      if (isPaneOpen(this.here, openPanes)) this.places[this.index] = this.here;
      return;
    }
    this.places = [...this.places.slice(0, this.index + 1), this.here].slice(-MOST_PLACES);
    this.index = this.places.length - 1;
  }

  find(step, openPanes) {
    if (!this.here) return -1;
    const isRecorded = this.isHereRecorded(openPanes);
    // Somewhere new has nothing after it, and the last recorded place is the one before it.
    if (!isRecorded && step === 1) return -1;
    for (let i = isRecorded ? this.index + step : this.index; this.places[i]; i += step) {
      const place = this.places[i];
      if (isOpen(place, openPanes) && !isSame(place, this.here, openPanes)) return i;
    }
    return -1;
  }

  go(step, openPanes, now) {
    this.record(openPanes, now);
    const index = this.find(step, openPanes);
    if (index === -1) return null;
    this.index = index;
    this.here = this.places[index];
    this.arrivedAt = now;
    return this.here;
  }
}
