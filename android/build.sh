#!/bin/sh
# Build android/build/bleadb.apk with the SDK's own tools (no Gradle), signed with the debug key.
# Needs a JDK (17 or later) and the SDK packages "platforms;android-36" and "build-tools;36.0.0".
# ANDROID_SDK overrides the SDK directory, KEYSTORE the debug keystore (created if missing).
set -eu
cd "$(dirname "$0")"
sdk=${ANDROID_SDK:-$HOME/Android/Sdk}
tools=$sdk/build-tools/36.0.0
keystore=${KEYSTORE:-$HOME/.android/debug.keystore}
platform=$sdk/platforms/android-36/android.jar
rm -rf build
mkdir -p build/gen build/classes
"$tools/aapt2" compile --dir res -o build/res.zip
"$tools/aapt2" link -o build/unsigned.apk -I "$platform" --manifest AndroidManifest.xml \
    --java build/gen build/res.zip
find java build/gen -name '*.java' >build/sources
javac -Xlint:all,-options,-serial -Werror -source 17 -target 17 -classpath "$platform" \
    -d build/classes @build/sources
find build/classes -name '*.class' >build/classlist
"$tools/d8" --release --min-api 31 --lib "$platform" --output build @build/classlist
(cd build && zip -q unsigned.apk classes.dex)
"$tools/zipalign" -f 4 build/unsigned.apk build/aligned.apk
if [ ! -f "$keystore" ]; then
    mkdir -p "$(dirname "$keystore")"
    keytool -genkeypair -keystore "$keystore" -storepass android -keypass android \
        -alias androiddebugkey -dname "CN=Android Debug,O=Android,C=US" \
        -keyalg RSA -keysize 2048 -validity 10000
fi
"$tools/apksigner" sign --ks "$keystore" --ks-pass pass:android \
    --out build/bleadb.apk build/aligned.apk
echo "$PWD/build/bleadb.apk"
