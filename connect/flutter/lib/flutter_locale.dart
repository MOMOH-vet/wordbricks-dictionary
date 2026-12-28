/// Optional Flutter bridge. Keep dart:ui out of the pure Dart client.
library;

import 'dart:ui' show Locale;

import 'text.dart' show languageCode;

String localeTag(Locale locale) {
  final tag = locale.toLanguageTag();
  return languageCode(tag) ?? tag;
}

/// Preserve unsupported saved tags so that a later update can restore them.
/// Only the product's compiled list may decide whether to show a locale.
Locale localeFromTag(String value) {
  final tag = languageCode(value) ?? value.replaceAll('_', '-');
  final parts = tag.split('-');
  if (parts.length == 1) return Locale(tag);
  final script = parts[1].length == 4;
  final region = script ? 2 : 1;
  return Locale.fromSubtags(
    languageCode: parts.first,
    scriptCode: script ? parts[1] : null,
    countryCode: parts.length > region ? parts[region] : null,
  );
}

Locale? matchLocale(Locale? device, Iterable<Locale> supported) {
  if (device == null) return null;
  final tag = localeTag(device);
  for (final item in supported) {
    if (localeTag(item) == tag) return item;
  }
  return null;
}
