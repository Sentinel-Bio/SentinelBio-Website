/**
 * User preference for light/dark. Persists in localStorage.
 * Applies to the neutral and botanical themes; biomarine ignores it.
 * `palette` picks which of those two the visitor sees ('botanical' is experimental).
 *
 * Uses Svelte 5 runes in a module-scoped class — simpler than stores
 * for a global singleton.
 */
class AppearanceState {
  mode = $state<'light' | 'dark'>('light');
  palette = $state<'classic' | 'botanical'>('classic');

  constructor() {
    if (typeof window !== 'undefined') {
      try {
        if (localStorage.getItem('palette') === 'botanical') this.palette = 'botanical';
      } catch { /* storage unavailable: keep the default */ }
      const saved = localStorage.getItem('appearance');
      if (saved === 'dark' || saved === 'light') {
        this.mode = saved;
      } else {
        // Honor system preference on first visit.
        this.mode = window.matchMedia('(prefers-color-scheme: dark)').matches
          ? 'dark'
          : 'light';
      }
    }
  }

  togglePalette() {
    this.palette = this.palette === 'botanical' ? 'classic' : 'botanical';
    try { localStorage.setItem('palette', this.palette); } catch { /* ignore */ }
  }

  toggle() {
    this.mode = this.mode === 'dark' ? 'light' : 'dark';
    if (typeof window !== 'undefined') {
      localStorage.setItem('appearance', this.mode);
    }
  }
}

export const appearance = new AppearanceState();
