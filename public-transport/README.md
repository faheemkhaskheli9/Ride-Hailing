# Pakistan Transit Android
Independent native Java Android MVP; no login, network, location collection or paid API. Android 6+; JDK 17, Gradle 8.9, Android SDK 35.
## Run
Open this directory in Android Studio or run `gradle :app:testDebugUnitTest :app:lintDebug :app:assembleDebug`. APK: app/build/outputs/apk/debug/app-debug.apk.
## Scope
Offline route catalogue, city and mode filters, ordered origin/destination matching, stop sequence and PKR fare range. Direction must be recorded separately. Bundled data is entirely synthetic, visibly labeled, and unsuitable for navigation. Basic bilingual headings only.
## Next milestones
1. Obtain lawful route/fare datasets from operators and local field surveys, starting Karachi. Record operator, route direction, stop aliases in English/Urdu/Roman Urdu, coordinates, source URL, verification date, fare rules and expiry. Keep unverified submissions out of the published catalogue.
2. Add validated versioned API and offline last-known-good cache; stale fare warnings and explicit unknown fare; no inferred live vehicle location.
3. Add map polylines, nearby stops, transfer planner, fare segment/class rules, train timetable and intercity van terminals. Map data licensing and attribution required.
4. Add full Urdu localization, low-end Android accessibility/device testing, moderated corrections, and signed internal distribution.
Release gate: real verified data, unit/lint/build success, physical-device checks and independent fare/route accuracy review.
