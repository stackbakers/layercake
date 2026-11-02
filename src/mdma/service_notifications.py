"""Best-effort desktop notifications for service job outcomes.

The caller supplies the session connection. Notification delivery never changes
the durable job result, and neither backend diagnostics nor configuration are
sent to the desktop notification service.
"""
from __future__ import annotations


def result_message(outcome: str, *, unknown_files: bool = False,
                   removal: str = "not_requested") -> tuple[str, str]:
    """Render a result without implying whole-card coverage or safe removal."""
    if removal not in ("not_requested", "unmounted", "failed", "uncertain"):
        raise ValueError("invalid removal outcome")
    if outcome in ("completed", "completed_with_issues"):
        title = "Media import completed"
        body = "Selected media were saved."
        if unknown_files or outcome == "completed_with_issues":
            body += " Other files may not be backed up."
        if removal == "unmounted":
            body += " The medium was unmounted."
        elif removal == "failed":
            body += " The medium could not be unmounted."
        elif removal == "uncertain":
            body += " Unmount status is unknown; check the medium and remove it manually."
        return title, body
    if removal != "not_requested":
        raise ValueError("removal outcome requires a completed import")
    if outcome == "waiting":
        return "Media import needs attention", "The import is waiting; check its status."
    if outcome in ("failed", "interrupted", "incomplete", "spawn_failed"):
        return "Media import did not complete", "Check the import status before removing the medium."
    raise ValueError("outcome is not actionable or final")


class DesktopNotifier:
    """Send asynchronously so an absent or slow notification server cannot block work."""

    def __init__(self, connection):
        from gi.repository import Gio, GLib
        self.connection, self.Gio, self.GLib = connection, Gio, GLib

    def notify_result(self, outcome: str, *, unknown_files: bool = False,
                      removal: str = "not_requested") -> None:
        title, body = result_message(outcome, unknown_files=unknown_files, removal=removal)
        self._notify(title, body)

    def notify_automation_error(self) -> None:
        self._notify("Automatic media import needs attention",
                     "Check the device and its automatic import profiles.")

    def _notify(self, title: str, body: str) -> None:

        def finished(connection, result, _data):
            try:
                connection.call_finish(result)
            except self.GLib.Error:
                pass

        try:
            self.connection.call(
                "org.freedesktop.Notifications", "/org/freedesktop/Notifications",
                "org.freedesktop.Notifications", "Notify",
                self.GLib.Variant("(susssasa{sv}i)",
                                  ("mdma", 0, "", title, body, [], {}, -1)),
                self.GLib.VariantType.new("(u)"), self.Gio.DBusCallFlags.NONE,
                3000, None, finished, None,
            )
        except self.GLib.Error:
            pass
