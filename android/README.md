# Timbuktu Books — Android Test App

The Android app is a branded WebView companion for the Timbuktu Books website.

## Download for testing

- **[Download the latest Android APK](https://github.com/KING007-gif-cybeR/Vbooks/releases/download/android-demo-latest/app-debug.apk)**
- [Open the GitHub release page](https://github.com/KING007-gif-cybeR/Vbooks/releases/tag/android-demo-latest)

Install the APK on an Android phone. If Android asks, allow your browser or file manager to install apps from that source. This is a debug/test build, not a Play Store release.

## App experience

- Branded Timbuktu Books launch screen and app icon
- Loading progress indicator
- Friendly retry screen for offline or unavailable website
- Secure HTTPS-only navigation; external sites open in the browser
- Android file picker for website cover and PDF upload forms
- Secure downloads for HTTPS book files, with Android download notifications
- Android back navigation and saved WebView state

## Build locally

Requirements: JDK 17, Android SDK Platform 35 and Gradle 8.7.

From the repository root:

```sh
gradle -p android :app:assembleDebug
```

APK output:

`android/app/build/outputs/apk/debug/app-debug.apk`

## Automated builds

GitHub Actions builds the APK for pull requests that change Android files and for changes merged to `main`. Pull-request builds are available as 90-day workflow artifacts. A successful build on `main` also updates the public `android-demo-latest` GitHub release.

## Important limitations

This is a WebView app: it needs internet access and the Timbuktu Books website to be online. It does not provide offline reading or native book storage. The app is a testing build and has not been signed for Play Store distribution.
