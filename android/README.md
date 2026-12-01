# Timbuktu Android Demo

This is an Android WebView wrapper for the live Timbuktu Books website:
https://timbuktu-books.onrender.com/

It is a demo companion app, not an offline/native rewrite. It uses the phone's internet connection and the website's existing sign-in and server-side features. File selection is enabled for the website's admin upload forms.

## Build

From the repository root, with JDK 17, Android SDK and Gradle 8.7 installed:

```sh
gradle -p android :app:assembleDebug
```

APK output:
`android/app/build/outputs/apk/debug/app-debug.apk`

## Automated APK

GitHub Actions builds the debug APK when Android files change or when manually started from the Actions tab. The workflow keeps a 90-day build artifact and updates the GitHub release named `android-demo-latest`.

## Install on Android

Download `app-debug.apk` from the latest `Timbuktu Android Demo APK` release, open it on the Android phone, and allow installation from that source if Android asks. This is a debug/demo APK, not a Play Store release.

The app loads the production website, so availability depends on the Render service and internet access. Do not put credentials or Supabase secret/service-role keys in this Android project.
