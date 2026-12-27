import AppKit
import ApplicationServices
import Carbon.HIToolbox

/// Actions the helper performs itself because it holds the Accessibility permission:
/// typing text and pressing whitelisted keys in the frontmost app, and quitting apps.
public enum MacActions {
    /// True if the app may post keyboard events. `prompt: true` shows macOS's permission dialog.
    public static func accessibilityTrusted(prompt: Bool) -> Bool {
        let key = kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String
        return AXIsProcessTrustedWithOptions([key: prompt] as CFDictionary)
    }

    /// Type Unicode text into whatever app has keyboard focus.
    public static func type(_ text: String) {
        let src = CGEventSource(stateID: .combinedSessionState)
        let units = Array(text.utf16)
        var i = 0
        while i < units.count {
            let chunk = Array(units[i..<min(i + 16, units.count)])
            for down in [true, false] {
                guard let ev = CGEvent(keyboardEventSource: src, virtualKey: 0, keyDown: down) else { continue }
                chunk.withUnsafeBufferPointer { ev.keyboardSetUnicodeString(stringLength: chunk.count, unicodeString: $0.baseAddress) }
                ev.post(tap: .cghidEventTap)
            }
            usleep(12_000)
            i += 16
        }
    }

    private static let keys: [String: (CGKeyCode, CGEventFlags)] = [
        "enter": (CGKeyCode(kVK_Return), []), "tab": (CGKeyCode(kVK_Tab), []), "escape": (CGKeyCode(kVK_Escape), []),
        "space": (CGKeyCode(kVK_Space), []), "backspace": (CGKeyCode(kVK_Delete), []),
        "up": (CGKeyCode(kVK_UpArrow), []), "down": (CGKeyCode(kVK_DownArrow), []),
        "left": (CGKeyCode(kVK_LeftArrow), []), "right": (CGKeyCode(kVK_RightArrow), []),
        "page_up": (CGKeyCode(kVK_PageUp), []), "page_down": (CGKeyCode(kVK_PageDown), []),
        "copy": (CGKeyCode(kVK_ANSI_C), .maskCommand), "paste": (CGKeyCode(kVK_ANSI_V), .maskCommand),
        "cut": (CGKeyCode(kVK_ANSI_X), .maskCommand), "undo": (CGKeyCode(kVK_ANSI_Z), .maskCommand),
        "redo": (CGKeyCode(kVK_ANSI_Z), [.maskCommand, .maskShift]), "select_all": (CGKeyCode(kVK_ANSI_A), .maskCommand),
        "save": (CGKeyCode(kVK_ANSI_S), .maskCommand), "new_tab": (CGKeyCode(kVK_ANSI_T), .maskCommand),
        "close_tab": (CGKeyCode(kVK_ANSI_W), .maskCommand), "next_tab": (CGKeyCode(kVK_Tab), .maskControl),
        "previous_tab": (CGKeyCode(kVK_Tab), [.maskControl, .maskShift]), "new_window": (CGKeyCode(kVK_ANSI_N), .maskCommand),
        "find": (CGKeyCode(kVK_ANSI_F), .maskCommand), "refresh": (CGKeyCode(kVK_ANSI_R), .maskCommand),
    ]

    @discardableResult
    public static func press(_ name: String) -> Bool {
        guard let (code, flags) = keys[name] else { return false }
        let src = CGEventSource(stateID: .combinedSessionState)
        for down in [true, false] {
            guard let ev = CGEvent(keyboardEventSource: src, virtualKey: code, keyDown: down) else { return false }
            ev.flags = flags
            ev.post(tap: .cghidEventTap)
        }
        return true
    }

    /// Graceful quit (same as the app's Quit menu: unsaved-changes prompts still appear).
    @discardableResult
    public static func quit(bundleId: String) -> Bool {
        let apps = NSRunningApplication.runningApplications(withBundleIdentifier: bundleId)
        apps.forEach { $0.terminate() }
        return !apps.isEmpty
    }
}
