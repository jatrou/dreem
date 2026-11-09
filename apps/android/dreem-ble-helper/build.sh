#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
BUILD="$ROOT/build"
ANDROID_SDK_ROOT="${ANDROID_SDK_ROOT:-${ANDROID_HOME:-/usr/lib/android-sdk}}"
ANDROID_PLATFORM="${ANDROID_PLATFORM:-android-23}"
ANDROID_JAR="${ANDROID_JAR:-$ANDROID_SDK_ROOT/platforms/$ANDROID_PLATFORM/android.jar}"
APK="$BUILD/dreem-ble-helper.apk"

if [ ! -f "$ANDROID_JAR" ]; then
  echo "Android platform jar not found: $ANDROID_JAR" >&2
  echo "Set ANDROID_SDK_ROOT, ANDROID_PLATFORM, or ANDROID_JAR." >&2
  exit 1
fi

rm -rf "$BUILD"
mkdir -p "$BUILD/gen" "$BUILD/obj" "$BUILD/dex"

aapt package -f -m \
  -J "$BUILD/gen" \
  -M "$ROOT/AndroidManifest.xml" \
  -S "$ROOT/res" \
  -I "$ANDROID_JAR"

mapfile -d '' sources < <(find "$ROOT/src" "$BUILD/gen" -name '*.java' -print0 | sort -z)
javac --release 8 \
  -classpath "$ANDROID_JAR" \
  -d "$BUILD/obj" \
  "${sources[@]}"

python3 "$ROOT/strip_method_parameters.py" "$BUILD/obj"
mapfile -d '' classes < <(find "$BUILD/obj" -name '*.class' -print0 | sort -z)
d8 --min-api 23 --lib "$ANDROID_JAR" --output "$BUILD/dex" "${classes[@]}"

aapt package -f \
  -M "$ROOT/AndroidManifest.xml" \
  -S "$ROOT/res" \
  -I "$ANDROID_JAR" \
  -F "$BUILD/unsigned.apk"

(cd "$BUILD/dex" && aapt add "$BUILD/unsigned.apk" classes.dex >/dev/null)
zipalign -f 4 "$BUILD/unsigned.apk" "$BUILD/aligned.apk"

if [ ! -f "$ROOT/debug.keystore" ]; then
  keytool -genkeypair \
    -keystore "$ROOT/debug.keystore" \
    -storepass android \
    -keypass android \
    -alias androiddebugkey \
    -keyalg RSA \
    -keysize 2048 \
    -validity 10000 \
    -dname "CN=Android Debug,O=Codex,C=US" >/dev/null
fi

apksigner sign \
  --ks "$ROOT/debug.keystore" \
  --ks-pass pass:android \
  --key-pass pass:android \
  --out "$APK" \
  "$BUILD/aligned.apk"

apksigner verify "$APK"
echo "$APK"
