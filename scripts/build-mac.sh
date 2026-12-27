#!/bin/zsh
# Build the push-to-talk helper as mac/build/LocalAssistant.app (ad-hoc signed, local only).
set -eu
ROOT=${0:A:h:h}; cd "$ROOT/mac"
swift build -c release
APP=build/LocalAssistant.app
rm -rf $APP; mkdir -p $APP/Contents/MacOS
cp .build/release/LocalAssistant $APP/Contents/MacOS/LocalAssistant
cat > $APP/Contents/Info.plist <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleIdentifier</key><string>local.assistant.helper</string>
  <key>CFBundleName</key><string>Local Assistant</string>
  <key>CFBundleExecutable</key><string>LocalAssistant</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>0.1.0</string>
  <key>CFBundleVersion</key><string>1</string>
  <key>LSMinimumSystemVersion</key><string>14.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSMicrophoneUsageDescription</key><string>Listen during calls and transcribe speech on this Mac.</string>
  <key>NSSpeechRecognitionUsageDescription</key><string>Transcribe your voice during an active call using on-device recognition.</string>
</dict></plist>
PLIST
codesign --force --sign - $APP
echo "built $ROOT/mac/$APP"
