"""Vocal melody extraction (f0 → per-syllable MIDI notes)."""

from allegro_lyric_sync.melody.extractor import F0Track, MelodyExtractor, hz_to_midi, notes_for_span

__all__ = ["F0Track", "MelodyExtractor", "hz_to_midi", "notes_for_span"]
